# scripts/launch/p1p2_monthly_refresh.py
# -*- coding: utf-8 -*-
"""The window and freshness check and the record of the scheduled monthly P1+P2 cycle (FND-0448). Owner order 2026-11-26: the monthly NAV refresh is automated
so that the scheduled DRAFT-only P3 build (FND-0447, P3_monthlyDraft.bat) does not fail on stale data. The standing order is extended EXCLUSIVELY to the P1/P2
ingestion and calculation cycle. This helper refreshes nothing itself: `P1P2_monthlyRefresh.bat` asks it whether the cycle is due, runs `P1P2_runCycle.bat` when it
is, and asks it to record the outcome.

    python scripts/launch/p1p2_monthly_refresh.py status            exit 0 = run the cycle, 3 = nothing to do (EXIT_NOTHING_TO_DO: nothing to prepare, or fresh enough)
    python scripts/launch/p1p2_monthly_refresh.py overdue [--notify] local missed-run check (overdue_reasons; both monthly launchers run it at the end of
                                                                    every scheduled run, the session preflight reads it); always exit 0
    python scripts/launch/p1p2_monthly_refresh.py record --rc N     one ingestion_log row (step P1P2_MONTHLY_REFRESH); exit 0, or 6 (EXIT_STILL_STALE) when the cycle
                                                                    ended RC 0, the data would still fail the P3 gate on the build's last retry day,
                                                                    AND the STALE alerts today (see stale_alerts: the last two days of the month, or
                                                                    while this month has no DRAFT); on any other day the row records STALE and exits 0

The rule: from day WINDOW_START_DAY to the end of the month, the cycle runs while the NAV (`nav_p10`) or the harvest would be older than the P3 gate's limits
(shared/config.py P3_FRESHNESS_MAX_AGE_DAYS) on the LAST RETRY DAY of the next monthly build (day 1 + BUILD_RETRY_DAYS of the next month). The ages are the gate's
own arithmetic (proyecto3/src/data_freshness.py). Once the data is fresh enough, the task does nothing for the rest of the month; a day that fails, or a cycle
that leaves the data still too old (the NAV sources lag), is retried the next day.

FND-0451: dates alone do not show that the cycle finished. The data is also stale while no full P2 run follows the newest NAV write (a cycle that loaded NAV and died
before or during the calculation left the previous month's metrics, which the gate's version-uniformity check accepts).
FND-0452: while THIS month still has no DRAFT (a missed or failed build), the task also acts outside the window, on the data tomorrow morning's build needs.
Month-end close (reliability plan B3, owner decision 2026-12-03): the window ends before the month does, so the DRAFT of day 1 was built on prices 3 trading days
old (12-01: 11-25/26). While this month has no DRAFT, the data is also stale until the closed month's last business day is loaded (`close_reasons`: the gate's
own nav_p10 on or after that day); the source publishes it one business day later (40/40 at T+3 in the 2026-12-03 probe, FND-0448 log 3386). The monthly build
waits for it (p3_monthly_draft.py `close_wait`) and never builds on older prices (owner ruling 2026-12-14, FND-0438 log 3915: the January DRAFT must not be built
on prices of about 30 December): a normal wait on days 1..CLOSE_WAIT_DAYS, then it keeps refusing with a daily alert (`overdue_reasons`) until they are loaded.
"""
from __future__ import annotations

