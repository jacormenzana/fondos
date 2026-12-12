# proyecto3/src/monthly_report.py
# -*- coding: utf-8 -*-
"""
Generador de informe mensual de la cartera.

Produce un Excel con las siguientes hojas:
  0_Portada         Resumen ejecutivo con regimen, semaforo y cartera
  1_Cartera         Detalle de fondos con pesos y metricas clave
  2_Regimen         Clasificacion macro actual e historica
  3_Backtesting     Resumen de resultados del backtesting
  4_Rotacion        Plan de rotacion persistido en el escenario (si lo hay)
  5_Macro_Indicadores  Indicadores macro

Uso:
    from proyecto3.src.monthly_report import generate_report
    generate_report(conn)                      # default: out/reports/p3 inside the project (shared.config.REPORT_DIRS["p3"])
"""

import json
import pandas as pd
from pathlib import Path
from datetime import date
import sys

_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_ROOT))

try:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
except ImportError:
    raise ImportError("openpyxl no instalado. Ejecuta: pip install openpyxl")

from proyecto3.src.regime_classifier import RegimeClassifier
from proyecto3.src.backtesting import Backtester
from proyecto3.src import backtest_report as _btr          # FND-0469: figures and gates of 3_Backtesting
from proyecto3.src.pit_backtest import last_complete_month_end
from shared.config import MIN_NAV_PERSIST, REGIME_PUBLICATION_LAG_MONTHS
from shared.config import REPORT_DIRS, MAX_NON_EUR_UNHEDGED_WEIGHT, MAX_PORTFOLIO_CASH_WEIGHT, PORTFOLIO_TARGET_SPREAD
from shared.config import P3_FUND_NAV_MAX_AGE_DAYS, REPORT_RECONCILIATION_ENABLED, REPORT_RECONCILIATION_TOLERANCE_BP   # FND-0428
from shared.config import P3_REPORT_P1_QUALITY_ENABLED   # FND-0456: report-only column of doubtful P1 quality (OFF until the R6 verdict)
from shared.p1_quality import p1_quality_notes            # FND-0456
from shared import class_access as _class_access          # FND-0475 S4: the report's read-only access column
from shared import config as _shared_config
from shared.objective import net_band_text, yoy_by_date as _yoy_by_date
from shared import metric_labels as _metric_labels, report_reconciliation as _report_reconciliation   # FND-0428

# Columns of 1_Cartera whose value is a percentage in percent units (the cell shows value/100 as 0.00%): Peso, Retorno real, Max DD, YTD, 1A, Objetivo,
# Exceso, Divisa, DD corto 6M, Vol ajustada 3M. FND-0492 E-08: Peso (6) and the two short-horizon columns (29, 30) were left in percent units next to the
# fractions; every '%' header is now a fraction with a % format (the generator invariant checks it).
_PCT_COLS = {6, 8, 9, 10, 11, 16, 17, 18, 29, 30}

_DEFAULT_REPORTS_DIR = REPORT_DIRS["p3"]          # out/reports/p3 (single source: shared/config.py)
from proyecto3.src import scenario_lifecycle as _lifecycle
from proyecto3.src import report_warnings as _report_warnings   # FND-0492 Phase 1a: cover warning block (WARN only)
from proyecto3.src import report_seal as _report_seal   # FND-0492: seal of the written report (MATCH / ALTERED / UNSEALED)
from shared import fx_exposure as _fx_exposure
from shared import fee_scales as _fee_scales               # FND-0492 G2: one scale for the fee columns
from shared.db import round_sql, int_cast_sql

# FND-0441: a Geography that was a default, or read from a wrong document, is not printed as a fact (fund_master.Geography_Source).
GEOGRAPHY_REPORT_SQL = "CASE WHEN fm.Geography_Source IN ('default', 'wrong_doc') THEN 'not determined' ELSE fm.Geography END"


# ============================================================
# Estilos
# ============================================================

def _font(bold=False, size=11, color="000000"):
    return Font(name="Calibri", size=size, bold=bold, color=color)

def _fill(hex_color):
    return PatternFill("solid", fgColor=hex_color)

def _center():
    return Alignment(horizontal="center", vertical="center")

TITLE_FONT  = _font(bold=True, size=13, color="FFFFFF")
TITLE_FILL  = _fill("1D3557")
HEADER_FONT = _font(bold=True, size=10, color="FFFFFF")
HEADER_FILL = _fill("457B9D")

REGIME_COLORS = {
    "Expansion":              ("D4EDDA", "155724"),
    "Recalentamiento":        ("FFF3CD", "856404"),
    "Recalentamiento_Tardio": ("FFE5B4", "6B3A00"),
    "Estanflacion":           ("F8D7DA", "721C24"),
    "Contraccion":            ("D1ECF1", "0C5460"),
    "Shock_Energetico":       ("F8D7DA", "721C24"),
}

SEMAFORO_COLORS = {
    "Verde": ("D4EDDA", "155724"),
    "Ambar": ("FFF3CD", "856404"),
    "Rojo":  ("F8D7DA", "721C24"),
}


def _apply_header(ws, headers, row=1):
    for col, h in enumerate(headers, 1):
        cell = ws.cell(row, col, h)
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
        cell.alignment = _center()


def _autofit(ws, min_width=8, max_width=40):
    for col in ws.columns:
        max_len = 0
        col_letter = get_column_letter(col[0].column)
        for cell in col:
            try:
                if cell.value:
                    max_len = max(max_len, len(str(cell.value)))
            except Exception:
                pass
        ws.column_dimensions[col_letter].width = min(max(max_len + 2, min_width), max_width)


# ============================================================
# Calculo del objetivo minimo IPC + M3
# ============================================================

def _get_objetivo_ipc_m3(conn: "psycopg.Connection", clf: "RegimeClassifier | None" = None) -> dict:
    """
    Objetivo de la cartera (FND-0303): definicion unica en shared/objective.py.
        base       = IPC_yoy + M3_yoy            (preservacion de patrimonio)
        aspiracion = base + PORTFOLIO_TARGET_SPREAD   (se informa, no restringe la seleccion)
    Case 3 (2026-11-29): this sheet no longer computes it. It is the engine's value (RegimeClassifier.current_objective, no publication
    lag) at the last month where IPC ES, IPC EU and M3 are ALL published, the same month 3_Backtesting reads as the end of its realised
    objective. The old SQL here took IPC at the last ES month (EU alone dropped when missing) and M3 at ITS last row: when the three are
    published on different dates the cover, 1_Cartera and 3_Backtesting quoted different objectives. Keys as before plus 'date'.
    """
    return (clf if clf is not None else RegimeClassifier(conn)).current_objective()


# Case 3 (2026-11-29): ONE rule for a value that is not there, in every sheet. An indicator without a value prints N/D; a NaN is never
# written as a number (openpyxl would store 'nan'); ZERO IS A VALUE (the old truthiness tests printed a 0.00% deposit rate, a 0.0% oil
# change or a 0% objective as N/D). The only blanks left are chart data in 5_Macro_Indicadores (a text cell would plot as 0).
NA_TEXT = "N/D"


def _is_na(value) -> bool:
    """None, NaN (float, numpy or Decimal) and pandas NA are 'not there'; 0 is a value."""
    if value is None:
        return True
    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


def _txt(value, fmt: str, mult: float = 1.0) -> str:
    """`fmt` (str.format) of value * mult, or N/D."""
    return NA_TEXT if _is_na(value) else fmt.format(float(value) * mult)


# ============================================================
# Hojas del informe
# ============================================================

def _scenario_exposure(conn, scenario_id):
    """KPI de exposicion divisa no-EUR del escenario (shared/fx_exposure.py), o None si el escenario no tiene pesos."""
    rows = conn.execute(
        "SELECT isin, weight FROM portfolio_weights WHERE scenario_id = %s", (scenario_id,)).fetchall()
    if not rows:
        return None
    weights = {r[0]: float(r[1]) for r in rows}
    return _fx_exposure.portfolio_summary(conn, weights, MAX_NON_EUR_UNHEDGED_WEIGHT)


def _mmf_weight(conn, scenario_id):
    """E-07: weight of the scenario held in money-market FUNDS (Fund_Nature 'Monetario'); None when the scenario has no weights."""
    row = conn.execute(
        "SELECT SUM(pw.weight), SUM(CASE WHEN fm.Fund_Nature = 'Monetario' THEN pw.weight ELSE 0 END)"
        " FROM portfolio_weights pw JOIN fund_master fm ON fm.ISIN = pw.isin WHERE pw.scenario_id = %s", (scenario_id,)).fetchone()
    return None if row is None or row[0] is None else float(row[1] or 0.0)


def _srri_kpi(conn, scenario_id) -> dict:
    """A4 (FND-0492): the KIID SRRI against the SRRI realised on the NAV (P2 srri_nav), weighted over the funds that have BOTH.
    Counts of |realised - KIID| >= 1 and >= 2 and of realised above KIID. The per-row colours of 1_Cartera stay; this says it on the cover."""
    rows = conn.execute(
        "SELECT pw.weight, fm.SRRI, srri.value FROM portfolio_weights pw JOIN fund_master fm ON fm.ISIN = pw.isin"
        " LEFT JOIN fund_metrics srri ON srri.isin = pw.isin AND srri.metric = 'srri_nav' AND srri.horizon = 'since_inception'"
        " AND srri.real_flag = 0 WHERE pw.scenario_id = %s", (scenario_id,)).fetchall()
    return srri_kpi_from_rows(rows)


def srri_kpi_from_rows(rows) -> dict:
    """Pure part of _srri_kpi: rows of (weight, kiid_srri, realised_srri)."""
    both = [(float(w), int(k), int(round(float(s)))) for w, k, s in rows if not _is_na(w) and not _is_na(k) and not _is_na(s)]
    out = {"funds": len(rows), "with_both": len(both), "kiid": None, "realised": None, "d1": 0, "d2": 0, "above": 0}
    wsum = sum(w for w, _, _ in both)
    if not both or wsum <= 0:
        return out
    out["kiid"] = sum(w * k for w, k, _ in both) / wsum
    out["realised"] = sum(w * s for w, _, s in both) / wsum
    out["d1"] = sum(1 for _, k, s in both if abs(s - k) >= 1)
    out["d2"] = sum(1 for _, k, s in both if abs(s - k) >= 2)
    out["above"] = sum(1 for _, k, s in both if s > k)
    return out


def _srri_kpi_text(kpi: dict) -> str:
    if kpi["kiid"] is None:
        return NA_TEXT + f" (0 de {kpi['funds']} fondos con SRRI KIID y realizado)"
    return (f"KIID {kpi['kiid']:.1f} / realizado {kpi['realised']:.1f} (ponderado, {kpi['with_both']} de {kpi['funds']} fondos); "
            f"|dif| >= 1: {kpi['d1']}, |dif| >= 2: {kpi['d2']}; realizado por encima del KIID: {kpi['above']}")


