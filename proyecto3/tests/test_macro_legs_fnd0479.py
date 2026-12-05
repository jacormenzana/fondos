# -*- coding: utf-8 -*-
"""FND-0479 Phase 1a: the within-nature macro legs (proyecto3/src/macro_legs.py). Synthetic frames only (R-7: no DB, no pipeline import)."""
import numpy as np
import pandas as pd
import pytest

from proyecto3.src import macro_legs as ml
from shared import config as cfg

CRISIS, INFL = "Crisis_Financiera", "Shock_Energetico"


def pool(nature: str, n: int, seed: int, prefix: str, scale: float = 1.0) -> pd.DataFrame:
    """n funds of one nature, each its own family, with betas on the stored scale (around 1e-4 .. 1e-2)."""
    rng = np.random.default_rng(seed)
    idx = [f"{prefix}{i:04d}" for i in range(n)]
    vol = rng.uniform(0.02, 0.20, n)
    return pd.DataFrame({
        "Fund_Nature": nature,
        "fund_family_id": [f"F{prefix}{i}" for i in range(n)],
        "beta_spread_hy": rng.normal(0.002, 0.004, n) * scale,
        "beta_vix": (-0.002 * vol + rng.normal(0, 1e-4, n)) * scale,
        "vol_ann": vol,
        "beta_oil": rng.normal(1e-4, 1e-4, n) * scale,
        "beta_rate_eu": rng.normal(-0.01, 0.01, n) * scale,
    }, index=idx)


@pytest.fixture
def frame():
    return pd.concat([pool("Renta Variable", 60, 1, "RV"), pool("Renta Fija Corto Plazo", 40, 2, "RC"), pool("Mixtos", 30, 3, "MX")])


def test_config_shape_is_valid_and_ships_off():
    assert ml.legs_config() is cfg.MACRO_LEGS
    assert cfg.MACRO_LEGS_CALIBRATED_ENABLED is False and cfg.MACRO_LEGS_SHADOW_ENABLED is False
    assert set(cfg.MACRO_LEGS_ACTIVE_FAMILIES) == {"crisis", "inflation"}
    assert "r2_malus" not in cfg.MACRO_LEGS                                   # dropped by the owner 2026-12-05


def test_bad_leg_row_raises():
    with pytest.raises(ValueError):
        ml.legs_config({"x": {"family": "r2", "signal": "macro_r2", "tail": "high", "q": 0.8, "mult": 0.9, "regimes": (), "neutral_natures": ()}})


def test_regime_outside_every_leg_is_neutral(frame):
    out = ml.macro_leg_multipliers(frame, "Expansion")
    assert (out["macro_mult"] == 1.0).all()


def test_tails_and_shares(frame):
    out = ml.macro_leg_multipliers(frame, CRISIS, families=("crisis",))
    for nature, g in frame.groupby("Fund_Nature"):
        o = out.loc[g.index]
        hy = g["beta_spread_hy"]
        assert (o.loc[hy.idxmin(), "hy_malus"] == 0.80) and (o.loc[hy.idxmax(), "hy_bonus"] == 1.15)
        share = (o["hy_malus"] < 1).mean()
        assert 0.15 <= share <= 0.25                                          # p20 of one family per fund: about a fifth


def test_inactive_family_is_neutral(frame):
    out = ml.macro_leg_multipliers(frame, CRISIS, families=("inflation",))
    assert (out["macro_mult"] == 1.0).all()
    out = ml.macro_leg_multipliers(frame, INFL, families=("crisis",))
    assert (out["macro_mult"] == 1.0).all()
    on = ml.macro_leg_multipliers(frame, INFL, families=("inflation",))
    assert (on["oil_bonus"] > 1).any() and (on["rate_malus"] < 1).any()
    assert (on[["hy_malus", "hy_bonus", "vix_malus"]] == 1.0).all().all()


def test_nature_isolation(frame):
    base = ml.leg_cutoffs(frame, CRISIS)
    moved = frame.copy()
    rv = moved["Fund_Nature"] == "Renta Variable"
    moved.loc[rv, ["beta_spread_hy", "beta_vix"]] *= 1000.0                    # equity betas blown up
    after = ml.leg_cutoffs(moved, CRISIS)
    for leg in base:
        assert base[leg]["Renta Fija Corto Plazo"] == after[leg]["Renta Fija Corto Plazo"]


def test_min_families_fallback_is_neutral():
    small = pool("Monetario", 19, 4, "MO")
    out = ml.macro_leg_multipliers(small, CRISIS)
    assert (out["macro_mult"] == 1.0).all()
    assert all(c["Monetario"] is None for c in ml.leg_cutoffs(small, CRISIS).values())
    assert ml.leg_cutoffs(pool("Monetario", 20, 4, "MO"), CRISIS)["hy_malus"]["Monetario"] is not None


