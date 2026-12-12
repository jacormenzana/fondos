# proyecto3/tests/test_sharpe_rf_period_mean_fnd0489.py
# -*- coding: utf-8 -*-
"""
FND-0489 D1: the Sharpe / Sortino subtract the MEAN monthly deposit rate over the window's return months (shared/risk_free.py),
not the rate of the window's last month, in P2 (since inception / crisis / rolling horizons, the rolling time series) and in the PIT
backtest (expanding and trailing windows), behind SHARPE_RF_PERIOD_MEAN_ENABLED.

Pinned here: the helper on hand cases; a constant rate gives today's value bit for bit (P2 and PIT); the P2 scalar rate, the P2 rolling
rate and the PIT rate are the same numbers on the same window; the PIT value at t reads no rate after t; OFF is the old convention.
No DB, no pipeline imports (R-7).
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from proyecto3.src.pit_metrics import expanding_risk_metrics, load_p2_calc, trailing_risk_metrics   # noqa: E402
from proyecto3.src.pit_run import risk_cache_flags   # noqa: E402
from shared import config   # noqa: E402
from shared import risk_free as rfm   # noqa: E402
from shared.annualization import month_ordinals   # noqa: E402

rolling_stats = load_p2_calc("rolling_stats")
returns = load_p2_calc("returns")

FLAG = "SHARPE_RF_PERIOD_MEAN_ENABLED"
N = 96
DATES = pd.date_range("2012-01-31", periods=N, freq=pd.offsets.MonthEnd())


def _rate_frame(values, dates=DATES):
    return pd.DataFrame({"date": pd.DatetimeIndex(dates), "rate": np.asarray(values, dtype=float)})


RF_STEP = _rate_frame(np.r_[np.full(30, 0.001), np.linspace(0.001, 0.04, 36), np.full(N - 66, 0.025)])   # ZIRP, hikes, plateau
RF_FLAT = _rate_frame(np.full(N, 0.025))


@pytest.fixture(autouse=True, scope="module")
def _old_trailing_window():
    """These cases describe the window of the OFF path (`date > last - N months`), which is the rollback of FND-0438 2b; the closed-month window is tested in
    proyecto2/tests/calculations/test_trailing_window_closed_month_2b.py and in the closed cases of proyecto3/tests/test_pit_trailing_window_fnd0303.py."""
    from shared import config as _cfg
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(_cfg, "TRAILING_WINDOW_CLOSED_MONTH_ENABLED", False)
        yield


def _nav(seed, n=N, drift=0.003, vol=0.01):
    rng = np.random.default_rng(seed)
    return 100.0 * np.cumprod(1.0 + drift + vol * rng.standard_normal(n))


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setattr(config, FLAG, True, raising=False)


@pytest.fixture
def off(monkeypatch):
    monkeypatch.setattr(config, FLAG, False, raising=False)


def _m(d):
    return int(month_ordinals(pd.DatetimeIndex([pd.Timestamp(d)]))[0])


# ------------------------------------------------------------------ the helper

def test_hand_case_mean_over_the_return_months():
    t = rfm.MonthlyRates(_rate_frame([0.01, 0.02, 0.03, 0.04], pd.date_range("2020-01-31", periods=4, freq="ME")), 0.09)
    jan, apr = _m("2020-01-15"), _m("2020-04-30")
    assert rfm.window_mean_rate(t, jan, apr) == pytest.approx(0.03, abs=1e-15)      # Feb, Mar, Apr: the first month has no return
    assert rfm.window_mean_rate(t, jan, jan) == 0.01                                # a window inside one month takes that month's rate


def test_unobserved_months_carry_the_last_rate_and_the_edges_fill_like_resolve_rf_rate():
    t = rfm.MonthlyRates(_rate_frame([0.01, 0.04], ["2020-01-31", "2020-04-30"]), 0.09)
    assert rfm.window_mean_rate(t, _m("2020-01-31"), _m("2020-04-30")) == pytest.approx((0.01 + 0.01 + 0.04) / 3, abs=1e-15)
    assert t.at([_m("2019-06-30")])[0] == 0.01                                       # before the series: the earliest rate (bfill)
    assert t.at([_m("2023-06-30")])[0] == 0.04                                       # after it: the latest (ffill)
    for d in ("2019-06-30", "2020-02-29", "2020-03-31", "2023-06-30"):
        assert t.at([_m(d)])[0] == rolling_stats.resolve_rf_rate(d, _rate_frame([0.01, 0.04], ["2020-01-31", "2020-04-30"]), 0.09)


def test_two_rows_in_one_month_keep_the_last_one_and_no_series_gives_the_fallback():
    t = rfm.MonthlyRates(_rate_frame([0.01, 0.02], ["2020-01-15", "2020-01-31"]), 0.09)
    assert t.at([_m("2020-01-31")])[0] == 0.02
    for empty in (None, pd.DataFrame(columns=["date", "rate"])):
        assert rfm.window_mean_rate(rfm.MonthlyRates(empty, 0.0375), _m("2010-01-31"), _m("2020-01-31")) == 0.0375


def test_a_constant_rate_is_returned_bit_for_bit():
    t = rfm.MonthlyRates(RF_FLAT, 0.09)
    ms = month_ordinals(DATES)
    for a in (0, 5, 40):
        got = rfm.expanding_mean_rates(t, int(ms[a]), ms[a:])
        assert (got == 0.025).all()


def test_expanding_means_equal_the_window_mean_bit_for_bit_and_never_read_a_later_rate():
    t = rfm.MonthlyRates(RF_STEP, 0.09)
    ms = month_ordinals(DATES)
    exp = rfm.expanding_mean_rates(t, int(ms[3]), ms[3:])
    for i, e in enumerate(ms[3:]):
        assert exp[i] == rfm.window_mean_rate(t, int(ms[3]), int(e))
    cut = 50
    later = RF_STEP.copy()
    later.loc[cut + 1:, "rate"] = 0.30                                                # rewrite every rate after month `cut`
    exp_later = rfm.expanding_mean_rates(rfm.MonthlyRates(later, 0.09), int(ms[3]), ms[3:cut + 1])
    assert np.array_equal(exp_later, exp[:cut - 2])


def test_an_end_before_the_start_is_refused():
    with pytest.raises(ValueError):
        rfm.expanding_mean_rates(rfm.MonthlyRates(RF_STEP, 0.09), 10, np.array([9]))


# ------------------------------------------------------------------ P2

def test_p2_horizon_rate_off_is_the_last_month_and_on_is_the_window_mean(off, monkeypatch):
    d = pd.Series(DATES[10:70])
    assert rolling_stats.horizon_rf_rate(d, RF_STEP, 0.09) == rolling_stats.resolve_rf_rate(d.max(), RF_STEP, 0.09)
    monkeypatch.setattr(config, FLAG, True)
    ms = month_ordinals(d)
    assert rolling_stats.horizon_rf_rate(d, RF_STEP, 0.09) == rfm.window_mean_rate(rfm.MonthlyRates(RF_STEP, 0.09), int(ms.min()), int(ms.max()))


def _rolling(nav, rf, windows=None):
    df = pd.DataFrame({"date": DATES, "nav": nav})
    rows = rolling_stats.compute_rolling_rows("XX0000000001", df, windows or {"rolling_3y": 36, "rolling_5y": 60}, min_obs=12,
                                              periods_per_year=12, risk_free_rate=0.09, rf_series=rf)
    return pd.DataFrame(rows).pivot_table(index=["window", "date"], columns="metric", values="value", aggfunc="first")


def test_p2_rolling_sharpe_subtracts_its_own_window_mean(on):
    nav = _nav(1)
    wide = _rolling(nav, RF_STEP)
    t = rfm.MonthlyRates(RF_STEP, 0.09)
    ms = month_ordinals(DATES)
    checked = 0
    for (window, date), row in wide.iterrows():
        months = {"rolling_3y": 36, "rolling_5y": 60}[window]
        i = DATES.get_loc(pd.Timestamp(date))
        start = int(np.searchsorted(DATES, DATES[i] - pd.DateOffset(months=months), side="right"))
        rf = rfm.window_mean_rate(t, int(ms[start]), int(ms[i]))
        assert row["sharpe"] == (row["return_ann"] - rf) / row["vol_ann"]
        checked += 1
    assert checked > 50


def test_p2_scalar_and_rolling_agree_on_the_same_window(on):
    """SCALAR_EQUALS_TIMESERIES under the new rate: the scalar rolling_5y horizon (returns.sharpe_ratio on the window, the rate from
    horizon_rf_rate) equals the time series' last rolling_5y point."""
    nav = _nav(2)
    df = pd.DataFrame({"date": DATES, "nav": nav})
    w = returns.trailing_window(df, 60)
    scalar = returns.sharpe_ratio(w["nav"], rolling_stats.horizon_rf_rate(w["date"], RF_STEP, 0.09), dates=w["date"])
    series = _rolling(nav, RF_STEP, {"rolling_5y": 60}).loc[("rolling_5y", DATES[-1].date().isoformat()), "sharpe"]
    assert scalar == pytest.approx(series, rel=1e-12, abs=1e-12)


