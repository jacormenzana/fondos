# proyecto2/src/analysis/export_metrics.py
# -*- coding: utf-8 -*-
"""
Exportacion de metricas P2 a Excel: diagnostico analitico y auditoria cuantitativa (FND-0504).

ROL (owner, ruling 1, 2026-12-15): el informe P2 es un diagnostico para el analista. La seleccion de
cartera es exclusiva de P3; este libro no aplica umbrales de seleccion propios (ruling 3: 7_Candidatos
retirada).

Reglas del contenido (slice 1 de FND-0504, decision record doc/backlog/PKG_P2_REPORT_AUDIT.md):
  R1  Universo: toda hoja lee solo fondos con in_current_universe = 1; los demas van a 13_Fuera_Universo.
  R2  Cursor de fila explicito: ninguna hoja escribe despues de ws.append([]) leyendo ws.max_row.
  R3  Una base por fila (ruling 2): todo es NOMINAL salvo la hoja 3b_Preservacion, que muestra, etiquetadas,
      la rentabilidad real (IPC) almacenada y el margen frente a IPC+M3+2 %. La base va en la cabecera.
  R4  Ranking solo con historia y NAV recientes: >= RANK_MIN_MONTHS meses y ultimo NAV a <= RANK_MAX_NAV_AGE_DAYS
      dias; el resto se lista aparte, sin posicion, con el motivo.
  R6  Valores sin redondear en la celda; el redondeo es solo de formato (number_format).
  R18 Puerta de contenido: tras construir el libro se comprueba (universo, cubos SRRI, base unica, historia,
      reconciliacion de una muestra contra la base de datos, unicidad de claves, orden respecto a la
      auditoria P2). La portada muestra VERIFICADO o NO VERIFICADO; el resultado va tambien a un JSON junto
      al Excel. Con --strict-gate un libro NO VERIFICADO sale con RC 3.

Todas las hojas se construyen desde dos lecturas estaticas (el universo y un panel de fund_metrics) y se
pivotan en Python: ninguna consulta se arma por concatenacion de texto.

Uso:
    cd c:/desarrollo/fondos
    python -m proyecto2.src.analysis.export_metrics
    python -m proyecto2.src.analysis.export_metrics --output informes/
    python -m proyecto2.src.analysis.export_metrics --min-fondos 2500 --strict-gate
"""

import argparse
import json
import random
import re
import sys
import time
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Callable, Optional

import openpyxl
import pandas as pd
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

_P2_SRC = Path(__file__).resolve().parent.parent.parent  # proyecto2/
_ROOT   = _P2_SRC.parent                                  # c:/desarrollo/fondos
sys.path.insert(0, str(_ROOT))
sys.path.insert(0, str(_P2_SRC))

from shared import objective as _objective
from shared.annualization import by_dates_enabled, dense_equivalent_points, month_ordinals, years_spanned
from shared.config import (
    CRISIS_WINDOWS, FX_CONTRIBUTION_PP_LIMIT, MIN_NAV_MACRO, P3_FUND_NAV_MAX_AGE_DAYS, P3_FUND_NAV_MIN_COVERAGE,
    PORTFOLIO_NET_BAND_DD_CAP, REPORT_DIRS, SCHEMA_VERSION,
)
from shared.db import get_connection
from shared.schema_checks import assert_schema_alignment

# ============================================================
# Reglas del informe (FND-0504 slice 1)
# ============================================================

# R4: historia minima y frescura del NAV para ocupar posicion en un ranking. Constantes existentes, ningun
# umbral nuevo: 36 meses es la historia minima de la regresion macro (MIN_NAV_MACRO) y 60 dias la antiguedad
# maxima del NAV mensual que ya usan el informe de ciclo y P3 (P3_FUND_NAV_MAX_AGE_DAYS).
RANK_MIN_MONTHS: int = MIN_NAV_MACRO
RANK_MAX_NAV_AGE_DAYS: int = P3_FUND_NAV_MAX_AGE_DAYS
# R3 / ruling 2: un margen frente al objetivo solo se publica si el objetivo es conocido en esta fraccion de los
# meses de la ventana del fondo (la misma cobertura minima que P3 exige al NAV).
OBJECTIVE_MIN_COVERAGE: float = P3_FUND_NAV_MIN_COVERAGE
# R18: filas por hoja que la puerta reconcilia contra la base de datos.
RECON_SAMPLE: int = 50
GATE_RC: int = 3

VERIFIED = "VERIFICADO"
UNVERIFIED = "NO VERIFICADO"

_ISIN_RE = re.compile(r"^[A-Z]{2}[A-Z0-9]{9}[0-9]$")

# ============================================================
# Estilos
# ============================================================

FONT_NAME = "Arial"
FONT_SIZE = 9


def _font(bold=False, color="000000", size=FONT_SIZE):
    return Font(name=FONT_NAME, size=size, bold=bold, color=color)


def _fill(hex_color):
    return PatternFill("solid", fgColor=hex_color)


HEADER_FILL  = _fill("404040")
HEADER_FONT  = _font(bold=True, color="FFFFFF")
TITLE_FILL   = _fill("1F3864")
TITLE_FONT   = _font(bold=True, color="FFFFFF", size=11)
SECTION_FILL = _fill("D6E4F0")
SECTION_FONT = _font(bold=True, color="1F3864")

GREEN_FILL  = _fill("C6EFCE")
GREEN_FONT  = _font(color="276221")
RED_FILL    = _fill("FFC7CE")
RED_FONT    = _font(color="9C0006")
AMBER_FILL  = _fill("FFEB9C")
AMBER_FONT  = _font(color="9C5700")

SRRI_COLORS = {
    1: ("E2EFDA", "375623"),
    2: ("E2EFDA", "375623"),
    3: ("E2EFDA", "375623"),
    4: ("FFEB9C", "9C5700"),
    5: ("FFEB9C", "9C5700"),
    6: ("FFC7CE", "9C0006"),
    7: ("FFC7CE", "9C0006"),
}

# ============================================================
# Especificacion de columnas (R3: la base de cada columna es un dato, no un literal en una consulta)
# ============================================================

_BASIS_SUFFIX = {"nom": " (nom.)", "real": " (real IPC)"}
# Hojas donde una columna real puede convivir con una nominal (ruling 2: el bloque de preservacion de capital).
PRESERVATION_SHEET = "3b_Preservacion"


@dataclass(frozen=True)
class Col:
    """Una columna del informe. `src`: un campo del universo ('isin', 'name', 'nature', 'gestora', 'srri_kiid',
    'currency', 'hedging'), 'meses' (filas de NAV del return_ann nominal), 'last_nav' (ultimo NAV), 'metric'
    (una fila de fund_metrics: metric / horizon / real_flag, multiplicada por `scale`) o 'derived' (calculada aqui
    a partir de columnas ya verificadas). `basis` = 'nom' | 'real' | None; la cabecera lleva su sufijo."""
    header: str
    src: str
    metric: Optional[str] = None
    horizon: str = "since_inception"
    real_flag: int = 0
    scale: float = 1.0
    fmt: Optional[str] = None
    basis: Optional[str] = None

    @property
    def label(self) -> str:
        return self.header + _BASIS_SUFFIX.get(self.basis, "")


def _m(header, metric, *, scale=1.0, fmt="0.00", basis=None, horizon="since_inception", real_flag=0) -> Col:
    return Col(header, "metric", metric, horizon, real_flag, scale, fmt, basis)


def _pct(header, metric, *, fmt="0.00", basis="nom", horizon="since_inception", real_flag=0) -> Col:
    return _m(header, metric, scale=100.0, fmt=fmt, basis=basis, horizon=horizon, real_flag=real_flag)


C_ISIN    = Col("ISIN", "isin")
C_NAME    = Col("Nombre", "name")
C_NATURE  = Col("Naturaleza", "nature")
C_GESTORA = Col("Gestora", "gestora")
C_SRRI    = _m("SRRI", "srri_nav", fmt="0")
C_MESES   = Col("Meses", "meses", fmt="0")
C_LASTNAV = Col("Último NAV", "last_nav", fmt="yyyy-mm-dd")
C_RET     = _pct("Rent. anual %", "return_ann")
C_VOL     = _pct("Volatilidad %", "vol_ann")
C_SHARPE  = _m("Sharpe", "sharpe", basis="nom")
C_SORTINO = _m("Sortino", "sortino", basis="nom")
C_MAXDD   = _pct("Max DD %", "max_dd")
C_POS     = _pct("% Meses+", "pct_positive_months", fmt="0.0")
C_SEV     = _pct("% Pérdida severa", "pct_severe_loss_months", fmt="0.0")
C_WORST   = _pct("Peor mes %", "worst_month")
C_RET_REAL = _pct("Rent. anual %", "return_ann", basis="real", real_flag=1)

TOP_COLS = [C_ISIN, C_NAME, C_NATURE, C_GESTORA, C_RET, C_VOL, C_SHARPE, C_SORTINO, C_MAXDD, C_POS,
            C_SRRI, C_MESES, C_LASTNAV]
DD_CAP_HEADER = f"Supera DD {PORTFOLIO_NET_BAND_DD_CAP:.0%}"
RISK_COLS = [C_ISIN, C_NAME, C_NATURE, C_RET, C_MAXDD, Col("Calmar (Ret/|DD|)", "derived", fmt="0.00", basis="nom"),
             Col(DD_CAP_HEADER, "derived"), C_SHARPE, C_SORTINO, C_SRRI, C_MESES, C_LASTNAV]
CONS_COLS = [C_ISIN, C_NAME, C_NATURE, C_POS, C_SEV, C_WORST, C_RET, C_SHARPE, C_SORTINO, C_SRRI, C_MESES, C_LASTNAV]
# R7: rentabilidad ACUMULADA dentro de la ventana (no anualizada: ventanas de 12-20 meses) y su max drawdown. crisis_2020 (feb-abr 2020)
# no tiene filas P2: la ventana tiene 3 NAV mensuales, menos que MIN_NAV_ROWS (12), y run_pipeline no la calcula.
CRISIS_SHOWN = ("crisis_2022", "crisis_2008", "crisis_2011")
CRISIS_NOT_SHOWN = tuple(h for h in CRISIS_WINDOWS if h not in CRISIS_SHOWN)


def _crisis_cum_header(h):
    return f"Rent. acum. % {h[-4:]}"


C_STRESS = _pct("Max DD % meses de crisis (régimen)", "crisis_stress_score_mdd")
CRISIS_COLS = ([C_ISIN, C_NAME, C_NATURE, C_STRESS]
               + [c for h in CRISIS_SHOWN for c in (
                   Col(_crisis_cum_header(h), "derived", fmt="0.00", basis="nom"),
                   _pct(f"Max DD % {h[-4:]}", "max_dd", horizon=h))]
               + [C_RET, C_SRRI, C_MESES, C_LASTNAV])
PERS_COLS = [C_ISIN, C_NAME, C_NATURE, C_GESTORA, _m("Persistencia", "alpha_persistence", fmt="0.000"),
             _m("N ventanas", "alpha_persistence_n", fmt="0"), C_RET, C_SHARPE, C_MAXDD, C_SRRI, C_MESES, C_LASTNAV]
