# proyecto3/src/regime_classifier.py
# -*- coding: utf-8 -*-
"""
Clasificador de regimen macroeconomico.

Determina en que regimen macroeconomico nos encontramos en cada momento
usando los indicadores disponibles en series_macro. Opera en dos modos:

  1. Tiempo real: clasifica el regimen del ultimo mes disponible
  2. Historico: clasifica cada mes desde 2000 para analisis retrospectivo

Regimenes definidos (prioridad descendente en el arbol de decision):
  Crisis_Financiera    Override: spread HY > 600bps Y VIX YoY > 30% (estres sistemico)
  Shock_Energetico     Override: precio petroleo +25% interanual (cualquier entorno)
  Estanflacion         Crecimiento debil/negativo con inflacion alta
  Contraccion          Recesion con inflacion baja o deflacion
  Recalentamiento_Tardio  Tipos subiendo, inflacion alta, ciclo aun positivo
  Recalentamiento      Crecimiento fuerte, inflacion alta y subiendo
  Expansion            Crecimiento normal, tipos moderados, inflacion baja

Pesos de sub-carteras por regimen:
  (Defensiva%, Equilibrada%, Dinamica%)
  Crisis_Financiera:      70 / 25 /  5
  Shock_Energetico:       55 / 35 / 10
  Estanflacion:           50 / 35 / 15
  Contraccion:            60 / 35 /  5
  Recalentamiento_Tardio: 40 / 40 / 20
  Recalentamiento:        30 / 40 / 30
  Expansion:              20 / 45 / 35

Uso:
    from proyecto3.src.regime_classifier import RegimeClassifier
    clf = RegimeClassifier(conn)
    regimen_actual = clf.classify_current()
    historia = clf.classify_historical()
"""

import pandas as pd
import numpy as np
from pathlib import Path
import sys
from dataclasses import dataclass

_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_ROOT))

# Fase 1g (P#11/R-1): REGIMES/_REGIME_SUFFIX/REGIME_WEIGHTS vivian aqui y se
# re-declaraban a mano, por separado, en regime_returns.py (P2) y en
# catalog_invariants.py (shared) -- coincidian por disciplina, no por
# construccion. Fuente unica ahora en shared/regime_taxonomy.py; se
# re-exportan con estos mismos nombres para no romper los import sites
# existentes (fund_scorer.py, backtesting.py) que hacen
# `from proyecto3.src.regime_classifier import _REGIME_SUFFIX` etc.
from shared.regime_taxonomy import (
    REGIMES,
    REGIME_SUFFIX as _REGIME_SUFFIX,
    REGIME_WEIGHTS,
)
from shared.db import executemany
from shared.objective import yoy_by_date as _yoy_by_date, objective_snapshot as _objective_snapshot   # R-9: yoy by date; Case 3: one objective

# Etiqueta de la logica que produce las filas de gold.regime_history (PK (date, classifier_version)).
# Subir al cambiar ramas o umbrales de _classify_row: asi un cambio de logica no pisa el historico
# escrito con la logica anterior y ambos quedan comparables en la tabla.
CLASSIFIER_VERSION = "flat-tree-v2"

_HISTORY_COLUMNS = (
    "weight_defensive", "weight_balanced", "weight_dynamic", "oil_yoy", "ipc_yoy_avg", "cli_eu",
    "rate_deposit", "d_rate_3m", "spread_hy", "vix_yoy", "term_spread",
)


# ============================================================
# Constantes
# ============================================================

# Umbrales de clasificacion
#
# UNITS (P3 optimization plan Phase 1c, 2026-09-17 -- a mixed-unit constant
# block was the root cause of the RATE_LOW_THRESHOLD bug below; documented
# here so the bug class cannot silently recur):
#   oil_yoy, ipc_yoy_avg, ipc_accel      decimal fraction  (0.04 = 4%)
#   cli_eu, CLI_EXPANSION, cli_drop      index points      (100.0 = CLI 100)
#   rate_deposit, d_rate_3m, rate_jump   percentage points (1.0 = 1.00%)
#   spread_hy                            percent           (6.0 = 600bps)
#   vix_yoy, oil_mom, vix_mom            percent           (30.0 = +30%)
OIL_SHOCK_THRESHOLD    = 0.25   # variacion interanual WTI > 25% -> shock energetico
IPC_HIGH_THRESHOLD     = 0.04   # inflacion > 4% -> alta
IPC_MOD_THRESHOLD      = 0.03   # inflacion > 3% -> moderada-alta
CLI_EXPANSION          = 100.0  # CLI > 100 -> expansion
# Phase 1c fix: rate_deposit se almacena en puntos porcentuales (ver UNITS
# arriba), no como fraccion decimal. 0.01 comparaba "< 0.01pp" (solo la era
# de tipos ECB en 0.00%/negativos) cuando el umbral pretendido era "< 1%".
RATE_LOW_THRESHOLD     = 1.0    # tipo deposito < 1.0pp -> tipos bajos

