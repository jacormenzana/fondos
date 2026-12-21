# proyecto3/src/fund_scorer.py  — v17
# -*- coding: utf-8 -*-
"""
Motor de scoring de fondos para P3.

Calcula el score compuesto de cada fondo combinando:
  - Capa 1: Filtros duros (exclusión automática)
  - Capa 2: Scoring base (métricas intrínsecas P2)
  - Capa 3: Multiplicadores de régimen macro

El score final determina la elegibilidad y ranking de cada fondo
dentro de su sub-cartera (Defensiva, Equilibrada, Dinámica).

Pesos del scoring base (horizon=since_inception):
    return_ann real      Defensiva 20% / Equilibrada 25% / Dinámica 30%
    sharpe               Defensiva 25% / Equilibrada 20% / Dinámica 15%
    max_drawdown         Defensiva 30% / Equilibrada 20% / Dinámica 15%
    alpha_persistence    15% en todas
    capture_ratio        Defensiva  5% / Equilibrada 10% / Dinámica 15%
    momentum_rank        Defensiva  5% / Equilibrada 10% / Dinámica 10%

Multiplicadores estructurales:
    fx_contribution_pct > 0.60   x0.80  retorno mayormente divisa (FND-0235: con FX_CONTRIBUTION_EUR_VIEW_ENABLED,
                                        |fx_contribution_ann| > FX_CONTRIBUTION_PP_LIMIT = 2 pp/anio, vista del inversor EUR)
    alpha_persistence > 0.60     x1.15  gestor consistente

Multiplicadores macro RETIRADOS 2026-10-04 (FND-0225, decision del propietario tras el backtest PIT de universo
completo, runs 20261004_165611 / 20261004_172934): beta_oil > 0.01 x1.20, beta_rate_eu < -0.10 x0.70,
macro_r2 > 0.50 x0.85 y las patas de crisis beta_spread_hy / beta_vix (x0.60 / x1.30). Las de petroleo, VIX y spread
HY no se activaban NUNCA en produccion (umbrales 15-40x fuera del rango real de las betas y, ademas, con el signo
invertido); el spread HY no aporta nada y el VIX solo se comporta como una penalizacion de volatilidad suave cuyo
beneficio es un unico episodio (2008-09); macro_r2 penalizaba a los fondos que menos caen. La penalizacion FX y el bonus
de persistencia de alpha de la lista de arriba quedaron NEUTRALES (x1.0) con el veredicto SIMPLIFY de FND-0193
(2026-10-19: todos los MULT_* de scorer_params.yaml valen 1.0, PREREG_FND-0193 / SIMPLIFY_RUNBOOK_FND-0193): sus
umbrales se siguen cargando y evaluando, sin efecto sobre el score; el codigo se retira tras dos ciclos estables.
Las betas macro se siguen calculando en P2 (informes, auditoria); el scorer ya no las lee.

Filtros duros:
    max_drawdown < límite_sub    excluir (riesgo de ruina)
    return_ann real < límite_sub excluir (destruye patrimonio real)
    srri_nav > 5 en Defensiva    excluir
    srri_nav desconocido (NULL) en Defensiva    excluir (FND-0438: desconocido no es riesgo minimo)
    Credit_Quality=High Yield en Defensiva  excluir (v17)

Cambios v17:
  - load_fund_metrics_for_scoring: SELECT fund_master ampliado con
    Investment_Focus, Credit_Quality, Ongoing_Charge, SRRI_Quality_Flag
  - check_hard_filters: filtro Credit_Quality='High Yield' en Defensiva

P2-03 / Option B — Recalentamiento y Recalentamiento_Tardio (cierre 2026-08-19):
  En la serie macro disponible (2000-03 → 2026-08, 320 meses), los regímenes
  Recalentamiento y Recalentamiento_Tardio registran n_obs=0 porque Shock_Energetico
  (WTI YoY > 25%) preempta todos los periodos de IPC alto. Es un resultado
  estructural del clasificador, no un defecto de código. Confirmado por DB query
  2026-08-14 sobre 3,600 combinaciones ISIN-métrica.
  Comportamiento de fallback (Option B aceptado): cuando regime_return_p25/p75 y
  regime_sharpe_p25/p75 son None (ningún fondo tiene n_obs >= MIN_OBS_REGIME en el
  régimen activo), compute_regime_multiplier() devuelve multiplicador=1.0 para todos
  los fondos — el scoring base rige sin ajuste empírico de régimen. No se requiere
  cambio de umbral ni nueva ejecución del pipeline.
  Véase también: regime_returns.py (nota sobre cobertura, P2-03 / ACT-08 2026-08-18).
"""

import pandas as pd
import numpy as np
from pathlib import Path
from dataclasses import dataclass, field
import sys
import json
from datetime import date

_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_ROOT))

from proyecto3.src.regime_classifier import RegimeResult
from proyecto3.src import ranking_levers as RL                     # Package L step F: the four preregistered levers, one implementation for the live build and the PIT (R3)
from proyecto3.src import macro_legs as ML                          # FND-0479: the within-nature macro legs, one implementation for the live build and the PIT
from shared import config as _shared_config
from shared.config import (
    METRIC_VERSION_SHORT,
    SHORT_HORIZON_SCORING_ENABLED,
    ROLLING_PCTILE_HORIZON,
    ROLLING_PCTILE_P3_ENABLED,
)
from shared.db import executemany
from shared.doc_eligibility import wrong_doc_reasons
from shared.metric_run_version import is_current, load_run_tokens   # FND-0438: a leftover row (older than the last P2 evaluation of its family) is never scored
from shared.nav_continuity import gap_reason
from shared.p2_dq_gate import family_of


# ============================================================
# Constantes
# ============================================================

# FND-0192: every number below comes from proyecto3/config/scorer_params.yaml (validated on load); the names are unchanged.
# SCORER_CONFIG_HASH identifies the loaded values and feeds the PIT cache keys. To try other values, point load_scorer_params()
# at another file and reload this module (the values are read once, at import).
from proyecto3.src.scorer_config import SCORER_CONFIG_HASH, load_scorer_params  # noqa: E402

_P = load_scorer_params()

# Inline numbers that used to sit inside the functions
REGIME_PERCENTILE_LOW = _P["REGIME_PERCENTILE_LOW"]
REGIME_PERCENTILE_HIGH = _P["REGIME_PERCENTILE_HIGH"]
SHORT_HORIZON_WEIGHTS = _P["SHORT_HORIZON_WEIGHTS"]

# Pesos scoring base globales (fallback)
BASE_WEIGHTS = _P["BASE_WEIGHTS"]

# Pesos diferenciados por sub-cartera
SUBPORTFOLIO_WEIGHTS = _P["SUBPORTFOLIO_WEIGHTS"]

# Bonus por naturaleza del fondo según sub-cartera
NATURE_PROFILE_BONUS = _P["NATURE_PROFILE_BONUS"]

# Filtros duros por sub-cartera
MAX_DRAWDOWN_BY_SUB = _P["MAX_DRAWDOWN_BY_SUB"]

# Retorno real mínimo por sub-cartera
MIN_REAL_RETURN_BY_SUB = _P["MIN_REAL_RETURN_BY_SUB"]

# Filtros duros globales
MAX_DRAWDOWN_LIMIT = _P["MAX_DRAWDOWN_LIMIT"]
MIN_REAL_RETURN = _P["MIN_REAL_RETURN"]
MAX_SRRI_DEFENSIVE = _P["MAX_SRRI_DEFENSIVE"]

# Umbrales multiplicadores estructurales (los macro -oil, tipos, R2, crisis VIX/spread- se retiraron, ver docstring)
FX_CONTRIBUTION_LIMIT = _P["FX_CONTRIBUTION_LIMIT"]
ALPHA_PERS_THRESHOLD = _P["ALPHA_PERS_THRESHOLD"]

# Multiplicadores
MULT_FX_MALUS = _P["MULT_FX_MALUS"]
MULT_ALPHA_BONUS = _P["MULT_ALPHA_BONUS"]

# §3f — Crisis stress thresholds (crisis_stress_score_mdd and _ttr)
CRISIS_MDD_SHALLOW = _P["CRISIS_MDD_SHALLOW"]
CRISIS_MDD_DEEP = _P["CRISIS_MDD_DEEP"]
CRISIS_TTR_FAST = _P["CRISIS_TTR_FAST"]
CRISIS_TTR_SLOW = _P["CRISIS_TTR_SLOW"]
MULT_CRISIS_MDD_BONUS = _P["MULT_CRISIS_MDD_BONUS"]
MULT_CRISIS_MDD_MALUS = _P["MULT_CRISIS_MDD_MALUS"]
MULT_CRISIS_TTR_BONUS = _P["MULT_CRISIS_TTR_BONUS"]
MULT_CRISIS_TTR_MALUS = _P["MULT_CRISIS_TTR_MALUS"]

# §3f — Regime Sharpe multipliers (modestos: complementan el regime_return)
MULT_REGIME_SHARPE_BONUS = _P["MULT_REGIME_SHARPE_BONUS"]
MULT_REGIME_SHARPE_MALUS = _P["MULT_REGIME_SHARPE_MALUS"]

# §3f — Regime Sortino multipliers (downside-risk lens: complementa Sharpe)
MULT_REGIME_SORTINO_BONUS = _P["MULT_REGIME_SORTINO_BONUS"]
MULT_REGIME_SORTINO_MALUS = _P["MULT_REGIME_SORTINO_MALUS"]

# §3f — Regime Max-DD multipliers (capital-destruction lens por régimen)
# max_dd es negativo: mayor valor absoluto = peor (e.g. -0.40 < -0.10).
MULT_REGIME_MAXDD_BONUS = _P["MULT_REGIME_MAXDD_BONUS"]
MULT_REGIME_MAXDD_MALUS = _P["MULT_REGIME_MAXDD_MALUS"]

# Umbral mínimo de regime_coverage_ratio para aplicar multiplicadores empíricos.
# Por debajo del umbral, los multiplicadores de régimen se ponderan hacia 1.0
# (fondo con historia insuficiente en regímenes → no castigar/premiar con pocos datos).
REGIME_COVERAGE_MIN = _P["REGIME_COVERAGE_MIN"]
REGIME_COVERAGE_DAMP = _P["REGIME_COVERAGE_DAMP"]

