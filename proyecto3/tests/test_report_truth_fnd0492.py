# -*- coding: utf-8 -*-
"""FND-0492 Phase 1a report-truth fixes: fee scales (G2), SRRI cover figure (A4), calendar macro sheet (E-03), flat trend (E-05),
as-of footer and carried-forward marks (E-04), one unit in 3_Backtesting (E-08). Pure, no DB (R-7)."""
import numpy as np
import pandas as pd
import pytest

from shared import fee_scales as fs
from proyecto3.src import monthly_report as mr


# ---------------- G2: one scale for the fee columns ----------------
@pytest.mark.parametrize("value, column, expected", [
    (0.0075, "Ongoing_Charge_Recurrent", 0.0075),     # ratio stays a ratio
    (2.0, "entry_applied_pct", 0.02),                 # DB's applied entry fee is stored in PERCENT
    (0.01, "Exit_Fee_Pct", 0.01),
    (0, "exit_fee_pct", 0.0),                         # zero is a value
    (None, "exit_fee_pct", None),
    (float("nan"), "ongoing_charge_recurrent", None),
    ("x", "ongoing_charge_recurrent", None),
    (12.0, "entry_applied_pct", None),                # 12 % entry fee: out of range, N/D, never clipped
    (0.5, "ongoing_charge_recurrent", None),          # a percent stored in a ratio column (0.5 = 50 %): out of range
    (-0.001, "exit_fee_pct", None),
])
def test_fee_scales_bring_every_column_to_a_ratio(value, column, expected):
    got = fs.to_ratio(value, column)
    assert got == (pytest.approx(expected) if expected is not None else None)


def test_an_unknown_fee_column_is_refused_rather_than_guessed():
    with pytest.raises(KeyError):
        fs.to_ratio(1.0, "management_fee_pct")


# ---------------- A4: SRRI on the cover ----------------
def test_srri_kpi_weights_only_funds_with_both_values_and_counts_the_gaps():
    rows = [(0.5, 3, 4.0), (0.3, 2, 4.0), (0.2, 4, None), (0.0, None, 3.0)]
    k = mr.srri_kpi_from_rows(rows)
    assert k["funds"] == 4 and k["with_both"] == 2
    assert k["kiid"] == pytest.approx((0.5 * 3 + 0.3 * 2) / 0.8)
    assert k["realised"] == pytest.approx(4.0)
    assert (k["d1"], k["d2"], k["above"]) == (2, 1, 2)
    assert "|dif| >= 2: 1" in mr._srri_kpi_text(k)


def test_srri_kpi_without_any_pair_is_N_D_not_zero():
    k = mr.srri_kpi_from_rows([(0.5, None, 4.0)])
    assert k["kiid"] is None and mr._srri_kpi_text(k).startswith("N/D")


# ---------------- E-03: calendar months, averages never span a gap ----------------
def test_macro_calendar_shows_a_gap_month_and_never_averages_across_it():
    dates = pd.date_range("2024-01-01", periods=12, freq="MS")
    df = pd.DataFrame({"date": dates, "plot": np.arange(12, dtype=float)}).drop(index=5)
    out = mr.macro_calendar(df, months=36)
    assert len(out) == 12                                       # the missing month is a row
    gap = out.iloc[5]
    assert np.isnan(gap["plot"]) and np.isnan(gap["mm3"])
    assert np.isnan(out.iloc[7]["mm3"]) and out.iloc[8]["mm3"] == pytest.approx(7.0)   # 6,7,8 complete again
    assert np.isnan(out.iloc[10]["mm6"]) and out.iloc[11]["mm6"] == pytest.approx(8.5)


def test_macro_calendar_cuts_after_the_averages():
    dates = pd.date_range("2020-01-01", periods=48, freq="MS")
    out = mr.macro_calendar(pd.DataFrame({"date": dates, "plot": np.arange(48, dtype=float)}), months=36)
    assert len(out) == 36 and not np.isnan(out.iloc[0]["mm6"])  # the first row shown has its average


# ---------------- E-05: flat trend ----------------
@pytest.mark.parametrize("val, mm3, mm6, state", [
    (1.0, 2.0, 1.0, "SUB"), (1.0, 1.0, 2.0, "BAJ"), (1.0, 1.23, 1.23, "PLANO"), (None, 1.0, 2.0, "SIN DATO"), (1.0, None, 2.0, "N/D")])
def test_trend_state(val, mm3, mm6, state):
    assert mr.trend_state(val, mm3, mm6) == state


# ---------------- E-04: carried-forward marks and as-of footer ----------------
def test_imputed_and_as_of_read_the_raw_frame():
    idx = pd.date_range("2026-07-31", periods=4, freq="ME")
    raw = pd.DataFrame({"cli_eu": [99.0, 99.5, np.nan, np.nan], "rate_deposit": [2.0, 2.0, 2.0, 2.0]}, index=idx)
    assert mr._is_imputed(raw, idx[3], "cli_eu") and not mr._is_imputed(raw, idx[3], "rate_deposit")
    assert not mr._is_imputed(raw, idx[3], "no_such_column")
    assert mr.macro_as_of(raw, (("cli_eu", "CLI DE"), ("rate_deposit", "Tipo dep"), ("m3_yoy", "M3"))) == [
        ("CLI DE", "2026-08"), ("Tipo dep", "2026-10"), ("M3", "N/D")]