def _build_portada(ws, conn, clf, scenario_id, is_production=True):
    """Hoja 0 — Portada con resumen ejecutivo."""
    ws.sheet_view.showGridLines = False

    # Titulo
    ws.merge_cells("A1:F1")
    ws["A1"] = f"INFORME MENSUAL DE CARTERA  |  {date.today().strftime('%B %Y').upper()}"
    ws["A1"].font = TITLE_FONT
    ws["A1"].fill = TITLE_FILL
    ws["A1"].alignment = _center()
    ws.row_dimensions[1].height = 30

    # Regimen actual
    r = clf.classify_current()
    sem = clf.semaforo()
    reg_bg, reg_fg = REGIME_COLORS.get(r.regime, ("FFFFFF", "000000"))
    sem_bg, sem_fg = SEMAFORO_COLORS.get(sem.color, ("FFFFFF", "000000"))

    datos_regimen = [
        ("", ""),
        ("REGIMEN MACRO", r.regime),
        ("SEMAFORO", sem.color),
        # owner decision 2026-11-29: the regime's IPC input (forward-filled, the legs available) is a different quantity from the objective's
        # IPC below (both legs at the last common month); they differ when ES and EU publish on different dates
        ("IPC medio EU+ES (régimen)", _txt(r.ipc_yoy_avg, "{:.1f}%", 100)),
        ("CLI Alemania (proxy zona euro)", _txt(r.cli_eu, "{:.1f}")),   # E-01: the series is the German CLI
        ("Tipo deposito BCE", _txt(r.rate_deposit, "{:.2f}%")),
        ("Petroleo YoY", _txt(r.oil_yoy, "{:+.1f}%", 100)),
        ("", ""),
        ("PESOS DE CARTERA", ""),
        ("Defensiva", f"{r.weight_defensive:.0%}"),
        ("Equilibrada", f"{r.weight_balanced:.0%}"),
        ("Dinamica", f"{r.weight_dynamic:.0%}"),
    ]

    # Escenario que se informa y su exposicion divisa (2026-10-11: el informe de 2026-10-11 mostraba un escenario obsoleto
    # y la cartera real tenia un 79% en USD sin que ninguna cifra lo dijera)
    expo = _scenario_exposure(conn, scenario_id)
    cash_declared = _lifecycle.declared_cash(conn, scenario_id)
    datos_regimen += [
        ("", ""),
        ("ESCENARIO", f"{scenario_id}  " + ("(PRODUCCION)" if is_production else "(NO PRODUCCION)")),
        ("EXPOSICION DIVISA NO-EUR",
         (f"{expo['non_eur']:.1%} " + ("EXCEDE " if expo["over_budget"] else "dentro de ")
          + f"presupuesto {expo['budget']:.0%}  [" +
          ", ".join(f"{c} {w:.1%}" for c, w in expo["by_currency"].items() if c != _fx_exposure.MCY)
          + _fx_exposure.unknown_note(expo) + "]")
         if expo else "N/D (escenario sin pesos)"),
        # E-07 (FND-0492): the declared cash is UNINVESTED cash; money-market FUNDS are invested and are counted on their own line
        ("LIQUIDEZ ESTRUCTURAL DECLARADA",
         f"{cash_declared:.1%} efectivo no invertido (tope de promocion {MAX_PORTFOLIO_CASH_WEIGHT:.0%})"),
        ("PESO EN FONDOS MONETARIOS", _txt(_mmf_weight(conn, scenario_id), "{:.1%}") + " (fondos invertidos, no efectivo)"),
        ("SRRI PONDERADO KIID / REALIZADO", _srri_kpi_text(_srri_kpi(conn, scenario_id))),   # A4
    ]
    # G1 (FND-0492): the 12-month figures of the holdings, gross (NAV, net of OCF) and net of the DB one-off fees, renormalised over the rows that have them
    _nk = _net_kpi(conn, scenario_id)
    datos_regimen += [
        ("RENT. 12M CERRADOS CARTERA (bruta VL)", _net_kpi_text(_nk["gross"])),
        (f"RENT. NETA EST. 12M CARTERA ({_metric_labels.net_estimate_basis()})", _net_kpi_text(_nk["net"])),
    ]

    # Objetivo IPC+M3
    obj = _get_objetivo_ipc_m3(conn, clf)
    datos_regimen += [
        ("", ""),
        # Case 3: the month the objective is measured at (the last one with IPC ES, IPC EU and M3 published), on the row that was empty
        ("OBJETIVO MINIMO ANUAL", f"IPC y M3 a {obj['date']:%Y-%m}" if obj["date"] is not None else NA_TEXT),
        # E-06 (FND-0492): 2 decimals on the components AND the sum, so the printed IPC + M3 add up to the printed objective (1 decimal did not)
        ("IPC medio EU+ES", _txt(obj["ipc_yoy"], "{:.2f}%", 100)),
        ("M3 Eurozona YoY", _txt(obj["m3_yoy"], "{:.2f}%", 100)),
        ("Objetivo IPC+M3",
         NA_TEXT if _is_na(obj["objetivo_anual"]) else
         f"{obj['objetivo_anual']*100:.2f}% anual / {obj['objetivo_mensual']*100:.2f}% mensual (suma antes de redondear: puede diferir 0.01 de los componentes)"),
        (f"Aspiracion IPC+M3+{PORTFOLIO_TARGET_SPREAD*100:.0f}pp (se informa, no restringe)",
         _txt(obj["aspiracion_anual"], "{:.2f}% anual", 100)),
        # Package L: banda neta atendible, decision del propietario 2026-11-23; junto a IPC+M3, no lo sustituye
        ("Banda neta atendible (decision del propietario)",
         f"{net_band_text()} anual neto, con tope de drawdown {_shared_config.PORTFOLIO_NET_BAND_DD_CAP*100:.0f}% (se informa, no restringe)"),
    ]

    for i, (label, value) in enumerate(datos_regimen, 3):
        ws.cell(i, 1, label).font = _font(bold=True, size=10)
        cell_val = ws.cell(i, 2, value)
        cell_val.font = _font(size=10)
        if label == "REGIMEN MACRO":
            cell_val.fill = _fill(reg_bg)
            cell_val.font = _font(bold=True, size=10, color=reg_fg)
        elif label == "SEMAFORO":
            cell_val.fill = _fill(sem_bg)
            cell_val.font = _font(bold=True, size=10, color=sem_fg)
        elif label == "ESCENARIO" and not is_production:
            cell_val.fill = _fill("F8D7DA")
            cell_val.font = _font(bold=True, size=10, color="721C24")
        elif label == "EXPOSICION DIVISA NO-EUR" and expo and expo["over_budget"]:
            cell_val.fill = _fill("F8D7DA")
            cell_val.font = _font(bold=True, size=10, color="721C24")
        elif label == "LIQUIDEZ ESTRUCTURAL DECLARADA" and cash_declared > MAX_PORTFOLIO_CASH_WEIGHT + 1e-9:
            cell_val.fill = _fill("F8D7DA")
            cell_val.font = _font(bold=True, size=10, color="721C24")

    # Senales del semaforo
    row = 3 + len(datos_regimen) + 1
    if sem.signals:
        ws.cell(row, 1, "SENALES:").font = _font(bold=True, size=10)
        for j, signal in enumerate(sem.signals):
            ws.cell(row + j + 1, 1, f"  ! {signal}").font = _font(size=10, color="721C24")
        row += len(sem.signals) + 2

    # FND-0492 Phase 1a: the warning block (proyecto3/src/report_warnings.py), WARN only, the same lines the promotion prints
    ws.cell(row, 1, _report_warnings.TITLE).font = _font(bold=True, size=10)
    for j, text in enumerate(_report_warnings.warning_lines(_report_warnings.collect(conn, scenario_id)), 1):
        ws.cell(row + j, 1, f"  ! {text}").font = _font(size=10, color="856404")

    _autofit(ws)


