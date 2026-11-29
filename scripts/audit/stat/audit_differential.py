#!/usr/bin/env python
"""Differential of the statistical audit: the code of a git ref against the code of the working tree, on the SAME database snapshot (FND-0467).

    python -X utf8 scripts/audit/stat/audit_differential.py --domain p2 [--base HEAD] [--isin "A,B"] [--out DIR]
    python -X utf8 scripts/audit/stat/audit_differential.py --domain costs

Read-only on the database. The report of run_statistical_audit.py does not list BLOCK4 and the data may move between two runs, so two reports
cannot be compared: this tool compares every finding, statistic and skip.

How: a keeper session opens a REPEATABLE READ transaction and exports its snapshot. Each side is a separate process that imports its OWN tree
(the base side from a `git archive` of the ref, so `shared/` is the old code too), joins that snapshot in a READ ONLY transaction and runs the
runner's own main() in report mode. A runner that calls rollback() must not leave the snapshot, and a savepoint does not survive a full
rollback(): the connection is wrapped so that rollback() is ROLLBACK TO SAVEPOINT and commit() / close() do nothing (a READ ONLY transaction
cannot have written anything). A side whose snapshot changed anyway is an error, never a result.

Exit codes: 0 no difference; 1 differences (see the written diff.json); 2 the comparison could not be made.
"""
from __future__ import annotations

import argparse
import importlib.util
import io
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from collections import Counter
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
RUNNER = Path("scripts") / "audit" / "stat" / "run_statistical_audit.py"
OLD_RUNNER = Path("scripts") / "audit" / "run_statistical_audit.py"     # refs before the 2026-11-14 scripts reorganisation
RC_SAME, RC_DIFFERENT, RC_ERROR = 0, 1, 2
SAVEPOINT = "audit_differential"
SNAPSHOT_ID = re.compile(r"^[0-9A-Fa-f-]{1,64}$")
FINDING_KEY = ("block", "rule_id", "group_key", "isin")


class SnapshotConnection:
    """A psycopg connection that cannot leave its transaction: rollback() returns to the savepoint, commit() and close() do nothing,
    and attempts to set the isolation level or read-only flag are ignored (the transaction already has both)."""

    _IGNORED = ("isolation_level", "read_only", "autocommit", "deferrable")

    def __init__(self, conn):
        object.__setattr__(self, "_conn", conn)
        object.__setattr__(self, "rollbacks", 0)
        object.__setattr__(self, "commits", 0)

    def __getattr__(self, name):
        return getattr(self._conn, name)

    def __setattr__(self, name, value):
        if name in self._IGNORED:
            return
        object.__setattr__(self, name, value)

    def rollback(self):
        self.rollbacks += 1
        self._conn.execute(f"ROLLBACK TO SAVEPOINT {SAVEPOINT}")

    def commit(self):
        self.commits += 1

    def close(self):
        pass


# ---------------------------------------------------------------------------------------------------------------------------------------------------
# pure
# ---------------------------------------------------------------------------------------------------------------------------------------------------
def plain(value):
    """`value` as JSON-ready data with a stable form: numpy scalars unwrapped, floats at 12 significant digits, NaN as text, sets and tuples sorted/listed."""
    if hasattr(value, "item") and not isinstance(value, (str, bytes)):
        try:
            value = value.item()
        except (ValueError, AttributeError):
            pass
    if isinstance(value, bool) or value is None or isinstance(value, (int, str)):
        return value
    if isinstance(value, float):
        if math.isnan(value):
            return "NaN"
        return value if math.isinf(value) else float(f"{value:.12g}")
    if isinstance(value, dict):
        return {str(k): plain(v) for k, v in value.items()}
    if isinstance(value, (set, frozenset)):
        return sorted(plain(v) for v in value)
    if isinstance(value, (list, tuple)):
        return [plain(v) for v in value]
    return str(value)


def _grouped(rows: list, key_fields: tuple) -> dict:
    """{key: sorted canonical texts of the rows with that key}: a key may repeat (two bound layers of one column)."""
    out: dict = {}
    for row in rows:
        key = tuple("" if row.get(k) is None else str(row.get(k)) for k in key_fields)
        out.setdefault(key, []).append(json.dumps({k: v for k, v in row.items() if k not in key_fields}, sort_keys=True))
    return {k: sorted(v) for k, v in out.items()}


def diff_rows(base: list, new: list, key_fields: tuple) -> dict:
    """{'added' | 'removed' | 'changed': [ ... ]} between two lists of dicts keyed by `key_fields`."""
    a, b = _grouped(base, key_fields), _grouped(new, key_fields)
    return {
        "added": [{"key": list(k), "new": [json.loads(x) for x in b[k]]} for k in sorted(set(b) - set(a))],
        "removed": [{"key": list(k), "base": [json.loads(x) for x in a[k]]} for k in sorted(set(a) - set(b))],
        "changed": [{"key": list(k), "base": [json.loads(x) for x in a[k]], "new": [json.loads(x) for x in b[k]]}
                    for k in sorted(set(a) & set(b)) if a[k] != b[k]],
    }


