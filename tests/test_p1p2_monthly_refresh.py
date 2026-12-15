"""FND-0448: the scheduled monthly P1+P2 cycle (the NAV refresh of the monthly DRAFT-only build). The window and freshness rule and the record
(scripts/launch/p1p2_monthly_refresh.py), and the limits of the owner's standing order of 2026-11-26 (ingestion and calculation only): the chain never
promotes, never syncs or retires KIIDs. FND-0451: a cycle that loaded NAV and died before the P2 calculation is retried. FND-0452: while this month has no DRAFT the refresh also acts outside
the window. No database: fake connections only (R-7)."""
from __future__ import annotations

import json
import math
import re
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts" / "launch"))
import p1p2_monthly_refresh as M  # noqa: E402

LAUNCH = ROOT / "scripts" / "launch"
LIMITS = {"nav_p10": 14, "harvest": 45, "macro_market": 45, "macro_release": 100}


@pytest.fixture(autouse=True)
def _no_real_backup_logs(monkeypatch):
    """FND-0488: run_overdue also reads this PC's backup logs; the tests of the monthly lines must not depend on when D: was last connected."""
    monkeypatch.setattr(M, "backup_lines", lambda now: [])


# --------------------------------------------------------------------------------------------------------------------------------------- pure
@pytest.mark.parametrize("day, want", [(1, False), (24, False), (25, True), (28, True), (30, True)])
def test_the_window_opens_on_day_25_and_runs_to_the_end_of_the_month(day, want):
    assert M.in_window(date(2026, 11, day)) is want


@pytest.mark.parametrize("today, want", [
    (date(2026, 11, 26), date(2026, 12, 4)),
    (date(2026, 12, 31), date(2027, 1, 4)),           # year end
    (date(2027, 1, 25), date(2027, 2, 4)),
    (date(2027, 2, 28), date(2027, 3, 4)),
])
def test_the_judge_day_is_the_last_retry_day_of_the_next_build(today, want):
    assert M.judge_day(today) == want


def test_the_judge_day_follows_the_build_retry_days():
    assert M.judge_day(date(2026, 11, 26)).day == 1 + M.BUILD_RETRY_DAYS


def test_stale_reasons_use_the_gate_limits_on_the_judge_day():
    on = date(2026, 12, 4)
    assert M.stale_reasons({"nav_p10": date(2026, 11, 20), "harvest": date(2026, 11, 21)}, LIMITS, on) == []        # age 14 = the limit passes
    got = M.stale_reasons({"nav_p10": date(2026, 11, 19), "harvest": date(2026, 11, 21)}, LIMITS, on)
    assert len(got) == 1 and got[0].startswith("nav_p10")                                                            # age 15 > 14
    got = M.stale_reasons({"nav_p10": date(2026, 11, 25), "harvest": date(2026, 10, 19)}, LIMITS, on)
    assert len(got) == 1 and got[0].startswith("harvest")                                                            # age 46 > 45


def test_a_missing_date_is_stale():
    assert len(M.stale_reasons({}, LIMITS, date(2026, 12, 4))) == 2


@pytest.mark.parametrize("rc, reasons, want", [
    (0, [], ("OK", 0)),
    (0, ["nav_p10 ..."], ("STALE", M.EXIT_STILL_STALE)),
    (3, [], ("FAILED", 0)),
    (107, ["nav_p10 ..."], ("FAILED", 0)),
])
def test_outcome(rc, reasons, want):
    assert M.outcome(rc, reasons) == want


def test_the_helpers_codes_stay_in_the_tool_range_and_apart():
    codes = (M.EXIT_NOTHING_TO_DO, M.EXIT_STILL_STALE)
    assert len(set(codes)) == 2 and all(1 <= c <= 99 for c in codes)
    import p3_monthly_draft as D
    assert M.EXIT_STILL_STALE not in (D.EXIT_CAPTURED, D.EXIT_NOT_CAPTURED)


def test_the_limits_are_the_p3_gates_own():
    from shared.config import P3_FRESHNESS_MAX_AGE_DAYS
    assert all(name in P3_FRESHNESS_MAX_AGE_DAYS for name in M.CHECKS)


