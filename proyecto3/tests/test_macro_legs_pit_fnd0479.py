# proyecto3/tests/test_macro_legs_pit_fnd0479.py
# -*- coding: utf-8 -*-
"""
FND-0479 Phase 1b: the within-nature macro legs in the PIT backtest (pit_candidates.pit_scores, pit_run.compute_pit_scores).
The legs act only when asked, never without their inputs, never with data after t (bit-exact), and their signature is part of the score
cache key only when ON. Synthetic universe, no DB (R-7).

    python -m pytest proyecto3/tests/test_macro_legs_pit_fnd0479.py -q
"""

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from proyecto3.src import pit_macro
from proyecto3.src.pit_baselines import flatten_score_detail
from proyecto3.src.pit_cache import ParquetCache
from proyecto3.src.pit_candidates import pit_scores
from proyecto3.src.pit_metrics import expanding_risk_metrics
from proyecto3.src.pit_peer_metrics import alpha_persistence, capture_ratios, momentum_rank
from proyecto3.src.pit_run import PitInputs, compute_pit_scores
from shared import config as cfg

from proyecto3.tests._model_before_jan2027 import model_before_jan2027  # noqa: E402,F401

pytestmark = pytest.mark.usefixtures("model_before_jan2027")      # this module tests the mechanism on synthetic funds, not the shipped model

N = 100
MONTHS = pd.date_range("2005-01-31", periods=N, freq=pd.offsets.MonthEnd())
NATURES = ("Renta Variable", "Mixtos", "Renta Fija Flexible")
REGIMES = pd.Series(["Expansion"] * 50 + ["Crisis_Financiera"] * 30 + ["Shock_Energetico"] * 20, index=MONTHS)
AT = pd.DatetimeIndex(MONTHS[[40, 55, 60, 65, 70, 85, 90]])
BETAS = ("beta_spread_hy", "beta_vix", "beta_oil", "beta_rate_eu", "macro_r2")


@pytest.fixture(autouse=True)
def _few_families(monkeypatch):
    monkeypatch.setattr(cfg, "MACRO_LEGS_MIN_FAMILIES", 5)


def _world():
    rng = np.random.default_rng(7)
    isins, nat = [], []
    for k, n in enumerate(NATURES):
        for j in range(12):
            isins.append(f"{'RMF'[k]}{j:02d}")
            nat.append(n)
    mu = np.repeat([0.005, 0.003, 0.002], 12) + rng.normal(0, 0.0005, len(isins))
    sd = np.repeat([0.035, 0.02, 0.01], 12)
    nav = pd.DataFrame(100.0 * np.cumprod(1 + rng.normal(mu, sd, (N, len(isins))), axis=0), index=MONTHS, columns=isins)
    attrs = pd.DataFrame({"Fund_Name": isins, "Fund_Nature": nat, "srri_kiid": 4.0, "Investment_Focus": "Global",
                          "Credit_Quality": "Investment Grade", "Ongoing_Charge": 0.01, "SRRI_Quality_Flag": "OK",
                          "fund_family_id": [None] * len(isins), "Management_Company": [f"M{i}" for i in range(len(isins))],
                          "In_Current_Universe": 1}, index=pd.Index(isins, name="isin"))
    grid = MONTHS[24::3]                                                   # quarterly evaluation dates, as pit_macro
    macro = {b: pd.DataFrame(rng.normal(0, 0.05, (len(grid), len(isins))) + rng.normal(0, 0.05, len(isins)), index=grid, columns=isins)
             for b in BETAS}
    return nav, attrs, macro


@pytest.fixture(scope="module")
def world():
    nav, attrs, macro = _world()
    nature = attrs["Fund_Nature"]
    risk = expanding_risk_metrics(nav, None, None)
    peers = {**alpha_persistence(nav, nature), **capture_ratios(nav, nature)}
    mom = momentum_rank(risk["return_ann"], nature, AT, max_stale_days=60)
    return nav, attrs, macro, risk, peers, mom


def _score(world, macro=None, vol=None, at=AT, **kw):
    nav, attrs, macro0, risk, peers, mom = world
    return pit_scores(at, risk, peers, attrs, REGIMES, momentum=mom, macro=macro0 if macro is None else macro,
                      macro_vol=(risk["vol_ann"] if vol is None else vol), log_universe=False, **kw)


def test_on_without_its_inputs_is_an_error(world):
    nav, attrs, macro, risk, peers, mom = world
    with pytest.raises(ValueError, match="group B betas"):
        pit_scores(AT, risk, peers, attrs, REGIMES, momentum=mom, macro=None, macro_vol=risk["vol_ann"], macro_legs=True)
    with pytest.raises(ValueError, match="vol_ann panel"):
        pit_scores(AT, risk, peers, attrs, REGIMES, momentum=mom, macro=macro, macro_vol=None, macro_legs=True)