# Umbrales Crisis_Financiera
# spread_hy en % (BAMLH0A0HYM2): media historica ~400bps, crisis 2008 >1900bps
# vix_yoy en %: cambio interanual del VIX medio mensual
SPREAD_HY_CRISIS       = 6.0    # spread > 600bps = estres credito severo
VIX_YOY_CRISIS         = 30.0   # VIX YoY > +30% = miedo sistematico elevado

# Umbrales del semaforo de regimen
SEMAFORO_OIL_MOM       = 0.08   # petroleo sube >8% mensual -> senal amber
# Phase 1e fix: la comparacion en semaforo() siempre multiplicaba este valor
# por 2 (>0.6pp operativo real), dejando el propio nombre de la constante
# desalineado con el umbral que de verdad aplicaba. Ahora declara el umbral
# operativo directamente; el call site ya no multiplica.
SEMAFORO_IPC_ACCEL     = 0.006  # IPC acelera >0.6pp/mes -> senal amber
SEMAFORO_CLI_DROP      = 2.0    # CLI cae >2 puntos en 1 mes -> senal rojo
SEMAFORO_CLI_CROSS     = 1.0    # CLI cruza 100 +/- 1 punto -> senal amber
SEMAFORO_RATE_JUMP     = 0.50   # tipo sube/baja >0.5pp en 1 mes -> senal rojo
SEMAFORO_OIL_SPIKE     = 0.20   # petroleo sube >20% en 1 mes -> senal rojo
SEMAFORO_SPREAD_AMBER  = 4.0    # spread_hy > 400bps -> senal amber
SEMAFORO_SPREAD_RED    = 6.0    # spread_hy > 600bps -> senal rojo
SEMAFORO_VIX_MOM       = 0.15   # VIX sube >15% mensual -> senal amber
SEMAFORO_VIX_SPIKE     = 0.30   # VIX sube >30% mensual -> senal rojo


@dataclass
class RegimeResult:
    """Resultado de la clasificacion de un periodo."""
    date:              pd.Timestamp
    regime:            str
    weight_defensive:  float
    weight_balanced:   float
    weight_dynamic:    float
    # Indicadores de ciclo economico
    oil_yoy:           float | None
    ipc_yoy_avg:       float | None
    cli_eu:            float | None
    rate_deposit:      float | None
    d_rate_3m:         float | None
    # Indicadores de estres financiero (nuevos)
    spread_hy:         float | None
    vix_yoy:           float | None
    # Fase 1k: expuesto para observacion (eje de ciclo, Fase 5) -- no
    # alimenta _classify_row todavia. Default None: no requiere tocar
    # el unico call site posicional-por-nombre existente.
    term_spread:       float | None = None

    @property
    def weights(self) -> dict:
        return {
            "Defensiva":   self.weight_defensive,
            "Equilibrada": self.weight_balanced,
            "Dinamica":    self.weight_dynamic,
        }

    def __str__(self) -> str:
        return (f"{self.date.strftime('%Y-%m')} | {self.regime:25s} | "
                f"D:{self.weight_defensive:.0%} "
                f"E:{self.weight_balanced:.0%} "
                f"Di:{self.weight_dynamic:.0%}")


@dataclass
class SemaforoResult:
    """Resultado del semaforo de regimen."""
    color:       str
    signals:     list[str]
    regime_prev: str | None
    regime_curr: str

    def __str__(self) -> str:
        signal_str = " | ".join(self.signals) if self.signals else "Sin senales"
        return f"Semaforo: {self.color} | {signal_str}"


# ============================================================
# Carga de datos macro
# ============================================================

def _apply_publication_lags(df: pd.DataFrame, lags: dict) -> pd.DataFrame:
    """
    Point-in-time: el valor fechado en el mes m solo es observable desde m+lag (FND-0194).
    Desplaza `date` de las filas cuyo `indicator` esta en `lags` ANTES de derivar yoy/diff, de modo
    que toda serie derivada tambien es causal. Las filas desplazadas mas alla de la ultima fecha real
    de datos se descartan (no se inventan meses futuros).
    """
    cap = df["date"].max()
    out = df.copy()
    for indicator, lag in lags.items():
        if not lag:
            continue
        mask = out["indicator"] == indicator
        out.loc[mask, "date"] = out.loc[mask, "date"] + pd.offsets.MonthEnd(int(lag))
    return out[out["date"] <= cap]


