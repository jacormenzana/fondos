# proyecto3/tests/test_macro_legs_gate_fnd0479.py
# -*- coding: utf-8 -*-
"""
FND-0479 Phase 1b: the PIT gate of the macro legs (scripts/audit/p3/macro_legs_gate.py, PREREG_FND-0479 section 6).
The self-test is green; the selection statistic is pit_crisis_variants.top_vs_pool; the placebo detects a planted effect; parity, comparability and
the crisis-coverage rule make a verdict INCOMPLETE; an end-to-end synthetic OFF / ON pair is judged. No DB (R-7), git is stubbed.

    python -m pytest proyecto3/tests/test_macro_legs_gate_fnd0479.py -q
"""

import importlib.util
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

_spec = importlib.util.spec_from_file_location("macro_legs_gate", _ROOT / "scripts" / "audit" / "p3" / "macro_legs_gate.py")
gate = importlib.util.module_from_spec(_spec)
sys.modules["macro_legs_gate"] = gate
_spec.loader.exec_module(gate)

from proyecto3.src.pit_backtest import build_weights, monthly_turnover
from proyecto3.src.pit_crisis_variants import top_vs_pool
from proyecto3.src.pit_run import PitInputs

from proyecto3.tests._model_before_jan2027 import model_before_jan2027  # noqa: E402,F401

pytestmark = pytest.mark.usefixtures("model_before_jan2027")      # this module tests the mechanism on synthetic funds, not the shipped model

GREEN = {"green": True}


# ---------------- statistics ----------------

def test_self_test_is_green():
    st = gate.self_test()
    assert st["green"] and st["planted_power"] >= 0.8 and st["null_false_pass_rate_per_family"] <= gate.ALPHA


def test_the_selection_gain_is_the_top_vs_pool_statistic():
    rng = np.random.default_rng(3)
    n = 40
    s, r, m = rng.uniform(0.3, 0.7, n), rng.normal(0, 0.02, n), rng.choice([0.8, 1.0, 1.15], n)
    d = pd.Timestamp("2008-10-31")
    panel = gate.Panel(natures={"A": [f"F{i:02d}" for i in range(n)]},
                       cells=[{"date": d, "nat": np.zeros(n, int), "pos": np.arange(n), "s": s, "r": r}], mult={d: [m]})
    got = gate.selection_gains(panel, None)[0]
    idx = pd.RangeIndex(n)
    want = top_vs_pool(pd.Series(s * m, idx), pd.Series(r, idx), 10) - top_vs_pool(pd.Series(s, idx), pd.Series(r, idx), 10)
    assert got == pytest.approx(want, abs=1e-15)
    assert gate.selection_gains(panel, [[np.arange(n)]])[0] == pytest.approx(got, abs=1e-15)          # the identity mapping is the observed gain


def test_the_placebo_detects_a_planted_effect_and_not_a_null_one():
    rng = np.random.default_rng(11)
    assert gate.placebo_test(gate.synthetic_panel(rng, True), n_perm=199)["p"] <= 0.05
    p_null = [gate.placebo_test(gate.synthetic_panel(rng, False), n_perm=99, seed=k)["p"] for k in range(30)]
    assert np.mean(np.array(p_null) <= 0.05) <= 0.2 and min(p_null) >= 1 / 100


def test_forward_drawdown_breach():
    idx = pd.date_range("2010-01-31", periods=14, freq=pd.offsets.MonthEnd())
    calm = pd.Series(0.005, index=idx)
    crash = calm.copy()
    crash.iloc[5] = -0.20
    assert (gate.forward_dd_breach(calm).dropna() == 0).all()
    b = gate.forward_dd_breach(crash)
    assert b.iloc[0] == 1.0 and b.iloc[2] == 1.0 and b.iloc[-1] != b.iloc[-1]          # 12-month window from t0 holds the crash; NaN at the end


# ---------------- synthetic OFF / ON pair ----------------

MONTHS = pd.date_range("2006-01-31", periods=60, freq=pd.offsets.MonthEnd())
CRISIS_MONTHS = MONTHS[(MONTHS >= "2008-01-31") & (MONTHS <= "2009-06-30")]
SUB_OF = {"Renta Fija Corto Plazo": "Defensiva", "Renta Fija Flexible": "Defensiva", "Mixtos": "Equilibrada", "Renta Variable": "Dinamica"}


