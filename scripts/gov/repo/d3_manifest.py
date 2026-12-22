#!/usr/bin/env python
"""
d3_manifest.py -- the D3 seal manifest: the model files of R6, by content, instead of whole folders (PKG_R6_FREEZE section 3b).

Why: the folder hashes of section 9 seal everything under proyecto1/2/3, shared and scripts/launch, so operational code (backup status,
task scheduling, the backlog client, the exit writer) cannot change during R6 without breaking the seal. Section 3b (owner, 2026-12-22,
commit 07b3d0fe) seals instead the files whose edit can change R6 portfolio or metric outputs or what gets promoted. Boundary and
rationale: out/audit/fnd0519_20261222/D3_BOUNDARY_DRAFT.md.

A sealed file is in exactly one category:
  * explicit          -- matched by a glob of SPEC["explicit"] (model code, schema, gates, gate-bearing orchestration);
  * import-closure    -- not matched, but reached by a Python import (AST, lazy imports included) from a sealed file, so a NEW import
                         from model code is sealed by itself; an operational exclusion is never traversed;
  * static-supplement -- not matched and not reachable by AST, sealed because a subprocess call or a dynamic import reaches it.
AST tracing sees direct imports only; what it cannot see (subprocess targets, dynamic imports, SQL views and functions, external config
files, the scorer-parameter environment overlay) is listed in SPEC["trace_supplement"] and checked to be sealed.

Hashes are sha256 of the content with CRLF folded to LF (text files), so the manifest does not depend on the checkout's line endings.
Files come from `git ls-files` (tracked files); an edited tracked file is hashed as it is in the working tree, which is what the
scheduled tasks run.

Commands (read-only on the database; --rebuild and --seal-values write only the manifest file):
    python scripts/gov/repo/d3_manifest.py --verify            # exit 0 sealed | 1 drift or violation | 2 manifest missing or unreadable
    python scripts/gov/repo/d3_manifest.py --rebuild           # regenerate the file part (value seals kept)
    python scripts/gov/repo/d3_manifest.py --seal-values --scenario ID [--scenario ID ...] [--score-as-of YYYY-MM-DD ...]
    python scripts/gov/repo/d3_manifest.py --verify --no-values   # files only (what the preflight runs)
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Iterable, Optional

ROOT = Path(__file__).resolve().parents[3]
MANIFEST_PATH = Path(__file__).resolve().with_name("d3_manifest.json")
MANIFEST_SCHEMA = 1
RC_OK, RC_DRIFT, RC_MISSING = 0, 1, 2

_P3_BUILD_PIT = (  # the build and PIT closure of proyecto3/src (D3_BOUNDARY_DRAFT.md: 30 build modules + 2 PIT-only)
    "backtest_inference", "backtesting", "baseline_shadow", "data_freshness", "duplicate_holdings", "fee_penalty_shadow", "fund_scorer",
    "hysteresis_shadow", "macro_legs", "manager_rule", "pit_backtest", "pit_baselines", "pit_cache", "pit_candidates", "pit_cost_check",
    "pit_crisis_variants", "pit_inputs", "pit_macro", "pit_metrics", "pit_peer_metrics", "pit_run", "pit_short_horizon", "portfolio_builder",
    "portfolio_engine", "ranking_levers", "regime_classifier", "scenario_lifecycle", "score_candidates", "scorer_config", "selection_health",
    "backtest_report", "pit_benchmarks",
)
_LAUNCH_SEALED = (
    "p3_build_portfolio", "p3_pit_backtest", "p3_pit_variants", "p3_freshness_check", "harvest_gate", "mark_stale", "p1_cost_recompute",
    "cycle_sequence", "p3_promote_scenario", "release_check", "p1p2_state", "p3_monthly_draft",
    "p1p2_monthly_refresh",  # owner ruling 2026-12-22 (option 1): build_waits gates the DRAFT build (closed-month prices + a full P2 run)
)

SPEC: dict = {
    "explicit": [
        ("db/pg/*.sql", "schema: tables, views and functions read by P1/P2/P3 and the FND-0517 views (section 3b)"),
        ("db/pg/rename_map.yaml", "column rename map read by the P2 readers, portfolio_builder and schema_checks"),
        ("scripts/audit/stat/run_statistical_audit.py", "writes the p2 audit run the scenario_lifecycle data gates read"),
        ("proyecto1/core/*.py", "P1 extraction and classification"),
        ("proyecto1/blocks/*.py", "P1 classification blocks"),
        ("proyecto1/run_block.py", "P1 entry point"),
        ("proyecto1/harvest/*.py", "P1 KIID / factsheet harvest: the attributes the model reads"),
        ("proyecto1/src/loaders/benchmark_loader.py", "P1 benchmark loader"),
        ("proyecto1/sql/*", "P1 SQL"),
        ("proyecto1/db/*", "P1 db artefacts"),
        *[(f"proyecto2/src/{d}/**/*.py", "P2 metrics (CALC_VERSION: src/pipeline/run_pipeline.py)")
          for d in ("calculations", "pipeline", "readers", "writers", "discovery", "utils")],
        ("proyecto2/sql/*", "P2 SQL"),
        ("proyecto2/db/*", "P2 db artefacts"),
        ("proyecto3/config/scorer_params.yaml", "scorer parameters"),
        *[(f"proyecto3/src/{m}.py", "P3 build / PIT closure") for m in _P3_BUILD_PIT],
        ("proyecto3/src/pit_seal.py", "PIT panel seal"),
        ("proyecto3/src/report_seal.py", "report seal (evidence integrity)"),
        *[(f"scripts/launch/{s}.py", "sealed launch script (build, PIT, gate or gate-bearing orchestration)") for s in _LAUNCH_SEALED],
        ("scripts/launch/*.bat", "launchers: python invocations, arguments, gate exit codes (incl. FND-0246*.bat, release recompute)"),
        ("scripts/launch/lib/*", "launcher library"),
    ],
    "exclude": ["proyecto1/core/test_*.py", "**/__pycache__/**"],
    # Operational although sealed code imports them: never sealed, never traversed. Each has its guard.
    "operational_exclusions": {
        "shared/owner_vault.py": {
            "imported_by": "shared/config.py",
            "guard": "tests/test_owner_vault.py stays in the receipt; every new OWNER_TOOLS entry needs an explicit owner review",
            "reason": "owner-script registry and owner-DSN injection for owner tools at a real console; no model reader",
        },
        "shared/backlog_client.py": {
            "imported_by": "P1/P2/P3 (capture_exceptions, report_incident)",
            "guard": "writes only to the gestion database; a no-op without FONDOS_BACKLOG_PG_DSN; never masks the original exception",
            "reason": "backlog door; no model data read or written",
        },
        "shared/backup_status.py": {
            "imported_by": "scripts/launch/p1p2_monthly_refresh.py (backup_lines, lazy import inside try/except Exception)",
            "guard": "tests/test_backup_status.py stays in the receipt; owner ruling 2026-12-22, option 1",
            "reason": "off-box backup warning lines only; never raises into the caller; FND-0511 edits it during R6",
        },
    },
    # Declared operational (D3_BOUNDARY_DRAFT.md (b)): one of these entering the import closure is a violation, never sealed silently.
    "declared_operational": [
        "shared/backlog_*.py", "shared/cycle_lock.py", "shared/delivery_receipt.py", "shared/fault_injection.py",
        "shared/git_export.py", "shared/out_dir.py", "shared/period_key_contract.py", "shared/test_impact.py", "shared/testing/**",
        "shared/watcher_state.py", "shared/factsheet_evidence/calibrate.py", "shared/factsheet_evidence/ground_truth.py",
        "shared/factsheet_evidence/replay.py",
        "scripts/launch/p1p2_cycle_report.py", "scripts/launch/p2_sample_run.py",
        "scripts/launch/p3_generate_report.py",
        "proyecto2/src/reports/**", "proyecto2/src/analysis/**", "proyecto1/src/analysis/**", "proyecto1/tools/**",
        "scripts/gov/**", "scripts/mnt/**",
    ],
    # Model-sealed by ruling, whatever the trace finds (section 3b, D3 session 2026-12-22).
    "rulings": {
        "shared/env_guard.py": "MODEL-SEALED: it gates the start of every sealed entry point (RC 106) and imports the DB driver named by "
                               "FONDOS_DB_DRIVER_MODULE; reached from scripts/launch/p1p2_state.py, scripts/launch/lib/batch_helpers.py, "
                               "proyecto1/harvest/p1_factsheet_sync.py",
    },
    "trace_supplement": {
        "files": [
            ("scripts/audit/p1/verify_fund_currency.py", "subprocess gate of scripts/launch/FND-0246.bat (step 2/4): P2 would convert with a stale currency"),
        ],
        "subprocess": [
            ("scripts/launch/*.bat", "proyecto1/run_block.py, proyecto2/src/pipeline/run_pipeline.py, proyecto1/harvest/*.py, scripts/launch/*.py, "
                                     "scripts/audit/stat/run_statistical_audit.py, scripts/audit/p1/verify_fund_currency.py"),
            ("scripts/launch/p1_cost_recompute.py", "proyecto1/run_block.py --recompute-costs"),
            ("scripts/launch/p1p2_state.py", "relaunch of the cycle launcher"),
            ("scripts/launch/p3_pit_variants.py", "scripts/launch/p3_pit_backtest.py"),
            ("scripts/launch/p1p2_monthly_refresh.py", "scripts/launch/P1P2_monthlyRefresh.bat"),
        ],
        # Subprocess targets of the sealed .bat files that stay operational: report-only or warning-only (their RC never stops a build).
        "subprocess_operational": [
            ("scripts/audit/p2/beta_shift_audit.py", "warning-only: the cycle records RC_BETA and goes on"),
            ("scripts/audit/p2/shadow_reconciliation.py", "warning-only post-P2 check"),
            ("scripts/audit/p2/period_key_invariance.py", "warning-only post-P2 check"),
            ("scripts/launch/p1p2_cycle_report.py", "read-only post-cycle report"),
            ("scripts/launch/p3_generate_report.py", "renders the Excel report of a built scenario"),
            ("proyecto1/tools/audit_benchmark_consistency.py", "read-only B1-B7 report (P1_audit.bat)"),
            ("scripts/audit/p1/diag_cost_extraction.py", "read-only cost diagnosis (P1_diagCost.bat)"),
        ],
        "dynamic_import": [
            ("proyecto1/core/pipeline.py", "importlib blocks.<name> -> proyecto1/blocks/*.py"),
            ("proyecto1/blocks/restantes.py", "importlib blocks.<name> -> proyecto1/blocks/*.py"),
            ("proyecto1/core/cost_arbitration.py", "__import__ dla2_xband_prototype, dla2_dual_strategy_compare, dla2_ocr_fallback -> proyecto1/core/*.py"),
            ("shared/env_guard.py", "importlib FONDOS_DB_DRIVER_MODULE or psycopg (external package)"),
        ],
        "sql_objects": [
            ("silver.v_fund_nav_monthly_valid, silver.v_fund_nav_daily_valid", "db/pg/20_silver.sql (read by shared/nav_valid.py)"),
            ("silver.v_fund_master_label, silver.v_cost_arbitration_overall", "db/pg/20_silver.sql"),
            ("control views and 5 functions", "db/pg/35_control.sql"),
            ("gold.mv_* matviews, views and 2 functions (refreshed by run_pipeline)", "db/pg/40_matviews.sql"),
        ],
        "external_config": [
            ("proyecto3/config/scorer_params.yaml", "proyecto3/src/scorer_config.py"),
            ("db/pg/rename_map.yaml", "proyecto2/src/readers/db_readers.py, proyecto3/src/portfolio_builder.py, shared/schema_checks.py"),
        ],
        "env_overlay": [
            ("FONDOS_SCORER_PARAMS_OVERLAY", "proyecto3/src/scorer_config.py (refused by the build and by p3_promote_scenario.assert_no_overlay)"),
        ],
    },
}

# Value seals: the rows of the sealed scenarios, their weights and the scores they were built from (read-only SELECTs in value_checksums).
VALUE_TABLES = ("portfolio_scenarios", "portfolio_weights", "fund_scores")


# ── paths and hashing ──────────────────────────────────────────────────────

def _glob_rx(pattern: str) -> re.Pattern:
    out, i = [], 0
    while i < len(pattern):
        c = pattern[i]
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?"); i += 3; continue
        if pattern.startswith("**", i):
            out.append(".*"); i += 2; continue
        out.append("[^/]*" if c == "*" else "[^/]" if c == "?" else re.escape(c)); i += 1
    return re.compile("^" + "".join(out) + "$")


def matches(path: str, patterns: Iterable[str]) -> bool:
    return any(_glob_rx(p).match(path) for p in patterns)


def list_files(root: Path) -> list:
    """Tracked files (POSIX, sorted); outside a git work tree (the tests' toy trees) every file under root."""
    try:
        out = subprocess.run(["git", "ls-files", "-z"], cwd=root, capture_output=True, timeout=60, check=True).stdout
        files = [f for f in out.decode("utf-8").split("\0") if f]
        if files:
            return sorted(f for f in files if (root / f).is_file())
    except (OSError, subprocess.SubprocessError):
        pass
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file() and ".git" not in p.relative_to(root).parts)