def _load_macro_series(conn: "psycopg.Connection", publication_lags: dict | None = None) -> pd.DataFrame:
    """
    Carga y pivota todas las series macro necesarias para la clasificacion.
    Devuelve DataFrame mensual con columnas:
        oil_wti, ipc_yoy_es, ipc_yoy_eu, cli_eu, rate_deposit, m3_yoy
    Fechas normalizadas a fin de mes.

    publication_lags: {indicator: meses}. None (por defecto, uso en vivo) = sin retraso; el backtester
    pasa REGIME_PUBLICATION_LAG_MONTHS para que el regimen en t use solo datos ya publicados.
    """
    query = """
        SELECT date, indicator, geography, value
        FROM series_macro
        WHERE (indicator = 'oil_wti'      AND geography = 'GLOBAL')
           OR (indicator = 'copper'       AND geography = 'GLOBAL')
           OR (indicator = 'ipc_index'    AND geography IN ('ES','EU','US','JP','CN'))
           OR (indicator = 'cli'          AND geography IN ('EU','US','JP','CN','ES'))
           OR (indicator = 'rate_deposit' AND geography = 'EU')
           OR (indicator = 'rate_policy'  AND geography IN ('US','JP','CN'))
           OR (indicator = 'm3_yoy'       AND geography = 'EU')
           OR (indicator = 'm2_yoy'       AND geography = 'US')
           OR (indicator = 'unemployment' AND geography = 'US')
           OR (indicator = 'dxy'          AND geography = 'GLOBAL')
           OR (indicator = 'gold'         AND geography = 'GLOBAL')
           OR (indicator = 'm2_global_yoy' AND geography = 'GLOBAL')
           OR (indicator = 'spread_hy'    AND geography = 'GLOBAL')
           OR (indicator = 'vix'          AND geography = 'GLOBAL')
           OR (indicator = 'term_spread'  AND geography = 'US')
        ORDER BY date
    """
    rows = conn.execute(query).fetchall()
    if not rows:
        return pd.DataFrame()

    df = pd.DataFrame(rows, columns=["date", "indicator", "geography", "value"])
    df["date"]  = pd.to_datetime(df["date"]) + pd.offsets.MonthEnd(0)
    df["value"] = df["value"].astype(float)
    if publication_lags:
        df = _apply_publication_lags(df, publication_lags)
    df["key"]   = df["indicator"] + "_" + df["geography"]

    wide = df.pivot_table(index="date", columns="key",
                          values="value", aggfunc="last")
    wide.columns.name = None

    # Variacion interanual WTI
    if "oil_wti_GLOBAL" in wide.columns:
        wide["oil_yoy"] = _yoy_by_date(wide["oil_wti_GLOBAL"])

    # IPC variacion interanual desde indice base 100
    for col, new_col in [("ipc_index_ES", "ipc_yoy_es"),
                          ("ipc_index_EU", "ipc_yoy_eu")]:
        if col in wide.columns:
            wide[new_col] = _yoy_by_date(wide[col])

    # Media IPC ES y EU
    ipc_cols = [c for c in ["ipc_yoy_es", "ipc_yoy_eu"] if c in wide.columns]
    if ipc_cols:
        wide["ipc_yoy_avg"] = wide[ipc_cols].mean(axis=1)

    # CLI EU (nivel)
    if "cli_EU" in wide.columns:
        wide["cli_eu"] = wide["cli_EU"]

    # Variacion tipos 3 meses
    if "rate_deposit_EU" in wide.columns:
        wide["rate_deposit"] = wide["rate_deposit_EU"]
        wide["d_rate_3m"]    = wide["rate_deposit_EU"].diff(3)

    # M3 y M2
    if "m3_yoy_EU" in wide.columns:
        wide["m3_yoy"] = wide["m3_yoy_EU"]
    if "m2_yoy_US" in wide.columns:
        wide["m2_yoy_us"] = wide["m2_yoy_US"]

    # Tipos US, JP, CN y su variacion mensual
    for col, new_col in [
        ("rate_policy_US", "rate_us"),
        ("rate_policy_JP", "rate_jp"),
        ("rate_policy_CN", "rate_cn"),
    ]:
        if col in wide.columns:
            wide[new_col] = wide[col]
            wide[f"d_{new_col}"] = wide[col].diff()

    # Cobre variacion interanual
    if "copper_GLOBAL" in wide.columns:
        wide["copper_yoy"] = _yoy_by_date(wide["copper_GLOBAL"]) * 100

    # CLI adicionales
    for geo in ["US", "JP", "CN", "ES"]:
        col = f"cli_{geo}"
        if col in wide.columns:
            wide[f"cli_{geo.lower()}"] = wide[col]

    # IPC adicionales
    for geo, col_src in [("us","ipc_index_US"),("jp","ipc_index_JP"),("cn","ipc_index_CN")]:
        if col_src in wide.columns:
            wide[f"ipc_yoy_{geo}"] = _yoy_by_date(wide[col_src]) * 100

    # Desempleo US
    if "unemployment_US" in wide.columns:
        wide["unemployment_us"] = wide["unemployment_US"]

    # DXY, Oro y M2 Global
    if "dxy_GLOBAL" in wide.columns:
        wide["dxy_yoy"] = _yoy_by_date(wide["dxy_GLOBAL"]) * 100
    if "gold_GLOBAL" in wide.columns:
        wide["gold_yoy"] = _yoy_by_date(wide["gold_GLOBAL"]) * 100
    if "m2_global_yoy_GLOBAL" in wide.columns:
        wide["m2_global_yoy"] = wide["m2_global_yoy_GLOBAL"]

    # Spread HY y VIX -- indicadores de estres financiero sistemico
    # spread_hy: nivel directo en % (600bps = 6.0)
    # vix_yoy: variacion interanual del VIX medio mensual
    if "spread_hy_GLOBAL" in wide.columns:
        wide["spread_hy"] = wide["spread_hy_GLOBAL"]
    if "vix_GLOBAL" in wide.columns:
        wide["vix_yoy"] = _yoy_by_date(wide["vix_GLOBAL"]) * 100

    # Fase 1d: variacion mensual (MoM) de petroleo y VIX para semaforo().
    # Antes semaforo() probaba las columnas crudas "oil_wti_GLOBAL" /
    # "vix_GLOBAL" directamente sobre este DataFrame, pero solo las
    # columnas listadas en `cols` (mas abajo) sobreviven al filtro final
    # -- esas dos nunca estaban, asi que las dos senales de shock mensual
    # nunca podian dispararse. Derivarlas aqui, junto al resto de series,
    # y que semaforo() las lea ya calculadas (DRY -- una sola derivacion).
    if "oil_wti_GLOBAL" in wide.columns:
        wide["oil_mom"] = wide["oil_wti_GLOBAL"].pct_change(1, fill_method=None)
    if "vix_GLOBAL" in wide.columns:
        wide["vix_mom"] = wide["vix_GLOBAL"].pct_change(1, fill_method=None)

    # Fase 1k: term spread (US 10y-2y), usado para exponer la curva de
    # tipos en el informe/eje de ciclo (Fase 5) -- no se conecta todavia a
    # _classify_row (ver nota en el plan: exponerlo primero, operarlo
    # despues, para no mezclar el recalculo de Fase 1 con un cambio de
    # comportamiento sin medir). Almacenado con geography='US' en
    # series_macro, no 'GLOBAL'.
    if "term_spread_US" in wide.columns:
        wide["term_spread"] = wide["term_spread_US"]

    cols = ["oil_yoy", "copper_yoy",
            "ipc_yoy_avg", "ipc_yoy_es", "ipc_yoy_eu", "ipc_yoy_us",
            "ipc_yoy_jp", "ipc_yoy_cn",
            "cli_eu", "cli_us", "cli_jp", "cli_cn", "cli_es",
            "rate_deposit", "d_rate_3m",
            "rate_us", "rate_jp", "rate_cn",
            "m3_yoy", "m2_yoy_us", "unemployment_us",
            "dxy_yoy", "gold_yoy", "m2_global_yoy",
            "spread_hy", "vix_yoy", "oil_mom", "vix_mom", "term_spread"]
    available = [c for c in cols if c in wide.columns]
    return wide[available]


