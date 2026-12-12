# proyecto3/tests/test_report_consistency_case3.py
# -*- coding: utf-8 -*-
"""Case 3 (2026-11-29, FND-0471): the indicators of the monthly report are computed once and only rendered by the sheets.

  * ONE objective: the cover, 1_Cartera and the end of 3_Backtesting's realised objective are the same value at the same month, even when
    IPC ES, IPC EU and M3 are published on different dates (the old SQL of the report took each input at its own last row);
  * period-by-period targets in 3_Backtesting (each window against its own objective, never today's);
  * point-in-time cut-off: a NAV row labelled with a month-end not reached yet is not a month close;
  * year-on-year by DATE (R-9) in the classifier and in 5_Macro_Indicadores;
  * ONE rule for a missing value: N/D everywhere, zero is a value, NaN is never written as a number.
R-7: no DB, no pipeline imports."""
import ast
import sys
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

openpyxl = pytest.importorskip("openpyxl")
from proyecto3.src import backtest_report as br  # noqa: E402
from proyecto3.src import monthly_report as mr  # noqa: E402
from proyecto3.src import pit_backtest as pb  # noqa: E402
from shared import objective as so  # noqa: E402

ME = pd.offsets.MonthEnd()


def _macro(es_end="2026-11-30", eu_end="2026-10-31", m3_end="2026-09-30") -> pd.DataFrame:
    """A classifier-like macro frame whose three objective inputs end on different months (staggered publication)."""
    idx = pd.date_range("2024-01-31", "2026-11-30", freq=ME)
    n = len(idx)
    m = pd.DataFrame({"ipc_yoy_es": np.linspace(0.02, 0.05, n), "ipc_yoy_eu": np.linspace(0.01, 0.04, n),
                      "m3_yoy": np.linspace(2.0, 4.0, n)}, index=idx)
    m.loc[m.index > pd.Timestamp(es_end), "ipc_yoy_es"] = np.nan
    m.loc[m.index > pd.Timestamp(eu_end), "ipc_yoy_eu"] = np.nan
    m.loc[m.index > pd.Timestamp(m3_end), "m3_yoy"] = np.nan
    m["ipc_yoy_avg"] = m[["ipc_yoy_es", "ipc_yoy_eu"]].mean(axis=1)          # the classifier's mean of the available legs
    return m


class _Clf:
    """The two engine calls the report makes for the objective, on a given macro frame."""

    def __init__(self, macro):
        self._macro = macro

    def current_objective(self):
        return so.objective_snapshot(self._macro)

    def absolute_target_annual(self):
        m = self._macro.ffill()
        return so.objective_annual(m["ipc_yoy_avg"], m["m3_yoy"])


class _NoSql:
    def execute(self, *a, **k):
        raise AssertionError("the report computed the objective itself (SQL) instead of reading the engine")


# ---------------- one objective ----------------
def test_the_objective_is_read_at_the_last_month_where_all_three_inputs_are_published():
    m = _macro()
    snap = so.objective_snapshot(m)
    sep = pd.Timestamp("2026-09-30")
    assert snap["date"] == sep
    assert snap["ipc_yoy"] == pytest.approx((m.at[sep, "ipc_yoy_es"] + m.at[sep, "ipc_yoy_eu"]) / 2)   # both legs, never ES alone
    assert snap["objetivo_anual"] == pytest.approx(snap["ipc_yoy"] + m.at[sep, "m3_yoy"] / 100)
    assert snap["m3_yoy"] == pytest.approx(m.at[sep, "m3_yoy"] / 100)
    # what the old SQL of the report would have quoted: IPC at the last ES month (EU missing -> ES alone) plus M3 at ITS last row
    old = m.at[pd.Timestamp("2026-11-30"), "ipc_yoy_es"] + m["m3_yoy"].dropna().iloc[-1] / 100
    assert abs(old - snap["objetivo_anual"]) > 1e-3


def test_cover_cartera_and_the_realised_objective_of_3_backtesting_are_one_value():
    clf = _Clf(_macro())
    cover = mr._get_objetivo_ipc_m3(_NoSql(), clf)                    # no SQL: the report only reads the engine
    realised_end = br.last_common_month(clf._macro)
    at = pd.date_range("2024-01-31", "2025-09-30", freq=ME)
    realised = br.realised_objective(clf.absolute_target_annual(), at, realised_end)
    assert realised_end == cover["date"]
    assert realised.dropna().iloc[-1] == pytest.approx(cover["objetivo_anual"])        # the last realised window ends at the cover's month