def test_off_is_the_scoring_of_before_and_on_moves_only_family_months(world):
    nav, attrs, macro, risk, peers, mom = world
    before, _ = pit_scores(AT, risk, peers, attrs, REGIMES, momentum=mom, macro=macro, log_universe=False)      # no FND-0479 argument at all
    off, _ = _score(world, macro_legs=False)
    on, _ = _score(world, macro_legs=True, macro_families=("crisis",), keep_detail=True)
    pd.testing.assert_frame_equal(before, off)
    key = ["as_of", "isin", "subportfolio"]
    m = off.merge(on.drop(columns="detail"), on=key, suffixes=("_off", "_on"))
    crisis = m["as_of"].isin(MONTHS[50:80])
    assert (m.loc[~crisis, "score_final_off"] == m.loc[~crisis, "score_final_on"]).all()           # crisis family: only Crisis_Financiera months
    assert (m.loc[crisis, "score_final_off"] != m.loc[crisis, "score_final_on"]).any()
    det = flatten_score_detail(on)
    assert [c for c in det.columns if c.startswith("m_macro_")]
    assert det.loc[~det["as_of"].isin(MONTHS[50:80]), [c for c in det.columns if c.startswith("m_macro_")]].isna().all().all()


def test_rows_after_t_never_change_the_multipliers_at_t(world):
    """Bit-exact: garbage in every macro and vol_ann row after t leaves every score and every leg factor at dates <= t unchanged."""
    nav, attrs, macro, risk, peers, mom = world
    t = MONTHS[65]
    rng = np.random.default_rng(99)
    def garbage(f, draw):
        g = f.copy()
        late = g.index > t
        g.loc[late] = draw((int(late.sum()), g.shape[1]))
        return g
    bad_macro = {k: garbage(v, lambda sh: rng.normal(0, 5, sh)) for k, v in macro.items()}
    bad_vol = garbage(risk["vol_ann"], lambda sh: rng.uniform(0, 3, sh))
    kw = dict(macro_legs=True, macro_families=("crisis", "inflation"), keep_detail=True)
    a, _ = _score(world, **kw)
    b, _ = _score(world, macro=bad_macro, vol=bad_vol, **kw)
    sel = lambda s: s[s["as_of"] <= t].reset_index(drop=True)
    pd.testing.assert_frame_equal(sel(a).drop(columns="detail"), sel(b).drop(columns="detail"), check_exact=True)
    pd.testing.assert_frame_equal(flatten_score_detail(sel(a)), flatten_score_detail(sel(b)), check_exact=True)
    assert (flatten_score_detail(sel(a)).filter(like="m_macro_").notna().sum().sum()) > 0              # the legs did act before t
    later = lambda s: s[s["as_of"] > t].reset_index(drop=True)
    assert not later(a)["score_final"].equals(later(b)["score_final"])                                  # and the garbage does reach later dates


# ---------------- compute_pit_scores: errors and the cache key ----------------

def _inputs(nav, attrs):
    ipc = pd.DataFrame({"date": pd.date_range("2003-01-31", periods=N + 36, freq=pd.offsets.MonthEnd()),
                        "ipc_index": 100.0 * np.cumprod(np.full(N + 36, 1.002))})
    rate = pd.DataFrame({"date": pd.date_range("2005-01-31", periods=N + 30, freq=pd.offsets.MonthEnd()), "rate": 0.01})
    return PitInputs(nav=nav, attrs=attrs, ipc=ipc, rate=rate, daily_chunks=None, macro=pd.DataFrame({"x": [1.0]}), fund_geo=None)


def test_compute_pit_scores_keys_the_legs_only_when_on(world, monkeypatch, tmp_path):
    nav, attrs, macro, risk, peers, mom = world
    monkeypatch.setattr(pit_macro, "expanding_macro_metrics", lambda *a, **k: {b: f.copy() for b, f in macro.items()})
    inputs, cache = _inputs(nav, attrs), ParquetCache(tmp_path)
    reg = REGIMES
    off = compute_pit_scores(inputs, AT, reg, cache, macro_variant="iterative_hy", macro_legs=False)
    off2 = compute_pit_scores(inputs, AT, reg, cache, macro_variant="iterative_hy")                    # None = the switch, OFF: same key
    on = compute_pit_scores(inputs, AT, reg, cache, macro_variant="iterative_hy", macro_legs=True, macro_families=("crisis",))
    on2 = compute_pit_scores(inputs, AT, reg, cache, macro_variant="iterative_hy", macro_legs=True, macro_families=("crisis",))
    infl = compute_pit_scores(inputs, AT, reg, cache, macro_variant="iterative_hy", macro_legs=True, macro_families=("inflation",))
    assert off.cache_hits["scoring"] is False and off2.cache_hits["scoring"] is True
    assert on.cache_hits["scoring"] is False and on2.cache_hits["scoring"] is True and infl.cache_hits["scoring"] is False
    assert not off.scores["score_final"].equals(on.scores["score_final"])
    assert set(on.cache_keys) == {"risk", "macro", "score"} and on.cache_keys["risk"] == off.cache_keys["risk"]
    assert on.cache_keys["macro"] == off.cache_keys["macro"] and on.cache_keys["score"] != off.cache_keys["score"]
    with pytest.raises(ValueError, match="no group B betas"):
        compute_pit_scores(inputs, AT, reg, ParquetCache(tmp_path, enabled=False), macro_variant=None, macro_legs=True)