import argparse
import math
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
for _p in (str(_ROOT), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

STEP = "P1P2_MONTHLY_REFRESH"
ROW_VERSION = 1
WINDOW_START_DAY = 25      # the owner's window (2026-11-26: "from the 25th"); it runs to the end of the month so a failed day is retried
BUILD_RETRY_DAYS = 3       # the monthly build (FondosP3MonthlyDraft) fires daily from day 1 (B3: normally builds on day 2); the data must still pass on day 1 + 3
EXIT_NOTHING_TO_DO = 3
EXIT_STILL_STALE = 6
ALERT_LAST_DAYS = 2        # the owner's alerting rule (2026-11-28): a STALE alerts on the last 2 days of the month, or while the month has no DRAFT
CLOSE_WAIT_DAYS = 7        # owner ruling 2026-12-14 (FND-0438 log 3915): days 1..7 are the normal wait for the closed month's prices (a holiday and a weekend after
                           # the close: 31 Dec 2026 loads about 5 Jan); from day 8 the build still refuses and the alert repeats daily. Not BUILD_RETRY_DAYS (judge_day).
CHECKS = ("nav_p10", "harvest")
DB_DOWN_RCS = (104, 106)   # the launcher's RC_PREFLIGHT (database still down after the wake) and RC_ENV_BLOCKED (driver blocked)
ATTENTION = "[ATENCION] [MONTHLY]"
NOTIFY_MAX_CHARS = 250     # msg.exe truncates longer bodies


# ---------------------------------------------------------------------------------------------------------------------------------------------------
# pure
# ---------------------------------------------------------------------------------------------------------------------------------------------------
def in_window(today: date) -> bool:
    return today.day >= WINDOW_START_DAY


def judge_day(today: date) -> date:
    """The last retry day of the next monthly build: day 1 of next month + BUILD_RETRY_DAYS."""
    first_next = (today.replace(day=28) + timedelta(days=4)).replace(day=1)
    return first_next + timedelta(days=BUILD_RETRY_DAYS)


def stale_reasons(newest: dict, limits: dict, on: date) -> list:
    """The checks (of CHECKS) whose newest date would be older than its limit on day `on`; a missing date is stale (no data is the stalest case)."""
    out = []
    for name in CHECKS:
        d = newest.get(name)
        if d is None or (on - d).days > int(limits[name]):
            out.append(f"{name} newest={d} age_on_{on}={None if d is None else (on - d).days}d > {limits[name]}d")
    return out


def month_end_near(today: date) -> bool:
    """Is `today` one of the last ALERT_LAST_DAYS days of its month?"""
    last_day = (today.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    return (last_day - today).days < ALERT_LAST_DAYS


def stale_alerts(today: date, captured: bool) -> bool:
    """Does a STALE outcome alert today? The owner's rule (2026-11-28): yes on the last ALERT_LAST_DAYS days of the month (the build is near and a retry
    may not come in time), or while this month has no DRAFT (a missed or refused build: days 1-4 included). Any other day an early STALE is muted: the
    NAV sources often lag, the next day retries by itself, and the row still records STALE. A failed cycle is not decided here: it always alerts."""
    return month_end_near(today) or not captured


def outcome(cycle_rc: int, reasons: list, alert: bool = True) -> "tuple[str, int]":
    """(status of the record row, exit code of `record`). A failed cycle is FAILED and `record` exits 0 (the launcher propagates the cycle's own code, so it
    alerts at once); a cycle that ended 0 but left the data too old is STALE and exits EXIT_STILL_STALE when `alert` (stale_alerts), else 0."""
    if cycle_rc != 0:
        return "FAILED", 0
    if not reasons:
        return "OK", 0
    return "STALE", (EXIT_STILL_STALE if alert else 0)


def plan_day(today: date, captured: bool) -> "date | None":
    """The day the data must still pass on, or None when there is nothing to prepare. In the window: the next build's last retry day. Outside it, only while this month has no DRAFT: tomorrow."""
    if in_window(today):
        return judge_day(today)
    return None if captured else today + timedelta(days=1)


def closing_day(today: date) -> date:
    """The last business day (Monday-Friday) of the month before `today`'s: the close this month's DRAFT is built on. Market holidays are not modelled:
    a close the source never prints keeps the build waiting, with the daily alert from day CLOSE_WAIT_DAYS + 1 (the owner then builds by hand)."""
    d = today.replace(day=1) - timedelta(days=1)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


def close_reasons(newest: dict, today: date) -> list:
    """Stale while the gate's nav_p10 (90% of the active funds) is older than the closed month's last business day (a missing date is stale)."""
    close, d = closing_day(today), newest.get("nav_p10")
    if d is not None and d >= close:
        return []
    return [f"close: nav_p10 newest={d} is before {close}, the last business day of the closed month"]


def overdue_reasons(today: date, captured: bool, stale: list, close: list) -> list:
    """What is overdue today (the local missed-run check, owner choice 2026-12-04: nothing leaves the machine). Deadlines only, never a normal wait:
    no DRAFT after the normal wait (every day from day CLOSE_WAIT_DAYS + 1; B3 normally builds on day 2), with what the build still waits for
    (`close`: build_waits) or, when it waits for nothing, a missed or failed task; on day CLOSE_WAIT_DAYS the build still waiting (`close`); on the last
    ALERT_LAST_DAYS days of the month, data that would still fail the next build's gate (`stale`)."""
    out = []
    if not captured and today.day > CLOSE_WAIT_DAYS:
        why = (f"the build keeps refusing until the closed month's prices and a full P2 run after them are loaded ({'; '.join(close)})" if close
               else "FondosP3MonthlyDraft missed or failed")
        out.append(f"no DRAFT this month on day {today.day} (normally built on day 2): {why}")
    if not captured and today.day == CLOSE_WAIT_DAYS and close:
        out.append(f"the build still waits on day {today.day}; from tomorrow this alert repeats daily until it can build ({'; '.join(close)})")
    if in_window(today) and month_end_near(today) and stale:
        out.append(f"the data would still fail the next build's gate near month end: FondosP1P2MonthlyRefresh missed or failed ({'; '.join(stale)})")
    return out


def p2_reasons(nav_write, full_run) -> list:
    """Stale while no full P2 run follows the newest NAV write (either stamp missing is stale)."""
    if nav_write is not None and full_run is not None and full_run > nav_write:
        return []
    return [f"p2: no full successful P2 run after the newest NAV write (nav written {nav_write}, newest full run {full_run})"]


# ---------------------------------------------------------------------------------------------------------------------------------------------------
# database
# ---------------------------------------------------------------------------------------------------------------------------------------------------
def newest_dates(conn, today: date) -> dict:
    """{check: newest date} for CHECKS, computed with the P3 gate's own functions (no second copy of the percentile or of the harvest stamp)."""
    from proyecto3.src.data_freshness import evaluate_freshness, load_freshness_inputs
    from shared.config import P3_FRESHNESS_MAX_AGE_DAYS, P3_NAV_UNIVERSE_PERCENTILE
    nav_dates, harvest_ts, _versions = load_freshness_inputs(conn)
    checks = evaluate_freshness(nav_dates, {}, harvest_ts, today, P3_FRESHNESS_MAX_AGE_DAYS, P3_NAV_UNIVERSE_PERCENTILE, ())
    return {c.name: c.newest for c in checks if c.name in CHECKS}


def p2_stamps(conn) -> tuple:
    """(newest NAV row written, newest full successful P2 run). A full run COVERED at least P3_MIN_UNIFORM_METRICS_SHARE of the active universe with NAV, so a sample
    or a one-fund backfill is not one. Covered = processed + skipped (errors excluded, FND-0448 fix 2026-11-30): `skipped` is a cache hit (the fingerprint says the
    NAV is unchanged, so the stored metrics are current) or a fund deliberately left without metrics (no NAV, invalid NAV, too short, no EUR view). Counting
    `processed` alone made a cache-served run after a NAV re-stamp (2026-11-28: processed=0 skipped=3746) look like no run, a false STALE / exit 6.
    The pattern for skipped starts with a space so it never reads `defl_skipped=`; a message without `processed=` is never a full run."""
    from shared.config import P3_MIN_UNIFORM_METRICS_SHARE
    nav_write = conn.execute("SELECT MAX(ingested_at) FROM fund_nav_monthly").fetchone()[0]
    active = conn.execute("SELECT COUNT(DISTINCT n.isin) FROM fund_nav_monthly n JOIN fund_master fm ON fm.isin = n.isin WHERE fm.in_current_universe = 1").fetchone()[0]
    full_run = conn.execute("SELECT MAX(created_at) FROM p2_pipeline_log WHERE step = 'RUN_SUMMARY' AND status = 'OK' "
                            "AND substring(message from 'processed=([0-9]+)')::int + COALESCE(substring(message from ' skipped=([0-9]+)')::int, 0) >= %s",
                            (math.ceil(int(active) * P3_MIN_UNIFORM_METRICS_SHARE),)).fetchone()[0]
    return nav_write, full_run


def build_waits(conn, today: date) -> list:
    """Why this month's build should wait today (p3_monthly_draft.py): the closed month's prices are not loaded, or no full P2 run followed the newest NAV write."""
    return close_reasons(newest_dates(conn, today), today) + p2_reasons(*p2_stamps(conn))


def draft_captured(conn, now: datetime) -> bool:
    """Does the current month (UTC, the monthly build's own rule) already have its DRAFT?"""
    import p3_monthly_draft as draft
    month = draft.month_of(now)
    return month in draft.months_by_item(conn, [draft.DRAFT_ITEM], now).get(draft.DRAFT_ITEM, set())


def overdue_lines(conn, now: datetime) -> list:
    """overdue_reasons on live data. The freshness inputs are read only on the days a deadline can fire (most days cost one DRAFT lookup)."""
    from shared.config import P3_FRESHNESS_MAX_AGE_DAYS
    today = now.astimezone().date()
    captured = draft_captured(conn, now)
    want_stale = in_window(today) and month_end_near(today)
    want_close = not captured and today.day >= CLOSE_WAIT_DAYS
    stale, close = [], []
    if want_stale or want_close:
        newest = newest_dates(conn, today)
        if want_stale:
            stale = stale_reasons(newest, P3_FRESHNESS_MAX_AGE_DAYS, judge_day(today)) + p2_reasons(*p2_stamps(conn))
        if want_close:
            close = close_reasons(newest, today) + p2_reasons(*p2_stamps(conn))     # = build_waits, on the dates already read
    return overdue_reasons(today, captured, stale, close)


def notify(text: str, runner=None, user: "str | None" = None) -> bool:
    """A Windows message box on this PC (`msg.exe`, no time limit: it stays until clicked). Never raises."""
    import os
    import subprocess
    runner = runner or subprocess.run
    body = ("Fondos -- " + text)[:NOTIFY_MAX_CHARS]
    try:
        r = runner(["msg", user or os.environ.get("USERNAME") or "*", body], capture_output=True, timeout=15)
        return getattr(r, "returncode", 1) == 0
    except Exception:                                  # noqa: BLE001 -- the warning is best effort; the log line stays
        return False


def backup_lines(now: datetime) -> list:
    """FND-0488: the off-box backup check (shared/backup_status.py, file-based, so it runs even when the database does not answer). Never raises."""
    try:
        from shared.backup_status import attention_lines
        return attention_lines(now)
    except Exception as exc:                           # noqa: BLE001 -- a check that cannot run is reported, never crashes the task
        return [f"BACKUP: the off-box backup check could not run ({type(exc).__name__})"]


def run_overdue(task: str, rc: int, do_notify: bool, connect, now: datetime, runner=None, backup_check=None) -> list:
    """The local missed-run check of one monthly task run (or of the session preflight): print each overdue item, and with `do_notify` raise one
    message box. A database the task could not reach (RC 104 / 106) is itself the warning: no second connection is tried. The off-box backup
    check (FND-0488) is added in every case: the monthly tasks fire daily, so a missed Saturday copy is said within a day. Never raises."""
    if rc in DB_DOWN_RCS:
        lines = [f"{task}: the live database did not answer (RC {rc}); the monthly build and refresh cannot run until it does"]
    else:
        try:
            conn = connect()
            try:
                lines = overdue_lines(conn, now)
            finally:
                conn.close()
        except (Exception, SystemExit) as exc:         # noqa: BLE001 -- a check that cannot run is reported, never crashes the task
            lines = [f"{task}: the monthly check could not read the database ({type(exc).__name__})"]
    lines = list(lines) + list((backup_check or backup_lines)(now))
    for ln in lines:
        print(f"{ATTENTION} {ln}")
    if not lines:
        print(f"[MONTHLY] {now.astimezone().date()}: nothing overdue")
    elif do_notify:
        sent = notify("monthly task needs attention: " + " | ".join(lines), runner=runner)
        print(f"[MONTHLY] message box {'shown' if sent else 'NOT shown (msg.exe failed)'}")
    return lines


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Window and freshness check and record of the scheduled monthly P1+P2 cycle (FND-0448).")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status", help="exit 0 = run the cycle, 3 = nothing to do")
    rec = sub.add_parser("record", help="write the outcome row of this attempt")
    rec.add_argument("--rc", type=int, required=True, help="the exit code of P1P2_runCycle.bat")
    ovd = sub.add_parser("overdue", help="local missed-run check of the monthly tasks; always exit 0")
    ovd.add_argument("--task", default="manual", help="the task that runs the check (for the message)")
    ovd.add_argument("--rc", type=int, default=0, help="the task's exit code (104 / 106: the database did not answer)")
    ovd.add_argument("--notify", action="store_true", help="raise a message box on this PC when something is overdue")
    args = p.parse_args(argv)

    if args.cmd == "overdue":
        import os
        from shared.db import get_connection
        os.environ.setdefault("PGCONNECT_TIMEOUT", "10")
        run_overdue(args.task, args.rc, args.notify, get_connection, datetime.now(timezone.utc))
        return 0

    from shared.config import P3_FRESHNESS_MAX_AGE_DAYS
    import p3_monthly_draft as draft
    now = datetime.now(timezone.utc)
    today = now.astimezone().date()                    # the local calendar day the task fires on
    from shared.db import get_connection
    conn = get_connection()
    try:
        captured = draft_captured(conn, now)
        on = plan_day(today, captured)
        if on is None:
            if args.cmd == "status":
                print(f"[P1P2_MONTHLY_REFRESH] {today}: outside the window (from day {WINDOW_START_DAY}) and this month has its DRAFT; nothing to do")
                return EXIT_NOTHING_TO_DO
            on = today + timedelta(days=1)             # record after a cycle that was due: this month's build was captured meanwhile
        newest = newest_dates(conn, today)
        reasons = stale_reasons(newest, P3_FRESHNESS_MAX_AGE_DAYS, on) + p2_reasons(*p2_stamps(conn))
        if not captured and not in_window(today):
            reasons += close_reasons(newest, today)    # B3: this month's build waits for the closed month's prices
        if args.cmd == "status":
            if reasons:
                print(f"[P1P2_MONTHLY_REFRESH] {today}: cycle due, the next build (until {on}) would refuse: {reasons}")
                return 0
            print(f"[P1P2_MONTHLY_REFRESH] {today}: fresh enough for the next build (until {on}); nothing to do")
            return EXIT_NOTHING_TO_DO
        alert = stale_alerts(today, captured)
        status, code = outcome(args.rc, reasons, alert)
        draft.write_record(conn, status, {"v": ROW_VERSION, "day": str(today), "judge_day": str(on), "cycle_rc": args.rc,
                                          "newest": {k: (str(v) if v else None) for k, v in newest.items()}, "stale": reasons,
                                          "alert": alert, "at": now.isoformat(timespec="seconds")}, step=STEP)
        muted = " -- muted: not yet the last two days of the month and this month has its DRAFT; retried tomorrow" if status == "STALE" and not code else ""
        print(f"[P1P2_MONTHLY_REFRESH] {today}: {status} (cycle RC {args.rc}; stale {reasons or 'nothing'}){muted}")
        return code
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
