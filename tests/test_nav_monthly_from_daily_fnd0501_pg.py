# tests/test_nav_monthly_from_daily_fnd0501_pg.py
# -*- coding: utf-8 -*-
"""FND-0501 steps 3 and 5, on a database of their own (the daily writes and the monthly rebuild are real SQL):
step 3, every load / update batch rebuilds the fund's monthly rows from fund_nav_daily (switch NAV_MONTHLY_FROM_DAILY_ENABLED)
and rewrites only the months that differ; step 5, the end-of-run check flags a monthly vs daily ratio above x1.5 on the
same date (switch NAV_MONTHLY_DAILY_CHECK_ENABLED). Also the recalculate-monthly path (step 2), which crashed on the
datetime.date that Postgres returns. Run: python scripts/gov/delivery/run_pg_tests.py -- -k monthly_from_daily"""
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from shared import config  # noqa: E402
from proyecto2.src.discovery import nav_discovery as nd  # noqa: E402

FUND = "LU0000000017"
CHART = "MORNINGSTAR_CHART"


def _days(y, m, n=5):
    return [date(y, m, 20) + timedelta(days=k) for k in range(n)]


def _seed(c, isin=FUND):
    """Daily 2026-06..2026-09 (5 days a month, NAV 10.00 + 0.01 a day). Monthly as a stale history leaves it:
    2026-05 MORNINGSTAR-only (no daily that month: kept), 2026-06 right, 2026-07 x235 off its daily (the defect),
    2026-08 missing (a hole), 2026-09 the right value one day early."""
    c.execute("INSERT INTO fund_master (isin, fund_name, fund_nature, heuristic_block, heuristic_core, in_current_universe, fund_currency) "
              "VALUES (%s, %s, 'Mixtos', 'mixtos', 1, 1, 'EUR')", (isin, isin))
    k = 0
    for m in (6, 7, 8, 9):
        for d in _days(2026, m):
            c.execute("INSERT INTO fund_nav_daily (isin, date, nav, nav_currency, data_source) VALUES (%s, %s, %s, 'EUR', %s)",
                      (isin, d, round(10.0 + 0.01 * k, 6), CHART))
            k += 1
    c.execute("INSERT INTO fund_nav_monthly (isin, date, nav, nav_currency, data_source) VALUES "
              "(%s, '2026-05-31', 9.9, 'EUR', 'MORNINGSTAR'), (%s, '2026-06-24', 10.04, 'EUR', %s), "
              "(%s, '2026-07-24', 2125.35, 'EUR', %s), (%s, '2026-09-23', 10.19, 'EUR', %s)",
              (isin, isin, CHART, isin, CHART, isin, CHART))


def _monthly(c, isin=FUND):
    return [(str(r[0]), round(r[1], 6), r[2]) for r in
            c.execute("SELECT date, nav, data_source FROM fund_nav_monthly WHERE isin = %s ORDER BY date", (isin,)).fetchall()]


def _stamps(c, isin=FUND):
    return {str(r[0]): r[1] for r in c.execute("SELECT date, ingested_at FROM fund_nav_monthly WHERE isin = %s", (isin,)).fetchall()}


EXPECTED = [("2026-05-31", 9.9, "MORNINGSTAR"), ("2026-06-24", 10.04, CHART), ("2026-07-24", 10.09, CHART),
            ("2026-08-24", 10.14, CHART), ("2026-09-24", 10.19, CHART)]


@pytest.fixture()
def db(pg_fresh_db, monkeypatch):
    monkeypatch.setattr(config, "NAV_MONTHLY_FROM_DAILY_ENABLED", True, raising=False)
    monkeypatch.setattr(config, "NAV_MONTHLY_DAILY_CHECK_ENABLED", True, raising=False)
    monkeypatch.setattr(config, "NAV_MONTHLY_DAILY_MAX_RATIO", 1.5, raising=False)
    _seed(pg_fresh_db)
    return pg_fresh_db


def test_the_plan_names_only_the_months_that_differ(db):
    stale, insert = nd._plan_monthly_from_daily(db, FUND)
    assert stale == ["2026-07", "2026-09"]                       # 05 has no daily row, 06 is right, 08 has no monthly row
    assert [(r["Date"], r["NAV"]) for r in insert] == [("2026-07-24", 10.09), ("2026-08-24", 10.14), ("2026-09-24", 10.19)]