PRES_COLS = [C_ISIN, C_NAME, C_NATURE, C_GESTORA, C_RET, C_RET_REAL,
             Col("Objetivo IPC+M3+2% medio %", "derived", fmt="0.00"),
             Col("Margen vs IPC+M3+2% (pp)", "derived", fmt="0.00"),
             Col("Cobertura objetivo %", "derived", fmt="0"),
             C_MESES, C_LASTNAV]

_MACRO_BETAS = [
    ("β rate EU", "beta_rate_eu"), ("β rate US", "beta_rate_us"), ("β rate JP", "beta_rate_jp"),
    ("β rate CN", "beta_rate_cn"), ("β M3", "beta_m3_yoy"),
    ("β IPC ES", "beta_ipc_es"), ("β IPC EU", "beta_ipc_eu"), ("β IPC US", "beta_ipc_us"),
    ("β IPC JP", "beta_ipc_jp"), ("β IPC CN", "beta_ipc_cn"),
    ("β Petróleo", "beta_oil"), ("β Cobre", "beta_copper"),
    ("β CLI EU", "beta_cli_eu"), ("β CLI US", "beta_cli_us"), ("β DXY", "beta_dxy"), ("β Oro", "beta_gold"),
    ("β Spread HY", "beta_spread_hy"), ("β Spread IG", "beta_spread_ig"), ("β VIX", "beta_vix"),
    ("β Term Spread", "beta_term_spread"),
    ("β EUR/JPY", "beta_eur_jpy"), ("β EUR/GBP", "beta_eur_gbp"), ("β EUR/CNY", "beta_eur_cny"),
]
MACRO_COLS = ([C_ISIN, C_NAME, C_NATURE, _m("R² macro", "macro_r2", fmt="0.000"),
               _pct("Alpha anual %", "macro_alpha", basis=None)]
              + [_m(h, m, fmt="0.0000") for h, m in _MACRO_BETAS]
              + [C_SRRI, _m("N obs", "macro_n_obs", fmt="0"),
                 _m("Escenario petróleo +25%", "energy_sensitivity_pct", fmt="0.0000"),
                 _m("Escenario HY +300 pb", "hy_spread_sensitivity_pct", fmt="0.0000")])
# R12: la contribucion de la divisa en pp por año (la que usa P3); la parte del retorno solo donde P2 la publica (no la escribe cuando
# |rentabilidad total EUR| < FX_RATIO_MIN_TOTAL_ANN: celda vacia = n/d, nunca 0).
FX_FLAG_HEADER = f"Supera {FX_CONTRIBUTION_PP_LIMIT * 100:.0f} pp/año"
DIVISA_COLS = [C_ISIN, C_NAME, C_NATURE, Col("Divisa fondo", "currency"), Col("Cobertura", "hedging"),
               _pct("Contrib. divisa pp/año", "fx_contribution_ann", basis=None),
               Col(FX_FLAG_HEADER, "derived"),
               _pct("% del retorno por divisa", "fx_contribution_pct", basis=None),
               _pct("Volatilidad divisa %", "fx_volatility_ann", basis=None),
               C_RET, C_SRRI]

_REGIMES_ORDER = [
    ("expansion",              "Expansión"),
    ("recalentamiento",        "Recalentamiento"),
    ("recalentamiento_tardio", "Recalentamiento Tardío"),
    ("estanflacion",           "Estanflación"),
    ("contraccion",            "Contracción"),
    ("shock_energetico",       "Shock Energético"),
    ("crisis_financiera",      "Crisis Financiera"),
]
# Abreviatura unica por regimen (FIX-P2-EXPORT-ALIAS-1): da cabeceras sin duplicados.
_REGIME_ALIAS: dict[str, str] = {
    "expansion":              "expan",
    "recalentamiento":        "recal",
    "recalentamiento_tardio": "rtard",
    "estanflacion":           "estan",
    "contraccion":            "contr",
    "shock_energetico":       "shock",
    "crisis_financiera":      "crisi",
}
REGIME_COLS = ([C_ISIN, C_NAME, C_NATURE, C_GESTORA, _m("Cobertura regímenes", "regime_coverage_ratio")]
               + [c for s, _ in _REGIMES_ORDER for c in (
                   _pct(f"Rent.% {_REGIME_ALIAS[s]}", f"return_ann_{s}"),
                   _m(f"Sharpe {_REGIME_ALIAS[s]}", f"sharpe_{s}", fmt="0.000", basis="nom"),
                   _pct(f"Vol% {_REGIME_ALIAS[s]}", f"vol_ann_{s}"),
                   _m(f"Meses {_REGIME_ALIAS[s]}", f"n_obs_{s}", fmt="0"))]
               + [_m("Max DD crisis (régimen, ratio)", "crisis_stress_score_mdd", fmt="0.0000"),
                  _m("Recuperación crisis (meses)", "crisis_stress_score_ttr")])

_TENDENCIA_WINDOWS = ["rolling_3y", "rolling_5y"]
# Sin "Ret slope": P2 solo publica return_ann_slope sobre la serie real (real_flag = 1) y el ruling 2 no permite
# ponerla junto a la pendiente del Sharpe nominal. Una pendiente nominal requiere un cambio de calculo en P2.
TEND_COLS = ([C_ISIN, C_NAME, C_NATURE, C_GESTORA, C_RET, C_SHARPE, C_SORTINO, C_SRRI]
             + [c for w in _TENDENCIA_WINDOWS for c in (
                 _m(f"Pendiente Sharpe {w[8:-1]}A", "sharpe_slope", horizon=w, fmt="0.0000", basis="nom"),
                 _m(f"Percentil Sharpe propio {w[8:-1]}A", "sharpe_pctile_self", horizon=w, fmt="0.000"),
                 _m(f"Percentil Sharpe categoría {w[8:-1]}A", "sharpe_pctile_cat", horizon=w, fmt="0.000"),
                 _m(f"Z Sharpe categoría {w[8:-1]}A", "sharpe_zscore_cat", horizon=w, fmt="0.000"))])

SRRI_CMP_COLS = [C_ISIN, C_NAME, C_NATURE, C_GESTORA, Col("SRRI KIID", "srri_kiid", fmt="0"), C_SRRI,
                 Col("Diferencia", "derived", fmt="0")]

# Seleccion de filas de cada hoja (R18 COMPLETENESS): una conjuncion de grupos, cada grupo una disyuncion de
# condiciones (metric, horizon, real_flag, kind); kind 'row' = la fila existe, 'value' = valor no NULL, 'neg' = valor < 0.
# Los q_* seleccionan con ella sobre el panel y la puerta la recuenta con una lectura SQL independiente.
_SI = "since_inception"
SHEET_SELECTION: dict[str, list] = {
    "3_Rentabilidad":  [[("return_ann", _SI, 0, "value")]],
    PRESERVATION_SHEET: [[("return_ann", _SI, 0, "value")]],
    "4_Riesgo":        [[("return_ann", _SI, 0, "value")], [("max_dd", _SI, 0, "neg")]],
    "5_Consistencia":  [[(m, _SI, 0, "row")] for m in
                        ("pct_positive_months", "pct_severe_loss_months", "worst_month", "return_ann")],
    "6_Crisis":        [[("return_ann", _SI, 0, "value")],
                        [("return_ann", h, 0, "value") for h in CRISIS_SHOWN]],
    "8_Macro_Betas":   [[("return_ann", _SI, 0, "row")], [("macro_r2", _SI, 0, "value")]],
    "9_Persistencia":  [[("alpha_persistence", _SI, 0, "value")]],
    "10_Divisa":       [[("fx_contribution_ann", _SI, 0, "value")]],
    "11_Regimen_Ret":  [[(f"n_obs_{s}", _SI, 0, "value") for s, _ in _REGIMES_ORDER]],
    "12_Tendencia":    [[("sharpe_slope", w, 0, "row") for w in _TENDENCIA_WINDOWS]],
}


def selected(lookup: Callable, isin: str, selection: list) -> bool:
    """True si el fondo cumple la seleccion. `lookup(isin, metric, horizon, rf)` -> (existe, valor)."""
    for group in selection:
        hit = False
        for metric, horizon, rf, kind in group:
            exists, value = lookup(isin, metric, horizon, rf)
            if (kind == "row" and exists) or (kind == "value" and value is not None) \
                    or (kind == "neg" and value is not None and value < 0):
                hit = True
                break
        if not hit:
            return False
    return True


def _selection_terms(selection):
    return [t for g in selection for t in g]


# Hojas con ranking (R4) y la especificacion de cada hoja que la puerta comprueba (R3, R18).
RANKING_SHEETS = ("3_Rentabilidad", "3b_Preservacion", "4_Riesgo", "5_Consistencia", "6_Crisis", "9_Persistencia")
SHEET_COLS: dict[str, list] = {
    "2_SRRI": SRRI_CMP_COLS, "3_Rentabilidad": TOP_COLS, PRESERVATION_SHEET: PRES_COLS, "4_Riesgo": RISK_COLS,
    "5_Consistencia": CONS_COLS, "6_Crisis": CRISIS_COLS, "8_Macro_Betas": MACRO_COLS, "9_Persistencia": PERS_COLS,
    "10_Divisa": DIVISA_COLS, "11_Regimen_Ret": REGIME_COLS, "12_Tendencia": TEND_COLS,
}

# ============================================================
# Lecturas (estaticas; R17 parcial: un panel por hoja en vez de ~30 auto-joins)
# ============================================================

_UNIVERSE_SQL = """
    SELECT fm.ISIN, fm.Fund_Name, fm.Fund_Nature, fm.Management_Company, fm.SRRI,
           fm.Fund_Currency, fm.Hedging_Policy, ns.first_nav_date, ns.last_nav_date, ns.data_status
    FROM fund_master fm
    LEFT JOIN nav_sources ns ON ns.isin = fm.ISIN
    WHERE fm.in_current_universe = 1
"""

_OUT_OF_UNIVERSE_SQL = """
    SELECT fm.ISIN, fm.Fund_Name, fm.Fund_Nature, ns.last_nav_date, ns.data_status,
           (SELECT COUNT(*) FROM fund_metrics m WHERE m.isin = fm.ISIN) AS filas_metricas
    FROM fund_master fm
    LEFT JOIN nav_sources ns ON ns.isin = fm.ISIN
    WHERE fm.in_current_universe = 0
    ORDER BY fm.ISIN
"""

_PANEL_SQL = """
    SELECT m.isin, m.metric, m.horizon, m.real_flag, m.value, m.source_rows
    FROM fund_metrics m
    JOIN fund_master fm ON fm.ISIN = m.isin
    WHERE fm.in_current_universe = 1
      AND m.metric = ANY(%s) AND m.horizon = ANY(%s)
    ORDER BY m.load_ts, m.isin
"""

