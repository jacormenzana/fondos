# proyecto3/tests/test_manager_rule_fnd0490.py
# -*- coding: utf-8 -*-
"""FND-0490 + FND-0444: the manager rule (proyecto3/src/manager_rule.py) in the shared engine, the duplicate rule, the PIT and the live builder.

Two kinds of test: the rule itself, and the PORTFOLIO invariants the owner asked for (FND-0490 log 3724, constraint 3), checked on the finished portfolio:
no sub-fund twice, and the house limit holds. Pure: no database (R-7)."""
import dataclasses
import itertools
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from proyecto3.src import duplicate_holdings as dh  # noqa: E402
from proyecto3.src import manager_rule as mr  # noqa: E402
from proyecto3.src import pit_backtest as pb  # noqa: E402
from proyecto3.src.portfolio_engine import DEFAULT_CONSTRAINTS, PortfolioConstraints, select_and_weight, select_candidates  # noqa: E402
from shared import config as cfg  # noqa: E402
from shared import manager_groups as mg  # noqa: E402

DWS_A, DWS_B = "DEUTSCHE ASSET MANAGEMENT S.A.", "DWS INVESTMENT S.A. LUXEMBOURG 3"
AMUNDI_A, AMUNDI_B = "AMUNDI ASSET MANAGEMENT", "AMUNDI LUXEMBOURG S.A."
SUB_W = {"Defensiva": 0.55, "Equilibrada": 0.35, "Dinamica": 0.10}
RULES = ("none", "count:2", "count:3", "house_nature:1", "house_nature:2", "weight:0.12", "weight:0.15")


def _frame(rows):
    """rows of (isin, score, manager[, nature])"""
    return pd.DataFrame([{"isin": r[0], "score_total": r[1], "fund_name": f"NAME {r[0]} X", "fund_nature": r[3] if len(r) > 3 else "Renta Variable",
                          "management_company": r[2], "fund_family_id": f"FAM_{r[0]}"} for r in rows])


def _cons(rule, **kw):
    return PortfolioConstraints(**{"max_same_nature": 10, "weight_method": "equal", "manager_rule": rule, **kw})


# ------------------------------------------------------------------ the rule
def test_the_switch_is_a_valid_rule_and_the_engine_default_follows_it():
    assert mr.parse(cfg.P3_MANAGER_RULE) and DEFAULT_CONSTRAINTS.manager_rule == cfg.P3_MANAGER_RULE


@pytest.mark.parametrize("bad", ["", "count", "count:0", "count:2.5", "count:x", "weight:12", "weight:0", "legacy:2", "none:1", "house:2", "house_nature:nan"])
def test_a_rule_that_is_not_one_is_refused(bad):
    with pytest.raises(ValueError, match="manager rule"):
        mr.parse(bad)


def test_the_cap_and_the_duplicate_rule_use_different_keys_for_a_hosting_manco():
    host = "WAYSTONE MANAGEMENT COMPANY (LUX) S.A."
    assert mg.group_key(host, "I1") != mg.group_key(host, "I2")            # two unrelated managers: not one house for the cap
    assert mg.twin_key(host) == mg.twin_key(host) is not None              # but two classes of one hosted fund are still compared
    assert mg.twin_key(DWS_A) == mg.twin_key(DWS_B) == "DEUTSCHE BANK / DWS" and mg.twin_key(None) is None


