"""
tests/test_p1p2_state.py — the resume guard and run telemetry of P1P2_runCycle.bat.

The logic lives in scripts/launch/p1p2_state.py precisely so it can be tested here without running
any real step: pure pytest, no database, runs on any OS. Telemetry is best-effort; the tests prove
it never changes an exit code.
"""
from __future__ import annotations

import importlib.util
import os
from pathlib import Path

import pytest

_SPEC = importlib.util.spec_from_file_location(
    "p1p2_state", Path(__file__).resolve().parent.parent / "scripts" / "launch" / "p1p2_state.py")
st = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(st)


@pytest.fixture()
def path(tmp_path, monkeypatch):
    p = tmp_path / "sub" / "P1P2_runCycle.state"
    monkeypatch.setenv("P1P2_STATE_FILE", str(p))
    return p


def _seed(path, result="FAILED", step=3, from_any=0, stamp="20260926_101500"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"LAST_RESULT={result}\nFAILED_STEP={step}\nSTAMP={stamp}\nLAST_FROM_ANY={from_any}\n")


# ─── write: the success path, the keys, atomicity ────────────────────────────────────────────────

def test_write_ok_produces_the_expected_keys(path):
    st.write_state("OK", 0, "20260926_120000", False)
    assert path.read_text() == ("LAST_RESULT=OK\nFAILED_STEP=0\nSTAMP=20260926_120000\nLAST_FROM_ANY=0\n"
                                "BASELINE_RUN_ID=\n")
    assert st.read_state(path) == {"LAST_RESULT": "OK", "FAILED_STEP": 0,
                                   "STAMP": "20260926_120000", "LAST_FROM_ANY": 0, "BASELINE_RUN_ID": ""}


def test_write_failed_records_the_failed_step_and_from_any(path):
    st.write_state("FAILED", 2, "20260926_120000", True)
    s = st.read_state(path)
    assert s["LAST_RESULT"] == "FAILED" and s["FAILED_STEP"] == 2 and s["LAST_FROM_ANY"] == 1


def test_write_replaces_atomically_and_leaves_no_temp_files(path):
    _seed(path, step=1)
    st.write_state("OK", 0, "S", False)
    assert st.read_state(path)["LAST_RESULT"] == "OK"
    assert [p.name for p in path.parent.iterdir()] == [path.name]


def test_a_failed_write_leaves_the_previous_state_untouched(path, monkeypatch):
    _seed(path, step=2)
    before = path.read_text()
    monkeypatch.setattr(st.os, "replace", lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError):
        st.write_state("OK", 0, "S", False)
    assert path.read_text() == before
    assert [p.name for p in path.parent.iterdir()] == [path.name]      # temp file cleaned up


# ─── read: fail closed ───────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("content", [
    "", "garbage", "LAST_RESULT=MAYBE\nFAILED_STEP=1\n", "LAST_RESULT=FAILED\nFAILED_STEP=x\n",
    "LAST_RESULT=FAILED\n",
])
def test_unreadable_or_malformed_state_reads_as_none(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)
    assert st.read_state(path) is None


def test_missing_state_reads_as_none(path):
    assert st.read_state(path) is None


# ─── check: plain runs ───────────────────────────────────────────────────────────────────────────

def test_plain_run_is_allowed_with_no_state_and_creates_no_content(path):
    rc, msg = st.check(None, False)
    assert rc == st.RC_OK and msg == ""
    assert path.exists() and path.read_text() == ""          # writability probe only


def test_plain_run_warns_once_about_a_previous_from_any(path):
    _seed(path, result="OK", step=0, from_any=1)
    rc, msg = st.check(None, False)
    assert rc == st.RC_OK and "--from-any" in msg
    st.write_state("OK", 0, "S2", False)                        # the run writes its own flag: cleared
    assert st.check(None, False) == (st.RC_OK, "")


def test_unwritable_state_path_aborts_before_the_run(tmp_path, monkeypatch):
    blocker = tmp_path / "a_file"
    blocker.write_text("x")
    monkeypatch.setenv("P1P2_STATE_FILE", str(blocker / "child" / "state"))   # parent is a file
    rc, msg = st.check(None, False)
    assert rc == st.RC_NOT_WRITABLE and "cannot write the state file" in msg


