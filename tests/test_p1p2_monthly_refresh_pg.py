# tests/test_p1p2_monthly_refresh_pg.py
# -*- coding: utf-8 -*-
"""FND-0448: p2_stamps on real Postgres rows. A P2 run served from the cache (processed=0, every fund a cache hit) after a NAV re-stamp is a full run
(2026-11-28: processed=0 skipped=3746 was read as no run, a false STALE / exit 6); a sample run, an ERROR run and a message whose only large number is
defl_skipped are not. Real statement, throwaway per-test schema.

    python scripts/gov/delivery/run_pg_tests.py -- tests/test_p1p2_monthly_refresh_pg.py
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
for _p in (_ROOT, _ROOT / "scripts" / "launch"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import p1p2_monthly_refresh as M  # noqa: E402

N_ACTIVE = 50                                                       # threshold = ceil(50 * P3_MIN_UNIFORM_METRICS_SHARE)
T0 = datetime(2026, 11, 28, 20, 0, tzinfo=timezone.utc)


def _msg(processed, skipped, defl_skipped=0, errors=0):
    return (f"run_id=r processed={processed} skipped={skipped} errors={errors} warnings=0 defl_skipped={defl_skipped} "
            "written=0 ts_pruned=0 quarantined=0")


def _world(conn, schema, runs):
    conn.execute(f"SET search_path = {schema}")
    conn.execute("DROP TABLE IF EXISTS fund_master, fund_nav_monthly, p2_pipeline_log")
    conn.execute("CREATE TABLE fund_master (isin text PRIMARY KEY, in_current_universe smallint)")
    conn.execute("CREATE TABLE fund_nav_monthly (isin text NOT NULL, date date NOT NULL, nav double precision, ingested_at timestamptz, PRIMARY KEY (isin, date))")
    conn.execute("CREATE TABLE p2_pipeline_log (id bigserial PRIMARY KEY, isin text, step text, status text, message text, created_at timestamptz)")
    for i in range(N_ACTIVE):
        conn.execute("INSERT INTO fund_master VALUES (%s, 1)", (f"F{i:03d}",))
        conn.execute("INSERT INTO fund_nav_monthly VALUES (%s, '2026-11-27', 1.0, %s)", (f"F{i:03d}", T0))      # the NAV re-stamp at T0
    conn.execute("INSERT INTO fund_master VALUES ('OUT', 0)")
    conn.execute("INSERT INTO fund_nav_monthly VALUES ('OUT', '2026-11-27', 1.0, %s)", (T0,))                    # out of the universe: not active
    for minutes, status, message in runs:
        conn.execute("INSERT INTO p2_pipeline_log (step, status, message, created_at) VALUES ('RUN_SUMMARY', %s, %s, %s)",
                     (status, message, T0 + timedelta(minutes=minutes)))
    conn.commit()


def test_a_cache_served_run_after_the_nav_write_is_a_full_run(pg_session_conn, pg_conn_module_schema):
    _world(pg_session_conn, pg_conn_module_schema, [(-60, "OK", _msg(N_ACTIVE, 0)), (2, "OK", _msg(0, N_ACTIVE + 10))])
    nav_write, full_run = M.p2_stamps(pg_session_conn)
    assert full_run == T0 + timedelta(minutes=2)
    assert M.p2_reasons(nav_write, full_run) == []                  # no false STALE


def test_sample_error_and_defl_skipped_runs_are_not_full_runs(pg_session_conn, pg_conn_module_schema):
    runs = [(-60, "OK", _msg(N_ACTIVE, 0)),                          # the last real full run, before the NAV write
            (1, "OK", _msg(0, 40)),                                  # a 40-fund sample run
            (2, "ERROR", _msg(0, N_ACTIVE)),                         # a run that ended in ERROR
            (3, "OK", _msg(0, 1, defl_skipped=N_ACTIVE * 3)),        # only defl_skipped is large
            (4, "OK", "run_id=r skipped=500")]                      # no processed= at all
    _world(pg_session_conn, pg_conn_module_schema, runs)
    nav_write, full_run = M.p2_stamps(pg_session_conn)
    assert full_run == T0 - timedelta(minutes=60)
    assert M.p2_reasons(nav_write, full_run) != []                  # still stale: no full run after the NAV write


def test_processed_and_skipped_add_up_and_errors_do_not_count(pg_session_conn, pg_conn_module_schema):
    from shared.config import P3_MIN_UNIFORM_METRICS_SHARE
    import math
    need = math.ceil(N_ACTIVE * P3_MIN_UNIFORM_METRICS_SHARE)
    _world(pg_session_conn, pg_conn_module_schema, [(1, "OK", _msg(need - 5, 5, errors=0)), (2, "OK", _msg(need - 5, 4, errors=10))])
    assert M.p2_stamps(pg_session_conn)[1] == T0 + timedelta(minutes=1)
