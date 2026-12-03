#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
p1p2_state.py — orchestration state for P1P2_runCycle.bat (resume guard + run telemetry).

Why a Python helper: the launcher is a batch file, and batch is a poor place for state logic (it
cannot be unit-tested, and it is Windows-only). The batch file stays thin and only calls this
module; everything decidable lives here and is covered by tests/test_p1p2_state.py.

The four steps of the chain re-run safely: every write in them is an idempotent upsert, a full
replace (DELETE then INSERT) or an append-only log (tests/test_sql_explain_sweep_pg.py enforces it).
So after a failure the operator fixes the cause and resumes with `--from N`, which re-runs step N
IN FULL. That is only safe when N is the step that failed (or an earlier one), never a later one:
resuming later would skip a step whose output the later ones consume. This module enforces it.

State file (default proyecto1/log/P1P2_runCycle.state, override with env P1P2_STATE_FILE):
    LAST_RESULT=OK|FAILED
    FAILED_STEP=N            (0 when OK)
    STAMP=YYYYMMDD_HHMMSS
    LAST_FROM_ANY=0|1        (1 = the last run used the --from-any override)
    BASELINE_RUN_ID=<id>     (statistical-audit baseline of the chain, so a resumed run compares to it)

Sub-commands (exit codes):
    check  [--from N] [--from-any]      0 allowed | 102 refused | 103 state path not writable | 100 bad args
    write  --result OK|FAILED --failed-step N --stamp S [--from-any-used]
    step   --step N --rc R --start HHMMSS --end HHMMSS     always exits 0 (best-effort telemetry)
    baseline                            prints BASELINE_RUN_ID of the last run (empty if none)
    last-result                         prints OK | FAILED | NONE (no readable state): how the last cycle ended
    restore-point --stamp S             pg_create_restore_point('p1p2_start_S'); always exits 0
    preflight                           environment checks before the cycle: 0 ok | 104 a blocking check failed
    db-up                               the live database answers, starting the WSL keepalive and waiting when it does not:
                                        0 up | 104 still down after the wait | 106 driver blocked
    heartbeat --name N --rc R [--waiting]
                                        ping the external dead-man URL of scheduled job N (env FONDOS_HEARTBEAT_URL_<N>); always exits 0
    calc-version                        prints P2's CALC_VERSION (read from run_pipeline.py, no heavy import)

The file is the guard because it must work when the database is down. The database is used only for
telemetry (ingestion_log rows, and a backlog ticket on failure) and every database call here is
best-effort: it prints and moves on, it never changes an exit code.
"""
from __future__ import annotations

import argparse
import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_STATE = ROOT / "proyecto1" / "log" / "P1P2_runCycle.state"
STEPS = (1, 2, 3, 4)
STEP_NAMES = {1: "P1_refreshBenchmarks", 2: "P1_discoverAllFunds",
              3: "P2_discoverLoadMetrics", 4: "P2_calculateIndicators"}

# The launcher's OWN exit codes live in 100-199 (doc/reglas/NORMAS_BATCH.md): they can never collide with the
# 1-99 codes of the tools a step runs, which the launcher propagates untouched. They must equal the RC_* constants
# of scripts/launch/lib/common.bat (tests/test_batch_standards.py enforces it).
RC_OK, RC_BAD_ARGS, RC_REFUSED, RC_NOT_WRITABLE, RC_PREFLIGHT_FAILED = 0, 100, 102, 103, 104
RC_ENV_BLOCKED = 106            # PostgreSQL driver cannot load (Application Control); == shared/env_guard.RC_ENV_BLOCKED
RC_BASELINE_FAILED = 107        # the PRE audit (frozen baseline) is missing, failed or INCOMPLETE: nothing mutating ran


def state_path() -> Path:
    override = os.environ.get("P1P2_STATE_FILE")
    return Path(override) if override else DEFAULT_STATE


def read_state(path: Path | None = None) -> dict | None:
    """The parsed state, or None when the file is missing, unreadable or malformed."""
    p = path or state_path()
    try:
        text = p.read_text(encoding="utf-8")
    except OSError:
        return None
    state: dict = {}
    for line in text.splitlines():
        if "=" in line:
            k, _, v = line.partition("=")
            state[k.strip()] = v.strip()
    try:
        if state.get("LAST_RESULT") not in ("OK", "FAILED"):
            return None
        state["FAILED_STEP"] = int(state.get("FAILED_STEP", ""))
        state["LAST_FROM_ANY"] = int(state.get("LAST_FROM_ANY", "0"))
    except ValueError:
        return None
    state.setdefault("BASELINE_RUN_ID", "")
    return state


def is_writable(path: Path) -> bool:
    """Open for append and close; writes nothing (an existing file is left byte-for-byte alone)."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8"):
            pass
        return True
    except OSError:
        return False