# ─── check: --from N ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("failed, n, allowed", [
    (3, 3, True), (3, 2, True), (3, 1, True),      # the failed step or earlier
    (3, 4, False),                                  # later than the failed step: refused
    (1, 3, False), (1, 1, True), (4, 4, True), (4, 3, True),
])
def test_from_n_is_allowed_only_at_or_before_the_failed_step(path, failed, n, allowed):
    _seed(path, step=failed)
    rc, msg = st.check(n, False)
    assert (rc == st.RC_OK) is allowed
    assert allowed or (rc == st.RC_REFUSED and "REFUSED" in msg)


def test_from_n_is_refused_when_the_last_run_was_ok(path):
    _seed(path, result="OK", step=0)
    assert st.check(2, False)[0] == st.RC_REFUSED


def test_from_n_is_refused_fail_closed_when_the_state_file_is_missing(path):
    assert st.check(2, False)[0] == st.RC_REFUSED


def test_from_n_is_refused_when_the_state_file_is_corrupt(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("LAST_RESULT=FAILED\nFAILED_STEP=")
    assert st.check(2, False)[0] == st.RC_REFUSED


@pytest.mark.parametrize("n", [0, 5, 9, -1])
def test_from_n_outside_1_to_4_is_a_usage_error(path, n):
    _seed(path)
    assert st.check(n, False)[0] == st.RC_BAD_ARGS


def test_from_any_bypasses_the_guard_and_says_so(path):
    _seed(path, step=1)
    rc, msg = st.check(4, True)
    assert rc == st.RC_OK and "bypassed" in msg
    assert st.check(4, True, path)[0] == st.RC_OK             # also with no state at all


# ─── CLI wiring and exit codes ───────────────────────────────────────────────────────────────────

def test_cli_check_and_write_round_trip(path):
    assert st.main(["write", "--result", "FAILED", "--failed-step", "2", "--stamp", "S"]) == 0
    assert st.main(["check", "--from", "2"]) == st.RC_OK
    assert st.main(["check", "--from", "3"]) == st.RC_REFUSED
    assert st.main(["write", "--result", "OK", "--stamp", "S2"]) == 0
    assert st.main(["check", "--from", "1"]) == st.RC_REFUSED       # last run OK: nothing to resume


def test_cli_bad_arguments_return_4_not_a_traceback(path):
    assert st.main(["check", "--from", "not-a-number"]) == st.RC_BAD_ARGS
    assert st.main(["frobnicate"]) == st.RC_BAD_ARGS


def test_from_any_writes_a_durable_row_but_never_fails_the_run(path, monkeypatch):
    rows = []
    monkeypatch.setattr(st, "log_event", lambda status, message: rows.append((status, message)) or True)
    assert st.main(["check", "--from", "4", "--from-any"]) == st.RC_OK
    assert rows and rows[0][0] == "FROM_ANY" and "--from 4" in rows[0][1]
    rows.clear()
    assert st.main(["check"]) == st.RC_OK and rows == []          # a plain run writes no such row


def test_step_telemetry_is_best_effort_and_reports_failures(path, monkeypatch, capsys):
    rows, tickets = [], []
    monkeypatch.setattr(st, "log_event", lambda status, message: rows.append((status, message)) or True)
    monkeypatch.setattr(st, "report_failure", lambda step, rc, secs: tickets.append((step, rc, secs)))
    assert st.main(["step", "--step", "1", "--rc", "0", "--start", "093240", "--end", "095217"]) == 0
    assert rows == [("STEP_OK", "PASO 1 rc=0 secs=1177")] and tickets == []
    assert st.main(["step", "--step", "2", "--rc", "3", "--start", "100000", "--end", "100005"]) == 0
    assert rows[-1][0] == "STEP_FAILED" and tickets == [(2, 3, 5)]


def _fake_db_modules(monkeypatch, *, connect_raises: bool):
    """Replace shared.db / core.fund_writer / shared.backlog_client with fakes, so these tests can
    never reach a real database whatever FONDOS_DB_BACKEND / .env say."""
    import sys
    import types
    calls = []

    class FakeConn:
        def commit(self): calls.append("commit")
        def close(self): calls.append("close")

    def get_connection():
        if connect_raises:
            raise RuntimeError("database is down")
        return FakeConn()

    shared_db = types.ModuleType("shared.db"); shared_db.get_connection = get_connection
    writer = types.ModuleType("core.fund_writer")
    writer.log_ingestion = lambda conn, isin, step, status, msg: calls.append((step, status, msg))
    backlog = types.ModuleType("shared.backlog_client")
    backlog.report_incident = lambda **kw: (_ for _ in ()).throw(RuntimeError("backlog down"))
    for name, mod in (("shared.db", shared_db), ("core.fund_writer", writer),
                      ("shared.backlog_client", backlog)):
        monkeypatch.setitem(sys.modules, name, mod)
    return calls


def test_log_event_writes_one_row_through_the_existing_helper(monkeypatch):
    calls = _fake_db_modules(monkeypatch, connect_raises=False)
    assert st.log_event("STEP_OK", "PASO 1 rc=0") is True
    assert ("P1P2_ORCH", "STEP_OK", "PASO 1 rc=0") in calls and "commit" in calls and "close" in calls


def test_telemetry_survives_a_broken_database_and_never_changes_the_exit_code(path, monkeypatch, capsys):
    _fake_db_modules(monkeypatch, connect_raises=True)
    assert st.log_event("STEP_OK", "x") is False
    assert "telemetry row skipped" in capsys.readouterr().err
    # a failed step: the row fails AND the backlog client fails; the launcher still gets exit 0
    assert st.main(["step", "--step", "1", "--rc", "1", "--start", "1", "--end", "2"]) == 0
    assert "backlog incident skipped" in capsys.readouterr().err


def test_seconds_handles_crossing_midnight_and_bad_input():
    assert st._seconds("235900", "000100") == 120
    assert st._seconds("100000", "100230") == 150


# ── restore point (FND-0091) ─────────────────────────────────────────────────────────────────────

def _fake_psycopg_module(monkeypatch, *, connect_raises: bool = False, execute_raises: bool = False):
    """A fake `psycopg` module for create_restore_point(): it does `import psycopg` locally, so
    patching sys.modules["psycopg"] (same technique as _fake_db_modules above) intercepts it without
    the real driver or a real connection."""
    import sys
    import types
    calls = []

    class FakeConn:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            calls.append("exit")
            return False

        def execute(self, sql, params):
            if execute_raises:
                raise RuntimeError("statement failed")
            calls.append((sql, params))

    def connect(dsn):
        calls.append(("connect", dsn))
        if connect_raises:
            raise RuntimeError("connection refused")
        return FakeConn()

    fake = types.ModuleType("psycopg")
    fake.connect = connect
    monkeypatch.setitem(sys.modules, "psycopg", fake)
    return calls


def test_restore_point_skips_without_the_owner_dsn(monkeypatch, capsys):
    monkeypatch.delenv("FONDOS_PG_DSN_OWNER", raising=False)
    assert st.create_restore_point("20260101_000000") is False
    err = capsys.readouterr().err
    assert "restore point skipped" in err and "FONDOS_PG_DSN_OWNER" in err


def test_restore_point_calls_pg_create_restore_point_with_a_stamped_name(monkeypatch):
    monkeypatch.setenv("FONDOS_PG_DSN_OWNER", "postgresql://fondos_owner@localhost/fondos")
    calls = _fake_psycopg_module(monkeypatch)
    assert st.create_restore_point("20260101_000000") is True
    assert ("connect", "postgresql://fondos_owner@localhost/fondos") in calls
    sql, params = next(c for c in calls if isinstance(c, tuple) and c[0] != "connect")
    assert "pg_create_restore_point" in sql
    assert params == ("p1p2_start_20260101_000000",)
    assert "exit" in calls


def test_restore_point_survives_a_broken_connection(monkeypatch, capsys):
    monkeypatch.setenv("FONDOS_PG_DSN_OWNER", "postgresql://fondos_owner@localhost/fondos")
    _fake_psycopg_module(monkeypatch, connect_raises=True)
    assert st.create_restore_point("20260101_000000") is False
    assert "restore point skipped" in capsys.readouterr().err


def test_restore_point_survives_a_failed_statement(monkeypatch, capsys):
    monkeypatch.setenv("FONDOS_PG_DSN_OWNER", "postgresql://fondos_owner@localhost/fondos")
    _fake_psycopg_module(monkeypatch, execute_raises=True)
    assert st.create_restore_point("20260101_000000") is False
    assert "restore point skipped" in capsys.readouterr().err


def test_restore_point_cli_always_exits_0(monkeypatch):
    monkeypatch.delenv("FONDOS_PG_DSN_OWNER", raising=False)   # skips, but must not fail the launcher
    assert st.main(["restore-point", "--stamp", "20260101_000000"]) == 0
    assert st._seconds("", "100230") is None and st._seconds("xx", "yy") is None


# ─── baseline id (statistical-audit baseline shared with a resumed run) ─────────────────────────

def test_write_stores_the_baseline_id_and_baseline_prints_it(path, capsys):
    st.write_state("FAILED", 2, "S", False, baseline_id="pre_20260926_130000")
    assert st.read_state(path)["BASELINE_RUN_ID"] == "pre_20260926_130000"
    assert st.main(["baseline"]) == st.RC_OK
    assert capsys.readouterr().out.strip() == "pre_20260926_130000"


def test_baseline_is_empty_without_state_or_without_an_id(path, capsys):
    assert st.main(["baseline"]) == st.RC_OK and capsys.readouterr().out.strip() == ""
    st.write_state("OK", 0, "S", False)                       # no baseline id given
    assert st.main(["baseline"]) == st.RC_OK and capsys.readouterr().out.strip() == ""


def test_old_state_files_without_a_baseline_key_still_read(path):
    _seed(path, step=2)                                       # the format written before this key existed
    s = st.read_state(path)
    assert s is not None and s["BASELINE_RUN_ID"] == ""


def test_cli_write_accepts_the_baseline_flag(path):
    assert st.main(["write", "--result", "FAILED", "--failed-step", "3", "--stamp", "S",
                    "--baseline-id", "pre_X"]) == 0
    assert st.read_state(path)["BASELINE_RUN_ID"] == "pre_X"


# ─── .env is loaded before the restore point gives up (the 2026-10-03 cycle skipped it) ──────────

def test_restore_point_loads_the_dotenv_when_the_owner_dsn_is_not_in_the_environment(monkeypatch):
    monkeypatch.delenv("FONDOS_PG_DSN_OWNER", raising=False)
    calls = _fake_psycopg_module(monkeypatch)

    def fake_load():                                   # what importing shared.config does with the .env
        monkeypatch.setenv("FONDOS_PG_DSN_OWNER", "postgresql://fondos_owner@localhost/fondos")

    monkeypatch.setattr(st, "_load_dotenv", fake_load)
    assert st.create_restore_point("20260101_000000") is True
    assert ("connect", "postgresql://fondos_owner@localhost/fondos") in calls


def test_restore_point_does_not_reload_the_dotenv_when_the_dsn_is_already_set(monkeypatch):
    monkeypatch.setenv("FONDOS_PG_DSN_OWNER", "postgresql://fondos_owner@localhost/fondos")
    _fake_psycopg_module(monkeypatch)
    monkeypatch.setattr(st, "_load_dotenv", lambda: pytest.fail("the real environment must win"))
    assert st.create_restore_point("20260101_000000") is True


# ─── preflight ───────────────────────────────────────────────────────────────────────────────────

class _OkConn:
    closed = False

    def execute(self, sql):
        assert sql == "SELECT 1"
        return self

    def fetchone(self):
        return (1,)

    def close(self):
        self.closed = True


def _levels(results):
    return [lv for lv, _ in results]


def test_preflight_all_green():
    conn = _OkConn()
    res = st.preflight_checks({"FONDOS_PG_DSN_OWNER": "x", "FRED_API_KEY": "k"}, lambda: conn, 100.0)
    assert _levels(res) == ["OK", "OK", "OK", "OK"]
    assert conn.closed, "the probe connection must be closed"


def test_preflight_a_dead_database_is_blocking_and_points_at_the_wsl_keepalive():
    def boom():
        raise ConnectionError("timeout expired")

    res = st.preflight_checks({"FONDOS_PG_DSN_OWNER": "x", "FRED_API_KEY": "k"}, boom, 100.0)
    level, msg = res[0]
    assert level == "FAIL" and "ConnectionError" in msg and "sleep infinity" in msg


def test_preflight_missing_owner_dsn_or_fred_key_only_warn():
    res = st.preflight_checks({}, lambda: _OkConn(), 100.0)
    assert _levels(res) == ["OK", "WARN", "WARN", "OK"]
    assert "restore point" in res[1][1] and "spread_hy" in res[2][1]


@pytest.mark.parametrize("free,level", [(1.0, "WARN"), (None, "WARN"), (5.0, "OK")])
def test_preflight_disk_space_is_only_ever_a_warning(free, level):
    res = st.preflight_checks({"FONDOS_PG_DSN_OWNER": "x", "FRED_API_KEY": "k"}, lambda: _OkConn(), free)
    assert res[-1][0] == level


def test_preflight_exit_code_is_104_only_for_a_blocking_failure(monkeypatch, capsys):
    monkeypatch.setattr(st, "_load_dotenv", lambda: None)
    monkeypatch.setattr(st, "preflight_checks", lambda *a, **k: [("OK", "a"), ("WARN", "b")])
    assert st.run_preflight() == 0
    monkeypatch.setattr(st, "preflight_checks", lambda *a, **k: [("FAIL", "db"), ("WARN", "b")])
    assert st.run_preflight() == st.RC_PREFLIGHT_FAILED == 104
    out = capsys.readouterr().out
    assert "[preflight] FAIL" in out and "[preflight] WARN" in out


def test_cli_preflight_returns_its_exit_code(monkeypatch):
    monkeypatch.setattr(st, "run_preflight", lambda: st.RC_PREFLIGHT_FAILED)
    assert st.main(["preflight"]) == 104


# ─── calc-version ────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("line,expected", [
    ('CALC_VERSION: str = "20261004"  # v40 (FND-0196)', "20261004"),
    ("CALC_VERSION = '20260101'", "20260101"),
    ('CALC_VERSION="20250101"', "20250101"),
])
def test_calc_version_reads_the_constant_without_importing_the_pipeline(tmp_path, line, expected):
    f = tmp_path / "run_pipeline.py"
    f.write_text("import nothing_that_exists\n" + line + "\n_OTHER = 1\n", encoding="utf-8")
    assert st.calc_version(f) == expected