def diff_dumps(base: dict, new: dict) -> dict:
    """The whole comparison of two side dumps."""
    skips_a = Counter(tuple(s) for s in base["skips"])
    skips_b = Counter(tuple(s) for s in new["skips"])
    scalars = {k: {"base": base.get(k), "new": new.get(k)}
               for k in ("rc", "universe_size", "snapshot_held_out", "canaries", "applicability_drops") if base.get(k) != new.get(k)}
    return {
        "findings": diff_rows(base["findings"], new["findings"], FINDING_KEY),
        "statistics": diff_rows(base["statistics"], new["statistics"], ("population", "group_key")),
        "skips": {"added": sorted((skips_b - skips_a).elements()), "removed": sorted((skips_a - skips_b).elements())},
        "scalars": scalars,
    }


def is_same(diff: dict) -> bool:
    return not (any(diff["findings"].values()) or any(diff["statistics"].values()) or any(diff["skips"].values()) or diff["scalars"])


def summary_lines(diff: dict) -> list:
    lines = []
    for section, rule_index in (("findings", 1), ("statistics", 0)):
        for kind in ("added", "removed", "changed"):
            by_rule = Counter(row["key"][rule_index] for row in diff[section][kind])
            for rule, n in sorted(by_rule.items()):
                lines.append(f"{section} {kind}: {rule} x{n}")
    for kind in ("added", "removed"):
        for skip in diff["skips"][kind][:20]:
            lines.append(f"skip {kind}: {' | '.join(map(str, skip))}")
    for name, pair in diff["scalars"].items():
        lines.append(f"{name}: {pair['base']} -> {pair['new']}")
    return lines


# ---------------------------------------------------------------------------------------------------------------------------------------------------
# one side (child process)
# ---------------------------------------------------------------------------------------------------------------------------------------------------
def run_side(root: Path, snapshot_id: str, domain: str, isin: "str | None", dump: Path) -> int:
    """Import the tree at `root` and run its runner's main() inside the exported snapshot; write what the run produced to `dump`."""
    if not SNAPSHOT_ID.match(snapshot_id):
        raise ValueError(f"not a snapshot id: {snapshot_id!r}")
    here = str(Path(__file__).resolve().parent)
    sys.path[:] = [str(root)] + [p for p in sys.path if p and str(Path(p).resolve()) != here]
    import shared
    shared_dirs = [Path(p).resolve() for p in shared.__path__]       # a namespace package: no __file__
    if shared_dirs != [(root / "shared").resolve()]:
        raise RuntimeError(f"`shared` was imported from {shared_dirs}, not from {root}")
    runner_path = root / RUNNER if (root / RUNNER).exists() else root / OLD_RUNNER
    spec = importlib.util.spec_from_file_location("audit_runner_side", runner_path)
    runner = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = runner
    spec.loader.exec_module(runner)

    from shared.db import get_connection
    raw = get_connection()                                      # commits its own SET search_path, so no transaction is open here
    raw.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
    raw.execute(f"SET TRANSACTION SNAPSHOT '{snapshot_id}'")   # a literal: SET does not take parameters (validated above)
    raw.execute(f"SAVEPOINT {SAVEPOINT}")
    stamp_query = "SELECT pg_current_snapshot()::text AS s, now() AS t"
    before = tuple(raw.execute(stamp_query).fetchone())
    conn = SnapshotConnection(raw)

    captured: dict = {}
    runner.get_connection = lambda *a, **k: conn
    runner._print_report = lambda run, run_id: captured.__setitem__("run", run)
    sys.argv = [str(RUNNER), "--domain", domain, "--run-id", "audit_differential"] + (["--isin", isin] if isin else [])
    rc = runner.main()

    after = tuple(raw.execute(stamp_query).fetchone())
    raw.rollback()
    raw.close()
    if before != after:
        raise RuntimeError(f"the run left the shared snapshot: {before} -> {after}")
    run = captured.get("run")
    if run is None:
        raise RuntimeError("the runner did not produce a report")
    payload = {
        "rc": rc, "universe_size": run.universe_size, "rollbacks": conn.rollbacks, "commits": conn.commits,
        "findings": [plain(f) for f in run.findings],
        "statistics": [{"population": p, "group_key": g, "stats": plain(s), "n": plain(n)} for p, g, s, n in run.statistics],
        "skips": [[s.check, s.kind, s.detail] for s in run.skips],
        "snapshot_held_out": sorted(run.snapshot_held_out),
        "canaries": plain(getattr(run, "canaries", None)),
        "applicability_drops": plain(getattr(run, "applicability_drops", None)),
    }
    dump.write_text(json.dumps(payload), encoding="utf-8")
    return 0