# Lectura independiente para la reconciliacion de la puerta (R18): las filas de unos ISIN concretos, sin el
# filtro de universo ni el pivote del panel.
_RECON_SQL = """
    SELECT isin, metric, horizon, real_flag, value, source_rows
    FROM fund_metrics
    WHERE isin = ANY(%s) AND metric = ANY(%s)
"""
_RECON_NAV_SQL = "SELECT isin, last_nav_date FROM nav_sources WHERE isin = ANY(%s)"
_UNIVERSE_ISINS_SQL = "SELECT ISIN FROM fund_master WHERE in_current_universe = 1"
_SRRI_POPULATION_SQL = """
    SELECT COUNT(*) FROM fund_metrics m
    JOIN fund_master fm ON fm.ISIN = m.isin
    WHERE fm.in_current_universe = 1
      AND m.metric = 'srri_nav' AND m.horizon = 'since_inception' AND m.real_flag = 0
"""
_LATEST_P2_AUDIT_SQL = """
    SELECT run_id, status, finished_at FROM audit_run
    WHERE domain = 'p2_metrics' AND scope = 'FULL' AND status <> 'INCOMPLETE' AND finished_at IS NOT NULL
    ORDER BY finished_at DESC LIMIT 1
"""
_MAX_LOAD_TS_SQL = "SELECT MAX(load_ts) FROM fund_metrics"

_MACRO_OBJECTIVE_SQL = """
    SELECT date, indicator, geography, value FROM series_macro
    WHERE (indicator = 'ipc_index' AND geography IN ('ES', 'EU'))
       OR (indicator = 'm3_yoy' AND geography = 'EU')
    ORDER BY date
"""


def load_universe(conn) -> dict:
    """{isin: {...}} de los fondos del universo actual (R1), con sus fechas de NAV."""
    out = {}
    for r in conn.execute(_UNIVERSE_SQL).fetchall():
        out[r[0]] = {"isin": r[0], "name": r[1], "nature": r[2], "gestora": r[3], "srri_kiid": r[4],
                     "currency": r[5], "hedging": r[6], "first_nav": r[7], "last_nav": r[8], "data_status": r[9]}
    return out


class Panel:
    """Las filas de fund_metrics de los fondos del universo para unas metricas y horizontes, por clave
    (isin, metric, horizon, real_flag). Una clave repetida (dos metric_version) se cuenta en `duplicates`
    (la puerta la rechaza); gana la fila de load_ts mas reciente."""

    def __init__(self, conn, metrics, horizons=("since_inception",)):
        self.values: dict = {}
        self.rows: dict = {}
        self.duplicates = 0
        for isin, metric, horizon, rf, value, src_rows in conn.execute(
                _PANEL_SQL, (sorted(set(metrics)), sorted(set(horizons)))).fetchall():
            key = (isin, metric, horizon, int(rf))
            if key in self.values:
                self.duplicates += 1
            self.values[key] = None if value is None else float(value)
            self.rows[key] = src_rows

    def has(self, isin, metric, horizon="since_inception", rf=0) -> bool:
        return (isin, metric, horizon, rf) in self.values

    def get(self, isin, metric, horizon="since_inception", rf=0):
        return self.values.get((isin, metric, horizon, rf))

    def months(self, isin):
        return self.rows.get((isin, "return_ann", "since_inception", 0))

    def lookup(self, isin, metric, horizon, rf):
        key = (isin, metric, horizon, rf)
        return key in self.values, self.values.get(key)


def _cols_panel(conn, cols, sheet: Optional[str] = None) -> Panel:
    """El panel de una hoja: las metricas de sus columnas, las de su seleccion y return_ann (Meses)."""
    terms = _selection_terms(SHEET_SELECTION.get(sheet, []))
    metrics = {c.metric for c in cols if c.src == "metric"} | {t[0] for t in terms} | {"return_ann"}
    hz = {c.horizon for c in cols if c.src == "metric"} | {t[1] for t in terms} | {_SI}
    return Panel(conn, metrics, hz)


def _select_rows(conn, sheet, cols, derive: Optional[Callable] = None) -> list:
    """Filas de la hoja: los fondos del universo que cumplen SHEET_SELECTION[sheet], en el orden de `cols`."""
    universe, panel = load_universe(conn), _cols_panel(conn, cols, sheet)
    sel = SHEET_SELECTION[sheet]
    _select_rows.last_duplicates = panel.duplicates
    out = []
    for i, info in universe.items():
        if selected(panel.lookup, i, sel):
            out.append(_row(cols, i, info, panel, derive(i, info, panel) if derive else None))
    return out


_select_rows.last_duplicates = 0


def _cell_value(col: Col, isin: str, info: dict, panel: Panel, derived: Optional[dict] = None):
    if col.src == "metric":
        v = panel.get(isin, col.metric, col.horizon, col.real_flag)
        return None if v is None else v * col.scale
    if col.src == "meses":
        return panel.months(isin)
    if col.src == "last_nav":
        return info.get("last_nav")
    if col.src == "derived":
        return (derived or {}).get(col.header)
    return info.get(col.src)


def _row(cols, isin, info, panel, derived=None) -> tuple:
    return tuple(_cell_value(c, isin, info, panel, derived) for c in cols)


def _desc(v):
    """Clave de orden descendente con los None al final."""
    return (v is None, -(v or 0.0))


# ============================================================
# Consultas de cada hoja (devuelven tuplas en el orden de la especificacion)
# ============================================================

def q_estado(conn):
    universe = load_universe(conn)
    r = conn.execute("""
        SELECT COUNT(DISTINCT m.isin), COUNT(*), MIN(m.calculation_date), MAX(m.calculation_date)
        FROM fund_metrics m JOIN fund_master fm ON fm.ISIN = m.isin
        WHERE fm.in_current_universe = 1
    """).fetchall()
    por_horizonte = conn.execute("""
        SELECT m.horizon, COUNT(DISTINCT m.isin) AS fondos, COUNT(*) AS metricas
        FROM fund_metrics m JOIN fund_master fm ON fm.ISIN = m.isin
        WHERE fm.in_current_universe = 1
        GROUP BY m.horizon ORDER BY fondos DESC, m.horizon
    """).fetchall()
    con_metricas = r[0][0] if r else 0
    return {"resumen": r, "sin_metricas": len(universe) - con_metricas, "por_horizonte": por_horizonte,
            "universo": len(universe)}


def q_provenance(conn) -> dict:
    """Metadata de provenencia del ultimo batch: (algorithm_version, batch_id, metric_version, MAX calculation_date,
    fondos del batch). Si las columnas v26 no existen, dict vacio (degradacion segura)."""
    try:
        row = conn.execute("""
            SELECT algorithm_version, batch_id, metric_version,
                   MAX(calculation_date) AS ultima_calc,
                   COUNT(DISTINCT isin)  AS fondos_batch
            FROM fund_metrics
            WHERE algorithm_version IS NOT NULL
            GROUP BY algorithm_version, batch_id, metric_version
            ORDER BY MAX(calculation_date) DESC
            LIMIT 1
        """).fetchone()
        if row:
            return {"algorithm_version": row[0], "batch_id": row[1], "metric_version": row[2],
                    "ultima_calc": row[3], "fondos_batch": row[4]}
    except Exception:
        # Postgres aborta la transaccion tras un SELECT fallido: sin rollback las hojas siguientes fallarian todas.
        conn.rollback()
    return {}


def q_srri_distribucion(conn):
    """[(srri o None, fondos)] de los fondos del universo con fila srri_nav; None = no calculable (FND-0438).
    La suma de los cubos es la poblacion: ninguno se pierde (R2)."""
    panel = Panel(conn, ["srri_nav"])
    counts: dict = {}
    for (isin, metric, horizon, rf), v in panel.values.items():
        if rf != 0:
            continue
        k = None if v is None else int(round(v))
        counts[k] = counts.get(k, 0) + 1
    return sorted(counts.items(), key=lambda kv: (kv[0] is None, kv[0] or 0))


def q_srri_vs_kiid(conn):
    universe = load_universe(conn)
    panel = _cols_panel(conn, SRRI_CMP_COLS)
    out = []
    for isin, info in universe.items():
        calc = panel.get(isin, "srri_nav")
        if calc is None or info["srri_kiid"] is None:
            continue
        diff = abs(float(info["srri_kiid"]) - calc)
        out.append(_row(SRRI_CMP_COLS, isin, info, panel, {"Diferencia": diff}))
    out.sort(key=lambda r: (_desc(r[-1]), r[0]))
    return out


_RET_BUCKETS = [(-0.05, "1. < -5%"), (0.0, "2. -5% a 0%"), (0.03, "3. 0% a 3%"), (0.05, "4. 3% a 5%"),
                (0.08, "5. 5% a 8%"), (0.11, "6. 8% a 11%"), (0.15, "7. 11% a 15%"), (None, "8. > 15%")]
_DD_BUCKETS = [(-0.10, "1. > -10%"), (-0.20, "2. -10% a -20%"), (-0.30, "3. -20% a -30%"),
               (-0.40, "4. -30% a -40%"), (-0.50, "5. -40% a -50%"), (None, "6. < -50%")]


def _bucketize(values, buckets, descending=False):
    counts: dict = {}
    for v in values:
        for bound, label in buckets:
            if bound is None or (v > bound if descending else v < bound):
                counts[label] = counts.get(label, 0) + 1
                break
    return sorted(counts.items())


def q_rentabilidad_dist(conn, real_flag):
    panel = Panel(conn, ["return_ann"])
    vals = [v for (i, m, h, rf), v in panel.values.items() if rf == real_flag and v is not None]
    return _bucketize(vals, _RET_BUCKETS)


def q_drawdown_dist(conn):
    panel = Panel(conn, ["max_dd"])
    vals = [v for (i, m, h, rf), v in panel.values.items() if rf == 0 and v is not None]
    return _bucketize(vals, _DD_BUCKETS, descending=True)


def q_top_rentabilidad(conn):
    rows = _select_rows(conn, "3_Rentabilidad", TOP_COLS)
    rows.sort(key=lambda r: (_desc(r[4]), r[0]))
    return rows


def q_ret_dd_ratio(conn):
    """R8: ratio tipo Calmar sobre una base (nominal) y la marca de drawdown por encima del limite del mandato."""
    rows = _select_rows(conn, "4_Riesgo", RISK_COLS, lambda i, info, p: {
        "Calmar (Ret/|DD|)": p.get(i, "return_ann") / abs(p.get(i, "max_dd")),
        DD_CAP_HEADER: "SÍ" if abs(p.get(i, "max_dd")) > PORTFOLIO_NET_BAND_DD_CAP else "no"})
    rows.sort(key=lambda r: (_desc(r[5]), r[0]))
    return rows


def q_consistencia(conn):
    rows = _select_rows(conn, "5_Consistencia", CONS_COLS)
    rows.sort(key=lambda r: (_desc(r[3]), (r[4] is None, r[4] or 0.0), r[0]))
    return rows


_NAV_WINDOW_SQL = """
    SELECT n.isin, MIN(n.date), MAX(n.date), COUNT(*)
    FROM fund_nav_monthly n
    JOIN fund_master fm ON fm.ISIN = n.isin
    WHERE fm.in_current_universe = 1 AND n.date >= %s AND n.date <= %s
    GROUP BY n.isin
"""


def window_years(first, last, n_rows) -> float:
    """Años con los que P2 anualizo una ventana (returns.annualized_return): los puntos densos equivalentes del primer al ultimo mes con
    ANNUALIZATION_BY_DATES_ENABLED, si no el numero de filas; ambos por years_spanned (P#11: la misma definicion que el productor)."""
    n = dense_equivalent_points(month_ordinals([first, last])) if by_dates_enabled() else n_rows
    return years_spanned(n)


