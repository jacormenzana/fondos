# scripts/launch/p1p2_monthly_refresh.py
# -*- coding: utf-8 -*-
"""The window and freshness check and the record of the scheduled monthly P1+P2 cycle (FND-0448). Owner order 2026-11-26: the monthly NAV refresh is automated
so that the scheduled DRAFT-only P3 build (FND-0447, P3_monthlyDraft.bat) does not fail on stale data. The standing order is extended EXCLUSIVELY to the P1/P2
ingestion and calculation cycle. This helper refreshes nothing itself: `P1P2_monthlyRefresh.bat` asks it whether the cycle is due, runs `P1P2_runCycle.bat` when it
is, and asks it to record the outcome.

    python scripts/launch/p1p2_monthly_refresh.py status            exit 0 = run the cycle, 3 = nothing to do (EXIT_NOTHING_TO_DO: nothing to prepare, or fresh enough)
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
waits for it (p3_monthly_draft.py `close_wait`) on days 1..CLOSE_WAIT_DAYS, then builds with what is loaded.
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
CLOSE_WAIT_DAYS = BUILD_RETRY_DAYS   # B3: the build waits for the closed month's prices on days 1..3 and builds on its last retry day (4) whatever is loaded
CHECKS = ("nav_p10", "harvest")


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


def stale_alerts(today: date, captured: bool) -> bool:
    """Does a STALE outcome alert today? The owner's rule (2026-11-28): yes on the last ALERT_LAST_DAYS days of the month (the build is near and a retry
    may not come in time), or while this month has no DRAFT (a missed or refused build: days 1-4 included). Any other day an early STALE is muted: the
    NAV sources often lag, the next day retries by itself, and the row still records STALE. A failed cycle is not decided here: it always alerts."""
    last_day = (today.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    return (last_day - today).days < ALERT_LAST_DAYS or not captured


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
    a close the source never prints keeps the build waiting only until its last retry day (CLOSE_WAIT_DAYS)."""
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


def close_waits(today: date) -> bool:
    """Does this month's build still wait for the close today? Days 1..CLOSE_WAIT_DAYS; on the last retry day it builds with what is loaded."""
    return today.day <= CLOSE_WAIT_DAYS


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


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Window and freshness check and record of the scheduled monthly P1+P2 cycle (FND-0448).")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status", help="exit 0 = run the cycle, 3 = nothing to do")
    rec = sub.add_parser("record", help="write the outcome row of this attempt")
    rec.add_argument("--rc", type=int, required=True, help="the exit code of P1P2_runCycle.bat")
    args = p.parse_args(argv)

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