# §3f — Slope trend thresholds (normalized slope: std-devs per period)
SLOPE_IMPROVING_THRESHOLD = _P["SLOPE_IMPROVING_THRESHOLD"]
SLOPE_DETERIORATING_THRESHOLD = _P["SLOPE_DETERIORATING_THRESHOLD"]
MULT_SLOPE_BONUS = _P["MULT_SLOPE_BONUS"]
MULT_SLOPE_MALUS = _P["MULT_SLOPE_MALUS"]

# -- Horizonte corto — gate duro defensivo (v24) -------------------------
# Umbral de drawdown corto (rolling_6m, metric_version='d1') por sub-cartera.
# Fondos que superen la pérdida máxima reciente son excluidos del ciclo.
# None = gate inactivo para esa sub-cartera.
SHORT_DD_LIMIT_BY_SUB: dict[str, float | None] = _P["SHORT_DD_LIMIT_BY_SUB"]

# Umbral de volatilidad diaria AC-ajustada (rolling_3m) por sub-cartera.
# Fondos con vol corta superior son excluidos.
# None = gate inactivo.
SHORT_VOL_LIMIT_BY_SUB: dict[str, float | None] = _P["SHORT_VOL_LIMIT_BY_SUB"]

# Umbral de iliquidez: si liquidity_flag > este valor, los gates cortos se omiten
# (datos no confiables — fondos con NAV diario sintético).
SHORT_LIQUIDITY_TRUST_THRESHOLD: float = _P["SHORT_LIQUIDITY_TRUST_THRESHOLD"]
# FND-0303 V2 (PIT experiment only, 0 = off): the live scorer does not read it; the PIT chain reads scorer_config.COMMON_WINDOW_MONTHS.
COMMON_WINDOW_MONTHS: int = _P["COMMON_WINDOW_MONTHS"]

# Bonus/malus empírico por régimen
MULT_REGIME_RETURN_BONUS = _P["MULT_REGIME_RETURN_BONUS"]
MULT_REGIME_RETURN_MALUS = _P["MULT_REGIME_RETURN_MALUS"]
MIN_OBS_REGIME_SCORING = _P["MIN_OBS_REGIME_SCORING"]

# Sub-carteras por naturaleza de fondo
SUBPORTFOLIO_MAPPING = _P["SUBPORTFOLIO_MAPPING"]


# ============================================================
# Dataclasses
# ============================================================

def _build_score_notes(regime: str, exclusion_reason: str | None, exemption_grace: str | None = None) -> str:
    """Construye el campo `notes` persistido en fund_scores.

    Fase 1i (P#11): esta expresion estaba duplicada verbatim entre
    FundScore.to_db_row() y _persist_scores() -- la version dict-based
    (FundScore) nunca llega a instanciarse en score_funds(), que trabaja
    sobre un DataFrame y persiste via _persist_scores() directamente, pero
    ambos caminos construian el mismo string de forma independiente.
    Extraido aqui como el unico punto que lo hace.
    """
    notes = f"regime={regime}"
    if exclusion_reason:
        notes += f" | excluido: {exclusion_reason}"
    if isinstance(exemption_grace, str) and exemption_grace:     # FND-0394 (a NaN from a frame where only some rows are in grace is not a note): an expired verified-genuine exemption still counts for THIS build only
        notes += f" | {exemption_grace}"
    return notes


@dataclass
class FundScore:
    isin:              str
    fund_name:         str
    fund_nature:       str
    score_base:        float
    score_final:       float
    eligible:          bool
    subportfolio:      str
    exclusion_reason:  str | None
    multiplier:        float = 1.0
    score_detail:      dict = field(default_factory=dict)

    def to_db_row(self, regime: str, score_version: str = "v1") -> dict:
        """
        Fase 3a (P3 optimization plan, migracion SQLite 2026-09-19):
        fund_scores' PK se extendio a (isin, block, score_version, regime,
        as_of_date) -- ver shared/migrate_schema_v27.py. regime y
        as_of_date ahora son columnas reales de las que depende la PK (no
        solo texto en notes); score_base/multiplier/exclusion_reason
        tambien se persisten como columnas propias.
        """
        today = pd.Timestamp.today().strftime("%Y-%m-%d")
        return {
            "isin":             self.isin,
            "block":            self.fund_nature,
            "score_version":    score_version,
            "regime":           regime,
            "as_of_date":       today,
            "score_total":      round(self.score_final, 6),
            "score_base":       round(self.score_base, 6),
            "multiplier":       self.multiplier,
            "score_detail":     json.dumps(self.score_detail, ensure_ascii=False),
            "eligible":         1 if self.eligible else 0,
            "exclusion_reason": self.exclusion_reason,
            "calculated_at":    today,
            "notes":            _build_score_notes(regime, self.exclusion_reason),
        }


# ============================================================
# Carga de métricas P2  (v17 — SELECT ampliado)
# ============================================================

def scoring_metric_requests(regime: str | None = None) -> list:
    """(metric, horizon, real_flag) triples that load_fund_metrics_for_scoring reads from fund_metrics (pure: no DB).
    Extracted from the loader so what the scorer asks for can be tested against what P2 writes (FND-0199)."""
    metrics_needed = [
        ("return_ann",          "since_inception", 1),  # real
        ("sharpe",              "since_inception", 0),
        ("max_dd",        "since_inception", 0),
        ("alpha_persistence",   "since_inception", 0),
        ("capture_ratio",       "since_inception", 0),
        ("momentum_rank",       "since_inception", 0),
        ("fx_contribution_pct", "since_inception", 0),
        ("srri_nav",            "since_inception", 0),
    ]
    if _shared_config.FX_CONTRIBUTION_EUR_VIEW_ENABLED:      # FND-0235: the malus reads the signed pp contribution
        metrics_needed.append(("fx_contribution_ann", "since_inception", 0))

    # Crisis stress (always load — used in Crisis_Financiera multiplier)
    metrics_needed += [
        ("crisis_stress_score_mdd", "since_inception", 0),
        ("crisis_stress_score_ttr", "since_inception", 0),
    ]

    # Métricas dinámicas por régimen
    if regime:
        from proyecto3.src.regime_classifier import _REGIME_SUFFIX
        suffix = _REGIME_SUFFIX.get(regime)
        if suffix:
            metrics_needed += [
                (f"return_ann_{suffix}", "since_inception", 0),
                (f"sharpe_{suffix}",     "since_inception", 0),
                (f"n_obs_{suffix}",      "since_inception", 0),
                # §3f: downside-risk lenses — computed by regime_returns but unused until now
                (f"sortino_{suffix}",    "since_inception", 0),
                (f"max_dd_{suffix}",     "since_inception", 0),
            ]
        # §3f: coverage guard — how many of the 7 regimes have enough history per fund
        metrics_needed += [
            ("regime_coverage_ratio", "since_inception", 0),
        ]

    # P2-10: rolling percentile signals + slope trends (kill-switched)
    if ROLLING_PCTILE_P3_ENABLED:
        metrics_needed += [
            ("vol_ann_pctile_cat",    ROLLING_PCTILE_HORIZON, 0),     # FND-0199: P2 stores these per rolling window
            ("max_dd_pctile_cat",     ROLLING_PCTILE_HORIZON, 0),
            ("return_ann_pctile_cat", ROLLING_PCTILE_HORIZON, 0),
            # §3e slope trends (rolling_3y window, same horizon key)
            ("sharpe_slope",          "rolling_3y",      0),
            ("return_ann_slope",      "rolling_3y",      1),
        ]

    # FND-0479: the inputs of the within-nature macro legs, read ONLY while a macro-leg switch is ON (OFF: the request list is exactly what it was)
    if _shared_config.MACRO_LEGS_CALIBRATED_ENABLED or _shared_config.MACRO_LEGS_SHADOW_ENABLED:
        metrics_needed += [(m, "since_inception", 0) for m in MACRO_LEG_INPUTS]

    return metrics_needed


# FND-0479: the P2 metrics the macro legs read (proyecto3/src/macro_legs.py): the four betas of P2's macro OLS and the fund's own volatility (the VIX residual)
MACRO_LEG_INPUTS = ("beta_spread_hy", "beta_vix", "beta_oil", "beta_rate_eu", "vol_ann")