def cumulative_from_annual(ann, first, last, n_rows):
    """Rentabilidad acumulada de la ventana a partir de la anualizada almacenada: (1 + ann) ** años - 1. None sin datos."""
    if ann is None or first is None or last is None or n_rows is None or n_rows < 2:
        return None
    return (1.0 + ann) ** window_years(first, last, n_rows) - 1.0


def load_crisis_windows(conn) -> dict:
    """{horizon: {isin: (primer NAV, ultimo NAV, filas)}} de las ventanas de crisis mostradas, desde fund_nav_monthly (CRISIS_WINDOWS)."""
    out = {}
    for h in CRISIS_SHOWN:
        start, end = CRISIS_WINDOWS[h]
        out[h] = {r[0]: (r[1], r[2], int(r[3])) for r in conn.execute(_NAV_WINDOW_SQL, (start, end)).fetchall()}
    return out


def q_crisis(conn):
    """R7: por ventana, la rentabilidad acumulada (derivada de la anualizada de P2 con los años de su propia ventana, solo cuando las filas
    de NAV de la ventana son las que P2 conto: si no, n/d) y el max drawdown. Orden: el max drawdown en meses de crisis del regimen."""
    windows = load_crisis_windows(conn)

    def derive(i, info, panel):
        out = {}
        for h in CRISIS_SHOWN:
            w = windows[h].get(i)
            src_rows = panel.rows.get((i, "return_ann", h, 0))
            cum = None
            if w is not None and src_rows is not None and w[2] == src_rows:
                cum = cumulative_from_annual(panel.get(i, "return_ann", h), w[0], w[1], w[2])
            out[_crisis_cum_header(h)] = None if cum is None else cum * 100.0
        return out

    rows = _select_rows(conn, "6_Crisis", CRISIS_COLS, derive)
    rows.sort(key=lambda r: (_desc(r[3]), r[0]))
    return rows


def q_macro_betas(conn):
    rows = _select_rows(conn, "8_Macro_Betas", MACRO_COLS)
    rows.sort(key=lambda r: (_desc(r[3]), r[0]))
    return rows


def q_persistencia(conn):
    rows = _select_rows(conn, "9_Persistencia", PERS_COLS)
    rows.sort(key=lambda r: (_desc(r[4]), r[0]))
    return rows


def q_divisa(conn):
    rows = _select_rows(conn, "10_Divisa", DIVISA_COLS, lambda i, info, p: {
        FX_FLAG_HEADER: "SÍ" if abs(p.get(i, "fx_contribution_ann")) > FX_CONTRIBUTION_PP_LIMIT else "no"})
    rows.sort(key=lambda r: (-abs(r[5]), r[0]))
    return rows


def q_regime_returns(conn) -> list:
    rows = _select_rows(conn, "11_Regimen_Ret", REGIME_COLS)
    rows.sort(key=lambda r: (r[2] or "", r[1] or "", r[0]))
    return rows


def q_tendencia(conn) -> list:
    rows = _select_rows(conn, "12_Tendencia", TEND_COLS)
    rows.sort(key=lambda r: (r[2] or "", r[1] or "", r[0]))
    return rows


# ------------------------------------------------------------
# Objetivo IPC+M3+2 % por fondo (ruling 2): media del objetivo anual sobre los meses de la ventana del fondo
# ------------------------------------------------------------

def load_objective_monthly(conn) -> pd.Series:
    """El objetivo anual IPC+M3+spread de cada mes (fraccion), indexado por ordinal de mes (R-9: el ordinal,
    nunca un reindex por fecha). IPC = media de los IPC interanuales ES y EU (la misma media que P3), M3 en %;
    shared/objective.py define la suma y el spread. Serie vacia si no hay IPC."""
    from shared.period_key import period_ordinals
    rows = conn.execute(_MACRO_OBJECTIVE_SQL).fetchall()
    if not rows:
        return pd.Series(dtype=float)
    df = pd.DataFrame([(pd.Timestamp(r[0]), f"{r[1]}_{r[2]}", None if r[3] is None else float(r[3])) for r in rows],
                      columns=["date", "key", "value"])
    yoy = {}
    for key in ("ipc_index_ES", "ipc_index_EU"):
        s = df[df["key"] == key].set_index("date")["value"].astype(float)
        if not s.empty:
            y = _objective.yoy_by_date(s)
            yoy[key] = pd.Series(y.to_numpy(), index=list(period_ordinals(y.index)))
    if not yoy:
        return pd.Series(dtype=float)
    ipc = pd.concat(yoy.values(), axis=1).mean(axis=1)
    m3 = df[df["key"] == "m3_yoy_EU"]
    m3s = pd.Series(m3["value"].to_numpy(dtype=float), index=list(period_ordinals(m3["date"]))) if not m3.empty \
        else pd.Series(dtype=float)
    m3s = m3s[~m3s.index.duplicated(keep="last")].reindex(ipc.index)
    base = _objective.objective_annual(ipc, m3s)
    return _objective.aspiration_annual(base).dropna()


def objective_for_window(obj: pd.Series, first_nav, last_nav):
    """(media del objetivo, cobertura) sobre los meses de rentabilidad del fondo: del mes siguiente al primer NAV
    al mes del ultimo. (None, cobertura) cuando la cobertura no llega a OBJECTIVE_MIN_COVERAGE."""
    from shared.period_key import period_ordinals
    if first_nav is None or last_nav is None or obj is None or obj.empty:
        return None, 0.0
    o_first, o_last = (int(x) for x in period_ordinals([pd.Timestamp(first_nav), pd.Timestamp(last_nav)]))
    n_window = o_last - o_first
    if n_window <= 0:
        return None, 0.0
    known = obj[(obj.index > o_first) & (obj.index <= o_last)]
    coverage = len(known) / n_window
    if coverage < OBJECTIVE_MIN_COVERAGE:
        return None, coverage
    return float(known.mean()), coverage


def q_preservacion(conn):
    obj = load_objective_monthly(conn)

    def derive(i, info, panel):
        ret = panel.get(i, "return_ann")
        target, cov = objective_for_window(obj, info["first_nav"], info["last_nav"])
        return {"Objetivo IPC+M3+2% medio %": None if target is None else target * 100.0,
                "Margen vs IPC+M3+2% (pp)": None if target is None else (ret - target) * 100.0,
                "Cobertura objetivo %": cov * 100.0}

    rows = _select_rows(conn, PRESERVATION_SHEET, PRES_COLS, derive)
    rows.sort(key=lambda r: (_desc(r[7]), r[0]))
    return rows


def q_fuera_universo(conn):
    return conn.execute(_OUT_OF_UNIVERSE_SQL).fetchall()


# ============================================================
# Escritura (R2: cursor de fila explicito en todas las hojas)
# ============================================================

@dataclass
class SheetFacts:
    """Lo que la puerta (R18) necesita saber de una hoja: su especificacion, la fila de cabecera y los rangos de
    filas de datos (todas) y de filas con posicion de ranking."""
    cols: list
    header_row: int
    data_rows: list = field(default_factory=list)
    ranked_rows: list = field(default_factory=list)
    srri_rows: Optional[tuple] = None
    panel_duplicates: int = 0

    def __post_init__(self):
        # Las claves repetidas del panel de la consulta que acaba de construir la hoja (R18 UNIQUE_KEYS).
        self.panel_duplicates, _select_rows.last_duplicates = _select_rows.last_duplicates, 0


def _check_width(ws, headers, rows):
    """Falla con un mensaje claro si una consulta devuelve otro numero de columnas que la cabecera."""
    if rows and len(rows[0]) != len(headers):
        raise ValueError(
            f"{ws.title}: query returns {len(rows[0])} columns but the sheet defines "
            f"{len(headers)} headers -- keep the SQL select list and build_* in sync")


def _apply_header(ws, headers, row):
    for col, h in enumerate(headers, 1):
        cell = ws.cell(row=row, column=col, value=h)
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.row_dimensions[row].height = 28


def _title(ws, row, text, ncols, *, section=False) -> int:
    if ncols > 1:
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=ncols)
    cell = ws.cell(row, 1, text)
    cell.font = SECTION_FONT if section else TITLE_FONT
    cell.fill = SECTION_FILL if section else TITLE_FILL
    cell.alignment = Alignment(horizontal="left" if section else "center")
    return row + 1


def _autofit(ws, min_width=8, max_width=40):
    widths: dict = {}
    for row in ws.iter_rows():
        for cell in row:
            if cell.value is not None and hasattr(cell, "column_letter"):
                widths[cell.column_letter] = max(widths.get(cell.column_letter, 0), len(str(cell.value)))
    for letter, n in widths.items():
        ws.column_dimensions[letter].width = min(max_width, max(min_width, n + 2))


def _srri_paint(cell, v):
    if v is None:
        return
    bg, fg = SRRI_COLORS.get(int(round(float(v))), ("FFFFFF", "000000"))
    cell.fill = _fill(bg)
    cell.font = _font(color=fg)


def _write_data_row(ws, row, cols, values):
    for c_idx, (col, val) in enumerate(zip(cols, values), 1):
        cell = ws.cell(row, c_idx, val)
        cell.font = _font()
        if col.fmt and val is not None:
            cell.number_format = col.fmt
        if col is C_SRRI:
            _srri_paint(cell, val)


def rank_eligibility(meses, last_nav, today: date):
    """(True, '') si el fondo puede ocupar posicion en un ranking (R4); si no, (False, motivo)."""
    if meses is None or meses < RANK_MIN_MONTHS:
        return False, f"historia < {RANK_MIN_MONTHS} meses"
    if last_nav is None:
        return False, "sin fecha de NAV"
    if (today - last_nav).days > RANK_MAX_NAV_AGE_DAYS:
        return False, f"NAV de hace mas de {RANK_MAX_NAV_AGE_DAYS} dias"
    return True, ""


def _write_table(ws, row, cols, rows, facts: SheetFacts) -> int:
    labels = [c.label for c in cols]
    _apply_header(ws, labels, row)
    facts.header_row = row
    row += 1
    for values in rows:
        _write_data_row(ws, row, cols, values)
        facts.data_rows.append(row)
        row += 1
    return row


# R14: cada ranking da la posicion global, la posicion dentro de su Fund_Nature y el percentil dentro de ella (100 = el primero).
RANK_PREFIX = ["Pos.", "Pos. en naturaleza", "Percentil en naturaleza"]
RANK_OFFSET = len(RANK_PREFIX) + 1          # columna de la primera columna de la especificacion en una hoja de ranking


def _rank_width(cols) -> int:
    return len(cols) + len(RANK_PREFIX)


def nature_positions(natures: list) -> list:
    """[(posicion dentro de la naturaleza, fondos de esa naturaleza, percentil)] para fondos ya ordenados. Percentil = 100 * (N - pos) /
    (N - 1): 100 el primero, 0 el ultimo; None con un solo fondo en la naturaleza."""
    totals: dict = {}
    for n in natures:
        totals[n] = totals.get(n, 0) + 1
    seen: dict = {}
    out = []
    for n in natures:
        seen[n] = seen.get(n, 0) + 1
        total = totals[n]
        out.append((seen[n], total, None if total < 2 else 100.0 * (total - seen[n]) / (total - 1)))
    return out