def test_a_missing_input_is_N_D_on_the_cover_and_a_gate_in_3_backtesting():
    m = _macro().drop(columns="m3_yoy")
    assert all(v is None for k, v in so.objective_snapshot(m).items())
    with pytest.raises(br.BacktestGateError, match=r"\[GATE:BT_TARGET\]"):
        br.last_common_month(m)


def test_the_report_has_no_second_computation_of_the_objective():
    src = Path(mr.__file__).read_text(encoding="utf-8")
    tree = ast.parse(src)
    calls = {n.func.id if isinstance(n.func, ast.Name) else getattr(n.func, "attr", None) for n in ast.walk(tree) if isinstance(n, ast.Call)}
    assert not calls & {"objective_annual", "yoy_from_levels", "aspiration_annual", "monthly_equivalent"}
    assert "m3_yoy'  AND" not in src and "indicator = 'ipc_index' AND geography = 'ES'" not in src
    assert "pct_change(12" not in src
    clf_src = Path(sys.modules["proyecto3.src.regime_classifier"].__file__).read_text(encoding="utf-8")
    assert "pct_change(12" not in clf_src


# ---------------- period-by-period targets ----------------
def test_each_window_is_judged_against_its_own_objective_not_the_current_one():
    at = pd.date_range("2015-01-31", periods=48, freq=ME)
    target = pd.Series(np.linspace(0.01, 0.08, 48), index=at)
    t = pd.DataFrame({"regime": ["Expansion"] * 24 + ["Contraccion"] * 24, "n_funds": 30, "cash_ret_1m": 0.001, "ret_1m": 0.004, "bench_1m": 0.003,
                      "net_turnover_1m": 0.004, "ret_12m": 0.05, "bench_12m": 0.04, "cov_12m": 1.0, "target_12m": target.to_numpy()}, index=at)
    t.loc[at[-12:], ["ret_12m", "bench_12m", "cov_12m"]] = np.nan
    t.loc[at[-1], ["ret_1m", "bench_1m", "net_turnover_1m"]] = np.nan
    ends = pd.date_range(at[0], periods=60, freq=ME)
    realised = br.realised_objective(pd.Series(np.linspace(0.02, 0.09, 60), index=ends), at, ends[-1])
    s = br.build_summary(t, t["bench_12m"] - 0.0025, realised, at[-1], ends[-1])
    base = t.iloc[:-12]
    for row in s.rows[:-1]:
        sub = base[base["regime"] == row["regime"]]
        assert row["known_target"] == pytest.approx(sub["target_12m"].mean())
        assert row["known_hit"] == pytest.approx(float((sub["ret_12m"] > sub["target_12m"]).mean()))
        assert row["real_target"] == pytest.approx(realised.reindex(sub.index).mean())
    # with today's (last) target applied to every window the hit rate would be another number
    today = target.iloc[-1]
    assert s.rows[-1]["known_hit"] != pytest.approx(float((base["ret_12m"] > today).mean()))


# ---------------- point-in-time cut-off ----------------
def test_a_month_end_not_reached_yet_is_not_a_close():
    assert pb.reached_month_end("2026-11-29") == pd.Timestamp("2026-10-31")
    assert pb.reached_month_end("2026-11-30") == pd.Timestamp("2026-11-30")
    assert pb.reached_month_end("2026-12-01") == pd.Timestamp("2026-11-30")
    idx = pd.date_range("2025-01-31", "2026-11-30", freq=ME)          # 11-30 = the label of an 11-26 NAV (shared/nav_month_end.py)
    nav = pd.DataFrame({"A": np.linspace(100, 120, len(idx)), "B": np.linspace(50, 55, len(idx))}, index=idx)
    before = pb.last_complete_month_end(nav.index.max())
    cut = pb.drop_unreached_months(nav, "2026-11-29")
    assert before == pd.Timestamp("2026-11-30")                                    # the observed defect: November read as closed on 11-29
    assert pb.last_complete_month_end(cut.index.max()) == pd.Timestamp("2026-10-31")
    assert cut.equals(nav.loc[:"2026-10-31"])                                       # nothing before the cut changes
    at = pd.DatetimeIndex([pd.Timestamp("2025-11-30"), pd.Timestamp("2026-10-31")])
    assert pb.forward_returns(nav, at, 12, 45).loc[pd.Timestamp("2025-11-30")].notna().all()   # evaluated on an open month before the cut
    r12 = pb.forward_returns(cut, at, 12, 45)
    r1 = pb.forward_returns(cut, at, 1, 45)
    assert r12.isna().all().all() and r1.loc[pd.Timestamp("2026-10-31")].isna().all()
    assert pb.drop_unreached_months(nav, "2026-12-01").equals(nav)                  # a no-op once the month has ended