def test_the_sync_rewrites_only_those_months_and_a_second_run_writes_nothing(db):
    kept = {d: s for d, s in _stamps(db).items() if d in ("2026-05-31", "2026-06-24")}
    assert nd._write_monthly(db, FUND, [], dry_run=False) == 3
    assert _monthly(db) == EXPECTED
    assert {d: s for d, s in _stamps(db).items() if d in kept} == kept      # the right months and the no-daily month are not rewritten
    assert nd._write_monthly(db, FUND, [], dry_run=False) == 0
    assert nd._plan_monthly_from_daily(db, FUND) == ([], [])


def test_an_isolated_month_end_spike_in_the_daily_is_dropped_not_copied(db):
    db.execute("UPDATE fund_nav_daily SET nav = 101.4 WHERE isin = %s AND date = '2026-08-24'", (FUND,))   # x10 vs both neighbours
    db.execute("INSERT INTO fund_nav_monthly (isin, date, nav, nav_currency, data_source) VALUES (%s, '2026-08-24', 101.4, 'EUR', %s)",
               (FUND, CHART))
    nd._sync_monthly_from_daily(db, FUND, dry_run=False)
    assert [r[0] for r in _monthly(db)] == ["2026-05-31", "2026-06-24", "2026-07-24", "2026-09-24"]   # same rule as every monthly write


def test_the_alignment_check_flags_the_x235_month_then_reports_clean(db, capsys):
    res = nd._check_monthly_daily_alignment(db)
    assert res["error"] is None and list(res["funds"]) == [FUND]
    n, first, last, worst = res["funds"][FUND]
    assert (n, first, last) == (1, "2026-07-24", "2026-07-24") and worst == pytest.approx(2125.35 / 10.09)
    out = capsys.readouterr().out
    assert "[DQ-NAVALIGN] WARNING 1 fund(s) with monthly vs daily ratio > 1.5" in out and f"[DQ-NAVALIGN] WARNING {FUND} 1 date(s)" in out
    nd._sync_monthly_from_daily(db, FUND, dry_run=False)
    assert nd._check_monthly_daily_alignment(db) == {"funds": {}, "error": None}
    assert "[DQ-NAVALIGN] OK monthly = daily" in capsys.readouterr().out


def test_the_check_ignores_moves_within_the_ratio_and_is_off_with_its_switch(db, monkeypatch):
    db.execute("UPDATE fund_nav_monthly SET nav = 14.9 WHERE isin = %s AND date = '2026-07-24'", (FUND,))   # x1.48
    assert nd._check_monthly_daily_alignment(db)["funds"] == {}
    assert list(nd._check_monthly_daily_alignment(db, max_ratio=1.4)["funds"]) == [FUND]
    monkeypatch.setattr(config, "NAV_MONTHLY_DAILY_CHECK_ENABLED", False)
    assert nd._check_monthly_daily_alignment(db) == {}


def test_dry_run_and_the_switch_off_keep_the_batch_write(db, monkeypatch):
    calls = []
    monkeypatch.setattr(nd, "_write_nav_rows", lambda conn, rows, dry_run: calls.append((len(rows), dry_run)) or 0)
    before = _monthly(db)
    assert nd._write_monthly(db, FUND, [{"x": 1}], dry_run=True) == 0
    monkeypatch.setattr(config, "NAV_MONTHLY_FROM_DAILY_ENABLED", False)
    nd._write_monthly(db, FUND, [{"x": 1}, {"x": 2}], dry_run=False)
    assert calls == [(1, True), (2, False)] and _monthly(db) == before


def test_resample_accepts_the_dates_postgres_returns():
    rows = [{"ISIN": FUND, "Date": d, "NAV": 1.0} for d in (date(2026, 7, 30), date(2026, 7, 31), date(2026, 8, 3))]
    assert [r["Date"] for r in nd._resample_to_monthly(rows)] == ["2026-07-31", "2026-08-03"]
    assert rows[0]["Date"] == date(2026, 7, 30)                    # the caller's rows are not modified


def test_recalculate_monthly_rebuilds_from_daily_and_resets_the_flag(db):
    db.execute("INSERT INTO nav_sources (isin, source, status, data_status) VALUES (%s, 'MORNINGSTAR', 'OK', 'RECALCULATE_MONTHLY')", (FUND,))
    nd.run_recalculate_monthly(db)
    assert _monthly(db) == EXPECTED[1:]                           # the step-2 path: every month from the daily, the no-daily month dropped
    assert tuple(db.execute("SELECT data_status, nav_count, last_nav_date FROM nav_sources WHERE isin = %s", (FUND,)).fetchone()) == \
        ("OK", 4, date(2026, 9, 24))
    assert nd._check_monthly_daily_alignment(db)["funds"] == {}