def _write_ranking(ws, row, cols, rows, today, facts: SheetFacts,
                   paint: Optional[Callable] = None) -> int:
    """Escribe el bloque con posicion (fondos elegibles, en el orden de `rows`) y debajo, sin posicion, los fondos
    sin historia o con NAV antiguo, con su motivo (R4). La posicion es global y dentro de la naturaleza (R14)."""
    labels = [c.label for c in cols]
    i_meses = next(i for i, c in enumerate(cols) if c.src == "meses")
    i_nav = next(i for i, c in enumerate(cols) if c.src == "last_nav")
    i_nat = next(i for i, c in enumerate(cols) if c.src == "nature")
    ranked, unranked = [], []
    for values in rows:
        ok, why = rank_eligibility(values[i_meses], values[i_nav], today)
        (ranked if ok else unranked).append((values, why))
    _apply_header(ws, RANK_PREFIX + labels, row)
    facts.header_row = row
    row += 1
    positions = nature_positions([v[i_nat] for v, _ in ranked])
    for pos, ((values, _), (npos, _ntot, pctl)) in enumerate(zip(ranked, positions), 1):
        ws.cell(row, 1, pos).font = _font(bold=True)
        ws.cell(row, 2, npos).font = _font()
        cp = ws.cell(row, 3, pctl)
        cp.font = _font()
        if pctl is not None:
            cp.number_format = "0"
        _write_data_row_offset(ws, row, cols, values)
        if paint:
            paint(ws, row, values)
        facts.data_rows.append(row)
        facts.ranked_rows.append(row)
        row += 1
    row += 1
    row = _title(ws, row, f"SIN POSICION: historia < {RANK_MIN_MONTHS} meses o NAV de hace mas de "
                          f"{RANK_MAX_NAV_AGE_DAYS} dias ({len(unranked)} fondos)", _rank_width(cols), section=True)
    _apply_header(ws, ["Motivo"] + [""] * (len(RANK_PREFIX) - 1) + labels, row)
    row += 1
    for values, why in unranked:
        ws.cell(row, 1, why).font = _font()
        _write_data_row_offset(ws, row, cols, values)
        facts.data_rows.append(row)
        row += 1
    return row


def _write_data_row_offset(ws, row, cols, values):
    """Como _write_data_row, desplazado tras las columnas de posicion (RANK_PREFIX) o el motivo."""
    for c_idx, (col, val) in enumerate(zip(cols, values), RANK_OFFSET):
        cell = ws.cell(row, c_idx, val)
        cell.font = _font()
        if col.fmt and val is not None:
            cell.number_format = col.fmt
        if col is C_SRRI:
            _srri_paint(cell, val)


def _finish(ws, header_row, ncols, last_row):
    if last_row > header_row:
        ws.auto_filter.ref = f"A{header_row}:{get_column_letter(ncols)}{last_row}"
    ws.freeze_panes = f"A{header_row + 1}"
    ws.sheet_view.showGridLines = False
    _autofit(ws)


def _write_dist(ws, row, col, title, dist) -> int:
    cell = ws.cell(row, col, title)
    cell.font = SECTION_FONT
    cell.fill = SECTION_FILL
    row += 1
    for c, h in ((col, "Tramo"), (col + 1, "Fondos")):
        hc = ws.cell(row, c, h)
        hc.font = HEADER_FONT
        hc.fill = HEADER_FILL
    row += 1
    for tramo, n in dist:
        ws.cell(row, col, tramo).font = _font()
        ws.cell(row, col + 1, n).font = _font()
        row += 1
    return row


# ============================================================
# Constructores de hojas
# ============================================================

def build_portada(ws, conn, ts_str, today: Optional[date] = None):
    """Portada: rol del informe, cobertura del universo, provenencia y bases. La puerta (R18) inserta su veredicto
    encima al final de export()."""
    ws.sheet_view.showGridLines = False
    ws.column_dimensions["A"].width = 34
    ws.column_dimensions["B"].width = 70
    est = q_estado(conn)
    universo = est["universo"]
    con_metricas = est["resumen"][0][0] if est["resumen"] else 0
    metricas = est["resumen"][0][1] if est["resumen"] else 0
    fuera = conn.execute("SELECT COUNT(*) FROM fund_master WHERE in_current_universe = 0").fetchone()[0]
    cobertura = f"{con_metricas / universo * 100:.1f}%" if universo else "N/A"
    prov = q_provenance(conn)
    datos = [
        ("INFORME DE METRICAS P2", "", True),
        ("Uso", "Diagnostico analitico y auditoria cuantitativa. La seleccion de cartera es exclusiva de P3; "
                "este informe no aplica umbrales de seleccion.", False),
        ("Fecha de generacion", ts_str, False),
        ("Schema version", SCHEMA_VERSION, False),
        ("", "", False),
        ("COBERTURA (universo actual)", "", True),
        ("Fondos en universo", universo, False),
        ("Fondos con metricas", con_metricas, False),
        ("Cobertura", cobertura, False),
        ("Fondos fuera del universo", f"{fuera} (hoja 13_Fuera_Universo; no aparecen en ninguna otra hoja)", False),
        ("Metricas del universo", f"{metricas:,}", False),
        ("", "", False),
        ("BASES Y RANKINGS", "", True),
        ("Base", "Todas las cifras son NOMINALES (nom.) salvo la hoja 3b_Preservacion: rentabilidad real (IPC, "
                 "deflactada solo por IPC) y margen frente al objetivo IPC+M3+2 %.", False),
        ("Ranking", f"Posicion solo con >= {RANK_MIN_MONTHS} meses de historia y ultimo NAV a <= "
                    f"{RANK_MAX_NAV_AGE_DAYS} dias; el resto se lista aparte con el motivo.", False),
        ("", "", False),
        ("PROVENENCIA DEL BATCH", "", True),
        ("algorithm_version", prov.get("algorithm_version", "N/A"), False),
        ("batch_id", prov.get("batch_id", "N/A"), False),
        ("Ultimo calculo", prov.get("ultima_calc", "N/A"), False),
        ("", "", False),
        ("HOJAS DEL INFORME", "", True),
        ("1_Estado", "Estado general del pipeline (universo)", False),
        ("2_SRRI", "Distribucion SRRI calculado y comparacion con el KIID", False),
        ("3_Rentabilidad", "Rentabilidad anualizada nominal", False),
        ("3b_Preservacion", "Preservacion de capital: real (IPC) y margen vs IPC+M3+2 %", False),
        ("4_Riesgo", "Drawdown y ratio Calmar (nominal), con la marca del limite de drawdown del mandato", False),
        ("5_Consistencia", "Meses positivos, perdidas severas, peor mes", False),
        ("6_Crisis", "Rentabilidad acumulada y max drawdown en ventanas de crisis (nominal)", False),
        ("8_Macro_Betas", "Sensibilidades macro (betas OLS)", False),
        ("9_Persistencia", "Persistencia del alpha frente a la categoria", False),
        ("10_Divisa", "Contribucion de la divisa en pp por año", False),
        ("11_Regimen_Ret", "Rentabilidad por regimen macro", False),
        ("12_Tendencia", "Tendencia del Sharpe y percentil frente a la categoria (ventanas moviles de 3 y 5 años)", False),
        ("13_Fuera_Universo", "Fondos fuera del universo actual, con el estado de su fuente de NAV", False),
    ]
    for r, (a, b, is_title) in enumerate(datos, 1):
        ca = ws.cell(row=r, column=1, value=a)
        cb = ws.cell(row=r, column=2, value=b if not isinstance(b, (datetime, date)) else str(b))
        if is_title:
            for c in (ca, cb):
                c.font = TITLE_FONT
                c.fill = TITLE_FILL
        else:
            ca.font = _font(bold=True)
            cb.font = _font()
            cb.alignment = Alignment(wrap_text=True, vertical="top")


def build_estado(ws, conn, today: Optional[date] = None):
    data = q_estado(conn)
    row = _title(ws, 1, "ESTADO GENERAL DEL PIPELINE (universo actual)", 4)
    _apply_header(ws, ["Fondos con metricas", "Total metricas", "Primera calculo", "Ultimo calculo"], row)
    row += 1
    for r in data["resumen"]:
        for c, v in enumerate(r, 1):
            ws.cell(row, c, v).font = _font()
        row += 1
    row += 1
    ws.cell(row, 1, f"Fondos del universo sin metricas: {data['sin_metricas']}").font = _font(bold=True)
    row += 2
    _apply_header(ws, ["Horizonte", "Fondos", "Metricas"], row)
    row += 1
    for r in data["por_horizonte"]:
        for c, v in enumerate(r, 1):
            ws.cell(row, c, v).font = _font()
        row += 1
    row += 1
    row = _title(ws, row, "PROVENENCIA DEL BATCH", 4, section=True)
    prov = q_provenance(conn)
    for label, value in [("algorithm_version (CALC_VERSION)", prov.get("algorithm_version", "N/A")),
                         ("batch_id", prov.get("batch_id", "N/A")),
                         ("metric_version", prov.get("metric_version", "N/A")),
                         ("Ultimo calculo batch", prov.get("ultima_calc", "N/A")),
                         ("Fondos en este batch", prov.get("fondos_batch", "N/A")),
                         ("Schema version (SCHEMA_VERSION)", SCHEMA_VERSION)]:
        ws.cell(row, 1, label).font = _font(bold=True)
        ws.cell(row, 2, str(value) if value is not None else "N/A").font = _font()
        row += 1
    _autofit(ws)
    ws.freeze_panes = "A3"
    ws.sheet_view.showGridLines = False


def build_srri(ws, conn, today: Optional[date] = None):
    row = _title(ws, 1, "DISTRIBUCION SRRI CALCULADO (universo actual; nominal)", 3)
    _apply_header(ws, ["SRRI calculado", "Fondos"], row)
    row += 1
    first = row
    for srri_val, fondos in q_srri_distribucion(conn):
        c1 = ws.cell(row, 1, "no calculable" if srri_val is None else srri_val)
        ws.cell(row, 2, fondos).font = _font()
        if srri_val is None:
            c1.font = _font(bold=True)
        else:
            _srri_paint(c1, srri_val)
            c1.font = _font(bold=True, color=SRRI_COLORS.get(srri_val, ("", "000000"))[1])
        row += 1
    facts = SheetFacts(SRRI_CMP_COLS, 0, srri_rows=(first, row - 1))
    row += 1                                                            # R2: una fila en blanco, por cursor
    row = _title(ws, row, "COMPARACION SRRI CALCULADO vs KIID", len(SRRI_CMP_COLS))
    rows = q_srri_vs_kiid(conn)
    _check_width(ws, [c.label for c in SRRI_CMP_COLS], rows)
    last = _write_table(ws, row, SRRI_CMP_COLS, rows, facts) - 1
    for r_idx in facts.data_rows:
        diff = ws.cell(r_idx, 7).value
        cell = ws.cell(r_idx, 7)
        if diff is None:
            continue
        cell.fill, cell.font = ((GREEN_FILL, GREEN_FONT) if diff == 0 else
                                (AMBER_FILL, AMBER_FONT) if diff <= 1 else (RED_FILL, RED_FONT))
    _finish(ws, facts.header_row, len(SRRI_CMP_COLS), last)
    return facts


