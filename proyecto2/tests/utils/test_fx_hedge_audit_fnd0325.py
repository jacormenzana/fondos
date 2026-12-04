# proyecto2/tests/utils/test_fx_hedge_audit_fnd0325.py
# -*- coding: utf-8 -*-
"""FND-0325: the pure parts of scripts/audit/nav/fx_hedge_audit.py (exposure signature, the sibling hedge test, the measured ceiling, the verdict).
R-7: no DB. The script is loaded by path."""
import importlib.util
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[3]
for _p in (_ROOT, _ROOT / "scripts" / "audit" / "nav"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import numpy as np
import pandas as pd
import pytest

spec = importlib.util.spec_from_file_location("fx_hedge_audit", _ROOT / "scripts" / "audit" / "nav" / "fx_hedge_audit.py")
fh = importlib.util.module_from_spec(spec)
sys.modules["fx_hedge_audit"] = fh
spec.loader.exec_module(fh)

RNG = np.random.default_rng(3)
N = 60


def _frame(r, x):
    """A returns frame as fx_label_audit.log_returns builds it: period, r_raw and one x_ column per non-EUR currency."""
    d = {"period": pd.period_range("2021-01", periods=len(r), freq="M"), "r_raw": r}
    for c in fh.FACTORS:
        d["x_" + c] = x[c]
    return pd.DataFrame(d)


def _x():
    return {c: RNG.normal(0, 0.02, N) for c in fh.FACTORS}


def test_exposure_reads_the_foreign_weight_of_an_unhedged_class():
    x, asset = _x(), RNG.normal(0.005, 0.01, N)
    unhedged = asset - 0.8 * x["USD"]                       # 80 % in USD assets, EUR view: the value falls when USD per EUR rises
    e = fh.exposure(_frame(unhedged, x))
    assert e["E"] == pytest.approx(0.8, abs=0.3) and e["se"] < 0.25        # 4 factors, 60 months: se about 0.15
    hedged = fh.exposure(_frame(asset, x))
    assert abs(hedged["E"]) < 0.3


def test_exposure_needs_min_months():
    x = {c: v[:20] for c, v in _x().items()}
    assert fh.exposure(_frame(RNG.normal(0, 0.01, 20), x))["E"] is None


def test_sibling_hedge_tells_hedged_from_unhedged():
    x, local = _x(), RNG.normal(0.005, 0.01, N)
    usd_class = _frame(local, x)                            # USD class quoted in USD: the local return
    eur_unhedged = _frame(local - x["USD"] + RNG.normal(0, 0.0005, N), x)
    eur_hedged = _frame(local + RNG.normal(0, 0.0005, N), x)
    assert fh.sibling_hedge(eur_unhedged, [("SIB", "USD", usd_class)])["verdict"] == "UNHEDGED"
    assert fh.sibling_hedge(eur_hedged, [("SIB", "USD", usd_class)])["verdict"] == "HEDGED"
    assert fh.sibling_hedge(eur_hedged, [])["verdict"] is None


def test_best_cut_and_ceiling():
    c = fh.best_cut([0.0, 0.1, 0.2, 0.3], [0.9, 1.0, 1.2])
    assert 0.3 < c["cut"] < 0.9 and c["balanced_accuracy"] == 1.0
    assert fh.best_cut([], [1.0])["cut"] is None
    assert fh.hedged_ceiling([0.0] * 9 + [1.0]) == pytest.approx(0.1)
    assert fh.hedged_ceiling([None]) is None


@pytest.mark.parametrize("sib,exp,expected", [
    ({"verdict": "HEDGED"}, {"E": 2.0, "se": 0.1}, "NOT EXPOSED"),
    ({"verdict": None}, {"E": 1.5, "se": 0.1}, "EXPOSED"),
    ({"verdict": None}, {"E": 1.0, "se": 0.5}, "UNCERTAIN"),
    ({"verdict": "UNHEDGED"}, {"E": 1.0, "se": 0.5}, "EXPOSED"),          # unhedged and the portfolio moves against the euro
    ({"verdict": "UNHEDGED"}, {"E": 0.0, "se": 0.1}, "NOT EXPOSED"),      # unhedged EUR class of a EUR portfolio
    ({"verdict": None}, {"E": 0.0, "se": 0.1}, "NOT EXPOSED"),
    ({"verdict": None}, {"E": None, "se": None}, "NOT TESTABLE"),
])
def test_verdict(sib, exp, expected):
    assert fh.verdict(sib, exp, 0.85)[0] == expected