def file_hash(path: Path) -> str:
    data = path.read_bytes()
    if b"\0" not in data[:8192]:
        data = data.replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()


# ── import closure ─────────────────────────────────────────────────────────

def module_index(files: Iterable[str]) -> dict:
    idx = {}
    for f in files:
        if f.endswith(".py"):
            m = f[:-3].replace("/", ".")
            idx[m[:-9] if m.endswith(".__init__") else m] = f
    return idx


def _candidates(f: str, name: str) -> list:
    """Module names a import of `name` in file `f` may mean: absolute, project-relative (run_block runs from proyecto1/, P2 imports
    `src.`), and the file's own directory (scripts put their folder on sys.path)."""
    parts = f.split("/")
    out = [name]
    if parts[0].startswith("proyecto"):
        out.append(parts[0] + "." + name)
    if len(parts) > 1:
        out.append(".".join(parts[:-1]) + "." + name)
    return out


def imports_of(root: Path, f: str, idx: dict) -> set:
    try:
        tree = ast.parse((root / f).read_text(encoding="utf-8", errors="replace"))
    except SyntaxError:
        return set()
    pkg = f[:-3].split("/")[:-1]
    names = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            names += [a.name for a in n.names]
        elif isinstance(n, ast.ImportFrom):
            base = n.module or ""
            if n.level:
                base = ".".join(pkg[:len(pkg) - n.level + 1] + ([base] if base else []))
            names += [base] + [f"{base}.{a.name}" if base else a.name for a in n.names]
    out = set()
    for name in names:
        for cand in _candidates(f, name):
            k = cand
            while k and k not in idx:
                k = k.rsplit(".", 1)[0] if "." in k else ""
            if k and idx[k] != f:
                out.add(idx[k])
                break
    return out