def write_state(result: str, failed_step: int, stamp: str, from_any_used: bool,
                path: Path | None = None, baseline_id: str = "") -> None:
    """Atomic: a temp file in the same directory, then os.replace. A kill mid-write can never leave
    a half-written state file, which would read as malformed and (fail closed) block a resume."""
    p = path or state_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    body = (f"LAST_RESULT={result}\nFAILED_STEP={failed_step}\nSTAMP={stamp}\n"
            f"LAST_FROM_ANY={1 if from_any_used else 0}\nBASELINE_RUN_ID={baseline_id}\n")
    fd, tmp = tempfile.mkstemp(dir=str(p.parent), prefix=p.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(body)
        os.replace(tmp, p)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def check(from_step: int | None, from_any: bool, path: Path | None = None) -> tuple[int, str]:
    """(exit code, message). Decides whether this run may proceed."""
    p = path or state_path()
    if not is_writable(p):
        return RC_NOT_WRITABLE, (f"[ERROR] cannot write the state file {p}: aborting before the run "
                                 "rather than after 30+ minutes of work. Fix the path or its permissions.")
    state = read_state(p)
    notes = []
    if state is not None and state["LAST_FROM_ANY"] == 1 and from_step is None:
        notes.append("[WARN] the previous run used --from-any (it bypassed the resume guard). "
                     "Check that its intermediate data is consistent.")
    if from_step is None:
        return RC_OK, "\n".join(notes)

    if from_step not in STEPS:
        return RC_BAD_ARGS, f"[ERROR] --from expects a step number 1-4, got {from_step!r}"
    if from_any:
        return RC_OK, ("[WARN] --from-any: the resume guard is bypassed; step "
                       f"{from_step} will run without checking the last run's outcome.")
    if state is None:
        return RC_REFUSED, (f"[REFUSED] --from {from_step}: no readable state from a previous run "
                            f"({p}). Nothing proves a step failed there, so resuming could skip a "
                            "step whose output later steps consume. Run the whole chain, or use "
                            "--from-any if you are sure.")
    if state["LAST_RESULT"] == "OK":
        return RC_REFUSED, (f"[REFUSED] --from {from_step}: the last run finished OK "
                            f"({state.get('STAMP', '?')}); there is nothing to resume. Run the whole "
                            "chain, or use --from-any.")
    if from_step > state["FAILED_STEP"]:
        return RC_REFUSED, (f"[REFUSED] --from {from_step}: the last run failed at step "
                            f"{state['FAILED_STEP']} ({STEP_NAMES.get(state['FAILED_STEP'], '?')}); "
                            f"resume from {state['FAILED_STEP']} or earlier, never later. "
                            "Or use --from-any.")
    return RC_OK, ""


# ── restore point (FND-0091) ─────────────────────────────────────────────────────────────────────
# A named recovery point right before PASO 1 starts writing, once WAL archiving (FND-0071) made PITR
# possible. Uses FONDOS_PG_DSN_OWNER, not shared.db.get_connection(): pg_create_restore_point() needs
# an elevated role (fondos_app has DML-only privileges by design, FND-0072) and this module must
# never depend on the app connection's privileges to protect against the app connection's own writes.
# Best-effort like everything else here: no OWNER DSN, no WAL archiving, or any other failure just
# means no restore point for this run — it never changes the launcher's exit code.

def _load_dotenv() -> None:
    """Importing shared.config loads the repo .env (never under pytest). The launcher starts this module
    as a fresh process, so without this the owner DSN that lives only in .env is invisible here: the
    restore point of the 2026-10-03 cycle was skipped for that reason although the DSN was configured."""
    try:
        sys.path.insert(0, str(ROOT))
        import shared.config  # noqa: F401
    except Exception as exc:
        print(f"[p1p2_state] .env not loaded: {type(exc).__name__}: {exc}", file=sys.stderr)


def create_restore_point(stamp: str) -> bool:
    if not os.environ.get("FONDOS_PG_DSN_OWNER"):
        _load_dotenv()
    dsn = os.environ.get("FONDOS_PG_DSN_OWNER")
    if not dsn:
        print("[p1p2_state] restore point skipped: FONDOS_PG_DSN_OWNER is not set", file=sys.stderr)
        return False
    try:
        import psycopg
        with psycopg.connect(dsn) as conn:            # commits + closes on clean exit (psycopg3)
            conn.execute("SELECT pg_create_restore_point(%s)", (f"p1p2_start_{stamp}",))
        return True
    except Exception as exc:
        print(f"[p1p2_state] restore point skipped: {type(exc).__name__}: {exc}", file=sys.stderr)
        return False


# ── preflight (checks before a cycle that takes hours) ───────────────────────────────────────────
# A dead database (WSL2 stops the distro when no `wsl` process is attached) used to show up as a failed
# PASO 1; the owner DSN missing used to show up as a silently skipped restore point. Both are decidable
# in a second, before anything is written, so the launcher asks first.

MIN_FREE_GB = 5.0                                       # logs, exports and the audit CSVs land on this drive
WSL_KEEPALIVE_HINT = 'start `wsl -d Ubuntu -- bash -c "sleep infinity"` in the background and retry'

_OK, _WARN, _FAIL = "OK", "WARN", "FAIL"


def preflight_checks(environ, connect, free_gb: float | None, code_state: dict | None = None) -> list:
    """[(level, message)]. Pure over its inputs (R-7): `connect()` opens the app connection, `environ`
    is already .env-loaded, `free_gb` is the free space of the working drive (None = unknown), `code_state` is
    shared.governance.run_identity.code_integrity() (None = not checked). The code state is only ever OK or WARN:
    a cycle runs the working tree as it is (decision D3, FND-0265); only a portfolio promotion can block on it."""
    out = []
    if code_state is not None:
        if code_state.get("ok"):
            out.append((_OK, f"code: {code_state.get('detail')}"))
        else:
            out.append((_WARN, f"code: {code_state.get('detail')} -- the cycle runs it anyway (D3); a promotion with "
                               "CODE_INTEGRITY_GATE_ENABLED would refuse"))
    try:
        conn = connect()
        try:
            conn.execute("SELECT 1").fetchone()
        finally:
            conn.close()
        out.append((_OK, "database reachable (FONDOS_PG_DSN)"))
    except Exception as exc:
        out.append((_FAIL, f"database unreachable ({type(exc).__name__}: {str(exc)[:120]}): {WSL_KEEPALIVE_HINT}"))
    if environ.get("FONDOS_PG_DSN_OWNER"):
        out.append((_OK, "FONDOS_PG_DSN_OWNER set (restore point possible)"))
    else:
        out.append((_WARN, "FONDOS_PG_DSN_OWNER not set: no restore point will be created for this cycle"))
    if environ.get("FRED_API_KEY"):
        out.append((_OK, "FRED_API_KEY set"))
    else:
        out.append((_WARN, "FRED_API_KEY not set: the macro loader falls back to FRED's public endpoint. Add "
                           "FRED_API_KEY=<key> to the repo .env (free key: https://fred.stlouisfed.org/docs/api/api_key.html). "
                           "Note FRED serves only ~3 years of the ICE BofA spread_hy even with a key (verified 2026-10-05: "
                           "37 months); the longer history already in series_macro is kept, never reloaded"))
    if free_gb is None:
        out.append((_WARN, "free disk space could not be read"))
    elif free_gb < MIN_FREE_GB:
        out.append((_WARN, f"only {free_gb:.1f} GB free on the working drive (< {MIN_FREE_GB:.0f} GB)"))
    else:
        out.append((_OK, f"{free_gb:.0f} GB free on the working drive"))
    return out


def run_preflight() -> int:
    """Prints one line per check; RC_PREFLIGHT_FAILED only when a blocking (FAIL) check failed. A PostgreSQL driver
    that cannot load is the third net of the environment guard (lib/common.bat :init, shared.env_guard): RC 106,
    not a generic 'database unreachable'."""
    sys.path.insert(0, str(ROOT))
    from shared import env_guard
    ok, detail = env_guard.check_driver()
    if not ok:
        print(f"[preflight] FAIL PostgreSQL driver cannot be loaded ({detail}): RC {RC_ENV_BLOCKED}, nothing was run")
        env_guard.record_block(env_guard.DEFAULT_STATE_DIR, "p1p2_state.py preflight", detail)
        return RC_ENV_BLOCKED
    _load_dotenv()
    try:
        import shutil
        free = shutil.disk_usage(str(ROOT)).free / 1e9
    except OSError:
        free = None

    def _connect():
        sys.path.insert(0, str(ROOT))
        from shared.db import get_connection
        return get_connection()

    try:
        from shared.governance.run_identity import code_integrity
        code_state = code_integrity(ROOT)
    except Exception as exc:                                     # noqa: BLE001 -- a warning source, never a reason to stop
        code_state = {"ok": False, "detail": f"code state unavailable ({type(exc).__name__})"}
    results = preflight_checks(os.environ, _connect, free, code_state)
    for level, msg in results:
        print(f"[preflight] {level:<4} {msg}")
    return RC_PREFLIGHT_FAILED if any(lv == _FAIL for lv, _ in results) else RC_OK


# ── db-up (reliability plan B2: a scheduled launcher brings the live database up by itself) ───────────────
# The live Postgres runs in Docker inside the WSL2 distro, which stops (and stops its containers) when no `wsl` process is attached,
# and is not started at all until the user logs on. The monthly tasks found it down after a sleep with nobody there to type the
# keepalive. db-up starts the same keepalive the logon task starts (`wsl.exe -d <distro> -e sleep infinity`, detached, so it outlives
# the launcher) and waits for the database: the containers restart by themselves when the distro boots.
WSL_DISTRO = "Ubuntu"                   # FONDOS_WSL_DISTRO overrides
DB_WAKE_SECONDS = 300                   # distro cold boot + Docker + Postgres recovery; FONDOS_DB_WAKE_SECONDS overrides (the tests)
DB_WAKE_INTERVAL = 5


def _db_answers(connect) -> "tuple[bool, str]":
    try:
        conn = connect()
        try:
            conn.execute("SELECT 1").fetchone()
        finally:
            conn.close()
        return True, ""
    except Exception as exc:                                     # noqa: BLE001 -- any failure means "not up yet"
        return False, f"{type(exc).__name__}: {str(exc)[:120]}"


def wait_for_db(connect, start_keepalive, timeout: float, interval: float, sleep=None, clock=None) -> "tuple[bool, int, str]":
    """(up, polls, last error). Pure over its callables (R-7): one probe; if the database does not answer, start_keepalive() ONCE, then
    a probe every `interval` seconds until it answers or `timeout` seconds have passed."""
    import time
    sleep, clock = sleep or time.sleep, clock or time.monotonic
    up, err = _db_answers(connect)
    if up:
        return True, 0, ""
    start_keepalive()
    t0, polls = clock(), 0
    while clock() - t0 < timeout:
        sleep(interval)
        polls += 1
        up, err = _db_answers(connect)
        if up:
            return True, polls, ""
    return False, polls, err


def start_wsl_keepalive(exe: str, distro: str) -> None:
    """Start `exe -d distro -e sleep infinity` in its own hidden process group, out of the launcher's job when Windows allows it,
    so the distro (and the database) stays up after the launcher ends, like the logon keepalive task."""
    import subprocess
    base = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)
    cmd = [exe, "-d", distro, "-e", "sleep", "infinity"]
    io = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
    try:
        subprocess.Popen(cmd, creationflags=base | getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0), **io)
    except OSError:                                              # the task's job forbids breakaway: it still keeps the distro up while the launcher runs
        subprocess.Popen(cmd, creationflags=base, **io)


