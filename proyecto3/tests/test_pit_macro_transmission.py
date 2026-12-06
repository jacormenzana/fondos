# proyecto3/tests/test_pit_macro_transmission.py
# -*- coding: utf-8 -*-
"""FND-0479 transmission study (PREREG_FND-0479.md section 10, T1-T9): the pure module, on synthetic data (R-7: no DB, no pipeline import)."""
import numpy as np
import pandas as pd
import pytest

from proyecto3.src import pit_macro_transmission as T
from proyecto3.src.pit_cdar import cdar
from shared.config import MACRO_OLS_MAX_CONDITION_INDEX
from shared.dq_guards import scaled_condition_number

MONTHS = pd.date_range("2000-01-31", periods=120, freq="ME")


def _factors(seed=1, months=MONTHS):
    rng = np.random.default_rng(seed)
    return pd.DataFrame(rng.normal(0, [0.04, 0.045, 0.002, 0.003, 0.08, 0.02], (len(months), 6)), index=months, columns=list(T.FACTORS))


def _funds(F, betas, noise=0.002, seed=2):
    rng = np.random.default_rng(seed)
    B = np.asarray(betas)                                          # n x 6
    R = F.to_numpy() @ B.T + rng.normal(0, noise, (len(F), len(B)))
    return pd.DataFrame(R, index=F.index, columns=[f"F{i}" for i in range(len(B))])


def test_constants_match_config():
    assert T.MAX_CONDITION_INDEX == MACRO_OLS_MAX_CONDITION_INDEX
    assert T.CAP_LEVELS_RECAL == (0.010, 0.015, 0.020)       # owner's Option B caps, PREREG section 10 (2026-12-06)


def test_exposures_recover_planted_betas_and_condition_index():
    F = _factors()
    betas = [[1.0, 0.2, 0.0, 0.0, 0.1, 0.3], [0.1, 0.9, 5.0, 1.0, 0.0, 0.0], [0.0, 0.0, 8.0, 2.0, -0.2, 0.5]]   # durations in years
    R = _funds(F, betas, noise=0.0002)
    R.iloc[70:78, 1] = np.nan                                        # a fund with missing months inside the window
    t = MONTHS[-1]
    e = T.exposures_at(R, F, t)
    for i, b in enumerate(betas):
        got = e.loc[f"F{i}", [f"beta_{f}" for f in T.FACTORS]].to_numpy(float)
        assert np.allclose(got, b, atol=0.05)
    assert e["ok"].all() and (e["n_obs"].to_numpy() == [60, 52, 60]).all()
    # the batched index equals dq_guards on the fund's own masked design
    Fw = F.iloc[-60:]
    X = np.column_stack([np.ones(60), Fw.to_numpy()])[R.iloc[-60:, 1].notna().to_numpy()]
    assert X.shape[0] == 52
    assert e.loc["F1", "cond"] == pytest.approx(scaled_condition_number(X), rel=1e-9)


def test_exposures_bounds_and_min_obs():
    F = _factors()
    R = _funds(F, [[3.0, 0, 0, 0, 0, 0], [1.0, 0, 0, 0, 0, 0]])
    R.iloc[-60:-25, 1] = np.nan                                      # 25 observations < 36
    e = T.exposures_at(R, F, MONTHS[-1])
    assert not bool(e.loc["F0", "ok"])                               # equity beta 3 > bound 2
    assert "F1" not in e.index


def test_nothing_after_t_changes_anything_at_t():
    F = _factors()
    R = _funds(F, [[1, 0, 0, 0, 0, 0], [0, 1, 2, 0, 0, 0], [0.5, 0.5, 0, 1, 0, 0], [0.2, 0, 4, 0, 0.3, 0]])
    t = MONTHS[80]
    e1, c1 = T.exposures_at(R, F, t), T.pit_clusters(R, t, R.columns, k=2)
    F2, R2 = F.copy(), R.copy()
    F2.loc[F2.index > t] *= -7.0
    R2.loc[R2.index > t] = np.random.default_rng(9).normal(0, 1, R2.loc[R2.index > t].shape)
    e2, c2 = T.exposures_at(R2, F2, t), T.pit_clusters(R2, t, R2.columns, k=2)
    pd.testing.assert_frame_equal(e1, e2)
    pd.testing.assert_series_equal(c1, c2)
    nat = pd.Series(["A", "A", "B", "B"], index=R.columns)
    pd.testing.assert_frame_equal(T.eb_shrink(e1, nat), T.eb_shrink(e2, nat))


def test_stage_m_directions_ignore_2005_2026_returns():
    months = pd.date_range("1990-01-31", "2026-11-30", freq="ME")
    rng = np.random.default_rng(3)
    S = pd.DataFrame(rng.normal(0, 1, (len(months), 5)), index=months, columns=["s_dur", "s_cred", "s_risk", "s_oil", "s_usd"])
    Fl = _factors(4, months)
    Sz = T.scale_states(S)
    coef = T.stage_m_fit(Fl, Sz, "1990-01-31", "2004-12-31")
    late = Fl.index >= "2005-01-01"
    for change in (lambda x: x[::-1], lambda x: x * 13.0):
        F2 = Fl.copy()
        F2.loc[late] = change(F2.loc[late].to_numpy())
        coef2 = T.stage_m_fit(F2, Sz, "1990-01-31", "2004-12-31")
        assert coef2 == coef
        row = Sz.loc["2015-06-30"]
        assert T.stage_m_directions(coef2, row) == T.stage_m_directions(coef, row)