def test_calc_version_ignores_mentions_in_comments_and_other_names(tmp_path):
    f = tmp_path / "run_pipeline.py"
    f.write_text('# CALC_VERSION = "11111111"\nOLD_CALC_VERSION = "22222222"\n', encoding="utf-8")
    assert st.calc_version(f) is None


def test_calc_version_is_none_for_a_missing_file(tmp_path):
    assert st.calc_version(tmp_path / "nope.py") is None


def test_calc_version_matches_the_real_pipeline():
    v = st.calc_version()
    assert v and v.isdigit() and len(v) == 8


def test_cli_calc_version_prints_it_and_never_fails(monkeypatch, capsys):
    monkeypatch.setattr(st, "calc_version", lambda path=None: "20261004")
    assert st.main(["calc-version"]) == 0
    assert capsys.readouterr().out.strip() == "20261004"
    monkeypatch.setattr(st, "calc_version", lambda path=None: None)
    assert st.main(["calc-version"]) == 0
    assert capsys.readouterr().out.strip() == ""


# ─── last-result (P1P2P3_runCycle.bat --only-p3 refuses to build P3 on a cycle that did not finish OK) ─────

def test_last_result_reports_how_the_last_cycle_ended(path, capsys):
    assert st.main(["last-result"]) == st.RC_OK and capsys.readouterr().out.strip() == "NONE"       # no state at all
    _seed(path, result="FAILED", step=2)
    assert st.main(["last-result"]) == st.RC_OK and capsys.readouterr().out.strip() == "FAILED"
    _seed(path, result="OK", step=0)
    assert st.main(["last-result"]) == st.RC_OK and capsys.readouterr().out.strip() == "OK"