def _build_cartera(ws, conn, scenario_id):
    """Hoja 1 — Detalle de fondos de la cartera actual."""
    ws.sheet_view.showGridLines = False

    ws["A1"] = f"CARTERA ACTUAL  |  Escenario: {scenario_id}"
    ws["A1"].font = TITLE_FONT
    ws["A1"].fill = TITLE_FILL
    ws["A1"].alignment = _center()

    obj = _get_objetivo_ipc_m3(conn)
    obj_anual = None if _is_na(obj["objetivo_anual"]) else obj["objetivo_anual"] * 100

    # FND-0428: every metric header comes from shared/metric_labels.py (it names the horizon and the basis); the incident was a header
    # ("Retorno real %") on a since-inception ANNUALIZED figure. The six columns after Max DD give the nominal YTD and 1-year returns and say
    # how far each row can be trusted (window span, history, as-of date, stale flag).
    _lab = _metric_labels.label_for
    _rep = _metric_labels.report_label
    headers = ["Sub-cartera", "ISIN", "Nombre", "Naturaleza", "Gestora",
               _rep("peso"), _rep("score"),
               _lab("return_ann", "since_inception", 1), _lab("max_dd", "since_inception", 0),
               _lab("return_cum", "ytd", 0), _lab("return_cum", _shared_config.CLOSED_MONTH_12M_HORIZON, 0),   # FND-0492 A1: closed 12 months
               _rep("fin_ventana_12m"), _rep("historia"), _rep("fecha_vl"), _rep("vl_obsoleto"),
               _rep("objetivo"), _rep("exceso"), _lab("fx_contribution_ann", "since_inception", 0),
               "Moneda", "Cobertura", "Geografia",
               _lab("beta_oil", "since_inception", 0), _lab("beta_rate_eu", "since_inception", 0),
               _lab("beta_rate_us", "since_inception", 0),
               _lab("macro_r2", "since_inception", 0), _lab("alpha_persistence", "since_inception", 0),
               "SRRI KIID", _lab("srri_nav", "since_inception", 0),
               # v24 short-horizon overlay (d1 metrics) ----------------
               _lab("short_max_drawdown", "rolling_6m", 0), _lab("short_vol_adj", "rolling_3m", 0),
               _lab("short_liquidity_flag", "rolling_6m", 0),
               # G2 (FND-0492): the fees, each brought to a ratio in ONE place (shared/fee_scales.py); NAV returns are already net of the OCF
               _rep("ocf"), _rep("entrada_db"), _rep("salida"),
               # G1 (FND-0492): the net-of-fees 12-month estimate (shared/fee_scales.net_estimate_12m; the header carries the fee basis)
               _rep("neta_12m")]
    _FEE_COLS = (32, 33, 34)
    _NET_COL = 35
    # FND-0456 (report only, owner ruling 2026-11-28): with P3_REPORT_P1_QUALITY_ENABLED ON a last column says why a held fund's P1 quality is
    # doubtful (shared/p1_quality.py). It never changes the selection; OFF = the sheet as before, column for column.
    _p1q_on = bool(P3_REPORT_P1_QUALITY_ENABLED)
    if _p1q_on:
        headers.append("Calidad P1")
    # FND-0475 S4 (read-only, always shown): can the owner buy this class at Deutsche Bank? (shared/class_access.access_view: DB's minimum against
    # CLASS_ACCESS_MIN_CAP, the KID tie-break and the sibling rule; an accessible class of the same sub-fund is named). It never changes the selection.
    headers.append(_rep("acceso_db"))                       # FND-0438: the header states CLASS_ACCESS_MIN_CAP (shared/metric_labels.py)
    _ACCESS_COL = len(headers)                               # 36 (37 with the FND-0456 column)
    # FND-0438 2b (T3): closed 1M / 3M / 6M and annualised 3Y / 5Y on the same anchor as the closed 12 months; only with TRAILING_WINDOW_CLOSED_MONTH_ENABLED
    _t3 = _metric_labels.CLOSED_WINDOW_COLUMNS if _shared_config.TRAILING_WINDOW_CLOSED_MONTH_ENABLED else ()
    headers += [_lab(_m, _h, 0) for _m, _h, _months, _ann in _t3]
    _N_COLS = len(headers)
    _apply_header(ws, headers, row=2)
    ws.merge_cells(f"A1:{get_column_letter(_N_COLS)}1")

    # Fase 3a (P3 optimization plan, migracion SQLite 2026-09-19):
    # fund_scores ahora acumula historia por regimen (PK extendida -- ver
    # shared/migrate_schema_v27.py), asi que un JOIN directo por
    # isin+block+score_version podria devolver VARIAS filas por fondo
    # (duplicando lineas del informe). `latest_scores` filtra a la
    # puntuacion calculada bajo el MISMO regimen que el escenario
    # persistido (portfolio_scenarios.macro_regime -- los multiplicadores
    # de Capa 3 son regimen-dependientes, no intercambiables entre
    # regimenes) y toma la mas reciente por as_of_date, mismo patron que
    # portfolio_builder.py::_select_funds_for_subportfolio.
    # ROUND()/CAST(...AS INTEGER) dialect gap (SQLite tie-breaking/truncation vs Postgres's —
    # same class already found+fixed in export_metrics.py and pipeline.py's SRRI batch-load):
    # round_sql()/int_cast_sql() (shared/db.py) generate the dialect-safe SQL fragment for each.
    _ph = "%s"
    rows = conn.execute(f"""
        WITH latest_scores AS (
            SELECT fs.isin, fs.block, fs.score_version, fs.regime, fs.score_total,
                   ROW_NUMBER() OVER (
                       PARTITION BY fs.isin, fs.block, fs.score_version, fs.regime
                       ORDER BY fs.as_of_date DESC
                   ) AS rn
            FROM fund_scores fs
        )
        SELECT pw.block, pw.isin, fm.Fund_Name, fm.Fund_Nature,
               fm.Management_Company,
               {round_sql("pw.weight * 100", 1)} as peso_master,
               {round_sql("fs.score_total", 4)} as score,
               {round_sql("ret.value * 100", 2)} as return_real,
               {round_sql("dd.value * 100", 2)}    as max_dd,
               {round_sql("fx.value * 100", 2)}    as fx_ann_pct,
               fm.Fund_Currency,
               fm.Hedging_Policy,
               {GEOGRAPHY_REPORT_SQL},
               {round_sql("oil.value", 4)}          as beta_oil,
               {round_sql("reu.value", 4)}          as beta_rate_eu,
               {round_sql("rus.value", 4)}          as beta_rate_us,
               {round_sql("r2.value", 3)}           as macro_r2,
               {round_sql("per.value", 3)}           as alpha_persistence,
               fm.SRRI                         as srri_kiid,
               {int_cast_sql("srri.value")}      as srri_calc,
               -- v24 short-horizon overlay (metric_version='d1') ------
               {round_sql("sh_dd.value * 100", 2)}     as short_dd_6m,
               {round_sql("sh_va.value * 100", 2)}     as short_vol_adj_3m,
               {round_sql("sh_lq.value", 4)}           as short_liq_flag,
               -- FND-0428: nominal headline returns (r[23] YTD, r[24] closed 12 months (FND-0492), r[25] since inception nominal: only for the reconciliation gate) --
               {round_sql("ytd.value * 100", 4)}       as ret_ytd,
               {round_sql("r12.value * 100", 4)}       as ret_12m,
               {round_sql("rsi.value * 100", 4)}       as ret_si_nominal,
               -- G2 (FND-0492): r[26] OCF (ratio), r[27] DB applied entry fee (PERCENT), r[28] exit fee (ratio); scales: shared/fee_scales.py
               fm.Ongoing_Charge_Recurrent, dbt.entry_applied_pct, fm.Exit_Fee_Pct
        FROM portfolio_weights pw
        JOIN portfolio_scenarios ps ON ps.scenario_id = pw.scenario_id
        JOIN fund_master fm ON fm.ISIN = pw.isin
        LEFT JOIN latest_scores fs ON fs.isin = pw.isin AND fs.block = pw.block
                                 AND fs.score_version = 'v1'
                                 AND fs.regime = ps.macro_regime
                                 AND fs.rn = 1
        LEFT JOIN fund_metrics ret ON ret.isin = pw.isin
                                   AND ret.metric = 'return_ann'
                                   AND ret.horizon = 'since_inception'
                                   AND ret.real_flag = 1
        LEFT JOIN fund_metrics dd  ON dd.isin = pw.isin
                                   AND dd.metric = 'max_dd'
                                   AND dd.horizon = 'since_inception'
                                   AND dd.real_flag = 0
        LEFT JOIN fund_metrics fx  ON fx.isin = pw.isin
                                   AND fx.metric = 'fx_contribution_ann'
                                   AND fx.horizon = 'since_inception'
                                   AND fx.real_flag = 0
        LEFT JOIN fund_metrics oil ON oil.isin = pw.isin
                                   AND oil.metric = 'beta_oil'
                                   AND oil.horizon = 'since_inception'
                                   AND oil.real_flag = 0
        LEFT JOIN fund_metrics reu ON reu.isin = pw.isin
                                   AND reu.metric = 'beta_rate_eu'
                                   AND reu.horizon = 'since_inception'
                                   AND reu.real_flag = 0
        LEFT JOIN fund_metrics rus ON rus.isin = pw.isin
                                   AND rus.metric = 'beta_rate_us'
                                   AND rus.horizon = 'since_inception'
                                   AND rus.real_flag = 0
        LEFT JOIN fund_metrics r2  ON r2.isin = pw.isin
                                   AND r2.metric = 'macro_r2'
                                   AND r2.horizon = 'since_inception'
                                   AND r2.real_flag = 0
        LEFT JOIN fund_metrics per ON per.isin = pw.isin
                                   AND per.metric = 'alpha_persistence'
                                   AND per.horizon = 'since_inception'
                                   AND per.real_flag = 0
        LEFT JOIN fund_metrics srri ON srri.isin = pw.isin
                                   AND srri.metric = 'srri_nav'
                                   AND srri.horizon = 'since_inception'
                                   AND srri.real_flag = 0
        -- short-horizon (daily, d1 fence) ----------------------------
        LEFT JOIN fund_metrics sh_dd ON sh_dd.isin = pw.isin
                                     AND sh_dd.metric = 'short_max_drawdown'
                                     AND sh_dd.horizon = 'rolling_6m'
                                     AND sh_dd.metric_version = 'd1'
                                     AND sh_dd.real_flag = 0
        LEFT JOIN fund_metrics sh_va ON sh_va.isin = pw.isin
                                     AND sh_va.metric = 'short_vol_adj'
                                     AND sh_va.horizon = 'rolling_3m'
                                     AND sh_va.metric_version = 'd1'
                                     AND sh_va.real_flag = 0
        LEFT JOIN fund_metrics sh_lq ON sh_lq.isin = pw.isin
                                     AND sh_lq.metric = 'short_liquidity_flag'
                                     AND sh_lq.horizon = 'rolling_6m'
                                     AND sh_lq.metric_version = 'd1'
                                     AND sh_lq.real_flag = 0
        LEFT JOIN fund_metrics ytd ON ytd.isin = pw.isin
                                   AND ytd.metric = 'return_cum'
                                   AND ytd.horizon = 'ytd'
                                   AND ytd.metric_version IN ('v1', 'ytd_partial')
                                   AND ytd.real_flag = 0
        LEFT JOIN fund_metrics r12 ON r12.isin = pw.isin
                                   AND r12.metric = 'return_cum'
                                   AND r12.horizon = {_ph}
                                   AND r12.metric_version = 'v1'
                                   AND r12.real_flag = 0
        LEFT JOIN fund_metrics rsi ON rsi.isin = pw.isin
                                   AND rsi.metric = 'return_ann'
                                   AND rsi.horizon = 'since_inception'
                                   AND rsi.metric_version = 'v1'
                                   AND rsi.real_flag = 0
        LEFT JOIN LATERAL (SELECT t.entry_applied_pct FROM silver.fund_distributor_terms t
                           WHERE t.isin = pw.isin AND t.distributor = {_ph}
                           ORDER BY t.as_of DESC, t.last_seen_at DESC LIMIT 1) dbt ON TRUE
        WHERE pw.scenario_id = {_ph}
        ORDER BY pw.block, pw.weight DESC
    """, (_shared_config.CLOSED_MONTH_12M_HORIZON, _class_access.DISTRIBUTOR_DB, scenario_id)).fetchall()
    _p1q = p1_quality_notes(conn, [r[1] for r in rows]) if _p1q_on else {}      # FND-0456: {isin: note} of the doubtful ones
    _acc = _class_access.access_view(conn, [r[1] for r in rows], date.today(), _shared_config.CLASS_ACCESS_MIN_CAP,
                                     _shared_config.CLASS_ACCESS_RESTRICTION_FILTER_ENABLED)    # FND-0475 S4: {isin: (kind, note)}; {} before the migrations
    _net = net_rows([(r[1], None, _frac(r[24]), r[27], r[28]) for r in rows], _acc)   # FND-0492 G1: {isin: (net fraction or None, N/D text)}

    sub_colors = {
        "Defensiva":   "D1ECF1",
        "Equilibrada": "FFF3CD",
        "Dinamica":    "F8D7DA",
    }

    GREEN_FILL = _fill("D4EDDA")
    RED_FILL   = _fill("F8D7DA")
    AMBER_FILL = _fill("FFF3CD")

    _t3_vals = _closed_window_values(conn, [r[1] for r in rows]) if _t3 else {}
    t3_rows = []          # FND-0438 2b: (isin, label, months, annualised, stored fraction, EUR-view NAV) for the closed-window gate below
    gate_rows = []        # (isin, stored headline fractions, EUR-view NAV) for the reconciliation gate below
    span_rows = []        # FND-0492 N4: (isin, stored closed-12M fraction, EUR-view NAV) for the window-span gate below
    for r in rows:
        row_idx = ws.max_row + 1
        bg = sub_colors.get(r[0], "FFFFFF")
        bg_fill = _fill(bg)

        def _wc(col_n, val, fill=None):
            if _is_na(val):                          # Case 3: one rule for a missing value (was N/D, '' or an empty cell by column)
                val = NA_TEXT
            cell = ws.cell(row_idx, col_n, val)
            cell.font = _font(size=10)
            cell.fill = fill if fill else bg_fill
            if col_n in _PCT_COLS and val is not None:
                try:
                    fv = float(val)
                    cell.value = fv / 100
                    cell.number_format = "0.00%"
                except Exception:
                    pass

        # Cols 1-9: datos base de la query
        for c_idx, val in enumerate(r[:9], 1):
            _wc(c_idx, val)

        # Cols 10-15 (FND-0428): nominal YTD and closed 12-month returns plus what they rest on. A fund without a YTD row (P2 not yet recomputed with
        # YTD_METRIC_ENABLED, or a stale base) shows N/D; nothing is derived here, the stored value is the one reconciled below.
        # FND-0492 A1/N4: the 12-month figure is the stored trailing_12m_closed row; the window end comes from the independent closed-month recomputation the span
        # gate checks it against, so the printed date is the one the value was verified over. No 12 closed months: N/D (<12m).
        ret_ytd, ret_12m, ret_si_nom = r[23], r[24], r[25]
        ctx = _nav_context(conn, r[1])
        win12 = _report_reconciliation.closed_12m(ctx["nav"]) if ctx["nav"] is not None else None
        _wc(10, ret_ytd)
        _wc(11, YOUNG_12M_TEXT if (_is_na(ret_12m) and win12 is None) else ret_12m)
        _wc(12, None if win12 is None else win12["end"].strftime("%Y-%m-%d"))
        _wc(13, ctx["history_years"])
        _wc(14, None if ctx["last_date"] is None else ctx["last_date"].strftime("%Y-%m-%d"))
        _wc(15, "SI" if ctx["stale"] else "NO", AMBER_FILL if ctx["stale"] else None)   # C1: a fresh NAV prints NO, never an empty cell
        if ctx["nav"] is not None:
            gate_rows.append((r[1], {"ytd": _frac(ret_ytd), "ret_si_nominal": _frac(ret_si_nom)}, ctx["nav"]))
            span_rows.append((r[1], _frac(ret_12m), ctx["nav"]))

        # Col 16: Objetivo IPC+M3
        _wc(16, None if obj_anual is None else round(obj_anual, 2))

        # Col 17: Exceso vs objetivo -- NOMINAL closed 12-month return minus the NOMINAL annual objective (FND-0492: same 12-month basis; the old column
        # subtracted the objective from the REAL since-inception annualized return: different basis and different horizon).
        if not _is_na(ret_12m) and obj_anual is not None:
            exceso = round(float(ret_12m) - obj_anual, 2)
            if not _report_reconciliation.excess_is_like_for_like(exceso, float(ret_12m), obj_anual):
                raise RuntimeError(f"[GATE:REPORT_EXCESS] {r[1]}: excess {exceso} is not nominal 12M minus nominal objective")
            _wc(17, exceso, GREEN_FILL if exceso >= 0 else RED_FILL)
        else:
            _wc(17, None)

        # Col 12: Contribucion divisa anual %
        fx_val = r[9]
        _wc(18, fx_val,
            AMBER_FILL if (not _is_na(fx_val) and abs(float(fx_val)) > 20) else _fill(bg))

        # Cols 13-15: Moneda, Cobertura, Geografia (NULL = not discovered, P#10: N/D like every other missing value)
        _wc(19, r[10] or None)  # Fund_Currency
        _wc(20, r[11] or None)  # Hedging_Policy
        _wc(21, r[12] or None)  # Geography

        # Col 16: Beta Oil
        bo = r[13]
        _wc(22, bo, GREEN_FILL if (bo is not None and float(bo) > 0.01) else None)

        # Col 17: Beta Rate EU
        bre = r[14]
        _wc(23, bre, RED_FILL if (bre is not None and float(bre) < -0.10) else None)

        # Col 18: Beta Rate US
        _wc(24, r[15])

        # Col 19: Macro R2
        _wc(25, r[16])

        # Col 20: Alpha Persistence
        ap = r[17]
        _wc(26, ap,
            GREEN_FILL if (not _is_na(ap) and float(ap) >= 0.60)
            else AMBER_FILL if (not _is_na(ap) and float(ap) >= 0.40)
            else RED_FILL if not _is_na(ap) else None)

        # Col 21: SRRI KIID (r[18])
        srri_kiid = r[18]
        _wc(27, srri_kiid)

        # Col 22: SRRI Calculado (r[19])
        srri_calc = r[19]
        srri_bg = None
        if srri_kiid is not None and srri_calc is not None:
            try:
                diff = int(srri_calc) - int(srri_kiid)
                srri_bg = (RED_FILL if abs(diff) >= 2
                           else AMBER_FILL if abs(diff) == 1
                           else GREEN_FILL)
            except Exception:
                pass
        _wc(28, srri_calc, srri_bg)

        # -- Col 23: DD Corto 6M % (r[20]) — rojo si < -5%, ambar -2..-5%
        sh_dd = r[20]
        if not _is_na(sh_dd):
            try:
                fdd = float(sh_dd)
                sh_dd_bg = (RED_FILL if fdd < -5.0 else
                            AMBER_FILL if fdd < -2.0 else
                            GREEN_FILL)
            except Exception:
                sh_dd_bg = None
            _wc(29, sh_dd, sh_dd_bg)
        else:
            _wc(29, None)

        # -- Col 24: Vol Adj 3M % (r[21]) — rojo si > 20%, ambar 10-20%
        sh_va = r[21]
        if not _is_na(sh_va):
            try:
                fva = float(sh_va)
                sh_va_bg = (RED_FILL if fva > 20.0 else
                            AMBER_FILL if fva > 10.0 else
                            GREEN_FILL)
            except Exception:
                sh_va_bg = None
            _wc(30, sh_va, sh_va_bg)
        else:
            _wc(30, None)

        # -- Col 25: Liq Flag 6M (r[22]) — ambar si > 0.20 (datos no fiables)
        sh_lq = r[22]
        if not _is_na(sh_lq):
            try:
                flq = float(sh_lq)
                sh_lq_bg = (AMBER_FILL if flq > 0.20 else GREEN_FILL)
            except Exception:
                sh_lq_bg = None
            _wc(31, sh_lq, sh_lq_bg)
        else:
            _wc(31, None)

        # -- Cols 32-34 (G2): OCF, DB applied entry fee, exit fee, as ratios (0.00%); out of range or missing = N/D
        for _col, _val, _src in zip(_FEE_COLS, (r[26], r[27], r[28]), ("ongoing_charge_recurrent", "entry_applied_pct", "exit_fee_pct")):
            _ratio = _fee_scales.to_ratio(_val, _src)
            _wc(_col, _ratio)
            if _ratio is not None:
                ws.cell(row_idx, _col).number_format = "0.00%"

        # -- Col 35 (G1): net-of-fees 12-month estimate (fraction, 0.00%), or its N/D reason
        _nv, _nd = _net.get(r[1], (None, NA_TEXT))
        _wc(_NET_COL, _nd if _nv is None else _nv)
        if _nv is not None:
            ws.cell(row_idx, _NET_COL).number_format = "0.00%"

        # -- Col 36 (FND-0456, only with P3_REPORT_P1_QUALITY_ENABLED): why the fund's P1 quality is doubtful, amber; empty when clean
        if _p1q_on:
            _note = _p1q.get(r[1])
            _wc(_NET_COL + 1, _note or "", AMBER_FILL if _note else None)

        # -- FND-0475 S4: access at DB; red = cannot be bought, amber = unknown, green = accessible
        _kind, _anote = _acc.get(r[1], ("na", "N/D"))
        _wc(_ACCESS_COL, _anote, {"ok": GREEN_FILL, "no": RED_FILL, "unknown": AMBER_FILL}.get(_kind))

        # -- Last columns (FND-0438 2b): the closed windows (stored fractions); no such two closes = N/D
        for _k, (_m, _h, _months, _ann) in enumerate(_t3, 1):
            _v = _t3_vals.get((r[1], _m, _h))
            _wc(_ACCESS_COL + _k, _v)
            if _v is not None:
                ws.cell(row_idx, _ACCESS_COL + _k).number_format = "0.00%"
            if ctx["nav"] is not None:
                t3_rows.append((r[1], _lab(_m, _h, 0), _months, _ann, _v, ctx["nav"]))

    ws.auto_filter.ref = f"A2:{get_column_letter(_N_COLS)}{ws.max_row}"
    ws.freeze_panes = "A3"
    _autofit(ws)

    # FND-0428: the report never leaves the building with a return that its own NAV cannot reproduce (identical definitions, 5 bp).
    _reconcile_or_raise(gate_rows)
    # FND-0492 N4: every 12-month figure spans exactly 12 closed months; a fund without them shows none ([GATE:REPORT_WINDOW_SPAN], same switch).
    if REPORT_RECONCILIATION_ENABLED:
        _report_reconciliation.check_window_span(span_rows, tolerance_bp=REPORT_RECONCILIATION_TOLERANCE_BP)
        _report_reconciliation.check_closed_windows(t3_rows, tolerance_bp=REPORT_RECONCILIATION_TOLERANCE_BP)

    # Legend under the table: every header with its definition (one source: shared/metric_labels.py).
    legend_row = ws.max_row + 2
    ws.cell(legend_row, 1, "LEYENDA DE COLUMNAS").font = _font(bold=True, size=10)
    for j, line in enumerate(_metric_labels.legend_lines(), 1):
        ws.cell(legend_row + j, 1, line).font = _font(size=9)