def load_fund_metrics_for_scoring(
    conn: "psycopg.Connection",
    regime: str | None = None,
) -> pd.DataFrame:
    """
    Carga todas las métricas necesarias para el scoring desde fund_metrics.
    Devuelve DataFrame indexado por ISIN con una columna por métrica.

    regime: si se proporciona, carga también las métricas históricas
            del régimen activo (return_ann_{suffix}, sharpe_{suffix},
            n_obs_{suffix}) para usar como multiplicadores empíricos.

    v17: SELECT fund_master ampliado con Investment_Focus, Credit_Quality,
         Ongoing_Charge y SRRI_Quality_Flag.
    """
    # Métricas estáticas (independientes del régimen)
    metrics_needed = scoring_metric_requests(regime)

    ph = "%s"
    rows = []
    tokens = load_run_tokens(conn)          # FND-0438 audit 1: {(isin, family): version of its last evaluation}; a row older than that is a leftover and is never scored
    leftovers: set = set()

    def _add(result, metric: str, col: str) -> None:
        """Append the current rows of one metric under the frame column `col`; a leftover is counted, not read."""
        family = family_of(metric)
        for isin, value, version in result:
            if is_current(version, tokens.get((isin, family))):
                rows.append({"isin": isin, "metric": col, "value": float(value)})
            else:
                leftovers.add((isin, metric))

    for metric, horizon, real_flag in metrics_needed:
        result = conn.execute(f"""
            SELECT isin, value, algorithm_version
            FROM fund_metrics
            WHERE metric={ph} AND horizon={ph} AND real_flag={ph}
              AND value IS NOT NULL
        """, (metric, horizon, real_flag)).fetchall()
        _add(result, metric, metric)

    # -- v24: métricas de horizonte corto (metric_version='d1') ---------------
    # Leemos short_max_drawdown (rolling_6m), short_vol_adj (rolling_3m) y
    # short_liquidity_flag (rolling_6m) para el gate duro. También
    # short_return_cum (rolling_3m/6m) si SHORT_HORIZON_SCORING_ENABLED.
    short_metrics: list[tuple[str, str, int]] = [
        ("short_max_drawdown",   "rolling_6m", 0),
        ("short_vol_adj",        "rolling_3m", 0),
        ("short_liquidity_flag", "rolling_6m", 0),
    ]
    if SHORT_HORIZON_SCORING_ENABLED:
        short_metrics += [
            ("short_return_cum", "rolling_3m", 0),
            ("short_return_cum", "rolling_6m", 0),
        ]
    for metric, horizon, real_flag in short_metrics:
        result = conn.execute(f"""
            SELECT isin, value, algorithm_version
            FROM fund_metrics
            WHERE metric={ph} AND horizon={ph} AND real_flag={ph}
              AND metric_version={ph}
              AND value IS NOT NULL
        """, (metric, horizon, real_flag, METRIC_VERSION_SHORT)).fetchall()
        # Suffix horizon so rolling_3m / rolling_6m don't collide
        col = f"{metric}__{horizon}" if "rolling" in horizon else metric
        _add(result, metric, col)

    # -- Package L step F: the P2 metrics of the levers that are ON (none while they ship OFF: the query list and the frame are then exactly what they were) -------------
    for metric, horizon, real_flag in lever_metric_requests(RL.LeverConfig.from_config()):
        result = conn.execute(f"""
            SELECT isin, value, algorithm_version
            FROM fund_metrics
            WHERE metric={ph} AND horizon={ph} AND real_flag={ph}
              AND value IS NOT NULL
        """, (metric, horizon, real_flag)).fetchall()
        _add(result, metric, f"{metric}__{horizon}")

    if leftovers:
        print(f"[SCORER] {len(leftovers)} stored metrics of {len({i for i, _ in leftovers})} funds not read: older than the last P2 evaluation of their family")
    if not rows:
        return pd.DataFrame()

    df = pd.DataFrame(rows)
    wide = df.pivot_table(index="isin", columns="metric",
                          values="value", aggfunc="last")
    wide.columns.name = None

    # Renombrar return_ann real
    if "return_ann" in wide.columns:
        wide = wide.rename(columns={"return_ann": "return_ann_real"})

    # Añadir atributos de fund_master — solo universo activo (In_Current_Universe=1)
    # fetchall()+DataFrame(columns=...) explícitos, NO pd.read_sql(sql, conn): Postgres
    # folds unquoted column ALIASES to lowercase too (cursor.description reports 'isin',
    # 'fund_name', ... regardless of the query's own "AS ISIN"/"AS Fund_Name" text — verified
    # live 2026-09-21), so pd.read_sql would silently build a lowercase-keyed DataFrame here,
    # breaking .set_index("ISIN") outright. Same root cause as db_readers.py::
    # load_fund_attributes() and nav_discovery.py's dict(row) fixes earlier this migration.
    _fm_cols = ["ISIN", "Fund_Name", "Fund_Nature", "srri_kiid", "Investment_Focus",
                "Credit_Quality", "Ongoing_Charge", "SRRI_Quality_Flag", "fund_family_id",
                "Entry_Fee_Pct", "Exit_Fee_Pct"]        # FND-0436: one-off fees (ratios), read by the fee-aware class rule / its shadow only; no other code reads them from this frame
    _fm_rows = conn.execute("""
        SELECT ISIN, Fund_Name, Fund_Nature, SRRI as srri_kiid,
               Investment_Focus, Credit_Quality,
               Ongoing_Charge_Recurrent AS Ongoing_Charge,
               SRRI_Quality_Flag, fund_family_id,
               Entry_Fee_Pct, Exit_Fee_Pct
        FROM fund_master
        WHERE In_Current_Universe = 1
    """).fetchall()
    fm = pd.DataFrame(_fm_rows, columns=_fm_cols).set_index("ISIN")

    # inner join: huerfanos (In_Current_Universe=0) quedan excluidos del scoring
    out = wide.join(fm, how="inner")
    if _shared_config.FUND_DATA_ELIGIBILITY_ENABLED:             # FND-0251 Commit B: OFF = no extra query, no extra column
        out = out.join(load_eligibility_inputs(conn)[ELIGIBILITY_COLUMNS], how="left")
    if _shared_config.P3_WRONG_DOC_EXCLUSION_ENABLED:            # FND-0323 D1: OFF = no extra query, no extra column
        reasons = wrong_doc_reasons(conn)
        out["doc_status_reason"] = pd.Series([reasons.get(i) for i in out.index], index=out.index, dtype=object)
    if _shared_config.DATA_SUSPECT_ENABLED:                      # FND-0394 phase 2 (ships OFF): the shared suspicion predicate; OFF = no extra query, no extra column
        from shared.data_exemption import grace_isins, load_build_dates
        from shared.data_suspect import load_suspect_reasons
        suspects = load_suspect_reasons(conn)
        graces = grace_isins(_shared_config.DATA_SUSPECT_EXEMPTIONS, date.today(), load_build_dates(conn), _shared_config.DATA_SUSPECT_EXEMPTION_WARN_DAYS)
        out["data_suspect_reason"] = pd.Series([suspects.get(i) for i in out.index], index=out.index, dtype=object)
        out["exemption_grace"] = pd.Series([graces.get(i) for i in out.index], index=out.index, dtype=object)
    if _shared_config.P3_DATA_HOLD_ENABLED:                      # owner order 2026-11-08 (FND-0403): OFF = no extra column; no query either way (the registry is config)
        from shared.data_hold import hold_reasons
        holds = hold_reasons(_shared_config.P3_DATA_HOLDS, date.today())
        out["data_hold_reason"] = pd.Series([holds.get(i) for i in out.index], index=out.index, dtype=object)
    if _shared_config.P3_CLASS_ACCESS_ENABLED:                   # FND-0475 S4: a class the owner cannot buy at DB; OFF = no extra query, no extra column
        from shared.class_access import access_reasons
        acc = access_reasons(conn, date.today(), _shared_config.CLASS_ACCESS_MIN_CAP, _shared_config.CLASS_ACCESS_RESTRICTION_FILTER_ENABLED)
        out["class_access_reason"] = pd.Series([acc.get(i) for i in out.index], index=out.index, dtype=object)
    if _shared_config.P3_EXIT_TERMS_ENABLED:                     # FND-0495: the KID's dealing interval + redemption notice; OFF = no extra query, no extra column
        from shared.exit_terms import load_exit_terms, oldest_kid_date, reasons_and_warnings
        reasons, warnings = reasons_and_warnings(load_exit_terms(conn), _shared_config.P3_EXIT_WINDOW_MAX_BD,
                                                 oldest_kid_date(date.today(), _shared_config.P3_EXIT_KID_MAX_AGE_YEARS))
        out["exit_terms_reason"] = pd.Series([reasons.get(i) for i in out.index], index=out.index, dtype=object)
        out["exit_terms_warning"] = pd.Series([warnings.get(i) for i in out.index], index=out.index, dtype=object)
        print(f"  [Scorer] exit terms: {out['exit_terms_reason'].notna().sum()} funds excluded, "
              f"{out['exit_terms_warning'].notna().sum()} kept with a warning (terms not stated, or a KID too old)")
    if _shared_config.P3_CREDIT_DEFAULT_AS_HY != "off":         # credit option (ii), FND-0438: a default Credit_Quality is High Yield for Defensiva; 'off' = no extra query, no extra column
        from shared.credit_default_rule import load_default_credit_reasons
        cdr = load_default_credit_reasons(conn, _shared_config.P3_CREDIT_DEFAULT_AS_HY)
        out["credit_default_reason"] = pd.Series([cdr.get(i) for i in out.index], index=out.index, dtype=object)
        print(f"  [Scorer] credit option (ii) {_shared_config.P3_CREDIT_DEFAULT_AS_HY}: {out['credit_default_reason'].notna().sum()} funds on a default "
              f"Credit_Quality, ineligible in Defensiva only")
    return out


# ============================================================
# Elegibilidad de datos en construccion (FND-0251, Commit B)
# ============================================================

ELIGIBILITY_COLUMNS = ["nav_last_date", "nav_age_days", "residual_reason", "nav_gap_reason"]
RESIDUAL_AUDIT_DOMAIN = "p2_metrics"      # audit_finding / audit_accepted_finding.domain of the P2 statistical audit


def load_eligibility_inputs(conn: "psycopg.Connection", as_of: date | None = None) -> pd.DataFrame:
    """Per-fund inputs of the build-time data eligibility rule (read-only). Index isin; columns:
      nav_last_date   newest fund_nav_monthly date (NaT = the fund has no monthly NAV)
      nav_age_days    (as_of - nav_last_date).days, NaN when there is no NAV
      residual_reason 'RULE (AP, hasta DATE); ...' for the ACTIVE accepted audit residuals of the fund, else None
      nav_gap_reason  'nav_gap: coverage 34% (35/104 months, 2018-03..2026-10), longest gap 5 months, 27 gaps' when the fund's own monthly NAV span
                      is too sparse (P3_FUND_NAV_MIN_COVERAGE / P3_FUND_NAV_MAX_GAP_RUN_MONTHS), else None
    A missing control.audit_accepted_finding (owner migration not applied) means no residuals, not an error."""
    from shared.statistical_audit.accepted_residuals import load_accepted
    as_of = as_of or date.today()
    nav = conn.execute("SELECT isin, MAX(date) FROM fund_nav_monthly GROUP BY isin").fetchall()
    out = pd.DataFrame([tuple(r) for r in nav], columns=["isin", "nav_last_date"]).set_index("isin")
    reasons: dict = {}
    if conn.execute("SELECT to_regclass('audit_accepted_finding')").fetchone()[0] is not None:
        for rule_id, by_isin in load_accepted(conn, RESIDUAL_AUDIT_DOMAIN, as_of).items():
            for isin, (ap_id, until) in by_isin.items():
                reasons.setdefault(isin, []).append(f"{rule_id} ({ap_id}, hasta {until})")
    out = out.join(pd.Series({i: "; ".join(sorted(v)) for i, v in reasons.items()}, name="residual_reason", dtype=object), how="outer")
    out["nav_age_days"] = [(as_of - d).days if pd.notna(d) else np.nan for d in out["nav_last_date"]]
    out["nav_gap_reason"] = pd.Series(_nav_gap_reasons(conn), dtype=object)
    return out[ELIGIBILITY_COLUMNS]


