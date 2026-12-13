"""
Case 1 (2026-11-29): return reconciliation between the P3 engine and the monthly report.

Defect fixed: 'Pool sin costes' (the engine's pool_benchmark) re-averaged each sub-portfolio over the funds that HAD a forward return, while
'Pool con costes' (backtest_report.pool_costed) and the portfolio leave a missing fund's weight in cash: on the 2026-11-29 table the two
columns differed by up to 6.8 bp beyond the 25 bp charge in 7 windows. Also: three copies of the pool weights (pit_benchmarks,
pit_baselines, the loop in pool_benchmark), three copies of the chained-series cost (assemble_table, benchmark_series, net_series) and
two Sharpe formulas for one printed figure (series_stats in the chained table, backtest_inference.sharpe_ratio in the verdict line).

What is pinned here:
  * the hand-checked case of the defect (a pool fund without a forward NAV keeps its weight in cash);
  * one definition of the pool, of the chained cost and of the Sharpe;
  * end to end on a synthetic universe with a fund that dies: every return figure of 3_Backtesting and of its manifest equals an
    INDEPENDENT recomputation from the engine's month table (numpy only) within 1e-6 (0.01 bp; display rounding is 0.1 %).
No DB (R-7).
"""
import json
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

openpyxl = pytest.importorskip("openpyxl")

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from proyecto3.src import backtest_report as br  # noqa: E402
from proyecto3.src import monthly_report as mr  # noqa: E402
from proyecto3.src import pit_backtest as pb  # noqa: E402
from proyecto3.src import pit_baselines, pit_benchmarks, pit_cost_check  # noqa: E402
from proyecto3.src.backtest_inference import sharpe_ratio  # noqa: E402
from proyecto3.tests import test_pit_backtest as tpb  # noqa: E402

from proyecto3.tests._model_before_jan2027 import model_before_jan2027  # noqa: E402,F401

pytestmark = pytest.mark.usefixtures("model_before_jan2027")      # this module tests the mechanism on synthetic funds, not the shipped model

TOL = 1e-6          # 0.01 bp; the sheet displays 0.1 %
BPS = br.PIT_REPORT_TX_COST_BPS


# ---------------------------------------------------------------- the defect, by hand

def test_a_pool_fund_without_a_forward_nav_keeps_its_weight_in_cash_like_a_held_fund():
    t = tpb.MONTHS[50]
    sc = tpb._scores_one_date(t, {"Defensiva": [("A", 0.9, True), ("B", 0.5, True)], "Equilibrada": [("C", 0.7, True)]})
    R = pd.DataFrame({"A": [0.10], "B": [np.nan], "C": [0.05]}, index=pd.DatetimeIndex([t]))
    cash = pd.Series([0.01], index=R.index)
    got = pb.pool_benchmark(sc, R, cash, tpb._hist(t), pd.DatetimeIndex([t]))[t]
    # Defensiva 0.2: half in A, half (B, no forward NAV) in cash; Equilibrada 0.5 in C; Dinamica 0.3 empty -> cash
    assert got == pytest.approx(0.2 * (0.5 * 0.10 + 0.5 * 0.01) + 0.5 * 0.05 + 0.3 * 0.01, abs=1e-6)
    assert abs(got - (0.2 * 0.10 + 0.5 * 0.05 + 0.3 * 0.01)) > 1e-3          # the old rule (re-average over A alone) is gone
    W = pb.pool_weights(sc, tpb._hist(t), pd.DatetimeIndex([t]))
    assert got == pytest.approx(pb.portfolio_returns(W, R, cash)[0][t], abs=0)  # the portfolio's own return layer


# ---------------------------------------------------------------- one definition each

def test_the_pool_weights_have_one_definition():
    assert pit_benchmarks.pool_weights is pb.pool_weights and pit_benchmarks._sub_weights is pb._sub_weights
    t = tpb.MONTHS[50]
    sc = tpb._scores_one_date(t, {"Defensiva": [("A", 0.9, True), ("B", 0.5, True), ("X", 0.1, False)], "Dinamica": [("D", 0.4, True)]})
    at = pd.DatetimeIndex([t, tpb.MONTHS[51]])
    W, cash = pit_baselines.pool_weights(sc, tpb._hist(t), at)
    pd.testing.assert_frame_equal(W, pb.pool_weights(sc, tpb._hist(t), at))
    assert cash[t] == pytest.approx(0.5) and np.isnan(cash[at[1]])           # Equilibrada empty -> unallocated; no scores -> empty