def test_the_engine_never_evaluates_a_window_ending_on_an_unreached_month_end():
    """Plan B3: the cut is in forward_returns itself, so a caller that loads the panel without drop_unreached_months
    (pit_oos's reload, an audit script) cannot evaluate a window on an open month."""
    idx = pd.date_range("2025-01-31", "2026-11-30", freq=ME)
    nav = pd.DataFrame({"A": np.linspace(100, 120, len(idx)), "B": np.linspace(50, 55, len(idx))}, index=idx)
    at = pd.DatetimeIndex([pd.Timestamp("2025-10-31"), pd.Timestamp("2025-11-30"), pd.Timestamp("2026-10-31")])
    on_29 = pb.forward_returns(nav, at, 12, 45, as_of="2026-11-29")              # uncut panel, November still open
    assert on_29.loc[pd.Timestamp("2025-10-31")].notna().all()                   # ends 10-31: reached, evaluated
    assert on_29.loc[pd.Timestamp("2025-11-30")].isna().all()                    # ends 11-30: not reached
    assert pb.forward_returns(nav, at, 1, 45, as_of="2026-11-29").loc[pd.Timestamp("2026-10-31")].isna().all()
    on_1 = pb.forward_returns(nav, at, 12, 45, as_of="2026-12-01")               # November closed: same as before the rule
    assert on_1.loc[pd.Timestamp("2025-11-30")].notna().all()
    assert on_1.equals(pb.forward_returns(nav, at, 12, 45, as_of="2030-01-31"))  # later dates change nothing already evaluable
    t = pd.DatetimeIndex([pd.Timestamp("2025-10-31")])
    assert pb.forward_returns(nav, t, 12, 45).equals(pb.forward_returns(nav, t, 12, 45, as_of="2026-12-05"))   # default = today


def test_the_point_in_time_run_cuts_the_nav_panel_before_anything_reads_it():
    src = Path(sys.modules["proyecto3.src.backtesting"].__file__).read_text(encoding="utf-8")
    body = src[src.index("def run_pit("):]
    assert body.index("drop_unreached_months(nav)") < body.index("last_complete_month_end(nav.index.max())")


# ---------------- year-on-year by date ----------------
def test_yoy_is_based_on_the_same_month_a_year_earlier_by_date():
    idx = pd.date_range("2020-01-31", periods=30, freq=ME)
    s = pd.Series(np.linspace(100, 130, 30), index=idx)
    full = so.yoy_by_date(s)
    assert np.allclose(full.dropna().to_numpy(), s.pct_change(12, fill_method=None).dropna().to_numpy())   # contiguous: unchanged
    gap = s.drop(idx[5])
    y = so.yoy_by_date(gap)
    assert np.isnan(y.get(idx[17]))                                                 # its base month is missing: N/D, not re-based
    assert y[idx[18]] == pytest.approx(s[idx[18]] / s[idx[6]] - 1)
    assert so.yoy_by_date(pd.Series([100.0, 0.0], index=pd.DatetimeIndex(["2020-01-31", "2021-01-31"]))).iloc[-1] == pytest.approx(-1.0)
    assert np.isnan(so.yoy_by_date(pd.Series([0.0, 5.0], index=pd.DatetimeIndex(["2020-01-31", "2021-01-31"]))).iloc[-1])


