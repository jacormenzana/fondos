# proyecto2/src/calculations/macro_sensitivity.py
# -*- coding: utf-8 -*-
"""
Calculo de sensibilidades individuales de cada fondo a factores macro
mediante regresion OLS (minimos cuadrados ordinarios).

Modelo:
    r_fondo(t) = alpha
               + b1*d_rate_eu(t)   variacion tipo deposito BCE
               + b2*m3_yoy(t)      crecimiento monetario M3 Eurozona
               + b3*ipc_yoy_es(t)  inflacion espanola
               + b4*ipc_yoy_eu(t)  inflacion eurozona
               + b5*ipc_yoy_us(t)  inflacion EEUU
               + b6*ipc_yoy_jp(t)  inflacion Japon
               + b7*ipc_yoy_cn(t)  inflacion China
               + b8*d_rate_us(t)   variacion Fed Funds
               + b9*d_rate_jp(t)   variacion tipo Banco de Japon
               + b10*d_rate_cn(t)  variacion tipo Banco Popular China
               + epsilon(t)

Donde r_fondo(t) = log(NAV(t)/NAV(t-1)) retorno mensual logaritmico.
Las variaciones de tipos (d_*) son diferencias mensuales del nivel.
Los ipc_yoy son variaciones interanuales calculadas desde el indice base 100.

Metricas generadas por fondo (horizon=since_inception, real_flag=0):
    beta_rate_eu         sensibilidad a variaciones tipo BCE
    beta_m3_yoy          sensibilidad a crecimiento M3 Eurozona
    beta_ipc_es          sensibilidad a inflacion ES
    beta_ipc_eu          sensibilidad a inflacion EU
    beta_ipc_us          sensibilidad a inflacion US
    beta_ipc_jp          sensibilidad a inflacion JP
    beta_ipc_cn          sensibilidad a inflacion CN
    beta_rate_us         sensibilidad a variaciones Fed Funds
    beta_rate_jp         sensibilidad a variaciones tipo BoJ
    beta_rate_cn         sensibilidad a variaciones tipo BPoC
    beta_oil             sensibilidad a variacion interanual precio petroleo WTI
    beta_copper          sensibilidad a variacion interanual precio cobre
    beta_cli_eu          sensibilidad a ciclo adelantado OCDE Eurozona
    beta_cli_us          sensibilidad a ciclo adelantado OCDE EEUU
    beta_dxy             sensibilidad a variacion interanual DXY
    beta_gold            sensibilidad a variacion interanual oro (PPICMM)
    beta_spread_hy           sensibilidad al diferencial HY (nivel, %)
    beta_spread_ig           sensibilidad al diferencial IG (nivel, %)
    beta_vix                 sensibilidad a variacion interanual VIX
    beta_term_spread         sensibilidad a pendiente curva EEUU 10Y-2Y (nivel, %)
    beta_eur_jpy             sensibilidad a variacion interanual EUR/JPY
    beta_eur_gbp             sensibilidad a variacion interanual EUR/GBP
    beta_eur_cny             sensibilidad a variacion interanual EUR/CNY
    energy_sensitivity_pct   escenario +25% WTI: beta_oil × 25 (oil_yoy en %, FND-0481)  (P3-03)
    hy_spread_sensitivity_pct escenario +300bp HY: beta_spread_hy × 3.0 (P3-04)

Requisito: minimo MIN_OBS meses de datos solapados NAV e indicadores macro.
Se aplica filtro VIF para eliminar factores con multicolinealidad severa (VIF>10).
"""

import numpy as np
import pandas as pd

from shared.config import (
    MACRO_OLS_MIN_OBS,
    MACRO_OLS_PER_FUND_MIN_COVERAGE,
    MACRO_VIF_THRESHOLD,
    MACRO_FACTOR_MAX_ZERO_RUN,
    MACRO_ZERO_RUN_EXEMPT_PREFIXES,
    MACRO_GEO_FORCE_KEEP,
    MACRO_DEV_STATUS_FORCE_KEEP,
    MACRO_OLS_MAX_CONDITION_INDEX,
    MACRO_BETA_PLAUSIBLE_MAX,
    ENERGY_SCENARIO_SHOCK,
    HY_SPREAD_SCENARIO_SHOCK,
)
from shared.dq_guards import scaled_condition_number, most_collinear_column, bound_or_none

