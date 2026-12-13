# proyecto2/tests/writers/test_stale_sweep_fnd0438.py
# -*- coding: utf-8 -*-
"""FND-0438 audit 1: which rows of a recomputed fund go, which families count as evaluated, and what the gate may do to a run. Pure: no DB (that is test_stale_sweep_fnd0438_pg.py)."""
import logging
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[3]
for _p in (_ROOT, _ROOT / "proyecto2"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import pandas as pd
import pytest

from shared import p2_dq_gate as g
from src.calculations import currency_factor as fx
from src.pipeline import run_pipeline as rp
from src.writers.metrics_writer import stale_keys

ROWS = [("fx_volatility_ann", "since_inception", 0, "v1"), ("return_ann", "rolling_10y", 0, "v1"), ("return_ann", "rolling_10y", 1, "v1"), ("srri_nav", "crisis_2022", 0, "v1"),
        ("max_dd_pctile_self", "rolling_3y", 0, "v1"), ("sharpe_pctile_cat", "rolling_3y", 0, "v1"), ("sharpe_zscore_cat", "rolling_3y", 0, "v1"), ("beta_oil", "since_inception", 0, "v1"),
        ("return_ann_expansion", "since_inception", 0, "v1"), ("short_vol_adj", "rolling_3m", 0, "d1"), ("someone_elses_metric", "since_inception", 0, "v1")]


def _gone(families, **kw):
    return {(m, h, rf) for m, h, rf, _ in stale_keys(ROWS, families, **kw)}


def test_every_family_sweeps_its_own_rows_and_only_them():
    assert _gone({"fx"}) == {("fx_volatility_ann", "since_inception", 0)}
    assert _gone({"risk"}) == {("return_ann", "rolling_10y", 0), ("return_ann", "rolling_10y", 1), ("srri_nav", "crisis_2022", 0)}
    assert _gone({"rolling"}) == {("max_dd_pctile_self", "rolling_3y", 0)}                # the category signals are written later, by their own sweep
    assert _gone({"macro", "regime"}) == {("beta_oil", "since_inception", 0), ("return_ann_expansion", "since_inception", 0)}
    assert _gone(set()) == set()


def test_an_unregistered_metric_is_never_deleted():
    every = {d.family for d in g.REGISTRY.values()}
    assert {r[0] for r in ROWS} - {m for m, _, _ in _gone(every)} == {"someone_elses_metric", "sharpe_pctile_cat", "sharpe_zscore_cat"}


def test_without_cpi_the_real_rows_stay_and_a_horizon_run_sweeps_only_its_horizons():
    assert _gone({"risk"}, real_available=False) == {("return_ann", "rolling_10y", 0), ("srri_nav", "crisis_2022", 0)}
    assert _gone({"risk", "short"}, horizons=["rolling_10y"]) == {("return_ann", "rolling_10y", 0), ("return_ann", "rolling_10y", 1)}


def _ctx(**kw):
    d = dict(isin="A", conn=None, nav_df=pd.DataFrame({"nav": [1.0] * 60}), fund_nature="Mixtos", fund_currency="EUR", hedging_policy="Hedged", asset_currency="USD",
             regime_df=pd.DataFrame({"regime": ["x"]}), has_macro=True)
    return rp._FundMetricCtx(**{**d, **kw})


def _spec(name):
    return next(s for s in rp._PER_FUND_METRIC_FAMILIES if s.name == name)


def test_a_missing_global_input_is_an_outage_not_an_answer(monkeypatch):
    want = lambda n: True                                                                 # noqa: E731
    for name in ("momentum", "capture"):
        assert rp._family_evaluated(_spec(name), _ctx(), 0, want)
        assert rp._family_evaluated(_spec(name), _ctx(has_macro=False), 0, want)           # a short fund: the answer is "nothing"
        assert not rp._family_evaluated(_spec(name), _ctx(has_macro=False, macro_loaded=False), 0, want)
    assert rp._family_evaluated(_spec("regime"), _ctx(), 0, want)
    assert not rp._family_evaluated(_spec("regime"), _ctx(regime_df=pd.DataFrame()), 0, want)
    monkeypatch.setattr(rp, "fx_series_missing", lambda *a: True)
    assert not rp._family_evaluated(_spec("fx"), _ctx(), 0, want) and rp._family_evaluated(_spec("fx"), _ctx(), 3, want)
    monkeypatch.setattr(rp, "fx_series_missing", lambda *a: False)
    assert rp._family_evaluated(_spec("fx"), _ctx(), 0, want)                             # a hedged fund: no currency contribution, its old rows go
    assert not rp._family_evaluated(_spec("fx"), _ctx(), 0, lambda n: False)              # served from the cache or filtered out by --metrics


def test_fx_series_missing_only_when_the_exposure_exists_and_its_series_does_not(monkeypatch):
    loaded = {}
    monkeypatch.setattr(fx, "load_fx_eur_divisa", lambda conn, ccy: loaded.get(ccy))
    ccy = sorted(fx._FX_INDICATORS)[0]
    assert fx.fx_series_missing(None, "EUR", ccy) is True
    loaded[ccy] = pd.Series([1.0])
    assert fx.fx_series_missing(None, "EUR", ccy) is False
    assert fx.fx_series_missing(None, "EUR", "EUR") is False and fx.fx_series_missing(None, "EUR", None) is False


def test_the_registry_agrees_with_the_pipeline():
    from src.utils.family_versions import ALL_FAMILIES
    from src.calculations import srri
    assert {d.family for d in g.REGISTRY.values()} == set(ALL_FAMILIES) and g.SRRI_VOL_CAP == srri._VOL_SANITY_CAP
    assert all(g.metric_def(m) for m in rp._P3_CONSUMED_METRICS)


# ------------------------------------------------------------------------------------------ the gate hook
class _Conn:
    def rollback(self):
        pass


def _hook(monkeypatch, mode, result=None, error=None):
    logged = []
    monkeypatch.setattr(rp.shared_config, "P2_DQ_GATE_MODE", mode)
    def run_gate(conn, m):
        if error:
            raise error
        return result
    monkeypatch.setattr(rp.p2_dq_gate, "run_gate", run_gate)
    monkeypatch.setattr(rp, "_log", lambda conn, isin, step, status, horizon, message, dry: logged.append((step, status, horizon, message)))
    return rp._run_dq_gate(_Conn(), logging.getLogger("t")), logged


FAIL = g.GateResult(findings=[g.Finding("c2", g.SEV_HARD, "NOT_THE_EVALUATED_VERSION", 3, 2, "x")])


def test_shadow_logs_every_rule_and_never_changes_the_run(monkeypatch):
    ok, logged = _hook(monkeypatch, "SHADOW", FAIL)
    assert ok is True and [(s, h, st) for s, st, h, _ in logged] == [("DQ_GATE", r, "FAIL" if r == "c2" else "PASS") for r in g.RULES]
    assert "NOT_THE_EVALUATED_VERSION 3 rows/2 funds" in logged[-1][3] and logged[0][3] == "mode=SHADOW no finding"
    assert _hook(monkeypatch, "SHADOW", error=RuntimeError("boom"))[0] is True
    assert _hook(monkeypatch, "OFF", error=RuntimeError("not called")) == (True, [])


def test_enforce_fails_the_run_on_a_hard_finding_and_on_a_gate_that_did_not_run(monkeypatch):
    assert _hook(monkeypatch, "ENFORCE", FAIL)[0] is False
    assert _hook(monkeypatch, "ENFORCE", g.GateResult(findings=[g.Finding("b1", g.SEV_WARN, "REPEATED_VALUE", 3, 2, "x")]))[0] is True
    assert _hook(monkeypatch, "ENFORCE", error=RuntimeError("boom"))[0] is False


def test_the_gate_runs_before_the_matview_refresh_and_the_sweep_before_the_commit():
    src = (_ROOT / "proyecto2" / "src" / "pipeline" / "run_pipeline.py").read_text(encoding="utf-8")
    body = src[src.index("def run("):]
    assert body.index("_run_dq_gate(conn, logger)") < body.index("_refresh_gold_matviews(conn, logger)")
    assert body.index("_write_timeseries(") < body.index("_sweep_unproduced(conn, isin") < body.index("_sweep_category_signals(conn")
