# proyecto2/tests/writers/test_stale_sweep_fnd0438_pg.py
# -*- coding: utf-8 -*-
"""FND-0438 audit 1 on a real Postgres: the two sweeps of the P2 writer (they replace FND-0401's delete_unproduced). Run: python scripts/gov/delivery/run_pg_tests.py -- -k stale_sweep"""
from src.writers.metrics_writer import begin_immediate, sweep_category_signals, sweep_unproduced, write_metrics
from tests.writers.test_metrics_writer_pg import _make_fund_metrics


def _row(metric, rf=0):
    return {"metric": metric, "value": 1.5, "real_flag": rf, "source_rows": 36}


def _seed(conn, schema):
    conn.execute(f"SET search_path = {schema}")
    _make_fund_metrics(conn)
    old = dict(dry_run=False, algorithm_version="V1", batch_id="OLD")
    for isin in ("ES0001", "ES0002"):
        write_metrics(conn, isin, [_row("return_ann"), _row("return_ann", 1), _row("fx_volatility_ann"), _row("beta_oil"), _row("return_ann_expansion")], "since_inception", metric_version="v1", **old)
        write_metrics(conn, isin, [_row("srri_nav")], "crisis_2022", metric_version="v1", **old)
        write_metrics(conn, isin, [_row("max_dd_pctile_self"), _row("sharpe_pctile_cat"), _row("sharpe_zscore_cat"), _row("return_ann_pctile_cat", 1)], "rolling_3y", metric_version="v1", **old)
        write_metrics(conn, isin, [_row("short_vol_adj")], "rolling_3m", metric_version="d1", **old)
    write_metrics(conn, "ES0001", [_row("return_ann")], "since_inception", dry_run=False, algorithm_version="V2", batch_id="NEW", metric_version="v1")


def _stored(conn, isin):
    return {tuple(r) for r in conn.execute("SELECT metric, horizon, real_flag FROM fund_metrics WHERE isin = %s", (isin,)).fetchall()}


def test_the_sweep_deletes_what_the_evaluated_families_did_not_rewrite(pg_session_conn, pg_conn_module_schema):
    conn = pg_session_conn
    _seed(conn, pg_conn_module_schema)
    before, other = _stored(conn, "ES0001"), _stored(conn, "ES0002")
    families = {"risk", "fx", "rolling", "short", "regime"}                                # the macro fit was kept by its quarterly cadence
    assert sweep_unproduced(conn, "ES0001", families, "NEW", True) == 0 and _stored(conn, "ES0001") == before          # a dry run deletes nothing
    begin_immediate(conn)
    assert sweep_unproduced(conn, "ES0001", families, "NEW", False) == 6
    conn.execute("ROLLBACK")
    assert _stored(conn, "ES0001") == before                                               # it lives in the caller's transaction
    assert sweep_unproduced(conn, "ES0001", families, "NEW", False, real_available=False) == 5
    assert ("return_ann", "since_inception", 1) in _stored(conn, "ES0001")                  # no CPI today: the real row is not judged
    assert sweep_unproduced(conn, "ES0001", families, "NEW", False) == 1
    assert _stored(conn, "ES0001") == {("return_ann", "since_inception", 0), ("beta_oil", "since_inception", 0), ("sharpe_pctile_cat", "rolling_3y", 0), ("sharpe_zscore_cat", "rolling_3y", 0),
                                       ("return_ann_pctile_cat", "rolling_3y", 1)}
    assert sweep_unproduced(conn, "ES0001", families, "NEW", False) == 0                    # idempotent
    assert _stored(conn, "ES0002") == other


def test_the_category_sweep_deletes_the_ranks_the_snapshot_did_not_write(pg_session_conn, pg_conn_module_schema):
    conn = pg_session_conn
    _seed(conn, pg_conn_module_schema)
    write_metrics(conn, "ES0001", [_row("sharpe_pctile_cat")], "rolling_3y", dry_run=False, algorithm_version="V2", batch_id="NEW", metric_version="v1")
    other = _stored(conn, "ES0002")
    assert sweep_category_signals(conn, ["ES0001"], "NEW", True) == 0
    assert sweep_category_signals(conn, ["ES0001"], "NEW", False, real_available=False) == 1     # the nominal z-score; the real rank is not judged without CPI
    assert sweep_category_signals(conn, ["ES0001"], "NEW", False) == 1
    left = _stored(conn, "ES0001")
    assert ("sharpe_pctile_cat", "rolling_3y", 0) in left and ("max_dd_pctile_self", "rolling_3y", 0) in left and not any(m.endswith("_zscore_cat") for m, _, _ in left)
    assert _stored(conn, "ES0002") == other                                                  # a fund outside the snapshot is not judged
    assert sweep_category_signals(conn, [], "NEW", False) == 0