def run_db_up() -> int:
    """Prints one line; RC_OK when the database answers (at once or after the wake), RC_PREFLIGHT_FAILED when it is still down."""
    sys.path.insert(0, str(ROOT))
    from shared import env_guard
    ok, detail = env_guard.check_driver()
    if not ok:
        print(f"[db-up] FAIL PostgreSQL driver cannot be loaded ({detail}): RC {RC_ENV_BLOCKED}")
        return RC_ENV_BLOCKED
    _load_dotenv()
    exe = os.environ.get("FONDOS_WSL_EXE") or "wsl.exe"
    distro = os.environ.get("FONDOS_WSL_DISTRO") or WSL_DISTRO
    timeout = float(os.environ.get("FONDOS_DB_WAKE_SECONDS") or DB_WAKE_SECONDS)
    interval = min(DB_WAKE_INTERVAL, max(timeout / 10, 0.1))
    os.environ.setdefault("PGCONNECT_TIMEOUT", "10")             # libpq: a probe during the distro's boot must not hang (this process only)

    def _connect():
        from shared.db import get_connection
        return get_connection()

    started = []
    up, polls, err = wait_for_db(_connect, lambda: started.append(start_wsl_keepalive(exe, distro)), timeout, interval)
    if up and not started:
        print("[db-up] OK   database reachable")
    elif up:
        print(f"[db-up] OK   database was down: started the WSL keepalive ({distro}) and it answered after {polls} probe(s)")
    else:
        print(f"[db-up] FAIL database still unreachable {timeout:.0f}s after starting the WSL keepalive ({distro}): {err}")
    return RC_OK if up else RC_PREFLIGHT_FAILED