def _paint_return(col_idx):
    def paint(ws, row, values):
        cell = ws.cell(row, col_idx + RANK_OFFSET)
        v = values[col_idx]
        if v is None:
            return
        if v >= 11:
            cell.fill, cell.font = GREEN_FILL, GREEN_FONT
        elif v < 0:
            cell.fill, cell.font = RED_FILL, RED_FONT
    return paint


def build_rentabilidad(ws, conn, today: Optional[date] = None):
    today = today or date.today()
    end = _write_dist(ws, 1, 1, "Rentabilidad anualizada since_inception (nom.)", q_rentabilidad_dist(conn, 0))
    row = end + 1
    row = _title(ws, row, "RANKING POR RENTABILIDAD ANUALIZADA (nom.)", _rank_width(TOP_COLS))
    rows = q_top_rentabilidad(conn)
    _check_width(ws, [c.label for c in TOP_COLS], rows)
    facts = SheetFacts(TOP_COLS, 0)
    last = _write_ranking(ws, row, TOP_COLS, rows, today, facts, _paint_return(4)) - 1
    _finish(ws, facts.header_row, _rank_width(TOP_COLS), last)
    return facts


def build_preservacion(ws, conn, today: Optional[date] = None):
    """Bloque de preservacion de capital (ruling 2): rentabilidad real (IPC) almacenada y margen de la rentabilidad
    nominal frente al objetivo IPC+M3+2 % medio de la ventana del fondo (anual contra anual)."""
    today = today or date.today()
    row = _title(ws, 1, "PRESERVACION DE CAPITAL: rentabilidad real (IPC) y margen vs IPC+M3+2 %", _rank_width(PRES_COLS))
    ws.cell(row, 1, "Real (IPC) = rentabilidad deflactada solo por IPC (no por IPC+M3). Margen = rentabilidad anual "
                    "nominal menos la media del objetivo anual IPC+M3+2 % en los meses de la ventana del fondo; n/d si "
                    f"el objetivo no se conoce en al menos el {OBJECTIVE_MIN_COVERAGE:.0%} de esos meses.").font = _font()
    row += 2
    end = _write_dist(ws, row, 1, "Rentabilidad anualizada since_inception (real IPC)", q_rentabilidad_dist(conn, 1))
    row = end + 1
    rows = q_preservacion(conn)
    _check_width(ws, [c.label for c in PRES_COLS], rows)
    facts = SheetFacts(PRES_COLS, 0)
    last = _write_ranking(ws, row, PRES_COLS, rows, today, facts) - 1
    _finish(ws, facts.header_row, _rank_width(PRES_COLS), last)
    return facts


def build_riesgo(ws, conn, today: Optional[date] = None):
    today = today or date.today()
    end = _write_dist(ws, 1, 1, "Distribucion Max Drawdown (nom.)", q_drawdown_dist(conn))
    row = _title(ws, end + 1, "RANKING CALMAR: rentabilidad anual / |max drawdown| (nom.); "
                              f"'{DD_CAP_HEADER}' = drawdown por encima del limite del mandato", _rank_width(RISK_COLS))
    rows = q_ret_dd_ratio(conn)
    _check_width(ws, [c.label for c in RISK_COLS], rows)
    facts = SheetFacts(RISK_COLS, 0)
    last = _write_ranking(ws, row, RISK_COLS, rows, today, facts) - 1
    _finish(ws, facts.header_row, _rank_width(RISK_COLS), last)
    return facts


def build_consistencia(ws, conn, today: Optional[date] = None):
    today = today or date.today()
    row = _title(ws, 1, "CONSISTENCIA: FONDOS MAS ESTABLES (nom.)", _rank_width(CONS_COLS))
    rows = q_consistencia(conn)
    _check_width(ws, [c.label for c in CONS_COLS], rows)
    facts = SheetFacts(CONS_COLS, 0)
    last = _write_ranking(ws, row, CONS_COLS, rows, today, facts) - 1
    _finish(ws, facts.header_row, _rank_width(CONS_COLS), last)
    return facts


_CRISIS_CUM_IDX = tuple(i for i, c in enumerate(CRISIS_COLS) if c.src == "derived")


def _paint_crisis(ws, row, values):
    for i in _CRISIS_CUM_IDX:
        v = values[i]
        if v is None:
            continue
        cell = ws.cell(row, i + RANK_OFFSET)
        if v >= 0:
            cell.fill, cell.font = GREEN_FILL, GREEN_FONT
        elif v < -10:
            cell.fill, cell.font = RED_FILL, RED_FONT


def build_crisis(ws, conn, today: Optional[date] = None):
    today = today or date.today()
    row = _title(ws, 1, "COMPORTAMIENTO EN PERIODOS DE CRISIS (nom.): rentabilidad ACUMULADA y max drawdown dentro de cada ventana; "
                        "orden: max drawdown en los meses de crisis del regimen", _rank_width(CRISIS_COLS))
    ws.cell(row, 1, "Ventanas: " + "; ".join(f"{h[-4:]} {CRISIS_WINDOWS[h][0]} a {CRISIS_WINDOWS[h][1]}" for h in CRISIS_SHOWN)
            + ". " + "; ".join(f"{h[-4:]} ({CRISIS_WINDOWS[h][0]} a {CRISIS_WINDOWS[h][1]}) no se muestra: P2 no la calcula, "
                               "la ventana tiene menos NAV mensuales que el minimo (MIN_NAV_ROWS)" for h in CRISIS_NOT_SHOWN)
            + ". Rent. acum. vacia = n/d (las filas de NAV de la ventana no son las que conto P2).").font = _font()
    row += 2
    rows = q_crisis(conn)
    _check_width(ws, [c.label for c in CRISIS_COLS], rows)
    facts = SheetFacts(CRISIS_COLS, 0)
    last = _write_ranking(ws, row, CRISIS_COLS, rows, today, facts, _paint_crisis) - 1
    _finish(ws, facts.header_row, _rank_width(CRISIS_COLS), last)
    return facts


def _build_plain(ws, conn, title, cols, query, paint=None):
    row = _title(ws, 1, title, len(cols))
    rows = query(conn)
    _check_width(ws, [c.label for c in cols], rows)
    facts = SheetFacts(cols, 0)
    last = _write_table(ws, row, cols, rows, facts) - 1
    if paint:
        for r_idx, values in zip(facts.data_rows, rows):
            paint(ws, r_idx, values)
    _finish(ws, facts.header_row, len(cols), last)
    return facts


def _paint_macro(ws, row, values):
    r2 = values[3]
    if r2 is not None:
        cell = ws.cell(row, 4)
        if r2 >= 0.50:
            cell.fill, cell.font = RED_FILL, RED_FONT
        elif r2 >= 0.30:
            cell.fill, cell.font = AMBER_FILL, AMBER_FONT
        elif r2 >= 0.10:
            cell.fill, cell.font = GREEN_FILL, GREEN_FONT
    n = len(MACRO_COLS)
    esp, hys = values[n - 2], values[n - 1]
    if esp is not None:
        cell = ws.cell(row, n - 1)
        if esp > 0.01:
            cell.fill, cell.font = GREEN_FILL, GREEN_FONT
        elif esp < -0.02:
            cell.fill, cell.font = RED_FILL, RED_FONT
    if hys is not None:
        cell = ws.cell(row, n)
        if hys > -0.01:
            cell.fill, cell.font = GREEN_FILL, GREEN_FONT
        elif hys < -0.05:
            cell.fill, cell.font = RED_FILL, RED_FONT


def build_macro(ws, conn, today: Optional[date] = None):
    return _build_plain(ws, conn, "SENSIBILIDADES MACRO POR FONDO (betas OLS sobre rentabilidad nominal, 23 factores)",
                        MACRO_COLS, q_macro_betas, _paint_macro)


def _paint_persistencia(ws, row, values):
    v = values[4]
    if v is None:
        return
    cell = ws.cell(row, 4 + RANK_OFFSET)
    cell.fill, cell.font = ((GREEN_FILL, GREEN_FONT) if v >= 0.60 else
                            (AMBER_FILL, AMBER_FONT) if v >= 0.40 else (RED_FILL, RED_FONT))


def build_persistencia(ws, conn, today: Optional[date] = None):
    today = today or date.today()
    row = _title(ws, 1, "PERSISTENCIA DEL ALPHA: % de ventanas moviles de 3 años por encima de la categoria",
                 _rank_width(PERS_COLS))
    rows = q_persistencia(conn)
    _check_width(ws, [c.label for c in PERS_COLS], rows)
    facts = SheetFacts(PERS_COLS, 0)
    last = _write_ranking(ws, row, PERS_COLS, rows, today, facts, _paint_persistencia) - 1
    _finish(ws, facts.header_row, _rank_width(PERS_COLS), last)
    return facts


def build_divisa(ws, conn, today: Optional[date] = None):
    return _build_plain(ws, conn, "FACTOR DIVISA: contribucion del tipo de cambio en pp por año (vista del inversor EUR); "
                                  "'% del retorno' vacio = n/d (rentabilidad total por debajo del minimo de P2)", DIVISA_COLS,
                        q_divisa)


def build_regime_returns(ws, conn, today: Optional[date] = None):
    return _build_plain(ws, conn, "RENTABILIDAD POR REGIMEN MACRO (nom.; min. 12 meses en el regimen; "
                                  + ", ".join(f"{_REGIME_ALIAS[s]} = {lbl}" for s, lbl in _REGIMES_ORDER) + ")",
                        REGIME_COLS, q_regime_returns)


def build_tendencia(ws, conn, today: Optional[date] = None):
    return _build_plain(ws, conn, "TENDENCIA Y POSICION RELATIVA: pendiente del Sharpe y percentil frente a la categoria "
                                  "(ventanas moviles de 3 y 5 años, nom.)", TEND_COLS, q_tendencia)


FUERA_HEADERS = ["ISIN", "Nombre", "Naturaleza", "Último NAV", "Estado fuente NAV", "Filas de metricas"]


def build_fuera_universo(ws, conn, today: Optional[date] = None):
    """Apendice (R1): fondos con in_current_universe = 0. No aparecen en ninguna otra hoja."""
    row = _title(ws, 1, "FONDOS FUERA DEL UNIVERSO ACTUAL (cuarentena de NAV, retirados del maestro u otros)",
                 len(FUERA_HEADERS))
    _apply_header(ws, FUERA_HEADERS, row)
    header = row
    row += 1
    for r in q_fuera_universo(conn):
        for c, v in enumerate(r, 1):
            cell = ws.cell(row, c, v)
            cell.font = _font()
            if c == 4 and v is not None:
                cell.number_format = "yyyy-mm-dd"
        row += 1
    _finish(ws, header, len(FUERA_HEADERS), row - 1)


APPENDIX_SHEET = "13_Fuera_Universo"