def test_newest_dates_uses_the_gates_own_percentile(monkeypatch):
    from proyecto3.src import data_freshness as F
    navs = [date(2026, 11, d) for d in range(1, 21)]                  # p10 of these is the gate's quantile, not a second copy
    monkeypatch.setattr(F, "load_freshness_inputs", lambda conn: (navs, "20261121_101500", None))
    got = M.newest_dates(object(), date(2026, 11, 26))
    from shared.config import P3_NAV_UNIVERSE_PERCENTILE
    want = F.evaluate_freshness(navs, {}, "20261121_101500", date(2026, 11, 26), LIMITS, P3_NAV_UNIVERSE_PERCENTILE, ())
    assert got["nav_p10"] == next(c.newest for c in want if c.name == "nav_p10")
    assert got["harvest"] == date(2026, 11, 21)


# ---------------------------------------------------------------------------------------------------------------------------- main, faked
class _Conn:
    def __init__(self): self.sql, self.commits, self.closed = [], 0, False
    def execute(self, sql, params=()): self.sql.append((sql, params))
    def commit(self): self.commits += 1
    def close(self): self.closed = True


def _t(hour, day=20):
    return datetime(2026, 11, day, hour, 0, tzinfo=timezone.utc)


@pytest.fixture()
def fake(monkeypatch):
    state = {"today": date(2026, 11, 26), "newest": {}, "conn": _Conn(), "captured": True, "stamps": (_t(8), _t(21))}
    monkeypatch.setattr(M, "newest_dates", lambda conn, today: state["newest"])
    monkeypatch.setattr(M, "draft_captured", lambda conn, now: state["captured"])
    monkeypatch.setattr(M, "p2_stamps", lambda conn: state["stamps"])
    import shared.db
    monkeypatch.setattr(shared.db, "get_connection", lambda: state["conn"])

    class _Frozen(datetime):
        @classmethod
        def now(cls, tz=None):
            d = state["today"]
            return datetime(d.year, d.month, d.day, 12, 0, tzinfo=timezone.utc)

        def astimezone(self, tz=None):
            return self
    monkeypatch.setattr(M, "datetime", _Frozen)
    return state


def test_status_outside_the_window_with_the_month_captured_has_nothing_to_do(fake):
    fake["today"] = date(2026, 11, 10)
    fake["newest"] = {}                                   # even with no data at all
    assert M.main(["status"]) == M.EXIT_NOTHING_TO_DO
    assert fake["conn"].closed and not fake["conn"].sql


def test_status_in_the_window_with_stale_nav_says_run(fake):
    fake["newest"] = {"nav_p10": date(2026, 11, 19), "harvest": date(2026, 11, 21)}
    assert M.main(["status"]) == 0
    assert fake["conn"].closed and not fake["conn"].sql


def test_status_in_the_window_with_fresh_data_says_nothing_to_do(fake):
    fake["newest"] = {"nav_p10": date(2026, 11, 24), "harvest": date(2026, 11, 25)}
    assert M.main(["status"]) == M.EXIT_NOTHING_TO_DO


@pytest.mark.parametrize("rc, nav, want_status, want_exit", [
    (0, date(2026, 11, 24), "OK", 0),
    (0, date(2026, 11, 19), "STALE", 0),                   # day 26, DRAFT captured: an early STALE is recorded and muted
    (104, date(2026, 11, 19), "FAILED", 0),
])
def test_record_writes_one_row_with_the_outcome(fake, rc, nav, want_status, want_exit):
    fake["newest"] = {"nav_p10": nav, "harvest": date(2026, 11, 25)}
    assert M.main(["record", "--rc", str(rc)]) == want_exit
    (sql, params), = fake["conn"].sql
    assert sql.lstrip().upper().startswith("INSERT INTO INGESTION_LOG") and fake["conn"].commits == 1
    step, status, message = params
    assert (step, status) == ("P1P2_MONTHLY_REFRESH", want_status)
    body = json.loads(message)
    assert body["cycle_rc"] == rc and body["judge_day"] == "2026-12-04" and body["v"] == M.ROW_VERSION