def test_the_chained_cost_has_one_formula():
    src = _ROOT / "proyecto3" / "src"
    hits = [(p.name, n) for p in src.glob("*.py") for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
            if re.search(r"/\s*1e4\s*\*\s*turnover", line)]
    assert [h[0] for h in hits] == ["pit_backtest.py"], hits
    g, to = pd.Series([0.01, -0.02, 0.03]), pd.Series([0.4, 0.0, 1.0])
    exp = g - BPS / 1e4 * to
    for got in (pb.net_of_turnover(g, to, BPS), pit_cost_check.net_series(g, to, BPS)):
        pd.testing.assert_series_equal(got, exp)


@pytest.mark.parametrize("seed", [0, 1, 2])
def test_the_table_sharpe_and_the_verdict_sharpe_are_one_function(seed):
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2005-01-31", periods=120, freq=pd.offsets.MonthEnd())
    r, c = pd.Series(rng.normal(0.004, 0.012, 120), index=idx), pd.Series(rng.normal(0.001, 0.0005, 120), index=idx)
    assert pb.series_stats(r, c)["sharpe"] == sharpe_ratio((r - c).to_numpy())
    flat = pd.Series(0.002, index=idx)
    assert np.isnan(pb.series_stats(flat, flat * 0)["sharpe"]) and np.isnan(sharpe_ratio(flat.to_numpy()))
    assert np.isnan(pb.series_stats(r.iloc[:2])["sharpe"])                    # two months carry no Sharpe in either


def test_the_pool_parity_gate_refuses_two_pool_definitions():
    idx = pd.date_range("2010-01-31", periods=3, freq=pd.offsets.MonthEnd())
    table = pd.DataFrame({"bench_12m": [0.05, 0.04, np.nan]}, index=idx)
    br.check_pool_parity(table, {"free_12m": pd.Series([0.05, 0.04, np.nan], index=idx)})
    with pytest.raises(br.BacktestGateError, match=r"\[GATE:BT_SAMPLE_PARITY\].*bp"):
        br.check_pool_parity(table, {"free_12m": pd.Series([0.05, 0.0402, np.nan], index=idx)})
    with pytest.raises(br.BacktestGateError, match=r"\[GATE:BT_SAMPLE_PARITY\]"):
        br.check_pool_parity(table, {"free_12m": pd.Series([0.05, np.nan, np.nan], index=idx)})


# ---------------------------------------------------------------- end to end: engine -> report -> sheet -> manifest

START = "2013-01-31"
DIES_AT = 100          # an eligible fund stops reporting: its forward NAV disappears inside open windows


class _Unlagged:
    """What _run_backtest reads from the unlagged classifier: the macro frame (objective cut-off) and the annual objective."""

    def __init__(self, conn=None):
        idx = tpb.MONTHS
        self._macro = pd.DataFrame({"ipc_yoy_es": 0.02, "ipc_yoy_eu": 0.02, "m3_yoy": np.linspace(0.01, 0.06, len(idx))}, index=idx)

    def absolute_target_annual(self):
        return (self._macro["ipc_yoy_es"] + self._macro["m3_yoy"]).rename(None)