class _MacroConn:
    def __init__(self, rows):
        self.rows = rows

    def execute(self, sql, params=None):
        rows = self.rows if params == ("ipc_index", "ES") else []
        return SimpleNamespace(fetchall=lambda: rows)


def test_5_macro_yoy_skips_a_missing_month_and_has_its_moving_averages_from_the_first_row():
    dates = pd.date_range("2022-01-01", periods=60, freq="MS")
    vals = np.linspace(100, 115, 60)
    rows = [(d.date(), v) for i, (d, v) in enumerate(zip(dates, vals)) if i != 40]   # month 40 missing at the source
    ws = openpyxl.Workbook().active
    mr._build_macro_indicadores(ws, _MacroConn(list(reversed(rows))))
    data = {r[0].value: (r[1].value, r[2].value, r[3].value) for r in ws.iter_rows(min_row=5) if isinstance(r[0].value, str) and r[0].value[:2] == "20"}
    lvl = {d.strftime("%Y-%m"): v for d, v in zip(dates, vals)}
    m52 = dates[52].strftime("%Y-%m")                                               # base = month 40: missing -> a SIN DATO row
    assert data[m52] == (None, None, None)                                           # FND-0492 E-03: the calendar month is shown, empty
    tend = {r[0].value: r[4].value for r in ws.iter_rows(min_row=5) if isinstance(r[0].value, str) and r[0].value[:2] == "20"}
    assert tend[m52] == "SIN DATO"
    m54 = dates[54].strftime("%Y-%m")
    assert data[m54][0] is not None and data[m54][1] is None                         # MM3 never averages across the gap month
    m53 = dates[53].strftime("%Y-%m")
    assert data[m53][0] == pytest.approx(round((lvl[m53] / lvl[dates[41].strftime('%Y-%m')] - 1) * 100, 2))
    first = min(data)
    assert data[first][1] is not None and data[first][2] is not None                # MM3 / MM6 from history before the 36-month cut


# ---------------- one rule for a missing value ----------------
@pytest.mark.parametrize("value, na", [(None, True), (float("nan"), True), (np.float64("nan"), True), (Decimal("NaN"), True), (pd.NA, True),
                                       (0, False), (0.0, False), (Decimal("0"), False), ("x", False)])
def test_missing_means_none_or_nan_and_zero_is_a_value(value, na):
    assert mr._is_na(value) is na


def test_the_cover_prints_a_zero_as_a_value_and_dates_the_objective(monkeypatch):
    monkeypatch.setattr(mr, "_scenario_exposure", lambda conn, sid: None)
    monkeypatch.setattr(mr, "_mmf_weight", lambda conn, sid: 0.0)                     # FND-0492 E-07 / A4 lines: their own tests
    monkeypatch.setattr(mr._report_warnings, "collect", lambda conn, sid: {"error": "stub"})   # the warning block has its own tests
    monkeypatch.setattr(mr, "_srri_kpi", lambda conn, sid: mr.srri_kpi_from_rows([]))
    monkeypatch.setattr(mr, "_net_kpi", lambda conn, sid: mr.net_kpi_from_rows([], {}))      # FND-0492 G1
    monkeypatch.setattr(mr._lifecycle, "declared_cash", lambda conn, sid: 0.0)
    cur = SimpleNamespace(regime="Contraccion", ipc_yoy_avg=0.0, cli_eu=99.5, rate_deposit=0.0, oil_yoy=0.0,
                          weight_defensive=0.6, weight_balanced=0.35, weight_dynamic=0.05)
    clf = _Clf(_macro())
    clf.classify_current = lambda: cur
    clf.semaforo = lambda: SimpleNamespace(color="Verde", signals=[])
    ws = openpyxl.Workbook().active
    mr._build_portada(ws, _NoSql(), clf, "sid", True)
    cells = {ws.cell(r, 1).value: ws.cell(r, 2).value for r in range(1, ws.max_row + 1)}
    assert cells["Tipo deposito BCE"] == "0.00%" and cells["Petroleo YoY"] == "+0.0%"
    # owner decision 2026-11-29: the regime input and the objective's IPC carry different labels (two quantities, one label before)
    labels = [ws.cell(r, 1).value for r in range(1, ws.max_row + 1)]
    assert labels.count("IPC medio EU+ES (régimen)") == 1 and labels.count("IPC medio EU+ES") == 1
    assert labels.index("IPC medio EU+ES (régimen)") < labels.index("OBJETIVO MINIMO ANUAL") < labels.index("IPC medio EU+ES")
    assert cells["IPC medio EU+ES (régimen)"] == "0.0%"
    assert cells["IPC medio EU+ES"] == f"{clf.current_objective()['ipc_yoy'] * 100:.2f}%"      # E-06: 2 decimals
    assert cells["OBJETIVO MINIMO ANUAL"] == "IPC y M3 a 2026-09"
    snap = clf.current_objective()
    assert cells["Objetivo IPC+M3"].startswith(f"{snap['objetivo_anual'] * 100:.2f}% anual")
    assert cells["PESO EN FONDOS MONETARIOS"].startswith("0.0%") and cells["SRRI PONDERADO KIID / REALIZADO"].startswith("N/D")