SHEETS = [
    ("0_Portada",          build_portada,        True),
    ("1_Estado",           build_estado,         False),
    ("2_SRRI",             build_srri,           False),
    ("3_Rentabilidad",     build_rentabilidad,   False),
    ("3b_Preservacion",    build_preservacion,   False),
    ("4_Riesgo",           build_riesgo,         False),
    ("5_Consistencia",     build_consistencia,   False),
    ("6_Crisis",           build_crisis,         False),
    ("8_Macro_Betas",      build_macro,          False),
    ("9_Persistencia",     build_persistencia,   False),
    ("10_Divisa",          build_divisa,         False),
    ("11_Regimen_Ret",     build_regime_returns, False),
    ("12_Tendencia",       build_tendencia,      False),
    (APPENDIX_SHEET,       build_fuera_universo, False),
]

# ============================================================
# Puerta de contenido (R18)
# ============================================================


def _check(code, ok, detail, *, warn_only=False) -> dict:
    status = "PASS" if ok else ("WARN" if warn_only else "FAIL")
    return {"code": code, "status": status, "detail": detail}


def _col_offset(sheet: str) -> int:
    """Columna de la primera columna de la especificacion: RANK_OFFSET en las hojas de ranking (antes van RANK_PREFIX / Motivo)."""
    return RANK_OFFSET if sheet in RANKING_SHEETS else 1


def check_universe(wb, universe_isins: set) -> dict:
    bad = []
    for ws in wb.worksheets:
        if ws.title in (APPENDIX_SHEET, "0_Portada", "1_Estado"):
            continue
        for row in ws.iter_rows():
            for cell in row:
                v = cell.value
                if isinstance(v, str) and _ISIN_RE.match(v) and v not in universe_isins:
                    bad.append(f"{ws.title}!{cell.coordinate}={v}")
    return _check("UNIVERSE", not bad, f"{len(bad)} ISIN fuera del universo" + (f": {bad[:5]}" if bad else ""))


def check_srri_buckets(wb, facts: dict, population: int) -> dict:
    f = facts.get("2_SRRI")
    if f is None or f.srri_rows is None:
        return _check("SRRI_BUCKETS", False, "hoja 2_SRRI sin cubos registrados")
    ws = wb["2_SRRI"]
    first, last = f.srri_rows
    total = sum(int(ws.cell(r, 2).value or 0) for r in range(first, last + 1))
    return _check("SRRI_BUCKETS", total == population,
                  f"suma de cubos {total} frente a poblacion {population} (fondos del universo con srri_nav)")


def check_basis(wb, facts: dict) -> dict:
    problems = []
    for sheet, cols in SHEET_COLS.items():
        for c in cols:
            if c.src == "metric" and c.real_flag == 1 and (sheet != PRESERVATION_SHEET or c.basis != "real"):
                problems.append(f"{sheet}: {c.header} es real fuera del bloque de preservacion")
            if sheet != PRESERVATION_SHEET and c.basis == "real":
                problems.append(f"{sheet}: {c.header} etiquetada real")
    for sheet, f in facts.items():
        if sheet not in wb.sheetnames or not f.header_row:
            continue
        ws, off = wb[sheet], _col_offset(sheet)
        written = [ws.cell(f.header_row, off + i).value for i in range(len(f.cols))]
        expected = [c.label for c in f.cols]
        if written != expected:
            problems.append(f"{sheet}: cabecera escrita distinta de la especificacion")
    return _check("BASIS", not problems, "una base por fila" if not problems else "; ".join(problems[:5]))


def check_history(wb, facts: dict, today: date) -> dict:
    bad = []
    for sheet in RANKING_SHEETS:
        f = facts.get(sheet)
        if f is None:
            continue
        ws, off = wb[sheet], _col_offset(sheet)
        i_m = next(i for i, c in enumerate(f.cols) if c.src == "meses")
        i_n = next(i for i, c in enumerate(f.cols) if c.src == "last_nav")
        for r in f.ranked_rows:
            meses, nav = ws.cell(r, off + i_m).value, ws.cell(r, off + i_n).value
            if isinstance(nav, datetime):
                nav = nav.date()
            if not rank_eligibility(meses, nav, today)[0]:
                bad.append(f"{sheet}!{r}")
    return _check("HISTORY", not bad, f"{len(bad)} fondos con posicion sin historia o NAV reciente"
                  + (f": {bad[:5]}" if bad else ""))


def check_reconciliation(wb, facts: dict, conn, seed) -> dict:
    """Una muestra de filas de cada hoja se compara celda a celda con una lectura independiente de fund_metrics y
    nav_sources: el valor escrito debe ser exactamente el almacenado por su escala (R6: sin redondeo)."""
    rng = random.Random(str(seed))
    mismatches, compared = [], 0
    for sheet, f in facts.items():
        metric_cols = [(i, c) for i, c in enumerate(f.cols) if c.src in ("metric", "meses", "last_nav")]
        if not metric_cols or not f.data_rows or sheet not in wb.sheetnames:
            continue
        ws, off = wb[sheet], _col_offset(sheet)
        i_isin = next(i for i, c in enumerate(f.cols) if c.src == "isin")
        sample = rng.sample(f.data_rows, min(RECON_SAMPLE, len(f.data_rows)))
        isins = [ws.cell(r, off + i_isin).value for r in sample]
        metrics = sorted({c.metric for _, c in metric_cols if c.src == "metric"} | {"return_ann"})
        db = {}
        for isin, metric, horizon, rf, value, src_rows in conn.execute(_RECON_SQL, (isins, metrics)).fetchall():
            db[(isin, metric, horizon, int(rf))] = (None if value is None else float(value), src_rows)
        navs = {r[0]: r[1] for r in conn.execute(_RECON_NAV_SQL, (isins,)).fetchall()}
        for r, isin in zip(sample, isins):
            for i, c in metric_cols:
                cell = ws.cell(r, off + i).value
                if c.src == "metric":
                    stored = db.get((isin, c.metric, c.horizon, c.real_flag), (None, None))[0]
                    expected = None if stored is None else stored * c.scale
                elif c.src == "meses":
                    expected = db.get((isin, "return_ann", "since_inception", 0), (None, None))[1]
                else:
                    expected = navs.get(isin)
                    if isinstance(cell, datetime):
                        cell = cell.date()
                compared += 1
                if cell != expected:
                    mismatches.append(f"{sheet}!{get_column_letter(off + i)}{r} {isin} {c.label}: {cell!r} != {expected!r}")
    return _check("RECONCILIATION", not mismatches,
                  f"{compared} celdas comparadas, {len(mismatches)} distintas" + (f": {mismatches[:3]}" if mismatches else ""))


_COMPLETENESS_SQL = """
    SELECT m.isin, m.metric, m.horizon, m.real_flag, m.value
    FROM fund_master fm
    JOIN fund_metrics m ON m.isin = fm.ISIN
    WHERE fm.in_current_universe = 1 AND m.metric = ANY(%s)
"""


def check_completeness(facts: dict, conn) -> dict:
    """Cada hoja con seleccion declarada (SHEET_SELECTION) tiene tantas filas de datos como fondos del universo la
    cumplen segun una lectura independiente de fund_metrics: una hoja vacia o recortada no pasa."""
    terms = [t for sel in SHEET_SELECTION.values() for t in _selection_terms(sel)]
    db: dict = {}
    for isin, metric, horizon, rf, value in conn.execute(_COMPLETENESS_SQL, (sorted({t[0] for t in terms}),)).fetchall():
        db[(isin, metric, horizon, int(rf))] = None if value is None else float(value)
    isins = {k[0] for k in db}

    def lookup(isin, metric, horizon, rf):
        key = (isin, metric, horizon, rf)
        return key in db, db.get(key)

    bad = []
    for sheet, sel in SHEET_SELECTION.items():
        f = facts.get(sheet)
        expected = sum(1 for i in isins if selected(lookup, i, sel))
        written = len(f.data_rows) if f is not None else 0
        if written != expected:
            bad.append(f"{sheet}: {written} filas frente a {expected}")
    return _check("COMPLETENESS", not bad, f"{len(SHEET_SELECTION)} hojas con todas sus filas" if not bad
                  else "; ".join(bad[:5]))


def check_crisis_invariant(wb, facts: dict) -> dict:
    """R7: en una ventana, la rentabilidad acumulada nunca es menor que el max drawdown de la misma serie (NAV_fin / NAV_inicio >=
    NAV_fin / pico >= 1 + max_dd). Una celda acumulada que lo incumple no es una rentabilidad acumulada de esa ventana."""
    f = facts.get("6_Crisis")
    if f is None:
        return _check("CRISIS_INVARIANT", False, "hoja 6_Crisis sin filas registradas")
    ws, off, bad, n = wb["6_Crisis"], _col_offset("6_Crisis"), [], 0
    labels = [c.label for c in f.cols]
    for h in CRISIS_SHOWN:
        i_cum = labels.index(Col(_crisis_cum_header(h), "derived", basis="nom").label)
        i_dd = labels.index(_pct(f"Max DD % {h[-4:]}", "max_dd", horizon=h).label)
        for r in f.data_rows:
            cum, dd = ws.cell(r, off + i_cum).value, ws.cell(r, off + i_dd).value
            if cum is None or dd is None:
                continue
            n += 1
            if cum < dd - 1e-6:
                bad.append(f"6_Crisis!{r} {h}: {cum:.4f} < {dd:.4f}")
    return _check("CRISIS_INVARIANT", not bad, f"{n} pares acumulada/max DD, {len(bad)} incoherentes" + (f": {bad[:3]}" if bad else ""))


def check_nature_rank(wb, facts: dict) -> dict:
    """R14: en cada ranking, la posicion global va de 1 a N sin huecos y la posicion y el percentil dentro de la naturaleza son los
    que corresponden a ese orden, leidos de las celdas escritas."""
    bad = []
    for sheet in RANKING_SHEETS:
        f = facts.get(sheet)
        if f is None or not f.ranked_rows:
            continue
        ws, off = wb[sheet], _col_offset(sheet)
        i_nat = next(i for i, c in enumerate(f.cols) if c.src == "nature")
        cells = [(ws.cell(r, 1).value, ws.cell(r, 2).value, ws.cell(r, 3).value, ws.cell(r, off + i_nat).value)
                 for r in f.ranked_rows]
        if [c[0] for c in cells] != list(range(1, len(cells) + 1)):
            bad.append(f"{sheet}: posicion global con huecos")
        for (_, npos, pctl, _), (epos, _, epct) in zip(cells, nature_positions([c[3] for c in cells])):
            if npos != epos or (pctl is None) != (epct is None) or (pctl is not None and abs(pctl - epct) > 1e-9):
                bad.append(f"{sheet}: posicion en naturaleza incoherente")
                break
    return _check("RANK_WITHIN_NATURE", not bad, f"{len(RANKING_SHEETS)} rankings coherentes" if not bad else "; ".join(bad[:5]))


def check_unique_keys(facts: dict) -> dict:
    dups = sum(f.panel_duplicates for f in facts.values())
    return _check("UNIQUE_KEYS", dups == 0, f"{dups} claves (isin, metric, horizon, real_flag) repetidas")