# ------------------------------------------------------------------------- the standing order: ingestion and calculation only
def _code(name: str) -> list:
    return [ln for ln in (LAUNCH / name).read_text(encoding="ascii", errors="replace").splitlines() if not ln.lstrip().startswith("::")]


def test_the_monthly_refresh_never_syncs_or_retires_kiids_and_never_promotes():
    code = "\n".join(_code("P1P2_monthlyRefresh.bat"))
    for forbidden in ("--harvest-sync", "--harvest-retire", "promote", "--from-any", "--force"):
        assert forbidden not in code, forbidden


def test_the_monthly_refresh_runs_the_p1p2_cycle_with_its_defaults_and_records_after_it():
    text = (LAUNCH / "P1P2_monthlyRefresh.bat").read_text(encoding="ascii")
    calls = list(re.finditer(r'^call "%LAUNCH%\\P1P2_runCycle\.bat"\s*$', text, re.M))
    assert len(calls) == 1, "the cycle is called once, with its defaults (no argument)"
    status, record = text.index("p1p2_monthly_refresh.py status"), text.index("p1p2_monthly_refresh.py record --rc")
    assert status < calls[0].start() < record


def test_the_p1p2_cycle_does_not_sync_or_retire_kiids_by_default():
    """The harvest's --sync / --retire-orphans reach the harvest only behind the cycle's explicit flags, which the monthly refresh never passes."""
    code = _code("P1P2_runCycle.bat")
    sets = [ln.strip() for ln in code if re.search(r'set "HARVEST_ARGS=.*(--sync|--retire-orphans)', ln)]
    assert sets and all(re.match(r"if defined FLAG_harvest_(sync|retire) set ", ln) for ln in sets), sets


REG = ROOT / "scripts" / "mnt" / "sched" / "register_monthly_cycle_tasks.ps1"


def test_the_registration_names_the_task_the_ticket_probes_and_runs_the_monthly_refresh():
    text = REG.read_text(encoding="utf-8")
    assert "Name = 'FondosP1P2MonthlyRefresh'; Bat = 'P1P2_monthlyRefresh.bat'" in text     # task_ok condition of FND-0448
    assert "c:\\desarrollo" not in text.lower(), "the repo path is derived from the script's own location"
    assert "-WakeToRun" in text, "plan B2: the monthly tasks wake the machine from sleep (11-29 and 12-01 were missed asleep)"


@pytest.mark.parametrize("bat", ["P1P2_monthlyRefresh.bat", "P3_monthlyDraft.bat"])
def test_each_scheduled_launcher_brings_the_database_up_before_its_status(bat):
    text = (LAUNCH / bat).read_text(encoding="ascii")
    assert text.index('call "%COMMON%" :db_up') < text.rindex(".py status")         # the code line, after the header's mention


# ------------------------------------------------------------------------- FND-0452: this month's build is still missing
@pytest.mark.parametrize("today, captured, want", [
    (date(2026, 12, 25), True, date(2027, 1, 4)),           # in the window: the next build, whatever this month's state
    (date(2026, 12, 25), False, date(2027, 1, 4)),
    (date(2027, 1, 7), True, None),                         # outside, captured
    (date(2027, 1, 7), False, date(2027, 1, 8)),            # outside, missing: tomorrow morning's build must pass
    (date(2027, 1, 24), False, date(2027, 1, 25)),
])
def test_the_day_the_data_must_still_pass_on(today, captured, want):
    assert M.plan_day(today, captured) == want


@pytest.mark.parametrize("today, nav, want", [
    (date(2027, 1, 2), date(2026, 12, 31), M.EXIT_NOTHING_TO_DO),    # the close is loaded and tomorrow's build accepts the data
    (date(2027, 1, 2), date(2026, 12, 23), 0),                       # B3: the gate would accept 12-23, but the December close is not loaded
    (date(2027, 1, 7), date(2026, 12, 23), 0),                       # age 16 on the 8th: refresh instead of waiting for the 25th
])
def test_a_missed_january_build_is_refreshed_outside_the_window(fake, today, nav, want):
    fake["today"], fake["captured"] = today, False
    fake["newest"] = {"nav_p10": nav, "harvest": date(2026, 12, 26)}
    assert M.main(["status"]) == want