def _nav_gap_reasons(conn: "psycopg.Connection") -> dict:
    """{isin: reason} for the funds whose monthly NAV is too sparse over their own first..last span (FND-0251 item C). One static query:
    the gap before each month is (months since the previous row) - 1; coverage = rows / expected months."""
    min_cov = _shared_config.P3_FUND_NAV_MIN_COVERAGE
    max_run = _shared_config.P3_FUND_NAV_MAX_GAP_RUN_MONTHS
    rows = conn.execute(
        "SELECT isin, COUNT(*) AS n_rows, MIN(m) AS first_m, MAX(m) AS last_m, COALESCE(MAX(gap), 0) AS longest_gap, "
        "COUNT(*) FILTER (WHERE gap > 0) AS n_gaps FROM ("
        "SELECT isin, m, ((EXTRACT(year FROM m) * 12 + EXTRACT(month FROM m)) - "
        "LAG(EXTRACT(year FROM m) * 12 + EXTRACT(month FROM m)) OVER (PARTITION BY isin ORDER BY m) - 1) AS gap FROM ("
        "SELECT isin, date_trunc('month', date)::date AS m FROM fund_nav_monthly GROUP BY isin, date_trunc('month', date)) mm) g "
        "GROUP BY isin").fetchall()
    out: dict = {}
    for isin, n_rows, first_m, last_m, longest, n_gaps in rows:
        # the predicate and its reason text live in shared/nav_continuity.py (FND-0254: the PIT backtest evaluates the SAME rule)
        reason = gap_reason(n_rows, first_m.year * 12 + first_m.month - 1, last_m.year * 12 + last_m.month - 1,
                            longest, n_gaps, min_cov, max_run)
        if reason is not None:
            out[isin] = reason
    return out


# ============================================================
# Normalización de métricas
# ============================================================

def _normalize_metric(series: pd.Series, invert: bool = False) -> pd.Series:
    """
    Normaliza una serie al rango [0, 1] usando percentil rank.
    Si invert=True, valores menores son mejores (ej. drawdown).
    """
    ranked = series.rank(pct=True, na_option="bottom")
    return 1 - ranked if invert else ranked


# ============================================================
# Scoring base
# ============================================================

def compute_base_scores(
    df: pd.DataFrame,
    subportfolio: str = "Equilibrada",
    levers: "RL.LeverConfig | None" = None,
    recovery_k: "float | None" = None,
) -> pd.Series:
    """
    Calcula el score base [0,1] para cada fondo usando pesos diferenciados
    por sub-cartera, con bonus por adecuación al perfil.

    Normalización por naturaleza: cada tipo de fondo compite contra sus iguales
    antes de recibir el bonus de naturaleza para escalar entre tipos.

    Package L step F (PREREG_P3_5A), both default to "nothing happens": `recovery_k` (L3) is the factor to apply in the recovery state of the pool (None = not in recovery): the nature bonus
    b becomes 1 + (b - 1) k and the max_dd weight w k, the other weights rescaled proportionally; `levers.l4_h_years` (L4) deducts (entry + exit) / H from the return metric BEFORE its
    within-nature percentile normalisation (an unknown fee takes the median penalty of the nature cell; the persisted metric stays the raw one).
    """
    weights      = dict(SUBPORTFOLIO_WEIGHTS.get(subportfolio, BASE_WEIGHTS))
    nature_bonus = NATURE_PROFILE_BONUS.get(subportfolio, {})

    # -- v24: añadir pesos cortos si el kill-switch está activo --------------
    # Pesos modestos (3-5%); columnas con sufijo __horizonte (R-1: no dup).
    # Las métricas de retorno corto son señales de tendencia secundarias.
    if SHORT_HORIZON_SCORING_ENABLED:
        weights.update(SHORT_HORIZON_WEIGHTS.get(subportfolio, {}))
    if levers is not None and levers.l5_nature_k is not None:        # L5 (PREREG_P3_9): the nature bonus scaled toward 1 in every sub-portfolio; k = 1 is the identity
        nature_bonus = RL.modulate_bonus(nature_bonus, levers.l5_nature_k)
    if levers is not None and levers.l6_chase_f is not None and subportfolio in RL.L6_SUBS:       # L6 (PREREG_P3_9): the two trailing-performance weights of Equilibrada scaled by f; f = 1 is the identity
        weights = RL.scale_weights(weights, RL.L6_METRICS, levers.l6_chase_f)
    if recovery_k is not None:                                       # L3: only in the recovery state of the pool; k = 1 is the identity
        weights, nature_bonus = RL.modulate_weights(weights, recovery_k), RL.modulate_bonus(nature_bonus, recovery_k)
    l4_h = levers.l4_h_years if levers is not None else None

    # Métricas que deben invertirse (menor RAW = mejor), para
    # _normalize_metric(invert=True) -- Fase 1a (P3 optimization plan):
    # esta lista incluia "max_dd", pero max_dd se almacena en fund_metrics
    # estrictamente <= 0 (verificado en vivo: 57.166 filas, min -0.97, max
    # 0.0, cero valores positivos), así que un valor MENOS negativo (más
    # cercano a 0) ya es el mejor resultado bajo el rank ascendente sin
    # invertir. Invertirlo premiaba el peor drawdown -- sobre la métrica de
    # mayor peso individual en Defensiva (30%). No añadir una métrica aquí
    # sin verificar su signo almacenado primero; ver
    # shared/statistical_audit/catalog_metric_bounds.py para los bounds que
    # documentan la convención de signo de cada métrica (Fase 1b).
    _INVERTED_METRICS: set[str] = set()

    def _l4_net_return(cell: pd.DataFrame, col: pd.Series, h_years: float) -> pd.Series:
        """L4: the return metric net of the one-off fees amortised over H years, inside one normalisation cell. A cell with no known fee is left raw (no adjustment)."""
        pen, _n_unknown = RL.l4_penalty(cell, h_years)
        pen = pen.reindex(col.index)
        return col - pen.where(pen.notna(), 0.0)

    scores_by_nature = pd.Series(0.0, index=df.index)

    if "Fund_Nature" in df.columns:
        for nature in df["Fund_Nature"].dropna().unique():
            nature_mask = df["Fund_Nature"] == nature
            subset_n    = df[nature_mask]
            scores_n    = pd.Series(0.0, index=subset_n.index)

            for metric, weight in weights.items():
                if metric not in subset_n.columns:
                    continue
                col = subset_n[metric].dropna()
                if col.empty:
                    continue
                if l4_h is not None and metric == "return_ann_real":
                    col = _l4_net_return(subset_n, col, l4_h)
                invert     = metric in _INVERTED_METRICS
                normalized = _normalize_metric(col, invert=invert)
                scores_n   = scores_n.add(normalized * weight, fill_value=0)

            scores_by_nature = scores_by_nature.add(scores_n, fill_value=0)
    else:
        # Fallback: normalizar todo junto
        for metric, weight in weights.items():
            if metric not in df.columns:
                continue
            col = df[metric].dropna()
            if col.empty:
                continue
            if l4_h is not None and metric == "return_ann_real":
                col = _l4_net_return(df, col, l4_h)
            invert     = metric in _INVERTED_METRICS
            normalized = _normalize_metric(col, invert=invert)
            scores_by_nature = scores_by_nature.add(normalized * weight, fill_value=0)

    # Bonus por naturaleza
    if nature_bonus and "Fund_Nature" in df.columns:
        bonus_series     = df["Fund_Nature"].map(nature_bonus).fillna(1.0)
        scores_by_nature = scores_by_nature * bonus_series

    return scores_by_nature


# ============================================================
# Multiplicadores de régimen
# ============================================================