def closure(root: Path, roots: Iterable[str], idx: dict, excluded: Iterable[str]) -> dict:
    """{file: importer} of every .py reached from `roots` (roots map to None); excluded files are recorded but not traversed."""
    excluded = set(excluded)
    seen, stack = {}, [(r, None) for r in sorted(roots)]
    while stack:
        f, via = stack.pop()
        if f in seen:
            continue
        seen[f] = via
        if f in excluded:
            continue
        stack += [(e, f) for e in sorted(imports_of(root, f, idx))]
    return seen


# ── build and verify ───────────────────────────────────────────────────────

def build(root: Optional[Path] = None, spec: Optional[dict] = None, files: Optional[list] = None) -> dict:
    """The manifest of `root` under `spec`: entries, exclusions, violations (declared-operational modules entering the closure)."""
    root, spec = Path(root or ROOT), spec or SPEC
    files = list_files(root) if files is None else sorted(files)
    globs = [g for g, _ in spec["explicit"]]
    reason_of = lambda p: next(r for g, r in spec["explicit"] if matches(p, [g]))
    explicit = [f for f in files if matches(f, globs) and not matches(f, spec["exclude"])]
    excl = set(spec["operational_exclusions"])
    idx = module_index(files)
    reached = closure(root, [f for f in explicit if f.endswith(".py")], idx, excl)
    entries = {f: {"category": "explicit", "reason": reason_of(f)} for f in explicit}
    violations = []
    for f, via in sorted(reached.items()):
        if f in entries or f in excl:
            continue
        if matches(f, spec["declared_operational"]):
            violations.append(f"operational module entered the import closure: {via} -> {f}")
            continue
        entries[f] = {"category": "import-closure", "reason": f"imported by {via}"}
    for path, reason in spec["trace_supplement"]["files"]:
        if path not in files:
            violations.append(f"static-supplement file missing: {path}")
        elif path not in entries:
            entries[path] = {"category": "static-supplement", "reason": reason}
    for path, ruling in spec.get("rulings", {}).items():
        if path in files and path not in entries:
            violations.append(f"ruled MODEL-SEALED but not sealed: {path} ({ruling[:60]})")
    for path, _ in spec["trace_supplement"]["external_config"]:
        if path not in entries:
            violations.append(f"external config not sealed: {path}")
    for path, _ in spec["trace_supplement"].get("subprocess_operational", []):
        if path not in files:
            violations.append(f"declared operational subprocess target missing: {path}")
    rows = [{"path": p, "sha256": file_hash(root / p), **entries[p]} for p in sorted(entries)]
    digest = hashlib.sha256("".join(f"{r['path']}\0{r['sha256']}\n" for r in rows).encode()).hexdigest()
    counts = {c: sum(1 for r in rows if r["category"] == c) for c in ("explicit", "import-closure", "static-supplement")}
    return {
        "schema": MANIFEST_SCHEMA,
        "spec": "doc/backlog/PKG_R6_FREEZE.md section 3b; out/audit/fnd0519_20261222/D3_BOUNDARY_DRAFT.md",
        "rebuild": "python scripts/gov/repo/d3_manifest.py --rebuild",
        "digest": digest,
        "counts": {**counts, "operational_exclusions": len(excl)},
        "entries": rows,
        "operational_exclusions": [{"path": p, **v} for p, v in sorted(spec["operational_exclusions"].items())],
        "rulings": [{"path": p, "ruling": r} for p, r in sorted(spec.get("rulings", {}).items())],
        "trace_supplement": {k: [list(x) for x in v] for k, v in spec["trace_supplement"].items()},
        "violations": violations,
    }


