# proyecto3/tests/test_macro_legs_scorer_fnd0479.py
# -*- coding: utf-8 -*-
"""
FND-0479 Phase 1b: the within-nature macro legs inside the scorer (fund_scorer.score_funds_from_df, scoring_metric_requests).
OFF is byte-identical to the scorer before FND-0479 (golden written from commit 1e6ce32); ON multiplies score_final of eligible funds by
macro_mult and records the applied factors in mult_detail; the shadow switch only adds macro_mult_shadow. R-7: no DB, no pipeline import.

    python -m pytest proyecto3/tests/test_macro_legs_scorer_fnd0479.py -q
"""

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from proyecto3.src import fund_scorer as fs
from proyecto3.src import macro_legs as ml
from proyecto3.src.pit_baselines import flatten_score_detail
from proyecto3.tests._golden_scorer_off import GOLDEN, snapshot
from proyecto3.tests._scoring_fixture import make_scoring_frame
from shared import config as cfg

CRISIS, SHOCK = "Crisis_Financiera", "Shock_Energetico"


@pytest.fixture
def few_families(monkeypatch):
    """The fixture frame has 16 funds per nature: lower the minimum so the legs act (the minimum itself is tested in test_macro_legs_fnd0479)."""
    monkeypatch.setattr(cfg, "MACRO_LEGS_MIN_FAMILIES", 5)


def _frame(seed: int = 21) -> pd.DataFrame:
    df = make_scoring_frame(seed=seed)
    df["vol_ann"] = np.random.default_rng(seed + 1).uniform(0.01, 0.25, len(df))
    return df


def _cols(res):
    return res[["isin", "subportfolio", "score_base", "multiplier", "score_final", "eligible"]].reset_index(drop=True)


# ---------------- OFF: byte-identical ----------------

def test_off_is_byte_identical_to_the_scorer_before_fnd0479():
    assert cfg.MACRO_LEGS_CALIBRATED_ENABLED is False and cfg.MACRO_LEGS_SHADOW_ENABLED is False
    assert snapshot() == json.loads(GOLDEN.read_text(encoding="utf-8"))


def test_off_never_computes_the_legs_and_ignores_their_inputs(monkeypatch):
    monkeypatch.setattr(ml, "macro_leg_multipliers", lambda *a, **k: (_ for _ in ()).throw(AssertionError("called while OFF")))
    plain = fs.score_funds_from_df(make_scoring_frame(), CRISIS, verbose=False)
    loaded = fs.score_funds_from_df(_frame(), CRISIS, verbose=False)
    pd.testing.assert_frame_equal(_cols(plain), _cols(loaded))
    assert not any(k.startswith("macro_") for d in loaded["detail"] for k in {**d["mult_detail"], **d})


def test_requests_add_the_five_inputs_only_while_a_switch_is_on(monkeypatch):
    off = fs.scoring_metric_requests(CRISIS)
    assert not {m for m, _h, _r in off} & set(fs.MACRO_LEG_INPUTS)
    for switch in ("MACRO_LEGS_CALIBRATED_ENABLED", "MACRO_LEGS_SHADOW_ENABLED"):
        monkeypatch.setattr(cfg, switch, True)
        on = fs.scoring_metric_requests(CRISIS)
        assert on[:len(off)] == off and on[len(off):] == [(m, "since_inception", 0) for m in fs.MACRO_LEG_INPUTS]
        monkeypatch.setattr(cfg, switch, False)
    assert set(fs.MACRO_LEG_INPUTS) == {"beta_spread_hy", "beta_vix", "beta_oil", "beta_rate_eu", "vol_ann"}


# ---------------- ON ----------------

def test_on_multiplies_eligible_scores_and_records_the_factors(few_families):
    df = _frame()
    off = fs.score_funds_from_df(df, CRISIS, verbose=False, macro_legs=False)
    on = fs.score_funds_from_df(df, CRISIS, verbose=False, macro_legs=True, macro_families=("crisis",))
    mult = ml.macro_leg_multipliers(df, CRISIS, families=("crisis",))["macro_mult"]
    assert (mult != 1.0).sum() > 10                                            # the legs act on this frame
    m = off.merge(on, on=["isin", "subportfolio"], suffixes=("_off", "_on"))
    for _, r in m.iterrows():
        mm = float(mult[r["isin"]])
        if r["eligible_on"]:
            assert r["score_final_on"] == pytest.approx(r["score_base_on"] * r["multiplier_on"] * mm, abs=2e-4)   # score_base is stored rounded
        else:
            assert r["score_final_on"] == 0.0
        d = r["detail_on"]["mult_detail"]
        legs = {k: v for k, v in d.items() if k.startswith("macro_")}
        assert float(np.prod(list(legs.values()))) == pytest.approx(mm) if legs else mm == 1.0
    assert (m["multiplier_off"] == m["multiplier_on"]).all()                  # `multiplier` stays the regime multiplier (as for L2)