def test_family_dedup_one_family_counts_once():
    p = pool("Renta Fija Flexible", 25, 5, "RF")
    clones = pd.DataFrame([p.iloc[0]] * 30, index=[f"CL{i}" for i in range(30)])
    clones["beta_spread_hy"] = -1.0                                           # 30 classes of ONE family, extreme value
    both = pd.concat([p, clones])
    cut = ml.leg_cutoffs(both, CRISIS)["hy_malus"]["Renta Fija Flexible"]
    # family 0 = the original fund 0 plus its 30 clones: median of 31 values = -1.0; the other 24 families keep their own value
    expected = pd.concat([pd.Series([-1.0]), p["beta_spread_hy"].iloc[1:]]).quantile(0.20)
    assert cut == pytest.approx(expected)


def test_no_family_id_means_own_family():
    p = pool("Renta Variable", 25, 6, "RV").drop(columns="fund_family_id")
    assert ml.leg_cutoffs(p, CRISIS)["hy_malus"]["Renta Variable"] == pytest.approx(p["beta_spread_hy"].quantile(0.20))


def test_unit_invariance(frame):
    big = frame.copy()
    big[["beta_spread_hy", "beta_vix", "beta_oil", "beta_rate_eu"]] *= 100.0
    for regime in (CRISIS, INFL):
        a, b = ml.macro_leg_multipliers(frame, regime), ml.macro_leg_multipliers(big, regime)
        pd.testing.assert_frame_equal(a, b)


def test_row_order_invariance(frame):
    shuffled = frame.sample(frac=1.0, random_state=7)
    a = ml.macro_leg_multipliers(frame, CRISIS)
    b = ml.macro_leg_multipliers(shuffled, CRISIS).loc[a.index]
    pd.testing.assert_frame_equal(a, b)


def test_mixtos_vix_neutral(frame):
    out = ml.macro_leg_multipliers(frame, CRISIS)
    mx = frame.index[frame["Fund_Nature"] == "Mixtos"]
    assert (out.loc[mx, "vix_malus"] == 1.0).all()
    rv = frame.index[frame["Fund_Nature"] == "Renta Variable"]
    assert (out.loc[rv, "vix_malus"] < 1.0).any()


def test_vix_residual_is_within_pool_and_removes_vol(frame):
    rv = frame[frame["Fund_Nature"] == "Renta Variable"]
    a, b = ml.vix_residual_fit(rv, 20)
    assert b == pytest.approx(-0.002, rel=0.2)                                 # the planted dependence on vol
    rc_before = ml.vix_residual_fit(frame[frame["Fund_Nature"] == "Renta Fija Corto Plazo"], 20)
    moved = frame.copy()
    moved.loc[moved["Fund_Nature"] == "Renta Variable", "vol_ann"] *= 5
    assert ml.vix_residual_fit(moved[moved["Fund_Nature"] == "Renta Fija Corto Plazo"], 20) == rc_before


@pytest.mark.parametrize("case", ["few", "zero_var", "inf"])
def test_vix_residual_degenerate_pool_is_neutral(case):
    p = pool("Renta Variable", 30, 8, "RV")
    if case == "few":
        p.loc[p.index[:11], "vol_ann"] = np.nan                                # 19 families keep both values
    elif case == "zero_var":
        p["vol_ann"] = 0.1
    else:
        p.loc[p.index[:11], "vol_ann"] = np.inf                                # non-finite = missing: 19 families left
    assert ml.vix_residual_fit(p, 20) is None
    out = ml.macro_leg_multipliers(p, CRISIS)
    assert (out["vix_malus"] == 1.0).all()


def test_product_cap(frame):
    out = ml.macro_leg_multipliers(frame, CRISIS)
    both = (out["hy_malus"] < 1) & (out["vix_malus"] < 1)
    assert both.any()                                                          # 0.80 * 0.80 = 0.64 before the cap
    assert (out.loc[both, "macro_mult"] == 0.70).all()
    assert out["macro_mult"].between(0.70, 1.25).all()


def test_missing_signal_and_missing_nature_are_neutral(frame):
    f = frame.copy()
    f.loc[f.index[0], "beta_spread_hy"] = np.nan
    out = ml.macro_leg_multipliers(f, CRISIS)
    assert out.loc[f.index[0], ["hy_malus", "hy_bonus"]].tolist() == [1.0, 1.0]
    assert (ml.macro_leg_multipliers(frame.drop(columns="Fund_Nature"), CRISIS)["macro_mult"] == 1.0).all()
    assert (ml.macro_leg_multipliers(frame.drop(columns=["beta_spread_hy", "beta_vix"]), CRISIS)["macro_mult"] == 1.0).all()