def compare(stored: dict, current: dict, root: Optional[Path] = None) -> list:
    """Problems of the tree against the stored manifest: drift, missing, unmanifested (new sealed file or new import), violations."""
    problems = list(current.get("violations", []))
    root = Path(root or ROOT)
    old = {r["path"]: r for r in stored.get("entries", [])}
    new = {r["path"]: r for r in current["entries"]}
    for p in sorted(old):
        if p not in new:
            problems.append(f"MISSING sealed file: {p}" if not (root / p).exists()
                            else f"no longer sealed (spec or import changed): {p}")
        elif old[p]["sha256"] != new[p]["sha256"]:
            problems.append(f"DRIFT: {p} ({old[p]['category']})")
    for p in sorted(set(new) - set(old)):
        problems.append(f"UNMANIFESTED {new[p]['category']} file: {p} ({new[p]['reason']})")
    return problems



def load(path: Optional[Path] = None) -> Optional[dict]:
    try:
        return json.loads(Path(path or MANIFEST_PATH).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def write(manifest: dict, path: Optional[Path] = None) -> None:
    Path(path or MANIFEST_PATH).write_text(json.dumps(manifest, indent=1, sort_keys=False, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")


def verify(root: Optional[Path] = None, path: Optional[Path] = None, spec: Optional[dict] = None, values: bool = True, conn=None) -> tuple:
    """(rc, problems). Read-only: never writes the manifest, the tree or the database."""
    root, path = Path(root or ROOT), Path(path or MANIFEST_PATH)
    stored = load(path)
    if stored is None:
        return RC_MISSING, [f"manifest missing or unreadable: {path}"]
    problems = compare(stored, build(root, spec), root)
    if values and stored.get("value_seals"):
        problems += verify_values(stored["value_seals"], conn)
    return (RC_DRIFT if problems else RC_OK), problems


# ── value seals ────────────────────────────────────────────────────────────

def rows_digest(rows: Iterable) -> str:
    """sha256 of rows in canonical form (repr of each value, so floats keep every bit); rows must arrive ordered by their key."""
    h = hashlib.sha256()
    for row in rows:
        h.update(("\x1f".join("\x00" if v is None else repr(v) for v in tuple(row)) + "\n").encode("utf-8"))
    return h.hexdigest()


def _ro_conn():
    sys.path.insert(0, str(ROOT))
    import shared.config  # noqa: F401  (loads .env)
    from shared.db import get_connection
    c = get_connection()
    c.read_only = True
    if c.execute("SHOW transaction_read_only").fetchone()[0] != "on":
        c.close()
        raise RuntimeError("connection is not read-only")
    return c


def value_checksums(conn, scenarios: list, score_as_of: list) -> dict:
    """Checksums of the sealed scenarios, their weights and the scores of `score_as_of`. SELECT only: nothing is written."""
    sc, dt = sorted(scenarios), sorted(score_as_of)
    rows = {
        "portfolio_scenarios": conn.execute(
            "SELECT scenario_id, profile, macro_regime, created_at, notes FROM gold.portfolio_scenarios "
            "WHERE scenario_id = ANY(%s) ORDER BY scenario_id", (sc,)).fetchall() if sc else [],
        "portfolio_weights": conn.execute(
            "SELECT scenario_id, isin, block, weight, position_role, notes FROM gold.portfolio_weights "
            "WHERE scenario_id = ANY(%s) ORDER BY scenario_id, isin", (sc,)).fetchall() if sc else [],
        "fund_scores": conn.execute(
            "SELECT isin, block, score_version, regime, as_of_date, calculated_at, eligible, score_total, score_base, multiplier, "
            "exclusion_reason, score_detail::text, notes FROM gold.fund_scores WHERE as_of_date = ANY(%s::date[]) "
            "ORDER BY isin, block, score_version, regime, as_of_date", (dt,)).fetchall() if dt else [],
    }
    return {"scenarios": sc, "score_as_of": dt, "tables": {t: {"rows": len(r), "sha256": rows_digest(r)} for t, r in rows.items()}}


def verify_values(seal: dict, conn=None) -> list:
    own = conn is None
    try:
        conn = conn or _ro_conn()
        now = value_checksums(conn, seal.get("scenarios", []), seal.get("score_as_of", []))
    except Exception as exc:                                   # noqa: BLE001 -- an unreadable store is a failed check, never a pass
        return [f"value seal not checked: {type(exc).__name__}: {str(exc)[:120]}"]
    finally:
        if own and conn is not None:
            try:
                conn.rollback(); conn.close()
            except Exception:                                  # noqa: BLE001
                pass
    return [f"VALUE DRIFT: {t} ({seal['tables'][t]['rows']} -> {now['tables'][t]['rows']} rows)"
            for t in seal.get("tables", {}) if seal["tables"][t] != now["tables"].get(t)]


# ── CLI ────────────────────────────────────────────────────────────────────

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="D3 seal manifest of the R6 model files (PKG_R6_FREEZE section 3b)")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--verify", action="store_true", help="check the tree (and the value seals) against the manifest; read-only")
    g.add_argument("--rebuild", action="store_true", help="regenerate the file part of the manifest; value seals are kept")
    g.add_argument("--seal-values", action="store_true", help="record the value checksums of --scenario / --score-as-of (read-only DB)")
    ap.add_argument("--no-values", action="store_true", help="with --verify: files only")
    ap.add_argument("--scenario", action="append", default=[])
    ap.add_argument("--score-as-of", action="append", default=[])
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    if a.verify:
        rc, problems = verify(values=not a.no_values)
        stored = load() or {}
        if a.json:
            print(json.dumps({"rc": rc, "digest": stored.get("digest"), "problems": problems}, indent=1))
        else:
            print(f"D3 seal: {'OK' if rc == RC_OK else 'FAIL'} | digest {str(stored.get('digest'))[:12]} | counts {stored.get('counts')}")
            for p in problems[:50]:
                print(f"  {p}")
        return rc
    if a.rebuild:
        m = build()
        if m["violations"]:
            print("refused: the closure is not clean (nothing written):")
            for v in m["violations"]:
                print(f"  {v}")
            return RC_DRIFT
        old = load() or {}
        m["value_seals"] = old.get("value_seals", {})
        write(m)
        print(f"written {MANIFEST_PATH.name}: digest {m['digest'][:12]} counts {m['counts']}")
        return RC_OK
    if not a.scenario:
        ap.error("--seal-values needs at least one --scenario")
    m = load()
    if m is None:
        print("no manifest: run --rebuild first")
        return RC_MISSING
    conn = _ro_conn()
    try:
        m["value_seals"] = value_checksums(conn, a.scenario, a.score_as_of)
    finally:
        conn.rollback(); conn.close()
    write(m)
    print(json.dumps(m["value_seals"], indent=1))
    return RC_OK


if __name__ == "__main__":
    sys.exit(main())