def test_last_result_of_a_corrupt_state_is_none_not_ok(path, capsys):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("garbage")
    assert st.main(["last-result"]) == st.RC_OK and capsys.readouterr().out.strip() == "NONE"


# ── db-up (reliability plan B2) ──────────────────────────────────────────────────────────────────────────────
class _DbConn:
    def execute(self, sql): return self
    def fetchone(self): return (1,)
    def close(self): pass


def _connector(fail_times):
    calls = {"n": 0}

    def connect():
        calls["n"] += 1
        if calls["n"] <= fail_times:
            raise ConnectionError("refused")
        return _DbConn()
    return connect, calls


class _Clock:
    def __init__(self): self.t = 0.0
    def __call__(self): return self.t
    def sleep(self, s): self.t += s


def test_db_up_does_nothing_when_the_database_answers():
    connect, _ = _connector(0)
    started = []
    assert st.wait_for_db(connect, lambda: started.append(1), 60, 5) == (True, 0, "")
    assert started == []                                           # no keepalive started


def test_db_up_starts_the_keepalive_once_and_waits_for_the_database():
    connect, calls = _connector(4)                                 # first probe + 3 polls fail, the 4th poll answers
    started, clock = [], _Clock()
    up, polls, err = st.wait_for_db(connect, lambda: started.append(1), 60, 5, sleep=clock.sleep, clock=clock)
    assert (up, polls, err) == (True, 4, "") and started == [1] and calls["n"] == 5