# ------------------------------------------------------------------ FND-0444: the DWS pair
def _dws_pair():
    months = [(2024 + m // 12, m % 12 + 1) for m in range(36)]
    rng = np.random.default_rng(1)
    s = {m: float(x) for m, x in zip(months, rng.normal(0.005, 0.03, 36))}
    holdings = [{"isin": "LU0826453069", "family": "FAM_000680", "manager": DWS_A}, {"isin": "LU1663960265", "family": "FAM_000730", "manager": DWS_B}]
    return holdings, {"eur": {"LU0826453069": s, "LU1663960265": {k: v + 1e-5 for k, v in s.items()}}}


def test_one_sub_fund_under_two_legal_names_is_a_duplicate_only_with_the_house_key():
    holdings, returns = _dws_pair()
    assert dh._pairs(holdings, returns, "legacy") == []
    assert [p[:2] for p in dh._pairs(holdings, returns, "count:2")] == [("LU0826453069", "LU1663960265")]


def test_the_promotion_gate_follows_the_same_switch(monkeypatch):
    holdings, returns = _dws_pair()
    monkeypatch.setattr(dh, "load_holdings", lambda conn, isins: holdings)
    monkeypatch.setattr(dh, "load_returns", lambda conn, isins, window: returns)
    monkeypatch.setattr(dh, "load_identical_nav_pairs", lambda conn, isins: [])      # rule 3 (FND-0434) has its own tests
    ids = [h["isin"] for h in holdings]
    monkeypatch.setattr(cfg, "P3_MANAGER_RULE", "legacy")
    assert dh.check_scenario(None, ids) == ([], None)
    monkeypatch.setattr(cfg, "P3_MANAGER_RULE", "count:2")
    assert [p[:2] for p in dh.check_scenario(None, ids)[0]] == [tuple(ids)]
    assert dh.twins_of(None, ids) == {ids[0]: frozenset({ids[1]}), ids[1]: frozenset({ids[0]})}


# ------------------------------------------------------------------ FND-0490: the engine
def test_legacy_keeps_the_raw_string_cap_and_count_caps_the_house():
    c = _frame([("I1", 1.0, AMUNDI_A), ("I2", 0.9, AMUNDI_A), ("I3", 0.8, AMUNDI_B), ("I4", 0.7, "OTHER")])
    assert select_candidates(c, _cons("legacy"))["isin"].tolist() == ["I1", "I2", "I3", "I4"]          # the Amundi trio of the 12-08 DRAFT
    assert select_candidates(c, _cons("count:2"))["isin"].tolist() == ["I1", "I2", "I4"]


def test_the_count_is_global_and_one_per_fund():
    cands = {s: _frame([(f"{s}{k}", 1.0 - k / 10, AMUNDI_A) for k in range(3)] + [(f"{s}X", 0.1, f"OTHER {s}")]) for s in SUB_W}
    got = select_and_weight(cands, SUB_W, _cons("count:3", max_funds_per_sub=2), twins={})
    held = [i for df in got.values() for i in df["isin"]]
    assert held == ["Defensiva0", "Defensiva1", "Equilibrada0", "EquilibradaX", "DinamicaX"]


def test_house_nature_counts_each_nature_apart():
    c = _frame([("I1", 1.0, DWS_A, "Mixtos"), ("I2", 0.9, DWS_B, "Mixtos"), ("I3", 0.8, DWS_A, "Monetario")])
    assert select_candidates(c, _cons("house_nature:1"))["isin"].tolist() == ["I1", "I3"]


def test_equal_scores_are_ordered_by_isin_whatever_the_input_order():
    rows = [("I3", 0.5, "A"), ("I1", 0.5, "B"), ("I2", 0.5, "C")]
    for perm in itertools.permutations(rows):
        assert select_candidates(_frame(perm), _cons("none", max_funds_per_sub=2))["isin"].tolist() == ["I1", "I2"]


def test_a_weight_cap_drops_the_lowest_scored_fund_of_the_house_and_refills():
    c = _frame([("D1", 1.0, DWS_A), ("D2", 0.9, DWS_B), ("D3", 0.8, DWS_A)] + [(f"O{k}", 0.5 - k / 100, f"OTHER {k}") for k in range(4)])
    got = select_and_weight({"Defensiva": c}, {"Defensiva": 1.0}, _cons("weight:0.40", max_funds_per_sub=5), twins={})["Defensiva"]
    assert got["isin"].tolist() == ["D1", "D2", "O0", "O1", "O2"]


def test_a_weight_cap_counts_what_the_earlier_sub_portfolios_hold():
    cands = {s: _frame([(f"{s}D", 1.0, DWS_A)] + [(f"{s}{k}", 0.5 - k / 100, f"{s} {k}") for k in range(6)]) for s in ("Defensiva", "Equilibrada")}
    got = select_and_weight(cands, {"Defensiva": 0.5, "Equilibrada": 0.5}, _cons("weight:0.12", max_funds_per_sub=5), twins={})
    assert "DefensivaD" in set(got["Defensiva"]["isin"]) and "EquilibradaD" not in set(got["Equilibrada"]["isin"])     # 10 % + 10 % > 12 %


def test_a_weight_cap_without_the_sub_portfolio_weight_is_refused():
    from proyecto3.src.portfolio_engine import select_within_exposure
    with pytest.raises(ValueError, match="sub_weight"):
        select_within_exposure(_frame([("I1", 1.0, "A")]), _cons("weight:0.12"))


def test_the_rotation_check_judges_only_the_house_of_the_incoming_fund():
    rule = mr.parse("count:2")
    held = [("I1", AMUNDI_A, "X", 0.1), ("I2", AMUNDI_B, "X", 0.1), ("I3", DWS_A, "X", 0.1)]
    assert "tope de 2" in mr.refusal(rule, held, ("I4", AMUNDI_B, "X", 0.1)) and mr.refusal(rule, held, ("I5", DWS_B, "X", 0.1)) is None
    assert mr.refusal(mr.parse("none"), held, ("I4", AMUNDI_B, "X", 0.1)) is None
    assert mr.refusal(mr.parse("weight:0.25"), held, ("I4", AMUNDI_B, "X", 0.1)) and not mr.refusal(mr.parse("weight:0.30"), held, ("I4", AMUNDI_B, "X", 0.1))


# ------------------------------------------------------------------ portfolio invariants (log 3724, constraint 3)
def _universe(seed):
    """Random candidates: few large houses under two legal names each, tied scores, currency flags, and twin classes across the sub-portfolios."""
    rng = np.random.default_rng(seed)
    managers = [DWS_A, DWS_B, AMUNDI_A, AMUNDI_B] + [f"HOUSE {k}" for k in range(12)]
    natures = ["Mixtos", "Renta Variable", "Renta Fija Flexible", "Monetario"]
    funds = [(f"F{k:03d}", managers[rng.integers(len(managers))], natures[rng.integers(4)]) for k in range(120)]
    twins = {}
    for a, b in ((f"F{k:03d}", f"F{k + 60:03d}") for k in range(0, 60, 2)):
        twins[a], twins[b] = frozenset({b}), frozenset({a})
    cands = {}
    for sub in SUB_W:
        pick = rng.choice(120, 80, replace=False)
        f = _frame([(funds[j][0], round(float(rng.random()), 2), funds[j][1], funds[j][2]) for j in pick])
        f["fx_exposed"] = rng.random(len(f)) < 0.5
        cands[sub] = f
    return cands, twins


@pytest.mark.parametrize("rule", RULES)
@pytest.mark.parametrize("seed", range(6))
def test_the_finished_portfolio_holds_no_sub_fund_twice_and_respects_the_house_limit(rule, seed):
    cands, twins = _universe(seed)
    cons = _cons(rule, max_same_nature=5, max_exposed_weight=0.30)
    got = select_and_weight(cands, SUB_W, cons, twins=twins)
    rows = [(r["isin"], r["management_company"], r["fund_nature"], SUB_W[s] * r["weight"]) for s, df in got.items() for _, r in df.iterrows()]
    held = [r[0] for r in rows]
    assert len(held) == len(set(held)) > 10
    assert not [(a, b) for a in held for b in twins.get(a, ()) if b in held]
    assert mr.breaches(mr.parse(rule), rows) == {}
    again = select_and_weight({s: f.sample(frac=1.0, random_state=seed) for s, f in cands.items()}, SUB_W, cons, twins=twins)
    assert [df["isin"].tolist() for df in again.values()] == [df["isin"].tolist() for df in got.values()]          # input order never matters


# ------------------------------------------------------------------ the PIT
def _pit():
    at = pd.date_range("2024-01-31", periods=3, freq="ME")
    cands, twins = _universe(3)
    rows = []
    for t in at:
        for sub, f in cands.items():
            rows.append(pd.DataFrame({"as_of": t, "isin": f["isin"], "subportfolio": sub, "score_final": f["score_total"] + 0.01, "eligible": True,
                                      "fund_name": f["fund_name"], "fund_nature": f["fund_nature"], "fund_family_id": f["fund_family_id"]}))
    allf = pd.concat(cands.values()).drop_duplicates("isin").set_index("isin")
    attrs = pd.DataFrame({"Management_Company": allf["management_company"]})
    hist = pd.DataFrame({"regime": "X", "weight_defensive": 0.55, "weight_balanced": 0.35, "weight_dynamic": 0.10}, index=at)
    grid = pd.date_range("2023-12-31", periods=20, freq="ME")
    nav = pd.DataFrame({i: 100 * (1 + 0.001 * (k % 7)) ** np.arange(20) for k, i in enumerate(attrs.index)}, index=grid)
    return pd.concat(rows, ignore_index=True), attrs, hist, at, twins, nav


def test_the_pit_ignores_the_duplicate_map_under_legacy_and_requires_it_otherwise():
    scores, attrs, hist, at, twins, _ = _pit()
    legacy = dataclasses.replace(DEFAULT_CONSTRAINTS, manager_rule="legacy")
    a, _c = pb.build_weights(scores, attrs, hist, at, legacy)
    b, _c = pb.build_weights(scores, attrs, hist, at, legacy, twins=twins)
    pd.testing.assert_frame_equal(a, b)
    with pytest.raises(ValueError, match="duplicate map"):
        pb.build_weights(scores, attrs, hist, at, dataclasses.replace(legacy, manager_rule="none"))


def test_the_sensitivity_table_has_one_row_per_rule_and_measures_the_concentration(monkeypatch):
    from proyecto3.src.pit_run import PitInputs
    scores, attrs, hist, at, twins, nav = _pit()
    monkeypatch.setattr(pb, "pool_benchmark", lambda *a, **k: pd.Series(0.0, index=at))
    inputs = PitInputs(nav=nav, attrs=attrs, ipc=None, rate=None, twins=twins)
    run = type("R", (), {"scores": scores})()
    tab = pb.manager_rule_experiment(run, inputs, hist, at, ("legacy", "none", "weight:0.12", "count:2"), windows=(1,)).set_index("manager_rule")
    assert list(tab.index) == ["legacy", "none", "weight:0.12", "count:2"] and tab["sharpe"].notna().any()
    assert (tab.loc[["none", "weight:0.12", "count:2"], "same_fund_months"] == 0).all()
    assert tab.loc["weight:0.12", "max_top_house_weight"] <= 0.12 + 1e-9
    assert tab.loc["none", "mean_top_house_weight"] >= tab.loc["count:2", "mean_top_house_weight"]


def test_the_sensitivity_detail_holds_the_series_currency_and_stated_fees_of_every_rule(monkeypatch):
    from proyecto3.src.pit_run import PitInputs
    scores, attrs, hist, at, twins, nav = _pit()
    monkeypatch.setattr(pb, "pool_benchmark", lambda *a, **k: pd.Series(0.0, index=at))
    fees = pd.DataFrame({"Entry_Fee_Pct": 0.02, "Exit_Fee_Pct": 0.0}, index=attrs.index)
    fees.iloc[0] = np.nan                                                              # an unknown fee takes the median and is counted
    plain = PitInputs(nav=nav, attrs=attrs, ipc=None, rate=None, twins=twins)
    run, rules = type("R", (), {"scores": scores})(), ("none", "count:2")
    full = dataclasses.replace(plain, fees=fees, fx_exposed=pd.Series(True, index=attrs.index))
    detail = {}
    tab = pb.manager_rule_experiment(run, full, hist, at, rules, windows=(1,), detail=detail).set_index("manager_rule")
    s, w = detail["series"], detail["weights"]
    assert list(s["manager_rule"].unique()) == list(rules) and len(s) == len(rules) * len(at) and set(w["manager_rule"]) == set(rules)
    one, held = s[s["manager_rule"] == "none"].set_index("date"), w[w["manager_rule"] == "none"].groupby("date")["weight"].sum()
    assert one["fx_weight"].to_numpy() == pytest.approx(held.to_numpy())               # every fund is foreign here, so the exposure is the invested weight
    assert one["stated_fee_cost_1m"].iloc[0] == pytest.approx(0.02 * held.iloc[0])     # the first month buys everything: entry fee x invested weight
    assert one["net_stated_fees_1m"].to_numpy() == pytest.approx((one["gross_1m"] - one["stated_fee_cost_1m"]).to_numpy())
    assert tab.loc["none", "mean_fx_weight"] == pytest.approx(one["fx_weight"].mean()) and tab.loc["none", "annual_stated_fee_drag"] > 0
    bare = pb.manager_rule_experiment(run, plain, hist, at, rules, windows=(1,)).set_index("manager_rule")
    assert bare[["mean_fx_weight", "annual_stated_fee_drag", "ann_return_stated_fees"]].isna().all().all()      # not measured, never 0
    same = ["ann_return", "sharpe", "max_drawdown", "mean_turnover", "mean_houses"]
    no_fees = pb.manager_rule_experiment(run, dataclasses.replace(full, fees=None), hist, at, rules, windows=(1,)).set_index("manager_rule")
    pd.testing.assert_frame_equal(no_fees[same], tab[same])                            # the extra outputs change no existing figure (the currency cap does: same fx here)


def test_house_concentration_groups_legal_names():
    W = pd.DataFrame({"A": [0.1, np.nan], "B": [0.2, np.nan], "C": [0.3, np.nan]}, index=pd.date_range("2024-01-31", periods=2, freq="ME"))
    c = pb.house_concentration(W, pd.Series({"A": DWS_A, "B": DWS_B, "C": None}))
    assert c["houses"].iloc[0] == 2 and c["top_house_weight"].iloc[0] == pytest.approx(0.3) and c.iloc[1].isna().all()


# ------------------------------------------------------------------ the live builder
def _build(monkeypatch, rule, cands):
    """PortfolioBuilder.build on explicit candidates, with no database: what is held, per sub-portfolio."""
    from proyecto3.src import portfolio_builder as builder
    from proyecto3.src.regime_classifier import RegimeResult
    from shared.governance import lineage, run_identity
    monkeypatch.setattr(cfg, "P3_MANAGER_RULE", rule)
    monkeypatch.setattr(builder, "PORTFOLIO_HYSTERESIS_ENABLED", False)
    monkeypatch.setattr(builder, "flag_fx_exposed", lambda conn, c: c)
    monkeypatch.setattr(builder, "_duplicate_twins", lambda *a, **k: {})
    monkeypatch.setattr(lineage, "safe_stamp", lambda *a, **k: None)
    monkeypatch.setattr(run_identity, "build_identity", lambda *a, **k: None)
    regime = RegimeResult(pd.Timestamp("2026-12-12"), "Shock_Energetico", *SUB_W.values(), *([None] * 7))
    frame = pd.concat([f.assign(block=s) for s, f in cands.items()], ignore_index=True)
    port = builder.PortfolioBuilder(None).build(regime, "s", dry_run=True, candidates=frame)
    return {sp.name: [f["isin"] for f in sp.funds] for sp in port.sub_portfolios}


def test_the_live_builder_counts_a_fund_once_except_under_legacy(monkeypatch):
    cands = {s: _frame([(f"{s}D", 1.0, DWS_A)] + [(f"{s}{k}", 0.5 - k / 100, f"{s} {k}", f"N{k}") for k in range(6)]) for s in SUB_W}
    got = _build(monkeypatch, "legacy", cands)
    assert "DefensivaD" in got["Defensiva"] and "EquilibradaD" not in got["Equilibrada"]          # the double count of FND-0490, kept bit for bit
    got = _build(monkeypatch, "count:2", cands)
    assert "EquilibradaD" in got["Equilibrada"] and "DinamicaD" not in got["Dinamica"]            # two funds of the house, then the cap


@pytest.mark.parametrize("rule", RULES)
def test_the_live_builder_and_the_pit_engine_build_the_same_portfolio(monkeypatch, rule):
    cands, _ = _universe(1)
    cands = {s: f.drop(columns="fx_exposed") for s, f in cands.items()}
    from proyecto3.src import portfolio_builder as builder
    cons = PortfolioConstraints(manager_rule=rule, weight_method=builder.WEIGHT_METHOD)
    pit = select_and_weight(cands, SUB_W, cons, twins={})
    assert _build(monkeypatch, rule, cands) == {s: df["isin"].tolist() for s, df in pit.items()}
