# proyecto3/tests/test_survivorship_scenarios_b4.py
# -*- coding: utf-8 -*-
"""Plan B4 / FND-0436: the pure parts of scripts/audit/p3/survivorship_scenarios.py (the survivorship charge, the drawdown and Sharpe-gap break-evens, the
attrition the panel shows). R-7: no DB; the script is loaded by path."""
import importlib.util
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import numpy as np
import pandas as pd
import pytest

spec = importlib.util.spec_from_file_location("survivorship_scenarios", _ROOT / "scripts" / "audit" / "p3" / "survivorship_scenarios.py")
ss = importlib.util.module_from_spec(spec)
sys.modules["survivorship_scenarios"] = ss
spec.loader.exec_module(ss)

IDX = pd.date_range("2005-01-31", periods=240, freq="ME")
RNG = np.random.default_rng(11)


def _series(mu=0.004, sd=0.015):
    return pd.Series(RNG.normal(mu, sd, len(IDX)), index=IDX)


def test_max_drawdown():
    assert ss.max_drawdown(pd.Series([0.1, -0.5, 0.2])) == pytest.approx(-0.5)
    assert ss.max_drawdown(pd.Series([0.01, 0.02])) == 0.0


def test_charge_is_monthly_and_heavier_inside_the_crisis():
    r = pd.Series(0.0, index=IDX)
    even = ss.charge(r, 0.012)
    assert even.sum() == pytest.approx(-0.012 * len(IDX) / 12)
    c = ss.charge(r, 0.012, crisis_mult=3.0)
    inside = (IDX >= pd.Timestamp(ss.CRISIS[0])) & (IDX <= pd.Timestamp(ss.CRISIS[1]))
    assert c[inside].unique().tolist() == pytest.approx([-0.003])
    assert c[~inside].unique().tolist() == pytest.approx([-0.001])
    assert r.eq(0.0).all()                                         # the input is not modified


def test_dd_break_even_lands_on_the_cap():
    r = _series()
    x = ss.dd_break_even(r)
    assert x is not None and x > 0
    assert ss.max_drawdown(ss.charge(r, x)) == pytest.approx(ss.DD_CAP, abs=1e-6)
    assert ss.dd_break_even(pd.Series([-0.2, 0.0], index=IDX[:2])) == 0.0


def test_sharpe_gap_break_even_erases_the_leader_advantage():
    cash = pd.Series(0.001, index=IDX)
    base = _series()
    port, pool = base + 0.001, base + RNG.normal(0, 0.002, len(IDX))
    g = ss.sharpe_gap_break_even(port, pool, cash)
    assert g["leader"] == "portfolio" and g["extra_annual_loss_to_erase"] > 0
    assert ss.sharpe(ss.charge(port, g["extra_annual_loss_to_erase"]), cash) == pytest.approx(g["sharpe_pool"], abs=1e-3)


def test_scenario_table_charges_both_series_the_same():
    cash = pd.Series(0.0, index=IDX)
    p, b = _series(), _series()
    rows = ss.scenario_table(p, b, cash)
    assert rows[0]["scenario"] == "as reported" and len(rows) == 1 + 2 * len(ss.SCENARIOS)
    assert all(r["dd_portfolio"] <= rows[0]["dd_portfolio"] + 1e-9 for r in rows[1:])


def test_attrition_counts_only_funds_that_stopped_before_the_cutoff():
    spans = pd.DataFrame({"isin": list("ABCD"),
                          "first": pd.to_datetime(["2019-01-31", "2019-01-31", "2020-06-30", "2021-01-31"]),
                          "last": pd.to_datetime(["2022-02-28", "2026-11-30", "2026-10-30", "2026-07-31"])})
    att = ss.attrition(spans, pd.Timestamp("2026-12-03")).set_index("year")
    assert att.at[2022, "stopped"] == 1 and att.at[2022, "alive_at_start"] == 4
    assert att.at[2026, "stopped"] == 1                           # D: last NAV more than 3 months before the panel's end; C is not