# ------------------------------------------------------------------------- FND-0451: NAV loaded, P2 calculation not completed
@pytest.mark.parametrize("nav_write, full_run, stale", [
    (_t(8), _t(21), False),
    (_t(21), _t(8), True),                 # NAV written after the newest full run: the calculation did not complete
    (_t(8), None, True),                   # no full run on record
    (None, _t(8), True),                   # no NAV at all
])
def test_a_p2_run_must_follow_the_newest_nav_write(nav_write, full_run, stale):
    got = M.p2_reasons(nav_write, full_run)
    assert bool(got) is stale and all(r.startswith("p2") for r in got)


def test_fresh_dates_with_an_unfinished_calculation_run_the_cycle_again(fake):
    fake["newest"] = {"nav_p10": date(2026, 11, 24), "harvest": date(2026, 11, 25)}
    fake["stamps"] = (_t(21), _t(8))
    assert M.main(["status"]) == 0


def test_a_cycle_that_ends_0_without_a_full_p2_run_is_recorded_stale(fake):
    fake["newest"] = {"nav_p10": date(2026, 11, 24), "harvest": date(2026, 11, 25)}
    fake["stamps"] = (_t(21), None)
    assert M.main(["record", "--rc", "0"]) == 0                                     # day 26: muted
    assert fake["conn"].sql[0][1][1] == "STALE"
    fake["today"], fake["conn"] = date(2026, 11, 29), _Conn()
    assert M.main(["record", "--rc", "0"]) == M.EXIT_STILL_STALE                    # day 29 of 30: alerts


def test_a_cycle_that_crosses_midnight_into_the_new_month_is_judged_for_that_months_build(fake):
    fake["today"], fake["captured"] = date(2027, 1, 1), False
    fake["newest"] = {"nav_p10": date(2026, 12, 31), "harvest": date(2026, 12, 31)}
    assert M.main(["record", "--rc", "0"]) == 0
    assert json.loads(fake["conn"].sql[0][1][2])["judge_day"] == "2027-01-02"


# ------------------------------------------------------------------------- the stamps
def test_a_full_run_is_one_that_processed_the_active_universe():
    class _C:
        def __init__(self): self.calls = []

        def execute(self, sql, params=()):
            self.calls.append((sql, params))
            value = _t(8) if "ingested_at" in sql else (2000 if "COUNT(DISTINCT" in sql else _t(21))
            return type("Cur", (), {"fetchone": lambda s: (value,)})()

    from shared.config import P3_MIN_UNIFORM_METRICS_SHARE
    c = _C()
    assert M.p2_stamps(c) == (_t(8), _t(21))
    (sql, params) = c.calls[-1]
    assert "RUN_SUMMARY" in sql and params == (math.ceil(2000 * P3_MIN_UNIFORM_METRICS_SHARE),)       # a 40-fund sample run is not a full run
    assert "processed=" in sql and "' skipped=" in sql and "defl_skipped" not in sql                  # FND-0448: cache hits count as covered (real rows: *_pg)


# ------------------------------------------------------------------------- the STALE alerting rule (owner 2026-11-28, ticket logs 3194/3195)
@pytest.mark.parametrize("today, captured, want", [
    (date(2026, 11, 26), True, False),        # early in the window, DRAFT captured: muted
    (date(2026, 11, 28), True, False),
    (date(2026, 11, 29), True, True),         # last two days of a 30-day month
    (date(2026, 11, 30), True, True),
    (date(2026, 12, 29), True, False),        # 31-day month: 30 and 31 alert, 29 does not
    (date(2026, 12, 30), True, True),
    (date(2026, 12, 31), True, True),
    (date(2027, 2, 26), True, False),         # February, 28 days
    (date(2027, 2, 27), True, True),
    (date(2028, 2, 27), True, False),         # leap February, 29 days
    (date(2028, 2, 28), True, True),
    (date(2027, 1, 2), False, True),          # the month's DRAFT is missing: alerts whatever the day (days 1-4 included)
    (date(2027, 1, 15), False, True),
    (date(2027, 1, 2), True, False),
])
def test_a_stale_alerts_only_on_the_last_two_days_or_while_the_drafts_missing(today, captured, want):
    assert M.stale_alerts(today, captured) is want


