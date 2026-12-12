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
    lines = rw.warning_lines({"suspects": [("A", "B", "x")], "breaches": {"AMUNDI": ["I1", "I2", "I3"]}, "cap": "tope de 2 fondos",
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


# ---------------- S3: closed 12 months (A1), span gate (N4), net estimate (G1) ----------------
from shared import report_reconciliation as rr   # noqa: E402
from shared import metric_labels as ml           # noqa: E402
from shared import config as cfg                 # noqa: E402


def _months(first, last, g=0.005):
    d = pd.date_range(first, last, freq="ME")
    return pd.DataFrame({"date": d, "nav": 100.0 * (1.0 + g) ** np.arange(len(d))})


def test_span_gate_accepts_exact_windows_and_absent_young_rows():
    mature, young = _months("2024-01-31", "2026-11-30"), _months("2026-03-31", "2026-11-30")
    truth = rr.closed_12m(mature)["value"]
    assert truth == pytest.approx(1.005 ** 12 - 1.0)
    assert rr.window_span_problems([("M", truth, mature), ("Y", None, young)]) == []


@pytest.mark.parametrize("stored_m, stored_y, fragment", [
    (None, None, "no 12M row"),                 # a mature fund without its row
    ("truth", 0.05, "no 12 closed months"),     # a young fund with a row
    ("off", None, "bp"),                        # the value does not span the exact 12 months
])
def test_span_gate_refuses(stored_m, stored_y, fragment):
    mature, young = _months("2024-01-31", "2026-11-30"), _months("2026-03-31", "2026-11-30")
    truth = rr.closed_12m(mature)["value"]
    m = {"truth": truth, "off": truth + 0.01, None: None}[stored_m]
    with pytest.raises(rr.ReportWindowSpanError, match=r"\[GATE:REPORT_WINDOW_SPAN\].*" + fragment):
        rr.check_window_span([("M", m, mature), ("Y", stored_y, young)])


def test_an_open_month_last_nav_does_not_move_the_window():
    nav = pd.concat([_months("2024-01-31", "2026-11-30"), pd.DataFrame({"date": [pd.Timestamp("2026-12-07")], "nav": [999.0]})], ignore_index=True)
    w = rr.closed_12m(nav)
    assert w["end"] == pd.Timestamp("2026-11-30") and w["base"] == pd.Timestamp("2025-11-30")


def test_net_estimate_formula_and_scales():
    # gross 8 %, DB entry 2 (PERCENT) -> 0.02, exit 0.01 (ratio), H = 12: 0.08 - (0.02 + 0.01) = 0.05; custody unknown = 0
    entry, exit_ = fs.to_ratio(2.0, "entry_applied_pct"), fs.to_ratio(0.01, "exit_fee_pct")
    assert fs.net_estimate_12m(0.08, entry, exit_) == pytest.approx(0.05)
    assert fs.net_estimate_12m(0.08, entry, exit_, custody_annual=0.002) == pytest.approx(0.048)
    assert fs.net_estimate_12m(0.08, entry, exit_, amortisation_months=24) == pytest.approx(0.065)
    assert fs.net_estimate_12m(None, entry, exit_) is None             # young fund: N/D even with valid fees
    assert fs.net_estimate_12m(0.08, None, exit_) is None              # a NULL fee never enters the sum
    assert fs.net_estimate_12m(0.08, fs.to_ratio(12.0, "entry_applied_pct"), exit_) is None   # out of range -> N/D


def test_net_rows_reasons():
    acc = {"OK": ("ok", ""), "NO": ("no", ""), "UNK": ("unknown", "")}
    out = mr.net_rows([("OK", 0.5, 0.08, 1.0, 0.0), ("NO", 0.2, 0.08, 0.0, 0.0), ("UNK", 0.1, 0.08, 0.0, 0.0),
                       ("YOUNG", 0.1, None, 0.0, 0.0)], dict(acc, YOUNG=("ok", "")))
    assert out["OK"][0] == pytest.approx(0.07)                         # OCF never subtracted: only entry 1 % + exit 0
    assert out["NO"] == (None, mr.NOT_BUYABLE_TEXT) and out["NO"][1] == "N/D (no contratable DB)"
    assert out["UNK"][0] is None and "desconocido" in out["UNK"][1]
    assert out["YOUNG"] == (None, mr.NA_TEXT)


def test_cover_aggregate_renormalises_and_shows_coverage():
    k = mr.net_kpi_from_rows([("A", 0.6, 0.10, 0.0, 0.0), ("B", 0.2, None, 0.0, 0.0), ("C", 0.2, 0.05, 0.0, None)],
                             {"A": ("ok", ""), "B": ("ok", ""), "C": ("ok", "")})
    assert k["gross"]["value"] == pytest.approx((0.6 * 0.10 + 0.2 * 0.05) / 0.8) and k["gross"]["coverage"] == pytest.approx(0.8)
    assert k["net"]["value"] == pytest.approx(0.10) and k["net"]["coverage"] == pytest.approx(0.6)
    assert "60%" in mr._net_kpi_text(k["net"])
    none = mr.net_kpi_from_rows([("B", 1.0, None, 0.0, 0.0)], {"B": ("ok", "")})
    assert none["net"]["value"] is None and mr._net_kpi_text(none["net"]).startswith("N/D")   # all N/D -> N/D, never 0


def test_net_header_carries_the_provisional_label_until_d1(monkeypatch):
    monkeypatch.setattr(cfg, "NET_ESTIMATE_DB_CUSTODY_ANNUAL", None)
    assert ml.report_label("neta_12m").endswith("(PROVISIONAL, sin custodia DB (pendiente D1))")
    monkeypatch.setattr(cfg, "NET_ESTIMATE_DB_CUSTODY_ANNUAL", 0.002)
    assert "PROVISIONAL" not in ml.report_label("neta_12m") and "0.20%" in ml.report_label("neta_12m")


def test_the_report_labels_name_the_closed_12m_basis():
    assert ml.label_for("return_cum", cfg.CLOSED_MONTH_12M_HORIZON, 0) == "Rent. 12M cerrados % (nominal, EUR)"
    assert ml.label_for("return_cum", "ytd", 0) == "Rent. YTD % (nominal, EUR)"           # FND-0471: the stored returns are the EUR view
    assert "12M" in ml.report_label("exceso")
    with pytest.raises(KeyError):
        ml.label_for("return_ann", "rolling_1y", 0)                    # "Rent. 1A" left the report


def test_cover_backtest_line():
    chain = {"portfolio": {"ann_return": 0.031, "sharpe": 0.42, "max_drawdown": -0.102},
             "pool": {"ann_return": 0.025, "sharpe": 0.36, "max_drawdown": -0.12},
             "sharpe_diff": {"diff": 0.06, "ci_low": -0.11, "ci_high": 0.21}}
    t = mr.cover_backtest_text(chain, 25.0, cfg.NET_ESTIMATE_PROVISIONAL_LABEL)
    assert "cartera 3.10% anual" in t and "pool con costes 2.50% anual" in t and "+0.06" in t and "25 pb" in t and "PROVISIONAL" in t