MIN_OBS = MACRO_OLS_MIN_OBS

# Per-fund factor-coverage threshold: a factor must be non-null for at least
# this fraction of the fund's own NAV-macro overlap (in addition to >= MIN_OBS
# months absolute) to enter that fund's OLS. Prevents a globally-dense-but-stale
# factor from truncating the regression window for all funds.
_PER_FUND_MIN_COVERAGE = MACRO_OLS_PER_FUND_MIN_COVERAGE


# ============================================================
# Carga de factores macro
# ============================================================

def vif_options_from_config() -> dict:
    """Keyword arguments for compute_macro_sensitivity from shared.config: {} (the production single pass) while
    MACRO_VIF_ITERATIVE_ENABLED is off (FND-0196)."""
    from shared import config
    if not config.MACRO_VIF_ITERATIVE_ENABLED:
        return {}
    o = config.MACRO_ITERATIVE_VIF
    return {"vif_mode": "iterative", "extra_priority": set(o["extra_priority"]), "exclude": set(o["exclude"]),
            "max_factors_per_obs": o["max_factors_per_obs"]}


def load_macro_factors(conn: "psycopg.Connection", clean: "bool | None" = None) -> pd.DataFrame:
    """
    Carga y construye el DataFrame de factores macro mensuales.
    Devuelve DataFrame indexado por fecha (fin de mes) con columnas:
        d_rate_eu, m3_yoy, ipc_yoy_es, ipc_yoy_eu, ipc_yoy_us,
        ipc_yoy_jp, ipc_yoy_cn, d_rate_us, d_rate_jp, d_rate_cn
    """
    query = """
        SELECT date, indicator, geography, value
        FROM series_macro
        WHERE (indicator = 'rate_deposit' AND geography = 'EU')
           OR (indicator = 'rate_policy'  AND geography IN ('US','JP','CN'))
           OR (indicator = 'm3_yoy'       AND geography = 'EU')
           OR (indicator = 'ipc_index'    AND geography IN ('ES','EU','US','JP','CN'))
           OR (indicator = 'oil_wti'      AND geography = 'GLOBAL')
           OR (indicator = 'copper'       AND geography = 'GLOBAL')
           OR (indicator = 'cli'          AND geography IN ('EU','US'))
           OR (indicator = 'dxy'          AND geography = 'GLOBAL')
           OR (indicator = 'gold'         AND geography = 'GLOBAL')
           OR (indicator = 'spread_hy'   AND geography = 'GLOBAL')
           OR (indicator = 'spread_ig'   AND geography = 'GLOBAL')
           OR (indicator = 'vix'         AND geography = 'GLOBAL')
           OR (indicator = 'term_spread' AND geography = 'US')
           OR (indicator IN ('fx_usd_eur','fx_jpy_usd','fx_usd_gbp','fx_cny_usd')
               AND geography = 'GLOBAL')
        ORDER BY date
    """
    rows = conn.execute(query).fetchall()
    if not rows:
        return pd.DataFrame()

    if clean is None:
        from shared import config
        clean = config.MACRO_FACTOR_CLEAN_ENABLED       # FND-0226 (default off)
    df = pd.DataFrame(rows, columns=["date", "indicator", "geography", "value"])
    df["date"]  = pd.to_datetime(df["date"]) + pd.offsets.MonthEnd(0)
    df["value"] = df["value"].astype(float)
    df["key"]   = df["indicator"] + "_" + df["geography"]

    wide = df.pivot_table(index="date", columns="key",
                          values="value", aggfunc="last")
    wide.columns.name = None

    if clean:
        # FND-0226: a price-index level <= 0 is a placeholder for "missing" (series_macro ipc_index CN: 14 zeros), and
        # pct_change over it yields +/-inf. Make it missing before the year-on-year change.
        for col in [c for c in wide.columns if c.startswith("ipc_index_")]:
            wide[col] = wide[col].where(wide[col] > 0)

    # Variaciones mensuales de tipos (nivel -> cambio)
    for col, new_col in [
        ("rate_deposit_EU", "d_rate_eu"),
        ("rate_policy_US",  "d_rate_us"),
        ("rate_policy_JP",  "d_rate_jp"),
        ("rate_policy_CN",  "d_rate_cn"),
    ]:
        if col in wide.columns:
            wide[new_col] = wide[col].diff()

    # IPC variacion interanual desde indice base 100
    for col, new_col in [
        ("ipc_index_ES", "ipc_yoy_es"),
        ("ipc_index_EU", "ipc_yoy_eu"),
        ("ipc_index_US", "ipc_yoy_us"),
        ("ipc_index_JP", "ipc_yoy_jp"),
    ]:
        if col in wide.columns:
            wide[new_col] = wide[col].pct_change(12, fill_method=None) * 100

    # IPC China desde indice base (igual que el resto)
    if "ipc_index_CN" in wide.columns:
        wide["ipc_yoy_cn"] = wide["ipc_index_CN"].pct_change(12, fill_method=None) * 100

    # M3 ya es variacion interanual
    if "m3_yoy_EU" in wide.columns:
        wide["m3_yoy"] = wide["m3_yoy_EU"]

    # Petroleo y cobre: variacion interanual desde nivel (precio)
    if "oil_wti_GLOBAL" in wide.columns:
        wide["oil_yoy"] = wide["oil_wti_GLOBAL"].pct_change(12, fill_method=None) * 100
    if "copper_GLOBAL" in wide.columns:
        wide["copper_yoy"] = wide["copper_GLOBAL"].pct_change(12, fill_method=None) * 100

    # CLI OCDE: variacion interanual (valores > 100 = expansion)
    if "cli_EU" in wide.columns:
        wide["cli_yoy_eu"] = wide["cli_EU"].pct_change(12, fill_method=None) * 100
    if "cli_US" in wide.columns:
        wide["cli_yoy_us"] = wide["cli_US"].pct_change(12, fill_method=None) * 100

    # DXY: variacion interanual (dolar fuerte = positivo)
    if "dxy_GLOBAL" in wide.columns:
        wide["dxy_yoy"] = wide["dxy_GLOBAL"].pct_change(12, fill_method=None) * 100

    # Oro: variacion interanual (USD/oz)
    if "gold_GLOBAL" in wide.columns:
        wide["gold_yoy"] = wide["gold_GLOBAL"].pct_change(12, fill_method=None) * 100

    # M2 Global YoY: RETIRED as a regression factor (FND-0181, 2026-10-03): corrected series has VIF 25-532 and
    # was dropped for every fund. The series is still built (P3 regime classifier input).

    # Spread HY: se usa como nivel (ya es diferencial en %, media mensual)
    # Valores altos = mayor aversion al riesgo / estres crediticio
    if "spread_hy_GLOBAL" in wide.columns:
        wide["spread_hy"] = wide["spread_hy_GLOBAL"]

    # Spread IG: se usa como nivel (ya es diferencial en %, media mensual)
    # Complemento al HY: permite distinguir estres IG vs HY puro
    if "spread_ig_GLOBAL" in wide.columns:
        wide["spread_ig"] = wide["spread_ig_GLOBAL"]

    # VIX: variacion interanual (el nivel en puntos no es estacionario)
    if "vix_GLOBAL" in wide.columns:
        wide["vix_yoy"] = wide["vix_GLOBAL"].pct_change(12, fill_method=None) * 100

    # Term spread: se usa como nivel (ya es diferencial en %)
    # Captura pendiente de curva: negativo = inversion / señal recesion
    if "term_spread_US" in wide.columns:
        wide["term_spread"] = wide["term_spread_US"]

    # Tipos de cambio vs EUR -- perspectiva del inversor europeo
    # Todos los pares se construyen desde los ratios USD disponibles en BD.
    # Convencion: unidades de divisa extranjera por 1 EUR (subida = EUR fuerte).
    # Se usa variacion interanual para estacionariedad en el modelo OLS.
    #
    # fx_usd_eur  = USD/EUR  (directo)
    # fx_jpy_usd  = JPY/USD  -> EUR/JPY = fx_jpy_usd * fx_usd_eur
    # fx_usd_gbp  = USD/GBP  -> EUR/GBP = fx_usd_gbp / fx_usd_eur
    # fx_cny_usd  = CNY/USD  -> EUR/CNY = fx_cny_usd / fx_usd_eur
    #
    # NOTA: NO se añade EUR/USD explicitamente -- DXY ya captura la fortaleza
    # global del dolar (~57% USD en la cesta). Incluir EUR/USD y DXY juntos
    # generaria multicolinealidad elevada (el VIF lo eliminaria de todos modos).
    if "fx_usd_eur_GLOBAL" in wide.columns and "fx_jpy_usd_GLOBAL" in wide.columns:
        eur_jpy = wide["fx_jpy_usd_GLOBAL"] * wide["fx_usd_eur_GLOBAL"]
        wide["eur_jpy_yoy"] = eur_jpy.pct_change(12, fill_method=None) * 100

    if "fx_usd_eur_GLOBAL" in wide.columns and "fx_usd_gbp_GLOBAL" in wide.columns:
        eur_gbp = wide["fx_usd_gbp_GLOBAL"] / wide["fx_usd_eur_GLOBAL"]
        wide["eur_gbp_yoy"] = eur_gbp.pct_change(12, fill_method=None) * 100

    if "fx_usd_eur_GLOBAL" in wide.columns and "fx_cny_usd_GLOBAL" in wide.columns:
        eur_cny = wide["fx_cny_usd_GLOBAL"] / wide["fx_usd_eur_GLOBAL"]
        wide["eur_cny_yoy"] = eur_cny.pct_change(12, fill_method=None) * 100

    # Seleccionar factores finales
    factors = [
        "d_rate_eu", "m3_yoy",
        "ipc_yoy_es", "ipc_yoy_eu", "ipc_yoy_us", "ipc_yoy_jp", "ipc_yoy_cn",
        "d_rate_us",  "d_rate_jp",  "d_rate_cn",
        "oil_yoy",    "copper_yoy",
        "cli_yoy_eu", "cli_yoy_us",
        "dxy_yoy",    "gold_yoy",
        "spread_hy",  "spread_ig",  "vix_yoy",    "term_spread",
        "eur_jpy_yoy", "eur_gbp_yoy", "eur_cny_yoy",
    ]
    available = [f for f in factors if f in wide.columns]
    result = wide[available]
    if clean:
        result = result.replace([np.inf, -np.inf], np.nan)          # FND-0226: no infinite cell reaches the OLS
    # Excluir factores con cobertura insuficiente (<50% de filas no nulas)
    # para evitar que un factor esparso elimine todas las filas en dropna()
    min_coverage = 0.5
    dense = [c for c in result.columns if result[c].notna().mean() >= min_coverage]
    sparse = [c for c in result.columns if c not in dense]
    if sparse:
        print(f"  [MacroFactors] Factores excluidos por cobertura insuficiente: {sparse}")
    # Return with NaNs: each factor spans its own native date range.
    # The global dropna() is intentionally absent — per-fund windowed selection
    # in compute_macro_sensitivity() handles NaN-aware factor pruning so no single
    # stale/short factor silently truncates every fund's regression window.
    return result[dense]


