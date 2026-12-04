# proyecto2/tests/utils/test_fx_label_audit_b4.py
# -*- coding: utf-8 -*-
"""Plan B4 (FND-0471 log 3233): the pure parts of scripts/audit/nav/fx_label_audit.py (which currency a fund's NAV values are in, the age of the rate the EUR
view applies, outliers in the ECB series).

R-7: no DB. The script is loaded by path; its database parts run read-only against the live store when the audit is produced.
"""
import importlib.util
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[3]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import numpy as np
import pandas as pd
import pytest

spec = importlib.util.spec_from_file_location("fx_label_audit", _ROOT / "scripts" / "audit" / "nav" / "fx_label_audit.py")
fa = importlib.util.module_from_spec(spec)
sys.modules["fx_label_audit"] = fa
spec.loader.exec_module(fa)

RNG = np.random.default_rng(7)


def _rates(n=60, start="2020-01-31", vol=0.025):
    """Month-end USD-per-EUR rates (a random walk) for every non-EUR currency the script expects."""
    d = pd.date_range(start, periods=n, freq="ME")
    out = {}
    for c in fa.NON_EUR:
        out[c] = pd.DataFrame({"date": d, "rate": 1.1 * np.exp(np.cumsum(RNG.normal(0, vol, n)))})
    return out


def _nav_from_log(dates, lr, start=100.0):
    return pd.DataFrame({"date": dates, "nav": start * np.exp(np.concatenate([[0.0], np.cumsum(lr)]))})


# ---------------------------------------------------------------------------------------------------------- rate lookup

def test_rate_at_takes_the_latest_rate_on_or_before_and_its_age():
    fx = pd.DataFrame({"date": pd.to_datetime(["2026-03-27", "2026-03-30", "2026-04-07"]), "rate": [1.0, 2.0, 3.0]})
    got = fa.rate_at(pd.Series(pd.to_datetime(["2026-03-31", "2026-04-06", "2026-03-30"])), fx)
    assert got["rate"].tolist() == [2.0, 2.0, 2.0]
    assert got["age"].tolist() == [1, 7, 0]
    capped = fa.rate_at(pd.Series(pd.to_datetime(["2026-04-06"])), fx, max_gap_days=5)
    assert np.isnan(capped["rate"].iloc[0])


def test_monthly_last_keeps_the_last_row_of_each_month_with_its_own_date():
    df = pd.DataFrame({"date": pd.to_datetime(["2026-01-15", "2026-01-30", "2026-02-27", "2026-02-03"]), "nav": [1.0, 2.0, 3.0, 4.0]})
    got = fa.monthly_last(df)
    assert got["date"].dt.strftime("%Y-%m-%d").tolist() == ["2026-01-30", "2026-02-27"]
    assert got["nav"].tolist() == [2.0, 3.0]


def test_log_returns_skip_a_missing_month_and_carry_the_fx_move():
    rates = _rates(6)
    d = rates["USD"]["date"]
    nav = pd.DataFrame({"date": d.drop(index=3), "nav": [100.0, 101.0, 102.0, 104.0, 105.0]})
    ret = fa.log_returns(nav, rates, fa.ALL_CCY)
    assert len(ret) == 3                                     # months 1, 2 and 5: month 4's return spans a gap and is dropped
    usd = np.log(rates["USD"]["rate"].to_numpy())
    assert ret["x_USD"].iloc[0] == pytest.approx(usd[1] - usd[0])
    assert ret["r_raw"].iloc[0] == pytest.approx(np.log(101 / 100))


# ---------------------------------------------------------------------------------------------------------- C1

def test_sibling_test_finds_the_currency_of_an_unhedged_class():
    """An unhedged EUR class and an unhedged USD class of one fund have the same EUR view; quoting the EUR series as USD would add the FX move."""
    rates = _rates(60)
    d = rates["USD"]["date"]
    x = np.diff(np.log(rates["USD"]["rate"].to_numpy()))
    eur_view = RNG.normal(0.004, 0.02, len(x))
    fund_eur = _nav_from_log(d, eur_view + RNG.normal(0, 0.0005, len(x)))   # quoted in EUR
    sib_usd = _nav_from_log(d, eur_view + x)                                 # quoted in USD: EUR view + dlog(USD per EUR)
    f_ret = fa.log_returns(fund_eur, rates, fa.ALL_CCY)
    s_ret = fa.log_returns(sib_usd, rates, fa.ALL_CCY)
    v = fa.sibling_verdict(f_ret, ["EUR", "USD"], [("SIB", "USD", s_ret)])
    assert v["winner"] == "EUR"
    assert v["best"]["EUR"]["te_monthly"] < 0.002 < v["best"]["USD"]["te_monthly"]