# ---------------- E-08: one unit in 3_Backtesting ----------------
def test_backtesting_columns_share_one_unit():
    assert all(factor == 1 for _key, _fmt, factor in mr._BT_COLUMNS)
    assert len(mr._BT_HEADERS) == len(set(mr._BT_HEADERS))       # no two columns with the same header
    assert all("(pp)" in h for h in mr._BT_HEADERS if h.startswith("Exceso"))


# ---------------- warning block (proyecto3/src/report_warnings.py) ----------------
from proyecto3.src import report_warnings as rw


def _series(base, n=40, scale=1.0):
    return {f"{2023 + (i // 12)}-{(i % 12) + 1:02d}": base[i % len(base)] * scale for i in range(n)}


def test_suspects_cross_managers_where_the_gate_rule_does_not():
    rets = [0.03, -0.02, 0.025, -0.015, 0.01, -0.03, 0.02, 0.015]
    returns = {"eur": {"A": _series(rets), "B": _series(rets, scale=1.0005), "C": _series(list(reversed(rets)))}}
    holdings = [{"isin": "A", "family": "F1", "manager": "House X"}, {"isin": "B", "family": "F2", "manager": "House Y"},
                {"isin": "C", "family": "F3", "manager": "House Z"}]
    kw = dict(min_corr=0.99, max_mad=0.002, min_months=24, min_vol=0.0)
    assert rw._dup.duplicate_pairs(holdings, returns, **kw) == []          # the gate's rule needs one manager
    got = rw.same_underlying_suspects(holdings, returns, **kw)
    assert [(a, b) for a, b, _ in got] == [("A", "B")] and "cualquier gestora" in got[0][2]


def test_us_shares_and_lines():
    us = rw.us_shares([(0.1, "Renta Variable", "North America", "Indexado"), (0.05, "Renta Variable", "North America", "Activo"),
                       (0.2, "Mixtos", "Global", "Activo")])
    assert us["us_index"] == pytest.approx(0.1) and us["us_equity"] == pytest.approx(0.15)
    lines = rw.warning_lines({"suspects": [("A", "B", "x")], "breaches": {"AMUNDI": ["I1", "I2", "I3"]}, "cap": 2,
                              "unmapped": ["DWS INVESTMENT S.A."], "us": us, "error": None})
    assert any("A / B" in l for l in lines) and any("AMUNDI x3" in l for l in lines)
    assert any("DWS INVESTMENT" in l for l in lines) and lines[-1].startswith("Peso Norteamerica")
    clean = rw.warning_lines({"suspects": [], "breaches": {}, "cap": 2, "unmapped": [], "us": us, "error": None})
    assert clean[0].startswith("Sin pares")


def test_an_unreadable_block_is_printed_not_raised():
    class _Bad:
        def execute(self, *a, **k):
            raise RuntimeError("boom")
    w = rw.collect(_Bad(), "sid")                                           # no rollback method: still no exception
    assert rw.warning_lines(w) == ["AVISOS NO CALCULABLES: RuntimeError: boom"]


# ---------------- generator invariants ----------------
from openpyxl import Workbook


def _wb(isins=("A", "B"), peso_fmt="0.00%", peso_vals=(0.5, 0.5), extra_header=None):
    wb = Workbook()
    ws = wb.active
    ws.title = "1_Cartera"
    headers = ["Sub-cartera", "ISIN", "Peso %", "Score (v1, régimen del escenario)"] + ([extra_header] if extra_header else [])
    for c, h in enumerate(headers, 1):
        ws.cell(2, c, h)
    for r, (isin, w) in enumerate(zip(isins, peso_vals), 3):
        ws.cell(r, 1, "Defensiva")
        ws.cell(r, 2, isin)
        ws.cell(r, 3, w).number_format = peso_fmt
        ws.cell(r, 4, 0.7)
    ws.cell(r + 2, 1, "LEYENDA DE COLUMNAS")
    return wb


def test_invariants_pass_on_a_clean_workbook():
    mr.check_invariants(_wb(), {"A": 0.5, "B": 0.5}, 0.0)


@pytest.mark.parametrize("wb, weights, cash, needle", [
    (_wb(isins=("A", "A")), {"A": 0.5, "B": 0.5}, 0.0, "ISIN repetido"),
    (_wb(), {"A": 0.5, "B": 0.4}, 0.0, "cobertura"),
    (_wb(), {"A": 0.5, "B": 0.5, "C": 0.0}, 0.0, "ISIN en la hoja"),
    (_wb(peso_fmt="General", peso_vals=(50.0, 50.0)), {"A": 0.5, "B": 0.5}, 0.0, "cabecera %"),
    (_wb(extra_header="Columna nueva"), {"A": 0.5, "B": 0.5}, 0.0, "sin leyenda"),
])
def test_invariants_refuse(wb, weights, cash, needle):
    with pytest.raises(mr.ReportInvariantError, match=r"\[GATE:REPORT_INVARIANT\].*" + needle):
        mr.check_invariants(wb, weights, cash)


def test_invariants_refuse_two_formats_in_one_backtesting_column():
    wb = _wb()
    ws3 = wb.create_sheet("3_Backtesting")
    for c, h in enumerate(mr._BT_HEADERS, 1):
        ws3.cell(5, c, h)
    ws3.cell(6, 1, "GLOBAL"); ws3.cell(6, 4, 0.03).number_format = "0.0%"
    ws3.cell(7, 1, "Expansion"); ws3.cell(7, 4, 3.0).number_format = "General"
    with pytest.raises(mr.ReportInvariantError, match="varios formatos"):
        mr.check_invariants(wb, {"A": 0.5, "B": 0.5}, 0.0)