@pytest.mark.parametrize("rc, reasons, alert, want", [
    (0, ["nav_p10 ..."], False, ("STALE", 0)),
    (0, ["nav_p10 ..."], True, ("STALE", M.EXIT_STILL_STALE)),
    (0, [], True, ("OK", 0)),
    (104, ["nav_p10 ..."], False, ("FAILED", 0)),          # a failed cycle alerts through the launcher's own code, never muted here
])
def test_outcome_with_the_alerting_rule(rc, reasons, alert, want):
    assert M.outcome(rc, reasons, alert) == want


@pytest.mark.parametrize("today, captured, want_exit", [
    (date(2026, 11, 27), True, 0),
    (date(2026, 11, 30), True, M.EXIT_STILL_STALE),
    (date(2026, 12, 2), False, M.EXIT_STILL_STALE),       # the cycle ran outside the window because this month has no DRAFT
])
def test_record_alerts_by_the_rule_and_always_writes_stale(fake, today, captured, want_exit):
    fake["today"], fake["captured"] = today, captured
    fake["newest"] = {"nav_p10": date(2026, 11, 1), "harvest": date(2026, 11, 25)}        # stale for any judge day
    assert M.main(["record", "--rc", "0"]) == want_exit
    (_sql, (_step, status, message)), = fake["conn"].sql
    assert status == "STALE" and json.loads(message)["alert"] is (want_exit != 0)


# ------------------------------------------------------------------------- reliability plan B3: the month-end close
@pytest.mark.parametrize("today, want", [
    (date(2026, 12, 1), date(2026, 11, 30)),                # Monday close
    (date(2027, 1, 2), date(2026, 12, 31)),                 # year end, a Thursday
    (date(2027, 2, 1), date(2027, 1, 29)),                  # 31 January is a Sunday: the Friday
    (date(2026, 11, 20), date(2026, 10, 30)),               # 31 October is a Saturday
])
def test_the_close_is_the_last_business_day_of_the_previous_month(today, want):
    assert M.closing_day(today) == want


@pytest.mark.parametrize("nav, stale", [(date(2026, 11, 26), True), (date(2026, 11, 30), False), (date(2026, 12, 1), False), (None, True)])
def test_the_close_is_loaded_once_the_gates_nav_p10_reaches_it(nav, stale):
    got = M.close_reasons({"nav_p10": nav}, date(2026, 12, 1))
    assert bool(got) is stale and all(r.startswith("close:") for r in got)


def test_the_close_wait_is_the_owners_seven_days_and_no_longer_the_retry_days():
    assert M.CLOSE_WAIT_DAYS == 7                                           # owner ruling 2026-12-14 (FND-0438 log 3915)
    assert M.BUILD_RETRY_DAYS + 1 == M.judge_day(date(2026, 11, 26)).day   # judge_day keeps its own value
    assert not hasattr(M, "close_waits")                                    # no day on which the build gives up and builds on older prices


@pytest.mark.parametrize("nav, want", [(date(2026, 11, 26), 0), (date(2026, 11, 30), M.EXIT_NOTHING_TO_DO)])
def test_on_day_1_without_a_draft_the_refresh_loads_the_close(fake, nav, want):
    fake["today"], fake["captured"] = date(2026, 12, 1), False
    fake["newest"] = {"nav_p10": nav, "harvest": date(2026, 11, 28)}     # 12-01: the gate accepted 11-26, the DRAFT was built on it
    assert M.main(["status"]) == want


def test_the_close_never_runs_the_window_or_a_captured_month(fake):
    fake["newest"] = {"nav_p10": date(2026, 11, 24), "harvest": date(2026, 11, 25)}
    fake["today"], fake["captured"] = date(2026, 11, 26), False            # in the window: the month is not closed yet
    assert M.main(["status"]) == M.EXIT_NOTHING_TO_DO
    fake["today"], fake["captured"] = date(2026, 12, 2), True              # December captured
    assert M.main(["status"]) == M.EXIT_NOTHING_TO_DO