@pytest.fixture(scope="module")
def e2e(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    tmp = tmp_path_factory.mktemp("case1")
    nav, attrs, regime_hist = tpb._world()
    nav.iloc[DIES_AT:, nav.columns.get_loc("MX1")] = np.nan
    bt = tpb._patched_backtester(mp, nav, attrs, regime_hist, {})
    bt._clf = tpb._FakeClfTarget(regime_hist, pd.Series(np.linspace(0.03, 0.08, len(tpb.MONTHS)), index=tpb.MONTHS))
    run_pit = bt.run_pit
    bt.run_pit = lambda **kw: run_pit(cache_dir=tmp / "cache", **kw)        # never the project's PIT cache
    mp.setattr(mr.Backtester, "for_pit", classmethod(lambda cls, conn, score_version="v1": bt))
    mp.setattr(br, "PIT_REPORT_START", START)
    mp.setattr(mr, "RegimeClassifier", _Unlagged)
    mp.setattr(mr, "_scenario_weights", lambda conn, sid: {})
    res = mr._run_backtest(None, "sid")
    mp.setattr(mr, "_run_backtest", lambda conn, sid, v="v1": res)
    ws = openpyxl.Workbook().active
    mr._build_backtesting(ws, None, "sid")
    mr._save_backtest_evidence(tmp / "informe_x.xlsx", res, "sid")
    manifest = json.loads((tmp / "informe_x_backtest_manifest.json").read_text(encoding="utf-8"))
    csv = pd.read_csv(tmp / "informe_x_backtest.csv", index_col=0, parse_dates=True)
    yield {"res": res, "ws": ws, "manifest": manifest, "csv": csv, "bt": bt, "nav": nav, "hist": regime_hist}
    mp.undo()


def _rows(ws):
    return [[c.value for c in r] for r in ws.iter_rows()]


def test_e2e_the_dying_fund_exercises_the_old_divergence(e2e):
    """The synthetic case is the real one: on evaluated windows a pool fund (MX1, which dies) is held without a forward NAV."""
    bt, hist = e2e["bt"], e2e["hist"]
    t = e2e["res"]["table"]
    run, ctx = bt.last_pit_run, bt.last_pit_context
    R = pb.forward_returns(ctx["inputs"].nav, t.index, 12, ctx["max_stale_days"])
    W = pb.pool_weights(run.scores, hist, t.index)
    has_hole = (W.notna() & R.reindex(columns=W.columns).isna()).any(axis=1) & t["bench_12m"].notna()
    assert has_hole.any(), "the fixture must hold a pool fund without a forward NAV"
    assert W.loc[has_hole, "MX1"].notna().any()


def test_e2e_free_and_costed_pool_differ_by_the_cost_alone(e2e):
    bt, hist = e2e["bt"], e2e["hist"]
    t = e2e["res"]["table"]
    run, ctx = bt.last_pit_run, bt.last_pit_context
    R = pb.forward_returns(ctx["inputs"].nav, t.index, 12, ctx["max_stale_days"])
    W = pb.pool_weights(run.scores, hist, t.index).reindex(columns=R.columns)
    w, r = np.nan_to_num(W.to_numpy(float)), R.to_numpy(float)
    ok = np.isfinite(r)
    covered, weighted = (w * ok).sum(1), (w * np.where(ok, r, 0)).sum(1)
    cost = pd.Series(BPS / 1e4 * (covered + weighted), index=t.index)          # entry cost once per window, on the invested sleeve
    both = t["bench_12m"].notna()
    gap = (t["bench_12m"] - t["pool_costed_12m"] - cost)[both]
    assert both.sum() > 24 and gap.abs().max() <= 2e-6                        # two 6-decimal roundings


def test_e2e_chained_series_are_net_of_their_own_turnover_by_one_formula(e2e):
    t = e2e["res"]["table"]
    chain = t["net_turnover_1m"].dropna()
    assert (t.loc[chain.index, "gross_1m"] - BPS / 1e4 * t.loc[chain.index, "turnover"] - chain).abs().max() <= 1e-12


def _independent_stats(r: pd.Series, cash: pd.Series) -> dict:
    a = r.to_numpy(float)
    ex = a - cash.reindex(r.index).fillna(0).to_numpy(float)
    cum = np.cumprod(1 + a)
    return {"ann_return": cum[-1] ** (12 / len(a)) - 1, "ann_vol": a.std(ddof=1) * np.sqrt(12),
            "sharpe": ex.mean() / ex.std(ddof=1) * np.sqrt(12), "max_drawdown": (cum / np.maximum.accumulate(cum) - 1).min(), "n_months": len(a)}


def test_e2e_every_figure_of_the_sheet_and_manifest_equals_the_engine_table(e2e):
    res, ws, manifest, csv = e2e["res"], e2e["ws"], e2e["manifest"], e2e["csv"]
    t = res["table"]
    rows = _rows(ws)
    # the saved month table is the engine's table
    pd.testing.assert_frame_equal(csv[t.columns.drop("regime")], t[t.columns.drop("regime")], check_freq=False, check_dtype=False, atol=1e-12)

    # (1) the 12-month window table, every regime row and GLOBAL, from the month table alone
    data_end = pb.last_complete_month_end(e2e["bt"].last_pit_context["inputs"].nav.index.max())
    ends = pd.DatetimeIndex([d + pd.offsets.MonthEnd(12) for d in t.index])
    base = t[np.asarray(ends <= data_end)]
    header = next(i for i, r in enumerate(rows) if r[0] == "Regimen (al inicio de la ventana)")
    sheet = {r[0]: r for r in rows[header + 1:] if r[0] in set(base["regime"]) | {"GLOBAL"}}
    assert set(sheet) == set(base["regime"]) | {"GLOBAL"}
    for label, row in sheet.items():
        sub = base if label == "GLOBAL" else base[base["regime"] == label]
        exp = {"n": len(sub), "ret": sub["ret_12m"].mean(), "pool_free": sub["bench_12m"].mean(), "pool_costed": sub["pool_costed_12m"].mean(),
               "excess_pool": (sub["ret_12m"] - sub["pool_costed_12m"]).mean(), "known_target": sub["target_12m"].mean(),
               "known_excess": (sub["ret_12m"] - sub["target_12m"]).mean()}   # E-08: one unit, fractions
        cols = {k: c for c, (k, _f, _x) in enumerate(mr._BT_COLUMNS, 1)}
        assert row[cols["n"]] == exp["n"]
        for key in ("ret", "pool_free", "pool_costed", "excess_pool", "known_target", "known_excess"):
            assert abs(row[cols[key]] - exp[key]) <= TOL, (label, key)
        real = sub.dropna(subset=["realised_12m"])
        if len(real):
            assert abs(row[cols["real_target"]] - real["realised_12m"].mean()) <= TOL

    # (2) the chained 1-month table and the verdict line
    chain_hdr = next(i for i, r in enumerate(rows) if r[0] == "Serie")
    cash = t["cash_ret_1m"]
    port = t["net_turnover_1m"].dropna()
    for i, (name, series) in enumerate((("Cartera", port), ("Pool con costes", t["pool_net_1m"].reindex(port.index))), 1):
        row = rows[chain_hdr + i]
        exp = _independent_stats(series, cash)
        assert row[0] == name and row[5] == exp["n_months"]
        for c, key in ((1, "ann_return"), (2, "ann_vol"), (3, "sharpe"), (4, "max_drawdown")):
            assert abs(row[c] - exp[key]) <= TOL, (name, key)
    verdict = next(str(r[0]) for r in rows if r[0] and "Sharpe" in str(r[0]) and " vs " in str(r[0]))
    a, b = (float(x) for x in re.search(r"Sharpe (-?\d+\.\d+) vs (-?\d+\.\d+)", verdict).groups())
    assert a == round(rows[chain_hdr + 1][3], 2) and b == round(rows[chain_hdr + 2][3], 2)

    # (3) the manifest speaks about the same months
    cov = manifest["coverage"]
    assert cov["evaluated"] == len(base) and cov["months"] == len(t) and cov["data_end"].startswith(str(data_end.date()))
    assert manifest["tx_cost_bps"] == BPS and manifest["start"] == START


# ---------------------------------------------------------------- one flat-series floor for every Sharpe (Case 1 leftovers)

def test_every_sharpe_uses_the_one_flat_series_floor():
    from proyecto3.src import backtest_inference as bi, pit_oos
    assert bi.FLAT_SD_FLOOR == 1e-10
    idx = pd.date_range("2010-01-31", periods=36, freq=pd.offsets.MonthEnd())
    almost_flat = pd.Series(0.002 + 5e-11 * np.sin(np.arange(36)), index=idx)        # sd ~ 3.5e-11: float noise, not volatility
    assert np.isnan(bi.sharpe_ratio(almost_flat.to_numpy()))
    assert np.isnan(pit_benchmarks._stat_rows("sharpe", almost_flat.to_numpy(), np.zeros(36), None)[0])
    assert np.isnan(bi.probabilistic_sharpe_ratio(almost_flat.to_numpy()))
    rng = np.random.default_rng(3)
    live = pd.Series(rng.normal(0.003, 0.01, 36), index=idx)
    diag = pit_oos.selection_diagnostics({"flat": almost_flat, "live": live}, "live", live)
    assert diag["n_trials"] == 1                                                      # the flat candidate is not a trial
    src = _ROOT / "proyecto3" / "src"
    literal = re.compile(r"(\bsd\b|std\([^)]*\))\s*(>|<=|>=|<)\s*1e-1\d")
    hits = [(p.name, n) for p in (src / "backtest_inference.py", src / "pit_benchmarks.py", src / "pit_oos.py", src / "pit_backtest.py")
            for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1) if literal.search(line)]
    assert hits == [], hits
