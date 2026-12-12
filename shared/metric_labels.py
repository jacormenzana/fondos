# shared/metric_labels.py
# -*- coding: utf-8 -*-
"""
FND-0428: the ONE source of the header and the definition of every metric column the monthly report (sheet 1_Cartera) shows (P#11).

Why it exists: the report showed "Retorno real %" for a figure that is an ANNUALIZED, IPC-deflated, SINCE-INCEPTION return, and "Exceso obj %" subtracted a
NOMINAL objective from it. A reader took 8.08% for a year-to-date or twelve-month return. Every displayed column is now declared here with the
(metric, horizon, real_flag) it reads, so a header can never hide its horizon or its basis, and a test fails when a displayed column has no entry.

Language: one language per column (P#8): Spanish, like the rest of the report. Pure (no database, no pandas): the labels are data.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class MetricLabel:
    metric: str
    horizon: str
    real_flag: int
    label: str          # the column header
    definition: str     # the legend line printed under the sheet


_LABELS = (
    # FND-0471 (owner ruling 2026-12-12, case IE00B8JDQ960): the stored returns are the EUR view (shared/eur_nav.py), so the header and legend say EUR
    MetricLabel("return_cum", "ytd", 0, "Rent. YTD % (nominal, EUR)",
                "Rentabilidad acumulada del año natural hasta el último VL del fondo; nominal; no anualizada; en EUR: el VL de una clase en otra divisa se "
                "convierte al tipo de referencia del BCE de su fecha, así que incluye el efecto divisa (una clase sin cobertura puede ganar en EUR y perder en "
                "su divisa). Un fondo lanzado este año muestra la rentabilidad desde su primer VL."),
    # FND-0492 A1/N4: replaces "Rent. 1A" (rolling_1y dropped its base month: 11 monthly returns, often to an intra-month VL)
    MetricLabel("return_cum", "trailing_12m_closed", 0, "Rent. 12M cerrados % (nominal, EUR)",
                "Rentabilidad entre dos cierres de mes naturales separados exactamente 12 meses (el último mes cerrado del fondo y el mismo mes un año antes); "
                "nominal; en EUR: el VL de una clase en otra divisa se convierte al tipo de referencia del BCE de su fecha, así que incluye el efecto divisa; "
                "un VL de un mes aún abierto no cuenta. N/D (<12m): el fondo no tiene 12 meses cerrados."),
    MetricLabel("return_cum", "trailing_1m_closed", 0, "Rent. 1M cerrado % (nominal, EUR)",
                "Entre dos cierres de mes naturales separados exactamente 1 mes; mismo último cierre que «Rent. 12M cerrados»; nominal; en EUR; no anualizada. N/D: el fondo no tiene esos dos cierres."),
    MetricLabel("return_cum", "trailing_3m_closed", 0, "Rent. 3M cerrados % (nominal, EUR)",
                "Entre dos cierres de mes naturales separados exactamente 3 meses; mismo último cierre que «Rent. 12M cerrados»; nominal; en EUR; no anualizada. N/D: el fondo no tiene esos dos cierres."),
    MetricLabel("return_cum", "trailing_6m_closed", 0, "Rent. 6M cerrados % (nominal, EUR)",
                "Entre dos cierres de mes naturales separados exactamente 6 meses; mismo último cierre que «Rent. 12M cerrados»; nominal; en EUR; no anualizada. N/D: el fondo no tiene esos dos cierres."),
    MetricLabel("return_ann", "rolling_3y", 0, "Rent. 3A cerrados % anualiz. (nominal, EUR)",
                "Entre dos cierres de mes naturales separados exactamente 36 meses; mismo último cierre que «Rent. 12M cerrados»; nominal; en EUR; anualizada. N/D: el fondo no tiene esos dos cierres."),
    MetricLabel("return_ann", "rolling_5y", 0, "Rent. 5A cerrados % anualiz. (nominal, EUR)",
                "Entre dos cierres de mes naturales separados exactamente 60 meses; mismo último cierre que «Rent. 12M cerrados»; nominal; en EUR; anualizada. N/D: el fondo no tiene esos dos cierres."),
    MetricLabel("return_ann", "since_inception", 1, "Rent. desde inicio % anualiz. (real IPC)",
                "Rentabilidad geométrica ANUALIZADA desde el primer VL del fondo, deflactada por el IPC de España. No es un dato del último año."),
    MetricLabel("return_ann", "since_inception", 0, "Rent. desde inicio % anualiz. (nominal)",
                "Rentabilidad geométrica anualizada desde el primer VL del fondo; nominal."),
    MetricLabel("max_dd", "since_inception", 0, "Max DD % (desde inicio)",
                "Máxima caída desde un máximo, sobre todo el historial del fondo; nominal."),
    MetricLabel("fx_contribution_ann", "since_inception", 0, "Divisa contrib. % anualiz. (desde inicio)",
                "Contribución anualizada de la divisa a la rentabilidad en EUR, sobre todo el historial; nominal."),
    MetricLabel("beta_oil", "since_inception", 0, "Beta petróleo (desde inicio)", "Sensibilidad al petróleo (WTI), regresión sobre todo el historial."),
    MetricLabel("beta_rate_eu", "since_inception", 0, "Beta tipos UE (desde inicio)", "Sensibilidad a los tipos de la zona euro, regresión sobre todo el historial."),
    MetricLabel("beta_rate_us", "since_inception", 0, "Beta tipos EE.UU. (desde inicio)", "Sensibilidad a los tipos de EE.UU., regresión sobre todo el historial."),
    MetricLabel("macro_r2", "since_inception", 0, "R² macro (desde inicio)", "Poder explicativo del modelo macro, sobre todo el historial."),
    MetricLabel("alpha_persistence", "since_inception", 0, "Persistencia alfa (desde inicio)", "Proporción de ventanas con alfa positivo frente a su categoría, sobre todo el historial."),
    MetricLabel("srri_nav", "since_inception", 0, "SRRI calculado (desde inicio)", "SRRI estimado a partir de la volatilidad realizada de todo el historial."),
    MetricLabel("short_max_drawdown", "rolling_6m", 0, "DD corto 6M %", "Máxima caída de los últimos 6 meses, sobre VL diarios."),
    MetricLabel("short_vol_adj", "rolling_3m", 0, "Vol ajustada 3M %", "Volatilidad ajustada por iliquidez de los últimos 3 meses, sobre VL diarios."),
    MetricLabel("short_liquidity_flag", "rolling_6m", 0, "Indicador liquidez 6M", "Indicador de VL poco fiables en los últimos 6 meses (0 a 1)."),
)

# FND-0438 2b (T3): the closed-month windows shown at the end of 1_Cartera while TRAILING_WINDOW_CLOSED_MONTH_ENABLED is ON: (metric, horizon, months, annualised).
# Their definitions describe the closed-month rule, so the legend leaves them out while the switch is OFF.
CLOSED_WINDOW_COLUMNS = (("return_cum", "trailing_1m_closed", 1, False), ("return_cum", "trailing_3m_closed", 3, False), ("return_cum", "trailing_6m_closed", 6, False),
                         ("return_ann", "rolling_3y", 36, True), ("return_ann", "rolling_5y", 60, True))

_INDEX = {(m.metric, m.horizon, m.real_flag): m for m in _LABELS}

# Columns of the sheet that are not a fund_metrics row: the header says what the number is.
REPORT_ONLY_LABELS = {
    "peso": MetricLabel("", "", 0, "Peso %", "Peso del fondo en la cartera maestra."),
    "score": MetricLabel("", "", 0, "Score (v1, régimen del escenario)", "Puntuación compuesta v1 calculada bajo el régimen del escenario."),
    "objetivo": MetricLabel("", "", 0, "Obj. IPC+M3 % (nominal anual)", "Objetivo de la cartera: IPC + M3 interanual (nominal, anual)."),
    "exceso": MetricLabel("", "", 0, "Exceso 12M vs obj. % (nominal)", "Rent. 12M cerrados (nominal) menos el objetivo nominal anual: misma base y mismo plazo de 12 meses."),
    "fin_ventana_12m": MetricLabel("", "", 0, "Fin ventana 12M", "Último cierre de mes de la ventana de «Rent. 12M cerrados»; la ventana empieza en el cierre del mismo mes un año antes."),
    "historia": MetricLabel("", "", 0, "Historia (años)", "Años entre el primer y el último VL mensual del fondo."),
    "fecha_vl": MetricLabel("", "", 0, "Fecha último VL", "Fecha del último VL del fondo: todas las rentabilidades de la fila son a esa fecha."),
    "vl_obsoleto": MetricLabel("", "", 0, "VL obsoleto", "SI si el último VL es anterior al límite de antigüedad de P3 (`P3_FUND_NAV_MAX_AGE_DAYS`); NO si no lo es."),
    # FND-0492 G2: fees as ratios (shared/fee_scales.py); a value outside 0-10 % or missing is N/D
    "ocf": MetricLabel("", "", 0, "Gastos corrientes (OCF) %", "Gasto corriente anual del KID. Ya está descontado en el VL: no se resta otra vez de las rentabilidades."),
    "entrada_db": MetricLabel("", "", 0, "Comisión entrada DB %", "Comisión de suscripción que aplica Deutsche Bank según su ficha mensual (una vez, a la compra)."),
    "salida": MetricLabel("", "", 0, "Comisión salida %", "Comisión de reembolso aplicada que declara el KID (una vez, a la venta)."),
    # FND-0492 G1: the label carries the fee basis; formula in shared/fee_scales.NET_ESTIMATE_FORMULA (H = shared.config.NET_ESTIMATE_FEE_AMORTISATION_MONTHS)
    "neta_12m": MetricLabel("", "", 0, "Rent. neta est. 12M %",
                            "Rent. 12M cerrados (el VL ya descuenta el OCF: no se resta otra vez) menos la custodia DB anual (mientras no se conoce cuenta 0: PROVISIONAL) "
                            "menos (comisión de entrada DB + comisión de salida) / H x 12, con H = 12 meses. N/D (no contratable DB): la clase no se puede comprar en DB; "
                            "N/D: sin 12 meses cerrados o con una comisión desconocida."),
    # FND-0438 safeguard 1 (owner 2026-12-12): the header states the access threshold, read from shared.config.CLASS_ACCESS_MIN_CAP (report_label)
    "acceso_db": MetricLabel("", "", 0, "Acceso DB",
                             "Si la clase se puede comprar en Deutsche Bank: Accesible cuando el mínimo de suscripción de DB (ficha mensual; el KID desempata) "
                             "no supera el umbral, en la divisa de la clase; NO accesible si lo supera o hay una restricción de inversor; Desconocido sin "
                             "mínimo publicado. Una alternativa accesible del mismo subfondo se nombra. Informativo: la columna no cambia la selección."),
}


def access_threshold_text() -> str:
    """'10.000 en la divisa de la clase': CLASS_ACCESS_MIN_CAP (shared.config) with the Spanish thousands separator. Read at call time."""
    from shared import config
    return f"{float(config.CLASS_ACCESS_MIN_CAP):,.0f}".replace(",", ".") + " en la divisa de la clase"


def metric_label(metric: str, horizon: str, real_flag: int) -> MetricLabel:
    """The declared label of (metric, horizon, real_flag). A KeyError means a displayed column has no scoped definition: declare it here."""
    try:
        return _INDEX[(metric, horizon, int(real_flag))]
    except KeyError:
        raise KeyError(f"no report label declared for metric={metric!r} horizon={horizon!r} real_flag={real_flag!r} (shared/metric_labels.py)") from None


def label_for(metric: str, horizon: str, real_flag: int) -> str:
    return metric_label(metric, horizon, real_flag).label


def net_estimate_basis() -> str:
    """The fee basis of every net figure: PROVISIONAL while the DB custody rate is unknown (shared.config.NET_ESTIMATE_DB_CUSTODY_ANNUAL None, FND-0438 D1),
    else the rate used. Read at call time, so setting the rate relabels the next report."""
    from shared import config
    rate = getattr(config, "NET_ESTIMATE_DB_CUSTODY_ANNUAL", None)
    return config.NET_ESTIMATE_PROVISIONAL_LABEL if rate is None else f"custodia DB {float(rate) * 100:.2f}% anual"


def report_label(key: str) -> str:
    """The header of a report-only column; the net estimate carries its fee basis (FND-0492 G1), the DB access column its threshold (FND-0438)."""
    label = REPORT_ONLY_LABELS[key].label
    if key == "neta_12m":
        return f"{label} ({net_estimate_basis()})"
    if key == "acceso_db":
        return f"{label} (mínimo hasta {access_threshold_text()})"
    return label


def legend_lines(keys=None) -> list:
    """`header: definition` lines for the legend footer, for the declared metric labels (all, in declaration order; the closed-window columns only while the sheet
    shows them) plus the report-only ones named in `keys`."""
    from shared import config
    hidden = set() if config.TRAILING_WINDOW_CLOSED_MONTH_ENABLED else {c[:2] for c in CLOSED_WINDOW_COLUMNS}
    out = [f"{m.label}: {m.definition}" for m in _LABELS if (m.metric, m.horizon) not in hidden]
    for k in (REPORT_ONLY_LABELS if keys is None else keys):
        out.append(f"{report_label(k)}: {REPORT_ONLY_LABELS[k].definition}")
    return out