def _closed_window_values(conn, isins) -> dict:
    """FND-0438 2b: {(isin, metric, horizon): stored fraction} of the closed-window columns (shared/metric_labels.CLOSED_WINDOW_COLUMNS), nominal."""
    cols = _metric_labels.CLOSED_WINDOW_COLUMNS
    got = conn.execute("SELECT isin, metric, horizon, value FROM fund_metrics WHERE isin = ANY(%s) AND metric = ANY(%s) AND horizon = ANY(%s)"
                       " AND metric_version = 'v1' AND real_flag = 0 AND value IS NOT NULL",
                       (list(isins), sorted({c[0] for c in cols}), sorted({c[1] for c in cols}))).fetchall()
    return {(g[0], g[1], g[2]): float(g[3]) for g in got}


def _frac(pct):
    """Percent (as selected) to fraction, None-safe."""
    return None if _is_na(pct) else float(pct) / 100.0


YOUNG_12M_TEXT = "N/D (<12m)"                  # FND-0492: the fund has no 12 closed months
NOT_BUYABLE_TEXT = "N/D (no contratable DB)"   # FND-0492 G1: no retail DB fee applies to a class DB does not sell


def net_rows(rows, access) -> dict:
    """FND-0492 G1, pure: {isin: (net 12M fraction or None, text shown when None)} for rows (isin, weight, gross closed-12M fraction, DB entry PERCENT, exit RATIO).
    `access` = class_access.access_view's {isin: (kind, note)}. A class DB does not sell -> NOT_BUYABLE_TEXT; no 12 closed months or an unknown fee -> N/D.
    Fees go through shared/fee_scales.to_ratio; the OCF is never subtracted (the NAV is net of it)."""
    out = {}
    for isin, _w, gross, entry, exit_ in rows:
        kind = (access.get(isin) or ("na",))[0]
        if kind == "no":
            out[isin] = (None, NOT_BUYABLE_TEXT)
            continue
        if kind != "ok":
            out[isin] = (None, NA_TEXT + " (acceso DB desconocido)")
            continue
        net = _fee_scales.net_estimate_12m(gross, _fee_scales.to_ratio(entry, "entry_applied_pct"), _fee_scales.to_ratio(exit_, "exit_fee_pct"),
                                           _shared_config.NET_ESTIMATE_DB_CUSTODY_ANNUAL, _shared_config.NET_ESTIMATE_FEE_AMORTISATION_MONTHS)
        out[isin] = (net, NA_TEXT)
    return out