def test_scaled_states_are_point_in_time():
    months = pd.date_range("1990-01-31", periods=200, freq="ME")
    S = pd.DataFrame(np.random.default_rng(5).normal(0, 1, (200, 1)), index=months, columns=["s_dur"])
    a = T.scale_states(S)
    S2 = S.copy()
    S2.iloc[150:] *= 50
    b = T.scale_states(S2)
    pd.testing.assert_frame_equal(a.iloc[:150], b.iloc[:150])


def test_eb_shrink_pulls_noisy_betas_to_the_nature_mean():
    e = pd.DataFrame({f"beta_{f}": [1.0, 2.0, 3.0, 10.0] for f in T.FACTORS} | {f"se_{f}": [0.01, 0.01, 0.01, 3.0] for f in T.FACTORS},
                     index=["a", "b", "c", "d"])
    e["ok"] = True
    B = T.eb_shrink(e, pd.Series("N", index=e.index))
    assert B.loc["a", "b_duration"] == pytest.approx(1.0, abs=0.01)           # tiny se: kept
    assert 4.0 < B.loc["d", "b_duration"] < 9.0                               # noisy beta pulled toward the mean (4.0)
    flat = e.copy()
    flat[[f"se_{f}" for f in T.FACTORS]] = 100.0                               # no true dispersion left: everything to the mean
    assert (T.eb_shrink(flat, pd.Series("N", index=e.index))["b_oil"] == 4.0).all()


def test_zero_tilt_is_the_identity():
    scores = pd.DataFrame({"as_of": pd.to_datetime(["2020-01-31"] * 3), "isin": ["x", "y", "z"], "score_final": [0.5, 0.4, 0.3],
                           "eligible": [True, True, False]})
    s = pd.Series(0.0, index=pd.MultiIndex.from_arrays([scores["as_of"], scores["isin"]]))
    assert (T.tilt(s) == 1.0).all()
    pd.testing.assert_frame_equal(T.apply_multiplier(scores, T.tilt(s)), scores)
    m = pd.Series([2.0, 0.5, 9.0], index=s.index)
    out = T.apply_multiplier(scores, m)
    assert out["score_final"].tolist() == [1.0, 0.2, 0.3]                      # the ineligible row is untouched


def test_tilt_signal_and_channels():
    B = pd.DataFrame({f"b_{f}": np.arange(4.0) for f in T.FACTORS}, index=list("abcd"))
    s = T.fund_signal(B, {"duration": 1, "oil": -1})
    assert s.abs().max() < 1e-12                                              # same ranks, opposite signs cancel
    s = T.fund_signal(B, T.REGIME_SIGNS["Expansion"])
    assert s.is_monotonic_increasing
    t = T.tilt(s * 100)
    assert t.min() == T.TILT_LO and t.max() == T.TILT_HI
    nat = pd.Series(["A", "A", "B", "B"], index=s.index)
    a, b = T.channel_signal(s, "a", nat), T.channel_signal(s, "b", nat)
    assert np.allclose(a + b, s)
    assert T.channel_signal(s, "c", nat, pd.Series([1, 1, np.nan, 2], index=s.index))["c"] == 0.0


def test_reweight_subportfolios_keeps_the_total():
    h = pd.DataFrame({"regime": ["Expansion"], "weight_defensive": [0.2], "weight_balanced": [0.45], "weight_dynamic": [0.35]},
                     index=pd.to_datetime(["2020-01-31"]))
    s = pd.DataFrame({"Defensiva": [1.0], "Equilibrada": [0.0], "Dinamica": [-1.0]}, index=h.index)
    out = T.reweight_subportfolios(h, s)
    assert out[list(T.WEIGHT_COLS)].sum(axis=1).iloc[0] == pytest.approx(1.0)
    assert out["weight_defensive"].iloc[0] > 0.2 > 0 and out["weight_dynamic"].iloc[0] < 0.35
    zero = T.reweight_subportfolios(h, s * 0)
    pd.testing.assert_frame_equal(zero, h)


def test_scenarios_oil_two_sided_and_penalty_is_continuous():
    B = pd.DataFrame({f"b_{f}": [0.0, 0.0, 0.0] for f in T.FACTORS}, index=["long_oil", "short_oil", "bond"])
    B.loc["long_oil", "b_oil"], B.loc["short_oil", "b_oil"] = 0.5, -0.5
    B.loc["bond", "b_duration"], B.loc["bond", "b_credit"] = 6.0, 1.0
    L = T.scenario_losses(B)
    assert L.loc["long_oil", "oil_30pct"] == pytest.approx(0.5 * np.log(0.7))
    assert L.loc["short_oil", "oil_30pct"] == pytest.approx(-0.5 * np.log(1.3))
    assert L.loc["bond", "rates_100bp"] == pytest.approx(-0.06) and L.loc["bond", "hy_300bp"] == pytest.approx(-0.03)
    loss = pd.Series(np.linspace(0, -0.2, 50))
    m = T.penalty_multiplier(loss, 0.10)
    assert m.is_monotonic_decreasing and m.max() == 1.0 and m.min() >= T.TILT_LO
    assert m.diff().abs().max() < 0.05                                       # no jump: no binary cut