def test_the_flattened_macro_factors_explain_the_on_score_exactly(few_families):
    """What the gate reads (macro_legs_gate.on_multipliers): ON = OFF x the product of the m_macro_* columns of the flattened detail."""
    df = _frame()
    off = fs.score_funds_from_df(df, CRISIS, verbose=False, macro_legs=False).assign(as_of=pd.Timestamp("2008-10-31"))
    on = fs.score_funds_from_df(df, CRISIS, verbose=False, macro_legs=True, macro_families=("crisis",)).assign(as_of=pd.Timestamp("2008-10-31"))
    det = flatten_score_detail(on)
    cols = [c for c in det.columns if c.startswith("m_macro_")]
    assert cols and "m_macro_hy_malus" in cols
    factor = det[cols].fillna(1.0).prod(axis=1).to_numpy()
    both = on.assign(_f=factor).merge(off, on=["isin", "subportfolio"], suffixes=("", "_off"))     # the family dedup may keep another class ON
    both = both[both["eligible"]]
    assert len(both) > 30
    np.testing.assert_allclose(both["score_final"], both["score_final_off"] * both["_f"], atol=2e-4)
    mult = ml.macro_leg_multipliers(df, CRISIS, families=("crisis",))["macro_mult"]
    np.testing.assert_allclose(factor, mult.reindex(on["isin"]).to_numpy())


def test_on_outside_the_family_regimes_changes_nothing(few_families):
    df = _frame()
    off = fs.score_funds_from_df(df, CRISIS, verbose=False, macro_legs=False)
    infl = fs.score_funds_from_df(df, CRISIS, verbose=False, macro_legs=True, macro_families=("inflation",))   # inflation legs never act in a crisis
    pd.testing.assert_frame_equal(_cols(off), _cols(infl))
    assert not any(k.startswith("macro_") for d in infl["detail"] for k in d["mult_detail"])


def test_the_config_switch_is_the_default_and_an_explicit_choice_overrides_it(few_families, monkeypatch):
    df = _frame()
    explicit = fs.score_funds_from_df(df, SHOCK, verbose=False, macro_legs=True)
    monkeypatch.setattr(cfg, "MACRO_LEGS_CALIBRATED_ENABLED", True)
    by_config = fs.score_funds_from_df(df, SHOCK, verbose=False)
    forced_off = fs.score_funds_from_df(df, SHOCK, verbose=False, macro_legs=False)
    pd.testing.assert_frame_equal(_cols(explicit), _cols(by_config))
    assert not _cols(forced_off).equals(_cols(by_config))


def test_the_cap_correction_keeps_the_product_exact():
    legs = {"a": {"family": "crisis", "signal": "s", "tail": "low", "q": 0.2, "mult": 0.8, "regimes": (CRISIS,), "neutral_natures": ()},
            "b": {"family": "crisis", "signal": "s", "tail": "low", "q": 0.2, "mult": 0.8, "regimes": (CRISIS,), "neutral_natures": ()}}
    row = pd.Series({"a": 0.8, "b": 0.8, "macro_mult": 0.70})
    d = ml.detail_factors(row, legs)
    assert d["macro_a"] == 0.8 and d["macro_b"] == 0.8 and float(np.prod(list(d.values()))) == pytest.approx(0.70)
    assert ml.detail_factors(pd.Series({"a": 1.0, "b": 1.0, "macro_mult": 1.0}), legs) == {}


# ---------------- shadow ----------------

def test_shadow_records_the_would_be_multiplier_and_moves_nothing(few_families, monkeypatch):
    df = _frame()
    off = fs.score_funds_from_df(df, CRISIS, verbose=False)
    monkeypatch.setattr(cfg, "MACRO_LEGS_SHADOW_ENABLED", True)
    sh = fs.score_funds_from_df(df, CRISIS, verbose=False)
    pd.testing.assert_frame_equal(_cols(off), _cols(sh))
    mult = ml.macro_leg_multipliers(df, CRISIS)["macro_mult"]
    for isin, d in zip(sh["isin"], sh["detail"]):
        assert d["macro_mult_shadow"] == round(float(mult[isin]), 4)
        assert not any(k.startswith("macro_") for k in d["mult_detail"])       # never a factor: the ablation helpers must not apply it
    assert {"macro_mult_shadow"} == set(sh["detail"].iloc[0]) - set(off["detail"].iloc[0])
