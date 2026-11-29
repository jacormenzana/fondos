# proyecto3/tests/test_fund_scorer_missing_metric_fnd0470.py
# -*- coding: utf-8 -*-
"""
FND-0470 (owner ruling, log 3229 item 1) / FND-0471 log 3237 (c): pins the NaN path of compute_base_scores.

A missing scored metric contributes exactly 0 (no rescaling, no neutral fill): compute_base_scores drops the NaN rows BEFORE the
percentile rank and adds the ranked values with fill_value=0. The primitive _normalize_metric ranks with na_option="bottom", which
gives a NaN the HIGHEST percentile (1.0, the best value) while _INVERTED_METRICS is empty; only the dropna() keeps that latent
inversion off the scoring path. test_missing_metric_scores_zero_not_best FAILS if the dropna() is removed.

R-7: imports ONLY fund_scorer -- no pipeline.py, no core.io, no DB.
"""

import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from proyecto3.src.fund_scorer import (BASE_WEIGHTS, SUBPORTFOLIO_WEIGHTS, _normalize_metric,  # noqa: E402
                                       compute_base_scores)

SUBS = ["Defensiva", "Equilibrada", "Dinamica"]
NATURE = "Test_Nature_No_Bonus"          # absent from NATURE_PROFILE_BONUS: the multiplicative bonus is exactly 1.0


def _weight(sub: str, metric: str) -> float:
    return float(dict(SUBPORTFOLIO_WEIGHTS.get(sub, BASE_WEIGHTS))[metric])


def test_normalize_metric_ranks_nan_as_best_latent_inversion():
    """Documents WHY the dropna() matters: the primitive alone puts a NaN at the top percentile."""
    r = _normalize_metric(pd.Series([0.1, np.nan, 0.9]), invert=False)
    assert r.iloc[1] == 1.0 and r.iloc[1] > r.iloc[2] > r.iloc[0]


@pytest.mark.parametrize("sub", SUBS)
def test_missing_metric_scores_zero_not_best(sub):
    df = pd.DataFrame({"Fund_Nature": [NATURE] * 3, "alpha_persistence": [np.nan, 0.1, 0.9]}, index=["NAN", "LOW", "HIGH"])
    s = compute_base_scores(df, subportfolio=sub)
    w = _weight(sub, "alpha_persistence")
    assert s["NAN"] == 0.0, f"a missing metric must add 0, got {s['NAN']} (the NaN is being ranked)"
    assert s["NAN"] < s["LOW"] < s["HIGH"]
    assert math.isclose(s["LOW"], 0.5 * w) and math.isclose(s["HIGH"], 1.0 * w)       # ranks over the 2 valid values only


@pytest.mark.parametrize("sub", SUBS)
def test_missing_metric_costs_its_weight_without_rescaling(sub):
    """Two otherwise identical top funds: the one without alpha_persistence loses exactly that metric's rank x weight (no renormalisation)."""
    df = pd.DataFrame({"Fund_Nature": [NATURE] * 3, "sharpe": [1.0, 1.0, 0.2], "alpha_persistence": [np.nan, 0.8, 0.2]},
                      index=["YOUNG", "OLD", "PEER"])
    s = compute_base_scores(df, subportfolio=sub)
    assert math.isclose(s["OLD"] - s["YOUNG"], 1.0 * _weight(sub, "alpha_persistence"))


@pytest.mark.parametrize("sub", SUBS)
def test_metric_missing_for_the_whole_cell_adds_nothing(sub):
    df = pd.DataFrame({"Fund_Nature": [NATURE] * 2, "sharpe": [0.2, 1.0], "alpha_persistence": [np.nan, np.nan]}, index=["A", "B"])
    s = compute_base_scores(df, subportfolio=sub)
    w = _weight(sub, "sharpe")
    assert math.isclose(s["A"], 0.5 * w) and math.isclose(s["B"], 1.0 * w)


@pytest.mark.parametrize("sub", SUBS)
def test_no_scored_metric_is_inverted(sub):
    """_INVERTED_METRICS is empty: for EVERY weighted metric a higher stored value scores higher (a NaN row cannot jump the order)."""
    for metric in dict(SUBPORTFOLIO_WEIGHTS.get(sub, BASE_WEIGHTS)):
        df = pd.DataFrame({"Fund_Nature": [NATURE] * 3, metric: [-0.5, 0.5, np.nan]}, index=["LOWV", "HIGHV", "NAN"])
        s = compute_base_scores(df, subportfolio=sub)
        assert s["HIGHV"] > s["LOWV"] > s["NAN"] == 0.0, f"{sub}/{metric}: {s.to_dict()}"