def test_cap_breaches_names_the_largest_contributor():
    L = pd.DataFrame({"hy_300bp": [-0.30, -0.01], "rates_100bp": [0.0, -0.02], "oil_30pct": [0.0, 0.0]}, index=["hy", "ig"])
    L["worst"] = L.min(axis=1)
    assert T.cap_breaches(pd.Series({"hy": 0.5, "ig": 0.5}), L, 0.10) == ("hy_300bp", "hy")
    assert T.cap_breaches(pd.Series({"hy": 0.2, "ig": 0.8}), L, 0.10) == (None, None)


def test_cdar_over_equals_pit_cdar_and_forward_drawdown():
    r = pd.Series(np.random.default_rng(7).normal(0.003, 0.03, 200), index=pd.date_range("2005-01-31", periods=200, freq="ME"))
    assert T.cdar_over(r) == pytest.approx(cdar(r))
    fmd = T.forward_max_drawdown(r, 12)
    i = 40
    path = np.concatenate([[1.0], np.cumprod(1 + r.iloc[i:i + 12].to_numpy())])
    assert fmd.iloc[i] == pytest.approx((path / np.maximum.accumulate(path) - 1).min())
    assert fmd.iloc[-11:].isna().all()


def test_meets_floor_rules():
    off = {"real_ann": 0.02, "cdar90_adverse": -0.10, "worst12_adverse": -0.12}
    assert T.meets_floor(off, {"real_ann": 0.018, "cdar90_adverse": -0.075, "worst12_adverse": -0.12})["F1"]
    assert not T.meets_floor(off, {"real_ann": 0.015, "cdar90_adverse": -0.07, "worst12_adverse": -0.12})["meets"]   # costs 0.5 pp
    assert T.meets_floor(off, {"real_ann": 0.031, "cdar90_adverse": -0.10, "worst12_adverse": -0.11})["F2"]


def test_episodes_and_classification():
    mask = pd.Series([0, 1, 1, 0, 0, 1, 0, 0, 0, 0, 0, 0, 1, 1], index=range(14)).astype(bool)
    eps = T.episodes(mask, gap=6)
    assert eps == [[1, 2, 5], [12, 13]]
    assert T.classify_cell(0.03, 0.05, 0.02) == "candidate"
    assert T.classify_cell(0.01, 0.05, 0.02) == "not testable"
    assert T.classify_cell(0.01, 0.015, 0.02) == "irrelevant"
    assert T.classify_cell(0.01, float("nan"), 0.02) == "not testable"
    a = pd.Series(np.random.default_rng(1).normal(0, 0.01, 14), index=range(14))
    se = T.episode_bootstrap_se(lambda x, y: x.mean() - y.mean(), a, a * 0, [[0, 1, 2], [5, 6], [9, 10, 11]], n=200)
    assert np.isfinite(se) and se > 0
    assert np.isnan(T.episode_bootstrap_se(lambda x, y: 0.0, a, a, [[0, 1]], n=10))


def test_adjusted_rand():
    a = pd.Series([1, 1, 2, 2, 3, 3], index=list("abcdef"))
    assert T.adjusted_rand(a, a.map({1: 7, 2: 8, 3: 9})) == pytest.approx(1.0)
    assert T.adjusted_rand(a, pd.Series([1, 2, 1, 2, 1, 2], index=a.index)) < 0.1


def test_build_factors_units():
    m = pd.date_range("2020-01-31", periods=3, freq="ME")
    eq = pd.DataFrame({"eq_europe": [0.0, 0.10, 0.0], "eq_namerica": [0.0, 0.0, 0.0]}, index=m)
    usd_per_eur = pd.Series([1.0, 1.0, 1.25], index=m)                   # EUR strengthens 25 % in month 3
    F = T.build_factors(eq, usd_per_eur, pd.Series([2.0, 2.5, 2.5], index=m), pd.Series([4.0, 4.0, 7.0], index=m),
                        pd.Series([50.0, 50.0, 50.0], index=m))
    assert F.loc[m[1], "eq_europe"] == pytest.approx(np.log(1.1))
    assert F.loc[m[2], "usd"] == pytest.approx(np.log(0.8))
    assert F.loc[m[2], "eq_namerica"] == pytest.approx(np.log(0.8))      # unhedged USD asset loses the FX move
    assert F.loc[m[1], "duration"] == pytest.approx(-0.005) and F.loc[m[2], "credit"] == pytest.approx(-0.03)
    assert F.loc[m[2], "oil"] == pytest.approx(np.log(0.8))