def _net_kpi(conn, scenario_id) -> dict:
    """FND-0492 G1: the cover's weight-renormalised gross and net closed-12M figures of the scenario, with the share of the invested weight each covers."""
    rows = conn.execute(
        "SELECT pw.isin, pw.weight, r12.value, dbt.entry_applied_pct, fm.Exit_Fee_Pct FROM portfolio_weights pw JOIN fund_master fm ON fm.ISIN = pw.isin"
        " LEFT JOIN fund_metrics r12 ON r12.isin = pw.isin AND r12.metric = 'return_cum' AND r12.horizon = %s AND r12.metric_version = 'v1' AND r12.real_flag = 0"
        " LEFT JOIN LATERAL (SELECT t.entry_applied_pct FROM silver.fund_distributor_terms t WHERE t.isin = pw.isin AND t.distributor = %s"
        " ORDER BY t.as_of DESC, t.last_seen_at DESC LIMIT 1) dbt ON TRUE WHERE pw.scenario_id = %s",
        (_shared_config.CLOSED_MONTH_12M_HORIZON, _class_access.DISTRIBUTOR_DB, scenario_id)).fetchall()
    acc = _class_access.access_view(conn, [r[0] for r in rows], date.today(), _shared_config.CLASS_ACCESS_MIN_CAP,
                                    _shared_config.CLASS_ACCESS_RESTRICTION_FILTER_ENABLED)
    return net_kpi_from_rows([(r[0], r[1], None if _is_na(r[2]) else float(r[2]), r[3], r[4]) for r in rows], acc)


def net_kpi_from_rows(rows, access) -> dict:
    """Pure part of _net_kpi: rows (isin, weight, gross fraction, DB entry PERCENT, exit RATIO)."""
    net = net_rows(rows, access)
    return {"gross": _fee_scales.weighted_with_coverage([(float(w), g) for _i, w, g, _e, _x in rows if not _is_na(w)]),
            "net": _fee_scales.weighted_with_coverage([(float(w), net[i][0]) for i, w, _g, _e, _x in rows if not _is_na(w)])}


def _net_kpi_text(part: dict) -> str:
    if part["value"] is None:
        return NA_TEXT + " (cobertura 0 % del peso)"
    return f"{part['value']:.2%} (media renormalizada sobre el {part['coverage']:.0%} del peso invertido con dato)"


def _nav_context(conn, isin):
    """What a row's returns rest on: the fund's EUR-view monthly NAV (the one P2 computed on), its last date, history
    and whether the last NAV is older than the P3 age limit. All None / False when the fund has no usable NAV."""
    out = {"nav": None, "last_date": None, "history_years": None, "stale": False}
    from proyecto2.src.readers.db_readers import load_nav          # same import discipline as data_freshness.py
    nav = load_nav(conn, isin)
    if nav is None or nav.empty:
        return out
    nav = nav.sort_values("date").reset_index(drop=True)
    last = nav["date"].iloc[-1]
    out["nav"] = nav
    out["last_date"] = last
    out["history_years"] = round((last - nav["date"].iloc[0]).days / 365.25, 1)
    out["stale"] = (pd.Timestamp(date.today()) - last).days > P3_FUND_NAV_MAX_AGE_DAYS
    return out


def _reconcile_or_raise(gate_rows):
    """Fail the build when a stored headline return differs from the NAV recomputation by more than the tolerance (FND-0428)."""
    if not REPORT_RECONCILIATION_ENABLED:
        return
    conv = dict(by_dates=bool(getattr(_shared_config, "ANNUALIZATION_BY_DATES_ENABLED", False)),
                interval=bool(getattr(_shared_config, "ANNUALIZATION_INTERVAL_ENABLED", False)),
                closed_window=bool(_shared_config.TRAILING_WINDOW_CLOSED_MONTH_ENABLED))
    bad = []
    for isin, stored, nav in gate_rows:
        bad += _report_reconciliation.reconcile(isin, stored, nav, tolerance_bp=REPORT_RECONCILIATION_TOLERANCE_BP, **conv)
    if bad:
        raise RuntimeError("[GATE:REPORT_RECONCILIATION] " + str(len(bad)) + " headline return(s) do not reconcile with the NAV: "
                           + "; ".join(m.text() for m in bad[:10]))


# 2_Regimen macro columns: (macro_df column, header) -- the as-of footer and the '*' marks read the RAW (not forward-filled) frame
REGIMEN_SHEET_COLUMNS = (("ipc_yoy_avg", "IPC avg"), ("cli_eu", "CLI DE"), ("rate_deposit", "Tipo dep"), ("oil_yoy", "Petroleo"),
                         ("m3_yoy", "M3"), ("rate_us", "Tipo US"), ("rate_jp", "Tipo JP"), ("rate_cn", "Tipo CN"),
                         ("copper_yoy", "Cobre"), ("d_rate_3m", "D.Rate 3m"))


def _is_imputed(raw, dt, col) -> bool:
    """E-04: True when the raw macro frame has no value of `col` at `dt` (the printed value is carried forward)."""
    if raw is None or col not in getattr(raw, "columns", ()) or dt not in raw.index:
        return False
    return _is_na(raw.at[dt, col])


def macro_as_of(raw, columns) -> list:
    """[(header, 'YYYY-MM' of the last published value or N/D)] per column of the raw macro frame. Pure."""
    out = []
    for col, label in columns:
        last = raw[col].last_valid_index() if raw is not None and col in raw.columns else None
        out.append((label, NA_TEXT if last is None else f"{pd.Timestamp(last):%Y-%m}"))
    return out


def _build_regimen(ws, clf):
    """Hoja 2 — Clasificacion macro actual e historica."""
    ws.sheet_view.showGridLines = False

    ws.merge_cells(f"A1:{get_column_letter(15)}1")
    ws["A1"] = "CLASIFICACION DE REGIMEN MACRO"
    ws["A1"].font = TITLE_FONT
    ws["A1"].fill = TITLE_FILL
    ws["A1"].alignment = _center()

    # Distribucion historica
    ws.cell(3, 1, "DISTRIBUCION HISTORICA 2000-2026").font = _font(bold=True, size=11)
    summary = clf.regime_summary()

    headers = ["Regimen", "Meses", "% Tiempo"]
    _apply_header(ws, headers, row=4)
    for i, (regime, row) in enumerate(summary.iterrows()):
        r_idx = 5 + i
        ws.cell(r_idx, 1, regime).font = _font(size=10)
        ws.cell(r_idx, 2, int(row["meses"])).font = _font(size=10)
        ws.cell(r_idx, 3, f"{row['pct']:.1f}%").font = _font(size=10)
        bg, fg = REGIME_COLORS.get(regime, ("FFFFFF", "000000"))
        for c in range(1, 4):
            ws.cell(r_idx, c).fill = _fill(bg)

    # Ultimos 24 meses
    hist = clf.classify_historical()
    if not hist.empty:
        ws.cell(ws.max_row + 2, 1,
                "CLASIFICACION MENSUAL (ultimos 120 meses)").font = _font(bold=True, size=11)
        headers2 = ["Fecha", "Regimen", "Defensiva", "Equilibrada", "Dinamica",
                    "IPC avg %", "CLI DE (proxy EU)", "Tipo dep %", "Petroleo YoY %",
                    "M3 YoY %", "Tipo US %", "Tipo JP %", "Tipo CN %",
                    "Cobre YoY %", "D.Rate 3m"]
        _apply_header(ws, headers2, row=ws.max_row + 1)

        import numpy as _np
        macro_raw = clf._macro if hasattr(clf, '_macro') else None
        macro_extra = macro_raw.ffill() if macro_raw is not None else None

        def _v(row, col, mult=1, fmt=".1f"):
            """Obtiene valor de macro_df formateado, N/D si no disponible."""
            v = row.get(col) if hasattr(row, 'get') else None
            if v is None:
                return "N/D"
            try:
                fv = float(v)
                if _np.isnan(fv):
                    return "N/D"
                return format(fv * mult, fmt)
            except Exception:
                return "N/D"

        recent = hist.iloc[-120:]
        for dt, row in recent.iterrows():
            r_idx = ws.max_row + 1
            mr = macro_extra.loc[dt] if (macro_extra is not None
                                          and dt in macro_extra.index) else None

            def _mv(col, mult=1, fmt=".2f"):
                if mr is None:
                    return "N/D"
                v = mr.get(col)
                if v is None:
                    return "N/D"
                try:
                    fv = float(v)
                    if _np.isnan(fv):
                        return "N/D"
                    # E-04 (FND-0492): a value carried forward from an earlier month (the source has not published this one) is marked '*'
                    return format(fv * mult, fmt) + ("*" if _is_imputed(macro_raw, dt, col) else "")
                except Exception:
                    return "N/D"

            vals = [
                dt.strftime("%Y-%m"),
                row["regime"],
                f"{row['weight_defensive']:.0%}",
                f"{row['weight_balanced']:.0%}",
                f"{row['weight_dynamic']:.0%}",
                _mv("ipc_yoy_avg", 100),
                _mv("cli_eu"),
                _mv("rate_deposit"),
                _mv("oil_yoy", 100, "+.1f"),
                _mv("m3_yoy"),
                _mv("rate_us"),
                _mv("rate_jp"),
                _mv("rate_cn"),
                _mv("copper_yoy", 1, "+.1f"),
                _mv("d_rate_3m"),
            ]
            for c_idx, val in enumerate(vals, 1):
                cell = ws.cell(r_idx, c_idx, val)
                cell.font = _font(size=9)
            bg, _ = REGIME_COLORS.get(row["regime"], ("FFFFFF", "000000"))
            ws.cell(r_idx, 2).fill = _fill(bg)

    # Barras de color condicional para columnas numericas en regimen
    from openpyxl.formatting.rule import DataBarRule
    start_row = 13
    end_row   = ws.max_row
    if end_row >= start_row:
        for col_n in range(6, 16):
            col_letter = get_column_letter(col_n)
            cell_range = f"{col_letter}{start_row}:{col_letter}{end_row}"
            rule = DataBarRule(start_type="min", start_value=0,
                               end_type="max", end_value=0,
                               color="638EC6")
            ws.conditional_formatting.add(cell_range, rule)

    # Nota sobre calidad de datos
    note_row = ws.max_row + 2
    ws.cell(note_row, 1,
            "(*) Tipo JP: serie IRSTCI01JPM156N (BoJ overnight). "
            "Tipo CN: INTDSRCNM193N (deposito), no refleja el LPR real "
            "(3.10% oct-2024, 3.00% may-2025). "
            "Un valor con '*' se arrastra (forward-fill) del ultimo mes publicado: la fuente no tiene dato de ese mes."
            ).font = _font(size=8, color="888780")
    ws.merge_cells(f"A{note_row}:{get_column_letter(15)}{note_row}")
    # E-04 (FND-0492): the as-of date of every column, so a carried-forward tail is visible without reading every '*'
    if hasattr(clf, "_macro"):
        ws.cell(note_row + 1, 1, "Ultimo mes publicado por columna: " + "; ".join(
            f"{label} {asof}" for label, asof in macro_as_of(clf._macro, REGIMEN_SHEET_COLUMNS))).font = _font(size=8, color="888780")
        ws.merge_cells(f"A{note_row + 1}:{get_column_letter(15)}{note_row + 1}")

    _autofit(ws)