def test_build_waits_adds_the_p2_rule_to_the_close(monkeypatch):
    monkeypatch.setattr(M, "newest_dates", lambda conn, today: {"nav_p10": date(2026, 11, 30)})
    monkeypatch.setattr(M, "p2_stamps", lambda conn: (_t(21, 1), _t(8, 1)))
    got = M.build_waits(None, date(2026, 12, 2))
    assert len(got) == 1 and got[0].startswith("p2")                       # close loaded, the calculation after it did not finish
    monkeypatch.setattr(M, "p2_stamps", lambda conn: (_t(8, 1), _t(21, 1)))
    assert M.build_waits(None, date(2026, 12, 2)) == []

# ------------------------------------------------------------------------------------------------ local missed-run check (owner choice 2026-12-04)
@pytest.mark.parametrize("day, captured, close, stale, want", [
    (2, False, ["close"], [], []),                      # B3's normal wait: never a warning
    (3, False, [], [], []),                             # day 3, close loaded: nothing late yet
    (3, False, ["close"], [], []),                      # day 3 is inside the owner's 7-day wait (2026-12-14)
    (4, False, [], [], []),
    (6, False, ["close"], [], []),
    (7, False, ["close"], [], ["the build still waits on day 7"]),
    (8, False, ["close"], [], ["no DRAFT this month on day 8 (normally built on day 2): the build keeps refusing"]),
    (15, False, ["close"], [], ["keeps refusing until the closed month's prices"]),     # every day, until the prices are loaded
    (20, False, ["close"], [], ["no DRAFT this month on day 20 (normally built on day 2): the build keeps refusing"]),
    (8, False, [], [], ["no DRAFT this month on day 8 (normally built on day 2): FondosP3MonthlyDraft missed or failed"]),
    (15, False, [], [], ["no DRAFT this month on day 15"]),
    (8, True, [], [], []),
    (28, True, [], ["nav_p10 old"], []),                # the window's early days retry by themselves
    (29, True, [], ["nav_p10 old"], ["would still fail the next build's gate"]),
    (30, True, [], [], []),
])
def test_overdue_fires_only_at_the_deadlines(day, captured, close, stale, want):
    got = M.overdue_reasons(date(2026, 11, day) if day >= 25 else date(2026, 12, day), captured, stale, close)
    assert len(got) == len(want) and all(w in g for w, g in zip(want, got)), got


class _ClosingConn:
    closed = False

    def close(self):
        self.closed = True


def test_overdue_reads_the_freshness_inputs_only_on_a_deadline_day(monkeypatch):
    calls = []
    monkeypatch.setattr(M, "draft_captured", lambda conn, now: True)
    monkeypatch.setattr(M, "newest_dates", lambda conn, today: calls.append(today) or {"nav_p10": date(2026, 11, 1), "harvest": date(2026, 11, 1)})
    monkeypatch.setattr(M, "p2_stamps", lambda conn: (_t(8, 1), _t(21, 1)))
    assert M.overdue_lines(None, datetime(2026, 11, 15, 12, tzinfo=timezone.utc)) == [] and calls == []
    got = M.overdue_lines(None, datetime(2026, 11, 30, 12, tzinfo=timezone.utc))
    assert len(calls) == 1 and len(got) == 1 and "FondosP1P2MonthlyRefresh" in got[0]


def test_run_overdue_raises_one_message_box_and_never_crashes(monkeypatch, capsys):
    sent = []
    runner = lambda cmd, **kw: sent.append(cmd) or type("R", (), {"returncode": 0})()
    monkeypatch.setattr(M, "overdue_lines", lambda conn, now: ["no DRAFT", "old data"])
    conn = _ClosingConn()
    now = datetime(2026, 12, 5, 9, tzinfo=timezone.utc)
    assert M.run_overdue("P3_MONTHLY_DRAFT", 0, True, lambda: conn, now, runner=runner) == ["no DRAFT", "old data"]
    assert conn.closed and len(sent) == 1 and sent[0][0] == "msg" and "no DRAFT | old data" in sent[0][2]
    assert len(sent[0][2]) <= M.NOTIFY_MAX_CHARS
    sent.clear()
    assert M.run_overdue("X", 0, False, lambda: conn, now, runner=runner) and not sent                  # no --notify: log lines only
    monkeypatch.setattr(M, "overdue_lines", lambda conn, now: [])
    assert M.run_overdue("X", 0, True, lambda: conn, now, runner=runner) == [] and not sent              # nothing late: no box
    assert "nothing overdue" in capsys.readouterr().out