# ============================================================
# OLS sin dependencias externas
# ============================================================

def _ols(y: np.ndarray, X: np.ndarray) -> dict:
    """Regresion OLS. X incluye columna de unos para el intercepto."""
    try:
        beta, _, _, _ = np.linalg.lstsq(X, y, rcond=None)
        y_hat  = X @ beta
        ss_res = float(np.sum((y - y_hat) ** 2))
        ss_tot = float(np.sum((y - np.mean(y)) ** 2))
        r2 = max(0.0, min(1.0, 1.0 - ss_res / ss_tot if ss_tot > 1e-10 else 0.0))
        return {"beta": beta, "r2": r2, "n": len(y)}
    except Exception:
        return None


# ============================================================
# Calculo de sensibilidades para un fondo
# ============================================================

# Mapa factor -> nombre de metrica
_FACTOR_TO_METRIC = {
    "d_rate_eu":   "beta_rate_eu",
    "m3_yoy":      "beta_m3_yoy",
    "ipc_yoy_es":  "beta_ipc_es",
    "ipc_yoy_eu":  "beta_ipc_eu",
    "ipc_yoy_us":  "beta_ipc_us",
    "ipc_yoy_jp":  "beta_ipc_jp",
    "ipc_yoy_cn":  "beta_ipc_cn",
    "d_rate_us":   "beta_rate_us",
    "d_rate_jp":   "beta_rate_jp",
    "d_rate_cn":   "beta_rate_cn",
    "oil_yoy":     "beta_oil",
    "copper_yoy":  "beta_copper",
    "cli_yoy_eu":    "beta_cli_eu",
    "cli_yoy_us":    "beta_cli_us",
    "dxy_yoy":       "beta_dxy",
    "gold_yoy":      "beta_gold",
    "spread_hy":     "beta_spread_hy",
    "spread_ig":     "beta_spread_ig",
    "vix_yoy":       "beta_vix",
    "term_spread":   "beta_term_spread",
    "eur_jpy_yoy":   "beta_eur_jpy",
    "eur_gbp_yoy":   "beta_eur_gbp",
    "eur_cny_yoy":   "beta_eur_cny",
}