# ------------------------------------------------------------------------------------------------------------------
# 3_Backtesting (FND-0469): the POINT-IN-TIME backtest. Figures and gates: proyecto3/src/backtest_report.py (pure).
# ------------------------------------------------------------------------------------------------------------------
_BT_HEADERS = ["Regimen (al inicio de la ventana)", "Ventanas 12m", "Sin solape", "Cartera 12m", "Pool sin costes", "Pool con costes",
               "Exceso vs pool (pp)", "Hit vs pool", "Cobertura NAV", "N obj. realizado", "IPC+M3 realizado", "Exceso vs realizado (pp)", "Hit realizado",
               "IPC+M3 conocido en t", "Exceso vs conocido (pp)", "Hit conocido"]
# E-08 (FND-0492): ONE unit in the sheet -- every return, excess and share is stored as a FRACTION (the excess columns were stored x100 in
# pp next to fractions: 0.0204 beside 1.28). The excess shows as a signed percentage under a '(pp)' header.
_PCT, _SIGNED_PP, _SHARE = "0.0%", "+0.0%;-0.0%", "0%"
# (summary key, number format, factor) per column after the regime label; None format = plain count; the factor is 1 everywhere (one unit)
_BT_COLUMNS = [("n", None, 1), ("n_nonoverlap", None, 1), ("ret", _PCT, 1), ("pool_free", _PCT, 1), ("pool_costed", _PCT, 1),
               ("excess_pool", _SIGNED_PP, 1), ("hit_pool", _SHARE, 1), ("coverage", _SHARE, 1), ("n_realised", None, 1), ("real_target", _PCT, 1),
               ("real_excess", _SIGNED_PP, 1), ("real_hit", _SHARE, 1), ("known_target", _PCT, 1), ("known_excess", _SIGNED_PP, 1), ("known_hit", _SHARE, 1)]


def _scenario_weights(conn, scenario_id) -> dict:
    return {r[0]: float(r[1]) for r in conn.execute(
        "SELECT isin, SUM(weight) FROM portfolio_weights WHERE scenario_id = %s GROUP BY isin", (scenario_id,)).fetchall()}


def _run_backtest(conn, scenario_id, score_version: str = "v1") -> dict:
    """Run the point-in-time backtest and everything the sheet prints. Any gate raises: a report with wrong figures is not written."""
    bt = Backtester.for_pit(conn, score_version=score_version)
    table = bt.run_pit(start_date=_btr.PIT_REPORT_START, use_cache=True, tx_cost_bps=_btr.PIT_REPORT_TX_COST_BPS)
    if table.empty:
        raise _btr.BacktestGateError("[GATE:BT_PIT_ENGINE] the point-in-time backtest returned no month")
    run, ctx = bt.last_pit_run, bt.last_pit_context
    inputs = ctx["inputs"]
    data_end = last_complete_month_end(inputs.nav.index.max())
    pool = _btr.pool_costed(run.scores, ctx["hist"], inputs.nav, inputs.rate, table.index, ctx["max_stale_days"])
    _btr.check_pool_parity(table, pool)                                # Case 1: 'Pool sin costes' and 'Pool con costes' are one pool
    unlagged = RegimeClassifier(conn)                                  # no publication lags: what was REALISED over each window
    realised_end = _btr.last_common_month(unlagged._macro)
    realised = _btr.realised_objective(unlagged.absolute_target_annual(), table.index, realised_end)
    summary = _btr.build_summary(table, pool["ret_12m"], realised, data_end, realised_end)
    chain = _btr.chain_statistics(table, pool["net_1m"], _shared_config.PORTFOLIO_NET_BAND_DD_CAP)
    weights = _scenario_weights(conn, scenario_id)
    overlap = _btr.selection_overlap(run.scores, inputs.attrs, ctx["hist"], inputs.fx_exposed, weights, twins=inputs.twins) if weights else None
    return {"summary": summary, "chain": chain, "overlap": overlap, "verdict": _btr.verdict(summary, chain),
            "table": table.assign(pool_costed_12m=pool["ret_12m"], pool_net_1m=pool["net_1m"], realised_12m=realised),
            "survivors": _btr.survivorship(inputs.nav, data_end, ctx["max_stale_days"]),
            "run": {"cache_hits": run.cache_hits, "timings": run.timings, "nav_last": str(inputs.nav.index.max().date())}}


def _backtest_notes(survivors: dict) -> list:
    lag = REGIME_PUBLICATION_LAG_MONTHS.get("ipc_index", 0)
    return [
        "LIMITES (leer antes de decidir):",
        f"- SESGO DE SUPERVIVENCIA: de {survivors['funds']} fondos con NAV solo {survivors['ended']} dejan de publicar en todo el historico; los desaparecidos "
        "casi no estan. Las rentabilidades pasadas y los aciertos frente al objetivo estan favorecidos, en una medida no cuantificada.",
        "- Atributos del fondo (naturaleza, gestora, estado KIID) de HOY; el modelo se diseno conociendo este mismo historico.",
        "- Las puntuaciones se recalculan en cada mes con la configuracion ACTUAL del scorer.",
        f"- No es identico a produccion: IPC con {lag} meses de retraso y ordena tambien contra los fondos retirados (ver la linea de "
        f"coincidencia con el escenario). La persistencia exige {MIN_NAV_PERSIST} meses de historia, como en produccion.",
        f"- Costes: {_btr.PIT_REPORT_TX_COST_BPS:.0f} pb por lado; por ventana, una vez a la entrada; en la serie encadenada, por rotacion real.",
        "- El regimen de una ventana es el de su inicio; los 12 meses pueden cruzar otros. 2_Regimen usa etiquetas sin retraso y puede diferir.",
        "- Un fondo que desaparece dentro de una ventana deja su peso en liquidez (esa caida no se registra).",
        "- Muestra efectiva: estimacion de Bartlett sobre ventanas solapadas; no tiene por que coincidir con 'Sin solape'.",
        "- 'Sin solape' cuenta las ventanas que se pueden elegir sin que compartan ningun mes (desde la primera, inicios separados 12 meses o mas; "
        "en un regimen con meses salteados no es 'Ventanas 12m' / 12). Las medias de la tabla usan TODAS las ventanas, solapadas: no son independientes.",
        "- Unidades: todas las cifras son fracciones mostradas como %; las columnas '(pp)' son diferencias de rentabilidad en puntos porcentuales.",
    ]


def _build_backtesting(ws, conn, scenario_id=None, score_version: str = "v1"):
    """Hoja 3 -- backtest point-in-time (FND-0469). Devuelve lo necesario para guardar la tabla y el manifiesto junto al informe."""
    ws.sheet_view.showGridLines = False
    res = _run_backtest(conn, scenario_id, score_version)
    summary, chain, cov = res["summary"], res["chain"], res["summary"].coverage

    n_cols = len(_BT_HEADERS)
    ws.merge_cells(f"A1:{get_column_letter(n_cols)}1")
    ws["A1"] = (f"BACKTESTING POINT-IN-TIME -- ventanas de 12 meses con inicio {cov['first']:%Y-%m} a {cov['last_start']:%Y-%m}")
    ws["A1"].font = TITLE_FONT
    ws["A1"].fill = TITLE_FILL
    ws["A1"].alignment = _center()

    def line(row, text, bold=False, color="000000"):
        ws.cell(row, 1, text).font = _font(bold=bold, size=10, color=color)

    row = 3
    for text in res["verdict"]:
        line(row, text, bold=True)
        row += 1
    ov = res["overlap"]
    if ov:
        line(row, f"Coincidencia con el escenario informado: el motor point-in-time selecciona a {ov['as_of']:%Y-%m-%d} "
                  f"{ov['common']} de sus {ov['scenario_funds']} fondos ({ov['weight']:.0%} del peso).", bold=True, color="721C24")
        row += 1

    header_row = row + 1
    _apply_header(ws, _BT_HEADERS, row=header_row)
    for r_idx, data in enumerate(summary.rows, header_row + 1):
        label = data["regime"]
        ws.cell(r_idx, 1, label).font = _font(size=10, bold=label == "GLOBAL")
        if label in REGIME_COLORS:
            ws.cell(r_idx, 1).fill = _fill(REGIME_COLORS[label][0])
        for c_idx, (key, fmt, factor) in enumerate(_BT_COLUMNS, 2):
            value = data.get(key)
            cell = ws.cell(r_idx, c_idx, NA_TEXT if _is_na(value) else (value if fmt is None else float(value) * factor))
            cell.font = _font(size=10, bold=label == "GLOBAL")
            if not _is_na(value) and fmt:
                cell.number_format = fmt

    row = header_row + len(summary.rows) + 1
    line(row, f"Cobertura: {cov['evaluated']} de {cov['months']} meses evaluados; {cov['excluded_tail']} excluidos al final (su ventana de 12 meses aun no "
              f"ha terminado, datos hasta {cov['data_end']:%Y-%m}); objetivo realizado en {cov['realised_months']} (IPC/M3 hasta {cov['realised_end']:%Y-%m}); "
              f"{cov['months_no_window_data']} ventanas con algun fondo sin NAV (su peso en liquidez).")
    line(row + 1, f"Muestra efectiva (GLOBAL, de {cov['evaluated']} ventanas solapadas): cartera {summary.n_eff['ret']:.0f}, "
                  f"exceso vs pool {summary.n_eff['excess_pool']:.0f}, exceso vs objetivo realizado {summary.n_eff['excess_real']:.0f}.")

    row += 3
    line(row, "SERIE ENCADENADA A 1 MES (sin solape; neta de la rotacion real; Sharpe = exceso sobre la liquidez)", bold=True)
    _apply_header(ws, ["Serie", "Rent. anual", "Volatilidad", "Sharpe", "Max drawdown", "Meses"], row=row + 1)
    for r_idx, (name, s) in enumerate((("Cartera", chain["portfolio"]), ("Pool con costes", chain["pool"])), row + 2):
        for c_idx, (value, fmt) in enumerate(((name, None), (s["ann_return"], _PCT), (s["ann_vol"], _PCT), (s["sharpe"], "0.00"),
                                              (s["max_drawdown"], _PCT), (s["n_months"], None)), 1):
            cell = ws.cell(r_idx, c_idx, NA_TEXT if _is_na(value) else value)     # a flat series has no Sharpe: N/D, never 'nan'
            cell.font = _font(size=10)
            if fmt and not _is_na(value):
                cell.number_format = fmt
    d = chain["sharpe_diff"]
    row += 4
    line(row, f"Diferencia de Sharpe cartera - pool: {d['diff']:+.2f} (IC 90 %: {d['ci_low']:+.2f} a {d['ci_high']:+.2f}; "
              f"{d['prob_a_better']:.0%} de los remuestreos a favor de la cartera; muestra efectiva {chain['n_eff']:.0f} meses).")
    breach = chain["dd_probability"]
    line(row + 1, f"Probabilidad de superar un drawdown de -{chain['dd_cap']:.0%} en 36 meses (remuestreo por bloques): "
                  + _txt(breach, "{:.0%}") + ".")
    row += 3
    for text in _backtest_notes(res["survivors"]):
        line(row, text, color="888780")
        row += 1

    ws.column_dimensions["A"].width = 38
    for c_idx in range(2, n_cols + 1):
        ws.column_dimensions[get_column_letter(c_idx)].width = 14
    return res