# ── heartbeat (reliability plan B2, owner choice 2026-12-03: an external dead-man ping service) ───────────────────────
# A PC that is asleep or off cannot report that a run never started, so the check lives OUTSIDE it: each scheduled job pings its own
# URL (a healthchecks.io-style check that expects one ping a day and emails the owner when it does not arrive). OFF while the job has no
# FONDOS_HEARTBEAT_URL_<NAME> in .env. The ping carries no data (no body, no ISIN, no figure): the URL and the outcome only.
HEARTBEAT_ENV_PREFIX = "FONDOS_HEARTBEAT_URL_"
HEARTBEAT_TIMEOUT = 10
RC_BUSY = 105                           # another cycle holds the lock: retried the next day; recorded (/log) but not a success


def heartbeat_kind(rc: int, waiting: bool) -> str:
    """'success' for a normal run, a day with nothing to do or a day waiting for the month-end close; 'log' when another cycle held the
    lock (recorded, the check's timer keeps running); 'fail' for anything else (a failed step, stale data, a missing DRAFT, report or audit)."""
    if rc == RC_OK or waiting:
        return "success"
    return "log" if rc == RC_BUSY else "fail"


def heartbeat_url(base: str, kind: str) -> str:
    """The healthchecks.io ping convention: the URL itself = success, `/fail`, `/log`."""
    return base if kind == "success" else base.rstrip("/") + "/" + kind