def check_audit_order(conn) -> dict:
    """Informativa en el slice 1: la auditoria P2 persistida del ciclo corre despues del export (PASO 4); la
    portada dice si la ultima auditoria cubre los datos actuales. El orden lo cambia el launcher, aparte."""
    try:
        audit = conn.execute(_LATEST_P2_AUDIT_SQL).fetchone()
        max_ts = conn.execute(_MAX_LOAD_TS_SQL).fetchone()[0]
    except Exception as e:                                              # noqa: BLE001 -- informativa
        conn.rollback()
        return _check("AUDIT_ORDER", False, f"no se pudo leer la auditoria P2: {e}", warn_only=True)
    if audit is None:
        return _check("AUDIT_ORDER", False, "sin auditoria P2 FULL persistida", warn_only=True)
    ok = max_ts is None or audit[2] >= max_ts
    return _check("AUDIT_ORDER", ok, f"ultima auditoria P2 {audit[0]} ({audit[1]}, {audit[2]:%Y-%m-%d %H:%M}); "
                  + ("cubre los datos actuales" if ok else f"anterior a los datos (load_ts {max_ts:%Y-%m-%d %H:%M})"),
                  warn_only=True)


def run_report_gate(wb, conn, facts: dict, today: date, seed) -> dict:
    universe = {r[0] for r in conn.execute(_UNIVERSE_ISINS_SQL).fetchall()}
    population = conn.execute(_SRRI_POPULATION_SQL).fetchone()[0]
    checks = [check_universe(wb, universe), check_srri_buckets(wb, facts, population), check_basis(wb, facts),
              check_history(wb, facts, today), check_completeness(facts, conn), check_crisis_invariant(wb, facts),
              check_nature_rank(wb, facts),
              check_reconciliation(wb, facts, conn, seed),
              check_unique_keys(facts), check_audit_order(conn)]
    verdict = VERIFIED if all(c["status"] != "FAIL" for c in checks) else UNVERIFIED
    return {"verdict": verdict, "checks": checks}


def data_state(conn) -> dict:
    """R5: el estado de los datos del informe, con la huella de linaje de FND-0306 (shared/governance/lineage.py, sin una segunda huella):
    filas, fondos y pares (algorithm_version, batch_id) de fund_metrics del universo, su digest, el ultimo load_ts, las filas por version
    de calculo y el codigo que genero el informe. Informativo: un fallo queda como {"error"}, nunca tumba el libro."""
    from shared.governance import lineage, run_identity
    try:
        isins = [r[0] for r in conn.execute(_UNIVERSE_ISINS_SQL).fetchall()]
        rows = lineage.load_lineage_rows(conn, isins)
        fp = lineage.fingerprint(rows)
        vintages: dict = {}
        for _, av, _, n in rows:
            vintages[str(av)] = vintages.get(str(av), 0) + int(n)
        max_ts = conn.execute(_MAX_LOAD_TS_SQL).fetchone()[0]
    except Exception as e:                                              # noqa: BLE001 -- informativo
        conn.rollback()
        return {"error": f"{type(e).__name__}: {e}"}
    sha, clean = run_identity.git_state()
    return {"lineage_token": fp.token(), "lineage": fp.as_dict(), "max_load_ts": max_ts,
            "vintages": dict(sorted(vintages.items(), key=lambda kv: (-kv[1], kv[0]))),
            "generator_sha": sha, "generator_clean": clean, "calc_version_code": run_identity.calc_version()}


def _state_lines(state: dict) -> list:
    if "error" in state:
        return [("Estado de los datos", f"no disponible: {state['error']}")]
    lin = state["lineage"]
    vint = ", ".join(f"{k}: {v:,}" for k, v in list(state["vintages"].items())[:4])
    code = state["generator_sha"] or "desconocido"
    if state["generator_clean"] is False:
        code += " (con cambios locales)"
    return [("Huella de linaje (FND-0306)", f"{state['lineage_token']}  {lin['rows']:,} filas, {lin['funds']:,} fondos, "
                                            f"{lin['pairs']:,} pares (version, batch)"),
            ("Ultimo load_ts", str(state["max_load_ts"])),
            ("Filas por version de calculo", vint),
            ("Codigo del informe", f"{code}; CALC_VERSION del codigo {state['calc_version_code']}")]


def stamp_cover(ws, gate: dict, state: Optional[dict] = None):
    """Inserta encima de la portada el veredicto de la puerta (R18) y el estado de los datos (R5)."""
    lines = _state_lines(state) if state is not None else []
    n = len(gate["checks"]) + 2 + (len(lines) + 2 if lines else 0)
    ws.insert_rows(1, amount=n)
    ok = gate["verdict"] == VERIFIED
    head = ws.cell(1, 1, f"PUERTA DE CONTENIDO: {gate['verdict']}")
    note = ws.cell(1, 2, "Contenido comprobado contra la base de datos." if ok else
                   "NO USAR PARA DECISIONES: el contenido no supero la puerta; ver los controles en FAIL.")
    for c in (head, note):
        c.fill = GREEN_FILL if ok else RED_FILL
        c.font = _font(bold=True, color="276221" if ok else "9C0006", size=11)
    for k, chk in enumerate(gate["checks"], 2):
        ws.cell(k, 1, f"{chk['code']}: {chk['status']}").font = _font(
            bold=True, color={"PASS": "276221", "WARN": "9C5700", "FAIL": "9C0006"}[chk["status"]])
        ws.cell(k, 2, chk["detail"]).font = _font()
    if lines:
        k = len(gate["checks"]) + 3
        for c in (ws.cell(k, 1, "ESTADO DE LOS DATOS"), ws.cell(k, 2, "")):
            c.font, c.fill = TITLE_FONT, TITLE_FILL
        for j, (a, b) in enumerate(lines, k + 1):
            ws.cell(j, 1, a).font = _font(bold=True)
            ws.cell(j, 2, b).font = _font()


# ============================================================
# Orquestador
# ============================================================

def build_workbook(conn, ts_str: str, today: date):
    """Construye todas las hojas de SHEETS. Una hoja que falla queda con una celda de error y cuenta en `failed`.

    Returns:
        (workbook, facts por hoja, failed)
    """
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    failed = 0
    facts: dict = {}
    for sheet_name, builder, needs_ts in SHEETS:
        t0 = time.time()
        ws = wb.create_sheet(sheet_name)
        try:
            result = builder(ws, conn, ts_str, today) if needs_ts else builder(ws, conn, today)
            if isinstance(result, SheetFacts):
                facts[sheet_name] = result
            print(f"  [{sheet_name}] OK ({time.time() - t0:.1f}s)")
        except Exception as e:
            failed += 1
            ws["A1"] = f"ERROR al generar esta hoja: {e}"
            ws["A1"].font = _font(bold=True, color="9C0006")
            print(f"  [{sheet_name}] ERROR: {e}")
            conn.rollback()                 # Postgres aborta la transaccion tras un error: las hojas siguientes la necesitan
    return wb, facts, failed


def export(output_dir: Path, min_fondos: int = 100, today: Optional[date] = None) -> tuple[Path, int]:
    """Exporta las metricas P2 a Excel y pasa la puerta de contenido (R18).

    Cada hoja se construye en su propio try/except: una hoja que falla se degrada a una celda de error y cuenta en
    failed_sheets. El resultado de la puerta queda en la portada, en `<libro>.gate.json` y en
    `export.last_gate` (la usa el punto de entrada para --strict-gate).

    Returns:
        (out_path, failed_sheets)
    """
    conn = get_connection()
    _schema_failures = 0
    try:
        assert_schema_alignment(conn)
    except AssertionError as schema_err:
        _schema_failures = 1
        print(f"[export_metrics] ERROR schema (RC propagará): {schema_err}")

    fondos = conn.execute("SELECT COUNT(DISTINCT isin) FROM fund_metrics").fetchone()[0]
    if fondos < min_fondos:
        print(f"AVISO: Solo {fondos} fondos procesados (minimo esperado: {min_fondos}).")
        print("El pipeline puede no haber terminado. Usa --min-fondos 0 para forzar.")

    ts = datetime.now()
    today = today or ts.date()
    ts_str = ts.strftime("%Y-%m-%d %H:%M:%S")
    ts_file = ts.strftime("%Y%m%d_%H%M%S")
    output_dir.mkdir(parents=True, exist_ok=True)
    out_path = output_dir / f"p2_metricas_{ts_file}.xlsx"

    wb, facts, failed_sheets = build_workbook(conn, ts_str, today)
    failed_sheets += _schema_failures

    try:
        gate = run_report_gate(wb, conn, facts, today, ts_file)
    except Exception as e:                                              # noqa: BLE001 -- la puerta nunca tumba el libro
        conn.rollback()
        gate = {"verdict": UNVERIFIED, "checks": [_check("GATE", False, f"la puerta no pudo ejecutarse: {e}")]}
    if failed_sheets:
        gate["checks"].append(_check("SHEETS", False, f"{failed_sheets} hoja(s) con error"))
        gate["verdict"] = UNVERIFIED
    state = data_state(conn)
    stamp_cover(wb["0_Portada"], gate, state)
    conn.close()
    wb.save(str(out_path))
    gate_path = out_path.with_suffix(".gate.json")
    gate_path.write_text(json.dumps({"report": out_path.name, "generated": ts_str, **gate, "data_state": state}, ensure_ascii=False,
                                    indent=2, default=str), encoding="utf-8")
    export.last_gate = gate
    print(f"\nExcel generado: {out_path}")
    print(f"Puerta de contenido: {gate['verdict']} ({gate_path.name})")
    for chk in gate["checks"]:
        print(f"  {chk['code']}: {chk['status']} -- {chk['detail']}")
    if gate["verdict"] != VERIFIED:
        print(f"[GATE:P2_REPORT_UNVERIFIED] {out_path.name}: el contenido no supero la puerta", file=sys.stderr)
    if failed_sheets:
        print(f"AVISO: {failed_sheets} hoja(s) con error — revisar celdas A1 marcadas.")
    return out_path, failed_sheets


export.last_gate = None


# ============================================================
# Entry point
# ============================================================

def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Exporta metricas P2 a Excel (diagnostico; puerta de contenido R18)")
    parser.add_argument(
        "--output", default=str(REPORT_DIRS["p2"]),
        help="Directorio de salida (default: out/reports/p2/ bajo raiz del proyecto)")
    parser.add_argument(
        "--min-fondos", type=int, default=2500,
        help="Minimo de fondos procesados para continuar (default: 2500)")
    parser.add_argument(
        "--strict-gate", action="store_true",
        help=f"un libro NO VERIFICADO sale con RC {GATE_RC} (sin la opcion: aviso [GATE:P2_REPORT_UNVERIFIED] y RC 0)")
    args = parser.parse_args(argv)

    print("\nExportando metricas P2...")
    print(f"  Salida:  {args.output}\\")
    print()

    _, failed = export(output_dir=Path(args.output), min_fondos=args.min_fondos)
    if failed:
        return 1
    if args.strict_gate and (export.last_gate or {}).get("verdict") != VERIFIED:
        return GATE_RC
    return 0


if __name__ == "__main__":
    from shared.backlog_client import install_excepthook
    install_excepthook(object_name="export_metrics.py")     # unhandled failure -> backlog ticket
    sys.exit(main())