def compute_regime_multiplier(
    row: pd.Series,
    regime: str,
    regime_return_p25: float | None = None,
    regime_return_p75: float | None = None,
    regime_sharpe_p25: float | None = None,
    regime_sharpe_p75: float | None = None,
    regime_sortino_p25: float | None = None,
    regime_sortino_p75: float | None = None,
    regime_maxdd_p25: float | None = None,
    regime_maxdd_p75: float | None = None,
) -> tuple[float, dict]:
    """
    Calcula el multiplicador de régimen para un fondo.
    Devuelve (multiplicador, detalle_dict).

    Recalentamiento / Recalentamiento_Tardio: n_obs=0 en toda la serie histórica
    disponible (2000-03 → 2026-08, 320 meses). Shock_Energetico (WTI YoY > 25%)
    preempta todos los períodos de IPC alto. Cuando todos los percentiles de régimen
    son None, esta función devuelve multiplicador=1.0 — el score base rige sin ajuste
    empírico. Resultado estructural del clasificador, no un defecto. (P2-03 / ACT-08)
    Véase módulo docstring §P2-03 y regime_returns.py.
    """
    multiplier = 1.0
    detail: dict = {}

    # Multiplicadores macro (crisis spread/VIX, petroleo, tipos BCE, macro_r2) RETIRADOS 2026-10-04 (FND-0225): ver
    # el docstring del modulo. No reintroducir sin validacion fuera de muestra (FND-0193).

    # ── Penalización exceso divisa ────────────────────────────────────────────
    # FND-0235: with FX_CONTRIBUTION_EUR_VIEW_ENABLED the rule is on the EUR investor's signed contribution in pp (|fx_contribution_ann| >
    # FX_CONTRIBUTION_PP_LIMIT); the ratio below (|fx_contribution_pct| > 0.60) is the stored rule, unstable for low-return funds.
    if _shared_config.FX_CONTRIBUTION_EUR_VIEW_ENABLED:
        fx_val, fx_limit = row.get("fx_contribution_ann", np.nan), _shared_config.FX_CONTRIBUTION_PP_LIMIT
    else:
        fx_val, fx_limit = row.get("fx_contribution_pct", np.nan), FX_CONTRIBUTION_LIMIT
    if not pd.isna(fx_val) and abs(fx_val) > fx_limit:      # pd.isna: None / NaN / missing all mean "no malus" (np.isnan(None) raises)
        multiplier *= MULT_FX_MALUS
        detail["fx_malus"] = MULT_FX_MALUS

    # ── Bonus gestor consistente ──────────────────────────────────────────────
    alpha_pers = row.get("alpha_persistence", np.nan)
    if not np.isnan(alpha_pers) and alpha_pers > ALPHA_PERS_THRESHOLD:
        multiplier *= MULT_ALPHA_BONUS
        detail["alpha_persistence_bonus"] = MULT_ALPHA_BONUS

    # ── P2-10: señales rolling-percentil (kill-switched) ─────────────────────
    # Penaliza fondos en percentiles altos de volatilidad/drawdown recientes;
    # premia los que muestran retorno reciente en percentiles altos.
    # Multipliers deliberadamente modestos (feature no validada aún).
    if ROLLING_PCTILE_P3_ENABLED:
        vol_pct = row.get("vol_ann_pctile_cat", np.nan)
        if not np.isnan(vol_pct) and vol_pct >= 80:
            multiplier *= 0.90
            detail["roll_vol_high_pctile_malus"] = 0.90

        dd_pct = row.get("max_dd_pctile_cat", np.nan)
        if not np.isnan(dd_pct) and dd_pct >= 80:
            multiplier *= 0.90
            detail["roll_dd_high_pctile_malus"] = 0.90

        ret_pct = row.get("return_ann_pctile_cat", np.nan)
        if not np.isnan(ret_pct):
            if ret_pct >= 80:
                multiplier *= 1.10
                detail["roll_return_high_pctile_bonus"] = 1.10
            elif ret_pct <= 20:
                multiplier *= 0.90
                detail["roll_return_low_pctile_malus"] = 0.90

    # ── Bonus/malus empírico por historial en régimen activo ──────────────────
    if regime_return_p25 is not None and regime_return_p75 is not None:
        from proyecto3.src.regime_classifier import _REGIME_SUFFIX
        suffix = _REGIME_SUFFIX.get(regime)
        if suffix:
            n_obs   = row.get(f"n_obs_{suffix}", np.nan)
            ret_reg = row.get(f"return_ann_{suffix}", np.nan)
            if (not np.isnan(n_obs) and n_obs >= MIN_OBS_REGIME_SCORING and
                    not np.isnan(ret_reg)):
                if ret_reg >= regime_return_p75:
                    multiplier *= MULT_REGIME_RETURN_BONUS
                    detail["regime_return_bonus"] = MULT_REGIME_RETURN_BONUS
                elif ret_reg <= regime_return_p25:
                    multiplier *= MULT_REGIME_RETURN_MALUS
                    detail["regime_return_malus"] = MULT_REGIME_RETURN_MALUS

    # ── §3f: Bonus/malus por Sharpe histórico en el régimen activo ────────────
    if regime_sharpe_p25 is not None and regime_sharpe_p75 is not None:
        from proyecto3.src.regime_classifier import _REGIME_SUFFIX
        suffix = _REGIME_SUFFIX.get(regime)
        if suffix:
            n_obs      = row.get(f"n_obs_{suffix}", np.nan)
            sharpe_reg = row.get(f"sharpe_{suffix}", np.nan)
            if (not np.isnan(n_obs) and n_obs >= MIN_OBS_REGIME_SCORING and
                    not np.isnan(sharpe_reg)):
                if sharpe_reg >= regime_sharpe_p75:
                    multiplier *= MULT_REGIME_SHARPE_BONUS
                    detail["regime_sharpe_bonus"] = MULT_REGIME_SHARPE_BONUS
                elif sharpe_reg <= regime_sharpe_p25:
                    multiplier *= MULT_REGIME_SHARPE_MALUS
                    detail["regime_sharpe_malus"] = MULT_REGIME_SHARPE_MALUS

    # ── §3f: Sortino por régimen — downside-risk lens ─────────────────────────
    if regime_sortino_p25 is not None and regime_sortino_p75 is not None:
        from proyecto3.src.regime_classifier import _REGIME_SUFFIX
        suffix = _REGIME_SUFFIX.get(regime)
        if suffix:
            n_obs        = row.get(f"n_obs_{suffix}", np.nan)
            sortino_reg  = row.get(f"sortino_{suffix}", np.nan)
            if (not np.isnan(n_obs) and n_obs >= MIN_OBS_REGIME_SCORING and
                    not np.isnan(sortino_reg)):
                if sortino_reg >= regime_sortino_p75:
                    multiplier *= MULT_REGIME_SORTINO_BONUS
                    detail["regime_sortino_bonus"] = MULT_REGIME_SORTINO_BONUS
                elif sortino_reg <= regime_sortino_p25:
                    multiplier *= MULT_REGIME_SORTINO_MALUS
                    detail["regime_sortino_malus"] = MULT_REGIME_SORTINO_MALUS

    # ── §3f: Max-DD por régimen — capital-destruction lens ────────────────────
    if regime_maxdd_p25 is not None and regime_maxdd_p75 is not None:
        from proyecto3.src.regime_classifier import _REGIME_SUFFIX
        suffix = _REGIME_SUFFIX.get(regime)
        if suffix:
            n_obs       = row.get(f"n_obs_{suffix}", np.nan)
            maxdd_reg   = row.get(f"max_dd_{suffix}", np.nan)
            if (not np.isnan(n_obs) and n_obs >= MIN_OBS_REGIME_SCORING and
                    not np.isnan(maxdd_reg)):
                # max_dd is negative: higher (less negative) = less loss = better
                if maxdd_reg >= regime_maxdd_p75:
                    multiplier *= MULT_REGIME_MAXDD_BONUS
                    detail["regime_maxdd_bonus"] = MULT_REGIME_MAXDD_BONUS
                elif maxdd_reg <= regime_maxdd_p25:
                    multiplier *= MULT_REGIME_MAXDD_MALUS
                    detail["regime_maxdd_malus"] = MULT_REGIME_MAXDD_MALUS

    # ── §3f: Crisis Financiera — stress resilience multipliers ────────────────
    if regime == "Crisis_Financiera":
        mdd_crisis = row.get("crisis_stress_score_mdd", np.nan)
        if not np.isnan(mdd_crisis):
            if mdd_crisis >= CRISIS_MDD_SHALLOW:
                multiplier *= MULT_CRISIS_MDD_BONUS
                detail["crisis_mdd_shallow_bonus"] = MULT_CRISIS_MDD_BONUS
            elif mdd_crisis <= CRISIS_MDD_DEEP:
                multiplier *= MULT_CRISIS_MDD_MALUS
                detail["crisis_mdd_deep_malus"] = MULT_CRISIS_MDD_MALUS
        ttr_crisis = row.get("crisis_stress_score_ttr", np.nan)
        if ttr_crisis is not None and not np.isnan(ttr_crisis):
            if ttr_crisis <= CRISIS_TTR_FAST:
                multiplier *= MULT_CRISIS_TTR_BONUS
                detail["crisis_ttr_fast_bonus"] = MULT_CRISIS_TTR_BONUS
            elif ttr_crisis >= CRISIS_TTR_SLOW:
                multiplier *= MULT_CRISIS_TTR_MALUS
                detail["crisis_ttr_slow_malus"] = MULT_CRISIS_TTR_MALUS

    # ── §3f: Slope trend signals (kill-switched — same gate as rolling pctile) ─
    if ROLLING_PCTILE_P3_ENABLED:
        sharpe_slope = row.get("sharpe_slope", np.nan)
        if not np.isnan(sharpe_slope):
            if sharpe_slope >= SLOPE_IMPROVING_THRESHOLD:
                multiplier *= MULT_SLOPE_BONUS
                detail["sharpe_slope_improving_bonus"] = MULT_SLOPE_BONUS
            elif sharpe_slope <= SLOPE_DETERIORATING_THRESHOLD:
                multiplier *= MULT_SLOPE_MALUS
                detail["sharpe_slope_deteriorating_malus"] = MULT_SLOPE_MALUS
        ret_slope = row.get("return_ann_slope", np.nan)
        if not np.isnan(ret_slope):
            if ret_slope >= SLOPE_IMPROVING_THRESHOLD:
                multiplier *= MULT_SLOPE_BONUS
                detail["return_slope_improving_bonus"] = MULT_SLOPE_BONUS
            elif ret_slope <= SLOPE_DETERIORATING_THRESHOLD:
                multiplier *= MULT_SLOPE_MALUS
                detail["return_slope_deteriorating_malus"] = MULT_SLOPE_MALUS

    # ── §3f: Amortiguación por cobertura insuficiente de régimen ─────────────
    # Si un fondo tiene pocos regímenes con historia suficiente (coverage_ratio
    # < REGIME_COVERAGE_MIN), las señales empíricas son poco fiables → reducir
    # el efecto neto del multiplicador hacia 1.0.
    # Fase 1j (P3 optimization plan): reubicado al FINAL de la función.
    # Antes estaba a mitad de cadena (tras el bloque de régimen empírico),
    # lo que dejaba sin amortiguar los multiplicadores de estrés de crisis y
    # de pendiente que se aplicaban después, y en cambio SÍ amortiguaba los
    # multiplicadores estructurales (fx, alpha; los macro se retiraron en FND-0225)
    # que no dependen del historial por régimen y por
    # tanto no deberían depender de regime_coverage_ratio. Ahora amortigua el
    # multiplicador NETO acumulado, tal y como describe el comentario.
    coverage = row.get("regime_coverage_ratio", np.nan)
    if not np.isnan(coverage) and coverage < REGIME_COVERAGE_MIN:
        net = multiplier - 1.0
        multiplier = 1.0 + net * REGIME_COVERAGE_DAMP
        detail["regime_coverage_damp"] = round(coverage, 3)

    return round(multiplier, 4), detail


# ============================================================
# Filtros duros  (v17 — añade Credit_Quality para Defensiva)
# ============================================================

def srri_unknown(value):
    """True where a realised risk class says nothing: NULL / NaN, or below 1 (the 0 that P2 stored for "not computable" until 2026-12-13). A scalar or a Series. Pure."""
    v = pd.to_numeric(value, errors="coerce")
    return ~(v >= 1) if isinstance(v, pd.Series) else not (v is not None and v >= 1)