def test_p2_constant_rate_rows_are_bit_identical_on_and_off(monkeypatch):
    nav = _nav(3)
    monkeypatch.setattr(config, FLAG, False, raising=False)
    off_rows = _rolling(nav, RF_FLAT)
    monkeypatch.setattr(config, FLAG, True)
    on_rows = _rolling(nav, RF_FLAT)
    pd.testing.assert_frame_equal(off_rows, on_rows, check_exact=True)


# ------------------------------------------------------------------ PIT

def _panel():
    a, b = _nav(4), _nav(5, drift=0.001, vol=0.002)
    b[:20] = np.nan                                                                  # a fund that starts later
    b[45:48] = np.nan                                                                # an internal NAV gap (months spanned one by one)
    return pd.DataFrame({"A": a, "B": b}, index=DATES)


def test_pit_expanding_sharpe_subtracts_the_mean_since_the_funds_first_month(on):
    nav = _panel()
    out = expanding_risk_metrics(nav, None, RF_STEP)
    t = rfm.MonthlyRates(RF_STEP, config.RISK_FREE_RATE_ANN)
    ms = month_ordinals(DATES)
    for col in nav.columns:
        pos = np.flatnonzero(np.isfinite(nav[col].to_numpy()))
        for i in pos[2:]:
            rf = rfm.window_mean_rate(t, int(ms[pos[0]]), int(ms[i]))
            expect = (out["return_ann"][col].iat[i] - rf) / out["vol_ann"][col].iat[i]
            assert out["sharpe"][col].iat[i] == expect