def _pair(effect: float = 0.0):
    rng = np.random.default_rng(5)
    isins, nat = [], []
    for k, n in enumerate(gate.CORE_NATURES):
        for j in range(15):
            isins.append(f"N{k}F{j:02d}")
            nat.append(n)
    nat_of = dict(zip(isins, nat))
    klass = {i: rng.choice([0.8, 1.0, 1.15], p=[0.25, 0.5, 0.25]) for i in isins}
    attrs = pd.DataFrame({"Management_Company": [f"M{i}" for i in range(len(isins))], "Fund_Nature": nat}, index=pd.Index(isins, name="isin"))
    nav = pd.DataFrame(100.0 * np.cumprod(1 + rng.normal(0.003, 0.02, (len(MONTHS) + 1, len(isins))), axis=0),
                       index=pd.date_range(MONTHS[0], periods=len(MONTHS) + 1, freq=pd.offsets.MonthEnd()), columns=isins)
    regime = pd.Series(np.where(MONTHS.isin(CRISIS_MONTHS), "Crisis_Financiera", "Expansion"), index=MONTHS)
    hist = pd.DataFrame({"regime": regime, "weight_defensive": 0.5, "weight_balanced": 0.3, "weight_dynamic": 0.2}, index=MONTHS)
    rows, det = [], []
    for t in MONTHS:
        for i in isins:
            s = float(rng.uniform(0.3, 0.7))
            rows.append({"as_of": t, "regime": regime[t], "isin": i, "subportfolio": SUB_OF[nat_of[i]], "fund_name": i, "fund_nature": nat_of[i],
                         "fund_family_id": None, "score_base": s, "multiplier": 1.0, "score_final": s, "eligible": True})
    off_scores = pd.DataFrame(rows)
    on_scores = off_scores.copy()
    for k, r in on_scores.iterrows():
        rec = {"as_of": r["as_of"], "isin": r["isin"]}
        if r["regime"] == "Crisis_Financiera":
            m = klass[r["isin"]]
            on_scores.at[k, "score_final"] = r["score_final"] * m
            if m == 0.8:
                rec["m_macro_hy_malus"] = 0.8
            elif m == 1.15:
                rec["m_macro_hy_bonus"] = 1.15
        det.append(rec)
    detail = pd.DataFrame(det)
    for leg in ("m_macro_hy_malus", "m_macro_hy_bonus", "m_macro_vix_malus"):          # every crisis leg active somewhere in every core nature
        if leg not in detail.columns:
            detail[leg] = np.nan
    vix = (detail["as_of"].isin(CRISIS_MONTHS)) & detail["isin"].str.endswith("F14") & ~detail["isin"].str.startswith("N2")
    detail.loc[vix, "m_macro_vix_malus"] = 1.0            # a recorded factor of 1.0 only marks the leg active (the product is unchanged)

    def run(scores, legs, name, dtl):
        W, _ = build_weights(scores, attrs, hist, MONTHS)
        gross = pd.Series(rng.normal(0.004, 0.02, len(MONTHS)), index=MONTHS)
        table = pd.DataFrame({"regime": regime, "gross_1m": gross, "turnover": monthly_turnover(W), "cash_ret_1m": 0.001}, index=MONTHS)
        man = {"args": {"start": "2006-01-31", "macro_variant": "iterative_hy", "hysteresis_band": 0.0, "max_stale_days": 60,
                        "macro_legs": legs and "on", "keep_detail": True},
               "macro_legs": {"enabled": legs, "families": ["crisis"] if legs else None},
               "git_sha_full": "a" * 40 if not legs else "b" * 40, "clean_tree": {"clean": True, "dirty": []}}
        return {"dir": Path(name), "manifest": man, "table": table, "scores": scores, "detail": dtl,
                "inputs": PitInputs(nav=nav, attrs=attrs, ipc=None, rate=None, fx_exposed=None), "hist": hist}

    return run(off_scores, False, "OFF", None), run(on_scores, True, "ON", detail)


@pytest.fixture(scope="module")
def pair():
    return _pair()


def _doc_only(*a):
    return "doc/decisiones/PREREG_FND-0479.md\n"