def check_hard_filters(
    row: pd.Series,
    subportfolio: str,
) -> str | None:
    """
    Verifica los filtros duros.
    Devuelve None si pasa todos, o el motivo de exclusión.

    v17: Credit_Quality='High Yield' excluido de Defensiva.
    FND-0251 (Commit B, FUND_DATA_ELIGIBILITY_ENABLED, OFF por defecto): antes que nada, un fondo con NAV mensual
    mas antiguo que P3_FUND_NAV_MAX_AGE_DAYS o con un residual de auditoria aceptado vigente no es elegible.
    Las columnas ausentes (frames point-in-time) o NaN no excluyen: fail-open, como el resto de filtros salvo el SRRI de Defensiva (NaN excluye, FND-0438).
    FND-0323 D1 (P3_WRONG_DOC_EXCLUSION_ENABLED, OFF por defecto): un fondo con KIID_Status = WRONG_DOC no tiene documento valido y no es
    elegible; es lo primero que se comprueba. El mismo texto de motivo lo usa el backtest PIT (shared/doc_eligibility.py).
    """
    if _shared_config.P3_WRONG_DOC_EXCLUSION_ENABLED:
        doc = row.get("doc_status_reason")
        if isinstance(doc, str) and doc:
            return doc
    if _shared_config.P3_CLASS_ACCESS_ENABLED:                    # FND-0475 S4: the class cannot be bought at DB (shared/class_access.py); an absent column or None never excludes
        access = row.get("class_access_reason")
        if isinstance(access, str) and access:
            return access
    if _shared_config.P3_EXIT_TERMS_ENABLED:                      # FND-0495: the KID's exit terms (shared/exit_terms.py), every sub-portfolio; an absent column or None never excludes
        exit_terms = row.get("exit_terms_reason")
        if isinstance(exit_terms, str) and exit_terms:
            return exit_terms
    if _shared_config.P3_DATA_HOLD_ENABLED:                       # a fund under human review (shared/data_hold.py, FND-0403); an absent column (PIT frames) or None does not exclude
        hold = row.get("data_hold_reason")
        if isinstance(hold, str) and hold:
            return hold
    if _shared_config.DATA_SUSPECT_ENABLED:                       # FND-0394 phase 2: a fund the shared predicate flags and no verified-genuine exemption covers; absent column (PIT without it) or None never excludes
        suspect = row.get("data_suspect_reason")
        if isinstance(suspect, str) and suspect:
            return suspect
    if _shared_config.FUND_DATA_ELIGIBILITY_ENABLED:
        age = row.get("nav_age_days", np.nan)
        limit = _shared_config.P3_FUND_NAV_MAX_AGE_DAYS
        if age is not None and not pd.isna(age) and float(age) > limit:
            return f"nav_stale: last NAV {row.get('nav_last_date')} ({int(age)} d > {limit} d)"
        residual = row.get("residual_reason")
        if isinstance(residual, str) and residual:
            return f"accepted_residual: {residual}"
        gap = row.get("nav_gap_reason")                       # FND-0251 item C: the text carries coverage, span and gap count (auditable)
        if isinstance(gap, str) and gap:
            return gap

    l1_on = row.get("l1_on")
    if l1_on is not None and not pd.isna(l1_on) and bool(l1_on):
        # Package L L1 (PREREG_P3_5A): for the sub-portfolios of RL.L1_SUBS the absolute since-inception drawdown and real-return filters are REPLACED by the peer-relative ones, whose reason
        # `score_funds_from_df` computed per (sub-portfolio, nature) cell from the RAW metrics (return_ann_real is never the L4 net return). Every other filter keeps its place.
        l1_reason = row.get("l1_reason")
        if isinstance(l1_reason, str) and l1_reason:
            return l1_reason
    else:
        dd = row.get("max_dd", np.nan)
        dd_limit = MAX_DRAWDOWN_BY_SUB.get(subportfolio, MAX_DRAWDOWN_LIMIT)
        if not np.isnan(dd) and dd < dd_limit:
            return f"max_drawdown={dd:.2f} < {dd_limit} ({subportfolio})"

        ret = row.get("return_ann_real", np.nan)
        ret_limit = MIN_REAL_RETURN_BY_SUB.get(subportfolio, MIN_REAL_RETURN)
        if not np.isnan(ret) and ret < ret_limit:
            return f"return_ann_real={ret:.3f} < {ret_limit} ({subportfolio})"

    if subportfolio == "Defensiva":
        # FND-0438: an unknown realised risk class is not a low one. NULL (P2 could not compute it: fewer than 13 NAV, or a corrupt volatility) excludes from the sub-portfolio the cap protects.
        # Only an ABSENT column (a frame that does not carry the metric) is not judged.
        if "srri_nav" in row.index:
            srri = row["srri_nav"]
            if srri_unknown(srri):
                return "srri desconocido (no calculable) para Defensiva"
            if srri > MAX_SRRI_DEFENSIVE:
                return f"srri={int(srri)} > {MAX_SRRI_DEFENSIVE} para Defensiva"

        # v17: High Yield incompatible con Defensiva por riesgo crediticio
        cq = row.get("Credit_Quality")
        if cq == "High Yield":
            return "Credit_Quality=High Yield excluido de Defensiva"
        # Credit option (ii), FND-0438 (shared/credit_default_rule.py): a Credit_Quality that rests on a default is treated as High Yield here. The column exists only when
        # P3_CREDIT_DEFAULT_AS_HY was not 'off' at load time; absent or None never excludes.
        if _shared_config.P3_CREDIT_DEFAULT_AS_HY != "off":
            cdr = row.get("credit_default_reason")
            if isinstance(cdr, str) and cdr:
                return cdr

    # -- v24: gate corto diario (aplica a las 3 sub-carteras) ---------------
    # Si liquidity_flag > threshold, los datos diarios no son fiables:
    # el gate se omite y el fondo pasa (fail-open = no false exclusión).
    liq_flag = row.get("short_liquidity_flag__rolling_6m", np.nan)
    daily_trusted = (
        np.isnan(liq_flag) or float(liq_flag) <= SHORT_LIQUIDITY_TRUST_THRESHOLD
    )

    if daily_trusted:
        # -- Drawdown corto (rolling_6m) --
        dd_limit = SHORT_DD_LIMIT_BY_SUB.get(subportfolio)
        if dd_limit is not None:
            short_dd = row.get("short_max_drawdown__rolling_6m", np.nan)
            if not np.isnan(short_dd) and short_dd < dd_limit:
                return (
                    f"short_max_drawdown_6m={short_dd:.2f} < {dd_limit} "
                    f"({subportfolio})"
                )

        # -- Volatilidad corta AC-ajustada (rolling_3m) ---
        vol_limit = SHORT_VOL_LIMIT_BY_SUB.get(subportfolio)
        if vol_limit is not None:
            short_vol = row.get("short_vol_adj__rolling_3m", np.nan)
            if not np.isnan(short_vol) and short_vol > vol_limit:
                return (
                    f"short_vol_adj_3m={short_vol:.2f} > {vol_limit} "
                    f"({subportfolio})"
                )

    return None


# ============================================================
# Deduplicación por familia
# ============================================================

# FND-0436 / Package L Track 1: fee-aware choice among the classes of one family (switch P3_FEE_AWARE_CLASS_ENABLED; the rule and its rationale: shared/config.py).
# These private columns carry a class's recurring charge and one-off fees from `score_funds_from_df` into the deduplication; it removes them right after, so no result ever shows them.
FEE_AWARE_COLUMNS = ("_fee_ongoing", "_fee_entry", "_fee_exit")


def _fee(value) -> "float | None":
    """A usable fee: a finite number >= 0 (a RATIO, 0.05 = 5 %). None for NULL, NaN, negative or unparsable: an unknown fee never wins a tie."""
    try:
        x = float(value)
    except (TypeError, ValueError):
        return None
    return x if np.isfinite(x) and x >= 0 else None


def _fee_aware_pick(group: pd.DataFrame, best_idx, tolerance: float):
    """Index of the class the fee-aware rule would keep in one (family, sub-portfolio) group whose best-score class is `best_idx`: the candidate with the lowest Entry + Exit fees among those that
    are eligible, score_final >= best - tolerance, Ongoing_Charge <= the best's and one-off fees strictly lower than the best's (ties: the higher score, then the earlier row). The best class
    itself when no candidate qualifies, when it is not eligible, or when any of its three fees, or the candidate's, is unknown (the fee columns absent counts as unknown)."""
    if not all(c in group.columns for c in FEE_AWARE_COLUMNS):
        return best_idx

    def fees(idx):
        oc, entry, exit_ = (_fee(group.at[idx, c]) for c in FEE_AWARE_COLUMNS)
        return None if oc is None or entry is None or exit_ is None else (oc, entry + exit_)

    def eligible(idx) -> bool:
        if "eligible" not in group.columns:
            return True
        v = group.at[idx, "eligible"]
        return bool(v) and not pd.isna(v)

    best_fees = fees(best_idx)
    if best_fees is None or not eligible(best_idx):
        return best_idx
    best_score = float(group.at[best_idx, "score_final"])
    candidates = []
    for pos, idx in enumerate(group.index):
        if idx == best_idx or not eligible(idx):
            continue
        cand_fees = fees(idx)
        if cand_fees is None:
            continue
        cand_score = float(group.at[idx, "score_final"])
        if cand_score < best_score - tolerance - 1e-9 or cand_fees[0] > best_fees[0] or not cand_fees[1] < best_fees[1]:
            continue
        candidates.append((cand_fees[1], -cand_score, pos, idx))
    return min(candidates)[3] if candidates else best_idx