def test_db_up_gives_up_after_the_timeout_with_the_last_error():
    connect, _ = _connector(10 ** 6)
    started, clock = [], _Clock()
    up, polls, err = st.wait_for_db(connect, lambda: started.append(1), 20, 5, sleep=clock.sleep, clock=clock)
    assert up is False and polls == 4 and err.startswith("ConnectionError") and started == [1]


def test_the_keepalive_is_the_logon_tasks_command_and_falls_back_when_breakaway_is_refused(monkeypatch):
    import subprocess
    seen = []

    def fake_popen(cmd, creationflags=0, **kw):
        seen.append((cmd, creationflags))
        if creationflags & getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0) and len(seen) == 1:
            raise PermissionError("job forbids breakaway")
    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    st.start_wsl_keepalive("wsl.exe", "Ubuntu")
    assert seen[0][0] == ["wsl.exe", "-d", "Ubuntu", "-e", "sleep", "infinity"]
    assert len(seen) == (2 if getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0) else 1)


def test_db_up_is_a_subcommand_with_the_preflight_code_when_down(monkeypatch):
    monkeypatch.setattr(st, "run_db_up", lambda: st.RC_PREFLIGHT_FAILED)
    assert st.main(["db-up"]) == st.RC_PREFLIGHT_FAILED == 104

