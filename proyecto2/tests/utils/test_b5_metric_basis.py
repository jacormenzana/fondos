# proyecto2/tests/utils/test_b5_metric_basis.py
# -*- coding: utf-8 -*-
"""Plan B5 (FND-0471): the pure parts of scripts/audit/p2/b5_metric_basis.py and scripts/audit/p3/b5_pit_truncation.py.

The audit's independent recomputation must agree with P2's own functions on a dense series and implement the stated conventions on a series with a gap;
the momentum and capture variants must do what the audit record says; the truncation comparison must see a changed cell and treat NaN as equal to NaN.
R-7: no DB. The scripts are loaded by path; their database parts run read-only against the live store when the audit is produced.
"""
import importlib.util
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[3]
for _p in (_ROOT, _ROOT / "proyecto2"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import numpy as np
import pandas as pd
import pytest


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, _ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


mb = _load("b5_metric_basis", "scripts/audit/p2/b5_metric_basis.py")

RNG = np.random.default_rng(11)


def _nav(n=48, start="2018-01-31", gap_at=None):
    d = pd.date_range(start, periods=n, freq="ME")
    v = 100 * np.cumprod(1 + RNG.normal(0.004, 0.03, n))
    if gap_at is not None:
        keep = np.ones(n, dtype=bool)
        keep[gap_at:gap_at + 3] = False
        d, v = d[keep], v[keep]
    return pd.Series(d), pd.Series(v)


def test_dense_series_matches_p2_functions():
    from src.calculations.returns import annualized_return, annualized_volatility
    from src.calculations.drawdown import compute_drawdown, max_drawdown
    dates, nav = _nav()
    mine = mb.own_metrics(dates, nav, {mb.month_ord([dates.iloc[-1]])[0]: 0.02}, None)
    assert mine["return_ann"] == pytest.approx(annualized_return(nav, dates=dates), abs=1e-12)
    assert mine["vol_ann"] == pytest.approx(annualized_volatility(nav, dates=dates), abs=1e-12)
    assert mine["max_dd"] == pytest.approx(max_drawdown(compute_drawdown(nav)), abs=1e-12)
    assert mine["sharpe"] == pytest.approx((mine["return_ann"] - 0.02) / mine["vol_ann"], abs=1e-12)


def test_gap_series_uses_calendar_months_and_k_weighted_vol():
    from shared.annualization import kweighted_std
    dates, nav = _nav(gap_at=20)
    mine = mb.own_metrics(dates, nav, {0: 0.0}, None)
    mo = mb.month_ord(dates)
    years = (mo[-1] - mo[0]) / 12.0
    assert mine["return_ann"] == pytest.approx((nav.iloc[-1] / nav.iloc[0]) ** (1 / years) - 1, abs=1e-12)
    r = nav.to_numpy()[1:] / nav.to_numpy()[:-1] - 1
    assert mine["vol_ann"] == pytest.approx(kweighted_std(r, np.diff(mo), 12), abs=1e-12)


def test_real_return_deflates_by_the_last_cpi_month_at_or_before_each_nav_month():
    dates, nav = _nav(n=24)
    mo = mb.month_ord(dates)
    cpi = pd.Series(np.linspace(100, 104, 30), index=np.arange(mo[0] - 6, mo[0] + 24))     # starts before the NAV
    mine = mb.own_metrics(dates, nav, {0: 0.0}, cpi)
    real = nav.to_numpy() / cpi.reindex(mo).to_numpy()
    years = (mo[-1] - mo[0]) / 12.0
    assert mine["return_ann_real"] == pytest.approx((real[-1] / real[0]) ** (1 / years) - 1, abs=1e-12)


def test_rf_lookup_forward_fills_and_back_fills():
    rf = {100: 0.01, 103: 0.03}
    assert mb.rf_at(102, rf) == 0.01
    assert mb.rf_at(105, rf) == 0.03
    assert mb.rf_at(90, rf) == 0.01
    assert mb.rf_mean(100, 104, rf) == pytest.approx(np.mean([0.01, 0.01, 0.03, 0.03]))


def test_percentile_rank_is_p2_rule_share_strictly_below_fund_included():
    s = pd.Series([0.05, 0.01, 0.03, 0.03], index=list("abcd"))
    r = mb.pct_rank_lt(s)
    assert r.to_dict() == {"a": 0.75, "b": 0.0, "c": 0.25, "d": 0.25}
    for i in s.index:                               # the expression momentum.compute_momentum stores
        assert r[i] == float((s < s[i]).mean())


def test_capture_variant_moves_only_negative_downside_with_non_negative_upside():
    u = pd.DataFrame({"capture_ratio": [-3.0, 1.2, -0.5, 5.0], "downside_capture": [-0.2, 0.8, -0.1, 0.01], "upside_capture": [0.6, 0.96, -0.3, 0.9],
                      "in_universe": [1, 1, 1, 1], "fund_nature": ["Monetario"] * 4}, index=list("wxyz"))
    res, alt = mb.check_capture(u)
    assert alt.to_dict() == {"w": 5.0, "x": 1.2, "y": -0.5, "z": 5.0}
    assert res["n_negative_downside"] == 2 and res["n_negative_downside_negative_ratio"] == 2 and res["n_at_upper_clamp"] == 1


def test_truncation_frame_diff_sees_a_changed_cell_and_ignores_nan_pairs():
    tr = _load("b5_pit_truncation", "scripts/audit/p3/b5_pit_truncation.py")
    d1, d2 = pd.Timestamp("2019-11-30"), pd.Timestamp("2020-01-31")
    f = pd.DataFrame({"sharpe": [0.5, np.nan], "eligible": [True, False]}, index=["A", "B"])
    g = f.copy()
    g.loc["A", "sharpe"] = 0.5 + 1e-15
    out = tr.frame_diff({d1: f, d2: f}, {d1: g, d2: g}, pd.Timestamp("2019-12-31"))
    assert out["n_dates_compared"] == 1
    assert out["columns_differing"]["sharpe"]["n_cells"] == 1
    assert "eligible" not in out["columns_differing"]
    same = tr.frame_diff({d1: f}, {d1: f.copy()}, pd.Timestamp("2019-12-31"))
    assert same["columns_differing"] == {}
