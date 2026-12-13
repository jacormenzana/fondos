# proyecto2/tests/pipeline/test_p2_run_e2e_fnd0438_pg.py
# -*- coding: utf-8 -*-
"""FND-0438 audit 1: one whole P2 run (run_pipeline.run, its own connection and commits) on a throwaway database built from the real DDL. What the run no longer produces is gone, what a missing GLOBAL
input keeps from being judged stays, an SRRI that cannot be computed is NULL, and the gate leaves its result without changing the run. Run: python scripts/gov/delivery/run_pg_tests.py -- -k p2_run_e2e"""
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[3]
for _p in (_ROOT, _ROOT / "proyecto2"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import numpy as np
import pandas as pd

from shared import config as cfg
from shared import p2_dq_gate as g
from src.pipeline import run_pipeline as rp

FUNDS = [f"ES{k:010d}" for k in range(1, 8)]                     # one category of seven funds: enough peers for the category percentiles
A, YOUNG = FUNDS[0], FUNDS[6]
PRUNED = [("return_ann", "rolling_10y", 0), ("return_ann", "rolling_10y", 1), ("sharpe_pctile_self", "rolling_10y", 0), ("sharpe_pctile_cat", "rolling_10y", 0)]      # an uncovered window: FND-0443's rule
GONE = [("fx_volatility_ann", "since_inception", 0), ("srri_nav", "crisis_2008", 0), ("ret_vol_simple", "rolling_3m", 0), ("sharpe_pctile_self", "rolling_5y", 0),   # 66 months = 7 five-year points, under 12
        ("sharpe_pctile_cat", "since_inception", 0), ("sharpe_zscore_cat", "since_inception", 0)]
KEPT = [("beta_oil", "since_inception", 0), ("momentum_1y", "since_inception", 0), ("return_ann_expansion", "since_inception", 0), ("short_vol_adj", "rolling_3m", 0), ("someone_elses_metric", "since_inception", 0)]


def _seed(conn):
    last = pd.Timestamp.today().normalize().replace(day=1) - pd.Timedelta(days=1)
    dates = pd.date_range(end=last, periods=66, freq="ME")
    rng = np.random.default_rng(7)
    for d, v in zip(pd.date_range(end=last, periods=90, freq="ME"), 100 * 1.002 ** np.arange(90)):
        conn.execute("INSERT INTO series_inflation (date, geography, ipc_index, source) VALUES (%s, 'ES', %s, 'INE')", (d.date(), float(v)))
    for isin in FUNDS:
        conn.execute("INSERT INTO fund_master (isin, fund_name, fund_nature, fund_currency, asset_currency, hedging_policy, heuristic_block, heuristic_core, in_current_universe) "
                     "VALUES (%s, %s, 'Mixtos', 'EUR', 'EUR', 'Unhedged', 'mixtos', 1, 1)", (isin, f"FUND {isin}"))
        conn.execute("INSERT INTO nav_sources (isin, source, status, data_status, last_checked) VALUES (%s, 'MORNINGSTAR', 'OK', 'OK', current_date)", (isin,))
        own = dates[-12:] if isin == YOUNG else dates
        for d, v in zip(own, 100 * np.cumprod(1 + rng.normal(0.004, 0.02, len(own)))):
            conn.execute("INSERT INTO fund_nav_monthly (isin, date, nav, nav_currency) VALUES (%s, %s, %s, 'EUR')", (isin, d.date(), float(v)))
    for metric, horizon, rf in PRUNED + GONE + KEPT:
        conn.execute("INSERT INTO fund_metrics (isin, metric, horizon, value, real_flag, metric_version, calculation_date, source_rows, algorithm_version, batch_id) "
                     "VALUES (%s, %s, %s, 0.5, %s, %s, '2026-01-01', 60, '20260101', 'OLD')", (A, metric, horizon, rf, "d1" if metric.startswith("short_") else "v1"))


def _stored(conn, isin):
    return {(r[0], r[1], r[2]): (r[3], r[4]) for r in conn.execute("SELECT metric, horizon, real_flag, value, batch_id FROM fund_metrics WHERE isin = %s", (isin,)).fetchall()}


def _gate_rows(conn):
    return conn.execute("SELECT horizon, status, message FROM p2_pipeline_log WHERE step = 'DQ_GATE' ORDER BY id").fetchall()


def test_a_full_run_leaves_only_what_it_produces(pg_fresh_db, monkeypatch):
    conn = pg_fresh_db
    _seed(conn)
    assert cfg.P2_STALE_ROW_SWEEP_ENABLED is True and cfg.P2_DQ_GATE_MODE == "SHADOW"

    assert rp.run(force=True) == 0
    a = _stored(conn, A)
    assert not set(PRUNED + GONE) & set(a)
    assert {k: a[k][1] for k in KEPT} == {k: "OLD" for k in KEPT}                        # no macro factors, no regime history, no daily series: an outage deletes nothing
    assert ("return_ann", "rolling_5y", 0) in a and a[("sharpe_pctile_self", "rolling_3y", 0)][0] is not None and ("sharpe_pctile_cat", "rolling_3y", 0) in a
    assert 1 <= a[("srri_nav", "since_inception", 0)][0] <= 7
    assert conn.execute("SELECT count(*) FROM fund_metrics WHERE metric = 'srri_nav' AND value = 0").fetchone()[0] == 0
    young = _stored(conn, YOUNG)
    assert young[("srri_nav", "since_inception", 0)][0] is None             # 12 NAV: no class

    gate = _gate_rows(conn)
    assert [r[0] for r in gate] == list(g.RULES) and all(r[2].startswith("mode=SHADOW ") for r in gate)
    summary = conn.execute("SELECT status, message FROM p2_pipeline_log WHERE step = 'RUN_SUMMARY' ORDER BY id DESC LIMIT 1").fetchone()
    assert summary[0] == "OK" and f"rows_swept={len(GONE)} " in summary[1]

    assert rp.run(isins=[A], force=True) == 0                                             # a targeted run: same result, and it does not judge the whole store
    assert set(_stored(conn, A)) == set(a) and len(_gate_rows(conn)) == len(g.RULES)

    monkeypatch.setattr(cfg, "P2_DQ_GATE_MODE", "ENFORCE")                                # the kept leftovers (20260101, no state row) are not judged; nothing HARD may remain
    hard = [f for f in g.run_gate(conn, "ENFORCE").findings if f.severity == g.SEV_HARD]
    assert {f.code for f in hard} <= {"NOT_THE_EVALUATED_VERSION"}, hard


def test_the_switch_off_keeps_every_row(pg_fresh_db, monkeypatch):
    conn = pg_fresh_db
    _seed(conn)
    monkeypatch.setattr(cfg, "P2_STALE_ROW_SWEEP_ENABLED", False)
    monkeypatch.setattr(cfg, "P2_DQ_GATE_MODE", "OFF")
    assert rp.run(force=True) == 0
    assert set(GONE) | set(KEPT) <= set(_stored(conn, A)) and _gate_rows(conn) == []
