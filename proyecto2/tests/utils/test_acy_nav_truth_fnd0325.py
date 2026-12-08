# proyecto2/tests/utils/test_acy_nav_truth_fnd0325.py
# -*- coding: utf-8 -*-
"""FND-0325 S3: the pure parts of scripts/audit/nav/acy_nav_truth.py (pair and single share recovery, the pre-registered label rule, the seeded split,
the Tier-S gate, the sealed population bytes). R-7: no DB. The script is loaded by path."""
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

spec = importlib.util.spec_from_file_location("acy_nav_truth", _ROOT / "scripts" / "audit" / "nav" / "acy_nav_truth.py")
at = importlib.util.module_from_spec(spec)
sys.modules["acy_nav_truth"] = at
spec.loader.exec_module(at)

N = 60
F = list(at.FACTORS)


def _x(rng):
    cov = 0.0004 * (0.5 * np.ones((4, 4)) + 0.5 * np.eye(4))            # correlated FX moves, ~2 % a month
    return rng.multivariate_normal(np.zeros(4), cov, size=N)


def _frame(r, x, start=at.WINDOW_FIRST):
    d = {"period": pd.period_range(start, periods=len(r), freq="M"), "r_raw": r}
    for i, c in enumerate(F):
        d["x_" + c] = x[:, i]
    return pd.DataFrame(d)


def _portfolio(rng, w, asset_sd=0.04):
    """Local asset return a (noisy, like equity) and the unhedged EUR return of a portfolio with foreign weights w (dict)."""
    x = _x(rng)
    a = rng.normal(0.005, asset_sd, N)
    unh = a - sum(w.get(c, 0.0) * x[:, i] for i, c in enumerate(F))
    return a, unh, x


@pytest.mark.parametrize("h", ["EUR", "USD"])
def test_pair_recovers_usd_portfolio_despite_equity_noise(h):
    rng = np.random.default_rng(11)
    a, unh, x = _portfolio(rng, {"USD": 0.9})
    hedged_local = a + 0.001 + rng.normal(0, 0.0015, N)                       # carry + hedge noise
    i_h = F.index(h) if h != "EUR" else None
    hedged_raw = hedged_local                                                # quoted in h: raw = local return
    u = _frame(unh, x)                                                       # U quoted in EUR
    hh = _frame(hedged_raw, x)
    y, X = at.frame_xy(u, "EUR", hh, h)
    fit = at.ols_shares(y, X, h=None if h == "EUR" else h)
    assert fit["shares"]["USD"] == pytest.approx(0.9, abs=0.05)
    assert fit["shares"]["EUR"] == pytest.approx(0.1, abs=0.08)
    assert at.label(fit, "P") == ("USD", "USD")
    assert i_h is None or fit["n"] == N


def test_single_class_signature_is_too_noisy_for_equity():
    rng = np.random.default_rng(5)
    _, unh, x = _portfolio(rng, {"USD": 0.9}, asset_sd=0.05)
    fit = at.ols_shares(*at.frame_xy(_frame(unh, x), "EUR"))
    assert at.label(fit, "S")[0] in ("USD", at.UNDECIDABLE)
    assert fit["se"]["USD"] > 0.2


def test_single_class_usd_quote_is_converted_to_eur_view():
    rng = np.random.default_rng(7)
    _, unh_eur, x = _portfolio(rng, {"GBP": 1.0}, asset_sd=0.002)
    raw_usd = unh_eur + x[:, F.index("USD")]                                 # the same class quoted in USD
    fit = at.ols_shares(*at.frame_xy(_frame(raw_usd, x), "USD"))
    assert at.label(fit, "S") == ("GBP", "GBP")