# ── heartbeat (reliability plan B2: external dead-man ping) ──────────────────────────────────────────────────
@pytest.mark.parametrize("rc, waiting, want", [
    (0, False, "success"), (2, True, "success"),            # a normal run / a day waiting for the month-end close
    (105, False, "log"),                                      # another cycle held the lock: recorded, the check's timer keeps running
    (2, False, "fail"), (5, False, "fail"), (6, False, "fail"), (104, False, "fail"),
])
def test_what_a_run_reports_to_the_dead_man_check(rc, waiting, want):
    assert st.heartbeat_kind(rc, waiting) == want


def test_the_ping_urls_follow_the_healthchecks_convention():
    base = "https://hc-ping.com/abc"
    assert [st.heartbeat_url(base, k) for k in ("success", "fail", "log")] == [base, base + "/fail", base + "/log"]
    assert st.heartbeat_url(base + "/", "fail") == base + "/fail"


class _Resp:
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def read(self, n): return b"OK"


def test_the_heartbeat_is_off_without_a_url_and_sends_no_data():
    sent = []
    assert "OFF" in st.send_heartbeat("P3_MONTHLY_DRAFT", 0, False, environ={}, opener=lambda *a, **k: sent.append(a))
    assert sent == []
    note = st.send_heartbeat("P3_MONTHLY_DRAFT", 5, False, environ={"FONDOS_HEARTBEAT_URL_P3_MONTHLY_DRAFT": "https://x/u"},
                             opener=lambda url, timeout: sent.append((url, timeout)) or _Resp())
    assert sent == [("https://x/u/fail", st.HEARTBEAT_TIMEOUT)] and "fail sent" in note     # a bare GET: the URL is all it carries


def test_a_ping_that_cannot_be_sent_never_raises():
    def boom(url, timeout):
        raise OSError("network down")
    note = st.send_heartbeat("P1P2_MONTHLY_REFRESH", 0, False, environ={"FONDOS_HEARTBEAT_URL_P1P2_MONTHLY_REFRESH": "https://x/u"}, opener=boom)
    assert "NOT sent" in note


def test_heartbeat_is_a_subcommand_that_always_exits_0(monkeypatch):
    monkeypatch.setattr(st, "send_heartbeat", lambda *a, **k: "[heartbeat] stub")
    monkeypatch.setattr(st, "_load_dotenv", lambda: None)
    assert st.main(["heartbeat", "--name", "P3_MONTHLY_DRAFT", "--rc", "7"]) == 0