# ============================================================
# Logica de clasificacion
# ============================================================

# Indicadores que consume _classify_row (mismo orden que sus parametros).
REGIME_INPUT_INDICATORS: tuple = (
    "oil_yoy", "ipc_yoy_avg", "cli_eu", "rate_deposit", "d_rate_3m", "spread_hy", "vix_yoy",
)


def _classify_row(
    oil_yoy:      float | None,
    ipc_yoy_avg:  float | None,
    cli_eu:       float | None,
    rate_deposit: float | None,
    d_rate_3m:    float | None,
    spread_hy:    float | None = None,
    vix_yoy:      float | None = None,
) -> str:
    """
    Arbol de decision para clasificar un mes.

    Prioridad:
    1. Crisis financiera (override si spread_hy > 600bps Y vix_yoy > 30%)
    2. Shock energetico (override si oil_yoy > 25%)
    3. Contraccion / Estanflacion (segun CLI y IPC)
    4. Recalentamiento / Recalentamiento_Tardio
    5. Expansion (caso base)
    """
    # -- Override: crisis financiera --------------------------
    # Requiere AMBAS condiciones para evitar falsos positivos:
    # spread_hy elevado puede darse en recesion normal;
    # vix_yoy elevado puede darse en correcciones breves.
    # La combinacion de ambos senala estres sistemico real.
    if (spread_hy is not None and not np.isnan(spread_hy) and
            vix_yoy is not None and not np.isnan(vix_yoy)):
        if spread_hy > SPREAD_HY_CRISIS and vix_yoy > VIX_YOY_CRISIS:
            return "Crisis_Financiera"

    # -- Override: shock energetico ---------------------------
    if oil_yoy is not None and not np.isnan(oil_yoy):
        if oil_yoy > OIL_SHOCK_THRESHOLD:
            return "Shock_Energetico"

    # -- CLI ausente: fail-safe a Contraccion (Fase 1f) --------
    # Antes, un CLI ausente saltaba este bloque entero y caia en el tramo
    # de "ciclo positivo" (328+), leyendose implicitamente como bullish.
    # Un dato ausente no es evidencia de expansion; el lado conservador
    # del error es tratarlo como ciclo debil.
    if cli_eu is None or np.isnan(cli_eu):
        return "Contraccion"

    # -- Ciclo debil (CLI < 100) ------------------------------
    if cli_eu < CLI_EXPANSION:
        if ipc_yoy_avg is not None and not np.isnan(ipc_yoy_avg):
            if ipc_yoy_avg > IPC_MOD_THRESHOLD:
                return "Estanflacion"
        return "Contraccion"

    # -- Ciclo positivo (CLI >= 100) --------------------------
    if ipc_yoy_avg is not None and not np.isnan(ipc_yoy_avg):
        if ipc_yoy_avg > IPC_HIGH_THRESHOLD:
            # Tipos subiendo -> recalentamiento tardio
            if d_rate_3m is not None and not np.isnan(d_rate_3m) and d_rate_3m > 0:
                return "Recalentamiento_Tardio"
            return "Recalentamiento"

    # -- Tipos muy bajos -> desinflacion ----------------------
    if rate_deposit is not None and not np.isnan(rate_deposit):
        if rate_deposit < RATE_LOW_THRESHOLD:
            return "Contraccion"  # tipos bajos con ciclo ok = desinflacion benigna

    return "Expansion"