def test_3_backtesting_never_writes_nan_and_prints_N_D(monkeypatch):
    from proyecto3.tests.test_backtest_report import _result
    res = _result()
    res["chain"]["portfolio"]["sharpe"] = float("nan")
    res["summary"].rows[0]["known_hit"] = float("nan")
    res["chain"]["dd_probability"] = float("nan")
    monkeypatch.setattr(mr, "_run_backtest", lambda conn, sid, v="v1": res)
    ws = openpyxl.Workbook().active
    mr._build_backtesting(ws, None, "sid")
    values = [c.value for row in ws.iter_rows() for c in row if c.value is not None]
    assert not any(isinstance(v, float) and v != v for v in values)
    cartera = next(r for r in ws.iter_rows() if r[0].value == "Cartera")
    assert cartera[3].value == mr.NA_TEXT
    assert any(isinstance(v, str) and "36 meses" in v and v.endswith("N/D.") for v in values)


def test_1_cartera_renders_every_missing_value_through_the_one_rule():
    src = Path(mr.__file__).read_text(encoding="utf-8")
    tree = ast.parse(src)
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_build_cartera")
    body = ast.get_source_segment(src, fn)
    assert "_is_na(val)" in body
    # no per-column placeholder any more: a literal '' or 'N/D' passed to _wc (the stale flag and the P1-quality note are values)
    offenders = [ast.get_source_segment(src, n) for n in ast.walk(fn) if isinstance(n, ast.Call) and getattr(n.func, "id", None) == "_wc"
                 and len(n.args) > 1 and isinstance(n.args[1], ast.Constant) and n.args[1].value in ("", "N/D")]
    assert not offenders, offenders


# ---------------- PIT risk metrics at t use nothing after t, to the last bit ----------------
def test_expanding_risk_metrics_at_t_are_bit_identical_when_later_rows_are_added():
    """2026-11-29: the expanding variance was centred on the mean of the WHOLE series, so a value at t moved in its last bits when later
    months arrived (live: |d| up to 5e-10, a flat fund's vol 4.9e-10 instead of 0), enough to flip ties between identical share classes."""
    from proyecto3.src.pit_metrics import expanding_risk_metrics
    idx = pd.date_range("2010-01-31", periods=120, freq=ME)
    rng = np.random.default_rng(3)
    a = 100 * np.cumprod(1 + rng.normal(0.004, 0.03, 120))
    flat = np.r_[np.full(60, 10.0), 10.0 * np.cumprod(1 + rng.normal(0.01, 0.05, 60))]      # constant NAV, then volatile
    nav = pd.DataFrame({"A": a, "A2": a.copy(), "F": flat}, index=idx)
    rate = pd.DataFrame({"date": idx, "rate": 0.01})
    full = expanding_risk_metrics(nav, None, rate)
    short = expanding_risk_metrics(nav.iloc[:84], None, rate)
    for k in ("vol_ann", "sharpe", "return_ann", "max_dd"):
        x, y = full[k].iloc[:84].to_numpy(), short[k].to_numpy()
        assert np.array_equal(x, y, equal_nan=True), k
    assert (full["vol_ann"]["F"].iloc[2:60] == 0.0).all()                                     # flat is exactly flat, not 1e-10
    assert full["sharpe"]["A"].equals(full["sharpe"]["A2"])                                    # identical classes stay tied
