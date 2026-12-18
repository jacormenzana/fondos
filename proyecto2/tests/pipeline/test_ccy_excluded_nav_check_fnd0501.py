"""FND-0501 step 4: a fund the EUR view excludes (unknown class currency) has its class-currency monthly series
price-checked BEFORE the CCY_EXCLUDED clearing, so a garbage series shows INVALID_NAV instead of 'OK'
(LU2536453348 / LU2536454403: x1013 and x0.028 jumps, data_status 'OK' on 2026-12-18)."""
from __future__ import annotations

from datetime import date
from pathlib import Path

import src.pipeline.run_pipeline as rp
from src.readers import db_readers


def _schema(conn, schema):
    conn.execute(f"SET search_path = {schema}")
    for t in ("fund_nav_monthly", "nav_sources", "fund_metrics", "fund_metric_timeseries", "fund_metric_alerts", "fund_metric_state"):
        conn.execute(f"DROP TABLE IF EXISTS {t}")                               # one schema per module: each test starts clean
    conn.execute("CREATE TABLE fund_nav_monthly (isin text, date date, nav double precision)")
    conn.execute("CREATE TABLE nav_sources (isin text PRIMARY KEY, data_status text DEFAULT 'OK')")


def _months(n):
    return [date(2023 + (k // 12), 1 + k % 12, 28) for k in range(n)]


def _series(conn, isin, navs):
    for d, v in zip(_months(len(navs)), navs):
        conn.execute("INSERT INTO fund_nav_monthly VALUES (%s, %s, %s)", (isin, d, v))


def test_the_class_currency_series_is_judged_by_the_same_two_checks(pg_session_conn, pg_conn_module_schema):
    conn = pg_session_conn
    _schema(conn, pg_conn_module_schema)
    _series(conn, "JUMP", [10.0 + 0.1 * k for k in range(12)] + [10130.0] + [10130.0 + k for k in range(11)])   # x1013 in one month
    _series(conn, "CLEAN", [10.0 + 0.1 * k for k in range(24)])
    raw = db_readers.load_nav_class_currency(conn, "JUMP")
    assert list(raw.columns) == ["date", "nav"] and len(raw) == 24 and str(raw["date"].dtype).startswith("datetime64")
    ok, err = rp._validate_ccy_excluded_nav(conn, "JUMP")
    assert not ok and ">8x" in err
    assert rp._validate_ccy_excluded_nav(conn, "CLEAN") == (True, None)
    assert rp._validate_ccy_excluded_nav(conn, "NONE") == (True, None)          # no rows: nothing to judge (the excluded path clears it as before)
    assert db_readers.load_nav_class_currency(conn, "NONE").empty


def test_quarantine_then_reset_of_an_excluded_fund(pg_session_conn, pg_conn_module_schema):
    conn = pg_session_conn
    _schema(conn, pg_conn_module_schema)
    for t in ("fund_metrics", "fund_metric_timeseries", "fund_metric_alerts", "fund_metric_state"):
        conn.execute(f"CREATE TABLE {t} (isin text)")
    conn.execute("INSERT INTO nav_sources VALUES ('X', 'INVALID_NAV'), ('Y', 'RECALCULATE_METRICS')")
    rp._reset_invalid_nav_flag(conn, "X", dry_run=True)
    assert conn.execute("SELECT data_status FROM nav_sources WHERE isin='X'").fetchone()[0] == "INVALID_NAV"
    rp._reset_invalid_nav_flag(conn, "X", dry_run=False)
    rp._reset_invalid_nav_flag(conn, "Y", dry_run=False)
    assert [tuple(r) for r in conn.execute("SELECT isin, data_status FROM nav_sources ORDER BY 1").fetchall()] == \
        [("X", "OK"), ("Y", "RECALCULATE_METRICS")]                            # only INVALID_NAV is reset
    rp._quarantine_invalid_nav(conn, "X", dry_run=False)
    assert conn.execute("SELECT data_status FROM nav_sources WHERE isin='X'").fetchone()[0] == "INVALID_NAV"


def test_the_check_runs_inside_the_excluded_branch_before_its_clearing_and_behind_its_switch():
    src = Path(rp.__file__).read_text(encoding="utf-8")
    branch = src.index("if eur_excluded(nav_df):")
    switch = src.index("if shared_config.NAV_VALIDATE_CCY_EXCLUDED_ENABLED:", branch)
    check = src.index("_validate_ccy_excluded_nav(conn, isin)", branch)
    quarantine = src.index("_quarantine_invalid_nav(conn, isin, dry_run)", check)
    reset = src.index("_reset_invalid_nav_flag(conn, isin, dry_run)", check)
    clearing = src.index("_clear_insufficient_history(conn, isin", branch)
    main_check = src.index("ok, err = validate_nav(nav_df)")
    assert branch < switch < check < quarantine < reset < clearing < main_check