# ============================================================
# Persistencia del historico (gold.regime_history)
# ============================================================

def persist_regime_history(conn: "psycopg.Connection", hist: pd.DataFrame,
                           classifier_version: str = CLASSIFIER_VERSION,
                           dry_run: bool = False) -> int:
    """Upsert idempotente de `hist` (salida de classify_historical) en gold.regime_history.

    ON CONFLICT DO UPDATE: los datos macro se revisan y el ffill arrastra el ultimo dato, asi que
    re-ejecutar con la misma version debe refrescar las filas, no conservar las antiguas.
    """
    if hist is None or hist.empty:
        return 0

    def _num(v):
        return None if v is None or pd.isna(v) else float(v)

    rows = [
        (pd.Timestamp(d).date(), classifier_version, r["regime"], *[_num(r[c]) for c in _HISTORY_COLUMNS])
        for d, r in hist.iterrows()
    ]
    if dry_run:
        return len(rows)
    # Literal (no f-string/join): the EXPLAIN sweep (tests/test_sql_explain_sweep_pg.py) can only
    # verify statements it resolves statically.
    executemany(
        conn,
        """
        INSERT INTO regime_history
            (date, classifier_version, regime, weight_defensive, weight_balanced, weight_dynamic,
             oil_yoy, ipc_yoy_avg, cli_eu, rate_deposit, d_rate_3m, spread_hy, vix_yoy, term_spread)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (date, classifier_version) DO UPDATE SET
            regime = excluded.regime, weight_defensive = excluded.weight_defensive,
            weight_balanced = excluded.weight_balanced, weight_dynamic = excluded.weight_dynamic,
            oil_yoy = excluded.oil_yoy, ipc_yoy_avg = excluded.ipc_yoy_avg, cli_eu = excluded.cli_eu,
            rate_deposit = excluded.rate_deposit, d_rate_3m = excluded.d_rate_3m,
            spread_hy = excluded.spread_hy, vix_yoy = excluded.vix_yoy,
            term_spread = excluded.term_spread
        """,
        rows,
    )
    conn.commit()
    return len(rows)


# ============================================================
# Semaforo: senales por indicador
# ============================================================

_SEMAFORO_SEVERITY = {"Verde": 0, "Ambar": 1, "Rojo": 2}


