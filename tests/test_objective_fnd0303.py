"""FND-0303: the portfolio objective has one definition (shared/objective.py); the report and the PIT target read it."""
import datetime as dt
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from shared import config, objective


def test_spread_is_the_owner_decision():
    assert config.PORTFOLIO_TARGET_SPREAD == 0.02
    assert not hasattr(config, "MIN_REAL_RETURN_TARGET")      # the unused 11% constant is gone


def test_objective_scalar_and_missing_m3():
    assert objective.objective_annual(0.04, 3.5) == pytest.approx(0.075)
    assert objective.objective_annual(0.04, None) == pytest.approx(0.04)       # without M3 only the IPC
    assert objective.objective_annual(None, 3.5) is None
    assert objective.objective_annual(float("nan"), 3.5) is None


def test_objective_series_matches_the_old_pit_formula():
    idx = pd.date_range("2024-01-31", periods=4, freq="ME")
    ipc = pd.Series([0.03, np.nan, 0.04, 0.05], index=idx)
    m3 = pd.Series([4.0, 3.0, np.nan, 2.0], index=idx)
    old = (ipc + (m3 / 100.0).fillna(0.0)).where(ipc.notna())
    pd.testing.assert_series_equal(objective.objective_annual(ipc, m3), old)
    pd.testing.assert_series_equal(objective.objective_annual(ipc, None), ipc.where(ipc.notna()))


def test_aspiration_and_monthly_equivalent():
    base = objective.objective_annual(0.0436, 3.49)
    assert objective.aspiration_annual(base) == pytest.approx(base + 0.02)
    assert objective.aspiration_annual(None) is None
    m = objective.monthly_equivalent(0.0785)
    assert (1 + m) ** 12 - 1 == pytest.approx(0.0785)
    assert objective.monthly_equivalent(None) is None


def test_yoy_from_levels_guards():
    assert objective.yoy_from_levels(105.4, 100.42) == pytest.approx(0.04959, abs=1e-4)
    assert objective.yoy_from_levels(None, 100.0) is None
    assert objective.yoy_from_levels(100.0, None) is None
    assert objective.yoy_from_levels(100.0, 0.0) is None


def _macro(drop_eu_last=False, m3=True):
    """A classifier-like macro frame (RegimeClassifier._macro columns): the inputs the report's objective now reads (Case 3, 2026-11-29)."""
    idx = pd.date_range("2025-09-30", "2026-09-30", freq="ME")
    es, eu = 105.40 / 100.42 - 1, 134.31 / 130.00 - 1
    m = pd.DataFrame({"ipc_yoy_es": 0.04, "ipc_yoy_eu": 0.03, "m3_yoy": 3.5}, index=idx)
    m.loc[idx[-1], ["ipc_yoy_es", "ipc_yoy_eu"]] = es, eu
    if drop_eu_last:
        m.loc[idx[-1], "ipc_yoy_eu"] = np.nan
    if not m3:
        m = m.drop(columns="m3_yoy")
    m["ipc_yoy_avg"] = m[["ipc_yoy_es", "ipc_yoy_eu"]].mean(axis=1)
    return m


class _Clf:
    def __init__(self, macro):
        self._macro = macro

    def current_objective(self):
        return objective.objective_snapshot(self._macro)


class _NoSql:
    def execute(self, *a, **k):
        raise AssertionError("the report must read the objective from the engine, not compute it")


def test_report_target_is_ipc_mean_plus_m3_with_a_date_based_base():
    from proyecto3.src.monthly_report import _get_objetivo_ipc_m3
    out = _get_objetivo_ipc_m3(_NoSql(), _Clf(_macro()))
    es, eu = 105.40 / 100.42 - 1, 134.31 / 130.00 - 1
    assert out["ipc_yoy"] == pytest.approx((es + eu) / 2)
    assert out["objetivo_anual"] == pytest.approx((es + eu) / 2 + 0.035)
    assert out["aspiracion_anual"] == pytest.approx(out["objetivo_anual"] + config.PORTFOLIO_TARGET_SPREAD)
    assert (1 + out["objetivo_mensual"]) ** 12 - 1 == pytest.approx(out["objetivo_anual"])
    assert out["date"] == pd.Timestamp("2026-09-30")


def test_report_target_steps_back_to_the_last_month_with_both_ipc_legs():
    """Case 3: with EU missing at the last month the objective is the previous month with BOTH legs (the old query used ES alone)."""
    from proyecto3.src.monthly_report import _get_objetivo_ipc_m3
    out = _get_objetivo_ipc_m3(_NoSql(), _Clf(_macro(drop_eu_last=True)))
    assert out["date"] == pd.Timestamp("2026-08-31") and out["ipc_yoy"] == pytest.approx(0.035)


def test_report_target_without_m3_or_ipc():
    """Case 3: an objective without one of its inputs is N/D (it used to print the IPC alone labelled IPC+M3)."""
    from proyecto3.src.monthly_report import _get_objetivo_ipc_m3
    gone = _get_objetivo_ipc_m3(_NoSql(), _Clf(_macro(m3=False)))
    assert gone["ipc_yoy"] is None and gone["objetivo_anual"] is None and gone["aspiracion_anual"] is None