def test_sibling_test_without_a_clear_margin_decides_nothing():
    rates = _rates(40)
    d = rates["USD"]["date"]
    r = RNG.normal(0, 0.02, 39)
    a, b = fa.log_returns(_nav_from_log(d, r), rates, fa.ALL_CCY), fa.log_returns(_nav_from_log(d, RNG.normal(0, 0.02, 39)), rates, fa.ALL_CCY)
    assert fa.sibling_verdict(a, ["EUR", "USD"], [("SIB", "EUR", b)])["winner"] is None
    assert fa.sibling_verdict(a, ["EUR", "USD"], [])["winner"] is None


@pytest.mark.parametrize("evidence,expected", [
    ({"name": "EUR", "kid": "EUR", "returns": None}, ("EUR", "kid+name")),
    ({"name": "USD", "kid": None, "returns": None}, (None, "only name=USD")),
    ({"name": None, "kid": None, "returns": None}, (None, "no evidence")),
    ({"name": "USD", "kid": "EUR", "returns": None}, (None, "CONFLICT kid=EUR, name=USD")),
    ({"name": None, "kid": None, "source": "USD"}, ("USD", "source (source only, id match)")),
    ({"name": "USD", "kid": "EUR", "source": "USD"}, ("USD", "name+source; dissent kid=EUR")),
    ({"name": "GBP", "kid": "EUR", "source": "USD"}, (None, "CONFLICT kid=EUR, name=GBP, source=USD")),
    ({"kid": "EUR", "source": "USD"}, (None, "CONFLICT kid=EUR, source=USD")),
])
def test_decide_needs_two_agreeing_pieces_or_the_source_outnumbering_one_dissent(evidence, expected):
    assert fa.decide(evidence) == expected


def test_conversion_verdict():
    assert fa.conversion_verdict("EUR", "EUR") == "CORRECT"
    assert fa.conversion_verdict("USD", "EUR") == "WRONG"
    assert fa.conversion_verdict(None, "EUR") == "NOT TESTABLE"
    assert fa.conversion_verdict(None, None) == "EXCLUDED"
    assert fa.conversion_verdict("EUR", None) == "EXCLUDED"


def test_apply_probe_counts_the_source_only_for_the_security_the_series_came_from():
    rec = fa.finalize({"isin": "X", "fund_currency": "USD", "evidence": {"name": "USD", "kid": None, "returns": None}})
    assert rec["verdict"] == "NOT TESTABLE"
    other = fa.apply_probe([rec], {"X": {"ccy": "USD", "id_match": False}})[0]
    assert other["verdict"] == "NOT TESTABLE" and "source" not in other["evidence"]
    same = fa.apply_probe([rec], {"X": {"ccy": "USD", "id_match": True}})[0]
    assert same["values_ccy"] == "USD" and same["verdict"] == "CORRECT"
    wrong = fa.apply_probe([fa.finalize({**rec, "fund_currency": "EUR"})], {"X": {"ccy": "USD", "id_match": True}})[0]
    assert wrong["verdict"] == "WRONG"


# ---------------------------------------------------------------------------------------------------------- C3

def test_rate_outliers_flag_a_spike_a_reversal_and_a_gap():
    d = pd.bdate_range("2020-01-01", periods=300)
    rate = pd.Series(1.1 * np.exp(np.cumsum(RNG.normal(0, 0.003, 300))), index=d)
    rate.iloc[100] *= 1.08                                        # one-day print 8 % off that reverts next day
    df = pd.DataFrame({"date": d, "rate": rate.to_numpy()}).drop(index=range(200, 206)).reset_index(drop=True)   # a week missing
    got = fa.rate_outliers(df)
    assert str(d[100].date()) in got["spikes"] and str(d[100].date()) in got["reversals"]
    assert len(got["gaps"]) == 1 and got["gaps"][0][2] > fa.GAP_MAX_DAYS


def test_eom_vs_daily_and_vs_fred():
    d = pd.bdate_range("2024-01-01", "2024-03-31")
    daily = pd.DataFrame({"date": d, "rate": np.linspace(1.0, 1.2, len(d))})
    last = daily.groupby(daily["date"].dt.to_period("M")).tail(1)
    eom = pd.DataFrame({"date": last["date"].to_numpy(), "rate": last["rate"].to_numpy()})
    assert fa.eom_vs_daily(daily, eom) == []
    eom.loc[1, "rate"] *= 1.01
    assert [m for m, *_ in fa.eom_vs_daily(daily, eom)] == ["2024-02"]
    avg = daily.groupby(daily["date"].dt.to_period("M"))["rate"].mean()
    fred = pd.Series(avg.to_numpy(), index=pd.to_datetime(["2024-01-01", "2024-02-01", "2024-03-01"]))
    assert fa.vs_fred(daily, fred)["beyond_tol"] == []
    fred.iloc[2] *= 1.05
    assert [m for m, _ in fa.vs_fred(daily, fred)["beyond_tol"]] == ["2024-03"]


def test_ann_return_of_monthly_log_returns():
    assert fa.ann_return(pd.Series([np.log(1.01)] * 12)) == pytest.approx(1.01 ** 12 - 1)