def _semaforo_indicator_signals(filled: pd.DataFrame) -> dict:
    """Senales de indicador vigentes en el ULTIMO mes de `filled` (macro con ffill).

    Devuelve {clave: (severidad, texto)}; una clave por indicador. Es pura (solo lee `filled`),
    de modo que semaforo(n_last) la evalua sobre ventanas recortadas sin duplicar la logica.
    """
    out = {}

    # Shock petroleo mensual (Fase 1d: oil_mom ya derivado en _load_macro_series; antes se
    # probaba "oil_wti_GLOBAL", una columna que nunca sobrevivia al filtro)
    if "oil_mom" in filled.columns:
        s = filled["oil_mom"].dropna()
        if not s.empty:
            v = s.iloc[-1]
            if v > SEMAFORO_OIL_SPIKE:
                out["oil"] = ("Rojo", f"Shock petroleo: +{v*100:.1f}% mensual")
            elif v > SEMAFORO_OIL_MOM:
                out["oil"] = ("Ambar", f"Petroleo acelerando: +{v*100:.1f}%/mes")

    # CLI cruzando 100 o cayendo bruscamente
    if "cli_eu" in filled.columns:
        cli = filled["cli_eu"].dropna().iloc[-2:]
        if len(cli) == 2:
            drop = cli.iloc[-2] - cli.iloc[-1]
            if drop > SEMAFORO_CLI_DROP:
                out["cli"] = ("Rojo", f"CLI cae {drop:.1f}pts en 1 mes")
            elif abs(cli.iloc[-1] - CLI_EXPANSION) < SEMAFORO_CLI_CROSS:
                out["cli"] = ("Ambar", f"CLI en zona critica: {cli.iloc[-1]:.1f}")

    # IPC acelerando
    if "ipc_yoy_avg" in filled.columns:
        ipc = filled["ipc_yoy_avg"].dropna().iloc[-2:]
        if len(ipc) == 2:
            accel = ipc.iloc[-1] - ipc.iloc[0]
            if accel > SEMAFORO_IPC_ACCEL:
                out["ipc"] = ("Ambar", f"IPC acelera {accel*100:.2f}pp")

    # Tipos con salto brusco
    if "rate_deposit" in filled.columns:
        rate = filled["rate_deposit"].dropna().iloc[-2:]
        if len(rate) == 2:
            jump = abs(rate.iloc[-1] - rate.iloc[0])
            if jump >= SEMAFORO_RATE_JUMP:
                out["rate"] = ("Rojo", f"Tipos saltan {jump:.2f}pp en 1 mes")

    # Spread HY -- estres de credito
    if "spread_hy" in filled.columns:
        s = filled["spread_hy"].dropna()
        if not s.empty:
            v = s.iloc[-1]
            if v > SEMAFORO_SPREAD_RED:
                out["spread"] = ("Rojo", f"Spread HY critico: {v:.1f}%")
            elif v > SEMAFORO_SPREAD_AMBER:
                out["spread"] = ("Ambar", f"Spread HY elevado: {v:.1f}%")

    # VIX -- miedo de mercado (Fase 1d: mismo defecto que el petroleo)
    if "vix_mom" in filled.columns:
        s = filled["vix_mom"].dropna()
        if not s.empty:
            v = s.iloc[-1]
            if v > SEMAFORO_VIX_SPIKE:
                out["vix"] = ("Rojo", f"VIX spike: +{v*100:.1f}% mensual")
            elif v > SEMAFORO_VIX_MOM:
                out["vix"] = ("Ambar", f"VIX subiendo: +{v*100:.1f}%/mes")

    return out


# ============================================================
# Clase principal
# ============================================================