def send_heartbeat(name: str, rc: int, waiting: bool, environ=None, opener=None) -> str:
    """One GET to the job's URL; returns a one-line note. Never raises: a ping that cannot be sent never changes a launcher's result."""
    environ = os.environ if environ is None else environ
    base = (environ.get(HEARTBEAT_ENV_PREFIX + name.upper()) or "").strip()
    if not base:
        return f"[heartbeat] OFF for {name} (no {HEARTBEAT_ENV_PREFIX}{name.upper()} in .env)"
    kind = heartbeat_kind(rc, waiting)
    try:
        if opener is None:
            from urllib.request import urlopen as opener
        with opener(heartbeat_url(base, kind), timeout=HEARTBEAT_TIMEOUT) as resp:
            resp.read(64)
        return f"[heartbeat] {name}: {kind} sent (rc {rc})"
    except Exception as exc:                                     # noqa: BLE001 -- best-effort by design
        return f"[heartbeat] {name}: {kind} NOT sent ({type(exc).__name__}); the external check alerts by itself if pings stop"


def calc_version(path: Path | None = None) -> str | None:
    """P2's CALC_VERSION, read from the source text (no heavy import). The one reader lives in shared/governance/run_identity.py
    (FND-0263: the audit manifest records it too, P#11); None when the file or the constant cannot be found."""
    sys.path.insert(0, str(ROOT))
    from shared.governance.run_identity import calc_version as _calc_version
    return _calc_version(path)


# ── best-effort telemetry ────────────────────────────────────────────────────────────────────────

def _seconds(start: str, end: str) -> int | None:
    try:
        a = datetime.strptime(start, "%H%M%S")
        b = datetime.strptime(end, "%H%M%S")
    except ValueError:
        return None
    diff = int((b - a).total_seconds())
    return diff if diff >= 0 else diff + 86400          # crossed midnight


def log_event(status: str, message: str) -> bool:
    """One ingestion_log row (step='P1P2_ORCH'). Best-effort: returns False and prints on failure."""
    try:
        sys.path.insert(0, str(ROOT))
        sys.path.insert(0, str(ROOT / "proyecto1"))
        from shared.db import get_connection
        from core.fund_writer import log_ingestion
        conn = get_connection()
        try:
            log_ingestion(conn, None, "P1P2_ORCH", status, message[:500])
            conn.commit()
        finally:
            conn.close()
        return True
    except Exception as exc:                            # never change an exit code for telemetry
        print(f"[p1p2_state] telemetry row skipped: {type(exc).__name__}: {exc}", file=sys.stderr)
        return False


