# proyecto3/tests/test_persistence_floor_fnd0472.py
# -*- coding: utf-8 -*-
"""
FND-0472 phase a1: ONE persistence-floor predicate (shared/persistence_floor.py) for live P2 and the point-in-time engine.

Before the fix the PIT engine never read shared.config.MIN_NAV_PERSIST (84) and applied about 54 months by its own window
mechanics (42 observations + 4 scored windows of 36 months stepping 6), so 3_Backtesting reported a rule live does not run
(Case 2, FND-0472 log 3260). Owner ruling 2026-11-29 (log 3264): 84 months in both engines.

No DB, no pipeline imports (R-7): the live wiring is checked on the source text of run_pipeline.py.

    python -m pytest proyecto3/tests/test_persistence_floor_fnd0472.py -q
"""
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from shared import config
from shared.persistence_floor import meets_persistence_floor, persistence_floor
from proyecto3.src.pit_peer_metrics import alpha_persistence, trailing_alpha_persistence

N = 120


@pytest.fixture(autouse=True, scope="module")
def _old_trailing_window():
    """These cases describe the window of the OFF path (`date > last - N months`), which is the rollback of FND-0438 2b; the closed-month window is tested in
    proyecto2/tests/calculations/test_trailing_window_closed_month_2b.py and in the closed cases of proyecto3/tests/test_pit_trailing_window_fnd0303.py."""
    from shared import config as _cfg
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(_cfg, "TRAILING_WINDOW_CLOSED_MONTH_ENABLED", False)
        yield


@pytest.fixture(autouse=True)
def _pin(monkeypatch):
    monkeypatch.setattr(config, "MIN_NAV_PERSIST", 84)


def _panel(n=N, young_start=0):
    """Five peers from the first month and one fund F that starts at `young_start`; month-end dates, no gaps."""
    rng = np.random.default_rng(7)
    dates = pd.date_range("2005-01-31", periods=n, freq=pd.offsets.MonthEnd())
    cols = {f"P{i}": pd.Series(100.0 * np.cumprod(1.0 + rng.normal(0.004, 0.02, n)), index=dates) for i in range(5)}
    f = pd.Series(100.0 * np.cumprod(1.0 + rng.normal(0.005, 0.02, n)), index=dates)
    f.iloc[:young_start] = np.nan
    cols["F"] = f
    panel = pd.DataFrame(cols)
    return panel, pd.Series({c: "X" for c in panel.columns})


# ---------------------------------------------------------------- the predicate

def test_the_floor_is_read_from_config_at_call_time(monkeypatch):
    assert persistence_floor() == 84
    assert meets_persistence_floor(84) is True and meets_persistence_floor(83) is False
    monkeypatch.setattr(config, "MIN_NAV_PERSIST", 60)
    assert persistence_floor() == 60 and meets_persistence_floor(60) is True


def test_an_explicit_floor_overrides_config_and_zero_means_none():
    assert meets_persistence_floor(10, 10) is True and meets_persistence_floor(9, 10) is False
    assert meets_persistence_floor(0, 0) is True


def test_an_array_gives_an_elementwise_mask():
    got = meets_persistence_floor(np.array([1, 83, 84, 200]))
    assert got.dtype == bool and got.tolist() == [False, False, True, True]


# ---------------------------------------------------------------- the PIT engine

def test_pit_persistence_starts_exactly_at_the_84th_observation():
    panel, nature = _panel()
    res = alpha_persistence(panel, nature)["alpha_persistence"]["F"]
    assert res.iloc[:83].isna().all()                       # 83 observations: below the live floor
    assert np.isfinite(res.iloc[83])                        # the 84th: live P2 would publish it
    assert res.iloc[83:].notna().all()


def test_without_the_floor_the_old_54_month_mechanics_return():
    """Mutation check: the window mechanics alone score from 54 months after the first observation (the fourth 36-month window,
    stepping 6, ends at month 36 + 3 * 6), the bias the ticket removes."""
    panel, nature = _panel()
    res = alpha_persistence(panel, nature, min_history=0)["alpha_persistence"]["F"]
    first = int(np.flatnonzero(res.notna().to_numpy())[0])
    assert first == 54                                      # 54 months after the first observation, far below the 84 floor
    floored = alpha_persistence(panel, nature)["alpha_persistence"]["F"]
    pd.testing.assert_series_equal(floored.iloc[83:], res.iloc[83:])   # above the floor the values are unchanged


def test_the_floor_counts_the_fund_s_own_observations_not_the_panel_s():
    panel, nature = _panel(young_start=30)
    res = alpha_persistence(panel, nature)["alpha_persistence"]["F"]
    own = res.iloc[30:]
    assert own.iloc[:83].isna().all() and np.isfinite(own.iloc[83])


def test_a_config_change_moves_the_pit_floor(monkeypatch):
    monkeypatch.setattr(config, "MIN_NAV_PERSIST", 60)
    panel, nature = _panel()
    res = alpha_persistence(panel, nature)["alpha_persistence"]["F"]
    assert res.iloc[:59].isna().all() and np.isfinite(res.iloc[59])


def test_the_trailing_variant_applies_the_floor_to_the_whole_history():
    panel, nature = _panel()
    res = trailing_alpha_persistence(panel, nature, 60)["alpha_persistence"]["F"]
    assert res.iloc[:83].isna().all() and np.isfinite(res.iloc[83])
    unfloored = trailing_alpha_persistence(panel, nature, 60, min_history=0)["alpha_persistence"]["F"]
    assert np.isfinite(unfloored.iloc[59])                  # the window alone would have scored it at 60


# ---------------------------------------------------------------- one predicate, both engines (P#11)

def _src(rel):
    return (_ROOT / rel).read_text(encoding="utf-8")


def test_live_p2_gates_persistence_through_the_shared_predicate():
    text = _src("proyecto2/src/pipeline/run_pipeline.py")
    assert "from shared.persistence_floor import meets_persistence_floor" in text
    spec = re.search(r'MetricFamilySpec\(\s*"persistence",.*?\n    \),\n', text, re.S).group(0)
    assert "sample_gate=meets_persistence_floor" in spec and "min_obs" not in spec
    assert "MIN_NAV_PERSIST" not in text                    # no second copy of the floor in P2


def test_the_pit_engine_uses_the_shared_predicate_and_keys_its_cache_on_the_floor():
    assert "meets_persistence_floor" in _src("proyecto3/src/pit_peer_metrics.py")
    assert '"persistence_floor": persistence_floor()' in _src("proyecto3/src/pit_run.py")


def test_the_report_no_longer_lists_the_floor_as_a_difference_with_production():
    assert "no aplica el suelo" not in _src("proyecto3/src/monthly_report.py")