def cover_backtest_text(chain: dict, bps: float, basis: str) -> str:
    """FND-0492, pure: the cover's line on the chained point-in-time backtest (net of its real rotation) against the costed matched pool."""
    p, q, d = chain["portfolio"], chain["pool"], chain["sharpe_diff"]

    def _one(s):
        return f"{_txt(s['ann_return'], '{:.2%}')} anual, Sharpe {_txt(s['sharpe'], '{:.2f}')}, MaxDD {_txt(s['max_drawdown'], '{:.1%}')}"
    return (f"cartera {_one(p)} | pool con costes {_one(q)} | dif. Sharpe {d['diff']:+.2f} (IC 90 %: {d['ci_low']:+.2f} a {d['ci_high']:+.2f}); "
            f"rotacion a {bps:.0f} pb por lado, supuesto plano ({basis})")


def _append_cover_backtest(ws0, res) -> None:
    """Writes the backtest line under the cover's last row (the cover is built before 3_Backtesting runs)."""
    if not res or "chain" not in res:
        return
    row = ws0.max_row + 2
    ws0.cell(row, 1, "BACKTEST PIT NETO vs POOL (serie encadenada 1M)").font = _font(bold=True, size=10)
    ws0.cell(row, 2, cover_backtest_text(res["chain"], _btr.PIT_REPORT_TX_COST_BPS, _metric_labels.net_estimate_basis())).font = _font(size=10)


def _save_backtest_evidence(report_path: Path, res: dict, scenario_id) -> None:
    """The month-by-month table and a manifest beside the report, so every figure of 3_Backtesting can be traced (never *.xlsx: the monthly task looks for those)."""
    from shared.governance.run_identity import build_identity
    res["table"].to_csv(report_path.with_name(report_path.stem + "_backtest.csv"))
    cov = res["summary"].coverage
    manifest = {"scenario_id": scenario_id, "generated": date.today().isoformat(), "build_identity": build_identity(),
                "engine": "point_in_time", "survivors": res["survivors"], "start": _btr.PIT_REPORT_START, "tx_cost_bps": _btr.PIT_REPORT_TX_COST_BPS,
                "coverage": {k: (str(v) if hasattr(v, "year") else v) for k, v in cov.items()}, "run": res["run"],
                "overlap": None if res["overlap"] is None else {**res["overlap"], "as_of": str(res["overlap"]["as_of"].date())},
                "gates_passed": ["BT_PIT_ENGINE", "BT_REGIME_COVERAGE", "BT_SAMPLE_PARITY", "BT_TARGET"]}
    report_path.with_name(report_path.stem + "_backtest_manifest.json").write_text(json.dumps(manifest, indent=2, default=str), encoding="utf-8")


def _rotation_plan_from_notes(notes_json) -> list[dict] | None:
    """rotation_plan guardado en portfolio_scenarios.notes (lo escribe PortfolioBuilder.build
    cuando ROTATION_COST_GATE_ENABLED y hay cartera previa). None si no hay plan persistido."""
    try:
        notes = json.loads(notes_json) if notes_json else {}
    except (TypeError, ValueError):
        return None
    plan = notes.get("rotation_plan") if isinstance(notes, dict) else None
    return plan if isinstance(plan, list) else None


def _build_rotacion(ws, conn, scenario_id):
    """Hoja 4 -- Plan de rotacion del escenario (FND-0155).

    Solo LEE el plan que el constructor persistio en el escenario: recalcularlo aqui podria
    diverger de lo que de verdad se construyo. Sin plan (filtro de rotacion desactivado o sin
    cartera previa) la hoja lo dice en vez de quedar vacia sin explicacion.
    """
    ws.sheet_view.showGridLines = False
    ws.merge_cells(f"A1:{get_column_letter(7)}1")
    ws["A1"] = f"ROTACION  |  Escenario: {scenario_id}"
    ws["A1"].font = TITLE_FONT
    ws["A1"].fill = TITLE_FILL
    ws["A1"].alignment = _center()

    row = conn.execute(
        "SELECT notes FROM portfolio_scenarios WHERE scenario_id = %s", (scenario_id,)
    ).fetchone()
    plan = _rotation_plan_from_notes(row[0] if row else None)
    if not plan:
        ws.cell(3, 1, "Sin plan de rotacion persistido para este escenario (filtro de coste de "
                      "rotacion desactivado o no habia cartera previa).").font = _font(size=10, color="888780")
        ws.column_dimensions["A"].width = 100
        return

    isins = sorted({op[k] for op in plan for k in ("isin_out", "isin_in") if op.get(k)})
    names = dict(conn.execute(
        "SELECT ISIN, Fund_Name FROM fund_master WHERE ISIN = ANY(%s)", (isins,)).fetchall())

    headers = ["Sub-cartera", "Sale", "Entra", "Recomendada", "Coste est. %", "Razon"]
    _apply_header(ws, headers, row=3)
    for op in sorted(plan, key=lambda o: (o.get("subportfolio") or "", o.get("isin_out") or "")):
        out_, in_ = op.get("isin_out"), op.get("isin_in")
        cost = op.get("coste_est")
        vals = [
            op.get("subportfolio"),
            f"{out_} {names.get(out_, '')}".strip() if out_ else "",
            f"{in_} {names.get(in_, '')}".strip() if in_ else "--",
            "Si" if op.get("recomendar") else "No (se mantiene el titular)",
            _txt(cost, "{:.2f}%", 100),                   # Case 3 rule: a missing (or NaN) estimate is N/D, never '' or 'nan%'
            op.get("razon") or "",
        ]
        r_idx = ws.max_row + 1
        for c_idx, val in enumerate(vals, 1):
            ws.cell(r_idx, c_idx, val).font = _font(size=10)
    _autofit(ws)


# ============================================================
# Generador principal
# ============================================================


MACRO_SHEET_MONTHS = 36
NO_DATA_TEXT = "SIN DATO"


def macro_calendar(df: pd.DataFrame, months: int = MACRO_SHEET_MONTHS) -> pd.DataFrame:
    """E-03 (FND-0492): one row per CALENDAR month between the first and the last value (a month the source did not publish is a row
    with no value), and MM3 / MM6 that need all their months: an average never spans a gap (the old rolling over rows averaged across
    it and printed the gap month as if it did not exist). The averages are taken before the cut, so the first rows shown have theirs.
    `df` has columns date, plot; returns date, plot, mm3, mm6 (the last `months` calendar months)."""
    s = df.dropna(subset=["plot"]).assign(m=lambda d: d["date"].dt.to_period("M")).groupby("m")["plot"].last()
    if s.empty:
        return pd.DataFrame(columns=["date", "plot", "mm3", "mm6"])
    s = s.reindex(pd.period_range(s.index.min(), s.index.max(), freq="M")).astype(float)
    out = pd.DataFrame({"date": s.index.to_timestamp(), "plot": s.values,
                        "mm3": s.rolling(3).mean().values, "mm6": s.rolling(6).mean().values})
    return out.tail(months).reset_index(drop=True)


def trend_state(val, mm3, mm6) -> str:
    """E-05 (FND-0492): SUB / BAJ / PLANO (equal averages at the 2 decimals shown were printed as BAJ), SIN DATO on a gap month,
    N/D while an average is not computable."""
    if val is None:
        return NO_DATA_TEXT
    if mm3 is None or mm6 is None:
        return NA_TEXT
    if abs(mm3 - mm6) < 0.005:
        return "PLANO"
    return "SUB" if mm3 > mm6 else "BAJ"


def _build_macro_indicadores(ws, conn):
    """Hoja 4 — Indicadores macro: ultimos 36 meses con MM3 y MM6."""
    ws.sheet_view.showGridLines = False

    ws.merge_cells(f"A1:{get_column_letter(12)}1")
    ws["A1"] = "INDICADORES MACRO -- Evolucion 36 meses con medias moviles MM3 y MM6 (meses sin dato: SIN DATO)"
    ws["A1"].font = TITLE_FONT
    ws["A1"].fill = TITLE_FILL
    ws["A1"].alignment = _center()

    # Cargar datos macro de los ultimos 36 meses
    import pandas as _pd
    import numpy as _np

    indicadores = [
        ("ipc_index",    "ES",     "IPC Espana",        "YoY %",  True,  100),
        ("ipc_index",    "EU",     "IPC Eurozona",       "YoY %",  True,  100),
        ("m3_yoy",       "EU",     "M3 Eurozona",        "% YoY",  False, 1),
        ("rate_deposit", "EU",     "Tipo deposito BCE",  "%",      False, 1),
        ("rate_policy",  "US",     "Fed Funds",          "%",      False, 1),
        ("rate_policy",  "JP",     "Tipo BoJ",           "%",      False, 1),
        ("oil_wti",      "GLOBAL", "Petroleo WTI",       "YoY %",  True,  1),
        ("copper",       "GLOBAL", "Cobre",              "YoY %",  True,  1),
        ("cli",          "EU",     "CLI Alemania (proxy zona euro)", "Indice", False, 1),
        ("cli",          "US",     "CLI EEUU",           "Indice", False, 1),
        ("unemployment", "US",     "Desempleo EEUU",     "%",      False, 1),
    ]

    row_offset = 3

    _ph_macro = "%s"
    for indicator, geography, label, unit, calc_yoy, mult in indicadores:
        rows_db = conn.execute(f"""
            SELECT date, value FROM series_macro
            WHERE indicator={_ph_macro} AND geography={_ph_macro}
            ORDER BY date DESC LIMIT 132
        """, (indicator, geography)).fetchall()

        if not rows_db:
            continue

        df = _pd.DataFrame(rows_db, columns=["date","value"])
        df["date"]  = _pd.to_datetime(df["date"])
        df["value"] = df["value"].astype(float)
        df = df.sort_values("date").tail(120)

        if calc_yoy and len(df) >= 13:
            # Case 3 / FND-0471 F13: the base 12 CALENDAR months earlier (shared.objective.yoy_by_date, the classifier's own yoy),
            # never 12 rows back (a missing month re-based every later value on the wrong month)
            yoy = _yoy_by_date(df.set_index("date")["value"])
            df["plot"] = (df["date"] + _pd.offsets.MonthEnd(0)).map(yoy).astype(float) * 100
        else:
            df["plot"] = df["value"] * mult

        df = macro_calendar(df)
        if df.empty:
            continue

        # Cabecera del indicador
        r_title = row_offset
        ws.cell(r_title, 1, f"{label} ({unit})").font = _font(bold=True, size=10)
        ws.cell(r_title, 1).fill = _fill("E6F1FB")

        headers = ["Fecha", "Valor", "MM3", "MM6", "Tendencia"]
        for c, h in enumerate(headers, 1):
            ws.cell(r_title+1, c, h).font = _font(bold=True, size=9)
            ws.cell(r_title+1, c).fill = _fill("457B9D")

        # Datos: los ultimos MACRO_SHEET_MONTHS meses de calendario (macro_calendar)
        recent = df
        for _, drow in recent.iterrows():
            r_idx = ws.max_row + 1 if ws.max_row >= r_title+1 else r_title+2
            r_idx = ws.max_row + 1

            val  = None if _is_na(drow["plot"]) else round(float(drow["plot"]), 2)     # E-03: a gap month stays blank (chart data)
            mm3  = None if _is_na(drow["mm3"]) else round(float(drow["mm3"]), 2)
            mm6  = None if _is_na(drow["mm6"]) else round(float(drow["mm6"]), 2)

            tendencia = trend_state(val, mm3, mm6)
            trend_fill = {"SUB": _fill("D4EDDA"), "BAJ": _fill("F8D7DA"), "PLANO": _fill("E2E3E5")}.get(tendencia)

            ws.cell(r_idx, 1, drow["date"].strftime("%Y-%m")).font = _font(size=9)
            ws.cell(r_idx, 2, val).font = _font(size=9)
            ws.cell(r_idx, 3, mm3).font = _font(size=9)
            ws.cell(r_idx, 4, mm6).font = _font(size=9)
            tend_cell = ws.cell(r_idx, 5, tendencia)
            tend_cell.font = _font(size=9)
            if trend_fill:
                tend_cell.fill = trend_fill

        # Grafico desde columna G
        try:
            from openpyxl.chart import LineChart, Reference
            chart = LineChart()
            chart.title  = label
            chart.style    = 2
            chart.height   = 14   # relacion 3:4 visual (altura:anchura)
            chart.width    = 36   # hasta columna V aprox
            chart.grouping = "standard"
            # Eliminar borde exterior del area de trazado
            try:
                from openpyxl.drawing.fill import NoFill
                chart.plot_area.spPr = None
            except Exception:
                pass

            data_start = r_title + 2
            data_end   = ws.max_row
            if data_end > data_start + 3:
                for col_n, color, serie_title in [
                    (2, "1F77B4", "Valor"),
                    (3, "FF7F0E", "MM3"),
                    (4, "2CA02C", "MM6"),
                ]:
                    ref = Reference(ws, min_col=col_n, min_row=data_start,
                                    max_row=data_end)
                    chart.add_data(ref, titles_from_data=False)
                    idx_s = col_n - 2
                    # Inicializar SeriesLabel antes de asignar .v
                    if chart.series[idx_s].title is None:
                        from openpyxl.chart.series import SeriesLabel as _SL
                        chart.series[idx_s].title = _SL()
                    chart.series[idx_s].title.v = serie_title
                    chart.series[idx_s].graphicalProperties.line.solidFill = color
                    chart.series[idx_s].graphicalProperties.line.width = 18000

                dates_ref = Reference(ws, min_col=1, min_row=data_start,
                                      max_row=data_end)
                chart.set_categories(dates_ref)
                ws.add_chart(chart, f"G{r_title + 2}")
        except Exception:
            pass

        row_offset = ws.max_row + 2

    _autofit(ws)