def test_label_rule_bands():
    fit = lambda s, se, resid=0.001: {"n": 60, "shares": s, "se": {c: se for c in s}, "resid_sd": resid}   # noqa: E731
    eur = {"EUR": 0.95, "USD": 0.05, "GBP": 0.0, "JPY": 0.0, "CHF": 0.0}
    mcy = {"EUR": 0.40, "USD": 0.35, "GBP": 0.15, "JPY": 0.05, "CHF": 0.05}
    edge = {"EUR": 0.72, "USD": 0.28, "GBP": 0.0, "JPY": 0.0, "CHF": 0.0}
    assert at.label(fit(eur, 0.05), "P") == ("EUR", "EUR")
    assert at.label(fit(eur, 0.05, resid=0.007), "P") == (at.UNDECIDABLE, "EUR")       # unexplained FX: never a single currency
    assert at.label(fit(eur, 0.05, resid=0.007), "S") == ("EUR", "EUR")                # the residual gate is Tier P only
    assert at.label(fit(mcy, 0.10), "P") == (at.MCY, "EUR")
    assert at.label(fit(mcy, 0.20), "P") == (at.UNDECIDABLE, "EUR")
    assert at.label(fit(edge, 0.05), "P") == (at.UNDECIDABLE, "EUR")
    assert at.label({"n": 20}, "P") == (at.NOT_TESTABLE, None)


def test_too_few_months_not_testable():
    rng = np.random.default_rng(1)
    x = _x(rng)[:30]
    assert at.ols_shares(rng.normal(0, 0.01, 30), x) == {"n": 30}


def test_frame_xy_clips_to_window():
    rng = np.random.default_rng(2)
    x = np.vstack([_x(rng), _x(rng)[:6]])
    f = _frame(np.zeros(N + 6), x, start=str(pd.Period(at.WINDOW_FIRST, "M") - 3))
    y, X = at.frame_xy(f, "EUR")
    assert len(y) == N and X.shape == (N, 4)


def test_split_is_seeded_stratified_and_stable():
    rows = [{"family_id": f"F{i:04d}", "tier": "P" if i % 4 == 0 else "S", "nature_group": ["equity", "fixed_income", "mixed_alt"][i % 3]} for i in range(300)]
    a = at.split_families(rows)
    b = at.split_families(list(reversed(rows)))
    assert [(r["family_id"], r["split"]) for r in a] == [(r["family_id"], r["split"]) for r in b]
    for s in {r["stratum"] for r in a}:
        g = [r for r in a if r["stratum"] == s]
        assert sum(r["split"] == "HOLDOUT" for r in g) == len(g) // 3
    other = {r["family_id"]: r["split"] for r in at.split_families(rows, seed="other")}
    assert other != {r["family_id"]: r["split"] for r in a}


def test_population_bytes_are_deterministic_lf():
    rows = at.split_families([{"family_id": "F1", "tier": "S", "nature_group": "equity", "u_isin": "LU1", "u_ccy": "EUR", "h_isin": None, "h_ccy": None}])
    data = at.population_csv(rows)
    assert data == at.population_csv(rows) and b"\r" not in data
    assert data.splitlines()[0] == b"family_id,tier,nature_group,stratum,split,u_isin,u_ccy,h_isin,h_ccy"


def test_tier_s_gate():
    ok = [("equity", "USD", "USD")] * 14 + [("equity", "USD", "EUR")]                       # 14/15 = 0.933
    few = [("fixed_income", "EUR", "EUR")] * 14
    bad = [("mixed_alt", "MCY", "MCY")] * 16 + [("mixed_alt", "MCY", "USD")] * 4             # 0.80
    skip = [("equity", at.UNDECIDABLE, "USD")] * 10
    g = at.tier_s_gate(ok + few + bad + skip)
    assert g["equity"] == {"n": 15, "agree": 14, "rate": 0.9333, "admitted": True}
    assert g["fixed_income"]["admitted"] is False and g["fixed_income"]["n"] == 14
    assert g["mixed_alt"]["admitted"] is False


def test_nature_group():
    assert at.nature_group("Renta Variable") == "equity"
    assert at.nature_group("Monetario") == "fixed_income"
    assert at.nature_group("Mixtos") == at.nature_group(None) == "mixed_alt"