class RegimeClassifier:
    """
    Clasificador de regimen macroeconomico.

    Uso:
        clf = RegimeClassifier(conn)
        actual  = clf.classify_current()
        historia = clf.classify_historical()
    """

    def __init__(self, conn: "psycopg.Connection", publication_lags: dict | None = None):
        self.conn   = conn
        self._macro = _load_macro_series(conn, publication_lags)
        self._historical_cache: pd.DataFrame | None = None

    def input_last_dates(self) -> dict:
        """Ultima fecha con dato de cada indicador que consume _classify_row (FND-0098).

        classify_current() hace ffill, asi que la fecha del regimen no delata un indicador
        congelado; esto expone la fecha REAL de cada entrada (None si la columna falta o esta
        vacia) para el gate de frescura de p3_build_portfolio.
        """
        return {
            col: (self._macro[col].last_valid_index() if col in self._macro.columns else None)
            for col in REGIME_INPUT_INDICATORS
        }

    def classify_current(self) -> RegimeResult:
        """Clasifica el regimen del ultimo mes disponible."""
        if self._macro.empty:
            raise ValueError("No hay datos macro disponibles en series_macro.")

        # Forward-fill para propagar ultimo dato disponible de cada indicador
        # (los distintos indicadores tienen fechas fin distintas)
        filled = self._macro.ffill()
        last   = filled.iloc[-1]
        date   = last.name

        def _get(col):
            return float(last[col]) if col in last.index and not pd.isna(last[col]) else None

        oil_yoy      = _get("oil_yoy")
        ipc_yoy_avg  = _get("ipc_yoy_avg")
        cli_eu       = _get("cli_eu")
        rate_deposit = _get("rate_deposit")
        d_rate_3m    = _get("d_rate_3m")
        spread_hy    = _get("spread_hy")
        vix_yoy      = _get("vix_yoy")
        term_spread  = _get("term_spread")

        regime  = _classify_row(oil_yoy, ipc_yoy_avg, cli_eu,
                                 rate_deposit, d_rate_3m, spread_hy, vix_yoy)
        weights = REGIME_WEIGHTS[regime]

        return RegimeResult(
            date=date, regime=regime,
            weight_defensive=weights[0],
            weight_balanced=weights[1],
            weight_dynamic=weights[2],
            oil_yoy=oil_yoy,
            ipc_yoy_avg=ipc_yoy_avg,
            cli_eu=cli_eu,
            rate_deposit=rate_deposit,
            d_rate_3m=d_rate_3m,
            spread_hy=spread_hy,
            vix_yoy=vix_yoy,
            term_spread=term_spread,
        )

    def classify_historical(self) -> pd.DataFrame:
        """
        Clasifica cada mes historico disponible.

        Devuelve DataFrame con columnas:
            date, regime, weight_defensive, weight_balanced, weight_dynamic,
            oil_yoy, ipc_yoy_avg, cli_eu, rate_deposit, d_rate_3m

        Fase 3b (P3 optimization plan, 2026-09-18): memoizado en la
        instancia -- antes reconstruia las ~321 filas desde cero en CADA
        llamada, y se invoca >=4 veces por ejecucion de informe
        (regime_summary(), semaforo(), y llamadas externas desde
        monthly_report.py y regime_returns.py). self._macro no cambia tras
        __init__ (se carga una sola vez de series_macro), asi que el
        resultado es invariante durante la vida de la instancia -- cachear
        no tiene riesgo de devolver datos obsoletos. Se devuelve una copia
        para que un caller que mute el DataFrame (p.ej. set_index in-place)
        no corrompa la cache para el siguiente caller.
        """
        if self._historical_cache is not None:
            return self._historical_cache.copy()

        if self._macro.empty:
            return pd.DataFrame()

        # Forward-fill para propagar ultimo dato disponible mes a mes
        macro_filled = self._macro.ffill()

        records = []
        for date, row in macro_filled.iterrows():
            def _get(col):
                v = row.get(col)
                return float(v) if v is not None and not pd.isna(v) else None

            oil_yoy      = _get("oil_yoy")
            ipc_yoy_avg  = _get("ipc_yoy_avg")
            cli_eu       = _get("cli_eu")
            rate_deposit = _get("rate_deposit")
            d_rate_3m    = _get("d_rate_3m")
            spread_hy    = _get("spread_hy")
            vix_yoy      = _get("vix_yoy")
            term_spread  = _get("term_spread")

            # Solo clasificar si tenemos al menos CLI e IPC
            if ipc_yoy_avg is None and cli_eu is None:
                continue

            regime  = _classify_row(oil_yoy, ipc_yoy_avg, cli_eu,
                                     rate_deposit, d_rate_3m, spread_hy, vix_yoy)
            weights = REGIME_WEIGHTS[regime]

            records.append({
                "date":             date,
                "regime":           regime,
                "weight_defensive": weights[0],
                "weight_balanced":  weights[1],
                "weight_dynamic":   weights[2],
                "oil_yoy":          oil_yoy,
                "ipc_yoy_avg":      ipc_yoy_avg,
                "cli_eu":           cli_eu,
                "rate_deposit":     rate_deposit,
                "d_rate_3m":        d_rate_3m,
                "spread_hy":        spread_hy,
                "vix_yoy":          vix_yoy,
                "term_spread":      term_spread,
            })

        self._historical_cache = pd.DataFrame(records).set_index("date")
        return self._historical_cache.copy()

    def absolute_target_annual(self) -> pd.Series:
        """Objetivo anual absoluto IPC + M3 observable en cada mes (FND-0189): IPC medio ES+EU (yoy,
        decimal) + M3 Eurozona yoy / 100, con forward-fill. Misma definicion que monthly_report
        (ipc_yoy + m3_yoy; sin M3 se usa solo el IPC). Si este clasificador se construyo con
        publication_lags, ambas series ya llevan el retraso: es el objetivo conocido en t.
        Serie vacia si no hay IPC."""
        if self._macro.empty or "ipc_yoy_avg" not in self._macro.columns:
            return pd.Series(dtype=float)
        macro = self._macro.ffill()
        from shared.objective import objective_annual
        m3 = macro["m3_yoy"] if "m3_yoy" in macro.columns else None
        return objective_annual(macro["ipc_yoy_avg"], m3).rename("target_annual")

    def current_objective(self) -> dict:
        """The objective at the last month where IPC ES, IPC EU and M3 are all published (shared.objective.objective_snapshot): the one
        value the monthly report quotes on its cover, in 1_Cartera and as the end of 3_Backtesting's realised objective (Case 3)."""
        return _objective_snapshot(self._macro)

    def persist_history(self, dry_run: bool = False) -> int:
        """Escribe classify_historical() en gold.regime_history (FND-0153). Devuelve filas escritas."""
        return persist_regime_history(self.conn, self.classify_historical(), dry_run=dry_run)

    def regime_summary(self) -> pd.DataFrame:
        """Distribucion historica de regimenes (% del tiempo en cada uno)."""
        hist = self.classify_historical()
        if hist.empty:
            return pd.DataFrame()
        counts = hist["regime"].value_counts()
        pct    = (counts / counts.sum() * 100).round(1)
        return pd.DataFrame({"meses": counts, "pct": pct})

    def semaforo(self, n_last: int = 1) -> SemaforoResult:
        """
        Semaforo de estabilidad del regimen actual.
        Verde: estable | Ambar: senales de cambio | Rojo: cambio confirmado

        n_last (FND-0154): confirmacion multi-mes. Una senal de indicador solo cuenta si se
        cumple en CADA uno de los ultimos n_last meses (con la severidad mas baja que tuvo en
        ese tramo); n_last=1 (por defecto) lee solo el ultimo mes, como antes. El cambio de
        regimen es un suceso, no un estado: se evalua siempre en el ultimo mes y no se somete
        a la ventana.
        """
        n_last = max(1, int(n_last))
        hist   = self.classify_historical()
        filled = self._macro.ffill()
        signals = []
        color   = "Verde"

        # Cambio de regimen reciente
        if len(hist) >= 2:
            curr = hist["regime"].iloc[-1]
            prev = hist["regime"].iloc[-2]
            if curr != prev:
                signals.append(f"Cambio regimen: {prev} -> {curr}")
                color = "Rojo"
        else:
            curr = hist["regime"].iloc[-1] if not hist.empty else "Desconocido"
            prev = None

        # Senales de indicadores: interseccion de los ultimos n_last meses
        window = [_semaforo_indicator_signals(filled.iloc[:len(filled) - k]) for k in range(n_last)]
        for key, (sev, text) in window[0].items():
            if not all(key in w for w in window[1:]):
                continue
            sev = min((w[key][0] for w in window), key=_SEMAFORO_SEVERITY.get)
            signals.append(text)
            if _SEMAFORO_SEVERITY[sev] > _SEMAFORO_SEVERITY[color]:
                color = sev

        return SemaforoResult(
            color=color,
            signals=signals,
            regime_prev=prev if prev != curr else None,
            regime_curr=curr,
        )

    def current_regime_report(self) -> str:
        """Informe legible del regimen actual."""
        r = self.classify_current()
        lines = [
            f"REGIMEN MACRO ACTUAL ({r.date.strftime('%B %Y')})",
            f"{'='*45}",
            f"Regimen:          {r.regime}",
            f"",
            f"Indicadores de ciclo:",
            f"  IPC medio EU+ES: {r.ipc_yoy_avg*100:.1f}%" if r.ipc_yoy_avg else "  IPC: N/D",
            f"  CLI Alemania (proxy zona euro): {r.cli_eu:.1f}" if r.cli_eu else "  CLI: N/D",
            f"  Tipo deposito:   {r.rate_deposit:.2f}%" if r.rate_deposit else "  Tipo: N/D",
            f"  Petroleo YoY:    {r.oil_yoy*100:+.1f}%" if r.oil_yoy else "  Petroleo: N/D",
            f"",
            f"Indicadores de estres financiero:",
            f"  Spread HY:       {r.spread_hy:.2f}%" if r.spread_hy else "  Spread HY: N/D",
            f"  VIX YoY:         {r.vix_yoy:+.1f}%" if r.vix_yoy else "  VIX YoY: N/D",
            f"  Term spread US:  {r.term_spread:+.2f}%" if r.term_spread is not None else "  Term spread US: N/D",
            f"",
            f"Pesos de cartera recomendados:",
            f"  Defensiva:       {r.weight_defensive:.0%}",
            f"  Equilibrada:     {r.weight_balanced:.0%}",
            f"  Dinamica:        {r.weight_dynamic:.0%}",
        ]
        sem = self.semaforo()
        lines += [
            f"",
            f"Semaforo:         {sem.color}",
        ]
        for s in sem.signals:
            lines.append(f"  ! {s}")
        return "\n".join(lines)