def _longest_zero_run(values) -> int:
    """Longest run of consecutive exact zeros (|x| < 1e-12) in a 1-D array (FND-0176)."""
    best = cur = 0
    for x in values:
        cur = cur + 1 if abs(x) < 1e-12 else 0
        if cur > best:
            best = cur
    return best


def _compute_vif(X_cols: np.ndarray) -> np.ndarray:
    """
    Calcula el VIF (Variance Inflation Factor) para cada columna de X.
    X_cols NO incluye la columna de unos del intercepto.
    VIF > 10 indica multicolinealidad severa.
    """
    n, k = X_cols.shape
    vif = np.ones(k)
    for i in range(k):
        y_i = X_cols[:, i]
        X_rest = np.delete(X_cols, i, axis=1)
        X_rest_c = np.column_stack([np.ones(n), X_rest])
        try:
            beta, _, _, _ = np.linalg.lstsq(X_rest_c, y_i, rcond=None)
            y_hat = X_rest_c @ beta
            ss_res = np.sum((y_i - y_hat) ** 2)
            ss_tot = np.sum((y_i - np.mean(y_i)) ** 2)
            r2_i = 1 - ss_res / ss_tot if ss_tot > 1e-10 else 0.0
            vif[i] = 1 / (1 - r2_i) if r2_i < 0.9999 else 999.0
        except Exception:
            vif[i] = 999.0
    return vif