# ---------------------------------------------------------------------------------------------------------------------------------------------------
# parent
# ---------------------------------------------------------------------------------------------------------------------------------------------------
def extract_ref(ref: str, target: Path) -> str:
    """The tree of `ref` under `target`; returns the commit sha."""
    sha = subprocess.run(["git", "rev-parse", "--verify", f"{ref}^{{commit}}"], cwd=ROOT, check=True, capture_output=True, text=True).stdout.strip()
    archive = subprocess.run(["git", "archive", "--format=tar", sha], cwd=ROOT, check=True, capture_output=True).stdout
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        tar.extractall(target, filter="data")
    return sha


def _child(root: Path, snapshot_id: str, args, dump: Path) -> None:
    cmd = [sys.executable, "-X", "utf8", str(Path(__file__).resolve()), "--domain", args.domain, "--side-root", str(root),
           "--side-snapshot", snapshot_id, "--side-dump", str(dump)] + (["--isin", args.isin] if args.isin else [])
    done = subprocess.run(cmd, cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace", env=dict(os.environ))
    if done.returncode != 0 or not dump.exists():
        raise RuntimeError(f"side {root} failed (RC {done.returncode}):\n{done.stderr[-4000:]}")


def compare(args) -> int:
    sys.path.insert(0, str(ROOT))
    import shared.config  # noqa: F401  (loads .env: the child processes inherit it)
    from shared.db import get_connection

    out = (Path(args.out) if args.out else ROOT / "out" / "audit" / "differential" / f"{datetime.now():%Y%m%d_%H%M%S}_{args.domain}").resolve()   # the sides run elsewhere
    out.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="audit_diff_"))
    new_tree = Path(tempfile.mkdtemp(prefix="audit_diff_new_")) if args.new_ref else None
    keeper = None
    try:
        sha = extract_ref(args.base, work)
        new_label = "working tree"
        if new_tree is not None:                                  # a frozen copy: the working tree may be edited while a long run is in progress
            new_label = f"{args.new_ref} = {extract_ref(args.new_ref, new_tree)[:7]}"
        keeper = get_connection()
        keeper.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        keeper.execute("SET LOCAL idle_in_transaction_session_timeout = 0")      # it only waits while the two sides run
        snapshot_id = keeper.execute("SELECT pg_export_snapshot()").fetchone()[0]
        print(f"base {args.base} = {sha[:7]}; new = {new_label}; domain {args.domain}; scope {'SAMPLE' if args.isin else 'FULL'}")
        _child(work, snapshot_id, args, out / "base.json")
        _child(new_tree or ROOT, snapshot_id, args, out / "new.json")
    finally:
        if keeper is not None:
            keeper.rollback()
            keeper.close()
        shutil.rmtree(work, ignore_errors=True)
        if new_tree is not None:
            shutil.rmtree(new_tree, ignore_errors=True)

    base = json.loads((out / "base.json").read_text(encoding="utf-8"))
    new = json.loads((out / "new.json").read_text(encoding="utf-8"))
    diff = diff_dumps(base, new)
    (out / "diff.json").write_text(json.dumps(diff, indent=1), encoding="utf-8")
    for side, dump in (("base", base), ("new", new)):
        print(f"  {side}: {len(dump['findings'])} findings, {len(dump['statistics'])} statistics, {len(dump['skips'])} skips, RC {dump['rc']}")
    for line in summary_lines(diff):
        print(f"  {line}")
    print(("NO DIFFERENCE" if is_same(diff) else "DIFFERENCES") + f" -> {out}")
    return RC_SAME if is_same(diff) else RC_DIFFERENT


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--domain", choices=["costs", "p2"], required=True)
    parser.add_argument("--base", default="HEAD", help="git ref of the old code (default HEAD)")
    parser.add_argument("--new-ref", default=None, help="git ref of the new code instead of the working tree (e.g. the id printed by git stash create)")
    parser.add_argument("--isin", default=None, help="comma-separated ISIN list (sample scope); omit for the full universe")
    parser.add_argument("--out", default=None, help="directory for base.json / new.json / diff.json")
    parser.add_argument("--side-root", help=argparse.SUPPRESS)
    parser.add_argument("--side-snapshot", help=argparse.SUPPRESS)
    parser.add_argument("--side-dump", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        if args.side_root:
            return run_side(Path(args.side_root), args.side_snapshot, args.domain, args.isin, Path(args.side_dump))
        return compare(args)
    except Exception as exc:                                     # noqa: BLE001 -- "could not compare" is its own exit code, never "no difference"
        print(f"[audit-differential] {type(exc).__name__}: {exc}", file=sys.stderr)
        return RC_ERROR


if __name__ == "__main__":
    sys.exit(main())