@pytest.mark.parametrize("rc", [104, 106])
def test_a_database_that_did_not_answer_is_itself_the_warning(rc):
    sent = []
    def connect():
        raise AssertionError("no second connection after the task's own wait")
    got = M.run_overdue("P3_MONTHLY_DRAFT", rc, True, connect, datetime(2026, 12, 2, tzinfo=timezone.utc),
                        runner=lambda cmd, **kw: sent.append(cmd) or type("R", (), {"returncode": 0})())
    assert len(got) == 1 and f"RC {rc}" in got[0] and len(sent) == 1


def test_a_check_that_cannot_connect_or_show_its_box_still_ends_quietly():
    def connect():
        raise ConnectionError("down")
    def runner(cmd, **kw):
        raise FileNotFoundError("msg")
    got = M.run_overdue("X", 0, True, connect, datetime(2026, 12, 2, tzinfo=timezone.utc), runner=runner)
    assert len(got) == 1 and "ConnectionError" in got[0]


def test_an_overdue_offbox_copy_joins_the_daily_message_box_even_with_the_database_down(monkeypatch):
    """FND-0488: the monthly tasks fire daily, so the off-box copy check rides on their message box; it is file-based, so a dead database does not hide it."""
    monkeypatch.setattr(M, "overdue_lines", lambda conn, now: [])
    sent = []
    runner = lambda cmd, **kw: sent.append(cmd) or type("R", (), {"returncode": 0})()
    late = lambda now: ["BACKUP: the newest verified copy on the external disk D: is 10.0 days old"]
    now = datetime(2026, 12, 15, 9, tzinfo=timezone.utc)
    conn = _ClosingConn()
    got = M.run_overdue("P1P2_MONTHLY_REFRESH", 0, True, lambda: conn, now, runner=runner, backup_check=late)
    assert got == [] + late(now) and len(sent) == 1 and "BACKUP:" in sent[0][2]
    got = M.run_overdue("P1P2_MONTHLY_REFRESH", 104, False, lambda: conn, now, runner=runner, backup_check=late)
    assert len(got) == 2 and "RC 104" in got[0] and got[1].startswith("BACKUP:")
    sent.clear()
    assert M.run_overdue("X", 0, True, lambda: conn, now, runner=runner, backup_check=lambda now: []) == [] and not sent


def test_the_default_backup_check_never_raises(monkeypatch):
    import shared.backup_status as bs
    monkeypatch.undo()                                                          # the real backup_lines, without the autouse stub
    monkeypatch.setattr(bs, "attention_lines", lambda now: (_ for _ in ()).throw(OSError("disk")))
    got = M.backup_lines(datetime(2026, 12, 15, tzinfo=timezone.utc))
    assert len(got) == 1 and got[0].startswith("BACKUP:") and "OSError" in got[0]


def test_the_overdue_check_is_wired_into_both_launchers_never_with_check():
    for bat, name in (("P3_monthlyDraft.bat", "P3_MONTHLY_DRAFT"), ("P1P2_monthlyRefresh.bat", "P1P2_MONTHLY_REFRESH")):
        text = (LAUNCH / bat).read_text(encoding="ascii")
        assert f'p1p2_monthly_refresh.py overdue --task {name} --rc !RC! --notify' in text, bat
        assert [ln for ln in text.splitlines() if " overdue --task " in ln][0].startswith("if not defined FLAG_check "), bat
    shared = (LAUNCH / "lib" / "common.bat").read_text(encoding="ascii")
    assert "p1p2_monthly_refresh" not in shared          # every launcher loads it: naming the monthly script there ties them all to its dependencies
    assert "heartbeat" not in shared.lower()