VIF_THRESHOLD = MACRO_VIF_THRESHOLD  # eliminar factores con VIF > umbral


def _iterative_vif_filter(merged: pd.DataFrame, factor_cols: list, priority: set,
                          max_factors: "int | None" = None) -> list:
    """FND-0196 / FND-0224: drop ONE factor at a time (the highest VIF among the unprotected ones) and recompute,
    until every unprotected factor is at or under VIF_THRESHOLD. The single pass in compute_macro_sensitivity
    deletes both members of a collinear pair (spread_hy / spread_ig, corr 0.91); this keeps the survivor.
    max_factors (optional) also keeps dropping the highest-VIF unprotected factor while more than that many remain,
    so a short history is not fitted with more regressors than it can support."""
    cols = list(factor_cols)
    while len(cols) > 1:
        vif = pd.Series(_compute_vif(merged[cols].values), index=cols)
        droppable = vif[~vif.index.isin(priority)]
        over_cap = max_factors is not None and len(cols) > max_factors
        if droppable.empty or (droppable.max() <= VIF_THRESHOLD and not over_cap):
            break
        cols.remove(droppable.idxmax())
    return cols

# Factores a proteger del filtro VIF segun geografia / estado de desarrollo
# del fondo. Catalogo canonico: shared/config.py (MACRO_GEO_FORCE_KEEP,
# MACRO_DEV_STATUS_FORCE_KEEP).
_GEO_FORCE_KEEP: dict[str, set[str]] = MACRO_GEO_FORCE_KEEP
_DEV_STATUS_FORCE_KEEP: dict[str, set[str]] = MACRO_DEV_STATUS_FORCE_KEEP