# ============================================================
# Generator invariants (FND-0492 Phase 1a): checked on the built workbook BEFORE it is saved; a violation raises and no file is written
# ============================================================
class ReportInvariantError(RuntimeError):
    """[GATE:REPORT_INVARIANT]: the built workbook breaks a structural rule of the report."""


# 1_Cartera headers that are identity or plain text (not a metric): no legend line needed
_PLAIN_HEADERS = {"Sub-cartera", "ISIN", "Nombre", "Naturaleza", "Gestora", "Moneda", "Cobertura", "Geografia", "SRRI KIID", "Calidad P1"}
_CASH_TOLERANCE = 1e-4


def _is_number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _table_rows(ws, header_row: int, key_col: int = 1):
    """The data rows under `header_row`, up to the first row whose `key_col` is empty."""
    r = header_row + 1
    while r <= ws.max_row and ws.cell(r, key_col).value not in (None, ""):
        yield r
        r += 1


def _format_problems(ws, sheet: str, header_row: int, rows: list, percent_headers: bool) -> list:
    """One number format per column; with `percent_headers`, a header carrying '%' holds fractions shown with a % format and no other column
    does (a percent-unit number next to a fraction was the E-08 defect)."""
    out = []
    for col in range(1, ws.max_column + 1):
        header = ws.cell(header_row, col).value
        fmts = {ws.cell(r, col).number_format for r in rows if _is_number(ws.cell(r, col).value)}
        if len(fmts) > 1:
            out.append(f"{sheet} '{header}': varios formatos {sorted(fmts)}")
        if percent_headers and fmts and header:
            is_pct = "%" in str(header)
            if is_pct != all("%" in f for f in fmts):
                out.append(f"{sheet} '{header}': {'cabecera %' if is_pct else 'cabecera sin %'} con formato {sorted(fmts)}")
    return out


def check_invariants(wb, scenario_weights: dict, declared_cash: float) -> None:
    """Raise ReportInvariantError listing every violation (at most 10 in the message):
      - unique holding identity: one 1_Cartera row per ISIN, and exactly the scenario's ISINs;
      - aggregate coverage: the scenario's weights plus its declared cash add up to 1;
      - label <-> series: every metric header of 1_Cartera has its line in the legend (shared/metric_labels.py);
      - one unit per sheet: one number format per column in 1_Cartera and in the 3_Backtesting regime table, and '%' headers hold fractions.
    The per-period span invariant and the independent closed-month re-derivation land with the closed-month window (FND-0492 S3): on the current
    rolling window (A1) they would refuse every report."""
    problems = []
    ws = wb["1_Cartera"]
    headers = [c.value for c in ws[2]]
    rows = list(_table_rows(ws, 2, key_col=2))
    isins = [ws.cell(r, 2).value for r in rows]
    repeated = sorted({i for i in isins if isins.count(i) > 1})
    if repeated:
        problems.append(f"1_Cartera: ISIN repetido {repeated}")
    if sorted(set(isins)) != sorted(scenario_weights):
        problems.append(f"1_Cartera: {len(set(isins))} ISIN en la hoja frente a {len(scenario_weights)} en el escenario")
    total = sum(scenario_weights.values()) + float(declared_cash or 0.0)
    if abs(total - 1.0) > _CASH_TOLERANCE:
        problems.append(f"cobertura: pesos + liquidez declarada = {total:.6f}, no 1")
    legend = {line.split(": ", 1)[0] for line in _metric_labels.legend_lines()}
    unlabelled = [h for h in headers if h and h not in _PLAIN_HEADERS and h not in legend]
    if unlabelled:
        problems.append(f"1_Cartera: cabeceras sin leyenda {unlabelled}")
    problems += _format_problems(ws, "1_Cartera", 2, rows, percent_headers=True)
    if "3_Backtesting" in wb.sheetnames:
        ws3 = wb["3_Backtesting"]
        hdr = next((r for r in range(1, ws3.max_row + 1) if ws3.cell(r, 1).value == _BT_HEADERS[0]), None)
        if hdr is None:
            problems.append("3_Backtesting: falta la tabla por regimen")
        else:
            problems += _format_problems(ws3, "3_Backtesting", hdr, list(_table_rows(ws3, hdr)), percent_headers=False)
    if problems:
        raise ReportInvariantError(f"[GATE:REPORT_INVARIANT] {len(problems)} violacion(es): " + "; ".join(problems[:10]))


DRAFTS_SUBDIR = "borradores"               # informes de escenarios que no estan en PRODUCCION (borradores, --scenario)


def generate_report(
    conn: "psycopg.Connection",
    output_dir: str | None = None,
    scenario_id: str | None = None,
    score_version: str = "v1",
) -> Path:
    """
    Genera el informe mensual completo en Excel.

    scenario_id=None informa el escenario en PRODUCCION; sin el, o sin ciclo de vida instalado, lanza
    scenario_lifecycle.NoProductionScenario (nunca recurre a "el mas reciente" ni a un id fijo: el defecto que llevo
    el informe de 2026-10-11 a presentar la cartera de marzo). Un escenario explicito que no esta en PRODUCCION se informa
    con el aviso NO PRODUCCION, un fichero distinto y la subcarpeta `borradores` del directorio de salida (nunca junto al
    informe oficial).

    El informe queda SELLADO (FND-0492, proyecto3/src/report_seal.py): el manifiesto guarda el sha256 del libro y de la tabla mensual y los
    ficheros quedan de solo lectura. Un informe del mismo nombre solo se sustituye si su sello verifica MATCH; uno ALTERED o UNSEALED
    hace fallar la generacion antes de construir (cuarentena primero: scripts/audit/p3/report_integrity.py --quarantine).

    Devuelve la ruta del fichero generado.
    """
    scenario_id, is_production = _lifecycle.resolve_report_scenario(conn, scenario_id)
    today      = date.today().strftime("%Y%m%d")
    filename   = (f"informe_cartera_{today}.xlsx" if is_production
                  else f"informe_cartera_{today}_{scenario_id}.xlsx")
    if output_dir is None:
        output_dir = str(_DEFAULT_REPORTS_DIR)
    if not is_production:                      # un informe NO PRODUCCION no se guarda junto al oficial: subcarpeta aparte
        output_dir = str(Path(output_dir) / DRAFTS_SUBDIR)
    output_path = Path(output_dir) / filename
    Path(output_dir).mkdir(parents=True, exist_ok=True)
    _report_seal.prepare_overwrite(output_path)   # FND-0492: replaces only a MATCH report; an edited or unsealed one is quarantined first (raises before building)

    clf = RegimeClassifier(conn)

    wb = Workbook()
    wb.remove(wb.active)  # eliminar hoja por defecto

    print("Generando informe mensual...")

    ws0 = wb.create_sheet("0_Portada")
    _build_portada(ws0, conn, clf, scenario_id, is_production)
    print("  0_Portada OK")

    ws1 = wb.create_sheet("1_Cartera")
    _build_cartera(ws1, conn, scenario_id)
    print("  1_Cartera OK")

    ws2 = wb.create_sheet("2_Regimen")
    _build_regimen(ws2, clf)
    print("  2_Regimen OK")

    ws3 = wb.create_sheet("3_Backtesting")
    backtest = _build_backtesting(ws3, conn, scenario_id, score_version)
    _append_cover_backtest(ws0, backtest)    # FND-0492 exit metric: the backtest net of costs against the costed matched pool, on the cover
    print("  3_Backtesting OK")

    ws4 = wb.create_sheet("4_Rotacion")
    _build_rotacion(ws4, conn, scenario_id)
    print("  4_Rotacion OK")

    ws5 = wb.create_sheet("5_Macro_Indicadores")
    _build_macro_indicadores(ws5, conn)
    print("  5_Macro_Indicadores OK")

    # FND-0492: the structural invariants on the built workbook; a violation raises here and nothing is written
    check_invariants(wb, _scenario_weights(conn, scenario_id), _lifecycle.declared_cash(conn, scenario_id))
    wb.save(output_path)
    if backtest:
        _save_backtest_evidence(output_path, backtest, scenario_id)
    seal = _report_seal.seal(output_path, scenario_id)   # FND-0492: after the LAST write; the files become read-only
    print(f"\nInforme generado: {output_path} (sellado, sha256 {seal['xlsx_sha256'][:12]})")
    return output_path