def test_pit_expanding_equals_p2_since_inception_on_every_truncation(on):
    nav = _panel()
    out = expanding_risk_metrics(nav, None, RF_STEP)
    for col in nav.columns:
        s = nav[col].dropna()
        for k in range(12, len(s) + 1, 7):
            d = pd.Series(s.index[:k])
            p2 = returns.sharpe_ratio(pd.Series(s.to_numpy()[:k]), rolling_stats.horizon_rf_rate(d, RF_STEP, config.RISK_FREE_RATE_ANN), dates=d)
            assert out["sharpe"][col].loc[s.index[k - 1]] == pytest.approx(p2, rel=1e-9, abs=1e-12)


def test_pit_trailing_sharpe_subtracts_the_windows_own_mean(on):
    nav = _panel()
    out = trailing_risk_metrics(nav, None, RF_STEP, window_months=36)
    t = rfm.MonthlyRates(RF_STEP, config.RISK_FREE_RATE_ANN)
    ms = month_ordinals(DATES)
    s = nav["A"]
    checked = 0
    for i in range(36, N):
        lo = int(np.searchsorted(DATES, DATES[i] - pd.DateOffset(months=36), side="right"))
        rf = rfm.window_mean_rate(t, int(ms[lo]), int(ms[i]))
        assert out["sharpe"]["A"].iat[i] == (out["return_ann"]["A"].iat[i] - rf) / out["vol_ann"]["A"].iat[i]
        checked += 1
    assert checked and np.isfinite(s).all()


def test_pit_value_at_t_does_not_depend_on_later_rates(on):
    nav = _panel()
    cut = 60
    later = RF_STEP.copy()
    later.loc[cut + 1:, "rate"] = 0.30
    a = expanding_risk_metrics(nav, None, RF_STEP)["sharpe"].iloc[:cut + 1]
    b = expanding_risk_metrics(nav, None, later)["sharpe"].iloc[:cut + 1]
    pd.testing.assert_frame_equal(a, b, check_exact=True)


def test_pit_constant_rate_is_bit_identical_on_and_off(monkeypatch):
    nav = _panel()
    monkeypatch.setattr(config, FLAG, False, raising=False)
    off_e, off_t = expanding_risk_metrics(nav, None, RF_FLAT), trailing_risk_metrics(nav, None, RF_FLAT, window_months=36)
    monkeypatch.setattr(config, FLAG, True)
    on_e, on_t = expanding_risk_metrics(nav, None, RF_FLAT), trailing_risk_metrics(nav, None, RF_FLAT, window_months=36)
    for k in off_e:
        pd.testing.assert_frame_equal(off_e[k], on_e[k], check_exact=True)
    for k in off_t:
        pd.testing.assert_frame_equal(off_t[k], on_t[k], check_exact=True)


def test_the_switch_enters_the_pit_risk_cache_key_only_when_on(monkeypatch):
    monkeypatch.setattr(config, FLAG, False, raising=False)
    assert FLAG not in risk_cache_flags(config)
    monkeypatch.setattr(config, FLAG, True)
    assert risk_cache_flags(config)[FLAG] is True


def test_the_switch_restales_the_risk_and_rolling_families():
    fv = load_p2_calc("family_versions", "utils")
    assert FLAG in config.P2_BUNDLE_FLAGS
    assert set(fv.flag_families(FLAG)) == {"risk", "rolling"}


def test_the_clean_room_shadow_follows_the_same_definition(monkeypatch):
    sys.path.insert(0, str(_ROOT / "scripts" / "audit" / "p2"))
    import shadow_reconciliation as sr
    d = pd.Series(DATES[7:80])
    ms = month_ordinals(d)
    monkeypatch.setattr(config, FLAG, True, raising=False)
    assert sr.shadow_horizon_rf(d, RF_STEP, 0.09) == pytest.approx(
        rfm.window_mean_rate(rfm.MonthlyRates(RF_STEP, 0.09), int(ms.min()), int(ms.max())), abs=1e-15)
    monkeypatch.setattr(config, FLAG, False)
    assert sr.shadow_horizon_rf(d, RF_STEP, 0.09) == rolling_stats.resolve_rf_rate(d.max(), RF_STEP, 0.09)