def deduplicate_by_family(df: pd.DataFrame, verbose: bool = True, fee_aware: "bool | None" = None, tolerance: "float | None" = None) -> pd.DataFrame:
    """
    Cuando un fondo tiene múltiples clases en el universo de scoring,
    conserva solo la clase con mejor score_final por familia.

    Aplica DESPUÉS de compute_base_scores y ANTES de _persist_scores.

    FND-0436 (Package L Track 1): `fee_aware` (None = the switch P3_FEE_AWARE_CLASS_ENABLED) lets `_fee_aware_pick` choose a class with lower one-off fees among near-equal ones
    (`tolerance` None = P3_FEE_AWARE_CLASS_SCORE_TOLERANCE). With it OFF the representatives are exactly the best-score ones; the would-be switches are still counted (shadow) in
    `result.attrs["fee_aware_shadow"] = {"enabled", "families", "would_switch"}` (families = those with more than one class) and printed when `verbose`.
    """
    if "fund_family_id" not in df.columns or df["fund_family_id"].isna().all():
        df["family_representative"] = True
        return df

    df = df.copy()
    df["family_representative"] = False
    enabled = _shared_config.P3_FEE_AWARE_CLASS_ENABLED if fee_aware is None else bool(fee_aware)
    tol = _shared_config.P3_FEE_AWARE_CLASS_SCORE_TOLERANCE if tolerance is None else float(tolerance)
    n_multi = n_switch = 0

    mask_no_fam = df["fund_family_id"].isna() | (df["fund_family_id"].astype(str) == "")
    df.loc[mask_no_fam, "family_representative"] = True

    fam_groups = df[~mask_no_fam].groupby(
        ["fund_family_id", "subportfolio"],
        group_keys=False,
    )
    for (fam_id, subportfolio), group in fam_groups:
        if len(group) == 1:
            df.loc[group.index, "family_representative"] = True
            continue

        sort_cols = (["score_final", "nav_count"]
                     if "nav_count" in group.columns
                     else ["score_final"])
        best_idx = group.sort_values(sort_cols, ascending=False).index[0]
        pick = _fee_aware_pick(group, best_idx, tol)
        n_multi += 1
        n_switch += int(pick != best_idx)
        df.loc[pick if enabled else best_idx, "family_representative"] = True

    n_total = len(df)
    n_repr  = df["family_representative"].sum()
    n_dedup = n_total - n_repr
    if n_dedup > 0 and verbose:
        print(f"  [Scorer] Deduplicación por familia: "
              f"{n_repr}/{n_total} clases representantes "
              f"({n_dedup} clases secundarias excluidas)")
        if all(c in df.columns for c in FEE_AWARE_COLUMNS):
            print(f"  [Scorer] fee-aware class shadow ({'ON' if enabled else 'OFF'}): {n_switch} of {n_multi} multi-class families "
                  f"{'switched to' if enabled else 'would switch to'} a class with lower one-off fees")

    out = df[df["family_representative"]].drop(columns=["family_representative"])
    out.attrs["fee_aware_shadow"] = {"enabled": enabled, "families": n_multi, "would_switch": n_switch}
    return out


# ============================================================
# Motor principal de scoring
# ============================================================

def compute_regime_percentiles(df: pd.DataFrame, regime: str, verbose: bool = True) -> dict:
    """
    Percentiles p25/p75 del universo para las metricas del regimen activo (bonus/malus empirico).
    Devuelve los kwargs que espera compute_regime_multiplier (todos None si el regimen no tiene
    historia en el universo -> el multiplicador empirico queda en 1.0).

    Extraido de score_funds (FND-0159 d2) para que el scoring en vivo y el point-in-time del
    backtester compartan una sola implementacion (P#11).
    """
    from proyecto3.src.regime_classifier import _REGIME_SUFFIX
    pct = dict(
        regime_return_p25=None, regime_return_p75=None,
        regime_sharpe_p25=None, regime_sharpe_p75=None,
        regime_sortino_p25=None, regime_sortino_p75=None,
        regime_maxdd_p25=None, regime_maxdd_p75=None,
    )
    suffix = _REGIME_SUFFIX.get(regime)
    if not suffix:
        return pct

    ret_col = f"return_ann_{suffix}"
    if ret_col in df.columns and not df[ret_col].isna().all():
        pct["regime_return_p25"] = df[ret_col].quantile(REGIME_PERCENTILE_LOW)
        pct["regime_return_p75"] = df[ret_col].quantile(REGIME_PERCENTILE_HIGH)
    elif verbose:
        print(
            f"[WARN] Régimen '{regime}' no tiene métricas históricas en fund_metrics "
            "(nunca observado en la serie macro disponible). "
            "Scoring aplicado sin multiplicador empírico de régimen — base score vigente."
        )
    sharpe_col = f"sharpe_{suffix}"
    if sharpe_col in df.columns and not df[sharpe_col].isna().all():
        pct["regime_sharpe_p25"] = df[sharpe_col].quantile(REGIME_PERCENTILE_LOW)
        pct["regime_sharpe_p75"] = df[sharpe_col].quantile(REGIME_PERCENTILE_HIGH)
    # §3f: downside-risk lenses — sortino and max_dd per regime
    sortino_col = f"sortino_{suffix}"
    if sortino_col in df.columns and not df[sortino_col].isna().all():
        pct["regime_sortino_p25"] = df[sortino_col].quantile(REGIME_PERCENTILE_LOW)
        pct["regime_sortino_p75"] = df[sortino_col].quantile(REGIME_PERCENTILE_HIGH)
    maxdd_col = f"max_dd_{suffix}"
    if maxdd_col in df.columns and not df[maxdd_col].isna().all():
        pct["regime_maxdd_p25"] = df[maxdd_col].quantile(REGIME_PERCENTILE_LOW)
        pct["regime_maxdd_p75"] = df[maxdd_col].quantile(REGIME_PERCENTILE_HIGH)
    return pct


def baseline_eligible_isins(df: pd.DataFrame) -> list:
    """ISINs eligible in at least one sub-portfolio under the BASELINE hard filters (no lever applied; the frame carries no lever column). It is the pool of lever L3: the equal-weight pool of
    the funds eligible at the date (unique ISIN, before the family deduplication), the same definition in the live build and in the PIT."""
    out = set()
    for sub, natures in SUBPORTFOLIO_MAPPING.items():
        for isin, row in df[df["Fund_Nature"].isin(natures)].iterrows():
            if isin not in out and check_hard_filters(row, sub) is None:
                out.add(isin)
    return sorted(out)


def lever_metric_requests(levers: "RL.LeverConfig") -> list:
    """(metric, horizon, real_flag) triples the live loader must read from P2 for the levers that are ON (pure: no DB; empty with all levers off): L1 the stored 60-month drawdown, L2 the stored
    annualised 3-year nominal return. L4 reads fund_master fees (already part of the frame) and L3 reads NAVs, not metrics. Both are P2 metrics that are already stored (verified 2026-11-21)."""
    out = []
    if levers.l1_q is not None:
        out.append(("max_dd", "rolling_5y", 0))
    if levers.l2_z0 is not None:
        out.append(("return_ann", "rolling_3y", 0))
    return out