def compute_macro_sensitivity(
    nav_df: pd.DataFrame,
    macro_df: pd.DataFrame,
    geography: str | None = None,
    development_status: str | None = None,
    diagnostics: dict | None = None,
    vif_mode: str = "single",
    extra_priority: "set[str] | None" = None,
    exclude: "set[str] | None" = None,
    max_factors_per_obs: "float | None" = None,
) -> list[tuple]:
    """
    Calcula las betas macro para un fondo.

    Parametros:
        nav_df:            DataFrame con columnas [date, nav] (fechas fin de mes)
        macro_df:          DataFrame indexado por fecha con factores macro
        geography:         Geography del fondo (fund_master.Geography). Cuando se
                           provee, sus factores regionales se protegen del filtro
                           VIF aunque su colinealidad con factores globales sea alta.
        development_status: Development_Status del fondo. 'Emerging'/'Frontier'
                           protege spread_hy y dxy_yoy del filtro VIF.
        diagnostics:       dict opcional que se rellena (FND-0208) con
                           "cond_dropped" (factores eliminados por mal condicionamiento,
                           incluso los protegidos) y "beta_nulled" (betas fuera de rango
                           o no finitas, devueltas con valor None).

    Opciones FND-0196 / FND-0224 (por defecto reproducen EXACTAMENTE el comportamiento de produccion):
        vif_mode:            "single" (un solo paso, produccion) | "iterative" (quita un factor cada vez, ver
                             _iterative_vif_filter).
        extra_priority:      factores adicionales protegidos del filtro VIF (solo cuenta en vif_mode="iterative").
        exclude:             factores que se descartan antes del ajuste (p.ej. {"spread_ig"}, pareja de spread_hy).
        max_factors_per_obs: si se da, a lo sumo n_obs / este valor factores (iterativo, mayor VIF primero).

    Devuelve lista de (metric, value, real_flag). Un value None = metrica invalidada
    por el circuit breaker post-OLS (el writer lo persiste como NULL).
    Devuelve lista vacia si no hay suficientes datos solapados.
    """
    if nav_df.empty or macro_df.empty:
        return []

    nav = nav_df.set_index("date")["nav"].sort_index()
    # Guard: deduplicate by month-end date (take last value) in case fund_nav_monthly
    # has two entries for the same month (e.g. estimated + revised).  This was
    # previously hidden because the old global dropna() capped the window before
    # the duplicate dates; now that each factor spans its native range the join
    # must handle a full-span index.
    if not nav.index.is_unique:
        nav = nav.groupby(level=0).last()
    r_fondo  = np.log(nav / nav.shift(1)).dropna()
    merged_raw = pd.concat([r_fondo.rename("r_fondo"), macro_df],
                           axis=1, join="inner")

    # Per-fund windowed factor selection: only include factors that are adequately
    # covered within this fund's own NAV-macro overlap. A factor is retained when
    # its non-null count >= MIN_OBS AND non-null fraction >= _PER_FUND_MIN_COVERAGE.
    # Factors that are stale or short relative to this fund's window are dropped here
    # rather than silently truncating the regression date range for all funds.
    _factor_cols_raw = [c for c in macro_df.columns if c in merged_raw.columns]
    factor_cols = [
        col for col in _factor_cols_raw
        if merged_raw[col].notna().sum() >= MIN_OBS
        and merged_raw[col].notna().mean() >= _PER_FUND_MIN_COVERAGE
    ]
    if not factor_cols:
        return []

    merged = merged_raw[["r_fondo"] + factor_cols].dropna()

    if len(merged) < MIN_OBS:
        return []

    y     = merged["r_fondo"].values

    # Drop zero-variance factors (e.g. d_rate_eu all-zero during ECB flat-rate periods)
    # before VIF/lstsq. A zero-norm column causes LAPACK DLASCLS "parameter 4/5 illegal
    # value" warnings printed directly to stderr — the try/except in _ols cannot catch them.
    _stds = merged[factor_cols].std()
    factor_cols = [c for c in factor_cols if _stds[c] > 1e-10]

    # FND-0176: also drop factors that are zero-filled for a long stretch of THIS window. The std test above
    # misses them when a few near-zero values keep the std above 1e-10 (a zero-filled factor: std 2e-5), and a
    # constant factor next to the intercept makes the design singular (betas of 600-1,100 on 172 funds).
    factor_cols = [c for c in factor_cols
                   if c.startswith(MACRO_ZERO_RUN_EXEMPT_PREFIXES)
                   or _longest_zero_run(merged[c].values) < MACRO_FACTOR_MAX_ZERO_RUN]
    if exclude:
        factor_cols = [c for c in factor_cols if c not in exclude]
    if not factor_cols:
        return []
    X_raw = merged[factor_cols].values

    # Filtrar factores con alta multicolinealidad (VIF > umbral)
    if X_raw.shape[1] > 1:
        # Conjunto base siempre protegido
        priority: set[str] = {"d_rate_eu", "oil_yoy", "m3_yoy"}
        # Factores regionales del fondo: proteger aunque tengan VIF alto
        if geography:
            priority |= _GEO_FORCE_KEEP.get(geography, set())
        if development_status:
            priority |= _DEV_STATUS_FORCE_KEEP.get(development_status, set())
        if vif_mode == "iterative":
            if extra_priority:
                priority |= set(extra_priority)
            cap = None if not max_factors_per_obs else max(1, int(len(y) / max_factors_per_obs))
            factor_cols = _iterative_vif_filter(merged, factor_cols, priority, cap)
        else:
            vif_vals = _compute_vif(X_raw)
            keep_mask = vif_vals <= VIF_THRESHOLD
            for i, col in enumerate(factor_cols):
                if col in priority:
                    keep_mask[i] = True
            factor_cols = [c for c, k in zip(factor_cols, keep_mask) if k]
        X_raw       = merged[factor_cols].values

    X = np.column_stack([np.ones(len(y)), X_raw])

    # FND-0208: numerical-stability guard. VIF only sees factor-vs-factor collinearity and is bypassed by the
    # protected factors; the BKW condition index of the full design (intercept included, columns unit-scaled)
    # also catches a near-constant factor and any protected-factor degeneracy. Drop the most collinear factor
    # (this fund only) until the design is well-conditioned.
    cond_dropped: list[str] = []
    while factor_cols and scaled_condition_number(X) > MACRO_OLS_MAX_CONDITION_INDEX:
        j = most_collinear_column(X)
        cond_dropped.append(factor_cols.pop(j - 1))
        X = np.delete(X, j, axis=1)
    if diagnostics is not None and cond_dropped:
        diagnostics["cond_dropped"] = cond_dropped
    if not factor_cols:
        return []

    result = _ols(y, X)
    if result is None:
        return []

    beta  = result["beta"]
    r2    = result["r2"]
    n_obs = result["n"]

    alpha_ann = (1 + float(beta[0])) ** 12 - 1

    metrics = [
        ("macro_r2",    r2,             0),
        ("macro_alpha", alpha_ann,      0),
        ("macro_n_obs", float(n_obs),   0),
    ]

    beta_nulled: list[str] = []
    for i, col in enumerate(factor_cols):
        metric_name = _FACTOR_TO_METRIC.get(col)
        if metric_name:
            # FND-0208 circuit breaker: an implausible/non-finite beta is persisted as NULL ("attempted,
            # invalidated"), never as a value that could reach P3 scoring.
            b, tripped = bound_or_none(beta[i + 1], MACRO_BETA_PLAUSIBLE_MAX)
            if tripped:
                beta_nulled.append(metric_name)
            metrics.append((metric_name, b, 0))
    if diagnostics is not None and beta_nulled:
        diagnostics["beta_nulled"] = beta_nulled

    # P3-03/P3-04: scenario sensitivity metrics derived from the (bounded) OLS betas
    _betas = {m: v for m, v, _ in metrics if m.startswith("beta_")}
    if "beta_oil" in _betas:
        metrics.append(("energy_sensitivity_pct",
                        None if _betas["beta_oil"] is None else _betas["beta_oil"] * ENERGY_SCENARIO_SHOCK, 0))
    if "beta_spread_hy" in _betas:
        metrics.append(("hy_spread_sensitivity_pct",
                        None if _betas["beta_spread_hy"] is None else _betas["beta_spread_hy"] * HY_SPREAD_SCENARIO_SHOCK, 0))

    return metrics