def report_failure(step: int, rc: int, secs: int | None) -> None:
    """Open (or update, within 24 h) a backlog ticket for a failed step. Inert without
    FONDOS_BACKLOG_PG_DSN; best-effort like everything here."""
    try:
        sys.path.insert(0, str(ROOT))
        import shared.config  # noqa: F401  (loads .env, so FONDOS_BACKLOG_PG_DSN is visible)
        from shared.backlog_client import report_incident
        report_incident(
            object_name=f"P1P2_runCycle.bat PASO {step} ({STEP_NAMES.get(step, '?')})",
            scenario_description=(f"PASO {step} ({STEP_NAMES.get(step, '?')}) failed with RC={rc}"
                                  + (f" after {secs}s" if secs is not None else "")
                                  + ". See the step's log under proyecto1/log or proyecto2/log."),
        )
    except Exception as exc:
        print(f"[p1p2_state] backlog incident skipped: {type(exc).__name__}: {exc}", file=sys.stderr)


# ── CLI ──────────────────────────────────────────────────────────────────────────────────────────

def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("check")
    c.add_argument("--from", dest="from_step", type=int, default=None)
    c.add_argument("--from-any", action="store_true")

    w = sub.add_parser("write")
    w.add_argument("--result", choices=("OK", "FAILED"), required=True)
    w.add_argument("--failed-step", type=int, default=0)
    w.add_argument("--stamp", required=True)
    w.add_argument("--from-any-used", action="store_true")
    w.add_argument("--baseline-id", default="")

    sub.add_parser("baseline")
    sub.add_parser("last-result")

    r = sub.add_parser("restore-point")
    r.add_argument("--stamp", required=True)

    sub.add_parser("preflight")
    sub.add_parser("db-up")
    hb = sub.add_parser("heartbeat")
    hb.add_argument("--name", required=True)
    hb.add_argument("--rc", type=int, required=True)
    hb.add_argument("--waiting", action="store_true")
    sub.add_parser("calc-version")

    s = sub.add_parser("step")
    s.add_argument("--step", type=int, required=True)
    s.add_argument("--rc", type=int, required=True)
    s.add_argument("--start", default="")
    s.add_argument("--end", default="")
    s.add_argument("--from-any-used", action="store_true")

    try:
        args = ap.parse_args(argv)
    except SystemExit:
        return RC_BAD_ARGS

    if args.cmd == "check":
        rc, msg = check(args.from_step, args.from_any)
        if msg:
            print(msg)
        if rc == RC_OK and args.from_any and args.from_step is not None:
            # durable, queryable record of a guard bypass (the orchestration log has it too)
            log_event("FROM_ANY", f"--from-any --from {args.from_step} at {datetime.now():%Y%m%d_%H%M%S}")
        return rc
    if args.cmd == "write":
        write_state(args.result, args.failed_step, args.stamp, args.from_any_used,
                    baseline_id=args.baseline_id)
        return RC_OK
    if args.cmd == "last-result":
        state = read_state()
        print(state["LAST_RESULT"] if state else "NONE")
        return RC_OK
    if args.cmd == "baseline":
        state = read_state()
        print(state["BASELINE_RUN_ID"] if state else "")
        return RC_OK
    if args.cmd == "restore-point":
        create_restore_point(args.stamp)                 # best-effort: never fails the launcher
        return RC_OK
    if args.cmd == "preflight":
        return run_preflight()
    if args.cmd == "db-up":
        return run_db_up()
    if args.cmd == "heartbeat":
        _load_dotenv()
        print(send_heartbeat(args.name, args.rc, args.waiting))
        return RC_OK
    if args.cmd == "calc-version":
        print(calc_version() or "")                     # empty = not found: the launcher skips what needs it
        return RC_OK
    # step: telemetry row (+ backlog ticket on failure); never fails the launcher
    secs = _seconds(args.start, args.end)
    status = "STEP_OK" if args.rc == 0 else "STEP_FAILED"
    msg = f"PASO {args.step} rc={args.rc}" + (f" secs={secs}" if secs is not None else "")
    if args.from_any_used:
        msg += " from-any"
    log_event(status, msg)
    if args.rc != 0:
        report_failure(args.step, args.rc, secs)
    return RC_OK


if __name__ == "__main__":
    sys.exit(main())