def score_funds_from_df(df: pd.DataFrame, regime: str, verbose: bool = True,
                        levers: "RL.LeverConfig | None" = None, recovery_k: "float | None" = None,
                        fee_aware: "bool | None" = None, fee_tolerance: "float | None" = None,
                        macro_legs: "bool | None" = None, macro_families: "tuple | None" = None) -> pd.DataFrame:
    """
    Nucleo PURO del scoring (sin DB, sin persistencia): puntua un frame de metricas ya cargado.

    FND-0479 (PREREG_FND-0479): `macro_legs` = the within-nature macro legs for THIS call (None = MACRO_LEGS_CALIBRATED_ENABLED, OFF; the PIT passes
    the run's CLI choice), `macro_families` = their active families (None = MACRO_LEGS_ACTIVE_FAMILIES). ON: macro_legs.macro_leg_multipliers is
    computed ONCE on the whole frame (one date, before the hard filters and the sub-portfolio split), score_final of an eligible fund is multiplied
    by its macro_mult and the factors that applied go into mult_detail ('macro_<leg>', 'macro_cap'); `multiplier` stays the regime multiplier,
    as for L2. MACRO_LEGS_SHADOW_ENABLED only adds 'macro_mult_shadow' to the detail (the selection is untouched). Both OFF: nothing is computed
    and the result is byte-identical to the scorer before FND-0479 (golden test).

    Package L step F (PREREG_P3_5A): `levers` = the preregistered ranking levers that are on (None = the configuration's switches, all OFF by default; an explicit `LeverConfig()` = none);
    `recovery_k` = the L3 factor when the pool is in the recovery state (the caller computes the state from the pool series). With every lever off the function is exactly what it was.
    P3-7 (PREREG_P3_7, arm B): `fee_aware` / `fee_tolerance` = the fee-aware class choice of `deduplicate_by_family` for THIS call (None = the switch P3_FEE_AWARE_CLASS_ENABLED and its tolerance, as in live);
    the PIT passes them per trial because it keeps one class per family HERE, before the engine sees a candidate.

    df: una fila por fondo (indice isin) con las columnas que devuelve
        load_fund_metrics_for_scoring (metricas + atributos de fund_master). Las columnas ausentes
        o NaN dan multiplicadores neutros / contribucion 0, nunca error.
    Devuelve una fila por (fondo, sub-cartera) con isin, fund_name, fund_nature, fund_family_id,
    subportfolio, score_base, multiplier, score_final, eligible, exclusion_reason, detail
    (ya deduplicado por familia). Vacio si ningun fondo cae en una sub-cartera.

    Lo usan score_funds (en vivo, tras cargar de la DB) y el backtester point-in-time (FND-0159),
    que construye el frame de cada fecha solo con datos observables en ella.
    """
    regime_pct = compute_regime_percentiles(df, regime, verbose=verbose)
    cfg = levers if levers is not None else RL.LeverConfig.from_config()

    legs_on = bool(_shared_config.MACRO_LEGS_CALIBRATED_ENABLED if macro_legs is None else macro_legs)
    shadow_on = bool(_shared_config.MACRO_LEGS_SHADOW_ENABLED)
    macro = ML.macro_leg_multipliers(df, regime, families=macro_families) if (legs_on or shadow_on) else None    # once per call: the frame of ONE date

    results = []

    for nature, sub_list in SUBPORTFOLIO_MAPPING.items():
        mask   = df["Fund_Nature"].isin(sub_list)
        subset = df[mask]

        l2_mult = None
        if cfg.l1_q is not None and nature in RL.L1_SUBS:
            # L1: the peer-relative reasons of this sub-portfolio's cells, handed to check_hard_filters through two columns of the SUBSET only (the result never carries them)
            subset = subset.copy()
            subset["l1_reason"] = RL.l1_peer_reasons(subset, nature, cfg.l1_q, MAX_DRAWDOWN_BY_SUB.get(nature, MAX_DRAWDOWN_LIMIT), MIN_REAL_RETURN_BY_SUB.get(nature, MIN_REAL_RETURN))
            subset["l1_on"] = True
        if cfg.l2_z0 is not None:
            l2_mult = RL.l2_multiplier(subset, nature, cfg.l2_z0)

        sub_scores = compute_base_scores(subset, subportfolio=nature, levers=cfg, recovery_k=recovery_k)

        for isin, row in subset.iterrows():
            score_base = float(sub_scores.get(isin, 0.0))

            excl = check_hard_filters(row, nature)
            grace = row.get("exemption_grace")                  # FND-0394: a str only while an expired exemption is in its one grace build
            grace = grace if isinstance(grace, str) and grace else None

            mult, mult_detail = compute_regime_multiplier(row, regime, **regime_pct)

            score_final = score_base * mult if excl is None else 0.0
            macro_shadow = None
            if macro is not None:                                # FND-0479: only while a macro-leg switch is ON
                mrow = macro.loc[isin]
                if legs_on:
                    if excl is None:
                        score_final = score_final * float(mrow["macro_mult"])
                    mult_detail.update(ML.detail_factors(mrow))
                if shadow_on:
                    macro_shadow = round(float(mrow["macro_mult"]), 4)
            if l2_mult is not None and excl is None:             # L2: the over-extension penalty of Equilibrada (1.0 elsewhere)
                score_final = score_final * float(l2_mult.get(isin, 1.0))

            detail = {
                "score_base":  round(score_base, 4),
                "multiplier":  mult,
                "mult_detail": mult_detail,
                "metrics": {
                    "return_ann_real":   _safe_round(row.get("return_ann_real")),
                    "sharpe":            _safe_round(row.get("sharpe")),
                    "max_dd":      _safe_round(row.get("max_dd")),
                    "alpha_persistence": _safe_round(row.get("alpha_persistence")),
                    "capture_ratio":     _safe_round(row.get("capture_ratio")),
                    "srri":              _safe_int(row.get("srri_nav")),
                },
            }
            if grace:
                detail["exemption_grace"] = grace               # only when set: the persisted detail of every other fund is unchanged
            if macro_shadow is not None:
                detail["macro_mult_shadow"] = macro_shadow      # FND-0479 forward holdout: the would-be multiplier, passive (PREREG section 8)

            result_row = {
                "isin":             isin,
                "fund_name":        row.get("Fund_Name", ""),
                "fund_nature":      row.get("Fund_Nature", ""),
                "fund_family_id":   row.get("fund_family_id"),
                "subportfolio":     nature,
                "score_base":       round(score_base, 4),
                "multiplier":       mult,
                "score_final":      round(score_final, 4),
                "eligible":         excl is None,
                "exclusion_reason": excl,
                "detail":           detail,
                # FND-0436: private, removed right after the family deduplication (the PIT frames carry no one-off fee columns: row.get gives None = unknown)
                FEE_AWARE_COLUMNS[0]: row.get("Ongoing_Charge"),
                FEE_AWARE_COLUMNS[1]: row.get("Entry_Fee_Pct"),
                FEE_AWARE_COLUMNS[2]: row.get("Exit_Fee_Pct"),
            }
            if grace:
                result_row["exemption_grace"] = grace           # a column of the result only when a fund is in grace: with no grace the frame is exactly what it was
            results.append(result_row)

    df_results = pd.DataFrame(results)

    if not df_results.empty:
        df_results = deduplicate_by_family(df_results, verbose=verbose, fee_aware=fee_aware, tolerance=fee_tolerance)
        df_results = df_results.drop(columns=[c for c in FEE_AWARE_COLUMNS if c in df_results.columns])      # FND-0436: never part of the result
    return df_results


def live_recovery_k(conn: "psycopg.Connection", df: pd.DataFrame, levers: "RL.LeverConfig") -> "float | None":
    """L3 in the live build: the state of the equal-weight pool of the baseline-eligible funds from their month-end NAVs (`ranking_levers.pool_state`), and the factor k when it is `recovery`
    (None otherwise). The month is the latest month-end at which at least half of the pool has a NAV. The PIT reads the same pool from the same function at each date. Prints the state."""
    from proyecto3.src.pit_inputs import load_nav_panel            # local import: pit_inputs does not depend on the scorer, but the scorer must stay importable without the PIT stack
    pool = baseline_eligible_isins(df)
    nav_m = RL.month_end_rows(load_nav_panel(conn, pool)) if pool else pd.DataFrame()
    t = RL.latest_complete_month_end(nav_m, pool)
    if t is None:
        print("  [L3] no month-end with enough NAVs: no modulation")
        return None
    state = RL.pool_state(RL.pool_returns_from_nav(nav_m, pool, t))
    print(f"  [L3] pool of {len(pool)} eligible funds, state at {t.date()}: {state}" + (f" -> k = {levers.l3_k}" if state == "recovery" else ""))
    return float(levers.l3_k) if state == "recovery" else None


def score_funds(
    conn: "psycopg.Connection",
    regime_result: RegimeResult,
    score_version: str = "v1",
    dry_run: bool = False,
) -> pd.DataFrame:
    """
    Calcula el score de todos los fondos para el régimen dado.

    Devuelve DataFrame con una fila por (fondo, sub-cartera) con columnas:
        isin, fund_nature, subportfolio, score_base, score_final,
        eligible, exclusion_reason, multiplier

    Si dry_run=False, persiste en fund_scores.

    Adaptador fino sobre DB: carga las metricas actuales y delega el calculo en
    score_funds_from_df (FND-0159 d2).
    """
    regime = regime_result.regime
    print(f"Scoring | Régimen: {regime} | versión: {score_version}")

    df = load_fund_metrics_for_scoring(conn, regime=regime)
    if df.empty:
        print("ERROR: No hay métricas disponibles en fund_metrics.")
        return pd.DataFrame()

    print(f"Fondos con métricas: {len(df)}")

    cfg = RL.LeverConfig.from_config()
    recovery_k = live_recovery_k(conn, df, cfg) if cfg.l3_k is not None else None
    df_results = score_funds_from_df(df, regime, levers=cfg, recovery_k=recovery_k)

    if not dry_run and not df_results.empty:
        _persist_scores(conn, df_results, regime, score_version)

    eligible   = df_results[df_results["eligible"]].shape[0]
    n_families = (df_results["fund_family_id"].nunique()
                  if "fund_family_id" in df_results.columns else "n/a")
    print(f"Fondos scored: {len(df_results)} | "
          f"Elegibles: {eligible} | "
          f"Familias únicas: {n_families}")
    return df_results


# ============================================================
# Helpers
# ============================================================

def _safe_round(val, decimals: int = 4):
    try:
        v = float(val)
        return round(v, decimals) if not np.isnan(v) else None
    except (TypeError, ValueError):
        return None


def _safe_int(val):
    try:
        v = float(val)
        return int(v) if not np.isnan(v) else None
    except (TypeError, ValueError):
        return None


# ============================================================
# Persistencia en fund_scores
# ============================================================

def _persist_scores(
    conn: "psycopg.Connection",
    df: pd.DataFrame,
    regime: str,
    score_version: str,
) -> None:
    """
    Persiste los scores en fund_scores.

    Fase 3a (P3 optimization plan, migracion SQLite 2026-09-19): PK
    extendida a (isin, block, score_version, regime, as_of_date) -- ver
    shared/migrate_schema_v27.py, que replica en SQLite el diseno ya
    validado en db/pg/30_gold.sql. regime y as_of_date se escriben ahora
    como columnas reales (antes solo codificadas en notes); score_base/
    multiplier/exclusion_reason tambien se persisten como columnas propias
    en vez de vivir solo dentro del JSON de score_detail. `notes` se
    mantiene por compatibilidad/comentario libre, pero deja de ser la
    unica fuente de verdad para regime/exclusion_reason.
    """
    today = pd.Timestamp.today().strftime("%Y-%m-%d")
    sql = """
        INSERT INTO fund_scores
            (isin, block, score_version, regime, as_of_date, score_total,
             score_base, multiplier, score_detail, eligible,
             exclusion_reason, calculated_at, notes)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s, %s)
        ON CONFLICT (isin, block, score_version, regime, as_of_date) DO UPDATE SET
            score_total = excluded.score_total, score_base = excluded.score_base,
            multiplier = excluded.multiplier, score_detail = excluded.score_detail,
            eligible = excluded.eligible, exclusion_reason = excluded.exclusion_reason,
            calculated_at = excluded.calculated_at, notes = excluded.notes
    """
    rows = []
    for _, r in df.iterrows():
        rows.append((
            r["isin"],
            r["subportfolio"],
            score_version,
            regime,
            today,
            r["score_final"],
            r["score_base"],
            r["multiplier"],
            json.dumps(r["detail"], ensure_ascii=False),
            1 if r["eligible"] else 0,
            r["exclusion_reason"],
            today,
            _build_score_notes(regime, r["exclusion_reason"], r.get("exemption_grace")),
        ))
    if not rows:
        return   # nunca borrar la ejecucion existente por una entrada vacia

    # FND-0172: una ejecucion de scoring es AUTORITATIVA para su (score_version, regime,
    # as_of_date): el upsert por si solo dejaba las filas de una ejecucion anterior del
    # MISMO dia para fondos que esta ya no puntua (p.ej. 27 filas, 24 elegibles, de 14 fondos
    # cuyas metricas borro FND-0168), y como llevan el as_of_date mas reciente seguian
    # pasando la regla de score_candidates.py. Borrado + insercion en UNA transaccion: si el
    # insert falla, el rollback restaura la ejecucion anterior intacta.
    try:
        conn.execute(
            "DELETE FROM fund_scores WHERE score_version = %s AND regime = %s AND as_of_date = %s",
            (score_version, regime, today),
        )
        executemany(conn, sql, rows)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    print(f"Persistidos {len(rows)} scores en fund_scores.")