def test_end_to_end_needs_every_tested_family_for_holm(pair):
    off, on = pair
    res = gate.judge(off, on, "crisis", peers={}, self_check=GREEN, git=_doc_only, n_perm=99, dsr=False)
    assert res["verdict"] == "INCOMPLETE" and any("Holm needs" in r for r in res["incomplete"])
    assert set(res["criteria"]) == {"1_sharpe", "2_drawdown", "3_net_return", "4_leave_2008_2009_out", "5_turnover", "P_placebo"}
    assert res["criteria"]["5_turnover"]["rebuild_max_abs_diff"] == {"off": 0.0, "on": 0.0}


def test_end_to_end_with_the_peer_family_is_a_pass_or_a_fail(pair):
    off, on = pair
    peer = dict(on, manifest=dict(on["manifest"], macro_legs={"enabled": True, "families": ["inflation"]}))
    res = gate.judge(off, on, "crisis", peers={"inflation": peer}, self_check=GREEN, git=_doc_only, n_perm=99, dsr=False)
    assert res["incomplete"] == [] and res["verdict"] in ("PASS", "FAIL")
    assert set(res["criteria"]["P_placebo"]["holm"]) == {"crisis", "inflation"}
    assert res["verdict"] == ("PASS" if all(v["pass"] for v in res["criteria"].values()) else "FAIL")
    rep = res["reported"]
    assert set(rep["flag_churn_by_leg"]) >= {"hy_malus", "hy_bonus"} and "off" in rep["worst_2008_2009_drawdown"]


def test_a_red_self_test_is_never_a_pass(pair):
    off, on = pair
    res = gate.judge(off, on, "crisis", peers={"inflation": on}, self_check={"green": False}, git=_doc_only, n_perm=49, dsr=False)
    assert res["verdict"] == "INCOMPLETE"


def test_parity(pair):
    off, on = pair
    assert gate.parity(off, on, _doc_only) == []
    assert gate.parity(off, on, lambda *a: "doc/x.md\nproyecto3/src/fund_scorer.py\n")[0].startswith("git diff")
    dirty = dict(on, manifest=dict(on["manifest"], clean_tree={"clean": False, "dirty": [" M shared/config.py"]}))
    assert "clean code tree" in gate.parity(off, dirty, _doc_only)[0]
    nosha = dict(on, manifest={k: v for k, v in on["manifest"].items() if k != "git_sha_full"})
    assert any("git sha" in r for r in gate.parity(off, nosha, _doc_only))


def test_comparability(pair):
    off, on = pair
    assert gate.comparability(off, on, "crisis") == []
    other = dict(on, manifest=dict(on["manifest"], args=dict(on["manifest"]["args"], start="2007-01-31")))
    assert "differ in arguments ['start']" in gate.comparability(off, other, "crisis")[0]
    assert any("ON for ['inflation']" in r for r in gate.comparability(off, on, "inflation"))
    assert any("scores_detail" in r for r in gate.comparability(off, dict(on, detail=None), "crisis"))


def test_crisis_coverage_flags_an_inactive_leg(pair):
    off, on = pair
    assert gate.crisis_coverage(on) == []
    d = on["detail"].copy()
    d.loc[d["isin"].str.startswith("N0") & (d["as_of"] == CRISIS_MONTHS[3]), "m_macro_hy_bonus"] = np.nan
    reasons = gate.crisis_coverage(dict(on, detail=d))
    assert len(reasons) == 1 and "hy_bonus inactive in Renta Fija Corto Plazo" in reasons[0]


def test_on_multipliers_is_the_product_of_the_macro_factors():
    det = pd.DataFrame({"as_of": ["2008-10-31"] * 3, "isin": ["A", "B", "C"], "m_macro_hy_malus": [0.8, np.nan, 0.8],
                        "m_macro_vix_malus": [0.8, np.nan, np.nan], "m_macro_cap": [0.7 / 0.64, np.nan, np.nan], "m_alpha_bonus": [1.1, 1.1, 1.1]})
    m = gate.on_multipliers(det).set_index("isin")["macro_mult"]
    assert m.to_dict() == pytest.approx({"A": 0.70, "B": 1.0, "C": 0.8})
