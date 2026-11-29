# proyecto3/tests/test_backtest_report.py
# -*- coding: utf-8 -*-
"""3_Backtesting of the monthly report (FND-0469): the figures, one failing case per gate, the wiring to the point-in-time engine and the guard against the
legacy look-ahead engine coming back. R-7: no DB, no pipeline imports."""
import ast
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

openpyxl = pytest.importorskip("openpyxl")
from proyecto3.src import backtest_report as br  # noqa: E402
from proyecto3.src import monthly_report as mr  # noqa: E402
from proyecto3.src.backtest_inference import effective_sample_size  # noqa: E402

N, TAIL = 72, 12
AT = pd.date_range("2015-01-31", periods=N, freq=pd.offsets.MonthEnd())
DATA_END = AT[-1]                                              # the last 12 starts have no complete window
CPI_END = AT[-1]


def _table(regimes=("Expansion", "Contraccion", "Shock_Energetico")) -> pd.DataFrame:
    rng = np.random.default_rng(7)
    labels = [regimes[(i // 8) % len(regimes)] for i in range(N)]
    t = pd.DataFrame({"regime": labels, "n_funds": 30, "cash_ret_1m": 0.001, "ret_1m": rng.normal(0.004, 0.01, N), "bench_1m": rng.normal(0.003, 0.01, N),
                      "net_turnover_1m": rng.normal(0.004, 0.01, N), "ret_12m": rng.normal(0.05, 0.04, N), "bench_12m": rng.normal(0.04, 0.04, N),
                      "cov_12m": 1.0, "target_12m": np.linspace(0.02, 0.09, N)}, index=AT)
    t.loc[AT[-TAIL:], ["ret_12m", "bench_12m", "cov_12m"]] = np.nan
    t.loc[AT[-1], ["ret_1m", "bench_1m", "net_turnover_1m"]] = np.nan
    return t


def _pool(t) -> pd.Series:
    return t["bench_12m"] - 0.0025


def _realised(last=CPI_END) -> pd.Series:
    ends = pd.date_range(AT[0], periods=N + 12, freq=pd.offsets.MonthEnd())
    return br.realised_objective(pd.Series(np.linspace(0.01, 0.10, len(ends)), index=ends), AT, last)


def _summary(t=None, pool=None, realised=None, data_end=DATA_END, cpi_end=CPI_END):
    t = _table() if t is None else t
    return br.build_summary(t, _pool(t) if pool is None else pool, _realised(cpi_end) if realised is None else realised, data_end, cpi_end)


def _gate(code):
    return pytest.raises(br.BacktestGateError, match=rf"\[GATE:{code}\]")


# ---------------- figures ----------------
def test_global_row_counts_exactly_the_months_behind_its_means_and_the_tail_is_only_excluded():
    t = _table()
    s = _summary(t)
    glob, per = s.rows[-1], s.rows[:-1]
    assert glob["regime"] == "GLOBAL" and glob["n"] == N - TAIL == sum(r["n"] for r in per)
    assert s.coverage["excluded_tail"] == TAIL and s.coverage["evaluated"] == N - TAIL
    assert glob["ret"] == pytest.approx(t["ret_12m"].dropna().mean())
    assert glob["known_excess"] == pytest.approx((t["ret_12m"] - t["target_12m"]).dropna().mean())
    assert glob["real_excess"] == pytest.approx((t["ret_12m"] - _realised()).dropna().mean())
    assert {r["regime"] for r in per} == set(t["regime"]) and len({round(r["ret"], 8) for r in per}) > 1


def test_a_regime_present_only_in_the_truncated_tail_is_listed_with_zero_windows_not_aborted():
    t = _table()
    t.loc[AT[-TAIL:], "regime"] = "Estanflacion"
    row = next(r for r in _summary(t).rows if r["regime"] == "Estanflacion")
    assert row["n"] == 0 and row["n_nonoverlap"] == 0 and "ret" not in row


def test_the_realised_objective_may_end_earlier_than_the_returns_without_trimming_them():
    cpi_end = AT[-2]
    s = _summary(cpi_end=cpi_end)
    assert s.rows[-1]["n"] == N - TAIL and s.rows[-1]["n_realised"] == N - TAIL - 1


def test_realised_objective_is_read_twelve_months_ahead_by_date_and_never_forward_filled():
    idx = pd.date_range("2020-01-31", periods=30, freq=pd.offsets.MonthEnd())
    annual = pd.Series(np.arange(30, dtype=float), index=idx).drop(idx[14])        # a hole stays a hole
    out = br.realised_objective(annual, idx[:20], last_real=idx[24])
    assert out.iloc[0] == 12.0 and out.iloc[1] == 13.0
    assert np.isnan(out.iloc[2])                                                   # t+12 is the missing month
    assert out.iloc[12] == 24.0 and out.iloc[13:].isna().all()                     # past the last real month


def test_non_overlapping_windows_are_picked_by_date_not_by_row():
    gapped = [pd.Timestamp("2010-01-31"), pd.Timestamp("2010-02-28"), pd.Timestamp("2010-12-31"), pd.Timestamp("2011-01-31"), pd.Timestamp("2015-06-30")]
    assert br.non_overlapping_count(gapped) == 3                                   # 2010-01, 2011-01, 2015-06
    assert br.non_overlapping_count(AT[:24]) == 2 and br.non_overlapping_count([]) == 0


def test_effective_sample_size_covers_the_overlap_and_keeps_its_default():
    rng = np.random.default_rng(3)
    monthly = rng.normal(0, 1, 400)
    rolling = pd.Series(monthly).rolling(12).sum().dropna().to_numpy()
    assert effective_sample_size(rolling, overlap=12) < effective_sample_size(rolling)
    assert effective_sample_size(monthly, overlap=1) == effective_sample_size(monthly)
    assert effective_sample_size(rolling, max_lag=3, overlap=12) == effective_sample_size(rolling, max_lag=3)


# ---------------- gates ----------------
def test_survivorship_counts_the_funds_that_stop_reporting():
    nav = pd.DataFrame({"A": 1.0, "B": 1.0, "C": np.nan}, index=AT)
    nav.loc[AT[20]:, "B"] = np.nan
    nav.loc[AT[0], "C"] = 1.0
    assert br.survivorship(nav, DATA_END, 60) == {"funds": 3, "ended": 2}


def test_gate_pit_engine_rejects_the_legacy_table():
    legacy = _table().drop(columns=["target_12m", "net_turnover_1m", "cash_ret_1m"])
    with _gate("BT_PIT_ENGINE"):
        br.build_summary(legacy, legacy["bench_12m"], _realised(), DATA_END, CPI_END)


def test_gate_coverage_rejects_the_observed_collapse_to_one_regime():
    """informe 20261128: only Shock_Energetico had a result, the other regimes were NaN and silently skipped."""
    t = _table()
    t.loc[t["regime"] != "Shock_Energetico", ["ret_12m", "bench_12m"]] = np.nan
    with _gate("BT_REGIME_COVERAGE"):
        _summary(t)


def test_gate_coverage_rejects_an_empty_portfolio_and_a_hole_in_the_monthly_chain():
    t = _table()
    t.loc[AT[5], "n_funds"] = 0
    with _gate("BT_REGIME_COVERAGE"):
        _summary(t)
    t = _table()
    t.loc[AT[5], "net_turnover_1m"] = np.nan
    with _gate("BT_REGIME_COVERAGE"):
        _summary(t)


def test_gate_parity_rejects_a_column_measured_on_fewer_months():
    t = _table()
    pool = _pool(t)
    pool.loc[AT[3]] = np.nan
    with _gate("BT_SAMPLE_PARITY"):
        _summary(t, pool=pool)


def test_gate_target_rejects_todays_value_broadcast_over_history_and_a_missing_one():
    t = _table()
    t["target_12m"] = 0.0804
    with _gate("BT_TARGET"):
        _summary(t)
    with _gate("BT_TARGET"):
        _summary(realised=pd.Series(0.0804, index=AT))
    t = _table()
    t.loc[AT[2], "target_12m"] = np.nan
    with _gate("BT_TARGET"):
        _summary(t)


def test_chain_statistics_need_the_pool_on_every_month_and_the_verdict_follows_the_interval():
    t = _table()
    with _gate("BT_SAMPLE_PARITY"):
        br.chain_statistics(t, t["bench_1m"].iloc[:-5], 0.15)
    chain = br.chain_statistics(t, t["bench_1m"], 0.15)
    assert chain["portfolio"]["n_months"] == N - 1 == chain["pool"]["n_months"]
    s = _summary(t)
    for low, high, expected in ((0.1, 0.4, "SUPERA"), (-0.4, -0.1, "POR DEBAJO"), (-0.2, 0.2, "SIN DIFERENCIA")):
        chain["sharpe_diff"].update(ci_low=low, ci_high=high)
        assert expected in br.verdict(s, chain)[0]


# ---------------- report wiring ----------------
class _Stub:
    calls: dict = {}

    def run_pit(self, **kwargs):
        _Stub.calls = kwargs
        return pd.DataFrame()


def test_the_report_calls_the_point_in_time_engine_with_costs_and_cache(monkeypatch):
    seen = {}
    monkeypatch.setattr(mr.Backtester, "for_pit", classmethod(lambda cls, conn, score_version="v1": seen.setdefault("v", score_version) and _Stub()))
    with _gate("BT_PIT_ENGINE"):                                                    # an empty result is never written as an empty sheet
        mr._run_backtest(None, "sid", "v1")
    assert _Stub.calls == {"start_date": br.PIT_REPORT_START, "use_cache": True, "tx_cost_bps": br.PIT_REPORT_TX_COST_BPS}
    assert br.PIT_REPORT_TX_COST_BPS > 0 and seen["v"] == "v1"


def _result():
    t = _table()
    summary = _summary(t)
    chain = br.chain_statistics(t, t["bench_1m"], 0.15)
    return {"summary": summary, "chain": chain, "verdict": br.verdict(summary, chain), "table": t, "run": {"cache_hits": {}, "timings": {}, "nav_last": "x"},
            "survivors": {"funds": 100, "ended": 2},
            "overlap": {"as_of": AT[-1], "pit_funds": 30, "scenario_funds": 30, "common": 16, "weight": 0.625}}


def test_the_sheet_prints_both_objectives_the_counts_and_the_overlap_and_saves_its_evidence(monkeypatch, tmp_path):
    res = _result()
    monkeypatch.setattr(mr, "_run_backtest", lambda conn, sid, v="v1": res)
    ws = openpyxl.Workbook().active
    assert mr._build_backtesting(ws, None, "sid") is res
    texts = [str(c.value) for row in ws.iter_rows() for c in row if c.value is not None]
    assert "IPC+M3 realizado" in texts and "IPC+M3 conocido en t" in texts
    assert any("solo 2 dejan de publicar" in x for x in texts)
    assert any("16 de sus 30 fondos" in x for x in texts) and any(x.startswith("LIMITES") for x in texts)
    glob = next(r for r in ws.iter_rows() if r[0].value == "GLOBAL")
    assert glob[1].value == N - TAIL
    mr._save_backtest_evidence(tmp_path / "informe_x.xlsx", res, "sid")
    manifest = json.loads((tmp_path / "informe_x_backtest_manifest.json").read_text(encoding="utf-8"))
    assert manifest["engine"] == "point_in_time" and manifest["coverage"]["evaluated"] == N - TAIL
    assert (tmp_path / "informe_x_backtest.csv").exists() and not list(tmp_path.glob("*.xlsx"))


# ---------------- the legacy look-ahead engine stays out of production ----------------
def _legacy_run_calls(source: str) -> list:
    """Lines where `.run()` is called on a Backtester (directly or through a name bound to one)."""
    tree = ast.parse(source)

    def is_backtester(node):
        if not isinstance(node, ast.Call):
            return False
        f = node.func
        return (isinstance(f, ast.Name) and f.id == "Backtester") or (isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id == "Backtester")

    names = {t.id for n in ast.walk(tree) if isinstance(n, ast.Assign) and is_backtester(n.value) for t in n.targets if isinstance(t, ast.Name)}
    return [n.lineno for n in ast.walk(tree)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "run"
            and (is_backtester(n.func.value) or (isinstance(n.func.value, ast.Name) and n.func.value.id in names))]


def test_no_production_module_runs_the_legacy_look_ahead_backtest():
    assert _legacy_run_calls("bt = Backtester(c)\nr = bt.run()\n") == [2]            # the scan does see the pattern it forbids
    offenders = []
    for folder in ("proyecto1", "proyecto2", "proyecto3", "shared", "scripts"):
        for path in (_ROOT / folder).rglob("*.py"):
            rel = path.relative_to(_ROOT).as_posix()
            if "/tests/" in rel or "__pycache__" in rel:
                continue
            source = path.read_text(encoding="utf-8", errors="ignore")
            if "Backtester" in source:
                offenders += [f"{rel}:{line}" for line in _legacy_run_calls(source)]
    assert not offenders, offenders
