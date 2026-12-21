# shared/config.py
# -*- coding: utf-8 -*-
"""
Configuracion centralizada del sistema de fondos.

Todos los proyectos (P1, P2, P3) importan de aqui la ruta a la base de
datos unificada, los parametros globales y los vocabularios de dominio. (La ruta a la BD SQLite, DB_PATH, se elimino
con su retirada — 2026-09-26, FND-0102; la BD es PostgreSQL, ver shared/db.py.)

Sustituye a proyecto1/src/config.py y proyecto2/src/config.py.

Uso desde cualquier modulo:
    from shared.config import RISK_FREE_RATE_ANN

Cambios v27 (2026-09-27, pivot de real_flag):
  - SCHEMA_VERSION: "v26" → "v27".
  - gold.fund_metric_timeseries: real_flag (smallint, parte de la PK) pivotado a
    value_nominal/value_real/has_real — real_flag deja de existir como columna.
    ref_type/ref_value ELIMINADAS (100% NULL en produccion antes del pivote).
    gold.v_fund_metric_timeseries_long reconstruye la forma larga (real_flag) pre-pivote,
    sin perdida, para todo lector que aun la necesite (Superset, auditoria estadistica).
    Ver db/pg/30_gold.sql, db/pg/40_matviews.sql, scripts/mig/fondos/apply_fmts_pivot.py.
  - gold.fund_metrics NO tocada (data dispersa 59/41, ~24 lectores en P3 — fuera de alcance).

Cambios v23 (2026-07-18, FIX-UNIVERSE-RECON-1):
  - SCHEMA_VERSION: "v22" → "v23".
  - fund_master: In_Current_Universe (INTEGER NOT NULL DEFAULT 1) añadida.
    Soft-delete flag regenerado en cada ciclo por reconcile_universe_membership()
    en fund_writer.py. 1 = en el harvest vigente, 0 = huérfano. No COALESCE-
    protegido (mismo patrón que SRRI_Visual). No clasificación: no entra en
    ATTRIBUTE_CATALOG.

Cambios v22 (2026-07-05, FIX-DQ-1):
  - SCHEMA_VERSION: "v21" → "v22".
  - fund_data_quality_issues (tabla nueva): estado "actual" de issues de
    calidad de datos por fondo, uno por (ISIN, check_code), reconstruida
    en cada ciclo de pipeline.py (DELETE+INSERT por ISIN). Complementa a
    ingestion_log (histórico append-only de todos los eventos de todos
    los ciclos): da una vista consultable de "qué está mal con el fondo
    X ahora mismo" sin tener que filtrar el histórico completo.
  - DATA_QUALITY_SEVERITY: ranking de severidad usado para calcular
    Data_Quality_Flag de forma determinista como el máximo entre el
    nivel base (derivado de SRRI_Quality_Flag) y el de cada issue
    acumulado durante el procesamiento del ISIN -- sustituye a las
    mutaciones secuenciales dispersas ("solo si Data_Quality_Flag=='OK'",
    "solo si != 'WARN'", o sin guard alguno) que existían en pipeline.py
    antes de este fix, y que en al menos un caso (INTER_NTC_CONTRADICTION)
    llegaban a suprimir el propio registro en ingestion_log cuando un
    chequeo anterior ya había tocado el flag.

Cambios v21 (2026-07-05, BL-44-FX):
  - SCHEMA_VERSION: "v20" → "v21".
  - fund_master: Asset_Currency (TEXT) añadida -- divisa de los activos/
    estrategia del fondo (vs. Fund_Currency = divisa de la clase de
    participación), inferida del nombre del fondo vía classify_utils.
    detect_asset_currency_from_name(). No es un revival de Portfolio_Currency
    (eliminada en v20, 98.7% NULL vía extracción de texto KIID demasiado
    literal) -- nombre y fuente de datos distintos; Portfolio_Currency
    permanece en V20_DELETED_ATTRIBUTES.
  - ATTRIBUTE_CASING: Asset_Currency añadida como "CODE" (mismo tratamiento
    que Fund_Currency).

Cambios v19.2 (BL-COST Sprint 2 S2-D):
  - PRIIPS_COST_EXTRACTION_ENABLED: False → True.
    Activado tras smoke test y despliegue de S2-C (pipeline.py v37,
    fund_writer.py v25, ucits_cost_extractor.py nuevo).

Cambios v19.1:
  - COST_CROSS_VALIDATION_TOLERANCE_PCT corregido: 0.05 → 0.0005 (5bp reales).
    0.05 eran 500bp (5%), no 5bp. Fix detectado en sesión BL-COST Sprint 2 S2-A.
  - COST_SCHEDULE_SOURCE_VALUES ampliado: añadidos 'PRIIPS_COMPOSITION' y 'PRIIPS_TEXT'.
  - Kill-switch PRIIPS_COST_EXTRACTION_ENABLED activado como constante real (False).

Cambios v19:
  - SCHEMA_VERSION: "v18" → "v19".
  - Constantes BL-COST-2: KID_FORMAT_VALUES, COST_EXTRACTION_QUALITY_VALUES,
    COST_SCHEDULE_SOURCE_VALUES, PRIIPS_INVESTMENT_BASE,
    COST_CROSS_VALIDATION_TOLERANCE_PCT.

Cambios v18:
  - SCHEMA_VERSION: "v17" → "v18".
  - DLA2 kill-switch añadido en io.py (referenciado aquí para documentación):
    DLA_TABLE_SERIALIZATION_ENABLED controla la extracción de tablas Cat.1+2.

Cambios v17:
  - SCHEMA_VERSION: constante canónica de versión de schema.
  - LOG_DIR.mkdir() eliminado del nivel de módulo (efecto secundario
    en import). Usar get_log_dir() cuando se necesite el directorio.
  - DOMAIN_VALUES: vocabularios canónicos de atributos con lista cerrada.
    Fuente única de verdad para validaciones en P1/P2/P3.
  - Añadidos vocabularios: Investment_Focus, Credit_Quality, Fee_Known_Flag,
    Profile (con Agresivo), Theme (con Core/General).
"""

from pathlib import Path

# ============================================================
# Raíz del proyecto global
# ============================================================
# Este fichero vive en:  <raiz>/shared/config.py
_ROOT = Path(__file__).resolve().parent.parent   # c:/desarrollo/fondos


# ============================================================
# Fichero .env (interruptor central del backend de BD)
# ============================================================
def load_env_file(path, environ=None) -> dict:
    """
    Carga KEY=VALUE de `path` en `environ` (por defecto os.environ) SIN pisar variables ya
    definidas: el entorno real siempre gana. Devuelve las claves que ha establecido.

    Por qué existe (Postgres migration, FND-0068, 2026-09-23): .env.example llevaba tiempo diciendo
    "copia a .env", pero NINGÚN código lo leía, y ningún lanzador .bat fija FONDOS_DB_BACKEND /
    FONDOS_PG_DSN. Sin un punto central, cada paso de cada lanzador habría tenido que recibir el
    backend por separado — y un solo paso olvidado sigue escribiendo en SQLite (ya retirada) con
    código de salida 0 mientras el resto escribe en Postgres. Con esto, un único .env (fuera de git)
    decide el backend de TODOS los entry points Python, incluidos los pasos lanzados desde .bat.

    Formato deliberadamente mínimo: líneas KEY=VALUE, `#` al inicio = comentario, comillas simples o
    dobles opcionales alrededor del valor. Sin comentarios en línea, sin `export`, sin expansión.
    Un fichero ausente o ilegible no es un error (comportamiento actual intacto).
    """
    import os
    environ = os.environ if environ is None else environ
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        return {}
    loaded = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key, val = key.strip(), val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
            val = val[1:-1]
        if key and key not in environ:
            environ[key] = val
            loaded[key] = val
    return loaded


def _autoload_env_file() -> None:
    import os
    import sys
    # Nunca bajo pytest: un .env de desarrollador con FONDOS_DB_BACKEND=postgres redirigiría en
    # silencio cualquier test que llame a get_connection() sin backend explícito.
    if "pytest" in sys.modules:
        return
    load_env_file(os.environ.get("FONDOS_ENV_FILE") or (_ROOT / ".env"))
    # Owner tools (and only they, only at a real console) receive their owner-only strings from the vault, in this process only: shared/owner_vault.py. Never from .env.
    try:
        from shared import owner_vault
        owner_vault.inject_for_current_tool()
    except Exception:                                  # noqa: BLE001 -- the vault must never break a tool that does not need it
        pass


_autoload_env_file()

# ============================================================
# Versión canónica del schema de BD
# ============================================================
SCHEMA_VERSION: str = "v27"

# ============================================================
# v23 (FIX-UNIVERSE-RECON-1, 2026-07-18): In_Current_Universe (fund_master)
# ============================================================
# Soft-delete universe-membership flag (INTEGER NOT NULL DEFAULT 1).
# 1 = fondo pertenece al harvest vigente (db_document_catalogue MAX),
# 0 = huérfano preservado en fund_master por la política append-only.
# No es COALESCE-protegido: regenerado completamente cada ciclo por
# reconcile_universe_membership() (fund_writer.py). No entra en
# ATTRIBUTE_CATALOG ni en characterize_fund() (no es atributo de
# clasificación — es provenance de pipeline).

# ============================================================
# v22 (FIX-DQ-1): severidad de Data_Quality_Flag / fund_data_quality_issues
# ============================================================
# Ranking usado para calcular Data_Quality_Flag como el máximo de severidad
# entre el nivel base (derivado de SRRI_Quality_Flag) y el de cada issue
# acumulado durante el procesamiento de un ISIN (ver _finalize_data_quality_
# issues en proyecto1/core/pipeline.py). Mayor valor = más severo.
# WARN y MISSING comparten nivel: ambos representan un problema real y
# accionable (una discrepancia sin resolver o un dato base ausente),
# mientras que INFERRED es deliberadamente más leve -- indica un valor
# presente pero de menor confianza (inferido, no observado directamente).
DATA_QUALITY_SEVERITY: dict = {
    "OK": 0,
    "INFERRED": 1,
    "WARN": 2,
    "MISSING": 2,
}

# ============================================================
# v19 (BL-COST-2): constantes de coste PRIIPs/KID-aware
# ============================================================

# Valores categóricos permitidos (Principio #8 — Decisión 5)
KID_FORMAT_VALUES: tuple = ('UCITS_KIID', 'PRIIPS_KID', 'UNKNOWN')

COST_EXTRACTION_QUALITY_VALUES: tuple = (
    'HIGH', 'MEDIUM_CROSS', 'MEDIUM_EUR', 'MEDIUM_PCT', 'LOW', 'NONE'
)

COST_SCHEDULE_SOURCE_VALUES: tuple = (
    'PRIIPS_COSTS_OVER_TIME', 'PRIIPS_COMPOSITION', 'PRIIPS_TEXT',
    'UCITS_DERIVED', 'MANUAL'
)

# Inversión base estándar para tablas de coste PRIIPs (10.000 EUR/USD).
# Usado por priips_cost_extractor.py (Sprint 2) para convertir
# valores EUR absolutos a porcentajes.
PRIIPS_INVESTMENT_BASE: float = 10000.0

# Tolerancia para cross-validation %↔EUR en priips_cost_extractor.
# Si |implied_pct - declared_pct| <= este valor → quality = 'HIGH'.
COST_CROSS_VALIDATION_TOLERANCE_PCT: float = 0.0005  # 5 basis points (0.05%)

# Kill-switch BL-COST-4c (Sprint 2). Activado en v19.2 tras smoke test S2-D.
PRIIPS_COST_EXTRACTION_ENABLED: bool = True

# Kill-switch v24: pesos de scoring sobre métricas de horizonte corto (d1).
# False = solo se aplica el gate duro (check_hard_filters); el score base
# no recibe aún señales cortas. Activar SOLO después de backtest walk-forward.
SHORT_HORIZON_SCORING_ENABLED: bool = False

# Kill-switch v26: motor de indicadores rolling + WARN/ALARM.
# False = la pipeline P2 salta los módulos rolling_stats y alarm_engine;
#         fund_metric_timeseries y fund_metric_alerts no se escriben.
# True  = activa el cálculo completo. Activar SOLO después de backfill
#         inicial y validación de las señales percentil vs P3 scoring.
ROLLING_STATS_ENABLED: bool = True

# Kill-switch P2-10: habilita el uso de señales rolling-percentil (pctile_cat)
# en la Capa 3 del scoring P3. Activar SOLO tras validar correlación predictiva
# con retorno futuro en el régimen activo (backtest walk-forward pendiente).
ROLLING_PCTILE_P3_ENABLED: bool = False
# FND-0199: horizon under which P2 stores the category percentiles (vol_ann / max_dd / return_ann _pctile_cat) that the
# scorer reads when ROLLING_PCTILE_P3_ENABLED. P2 writes them per rolling window (rolling_1y .. rolling_10y), never at
# since_inception, so the old read returned nothing. rolling_3y matches the slope signals read next to them.
ROLLING_PCTILE_HORIZON: str = "rolling_3y"

# FND-0479 (owner ruling 2026-12-05; spec doc/decisiones/PREREG_FND-0479.md): the Layer-3 macro multipliers, re-added with cut-offs computed at each scoring
# date strictly WITHIN each Fund_Nature (proyecto3/src/macro_legs.py, one implementation for the live scorer and the PIT). The retired static thresholds
# (2026-10-04) were 7-118x off the scale of the stored betas (monthly log returns against factors in percent units) and never fired. Not the data-freshness
# "macro legs" of P3_MACRO_LEG_CHECK_ENABLED. MACRO_LEGS_CALIBRATED_ENABLED is the master switch that moves the score; only the families in
# MACRO_LEGS_ACTIVE_FAMILIES act (crisis = HY + VIX legs, inflation = oil + rate legs); a family left out gives 1.0. MACRO_LEGS_SHADOW_ENABLED only records the
# would-be multiplier in fund_scores.score_detail (passive monitoring; never reads the R6 forward-shadow fields). Both ship OFF: the flips are owner orders
# after the PIT gate (PASS per family). Rollback = False. The parameters live here, NOT in proyecto3/config/scorer_params.yaml (sha256 frozen for FND-0299).
# VERDICT 2026-12-06 (owner, Option A; doc/decisiones/RESULT_FND-0479_TRANSMISSION.md): the gate FAILED both families and the transmission study found no
# channel at the mandate floor, so FND-0479 is REJECTED and every MACRO_LEGS_* switch stays OFF PERMANENTLY. Turning one on needs a NEW pre-registration
# and new out-of-sample evidence (FND-0299 holdout), never a flip. The only macro channel in production is the regime allocation (REGIME_WEIGHTS).
MACRO_LEGS_CALIBRATED_ENABLED: bool = False
MACRO_LEGS_SHADOW_ENABLED: bool = False
MACRO_LEGS_ACTIVE_FAMILIES: tuple = ("crisis", "inflation")
MACRO_LEGS_MIN_FAMILIES: int = 20                  # non-null signals, counted as fund families, per (date, Fund_Nature); below it the leg is 1.0 for that nature
MACRO_LEGS_PRODUCT_CAP: tuple = (0.70, 1.25)       # bounds of the product of the macro legs of one fund
# One row per leg: family, signal, tail ("low" = at or below the quantile, "high" = at or above), quantile, multiplier, regimes where it acts, natures where it is neutral.
# beta_vix_resid = beta_vix minus its within-pool linear fit on vol_ann (the base score already sees volatility). HY sign from the regressor convention only:
# spread_hy is the ICE BofA HY OAS LEVEL in percent (+ = wider), so a low beta loses in wide-spread months. Mixtos VIX neutral until FND-0442 (default
# Geography doubles its low tail).
MACRO_LEGS: dict = {
    "hy_malus":   {"family": "crisis",    "signal": "beta_spread_hy", "tail": "low",  "q": 0.20, "mult": 0.80,
                   "regimes": ("Crisis_Financiera",), "neutral_natures": ()},
    "hy_bonus":   {"family": "crisis",    "signal": "beta_spread_hy", "tail": "high", "q": 0.80, "mult": 1.15,
                   "regimes": ("Crisis_Financiera",), "neutral_natures": ()},
    "vix_malus":  {"family": "crisis",    "signal": "beta_vix_resid", "tail": "low",  "q": 0.20, "mult": 0.80,
                   "regimes": ("Crisis_Financiera",), "neutral_natures": ("Mixtos",)},
    "oil_bonus":  {"family": "inflation", "signal": "beta_oil",       "tail": "high", "q": 0.80, "mult": 1.15,
                   "regimes": ("Shock_Energetico", "Estanflacion", "Recalentamiento"), "neutral_natures": ()},
    "rate_malus": {"family": "inflation", "signal": "beta_rate_eu",   "tail": "low",  "q": 0.20, "mult": 0.85,
                   "regimes": ("Recalentamiento_Tardio", "Shock_Energetico", "Estanflacion"), "neutral_natures": ()},
}

# Kill-switch P3 optimization plan Phase 2c (2026-09-18): activa la carga
# automática de la cartera del escenario anterior en PortfolioBuilder.build()
# cuando no se pasa previous_portfolio explícitamente, habilitando el bonus
# de histéresis (HYSTERESIS_BAND) sobre los titulares. Antes de este
# kill-switch, previous_portfolio quedaba en None SIEMPRE porque ningún
# caller del repo lo pasaba -- el código de histéresis era correcto pero
# nunca se ejecutaba en producción. Default False: comportamiento actual
# sin cambios hasta activarlo.
PORTFOLIO_HYSTERESIS_ENABLED: bool = False
# FND-0158 (2026-10-04, owner decision): incumbent score bonus used when PORTFOLIO_HYSTERESIS_ENABLED. 10% = best blind
# (2017+) net Sharpe in 3 of 4 full-universe PIT attribution runs, inside the owner's 10-20% range; 20% only lowers turnover
# further without a better Sharpe (out/reports/pit_backtest/20261004_*). Single source: portfolio_builder.HYSTERESIS_BAND
# reads it. Enabling the switch waits for the P2 recompute (portfolios on one CALC_VERSION) and the first uniform P3 build.
PORTFOLIO_HYSTERESIS_BAND: float = 0.10
# FND-0158 (owner ruling 2026-11-15, doc/decisiones/DESIGN_FND-0158_hysteresis_shadow.md): after a real P3 build persisted its DRAFT, run the same selection a second time IN MEMORY with
# incumbents (band above; one-step from PRODUCTION and a chain from the previous ON portfolio) and append ONE `P3_HYSTERESIS_SHADOW` row to ingestion_log. It never changes the DRAFT or the build's
# return code and never reads PORTFOLIO_HYSTERESIS_ENABLED (which stays OFF until the owner rules on the evidence). Ships ON: it only appends a log row and cannot refuse anything. Rollback = False.
P3_HYSTERESIS_SHADOW_ENABLED: bool = True
# P3-7 (owner decision 2026-11-22, doc/decisiones/PREREG_P3_7.md): the forward shadow of the AC arm = band (PORTFOLIO_HYSTERESIS_BAND) + one-off fee penalty at H years. After a real build persisted its DRAFT, the
# scores are recomputed IN MEMORY with the L4 penalty (never persisted), the same selection runs with incumbents (one-step from PRODUCTION, a chain from the previous AC row) and ONE `P3_FEE_PENALTY_SHADOW`
# row is appended to ingestion_log. It never changes the DRAFT or the build's return code, never reads P3_L4_FEE_PENALTY_ENABLED / PORTFOLIO_HYSTERESIS_ENABLED (both stay OFF until the owner rules on the
# evidence). H is the preregistered 0.58 years (7 months), deliberately not P3_L4_H_YEARS (the OFF live lever). Ships ON like the hysteresis shadow: it only appends a log row. Rollback = False.
P3_FEE_PENALTY_SHADOW_ENABLED: bool = True
P3_FEE_PENALTY_SHADOW_H_YEARS: float = 0.58
# FND-0445 (doc/backlog/PKG_M_ac_adoption.md section 2): the BASELINE shadow. After a real build persisted its DRAFT, arm L (the live scorer with L4 off, the builder with no incumbents) is built IN MEMORY
# and ONE `P3_BASELINE_SHADOW` row is appended to ingestion_log, so R24, R36 and the revert trigger keep a baseline once AC is live. While the live arm is still L the arm must equal the DRAFT (identity
# check; a mismatch adds a P3_BASELINE_SHADOW_ERROR row). ON since 2026-11-27 (owner order) for the identity check before adoption. It never changes the DRAFT or the build's return code. Rollback = False.
P3_BASELINE_SHADOW_ENABLED: bool = True
# Owner order 2026-11-27 (pre-registration integrity, PREREG_P3_7 section 13 / Amendment 5 of PREREG_FND-0193): the build output of BOTH forward shadows shows only month and row
# counts. Turnover, cost and selection-difference values are not displayed before the first review. The stored rows are unchanged. Switch ON at the first review (about 2027-05).
P3_SHADOW_COMPARISON_DISPLAY_ENABLED: bool = False
# FND-0436 / Package L Track 1 (plan rev. 3.1, owner decision 2026-11-21): fee-aware choice among the classes of ONE family. `fund_scorer.deduplicate_by_family` keeps the class with the best
# `score_final`; that score already carries the recurring charge (the NAV is net of it) but ignores the one-off entry and exit fees. With the switch ON, within a (family, sub-portfolio) the class
# with the lowest Entry_Fee_Pct + Exit_Fee_Pct replaces the best one only if: both are eligible, its score_final is at least the best's minus the tolerance below, its Ongoing_Charge is not above the
# best's, and its one-off fees are strictly lower. An unknown fee (NULL / NaN / negative) in either class keeps the best one. Same portfolio, so no predictive claim and no R9 lock. Ships OFF (R2): with it
# OFF the output is exactly what it was and only a counter is printed (`[Scorer] fee-aware class shadow`). The 0.02 tolerance is the reviewer's value (provenance table of PREREG_P3_5A_DRAFT).
# ON since 2026-12-13 by the owner's order for the January 2027 build (R6 January-June 2027; baseline in doc/decisiones/D5_STOP_REDESIGN.md section 6). Rollback = False.
P3_FEE_AWARE_CLASS_ENABLED: bool = True
P3_FEE_AWARE_CLASS_SCORE_TOLERANCE: float = 0.02
# FND-0441 (Step 2, 2026-11-25): P1 reads the MANDATE SENTENCE of the KIID objective section when the KIID geography extractor and the fund name report nothing
# (classify_utils.detect_geography_from_mandate). ON since 2026-11-26 by owner order, after the sealed holdout (56 of 56 written values right, doc/audit/GEO_GROUND_TRUTH_FND-0441.md). Rollback = False
# (values already written stay: the Geography upsert is COALESCE).
GEO_MANDATE_FALLBACK_ENABLED: bool = True
# FND-0442 Q2a (doc/decisiones/PREREG_FND-0442.md section 6): the benchmark entries of the KIID Global list (classify_utils.GEO_KIID_BENCHMARK_SIGNALS) no longer
# return Global, and the KIID extractor returns None instead of falling through (a benchmark is not a mandate); the name / mandate / index signals then decide.
# Owner amendment (PREREG section 10, log 3617): with the switch ON the generic worldwide phrases classify_utils.GEO_KIID_MANDATE_WORLDWIDE_SIGNALS join the Global list,
# each only inside an investment-mandate sentence.
# Ships OFF until its sealed holdout passes (PREREG section 7) and the owner orders it. Rollback = False (values already written stay: COALESCE).
GEO_KIID_BENCHMARK_GUARD_ENABLED: bool = False
# FND-0442 Q2b (doc/decisiones/PREREG_FND-0442.md section 6): the DB factsheet geographic breakdown as the LOWEST Geography tier (classify_utils.
# resolve_geography_factsheet, measures in shared/geo_breakdown.py): only where the result would otherwise be the no-evidence `default`, never Monetario /
# Alternativo. A label needs GEO_FACTSHEET_MIN_EDITIONS consecutive usable editions that agree (fewer = shadow evidence, nothing written) and a mapped share
# of at least GEO_FACTSHEET_MIN_MAPPED_SHARE; a top region at or above T_region (its nature group) gives that region when it is writable, else no label;
# an emerging share at or above T_em gives Global + Emerging; otherwise Global. A stored factsheet value without a usable edition is retained with DQ WARN
# GEO_FACTSHEET_RETAINED (_STALE past GEO_FACTSHEET_RETAINED_STALE_MONTHS). Thresholds are None until calibrated on the labelled sets (zero false positives,
# +3 pp; after the owner's inter-rater check): a group without both thresholds keeps the primary pair. Ships OFF; writing needs the owner's
# Geography_Source CHECK DDL ('factsheet') and his order. Rollback = False (values already written stay: COALESCE).
GEO_FACTSHEET_TIER_ENABLED: bool = False
GEO_FACTSHEET_T_REGION_BY_GROUP: dict = {"equity": None, "mixed": None, "bonds": None}
GEO_FACTSHEET_T_EM_BY_GROUP: dict = {"equity": None, "mixed": None, "bonds": None}
GEO_FACTSHEET_BAND: float = 0.05                    # hysteresis: a stored factsheet region / Emerging stays while its share >= threshold - band
GEO_FACTSHEET_MIN_MAPPED_SHARE: float = 0.70        # PREREG section 6: no label at all, Global included, below this mapped share
GEO_FACTSHEET_DOMICILE_MAX_SHARE: float = 0.50      # Ireland + Luxembourg at or above this share = fund domiciles, not exposure: unusable
GEO_FACTSHEET_MAX_AGE_DAYS: int = 120               # an edition older than this is unusable (the draw-time usability of holdout B)
GEO_FACTSHEET_SUM_MAX_PCT: float = 100.01           # a total printed weight above this is unusable
GEO_FACTSHEET_RETAINED_STALE_MONTHS: int = 12
GEO_FACTSHEET_WRITABLE_REGIONS: tuple = ("Europe", "North America", "Japan")   # the regions the labelled sets can calibrate; any other dominant region: no label
GEO_FACTSHEET_MIN_EDITIONS: int = 2
# FND-0436 / Package L step F (doc/decisiones/PREREG_P3_5A.md, signed off 2026-11-21): the four ranking-layer levers of `proyecto3/src/ranking_levers.py`, one function for the live build and the PIT (R3).
# Each ships OFF (R2): with all four OFF the scorer and every PIT cache key are exactly what they were. The values below are the FIRST (less intrusive) preregistered value of each lever; the 11 preregistered
# trials run with explicit `LeverConfig`s and do not read them. Adoption is the owner's order after the forward shadow (R7); turning a switch ON live also needs the P2 metrics the lever reads
# (L1: max_dd at rolling_5y, L2: return_ann at rolling_3y, both already stored; L4: Entry_Fee_Pct / Exit_Fee_Pct of fund_master).
# L1 peer-relative hard filters (Equilibrada, Dinamica): exclude the worst share P3_L1_PEER_CUT of each nature cell on the rolling 60-month drawdown or the since-inception real return (values 0.20, 0.35).
P3_L1_PEER_FILTER_ENABLED: bool = False
P3_L1_PEER_CUT: float = 0.20
# L2 overextension (Equilibrada): the final score x0.80 when the robust z of the trailing 3-year nominal return in its cell exceeds P3_L2_Z0 (values 2.0, 1.5).
P3_L2_OVEREXTENSION_ENABLED: bool = False
P3_L2_Z0: float = 2.0
# L3 recovery modulation: in a recovery state of the eligible pool the nature bonus and the max_dd weight are scaled by P3_L3_RECOVERY_K (values 0.5, 0).
P3_L3_RECOVERY_MODULATION_ENABLED: bool = False
P3_L3_RECOVERY_K: float = 0.5
# L4 one-off fee penalty: return_ann_real - (entry + exit) / P3_L4_H_YEARS before the within-nature normalisation (values 3.0, 2.0 years).
P3_L4_FEE_PENALTY_ENABLED: bool = False
P3_L4_H_YEARS: float = 3.0
# L5 nature-bonus scale (PREREG_P3_9, doc/decisiones/PREREG_P3_9_LAYER3.md): every NATURE_PROFILE_BONUS entry b becomes 1 + (b - 1) * P3_L5_NATURE_K in all sub-portfolios (values 0.5, 0). Ships OFF; adoption is the owner's order.
P3_L5_NATURE_SCALE_ENABLED: bool = False
P3_L5_NATURE_K: float = 0.5
# L6 Equilibrada chasing control (PREREG_P3_9): the weights of return_ann_real and alpha_persistence in Equilibrada are multiplied by P3_L6_CHASE_F, the others rescaled to the same total (values 0.5, 0). Ships OFF.
P3_L6_CHASE_CONTROL_ENABLED: bool = False
P3_L6_CHASE_F: float = 0.5
# FND-0430 / P3-1.6 (Package L): the live `selection_health` block of p3_build_portfolio.py: after the build it prints ONE compact block (eligible set and its change against the latest
# persisted run before today, top-10 turnover, concentration of the CONSTRUCTED portfolio, share of score weight on a missing metric, counts of funds under a data hold / suspicion flag) and
# flags the monitors above their limit. REPORT-ONLY and fail-soft: it never changes the DRAFT, the return code or a gate, and an error prints one AVISO line. Ships ON because it can
# refuse nothing. Rollback = False. Limits below: the 95 % empirical quantile of each monitor over the point-in-time history of the sealed evidence run.
P3_SELECTION_HEALTH_ENABLED: bool = True
P3_SELECTION_HEALTH_LIMITS_PROVENANCE: str = ("p95 of each monitor per sub-portfolio over 262 monthly dates, run out/reports/pit_backtest/20261119_202509, calibration "
                                              "out/reports/p3_selection_health/20261119_210053 (generated 2026-11-19, top set = best 10 eligible)")
# (sub-portfolio, monitor) -> limit. Left out because they cannot fire (their p95 equals the largest value ever seen): top_nature_max of every sub-portfolio (the RAW top list is one nature by
# design) and top_manager_max of Equilibrada. Known weak spot: a partial run (E-7) must drop about a third of the eligible set to stand out against these limits.
P3_SELECTION_HEALTH_LIMITS: dict = {
    ("Defensiva", "eligible_change"): 0.179, ("Dinamica", "eligible_change"): 0.341, ("Equilibrada", "eligible_change"): 0.297,
    ("Defensiva", "top_turnover"): 0.30, ("Dinamica", "top_turnover"): 0.40, ("Equilibrada", "top_turnover"): 0.40,
    ("Defensiva", "top_manager_max"): 3.0, ("Dinamica", "top_manager_max"): 3.0,
}
# FND-0193 SIMPLIFY (verdict of record 2026-10-19, doc/decisiones/SIMPLIFY_RUNBOOK_FND-0193.md): weights inside a sub-portfolio are EQUAL among
# the selected funds; score-proportional weighting did not earn its place out of sample (Sharpe -0.023 without it, 90% CI -0.005..+0.053, max DD
# not worse). The score still ranks and selects (hysteresis included). ONE source for the live builder (portfolio_builder.WEIGHT_METHOD) and the
# engine default (portfolio_engine.PortfolioConstraints.weight_method), so the Backtester and the PIT build what production builds
# (test_backtest_parity). The FND-0193 study names its pre-registered model's method explicitly (pit_value.MODEL_WEIGHT_METHOD =
# "score_proportional"), so the saved runs keep reproducing. Rollback: "score_proportional".
PORTFOLIO_WEIGHT_METHOD: str = "equal"

# Kill-switch P3 optimization plan Phase 2d (2026-09-18): activa el filtro
# de coste de rotación en PortfolioBuilder.build() -- revierte al titular
# las rotaciones cuya mejora de score no supera el coste estimado (spread +
# comisiones) más el margen mínimo. Antes de este kill-switch,
# should_rotate/rotation_plan solo los invocaba scripts/test/test_portfolio.py;
# build()/_persist() nunca los consultaban, así que las carteras persistidas
# no reflejaban ningún chequeo de coste de rotación. Default False.
ROTATION_COST_GATE_ENABLED: bool = False

# ============================================================
# Phase 1 — Benchmark asset-class derivation engine (BL-BENCH-DECOMP)
# ============================================================
# Kill-switch de la descomposición de benchmarks compuestos + fallback de
# cobertura en core.benchmark_normalizer.normalize_benchmark (dark-launch).
#   - Default False: normalize_benchmark conserva el comportamiento legacy
#     (primer match startswith gana; asset_class NULL si no hay alias).
#   - True: detecta benchmarks multi-activo (Equity+Fixed Income) → 'Mixed',
#     y asigna asset_class por familia de tokens cuando el alias falta (SG5).
# Resuelve SG1-compuesto (~36) + SG5-recuperable (~14). NO toca benchmarks de
# tipo cash/hurdle (SG3, Phase 2) ni el mislabel a nivel Fund_Nature
# (SG1-pure equity sobre fondo allocation, Phase 3 / INTER-18).
BENCHMARK_DECOMP_ENABLED: bool = False

# ============================================================
# Phase 2 — Benchmark role axis (hurdle vs asset proxy) (BL-BENCH-ROLE)
# ============================================================
# Kill-switch del eje benchmark_role en fund_benchmarks (dark-launch).
#   - Default False: el writer escribe benchmark_role='asset_proxy' (neutro);
#     la columna existe tras la migración pero la feature está inactiva.
#   - True: benchmark_role()=hurdle_rate para benchmarks de tipo cash/overnight
#     (SOFR, €STR, SONIA, TONA, SARON, EURIBOR, overnight, 1-month, eurodeposit)
#     sin componente invertible. Un benchmark hurdle_rate NO debe usarse como
#     proxy de clase de activo (excluir del alineamiento QA; Phase 3/INTER-18
#     lo salta al corroborar Fund_Nature).
# Resuelve SG3 (~67) + SG2 (~6) etiquetando hurdles en lugar de forzar Rate/FI.
BENCHMARK_ROLE_ENABLED: bool = True

# ============================================================
# Phase 3 — INTER-18 Benchmark-Composition ↔ Fund_Nature (BL-BENCH-NATURE)
# ============================================================
# Kill-switch del pase de reconciliación corroborativa contra Morningstar
# (dark-launch). WARNING-ONLY: nunca corrige Fund_Nature.
#   - Default False: el driver no escribe warnings en ingestion_log.
#   - True: scripts/diag/inter18_reconciliation.py compara asset_class
#     Morningstar (asset_proxy, no hurdle) vs Fund_Nature y registra los
#     desajustes (paso 'INTER-18') para revisión manual.
INTER18_RECONCILIATION_ENABLED: bool = False

# ============================================================
# v20 (INTEGRATED_SPEC_v20_v2 — Job B: arbitración de coste DLA2)
# ============================================================

# Kill-switch de la arbitración dual bands-X / ruled (dark-launch).
# Default False: el hook de pipeline no se ejecuta y no se escriben veredictos.
# Se pone a True solo para el backfill corpus-wide (FORCE_REFRESH + local).
DLA2_ARBITRATION_ENABLED: bool = True

# Enum canónico de veredicto de arbitración por componente (6 estados).
# Severidad (peor → mejor) para la vista overall worst-of:
#   CONFLICT > BOTH_FAIL > OCR_RECOVERED > ONLY_BANDS_X > ONLY_RULED > AGREE
# NULL (no almacenado aquí) = nunca arbitrado (CACHED/sin PDF local/flag off).
COST_ARBITRATION_VALUES: tuple = (
    'AGREE', 'OCR_RECOVERED', 'BOTH_FAIL',
    'ONLY_BANDS_X', 'ONLY_RULED', 'CONFLICT',
)

# Tolerancias híbridas para comparar valores de coste (puntos %).
# Fuente única de verdad (R-1): usadas por classify_utils.cost_values_agree
# tanto en la arbitración dual como en la cross-validation %↔EUR.
# Sustituyen al _TOL=0.011 fijo del prototipo. math.isclose(rel_tol, abs_tol).
# Semilla; ajustar contra el set histórico de CONFLICT en el test pass (§5).
COST_CMP_ABS_TOL: float = 0.0002   # 0.02 pp — suelo de redondeo/tipografía
COST_CMP_REL_TOL: float = 0.01     # 1% relativo — escala con la magnitud

# ============================================================
# Morningstar benchmark loader (proyecto1/src/loaders/benchmark_loader.py)
# ============================================================
# Negative cache: ISINs for which Morningstar returned no benchmark are not re-queried until
# `next_check_at` (control.benchmark_ms_checks). Days to wait after the 1st, 2nd and later
# consecutive miss — newly launched funds are the likeliest to gain a benchmark, so the first
# re-check is soon and the interval then decays. `--mode load` and `--recheck-negatives` bypass it.
BENCH_NEGATIVE_BACKOFF_DAYS: tuple = (7, 30, 90)

# Anomaly circuit-breaker: a raw `indexName` that is NOT already a known benchmark and is returned
# for more than MIN_FUNDS funds AND for more than MIN_SHARE of the funds processed so far is
# quarantined for the rest of the run (no fund_benchmarks write, no cache row) and logged as
# BENCH_MS/ANOMALY. Guards against the vendor starting to return a new placeholder at scale.
BENCH_ANOMALY_MIN_FUNDS: int = 20
BENCH_ANOMALY_MIN_SHARE: float = 0.40

# Network/HTTP failure guard (2026-09-26 rehearsal: an outage made 610 of 687 calls fail and the run
# still exited 0). The loader stops early after this many CONSECUTIVE failed calls (an outage, not a
# throttled call), and exits BENCH_EXIT_NETWORK when the failure rate of the calls it made exceeds
# BENCH_MAX_ERROR_RATE. Errors are never cached, so a re-run simply retries them; P1P2_runCycle.bat
# then stops at PASO 1 and is resumed with `--from 1` once the network is back.
BENCH_CONSECUTIVE_ERROR_LIMIT: int = 10
BENCH_MAX_ERROR_RATE: float = 0.10
BENCH_EXIT_NETWORK: int = 3

# Payload-shape errors (wrong types, non-object body) tolerated in one run before the loader stops
# writing negatives for the rest of that run (an endpoint change must not poison the cache).
BENCH_SCHEMA_ERROR_LIMIT: int = 5

# ============================================================
# P3 data-freshness gate (proyecto3/src/data_freshness.py, FND-0098)
# ============================================================
# p3_build_portfolio aborts (exit 2) when its inputs are older than these limits, unless
# `--allow-stale`. Ages are in calendar days vs. today. The check is universe-level, NOT per fund:
# a few permanently frozen funds (FND-0041) must not block every run.
#   nav_p10        : the 10th percentile of "newest monthly NAV date" over the active universe
#                    (so up to ~10% of funds may lag; a stale load moves the whole distribution)
#   macro_market   : last valid date of the market-driven regime inputs (macro series are indexed
#                    at month-end, so an age can be negative for the current month -> treated as 0)
#   macro_release  : same for the release-lag inputs (IPC / OECD CLI publish 4-8 weeks late)
#   harvest        : age of the newest db_document_catalogue harvest_ts (fund universe membership)
P3_FRESHNESS_MAX_AGE_DAYS: dict = {
    "nav_p10": 14,
    "macro_market": 45,
    "macro_release": 100,
    "harvest": 45,
}
P3_NAV_UNIVERSE_PERCENTILE: float = 0.10
# Metric-version uniformity: at least this share of the active universe must have its metrics computed
# under ONE CALC_VERSION (the dominant one). Peer percentiles / momentum rank / the P3 score mix funds,
# so a partial refresh after a version bump (or a sample run) must not silently produce a portfolio.
P3_MIN_UNIFORM_METRICS_SHARE: float = 0.98
P3_MACRO_RELEASE_LAG_INDICATORS: tuple = ("ipc_yoy_avg", "cli_eu")
# FND-0256: judge every LEG of a composite regime input (ipc_yoy_avg = mean of the ES and EU CPI legs) against its own series limit
# (shared/macro_freshness.py), because a dead leg leaves the average looking alive on the other leg alone. True (ON since 2026-11-13,
# after a SHADOW commit and a live read: both legs 2026-09, inside their 100-day limit): a DEGRADED / BLIND composite input makes the gate
# STALE, so the build and the promotion refuse like for any stale input (--allow-stale is audited). False = SHADOW: the check is still
# computed and printed in every gate report ("SHADOW: would block") but never makes the gate STALE. Kill switch.
P3_MACRO_LEG_CHECK_ENABLED: bool = True
# FND-0306: the promotion gate compares the stored P2 metrics the DRAFT was built on with those of the evidence audit run (shared/governance/lineage.py).
# SHADOW while False (ships OFF): p3_promote_scenario.py always computes and prints the verdicts and writes one ingestion_log shadow line per real attempt,
# but nothing is refused. True: a lineage that is not MATCH (MISMATCH, UNKNOWN, AMBIGUOUS) refuses under [GATE:METRICS_LINEAGE], overridable with a written
# reason and the owning ticket like the other data gates. Flip only after a shadow window over two real DRAFTs and a deliberate mismatch rehearsal.
PROMOTION_AUDIT_IDENTITY_GATE_ENABLED: bool = False
# Publication lag, in months, of the release-lagged regime inputs, keyed by series_macro.indicator (FND-0194).
# Used ONLY by the backtester (RegimeClassifier(publication_lags=...)): the value dated month m is treated as
# observable from month m+lag, so the regime at t uses only data already published at t. Deliberately
# conservative fixed lags (not the real, revised release calendar): IPC flash ~2 weeks but final/EU series
# ~4-6 weeks, OECD CLI 4-8 weeks, ECB M3 ~4 weeks, M2/unemployment 4-6 weeks. Live classification does not
# lag (it always takes the latest value). Market-driven inputs (oil, VIX, spreads, rates, FX) are not lagged.
REGIME_PUBLICATION_LAG_MONTHS: dict = {
    "ipc_index":     2,
    "cli":           2,
    "m3_yoy":        2,
    "m2_yoy":        2,
    "m2_global_yoy": 2,
    "unemployment":  2,
}
P3_EXIT_STALE_INPUTS: int = 2
# Net unhedged non-EUR exposure budget (share of the MASTER portfolio weight), owner decision 2026-10-11. Derived from the mandate: a -10% move
# of the foreign currency vs EUR costs 0.10 x w of the portfolio, and 3 pp (w = 30%) is the share of the 15% max-drawdown budget granted to this
# single factor. Measured by shared/fx_exposure.py; used by the build log, the report cover, the promotion gate (HARD, no override) and, with
# FX_EXPOSURE_CONSTRAINT_ENABLED, by the builder itself.
MAX_NON_EUR_UNHEDGED_WEIGHT: float = 0.30
# Owner decision 2026-10-11: the budget is also a CONSTRUCTION constraint (portfolio_engine.select_within_exposure): each sub-portfolio is built so
# its exposed weight stays within the budget, hence so does the master portfolio -- the October DRAFT must be promotable by construction, not by
# luck. It was written as the safety net under a regime-evidence FX-neutralisation that was never built (FND-0258, closed as moot 2026-10-25: every
# MULT_* is 1.0 since the FND-0193 SIMPLIFY configuration); it stays as the build-time guard on non-EUR exposure and as the net to keep if a regime
# multiplier is ever reinstated. False restores the unconstrained build (the promotion gate still blocks an over-budget scenario).
FX_EXPOSURE_CONSTRAINT_ENABLED: bool = True
# Largest structural cash residue (share of the MASTER portfolio) a scenario may DECLARE and still be promoted (owner decision 2026-10-11).
# Cash appears only when a sub-portfolio has too few eligible non-exposed funds to reach 100% under the per-fund cap (FND-0187); the build
# records it in the scenario notes and prints which sub-portfolio is short. Hard gate, no override: change the constant by a reviewed commit.
MAX_PORTFOLIO_CASH_WEIGHT: float = 0.10
# FND-0251 (Commit B), build-time data eligibility in the live scorer: with the switch ON a fund is INELIGIBLE (exclusion_reason set, score 0) when
#   * its newest monthly NAV is older than P3_FUND_NAV_MAX_AGE_DAYS (today's incidental protection is the drawdown filter, which only
#     catches frozen funds that also fell), or
#   * it carries an ACTIVE accepted audit residual (control.audit_accepted_finding, domain p2_metrics): a residual is tolerated in the
#     universe, never in a portfolio -- the promotion gate refuses such a portfolio, so the build must not select it in the first place.
# ON since 2026-10-11 (owner decision), after scripts/audit/p3/eligibility_switch_diff.py showed an EMPTY eligible-set difference on the live inputs
# (it shipped OFF in 385e31c). Rollback = set it back to False: nothing is written, no DDL. The point-in-time backtest frames carry neither
# input, so the PIT run is NOT affected by this switch (no PIT parity yet: FND-0254; its run manifest says so).
FUND_DATA_ELIGIBILITY_ENABLED: bool = True
P3_FUND_NAV_MAX_AGE_DAYS: int = 60        # same threshold as NAV_STALE_DAYS of the cycle report (monthly NAV, month-end indexed)
# NAV continuity (FND-0251 item C, same switch): over its OWN first..last monthly NAV span a fund is ineligible when its coverage (rows / expected
# months) is below P3_FUND_NAV_MIN_COVERAGE, or its longest run of consecutive missing months reaches P3_FUND_NAV_MAX_GAP_RUN_MONTHS.
# Why: P2 annualises by NUMBER OF ROWS, not dates (FND-0253), so a sparse series gets an inflated return_ann (LU1663960000: 20.9% stored vs 6.5% by
# dates, scored 0.78 in Dinamica). This is the GUARD; the fix is FND-0253. Measured 2026-10-11: 5 of 2,933 active funds trip it, 2 of them eligible,
# 0 in PRODUCTION; no quarterly reporter exists in the active universe.
P3_FUND_NAV_MIN_COVERAGE: float = 0.80
P3_FUND_NAV_MAX_GAP_RUN_MONTHS: int = 6
# FND-0323 D1 (owner decision 2026-10-25, option a): an ISIN whose KIID_Status is WRONG_DOC has no valid document, so every attribute that is only
# discoverable from the KIID cannot be trusted for it; with the switch ON such a fund is INELIGIBLE in P3 (exclusion_reason 'wrong_doc: ...', score 0).
# Scope: P3 eligibility ONLY -- P1 already drops WRONG_DOC from every block and P2 keeps computing their metrics. The PIT backtest applies the SAME
# rule through the scorer's check_hard_filters (parity, as FND-0254): the status has no history, so today's status is applied at every date
# (documented look-ahead, like every static attribute of the PIT universe). Shipped OFF in 34d68fa; ON since 2026-10-25 after
# scripts/audit/p3/wrong_doc_switch_diff.py passed on the 40-ISIN sample (live + PIT, 7/7) and the hermetic gate was green; PRODUCTION and the latest drafts
# hold 0 WRONG_DOC funds. Rollback = False: nothing is written, no DDL.
P3_WRONG_DOC_EXCLUSION_ENABLED: bool = True
# Temporary ticket-bound hold (owner order 2026-11-08, shared/data_hold.py): a fund under human review is INELIGIBLE in P3 (exclusion_reason 'data_hold: <ticket> until <date> (...)') while its hold is active. Each entry
# needs the owning ticket, since/until (at most 90 days: it lapses by itself) and a reason; the evidence stays visible in the audit (unlike an accepted residual). Release early = delete the entry once the ticket has its
# verdict. Scope: P3 build/scoring only; the PIT backtest does not carry the column. Rollback = P3_DATA_HOLD_ENABLED False: nothing is written, no DDL.
P3_DATA_HOLD_ENABLED: bool = True
# The registry ships EMPTY (owner order 2026-11-08): the first hold, ES0116848013 (FND-0403), was lifted the same day once the manager's own web confirmed the +75.7% year of 2022 as real (verdict GENUINE).
# The second, IE00B3L10570 (FND-0404, since 2026-11-09), was lifted on 2026-11-15 (owner: "release") on the manager's own page: the class was a Distributing class at a constant EUR 1 per share (Reverse Distribution Mechanism),
# converted to Accumulating and rebased to EUR 100 on 2019-03-18, so the flat NAV is genuine and the Sharpe of -66 was arithmetic on its zero volatility (withdrawn by RATIO_MIN_VOL_ANN and DATA_SUSPECT_LOW_VOL_FLOOR).
# Entry shape: "ISIN": {"ap": "FND-nnnn", "since": "YYYY-MM-DD", "until": "YYYY-MM-DD", "reason": "..."}.
# IE00008TZ2E8 (owner order 2026-12-05, FND-0402 log 3492): held in Defensiva in PRODUCTION with Credit_Quality 'Investment Grade', which derive_credit_quality
# infers from the nature and name only; DB's factsheet prints 81.4% of its rated weight at BB+ or below, so the Defensiva High Yield filter cannot catch it.
# Release = delete the entry once FND-0402 has its verdict (credit evidence rule, old-vs-new measured).
# IE00BDZRWZ54 and IE00BDZRXR46 (owner order 2026-12-14, FND-0497 log 3900): the two Neuberger Short Duration EM Debt classes that a small investor can buy, stored 'Investment Grade' by default.
# DB's factsheet shows 49% high yield in the rated part, but the factsheet tier rejects the edition (printed rows add to 75.3%, floor 80%), so the High Yield filter cannot catch them. Same release rule.
P3_DATA_HOLDS: dict = {
    "IE00008TZ2E8": {"ap": "FND-0402", "since": "2026-12-05", "until": "2027-03-05",
                     "reason": "Credit_Quality 'Investment Grade' is nature/name-derived; DB factsheet shows 81% high-yield ratings; under review in FND-0402"},
    "IE00BDZRWZ54": {"ap": "FND-0402", "since": "2026-12-14", "until": "2027-03-14",
                     "reason": "Credit_Quality 'Investment Grade' is a default; DB factsheet shows 49% high yield in the rated part, in an edition the factsheet tier rejects; audit FND-0497"},
    "IE00BDZRXR46": {"ap": "FND-0402", "since": "2026-12-14", "until": "2027-03-14",
                     "reason": "Credit_Quality 'Investment Grade' is a default; DB factsheet shows 49% high yield in the rated part, in an edition the factsheet tier rejects; audit FND-0497"},
}
# Days before a hold's 'until' from which the P3 build, the promotion and the P1+P2 cycle report print it (shared.data_hold.attention_lines; FND-0402 plan v3.2 S0a), and a lapsed
# entry still listed is printed until it is deleted. Informative only: a hold never renews by itself (renewal = a commit that moves 'until', at most HOLD_MAX_DAYS).
P3_DATA_HOLD_WARN_DAYS: int = 14
# FND-0492 (P3 report audit plan, Revision 4, item 0.4; R6 freeze framing FND-0438 log 3241): HARD promotion gate GATE:PROMOTION_FREEZE (control G-PROMOTION-FREEZE,
# proyecto3/src/scenario_lifecycle.promotion_freeze_verdict). While since <= today <= until, NO scenario is promoted: the R6 shadow evidence (reading ~2027-05) and
# the post-R6 single rotation (FND-0444 + FND-0490 batch, class-access re-baseline, D5 criteria) decide the next PRODUCTION. Building DRAFTs is unaffected.
# No override; a malformed entry refuses (fail closed). From P3_PROMOTION_FREEZE_WARN_DAYS before 'until' the build and the promotion print a warning, and a
# lapsed entry warns until deleted. It never renews or lifts by itself: if R6 slips, move 'until' (one line); it is lifted ONLY by deleting the entry (plan Phase 3 step 5).
# Entry shape: {"ap": "FND-nnnn", "since": "YYYY-MM-DD", "until": "YYYY-MM-DD", "reason": "..."}; {} = no freeze.
# Owner ruling 2026-12-12 (FND-0438): R6 re-runs January-June 2027 on the corrected model (class access, credit factsheet, fee-aware class, house-key cap, unified
# closed-month window, all in the January build), so the freeze moves one month to 2027-06-30 and is owned by FND-0438 (FND-0492 closed).
P3_PROMOTION_FREEZE: dict = {"ap": "FND-0438", "since": "2026-12-12", "until": "2027-06-30",
                             "reason": "R6 reading pending (January-June 2027 on the corrected model); the next promotion is the single post-R6 rotation"}
P3_PROMOTION_FREEZE_WARN_DAYS: int = 14
# FND-0492 (plan item 0.5): HARD promotion gate GATE:REPORT_ALTERED (control T-REPORT-SEAL). The report generator seals what it writes (sha256 of the workbook and its month table
# in the manifest, files read-only; proyecto3/src/report_seal.py); promotion refuses unless the scenario's newest report in REPORT_DIRS["p3"]/borradores verifies MATCH and none of
# its reports is ALTERED (an UNSEALED report, written before the seal, is regenerated). Why: a DRAFT workbook was edited in LibreOffice on 2026-12-09 00:00:48 and nothing told it
# from the generated file. No override. Rollback = False: the seal state is still printed at promotion and blocks nothing; the generator keeps sealing.
P3_REPORT_SEAL_GATE_ENABLED: bool = True
# FND-0402 plan v3.2: the DB factsheet credit breakdown (shared/credit_breakdown.py). An edition is invalid, and abstains, when a row weighs below CQ_EDITION_MIN_WEIGHT_PCT or the printed
# sum falls outside [CQ_EDITION_SUM_MIN_PCT, CQ_EDITION_SUM_MAX_PCT] (owner-approved review 3: covers the 33 measured anomalies and keeps the top-10 truncated editions, whose cut tail is
# counted against them in HY_upper). S0b credit watch: the P3 build and the promotion PRINT every selected Defensiva fund whose factsheet HY share of its rated weight is at least
# P3_CREDIT_WATCH_HY_RATED_MIN (the majority level that sized the problem, FND-0402 log 3492; no new value). It never excludes; it is retired when the S6 factsheet tier goes live.
CQ_EDITION_MIN_WEIGHT_PCT: float = -10.0
CQ_EDITION_SUM_MIN_PCT: float = 80.0
CQ_EDITION_SUM_MAX_PCT: float = 110.0
P3_CREDIT_WATCH_HY_RATED_MIN: float = 0.50
# FND-0402 plan v3.2 S3: the DB factsheet tier of Credit_Quality (classify_utils.resolve_credit_quality_factsheet), RF Corto and RF Flexible only. Credit_Quality = effective credit-risk
# exposure (owner decision 2026-12-05, FND-0402 log 3496): a name / KIID High Yield mandate prevails; factsheet HY_rated >= CQ_T_HY_BY_NATURE makes the fund High Yield (source 'factsheet',
# hence ineligible for Defensiva); a fund made High Yield by the factsheet leaves it only below T_hy - CQ_HY_EXIT_BAND (hysteresis on the stored state); Investment Grade needs no HY / Mixed mandate
# AND HY_upper < CQ_T_IG AND rated share >= CQ_IG_MIN_RATED_SHARE AND data_as_of within CQ_IG_WINDOW_MONTHS; T_ig <= HY_rated < T_hy -> Mixed. A usable edition is valid and has a rated share of
# at least CQ_USABLE_MIN_RATED_SHARE; with none, a stored factsheet value is retained with DQ WARN CQ_FACTSHEET_RETAINED (CQ_FACTSHEET_RETAINED_STALE past CQ_RETAINED_STALE_MONTHS).
# Values fixed by the owner on 2026-12-05 from the S2 tables (FND-0402 log 3515): T_hy RF Corto 0.40, RF Flexible 0.50, band 0.10, T_ig 0.15, rated share 0.80, window 6 months.
# Shipped OFF; ON since 2026-12-13 by the owner's order for the January 2027 build (R6 January-June 2027; baseline in doc/decisiones/D5_STOP_REDESIGN.md section 6).
# fund_master changes only with the next P1 pass (the 2026-12-25 cycle). OFF = the S1 chain (nothing read, nothing written). Rollback = False.
CREDIT_QUALITY_FACTSHEET_ENABLED: bool = True
CQ_T_HY_BY_NATURE: dict = {"Renta Fija Corto Plazo": 0.40, "Renta Fija Flexible": 0.50}
CQ_HY_EXIT_BAND: float = 0.10
CQ_T_IG: float = 0.15
CQ_IG_MIN_RATED_SHARE: float = 0.80
CQ_IG_WINDOW_MONTHS: int = 6
CQ_USABLE_MIN_RATED_SHARE: float = 0.50
CQ_RETAINED_STALE_MONTHS: int = 12
# FND-0484 (NORMAS_FUENTES_EVIDENCIA.md sections 4, 8): the M1 cross-checks of the FX trio (Fund_Currency, Hedging_Policy, Asset_Currency) against the DB factsheet,
# proyecto1/core/source_m1.py on the FND-0482 framework. ON: the P1 pass judges each fund whose value its own KIID / name derivation reproduces against the latest
# factsheet edition and writes the divergences as INFO rows (FCY_ / HDG_ / ACY_SRC_DIVERGENCE: never Data_Quality_Flag, never a value) plus a SOURCE_M1 history
# line in ingestion_log; materialities in shared/source_policy.py from doc/audit/SOURCE_M1_FND-0484.md. Shipped OFF; ON since 2026-12-06 by the owner's order
# (FND-0484 log 3586: FCY 5 of 2,937, HDG 14 of 195; ACY stays silent while its materiality is uncalibrated). Rollback = False (nothing read, nothing written).
FACTSHEET_M1_FX_ENABLED: bool = True
# FND-0484 slice 2: the M1 cross-check of Credit_Quality (CQ_SRC_DIVERGENCE, INFO) on the ported FND-0402 tier: a fund whose pair this pass evidences (source kiid /
# name) is compared with what its latest credit edition alone reads (tier rules 2 / 3, no memory), in steps on IG < Mixed < High Yield; materiality 'exact'
# (doc/audit/SOURCE_M1_FND-0484.md: 3 of 92). Independent of CREDIT_QUALITY_FACTSHEET_ENABLED (the M2 / exception tier). Shipped OFF; ON since 2026-12-06 by
# the owner's order (FND-0484 log 3586). Rollback = False.
FACTSHEET_M1_CQ_ENABLED: bool = True
# FND-0484 slice 3: the M1 cross-check of SRRI (SRRI_SRC_DIVERGENCE, INFO) against the factsheet profile's risk_level. Judged only on a PRIIPs KID (the factsheet prints
# the PRIIPs SRI; a UCITS KIID's SRRI is another scale: 63 of 78 such pairs differ) and only when this pass extracted the SRRI (status MATCH / TEXT_ONLY /
# VISUAL_ONLY; CONFLICT abstains). ON since 2026-12-06 by the owner's order (FND-0484 log 3593) with the materiality at 2+ SRI steps (about 7 of 2,626; a 1-step
# gap is time-lag noise between monthly editions). Rollback = False.
FACTSHEET_M1_SRRI_ENABLED: bool = True
# FND-0484 slice 4: the M1 cross-check of Ongoing_Charge (OGC_SRC_DIVERGENCE, INFO) against the factsheet profile's ogc_pct. Relative gap |a - b| / max(a, b)
# on the ratio scale, judged only on a PRIIPs KID (a UCITS OCF is an older document) and only when this pass resolved the value (cost_scale source not 'none').
# ON since 2026-12-06 by the owner's order (FND-0484 log 3604) with the materiality at 0.10 relative gap (about 54 of 2,835). Rollback = False.
FACTSHEET_M1_OGC_ENABLED: bool = True
# FND-0484 slice 5: the M1 cross-check of Fund_Nature (NAT_SRC_DIVERGENCE, INFO) against the factsheet asset breakdown: the share of the known assets
# (equity, bonds, cash) that contradicts the nature (1 - equity share for Renta Variable, the equity share for RF / Monetario); Mixtos, Alternativo,
# Estructurado and Restantes abstain. Judged only when the classifier's documentary vote gives the final nature. Never writes the nature (M2 forbidden).
# ON since 2026-12-06 by the owner's order (FND-0484 log 3608) with the materiality at 0.75 (about 17 of 2,094). Rollback = False.
FACTSHEET_M1_NATURE_ENABLED: bool = True
# FND-0484 slice 6: the M1 cross-check of One_Off_Fees (FEE_SRC_DIVERGENCE, INFO): DB's applied entry fee (fund_distributor_terms.entry_applied_pct) above the
# KID's maximum entry fee, in percentage points (the KID prints a maximum; DB charging less is never a divergence). PRIIPs KID only, this pass's extraction only.
# ON since 2026-12-06 by the owner's order (FND-0484 log 3608), materiality 0 (about 1 of 2,157). Rollback = False.
FACTSHEET_M1_FEE_ENABLED: bool = True
# FND-0484 slice 7: the M1 cross-check of Sector_Focus (SECT_SRC_DIVERGENCE, INFO) against the factsheet sector breakdown: the largest share of a GICS sector
# OUTSIDE the declared focus's sectors. Renta Variable only, only when the documentary chain gives the final value. Never writes the focus (M2 forbidden).
# ON since 2026-12-06 by the owner's order (FND-0484 log 3610) with the materiality at 0.9 (about 18 of 312). Rollback = False.
FACTSHEET_M1_SECTOR_ENABLED: bool = True

# FND-0484 slice 8: the M1 cross-check of Investment_Focus (IFOC_SRC_DIVERGENCE, INFO) against the factsheet sector breakdown: a fund declared 'Broad'
# whose largest GICS sector share is above the materiality (0.9, owner ruling log 3610) reads as a sector fund. Renta Variable only. 'Broad' is the
# no-theme default, judged only under the registered exception EXC-IFOC-BROAD. Never writes the focus (M2 forbidden).
# ON since 2026-12-06 by the owner's order (FND-0484 log 3613) at 0.9 (about 30 of 1,187). Rollback = False.
FACTSHEET_M1_IFOCUS_ENABLED: bool = True

# FND-0484 slice 9: the M1 cross-check of Class_Access_KID (ACC_SRC_DIVERGENCE, INFO): the minimum initial investment this pass's KID text states
# (kid_access_terms) against DB's latest factsheet minimum (fund_distributor_terms.min_initial), relative gap, same unit only. Two different facts
# (what the manager sets, what the distributor requires): compared, never merged; never writes a value (M2 forbidden).
# ON since 2026-12-06 by the owner's order (FND-0484 log 3613) at materiality 0.5 (8 of 257). Rollback = False.
FACTSHEET_M1_ACCESS_ENABLED: bool = True

# FND-0484 slice 10: the M1 cross-check of Geography on the development axis (GEO_SRC_DIVERGENCE, INFO): a pass's non-emerging pair (Global / Europe /
# North America / Japan with Global/Mixed or Developed), evidenced by a primary signal, whose latest usable factsheet geography edition holds an Emerging
# share at or above its nature group's T_em. Never writes a value (owner ruling FND-0442 log 3643: the Emerging-share signal is INFO only).
# T_em = the FND-0442 calibration (2026-12-07, log 3642: zero false positives on the labelled sets + margin; equity recall 16 of 16, bonds 3 of 9;
# mixed none = silent). ON since 2026-12-07 by the owner's order (FND-0484 log 3659), about 27 of 1,622 INFO rows. Rollback = False.
FACTSHEET_M1_GEO_ENABLED: bool = True
FACTSHEET_M1_GEO_T_EM_BY_GROUP: dict = {"equity": 0.344, "bonds": 0.9816, "mixed": None}
# Universe quarantine of funds whose NAV source is dead (owner directive 2026-11-04, pre-registered rule; FND-0233 / FND-0383). reconcile_universe_membership (P1, every
# nature-first pass) sets In_Current_Universe=0 for an ISIN whose nav_sources row is STALE_FROZEN (no new NAV in > 365 d while still being checked: the Russia / Eastern
# Europe cohort frozen since 2022-02-28) OR whose last NAV is older than UNIVERSE_NAV_QUARANTINE_DAYS while the source was checked in the last
# UNIVERSE_NAV_QUARANTINE_RECENT_CHECK_DAYS (the provider publishes nothing: two share classes with one NAV of 2025-12-31 and one with 2026-03-12 on 2026-11-04). Measured
# 2026-11-04 on the 2,935 in-universe funds with a NAV: lag <= 60 d for 2,926, none between 61 and 180 d, so the cut is not borderline. Reversible by itself: the next pass
# re-opens a fund whose NAV resumes. Data is kept (history, audit); only the membership flag changes. Rollback = False: nothing is written, no DDL.
UNIVERSE_NAV_QUARANTINE_ENABLED: bool = True
UNIVERSE_NAV_QUARANTINE_DAYS: int = 180
UNIVERSE_NAV_QUARANTINE_RECENT_CHECK_DAYS: int = 30
# Share-class access (FND-0475, owner rulings 2026-12-01; doc/analisis/P1/ANALISIS_CLASE_ACCESO_MINIMO.md). proyecto1/harvest/p1_factsheet_sync.py, run by the default
# P1_harvestFunds.bat after the shrink gate, refreshes DB's monthly factsheet (catalogue codSus FMDB) of every active ISIN into silver.fund_distributor_terms: a document is
# re-downloaded once its stored row is FACTSHEET_REFRESH_DAYS old, one cadence for all (owner 2026-12-01: no read of P3's eligible pool, the flow stays one-way; never judged
# by the file date). It never touches the universe or KIID_Status. CLASS_ACCESS_MIN_CAP is the owner's access cap (nominal, in the minimum's own currency); the parser uses it to tell
# a verdict-changing disagreement (a conflict) from a harmless one, so a change of the cap needs `p1_factsheet_sync.py --reparse-local`. Rollback = False: the step reports and
# writes nothing; the stored terms stay.
FACTSHEET_SYNC_ENABLED: bool = True
FACTSHEET_REFRESH_DAYS: int = 30
CLASS_ACCESS_MIN_CAP: float = 10_000.0
# The P3 access filter (FND-0475 S4; shared/class_access.access_reasons: one predicate for the live scorer and the PIT inputs). ON = a class whose DB minimum is above
# CLASS_ACCESS_MIN_CAP, or whose minimum is unknown while the same sub-fund (the class-table name stem of a coded row) has an accessible class, is ineligible (exclusion_reason
# `class_access: ...`, score 0). Shipped OFF (owner ruling 2026-12-01); ON since 2026-12-13 by the owner's order for the January 2027 build (R6 January-June 2027; baseline in doc/decisiones/D5_STOP_REDESIGN.md section 6),
# after the full PIT ON-vs-OFF comparison (FND-0438 log 3849). scripts/audit/p3/class_access_switch_diff.py shows what it changes. Rollback = False: no extra query, no extra column;
# the report and promotion views are read-only either way.
P3_CLASS_ACCESS_ENABLED: bool = True
# The KID investor restriction (Institutional / Professional Only) is recorded and reported, never filtered on (owner ruling 2026-12-01: LU2471066774 states a clean-class
# condition and still reads Institutional Only). True would make a restricted class inaccessible in the same predicate; it acts only with P3_CLASS_ACCESS_ENABLED.
CLASS_ACCESS_RESTRICTION_FILTER_ENABLED: bool = False
# Exit terms (FND-0495, owner directive 2026-12-13; shared/exit_terms.py: one predicate for the live scorer and the PIT inputs). ON = a fund whose KID says it is an ELTIF or cannot be
# redeemed, or whose longest dealing interval + redemption notice reaches P3_EXIT_WINDOW_MAX_BD business days, is ineligible in every sub-portfolio (exclusion_reason `exit_terms: ...`).
# A KID that states no dealing frequency, or that is older than P3_EXIT_KID_MAX_AGE_YEARS (owner approval 2026-12-13), keeps its fund eligible with an explicit warning. short_liquidity_flag plays no part in it. Shipped OFF;
# ON since 2026-12-13 by the owner's order for the January 2027 build (R6 January-June 2027; baseline in doc/decisiones/D5_STOP_REDESIGN.md section 6). Never switched inside the R6 window. Rollback = False: no extra query, no extra column.
P3_EXIT_TERMS_ENABLED: bool = True
P3_EXIT_WINDOW_MAX_BD: int = 10
P3_EXIT_KID_MAX_AGE_YEARS: int = 3
# Credit option (ii) (FND-0438, owner ruling 2026-12-21, log 4151; shared/credit_default_rule.py: one predicate for the live scorer and the PIT inputs). A Credit_Quality whose
# credit_quality_source is 'default' carries no evidence (NORMAS_FUENTES_EVIDENCIA.md, state DEFAULT), so Defensiva, the sub-portfolio the High Yield hard filter protects, treats
# it as High Yield: 'narrow' = only a default 'Investment Grade'; 'full' = any default value; 'off' = no extra query, no extra column (today's behaviour). Defensiva only, like the
# High Yield filter; the stored attribute is never changed (P1 untouched). The default 'narrow' is PROVISIONAL (owner ruling: the final narrow / full choice waits for FND-0517
# fixed and re-tested). Any other value raises (a typo must not run the wrong rule). Rollback = 'off'.
P3_CREDIT_DEFAULT_AS_HY: str = "narrow"
# Unattended cost recompute (owner directive 2026-11-04, Directive D-0): scripts/launch/p1_cost_recompute.py --if-changed OLD NEW, the call the owner's deploy watcher makes for
# every origin/master move, runs run_block --recompute-costs, the costs audit (--persist) and certifies the OPEN cost incidents by itself when OLD..NEW touched the cost
# extraction code and NEW was not processed yet. It is a 12-minute WRITE job on the live store, so it ships OFF: the owner flips it once after reading one dry run
# (`p1_cost_recompute.py --dry-run`). A direct run of the script is the owner's explicit order and ignores this switch. Rollback = False: nothing else changes.
COST_RECOMPUTE_AUTO_ENABLED: bool = False
# Package H (FND-0408, plan Revision 7): the entry / exit fee PAIRS (Entry_Fee_Pct + Entry_Fee_Pct_Max, Exit_Fee_Pct + Exit_Fee_Pct_Max) are resolved together after a FULL cost pass
# (shared/fee_state.resolve_pair, called once per side from pipeline.py after the parser AND the extractor ran) and written as a unit, instead of one COALESCE per column: a stale
# 0.0 can no longer sit next to a new ceiling, a stale ceiling next to current evidence. Without a full pass (a CACHED cycle, an OCR-only recovery, an unknown KID format) the pair
# is left out of the record and the stored pair stays whole. With the switch ON the flag Fee_Known_Flag leaves the writer's spec (it becomes a generated column, plan R8: the
# migration is applied after the pass). ONE name for the switch, no alias. ON since 2026-11-14 (owner standing order, after the 44-ISIN sample and the
# whole-universe pass: 316 funds improved and 0 regressed against their KID text); False restores the per-column COALESCE and the stored flag. Rollback = False: nothing else changes.
ATTRIBUTE_GROUP_WRITE_ENABLED: bool = True
# FND-0289 (owner directive 2026-10-17), PRODUCTION alarm watch at promotion (scenario_lifecycle.GATE_ALARM_WATCH, control D-ALARM-WATCH): a fund
# of the PRODUCTION scenario that carries a current ALARM row in fund_metric_alerts for one of ALARM_WATCH_RULES may not get a HIGHER master
# weight in the promoted DRAFT (tolerance ALARM_WATCH_WEIGHT_TOLERANCE, one unit of the 4th decimal: largest-remainder rounding). Holding or
# lowering it is fine; the watch ends when P2 rewrites the alert to WARN/OK. Reasoned override (--accept-alarms + --ap). Only the rule codes'
# own (metric, window) pairs from ALERT_RULES are read, so legacy alert rows under other metric names never count. Fail closed: an unreadable
# alerts table refuses. Generic rule over held funds (owner choice; P#5: no fund is named). Not mirrored in the PIT backtest: the alerts have
# no history (same as the accepted-residual eligibility rule). Interim manual SQL check in FND-0289 until this switch is ON and pushed.
ALARM_WATCH_GATE_ENABLED: bool = True
ALARM_WATCH_RULES: tuple = ("DD_CAT_P03", "VOL_CAT_P97")
ALARM_WATCH_WEIGHT_TOLERANCE: float = 1e-4
# FND-0446 (owner sign-off of PKG_M, 2026-11-26), HARD promotion gate GATE:DUPLICATE_FUND (control T-DUPLICATE-FUND, proyecto3/src/duplicate_holdings.py):
# a scenario may hold at most one share class of one sub-fund. Two holdings are one fund when they share a fund_family_id, or when they come from the
# same management company and their monthly returns over the last DUPLICATE_FUND_WINDOW_MONTHS (at least DUPLICATE_FUND_MIN_MONTHS in common) have
# correlation >= DUPLICATE_FUND_MIN_CORR and a mean absolute difference <= DUPLICATE_FUND_MAX_MAD, in the EUR view or in each class's own currency.
# The values come from the read-only calibration of 2026-11-26 over the live universe: the ABN US ESG EUR / USD pair (split by fund_family_id, FND-0444)
# has EUR-view correlation 0.998 and a mean difference of 0.18 pp. No override (like the currency budget); an unreadable input refuses (fail closed).
# Rollback = False: the check is still computed and printed at promotion, and blocks nothing.
DUPLICATE_FUND_GATE_ENABLED: bool = True
DUPLICATE_FUND_MIN_CORR: float = 0.995
DUPLICATE_FUND_MAX_MAD: float = 0.002          # a monthly return difference, as a fraction (0.002 = 0.20 pp)
DUPLICATE_FUND_MIN_MONTHS: int = 24
DUPLICATE_FUND_WINDOW_MONTHS: int = 36
# 2026-11-27: below this annualised volatility monthly returns cannot identify a sub-fund (two different money-market or floating-rate funds of one manager
# match), so the returns rule does not judge such a view; same value as the SRRI class-1 boundary (DATA_SUSPECT_LOW_VOL_FLOOR). The family rule is unaffected.
DUPLICATE_FUND_MIN_VOL: float = 0.005
# FND-0434 (owner go 2026-12-20, R6 acceleration core fix 1): rule 3 of the duplicate rule. Two funds whose MONTHLY NAV, rounded to DUPLICATE_FUND_IDENTICAL_NAV_DECIMALS,
# is the same number on at least DUPLICATE_FUND_IDENTICAL_NAV_MIN_MONTHS month-ends where both moved (whole stored history) are one fund, whatever their manager
# string or family: a class whose history was mirrored or back-filled from its source class. It joins the twin map of the builder and of the PIT (twins_of) and the
# promotion gate (check_scenario). Live scan 2026-12-20 (fund_nav_monthly, 3,777 funds): 40 pairs reach 36 such months, 30 share a family, 8 more were already twins
# by rule 2; it adds LU0146864797 / LU3261874021 (239 identical NAVs since 2002, held together by the jan2027 PIT baseline in 10 months) and LU0099730524 /
# LU0787086031, both pairs with one fund out of the universe. Chance matches fade out by 12 months (pairs at 24-35: 3; at 36+: only true duplicates).
# Rollback = False (rules 1 and 2 only).
DUPLICATE_FUND_IDENTICAL_NAV_ENABLED: bool = True
DUPLICATE_FUND_IDENTICAL_NAV_MIN_MONTHS: int = 36
DUPLICATE_FUND_IDENTICAL_NAV_DECIMALS: int = 4
# FND-0444 fallback (owner order 2026-11-27): the family key splits share classes of one sub-fund and could not be repaired and validated before the first
# counted R6 month, so the BUILDER applies the duplicate rule above itself: the shared selection function skips a candidate whose twin is already chosen. It
# acts on every live build and on the forward shadows (they share the builder); the PIT backtest dedupes by family only. Unreadable inputs fail the build.
# Rollback = False (the selection dedupes by fund_family_id only, as before). Retire when FND-0444 repairs the key.
P3_BUILDER_DUPLICATE_FUND_ENABLED: bool = True
# FND-0444 + FND-0490 (owner ruling 2026-12-12, FND-0438 log 3789 and FND-0490 log 3790): the manager rule of the portfolio construction, ONE switch because
# the two tickets release together. "legacy" = the construction before the batch, bit for bit (raw manager string, 2 funds, the live builder counting each
# fund twice). "none" | "count:N" | "house_nature:N" | "weight:X" (fraction of the master portfolio) = the house key (shared/manager_groups.py) in the
# duplicate rule, its promotion gate and the cap, one count per fund, the ISIN tie-break and the duplicate rule in the PIT. Definition:
# proyecto3/src/manager_rule.py. Shipped "legacy"; "weight:0.15" since 2026-12-13, the owner's choice from the PIT sensitivity (FND-0438 log 3849) for the
# January 2027 build: no house above 15 % of the master portfolio. Rollback = "legacy".
P3_MANAGER_RULE: str = "weight:0.15"
# FND-0444 (owner rulings 2026-11-27): couples of DIFFERENT sub-funds of one manager, proven by their documents, whose returns the duplicate rule cannot tell apart. Used ONLY by the closing check
# `db_check family_class_collisions` (duplicate_holdings.family_collisions): the builder's twin skip, GATE:DUPLICATE_FUND and the shadows do NOT read it (selection frozen until the R6 verdict, FND-0455).
# Every fund of side `a` is distinct from every fund of side `b`. At most 180 days; after `until` the pairs count again. Pre-audit of 2026-11-27; the 5 unresolved pairs are deliberately absent.
FAMILY_COLLISION_ALLOWLIST: tuple = (
    {"ap": "FND-0444", "since": "2026-11-27", "until": "2027-05-26",
     "a": ("IE00BL6KD459",), "b": ("IE00B1W56J03", "IE00BD0NCT25", "IE00BYQQ1F19"),
     "evidence": "KIID product names: iShares North America Index Fund (IE) / iShares US Index Fund (IE)"},
    {"ap": "FND-0444", "since": "2026-11-27", "until": "2027-05-26",
     "a": ("IE00B45H7020",), "b": ("IE00B4KZ8V93",),
     "evidence": "KIID product names: BlackRock ICS US Treasury Fund / ICS US Dollar Liquidity Fund"},
    {"ap": "FND-0444", "since": "2026-11-27", "until": "2027-05-26",
     "a": ("LU0157929810",), "b": ("LU1434521826",),
     "evidence": "KIID product names: Candriam Bonds Euro Short Term / Candriam Sustainable Euro Short Term"},
    {"ap": "FND-0444", "since": "2026-11-27", "until": "2027-05-26",
     "a": ("LU1965928226",), "b": ("LU1546474658", "LU1546477677", "LU1673813595"),
     "evidence": "KIID product names: DWS Invest ESG Floating Rate Notes / DWS USD Floating Rate Notes"},
    {"ap": "FND-0444", "since": "2026-11-27", "until": "2027-05-26",
     "a": ("LU2001241384", "LU2001241897", "LU2001242275"), "b": ("LU0300357554", "LU0300357638", "LU0300357802", "LU0441433728", "LU1663872726", "LU1663874342"),
     "evidence": "KIID product names: DWS Invest ESG Euro Corporate Bonds / DWS Invest Euro Corporate Bonds"},
    {"ap": "FND-0444", "since": "2026-11-27", "until": "2027-05-26",
     "a": ("LU2132879748", "LU2132879821", "LU2132880084"), "b": ("LU2132882965", "LU2132883005", "LU2258449417"),
     "evidence": "KIID product names: DB Balanced SAA (EUR) Plus / DB Growth SAA (EUR)"},
    {"ap": "FND-0444", "since": "2026-11-27", "until": "2027-05-26",
     "a": ("LU0011815304", "LU0161687693"), "b": ("LU0323456466", "LU0616802848"),
     "evidence": "KIID product names: JPM USD Standard Money Market VNAV / JPM Income Opportunity"},
    {"ap": "FND-0444", "since": "2026-11-27", "until": "2027-05-26",
     "a": ("LU1873130741", "LU1873131046", "LU1873131392"), "b": ("LU1873132101", "LU1873132366", "LU1873132523"),
     "evidence": "KIID product names: JPM USD Liquidity LVNAV / JPM USD Treasury CNAV"},
    {"ap": "FND-0444", "since": "2026-11-27", "until": "2027-05-26",
     "a": ("IE00BDFB7308",), "b": ("IE00BH65QN23", "IE00BN71SS04"),
     "evidence": "KIID product names: Vanguard Global Short-Term Corporate Bond Index / Global Short-Term Bond Index"},
)
# FND-0251: an accepted audit residual (control.audit_accepted_finding) is announced this many days before it lapses (audit report, promotion,
# cycle report). A warning, never a gate: a lapsed residual simply stops counting, so the finding comes back by itself at the next audit.
AUDIT_RESIDUAL_EXPIRY_WARN_DAYS: int = 30
# FND-0261 (GOV-02), audit completeness contract (shared/statistical_audit/completeness.py). Always on, whatever the switch: every skipped
# check is classified (MISSING / EMPTY / NOT_APPLICABLE), the run status (PASS / PASS_WITH_WARNINGS / FAIL / INCOMPLETE) is printed and, once
# the owner applies scripts/mig/fondos/migrate_audit_run.py, written to control.audit_run in the same transaction as the run's rows. With the switch ON:
#   * an INCOMPLETE run exits 2 (a required check could not run); the cycle launchers treat any audit RC as a [WARN], never a cycle failure;
#   * the promotion gate takes its evidence from control.audit_run: the latest FULL-scope run whose status is not INCOMPLETE (a FAIL run
#     counts: decision D4), instead of the latest audit_finding run id. A run persisted before the table has no header and is not evidence.
# ON since 2026-10-12 (owner decision). Shadow evidence on the live data instead of a 9-hour cycle (the cycle reruns the same code on the
# same tables): control.audit_run applied; FULL p2 run audit_20261012T182959Z = PASS_WITH_WARNINGS and FULL costs run audit_20261012T184300Z =
# FAIL (known cost defects; costs do not feed the gate yet, G-COST), both with 0 required checks missing; the gate selected the same run, defects,
# residuals and coverage for the PRODUCTION scenario with the switch OFF and ON. Rollback = False (no DDL to undo; headers stay harmless).
AUDIT_COMPLETENESS_CONTRACT_ENABLED: bool = True
# FND-0263 (GOV-04), governed exceptions. Whatever the switch, once the owner applies scripts/mig/fondos/migrate_audit_governance.py every accepted
# residual is an append-only event (control.audit_exception_event: GRANT / RENEW, then a separate APPROVE, decision D6; REVOKE with a cause)
# and control.audit_accepted_finding is refreshed from that history in the same transaction (accept_audit_residual.py). With the switch ON:
#   * the promotion gate refuses ([GATE:EXCEPTIONS], no override) when the history cannot be read or the table disagrees with it, instead of
#     reading an unreadable store as "no residuals";
#   * accept_audit_residual.py refuses the legacy direct write when the history table is missing.
# ON since 2026-10-12 (owner decision): migration applied by the owner (4 backfill events, projection == history in both domains, verified as
# fondos_app); shadow on the live data: the gate's history check returns no problem for the PRODUCTION scenario with the switch OFF and ON.
# Rollback = False (no DDL to undo; the history stays and keeps being written).
AUDIT_EXCEPTION_EVENTS_ENABLED: bool = True
# FND-0393 (plan D1, PLAN_P2_AUDIT_ESCALATION.md): detector-liveness canaries. Every FULL audit run feeds each hard detector a known-bad fixture
# (shared/statistical_audit/canaries.py, run through the run's own functions on a scratch run that is discarded) and records a skip of the required check
# CANARY for each one that does not fire, which makes the run INCOMPLETE (never promotion evidence). Pure and in-process: no database, no write.
# ON from the start: the 26 hard row invariants, the group rules and the duplicate-series detector fire on the live catalogs (tests/test_audit_canaries_fnd0393.py).
# Rollback = False (a FULL run then certifies without proving its detectors alive, as before).
AUDIT_CANARIES_ENABLED: bool = True
# FND-0393 (plan D1, second half): applicability-drop rule (shared/statistical_audit/applicability.py). A FULL run compares what each rule tested with the median of its last 5 stored FULL runs;
# a rule that tested more than 50 % fewer rows has probably lost its input, and a clean result from it is no longer evidence. "OFF" = not computed; "SHADOW" (ships so) = printed in the run output and
# recorded in the manifest (`applicability_drops`), no finding, no status change; "ON" = one BLOCK1 WARN finding per drop (APPLICABILITY_DROP). SHADOW -> ON is judged on the manifests of real FULL runs
# (a drop with a known cause, e.g. a universe cut, is expected to appear once). Rollback = "OFF" (nothing was written for it).
AUDIT_APPLICABILITY_DROP_MODE: str = "SHADOW"
# FND-0265 (GOV-06), two-pillar orchestrator (shared/governance/orchestrator.py). The promotion always computes and prints its verdict (each
# pillar PASS / PASS_WITH_WARNINGS / FAIL / INCOMPLETE and the decision); these switches decide what it may refuse:
#   GOVERNANCE_ORCHESTRATOR_ENABLED  the verdict DECIDES the promotion (OFF: shadow, the legacy gate decides): weights tolerance 5e-5 (D2) and
#                                    [GATE:MANIFEST] (the evidence audit run must carry git sha, config hash, catalogue and data manifest);
#   CODE_INTEGRITY_GATE_ENABLED      [GATE:CODE] blocks when HEAD != origin/master or tracked files are modified (D1); OFF: a warning. Cycle
#                                    launchers only ever warn (D3: p1p2_state preflight). Push before promoting;
#   COST_DOMAIN_GATE_ENABLED         [GATE:COST] blocks on open hard defects of the cost_attributes audit on a fund of the scenario (D8: first
#                                    scripts/audit/stat/cost_gate_replay.py over the persisted runs, then one shadow cycle); OFF: a warning.
# The last two act only inside the orchestrator, i.e. with GOVERNANCE_ORCHESTRATOR_ENABLED. ORCHESTRATOR and CODE_INTEGRITY ON since 2026-10-17 (owner read the
# shadow verdict against evidence run audit_20261017T080449Z: DATA=PASS, only blocker = the scenario already PRODUCTION); COST stays OFF (FND-0276..0285).
GOVERNANCE_ORCHESTRATOR_ENABLED: bool = True
# FND-0264 (GOV-05), closed-loop remediation (shared/statistical_audit/incidents.py, scripts/audit/stat/audit_incident.py). The plan (--plan, the D7
# shadow log) and the closure check (--close-check) always read-only work; this switch lets `audit_incident.py --open` WRITE: it records an
# incident in control.audit_incident (owner DDL: scripts/mig/fondos/migrate_audit_incident.py) and opens its backlog ticket through
# backlog_client.report_incident(). Decision D7 = open on the FIRST CRITICAL occurrence (policy parameter); ON since 2026-10-17 (owner confirmed D7 = first on the plan).
AUDIT_INCIDENT_LOOP_ENABLED: bool = True
CODE_INTEGRITY_GATE_ENABLED: bool = True
COST_DOMAIN_GATE_ENABLED: bool = False

# ============================================================
# Directorios de datos externos (inputs no versionados)
# ============================================================
DATA_DIR:     Path = _ROOT / "data"
MASTER_EXCEL: Path = DATA_DIR / "GestoresDeFondosv1.xlsx"

# ============================================================
# Directorios de outputs generados (no versionados)
# ============================================================
REPORTS_DIR:  Path = _ROOT / "out" / "reports"     # cross-project artifacts: rolling dashboard, PIT backtest runs, backlog_links

# Per-project report outputs (the files a person opens): one directory each under REPORTS_DIR. Single source for the generators:
#   p1 -> proyecto1.src.analysis.export_p1   (p1_export_*.xlsx)
#   p2 -> proyecto2.src.analysis.export_metrics (p2_metricas_*.xlsx)
#   p3 -> proyecto3.src.monthly_report       (informe_cartera_*.xlsx, drafts under p3/borradores)
# (FND-0270: before it, p1 and p3 wrote to the export folder of out/ and p2 to its metrics folder)
REPORT_DIRS: dict[str, Path] = {
    "p1": REPORTS_DIR / "p1",
    "p2": REPORTS_DIR / "p2",
    "p3": REPORTS_DIR / "p3",
}
METRICS_DIR:  Path = REPORT_DIRS["p2"]             # compat alias, no callers left

# Audit outputs (the files an audit leaves besides its rows in control.audit_*): one directory per project under out/audit, inside the
# repo and never under C:\data. Single source for the Python writers; the launchers derive the same two folders in lib/common.bat
# (AUDIT_P1_DIR / AUDIT_P2_DIR; the P1P2_AUDIT_DIR environment variable moves the root for both):
#   p1 -> benchmark consistency findings (proyecto1.tools.audit_benchmark_consistency, benchmark_audit_*.json)
#   p2 -> macro-beta snapshots and shift outliers (scripts/audit/p2/beta_shift_audit.py, macro_betas_*.csv, beta_shift_outliers_*.csv)
AUDIT_DIRS: dict[str, Path] = {
    "p1": _ROOT / "out" / "audit" / "P1",
    "p2": _ROOT / "out" / "audit" / "P2",
}

# ============================================================
# Logging
# ============================================================
# NOTA: No se crea ningún directorio aquí para evitar efectos
# secundarios al importar. Usar get_log_dir() cuando se necesite.
#
# Registro único de enrutado de logs (doc/reglas/NORMAS_IMPLEMENTACION.md §4):
# todo log va al log/ de su proyecto o contexto. El estado de los launchers
# (lock, .state, env_driver_ok, env_blocked.log) vive en proyecto1/log por
# decisión del propietario; no es un log y no se enruta por aquí.
LOG_DIRS: dict[str, Path] = {
    "p1":     _ROOT / "proyecto1" / "log",
    "p2":     _ROOT / "proyecto2" / "log",
    "p3":     _ROOT / "proyecto3" / "log",
    "shared": _ROOT / "shared" / "log",
    "tests":  _ROOT / "tests" / "log",
}


def get_log_dir(context: str = "shared") -> Path:
    """Devuelve el directorio de logs del contexto (p1|p2|p3|shared|tests), creándolo si no existe.

    KeyError si el contexto no está registrado: un log nuevo no puede inventarse un destino.
    """
    try:
        d = LOG_DIRS[context]
    except KeyError:
        raise KeyError(f"unknown log context {context!r}; registered: {sorted(LOG_DIRS)}") from None
    d.mkdir(parents=True, exist_ok=True)
    return d


# Compatibilidad con código existente que usa config.LOG_DIR (sin callers hoy).
# Apunta al log/ de shared; no crea el directorio al importar.
LOG_DIR: Path = LOG_DIRS["shared"]


# ============================================================
# Parámetros globales P2 — cálculo de métricas
# ============================================================

# Tipo libre de riesgo de referencia (EUR STR / tipo deposito BCE)
# Actualizar manualmente cada trimestre o cargar desde series_macro
RISK_FREE_RATE_ANN: float = 0.040   # 4.0% anual (referencia marzo 2026)

# Versión canónica de métricas P2 activa
METRIC_VERSION: str = "v1"

# Umbral de pérdida mensual severa (para pct_severe_loss_months)
SEVERE_LOSS_THRESHOLD: float = -0.02   # -2% mensual

# Horizontes estándar disponibles (lista cerrada)
HORIZONS: list[str] = [
    "since_inception",
    "rolling_10y",
    "rolling_5y",
    "rolling_3y",
    "rolling_2y",   # v26: añadido para cerrar el gap 1y–3y
    "rolling_1y",
    "ytd",
    "trailing_1m_closed", "trailing_3m_closed", "trailing_6m_closed",   # FND-0438 2b (T3): the same closed-month return over 1 / 3 / 6 months (report only)
    "trailing_12m_closed",   # FND-0492 A1: cumulative return between two closed month-ends 12 months apart (report only, never a selection input)
    "crisis_2008",
    "crisis_2011",
    "crisis_2020",
    "crisis_2022",
]

# Región IPC por defecto para deflactación de NAV
REGION_IPC: str = "ES"

# Mínimo de observaciones mensuales para calcular métricas
MIN_NAV_ROWS: int = 12
# Mínimo de observaciones para regresión macro OLS (REL-5: centralizado aquí)
MIN_NAV_MACRO: int = 36
# FND-0164: a P2 run that quarantines more funds than this (validate_nav failures) opens a backlog ticket.
P2_QUARANTINE_ALERT_THRESHOLD: int = 10
# FND-0383 (owner go 2026-11-08): a MONTHLY NAV series that sits on one identical value for NAV_STALE_FLAT_MIN_RUN consecutive months and then moves by more than NAV_STALE_FLAT_MIN_JUMP
# in one month is a stale carry-forward followed by a catch-up, not a traded price: validate_nav's 8x test misses it (LU0987206850: 61.27 for 23 months, then +70 %, which put a Sortino of 54.9 on
# the books). The fund is quarantined like any other validate_nav failure (metrics cleared, nav_sources INVALID_NAV) and re-opens by itself when the series is repaired. Measured 2026-11-08 on
# the 3,750 series of fund_nav_monthly (677,329 rows): runs of 12+ months followed by a 40 %+ move exist in 2 series (1 in the universe), both of which pass validate_nav; runs of 5-9 months in 2022 belong to the Eastern Europe funds
# whose dealing was suspended and which were re-priced for real (4 in the universe), which is why the run length is 12 and not 3. Monthly series only: a daily window has flat runs by nature.
# Rollback = False: validate_nav alone decides again, nothing is written.
NAV_STALE_FLAT_ENABLED: bool = True
NAV_STALE_FLAT_MIN_RUN: int = 12
NAV_STALE_FLAT_MIN_JUMP: float = 0.40
# FND-0501: every nav_discovery load / update / recalculate-monthly run ends by relabelling the stored NAV rows whose nav_currency differs from a known
# fund_master.fund_currency (shared/nav_currency_label.sync_labels): the loader copies the class currency into the label at write time, so a P1 currency
# correction left the older rows with the old copy (B4 C1; 61,328 rows of 32 funds relabelled by hand on 2026-12-16). Only funds whose daily series moves
# at most nav_currency_label.MAX_STEP (3 %) at every label change are relabelled; the rest are held and printed. The label feeds no calculation (the EUR
# view reads fund_currency), so no value, metric or fingerprint changes. Rollback = False: labels drift again until the CLI is run by hand.
NAV_CURRENCY_RELABEL_ENABLED: bool = True
# FND-0501 step 3 (owner ruling 2026-12-18: the daily table is the single source of truth): after each daily write of a load / update batch,
# proyecto2/src/discovery/nav_discovery.py rebuilds the fund's monthly rows from fund_nav_daily (last daily row of each month, after the same
# _normalize_nav_scale) and rewrites only the months that differ; months with no daily row are never touched. Measured 2026-12-18: 24 monthly
# rows of 3 funds differ in value from their daily (all > 50 %), 56 differ only in date (equal values). Rollback = False: the monthly rows are
# written from the fetched batch again, as before.
NAV_MONTHLY_FROM_DAILY_ENABLED: bool = True
# FND-0501 step 5: at the end of every load / update / recalculate-monthly run, nav_discovery prints [DQ-NAVALIGN] WARNING for every fund whose
# monthly and daily NAV on the same date differ by more than NAV_MONTHLY_DAILY_MAX_RATIO either way (live 2026-12-18: 3 funds, 24 dates, worst
# x237). Read-only; it never fails the run. Rollback = False: no check.
NAV_MONTHLY_DAILY_CHECK_ENABLED: bool = True
NAV_MONTHLY_DAILY_MAX_RATIO: float = 1.5
# FND-0501 step 4: proyecto2/src/pipeline/run_pipeline.py runs validate_nav and validate_nav_stale_flat on the class-currency monthly series of a fund the
# EUR view excludes (unknown or unconvertible class currency), BEFORE its CCY_EXCLUDED clearing: a failing series is quarantined (data_status='INVALID_NAV',
# counted in the quarantine alert) instead of staying 'OK'; a passing one resets INVALID_NAV to 'OK'. Live 2026-12-18: 15 excluded funds, 2 fail
# (LU2536453348, LU2536454403: >8x jumps). Metrics are unchanged either way (an excluded fund has none). Rollback = False: excluded funds are not price-checked.
NAV_VALIDATE_CCY_EXCLUDED_ENABLED: bool = True
# FND-0517 (owner rulings 2026-12-21, FND-0438 log 4151 + the S0 decisions): some classes carry NAV from before their own launch (back-fill). One recorded
# valid-from date per class (silver.fund_nav_valid_from, S2) is applied at load time through the views silver.v_fund_nav_{monthly,daily}_valid;
# bronze is never deleted or updated. shared/nav_valid.nav_relation(kind) is the one switch point the metric readers use (S4). The state rule
# (shared/nav_valid.decide): CUT at a class-level KIID launch date, or at the DB factsheet date where the LU ISIN vintage corroborates it (owner
# exception at 89.6 % held-out precision); REVIEW / FLAG never cut. Ships OFF: S1 builds the rule only; the table, its writer and the readers follow.
# Rollback = False: every reader reads the raw bronze tables again; no NAV row is touched either way.
NAV_VALID_FROM_ENABLED: bool = False
# FND-0392 (WS0.5 of the P2 audit escalation epic FND-0391, plan amendment A5): a MONTHLY NAV that moves by NAV_UNSHARED_JUMP_MIN_ABS_RET or more in ONE calendar month while the funds of its
# Fund_Nature did not is a level shift, not a traded price (DE000DWS3LN1: 565 -> 1,090 in 2026-08, +92.9 %, which put momentum_1y at +2,264 %; validate_nav's 8x test and the stale-flat rule both pass it).
# "Not shared" = at least NAV_UNSHARED_JUMP_MIN_PEERS peers report that month AND at most NAV_UNSHARED_JUMP_MAX_PEER_SHARE of them moved the same way by at least half as much AND the fund's move differs from
# the peer median by NAV_UNSHARED_JUMP_MIN_ABS_RET or more. Only consecutive calendar months are compared (a multi-month gap is not a one-month move). The thresholds are NOT calibrated yet: the fault-injection
# harness (scripts/audit/nav/fault_injection_run.py) measures recall and the false-positive count, and WS1 (FND-0393) sets them before any mode above SHADOW. First evidence (2026-11-08, hermetic fixture of 285 funds /
# 52,459 monthly rows, tests/fixtures/fault_injection): cuts of 0.30 to 0.50 flag ONE fund, the real defect; 0.25 adds one more (a +28 % month that looks like a real rally). Recall on injected one-month shifts of
# +50 %: 0.47 at a cut of 0.50 and 0.94 at 0.40 (a true month of -7 % pulls a +50 % shift under the line); at 0.35 every shift of 50-150 % is caught (>= 0.95, `fault_injection_run.py --min-recall 0.95` exits 0).
# Universe census (2026-11-08, FND-0393, read-only, 2,928 in-universe funds, 522,609 one-month returns, whole history): at a cut of 0.35 the test flags 17 jump-months in 16 funds (0.50: 5 in 5; 0.30: 46 in 31; 0.25: 85 in 48),
# only 2 of them in the last 12 months (the real defect and the stale-flat fund the other rule already quarantines). Most older flags are 2022 moves of single-region equity funds that look like genuine re-pricings (NOT verified), so the
# rule is SAFE TO MEASURE in SHADOW (about 16 rows per P2 pass) but NOT READY FOR "ON": it looks at the whole history and would quarantine a fund for good over a real one-off event (same scope question as the stale-flat rule).
# Before "ON": a recency window, the verified-genuine exemption (FND-0394) and a labelled precision (FND-0395).
# MODE: "OFF" = not evaluated; "SHADOW" = evaluated, a NAV_JUMP_SHADOW row in p2_pipeline_log names the month and nothing is quarantined; "ON" = quarantined like any validate_nav failure
# (metrics cleared, nav_sources INVALID_NAV, re-opens by itself when the series is repaired). Rollback = "OFF": validate_nav and the stale-flat rule decide alone.
# FND-0393 (owner order 2026-11-15): the RECENCY WINDOW now exists (NAV_UNSHARED_JUMP_RECENT_MONTHS: a jump counts only when its month is among the last N months of the fund's own series, counted from its newest NAV
# month; 0 = the whole history) and the mode is "ON". Census of 2026-11-15 over three full P2 passes (11-12, 11-14, 11-15): the rule names the same 11 funds, 10 with jumps of 2000 - 2022 (outside the window) and ONE recent,
# DE000DWS3LN1 (565.41 -> 1,090.70 in 2026-08, peers +1.8 %, 0 of 1,586 the same way; eligible in P3 and caught by nothing else), so ON quarantines exactly that fund. The precision is NOT labelled (n = 1; FND-0395 stays deferred):
# the rollback is "SHADOW" (the same rows, nothing quarantined) or "OFF". A fund the owner verifies as genuine would need a NAV-level exemption, which does not exist yet (data_exemption exempts quantities, never a NAV flag).
NAV_UNSHARED_JUMP_MODE: str = "ON"
NAV_UNSHARED_JUMP_MIN_ABS_RET: float = 0.35
NAV_UNSHARED_JUMP_MIN_PEERS: int = 10
NAV_UNSHARED_JUMP_MAX_PEER_SHARE: float = 0.05
NAV_UNSHARED_JUMP_RECENT_MONTHS: int = 12
# FND-0394 (WS2 of FND-0391): shared.data_suspect, the one predicate for "this fund's published numbers cannot be trusted as they stand". DATA_SUSPECT_ENABLED is the kill switch of its SELECTION effect (build
# eligibility, promotion gate, PIT): it ships OFF and nothing reads it yet; the predicate itself is pure and used by the forensics and, later, the audit's incident rules. Defaults from the forensics of the 22 funds
# with |MAD-Z| >= 50 on 2026-11-08 (FND-0393): MIN_DEV 50 is the extreme set's own cut; a fund needs MIN_FLAGGED_METRICS distinct ADEQUATE-sample metrics at that deviation to be an INTEGRITY suspect; a metric's sample is
# "small" when its source_rows is below the SMALL_SAMPLE_PERCENTILE of its Fund_Nature AND below SMALL_SAMPLE_FRACTION of that nature's median (16 of the 22 were small-sample artifacts, e.g. 3 points where 36 is the norm).
# ON since 2026-11-12 (owner decision, standalone commit): after the recompute with the 0.001 floor the report (scripts/audit/nav/data_suspect_report.py --diff) shows the eligible set of the PRODUCTION regime unchanged (1,472 -> 1,472, lose 0, gain 0),
# the only suspect (ES0116848013) is under an active exemption until 2027-05-07 (FND-0403), and the detector-liveness canaries (FND-0393) fired 20 of 20 in the audit after the recompute. Rollback = False.
DATA_SUSPECT_ENABLED: bool = True
# FND-0397 (2026-11-08): the classifier fix for the open-ended-fund boilerplate ("no tiene UNA fecha de vencimiento", optional article in the negation guard + the short-duration name abbreviations). OFF by owner order
# (definitive NO GO): replayed on the live store it moves 44 in-universe funds out of Corto Plazo and lowers the simulated portfolio Sharpe 0.686 -> 0.552 (scripts/audit/p3/nature_move_impact.py). Turn it ON only with a
# mitigation for the selection engine; the code path is otherwise inert. A kill switch in the registry sense: it is read at call time by classify_utils.
RF_OPEN_ENDED_ARTICLE_GUARD_ENABLED: bool = False
# FND-0459 (2026-11-28): derive_credit_quality also reads the high-yield name token written without a space ('highyield'). OFF by owner order: the selection freeze holds until
# the R6 verdict is recorded on FND-0438. Replayed read-only on the live store it moves 2 Renta Fija Flexible funds from Mixed to High Yield (1 active, not held on 2026-11-27), which brings
# that fund under the Defensiva high-yield exclusion of P3. Read at call time by classify_utils; it takes effect at the next P1 pass after it is turned ON. Rollback = False.
# ON by owner order 2026-11-30 ('Execute recommendation 2': P3 inputs may change before R6; the R6 reading records it, FND-0438 log).
CREDIT_QUALITY_HIGHYIELD_TOKEN_ENABLED: bool = True
# FND-0458 (2026-11-28): detect_kid_format (proyecto1/core/cost_format_router.py) also counts the English UCITS cost signals 'ongoing charges' and 'one-off charges'. OFF by owner order
# (selection freeze until the R6 verdict on FND-0438). Replayed read-only on the stored texts: 70 documents UNKNOWN -> UCITS_KIID (68 of the 71 active OK funds of the ticket), no other
# format changes and no PRIIPs KID flips. It reaches the stored cost attributes only through the cost recompute (scripts/launch/p1_cost_recompute.py) or a re-download, not a plain P1
# pass, and those attributes are P3 cost inputs. Rollback = False.
# ON by owner order 2026-11-30 (as above); the stored attributes follow after the cost recompute.
KID_FORMAT_EN_UCITS_COST_SIGNALS_ENABLED: bool = True
# FND-0462 (1) (2026-11-28): Liquidity_Profile is filled with the DEALING FREQUENCY read from the KIID (Daily / Weekly / Bi-Weekly / Monthly) instead of the legacy
# settlement code (T0..T10+). Replayed read-only on the 2,943 active texts: the 201 'T5' funds read Daily, 4 funds Weekly, the rest Daily or not stated; where nothing is
# stated the stored value stays (COALESCE). Neither P2 nor P3 reads the column. ON by owner order 2026-11-28 ('Flip T5'): takes effect at the next P1 pass. Read at call time by kiid_parser. Rollback = False
# (values already written stay until a re-run).
KIID_DEALING_FREQUENCY_ENABLED: bool = True
# FND-0460 (2026-11-30): Derivatives_Usage is the PURPOSE the KIID states (None / Hedging Only / Investment / Both), read from the sentence that mentions the derivatives
# (kiid_parser._detect_derivatives_purpose); no purpose stated = NULL. OFF = the legacy YES / NO / LIMITED detector, YES mapped to a purpose chosen from Fund_Nature
# (classify_utils MIG-3) and 'None' stored when nothing was detected (pipeline default, against P#10). Neither P2 nor P3 reads the column. ON by owner order 2026-11-30
# ('Execute recommendation 1'). New values reach the stored rows at the next P1 pass; the stored imputed values are cleared only by the one-shot replay
# scripts/mig/fondos/fnd0460_derivatives_usage_replay.py (COALESCE never clears). Read at call time by kiid_parser and pipeline. Rollback = False (values already written stay).
DERIVATIVES_USAGE_PURPOSE_TEXT_ENABLED: bool = True
# FND-0325 (2026-12-05): Hedging_Policy retraction. A stored 'Hedged' that no current signal supports (KIID text, name, characterizer, DB factsheet class name) is cleared
# (writer 'ow'), then the existing rules run as for a new fund. Root cause: COALESCE never writes NULL, so the July precision fixes (FIX-HEDGCCY-1, FIX-HEDGE-5) left
# labels that no rule produces any more (replay 2026-12-05: 53 retractions, 3 name-marker additions). The same switch turns on three pattern fixes of the persisted
# derivation (H ACC/INC/DIST only as the class tail, the HEDGE marker, the Spanish cash-position guard). Fail-safe: WRONG_DOC, a KIID text under
# HEDGING_RETRACT_MIN_KIID_CHARS or a factsheet read error keeps the stored value. Read at call time by kiid_parser and pipeline. ON by owner order 2026-12-05
# (list-limited P1 pass of the 56 replayed ISINs; the 7 retractions without a document signal accepted). Permanent rule. Rollback = False (values already cleared stay).
HEDGING_RETRACTION_ENABLED: bool = True
# Shortest KIID text a retraction may rest on. Measured 2026-12-05: the shortest in-universe text has 4,448 characters, the shortest retraction candidate 13,669, none of
# 2,937 is under 2,000; a shorter text is a truncated extraction, not evidence of absence.
HEDGING_RETRACT_MIN_KIID_CHARS: int = 2000
# FND-0325 S7 (2026-12-12): the share class's own hedge token in its NAME ("A EURHDG ACC", "EURH AC", "EUR HD ACC", "USDH INC", "(EURHDG)": the FND-0243 token,
# classify_utils.detect_hedged_class_currency_from_name, one currency only) sets Hedging_Policy 'Hedged' FIRST, before the KIID text. Root cause: the name
# patterns need a word boundary before HDG/HEDGED, which "EURHDG" has not (R-5), so 88 active EUR classes with the token were stored NULL (45) or 'Unhedged'
# (43); and the KIID text that "wins" over the name for 13 of them describes the PORTFOLIO against its base currency ("hedging approach: typically unhedged"),
# a risk boilerplate ("a hedged or unhedged currency class") or the investor compensation scheme ("no está cubierta por el plan de compensación"), never
# the class's own hedge. shared/fx_exposure counts a EUR class not stored Hedged as exposed, so the S4 factsheet fallback would count them. ON by owner
# order 2026-12-12 with S2 + S4 (it changes fx_exposure, a selection input inside the R6 window: FND-0438 freeze exception log 3735). Read at call time
# by kiid_parser (parse_kiid_generic PASO 7 and derive_hedging_policy, so the cycle report's drift check, M1 and the retraction agree). Rollback = False.
HEDGING_CLASS_TOKEN_ENABLED: bool = True
# FND-0325 S2 (2026-12-08): Asset_Currency class-tail guard. The name detector masks an ISO code that only the share-class tail follows (distribution tokens plus at
# most one class code: "EUR AC", "(EUR) INC", "USD INV ACC", a bare "EUR" at the end; classify_utils._acy_mask_class_tail): that code is the class currency, not
# the portfolio's (owner 2026-12-08: Asset_Currency is EFFECTIVE). The same switch retracts a stored value that only the unguarded detector reproduces
# (classify_utils.decide_asset_currency_retraction, writer 'ow', ingestion_log ACY_RETRACT); WRONG_DOC and a KIID text under HEDGING_RETRACT_MIN_KIID_CHARS keep it.
# ON by owner order 2026-12-12 (FND-0325 log 3731; FND-0438 freeze exception log 3735), flipped together with S4 + S7. Read at call time by classify_utils and pipeline.
ASSET_CURRENCY_CLASS_TAIL_ENABLED: bool = True
# FND-0325 S4 (2026-12-08, option A by owner order): the DB factsheet fallback of Asset_Currency (M2). It acts ONLY where the KIID / name primary gives nothing (NULL
# effective value, or a stored value this tier wrote) and never on WRONG_DOC. The breakdown is read from an UNHEDGED class of the fund's family (stored 'Unhedged',
# no hedge token in its name; the class itself first): before the class hedge by construction. Rule = the S3 truth's own (doc/backlog/HANDOFF_FND0325.md):
# top known currency share of the edition >= ASSET_CURRENCY_FACTSHEET_SINGLE_SHARE -> that ISO code, else 'MCY'. Source 'factsheet'; a stored factsheet value with no
# usable edition is kept with DQ WARN ACY_FACTSHEET_RETAINED (no silent revert). No threshold was fitted: the S3 NAV truth measured the class-hedge base currency
# (not valid for calibration); the check on the 110 sealed pair families found hedged and unhedged siblings printing the same breakdown in 89 of 92, and the
# unhedged-class label agreeing with 9 of the 10 decided look-through pairs. ON by owner order 2026-12-12 with S2 + S7; read at call time by pipeline._acy_factsheet_context.
ASSET_CURRENCY_FACTSHEET_ENABLED: bool = True
ASSET_CURRENCY_FACTSHEET_SINGLE_SHARE: float = 0.70
ASSET_CURRENCY_FACTSHEET_MIN_EDITIONS: int = 1      # owner 2026-12-08 (decision 4): min_consecutive_editions = 1
# FND-0325 fixes of 2026-12-15 (owner order: built OFF; ON only with his sign-off AND a new freeze exception on FND-0438). Measured on the 2026-12-15 FX audit
# (return signature + sibling test as truth, out/audit/fnd0325_fx_fixes/; classify_utils.acy_factsheet_coherent holds the numbers):
# (a) COHERENCE: a factsheet value the fund's own geography edition contradicts is not written and a stored factsheet one is cleared: EUR printed for an
#     equity fund with < EUR_MIN_EUROPE of its geography in Europe (the class currency: Fundsmith), or a non-European currency printed for a non-equity fund
#     with >= FOREIGN_MAX_EUROPE in Europe (hedged inside: Helium LU1112771503). DQ INFO ACY_FACTSHEET_INCOHERENT.
# (b) NULL_POLICY: a class with Hedging_Policy NULL and no hedge token or abbreviation (classify_utils.ACY_HEDGE_ABBREV_RX) reads its OWN currency edition,
#     only with a geography edition, and its fill always passes the check of (a) even while (a) is OFF.
# ON by owner order 2026-12-16 (sign-off + FND-0438 freeze exception), so the 2026-12-25 cycle (P1, then the stale fx family in P2) and the January
# DRAFT use the corrected currencies. Replay of 2026-12-15 (out/audit/fnd0325_fx_fixes/replay_summary.json): 173 filled, 38 cleared; by the sibling
# test 1 wrong fill (LU2034656020) and 3 wrong clears; the builder keeps the 30 % non-EUR budget (FX_EXPOSURE_CONSTRAINT_ENABLED).
ASSET_CURRENCY_FACTSHEET_COHERENCE_ENABLED: bool = True
ASSET_CURRENCY_FACTSHEET_NULL_POLICY_ENABLED: bool = True
ASSET_CURRENCY_FACTSHEET_EUR_MIN_EUROPE: float = 0.40
ASSET_CURRENCY_FACTSHEET_FOREIGN_MAX_EUROPE: float = 0.60
# FND-0456 (2026-11-28), two switches, both OFF by owner order until the R6 verdict on FND-0438:
# - P1_DQ_SIGNAL_DETAIL_ROWS_ENABLED: P1 writes the two quality signals it now loses as fund_data_quality_issues rows: a low-confidence nature
#   (today only an ingestion_log row) and the SRRI LOW_CONFLICT base level (today a WARN flag with no detail row). It moves Data_Quality_Flag
#   OK -> WARN for the funds with a low-confidence nature (35 on 2026-11-27). Nothing in P3 reads either today.
# - P3_REPORT_P1_QUALITY_ENABLED: the monthly report (1_Cartera) gains a last column saying why a held fund's P1 quality is doubtful
#   (shared/p1_quality.py). Report only (owner ruling 2026-11-28): it never gates, ranks or excludes a fund.
# Both ON by owner order 2026-11-30 ('Execute recommendation 2'): the rows appear at the next P1 pass, the column at the next report.
P1_DQ_SIGNAL_DETAIL_ROWS_ENABLED: bool = True
P3_REPORT_P1_QUALITY_ENABLED: bool = True
DATA_SUSPECT_MIN_DEV: float = 50.0
# MIN_FLAGGED_METRICS 8 -> 4 -> 2 (owner orders 2026-11-08, WS3 recalibration). The 8 came from raw alarm counts; measured on the live panel with ADEQUATE samples only, the most any fund had was 5, so 8 never fired.
# The 4 was set while stale regime rows were still stored; after the FND-0401 cleanup (applied 2026-11-08) the live panel has 2 funds with an adequate extreme metric: ES0116848013 with 2 and IE00B3L10570 with 1, so 4 would be dead code.
# 2 is PROVISIONAL, not a measured precision. The unit counted is a QUANTITY (metric + horizon; the nominal and real variants and the versions are one, `data_suspect.quantity_of`, owner order 2026-11-08: the two keys of
# ES0116848013 were the nominal and real sortino of crisis_2022). Correlated quantities with different names (Sharpe and Sortino of one horizon) still count apart: WS3 (FND-0395) refines that and labels the precision
# before the rule can open an incident. Nothing reads the predicate while DATA_SUSPECT_ENABLED is False.
DATA_SUSPECT_MIN_FLAGGED_METRICS: int = 2
# Verified-genuine exemptions of the suspicion predicate (FND-0394, plan G-08 / A4 #4, owner order 2026-11-09; shared/data_exemption.py). An entry withdraws the SUSPICION of named quantities ('metric|horizon') of one fund and its
# family after a human verified them as real: ticket with the evidence, since/until (at most 180 days), reason, evidence. It warns DATA_SUSPECT_EXEMPTION_WARN_DAYS before it expires, then exempts ONE more P3 build (exemption_grace),
# then lapses. NAV-level flags are never exempted. Nothing reads the predicate while DATA_SUSPECT_ENABLED is False.
# Degenerate ratios (owner order 2026-11-09, FND-0404 / FND-0394; shared/data_suspect.py `degenerate_mask`): a Sharpe / Sortino / return-to-volatility figure whose OWN volatility denominator is below this floor (annualised) is arithmetic on a near-zero
# denominator, not evidence of a data defect, so it does not count for the DEVIATION or INTEGRITY tier. Generic: it reads the denominator the fund actually has, never the fund's nature or name. 0.005 = the first ESMA/SRRI boundary of
# proyecto2/src/calculations/srri.py (volatility < 0.5% is risk class 1), the volatility under which a risk class cannot even tell funds apart. Measured on the live panel 2026-11-09: of the 153 adequate ratio rows at |z| >= 20, 150 sit under
# this floor (Monetario 41 funds, short-term bond 11, flexible bond 3, mixed 2); the 3 above it are ES0116848013 (genuine, exempt) and one flexible-bond row. 0 = the rule is off.
DATA_SUSPECT_LOW_VOL_FLOOR: float = 0.005
DATA_SUSPECT_EXEMPTION_WARN_DAYS: int = 7
DATA_SUSPECT_EXEMPTIONS: dict = {
    "ES0116848013": {"ap": "FND-0403", "since": "2026-11-08", "until": "2027-05-07",
                     "quantities": ["sortino|crisis_2022"],
                     "reason": "a real +75.7% year in 2022 (verified GENUINE), so its crisis_2022 risk-adjusted ratios are extreme without being a defect",
                     "evidence": "FND-0403: Morningstar, Finect and the manager's own web (renta4gestora.com) show the stored NAV: 20.822 -> 36.594 in 2022 (+75.7%), last NAV 30.786 on 2026-11-05, YTD -11.6%"},
}
DATA_SUSPECT_SMALL_SAMPLE_PERCENTILE: float = 10.0
DATA_SUSPECT_SMALL_SAMPLE_FRACTION: float = 0.5
# Mínimo de observaciones para métricas de persistencia del alpha (≥7 años)
MIN_NAV_PERSIST: int = 84

# Ventanas de crisis históricas (nombre -> (inicio, fin) inclusive)
CRISIS_WINDOWS: dict = {
    "crisis_2008": ("2007-10-01", "2009-03-31"),
    "crisis_2011": ("2010-12-01", "2012-07-31"),
    "crisis_2020": ("2020-02-01", "2020-04-30"),
    "crisis_2022": ("2021-11-01", "2022-10-31"),
}

# Horizontes rolling en meses (para slice automático)
ROLLING_WINDOWS: dict = {
    "rolling_1y":   12,
    "rolling_2y":   24,   # v26: gap genuino entre 1y y 3y — serie completa en fund_metric_timeseries
    "rolling_3y":   36,
    "rolling_5y":   60,
    "rolling_10y": 120,
}

# FND-0427 (selection-quality package I, owner rule A, 2026-11-15): a rolling_Ny value is written only when the fund's history really covers N years.
# Before it, the rolling loop and the rolling timeseries gated a window on MIN_NAV_ROWS alone, so a 3-year-old fund stored a rolling_10y equal to its
# since-inception value (1,149 rolling_5y / rolling_10y rows under 90% of their window on 2026-11-15). `returns.window_coverage_ok` has two conditions:
# (a) span: the first NAV is at most `end - horizon + ROLLING_WINDOW_COVERAGE_TOLERANCE_DAYS` (35 days absorb the last monthly close; the 21 / 35 / 60 day
# choices purge 1,555 / 1,553 / 1,510 rows, so the value is not a sensitive one); (b) continuity: `shared.nav_continuity` with the existing
# P3_FUND_NAV_MIN_COVERAGE / P3_FUND_NAV_MAX_GAP_RUN_MONTHS over the window's own span. A P2 bundle flag on the risk, rolling and momentum families: turning it ON
# recomputes them for EVERY fund, so it is flipped together with the CALC_VERSION bump in the owner-ordered recompute (never on its own). OFF = the legacy gate.
# Rollback = switch OFF and another recompute; the stale rows of a failing window are DELETED by the run (not left behind).
# FND-0428: the monthly report recomputes its headline returns (YTD, 1 year, since inception nominal) from the NAV with an independent
# implementation (shared/report_reconciliation.py) and refuses to build when one differs by more than the tolerance on IDENTICAL definitions.
# Measured 2026-11-15: 544 claims on 272 funds, 0 mismatches. Read-only on the data; OFF skips the gate, never the columns.
REPORT_RECONCILIATION_ENABLED: bool = True
REPORT_RECONCILIATION_TOLERANCE_BP: float = 5.0
ROLLING_WINDOW_COVERAGE_ENABLED: bool = True      # ON with CALC_VERSION 20261116 (owner order 2026-11-16, FND-0427)
ROLLING_WINDOW_COVERAGE_TOLERANCE_DAYS: int = 35
# FND-0443: a window the coverage rule rejects ENTIRELY produces no row, so the rolling prune (FND-0301) never reached it and its older partial-window points
# stayed in gold.fund_metric_timeseries (the WINDOW_FISHER_IDENTITY failure of the audit, 904 funds on 2026-11-27). ON = the pruner receives the rejected
# windows and deletes their old rows. ON since 2026-11-27 (owner order): the next P2 run recomputes the rolling family (the bundle flag) and DELETES the leftovers;
# census that day: 446,655 rows in 1,148 funds, exported to out/audit/fnd0443_export_20261127/rows_to_delete.parquet. The audit rule TIMESERIES_WINDOW_COVERAGE
# runs while this is ON. Rollback = False stops further deletions; deleted rows come back only from the export.
ROLLING_UNCOVERED_PRUNE_ENABLED: bool = True
# FND-0438 audit 1 (owner order 2026-12-13): a fund P2 recomputes keeps no fund_metrics row that the run did not produce, for every family (metrics_writer.sweep_unproduced inside the per-fund
# transaction, sweep_category_signals after the category snapshot). Measured that day: 5,402 leftovers in 761 recomputed funds, 345 of them read by the P3 scorer. A family whose GLOBAL input is missing
# (no CPI, no macro factors, no FX series, no regime history, no daily NAV) is not swept: an outage never deletes. Rollback = False stops the deletions; a deleted row comes back with a recompute.
P2_STALE_ROW_SWEEP_ENABLED: bool = True
# The deterministic data-quality gate at the end of a full P2 run, before the matviews (shared/p2_dq_gate.py: rules a, b1, b2, b3, c1, c2). OFF = not run. SHADOW = the whole result goes to the log and to
# p2_pipeline_log (step DQ_GATE), the run is not affected. ENFORCE = a HARD finding (a, c1, c2) fails the run: status ERROR and no matview refresh. b1 / b2 / b3 never fail a run.
P2_DQ_GATE_MODE: str = "SHADOW"
P2_DQ_MASS_CONTINUOUS: float = 0.10       # b1: measured 2026-12-13 on 279 continuous groups: p99 2.9 %, maximum 8.9 %
P2_DQ_MASS_FRACTION: float = 0.25         # b2: ranks and fractions; the legitimate groups are named in p2_dq_gate.MASS_ALLOWLIST

# FND-0426 (selection-quality package I): the `ytd` horizon documented in SCHEMA_REFERENCE had no producer. `returns.ytd_return` is the cumulative (never annualized)
# nominal and real return since the last NAV on or before the prior Dec 31, which must lie within YTD_BASE_MAX_STALENESS_BDAYS business days of it (else no row); a fund
# whose first NAV is in the current year gets the return since its first NAV under metric_version 'ytd_partial'. Written as metric `return_cum`, horizon `ytd` by the risk
# family. A P2 bundle flag on that family (new rows for every fund on the next recompute); OFF = nothing is written.
YTD_METRIC_ENABLED: bool = True      # ON with CALC_VERSION 20261116 (owner order 2026-11-16, FND-0426)
YTD_BASE_MAX_STALENESS_BDAYS: int = 5

# FND-0492 A1 (owner order 2026-12-12, S3): `rolling_1y` drops its base NAV (trailing_window: date > last - 12 months), so the report's "1A" return spans 11 monthly
# returns, often from an intra-month last NAV. `returns.closed_month_window` is the 12-month return between two CLOSED calendar month-ends exactly 12 months apart
# (both rows required; a fund with fewer than 12 closed months gets no row). Written as metric `return_cum`, horizon `trailing_12m_closed` (nominal and real) by the risk
# family; a P2 bundle flag on that family. REPORT ONLY: no scorer, builder or PIT input reads it, and the data-suspect panel leaves it out (REPORT_ONLY_HORIZONS), so it
# cannot change the selection; `trailing_window`, momentum and the PIT stay byte-identical. OFF = nothing is written (the report then shows N/D and the span gate refuses).
CLOSED_MONTH_12M_ENABLED: bool = True
CLOSED_MONTH_12M_HORIZON: str = "trailing_12m_closed"
# FND-0438 2b (package January model, owner ruling 2026-12-12, log 3789): every trailing window runs between two CLOSED calendar month-ends exactly N months apart,
# both included (shared/closed_month.py): rolling_Ny of fund_metrics and of fund_metric_timeseries, momentum_1y / _3y, and the trailing metrics of the PIT.
# Before it a window dropped its base month (N - 1 monthly returns) and could end in an open month. A fund without the base close has no value, never a shorter
# window. ON also writes `return_cum` over 1 / 3 / 6 closed months and shows them in the report next to the 3Y / 5Y annualised returns (T3). A P2 bundle flag of the
# risk, rolling and momentum families: flip it ONLY with a CALC_VERSION bump and the full P2 recompute. No live score input reads a rolling window (momentum_rank is a
# since-inception percentile); the one coupling is the data-suspicion panel. The audit mirrors the switch. OFF = the old windows, bit for bit.
TRAILING_WINDOW_CLOSED_MONTH_ENABLED: bool = True      # ON with CALC_VERSION 20261213 (owner ruling 2026-12-12, FND-0438 log 3789)
CLOSED_MONTH_SHORT_HORIZONS: dict = {"trailing_1m_closed": 1, "trailing_3m_closed": 3, "trailing_6m_closed": 6}
# Horizons stored for the report only: never a selection input. The data-suspect panel (shared/data_suspect.load_panel) excludes them, because the closed 12-month
# return is the same quantity as return_ann|rolling_1y and counting it would add a quantity to a fund's deviation count.
REPORT_ONLY_HORIZONS: tuple = (CLOSED_MONTH_12M_HORIZON, *CLOSED_MONTH_SHORT_HORIZONS)
# FND-0492 G1 (owner ruling 2026-12-12): the report's net-of-fees 12-month estimate (shared/fee_scales.net_estimate_12m). The one-off entry and exit fees are
# amortised over H = 12 months. The DB custody / platform rate is not stored: None = unknown (FND-0438 D1 pending), counted as 0 and every net figure carries
# NET_ESTIMATE_PROVISIONAL_LABEL. Setting the real annual rate (a ratio) here, once the owner logs it on FND-0438, relabels the figures with one report rerun.
NET_ESTIMATE_FEE_AMORTISATION_MONTHS: int = 12
NET_ESTIMATE_DB_CUSTODY_ANNUAL = None          # Optional[float], a ratio (0.002 = 0.20 % a year)
NET_ESTIMATE_PROVISIONAL_LABEL: str = "PROVISIONAL, sin custodia DB (pendiente D1)"

# ============================================================
# Parámetros horizonte corto (P2 daily-NAV) — v24
# ============================================================
# Ventanas en días bursátiles (~21/día). Separadas de ROLLING_WINDOWS
# (que son meses) para evitar confusión. El pipeline P2 itera estas
# sobre fund_nav_daily, NO sobre fund_nav_monthly.
SHORT_WINDOWS: dict[str, int] = {
    "rolling_1m":  21,   # ~1 mes bursátil
    "rolling_3m":  63,   # ~3 meses bursátiles
    "rolling_6m": 126,   # ~6 meses bursátiles
}

# Observaciones mínimas por horizonte corto (días NAV).
# Más permisivos que MIN_NAV_ROWS (12) porque la serie es diaria.
# rolling_1m: ≥15 días (vacaciones reducen disponibilidad)
# rolling_3m: ≥45 días; rolling_6m: ≥90 días.
SHORT_WINDOW_MIN_OBS: dict[str, int] = {
    "rolling_1m":  15,
    "rolling_3m":  45,
    "rolling_6m":  90,
}

# FND-0498 (owner go 2026-12-20, R6 acceleration core fix 2): a Saturday / Sunday row of fund_nav_daily whose NAV equals the row before it (a source carrying
# Friday forward) is dropped when the daily series is read (shared/nav_weekend_repeat.py; P2 load_nav_daily and the PIT daily chunks); a genuine weekend price
# and every weekday row are kept, nothing is deleted from the table. Live census 2026-12-20: 130,608 weekend rows in 112 funds, 130,427 of them repeats and
# 181 genuine; short_liquidity_flag changes for 102 funds (43 in the universe), and 29 universe funds fall from above 0.20 (short gates skipped) to 0.20 or
# less, 18 of which then fail a short gate in at least one sub-portfolio; none is held by PRODUCTION or the newest DRAFTs. A P2 bundle flag (short family,
# proyecto2/src/utils/family_versions.FLAG_FAMILIES): flipping it recomputes that family on the next P2 run. Rollback = False (and the short family recomputes).
NAV_DAILY_WEEKEND_REPEAT_DROP_ENABLED: bool = True

# Versión de métrica para la serie corta diaria — separa 'd1' de 'v1'
# (mensual) en fund_metrics. Nunca mezclar en queries sin filtrar por esta.
METRIC_VERSION_SHORT: str = "d1"

# Umbral de iliquidez: fracción de retornos diarios cero/repetidos por
# encima de la cual la volatilidad diaria no es de confianza.
LIQUIDITY_FLAG_THRESHOLD: float = 0.20   # >20% días sin movimiento → ilíquido

# ============================================================
# P2 — Umbrales de negocio centralizados (P0 canonicalización, 2026-09-14)
# ============================================================
# Antes vivían como constantes de módulo duplicadas/no auditables en cada
# fichero de src/calculations/ — sin índice único, mismo patrón de riesgo
# que causó la divergencia de fórmula de sortino (una copia editada, las
# demás no). MIN_PEERS en particular estaba triplicado con el mismo valor
# en momentum.py y dos veces literal en run_pipeline.py — ahora una sola
# fuente. Numérico/epsilon guards (ej. abs(x) < 1e-6) permanecen inline:
# no son decisiones de negocio, son estabilidad de punto flotante.

MIN_PEERS: int = 5   # mínimo de fondos en la categoría para percentiles (momentum, alerts)

MACRO_OLS_MIN_OBS: int = 60                    # mínimo meses solapados NAV+macro para el OLS
MACRO_OLS_PER_FUND_MIN_COVERAGE: float = 0.85  # cobertura mínima por-fondo de cada factor
MACRO_VIF_THRESHOLD: float = 10.0              # eliminar factores con VIF > umbral
# FND-0176: a factor with a run of >= this many consecutive exact zeros inside a fund's estimation window is
# degenerate (a stale/zero-filled series, e.g. m2_global_yoy 2021-07..2026-02) and is dropped from that OLS.
# Exempt: MACRO_ZERO_RUN_EXEMPT_PREFIXES (rate-change factors are legitimately flat: d_rate_eu has a 41-month zero run).
MACRO_FACTOR_MAX_ZERO_RUN: int = 12
MACRO_ZERO_RUN_EXEMPT_PREFIXES: tuple = ("d_rate_",)
# FND-0208: numerical-stability guards around the macro OLS (shared/dq_guards.py).
# Pre-OLS: Belsley-Kuh-Welsch condition index of the unit-scaled design (intercept included); while it exceeds
# this level the most collinear factor is dropped for that fund (even a VIF force-keep one). 30 = BKW "severe".
MACRO_OLS_MAX_CONDITION_INDEX: float = 30.0
# Post-OLS circuit breaker: a beta with |beta| above this (or non-finite) is written as NULL, not as a value.
# Also the plausibility limit counted by scripts/audit/p2/beta_shift_audit.py (FND-0176 saw 600-1,100).
MACRO_BETA_PLAUSIBLE_MAX: float = 5.0
# FND-0234: scales of three derived P2 metrics, named once so the producer and the audit's plausibility bound cannot drift.
# energy_sensitivity_pct = beta_oil * ENERGY_SCENARIO_SHOCK (a +25% WTI scenario); hy_spread_sensitivity_pct = beta_spread_hy *
# HY_SPREAD_SCENARIO_SHOCK (+300 bp); both are SIGNED return impacts, bounded by MACRO_BETA_PLAUSIBLE_MAX x the shock (the beta
# circuit breaker nulls anything larger). fx_contribution_pct = fx_ann / total_ann clamped to +-FX_CONTRIBUTION_PCT_CLAMP.
# Each shock is in its FACTOR's units (FND-0481): oil_yoy is pct_change(12) * 100, so +25 % WTI is 25.0 (it was 0.25, 100x
# too small); spread_hy is a level in percent, so +300 bp is 3.0. The product is a fractional return impact for both.
ENERGY_SCENARIO_SHOCK: float = 25.0
HY_SPREAD_SCENARIO_SHOCK: float = 3.0
FX_CONTRIBUTION_PCT_CLAMP: float = 5.0

# ---- P2 recompute bundle (FND-0196, FND-0226, FND-0200, FND-0202), ACTIVE since 2026-10-04 ------------------------------
# Four corrections that CHANGE stored metric values, switched on TOGETHER for ONE full P2 recompute (CALC_VERSION 20261004).
# Until that recompute has run, the stored metrics are still the old ones. The input fingerprint includes the enabled flags
# (utils/fingerprint.effective_calc_version), so the first run recomputes every fund by itself. ROLLBACK: set the flags back
# to False and bump CALC_VERSION again (another full run); the legacy code paths stay in place for that.
#   MACRO_VIF_ITERATIVE_ENABLED  FND-0196  macro OLS: iterative VIF (drop one factor at a time) with the options below,
#                                          instead of dropping every factor over the threshold in one pass (which removed
#                                          both members of a collinear pair, e.g. spread_hy / spread_ig, corr 0.91)
#   MACRO_FACTOR_CLEAN_ENABLED   FND-0226  macro factors: a non-positive CPI index level is missing (series_macro CN has
#                                          14 zeros) and +/-inf cells become NaN
#   PERSISTENCE_FIRST_LAST_NAV_ENABLED  FND-0200  peer return in a window from the FIRST and LAST NAV (was MIN / MAX)
#   CAPTURE_MONTH_END_ENABLED    FND-0202  capture ratios: fund and peers on a month-end grid, 1-month returns only
MACRO_VIF_ITERATIVE_ENABLED: bool = True
MACRO_FACTOR_CLEAN_ENABLED: bool = True
PERSISTENCE_FIRST_LAST_NAV_ENABLED: bool = True
CAPTURE_MONTH_END_ENABLED: bool = True
# FND-0255: PERFORMANCE ONLY, results are equivalent (capture bit-identical; persistence's category mean in a different summation order). One NAV panel per nature per
# run instead of a database read + EUR conversion per fund (capture) and per rolling window per fund (persistence). Deliberately NOT in P2_BUNDLE_FLAGS: it must
# not change any fingerprint, so enabling it recomputes nothing. OFF = the legacy per-fund queries.
PEER_PANEL_CACHE_ENABLED: bool = True
P2_BUNDLE_FLAGS: tuple = ("MACRO_VIF_ITERATIVE_ENABLED", "MACRO_FACTOR_CLEAN_ENABLED",
                          "PERSISTENCE_FIRST_LAST_NAV_ENABLED", "CAPTURE_MONTH_END_ENABLED",
                          "ANNUALIZATION_INTERVAL_ENABLED", "DEFLATION_MONTH_ALIGN_ENABLED",
                          "SORTINO_MIN_DOWNSIDE_COUNT_ENABLED", "FX_CONTRIBUTION_EUR_VIEW_ENABLED",
                          "EUR_NAV_CONVERSION_ENABLED", "ANNUALIZATION_BY_DATES_ENABLED",
                          "NAV_MONTH_END_ALIGN_ENABLED", "ROLLING_WINDOW_COVERAGE_ENABLED", "YTD_METRIC_ENABLED", "ROLLING_UNCOVERED_PRUNE_ENABLED",
                          "SHARPE_RF_PERIOD_MEAN_ENABLED",
                          # FND-0325 (2026-12-12): P1 Asset_Currency / Hedging_Policy inputs of the fx family (currency_factor reads both). P2's cache key does not
                          # read fund_master, so without these the stored fx_contribution_ann would keep the old attributes after the owner's flip and P3's
                          # fx_view_canary would refuse. While they are OFF nothing changes; ON stales the fx family only (utils/family_versions.FLAG_FAMILIES).
                          "ASSET_CURRENCY_CLASS_TAIL_ENABLED", "ASSET_CURRENCY_FACTSHEET_ENABLED", "HEDGING_CLASS_TOKEN_ENABLED",
                          "ASSET_CURRENCY_FACTSHEET_COHERENCE_ENABLED", "ASSET_CURRENCY_FACTSHEET_NULL_POLICY_ENABLED",   # FND-0325 fixes (a), (b)
                          "CLOSED_MONTH_12M_ENABLED",   # FND-0492 A1: the report-only trailing_12m_closed horizon of the risk family
                          "TRAILING_WINDOW_CLOSED_MONTH_ENABLED",   # FND-0438 2b: the closed-month window of the risk, rolling and momentum families
                          "NAV_DAILY_WEEKEND_REPEAT_DROP_ENABLED")   # FND-0498: weekend repeats of the daily NAV, short family only
# FND-0240: annualise a NAV window over its INTERVALS (N points span N - 1 periods) instead of its points. OFF = the stored
# convention (years = N / 12), bit-for-bit. ON changes the stored return_ann / sharpe / sortino of the risk family and the
# rolling timeseries: about +0.5 pp on rolling_1y, -1.2 pp on the crisis windows, +0.04 pp since inception -- and nothing in the
# P3 portfolio (Spearman 1.0000 of the scores, same top 10, measured 2026-10-06). The audit mirrors the convention through
# shared/annualization.py. FLIP ONLY TOGETHER WITH THE RECOMPUTE of the families it touches (utils/family_versions.FLAG_FAMILIES:
# risk, rolling): until then the stored values keep the old convention and the audit's nominal/Fisher identities report the gap.
ANNUALIZATION_INTERVAL_ENABLED: bool = True
# FND-0253: annualise by DATES, not by rows. A NAV series with missing months was treated as consecutive: horizon understated, return_ann
# inflated (LU1663960000: 35 rows over 104 months, stored 20.9% vs 6.5% by dates), vol mixing multi-month returns as monthly. ON = the horizon is
# the dense-equivalent number of points of the first..last calendar month (through the SAME years_spanned, so every existing convention is
# kept), k-month returns enter the vol as k-month returns, one-month statistics use one-month returns only. A DENSE series is bit-identical;
# only the funds with an internal gap move (5 of 2,933 active funds on 2026-10-11). OFF = the stored convention. The audit and the PIT mirror
# it through shared/annualization.py. ON since 2026-10-11 (owner decision; it shipped OFF in 7a679ca / e73794b), flipped TOGETHER WITH the
# CALC_VERSION bump (20261011) and the full P2 recompute of the families it touches (utils/family_versions.FLAG_FAMILIES: risk, rolling,
# regime, persistence). Measured before the flip on the production code over 2,950 active funds: 2,871 bit-identical, 5 moved (the funds
# with an internal NAV gap). Rolling back means setting it to False AND recomputing again: the stored values follow the convention they
# were computed under, and the audit's identities would report the gap until then.
ANNUALIZATION_BY_DATES_ENABLED: bool = True
# FND-0300: a monthly NAV dated within 5 days of its calendar month-end (28% of fund_nav_monthly sits on the last BUSINESS day) is labelled
# with the month-end by every reader that feeds a calculation (shared/nav_month_end.py), and persistence windows count whole calendar months.
# Fixes the macro OLS join (~30% of months dropped), stamp-dependent persistence windows and PIT stale ages; the FND-0193 alignment gate
# failed on it (|dSharpe| 0.0126 > 0.01). OFF = the stored raw-date convention, bit-for-bit. ON since 2026-10-19 (owner decision), flipped
# TOGETHER WITH the family epoch 20261019 (utils/family_versions.FAMILY_CALC_OVERRIDES) and the recompute of the families it touches
# (FLAG_FAMILIES: risk, macro, persistence, rolling); the rolling rows dated on the old business-day stamps are removed by the run itself
# (metrics_writer.prune_timeseries, FND-0301). Rolling back means False + another family epoch + recompute.
NAV_MONTH_END_ALIGN_ENABLED: bool = True
# FND-0241: look the CPI up with each MONTHLY NAV's own calendar month-end. OFF = the stored convention (merge_asof backward against
# a CPI stamped on the calendar month-end), under which the 29% of NAVs dated on the last BUSINESS day took the previous month's CPI
# and had real monthly return == nominal. ON changes the stored real series: worst_month real up to ~2 pp (18% of funds > 0.1 pp),
# real vol_ann up to ~0.5 pp, return_ann real up to ~0.3 pp (400-fund sample, 2026-10-07). The audit mirrors it through
# shared/deflation_alignment.py. FLIP ONLY TOGETHER WITH THE RECOMPUTE of the families it touches (utils/family_versions.FLAG_FAMILIES:
# risk, rolling; short_horizon is daily and never aligned): until then the stored values keep the old lookup.
DEFLATION_MONTH_ALIGN_ENABLED: bool = True
# FND-0242: Sortino is NaN when its downside deviation rests on fewer than max(SORTINO_MIN_DOWNSIDE_OBS, ceil(SORTINO_MIN_DOWNSIDE_SHARE * n))
# below-MAR periods (relative SE of the deviation ~ 0.7 / sqrt(k): 35% at k = 4). Replaces nothing: the FND-0075 magnitude floor stays as a
# second guard. Scalar (sortino_ratio) and rolling (_roll_sortino) paths only; the regime path (sortino_ratio_from_returns) is untouched.
# Measured 2026-10-07: removes 0.7% of the stored Sortino values (2.2% of rolling_1y, 11% of Monetario) and the removed ones have median |Sortino|
# 4.3 vs 0.8. FLIP ONLY TOGETHER WITH THE RECOMPUTE of the families it touches (utils/family_versions.FLAG_FAMILIES: risk, rolling).
SORTINO_MIN_DOWNSIDE_COUNT_ENABLED: bool = True
SORTINO_MIN_DOWNSIDE_OBS: int = 3
SORTINO_MIN_DOWNSIDE_SHARE: float = 0.15
# FND-0235: the FX contribution seen by a EUR investor, as a signed annual pp figure. OFF = the stored metric (fx = mean of the log change
# of foreign-units-per-EUR, i.e. the OPPOSITE sign of a EUR investor's contribution, divided into the fund's own-currency return: for the
# 579 of 711 funds in non-EUR share classes the NAV already is in the foreign currency, so the ratio mixes two currency bases; and an
# unstable ratio clamped to +-5). ON: fx_contribution_ann = -(foreign-per-EUR log change) of the ASSET currency (Asset_Currency = EUR means no
# exposure whatever the class currency), the total return is converted to EUR for non-EUR classes, fx_contribution_pct is the ratio to that
# EUR total and is NOT written when |EUR total| < FX_RATIO_MIN_TOTAL_ANN (no fake 0.0), and the P3 scorer applies MULT_FX_MALUS when
# |fx_contribution_ann| > FX_CONTRIBUTION_PP_LIMIT instead of |fx_contribution_pct| > 0.60 (it also stops reading the ratio).
# FX_CONTRIBUTION_PP_LIMIT = 2 pp/yr: ~a third of the 6-7% IPC+M3 target; on 630 exposed funds it flags 24 (the ratio rule flags 38, 10 in common).
# FLIP ONLY TOGETHER WITH THE RECOMPUTE of the 'fx' family (utils/family_versions.FLAG_FAMILIES) and BEFORE the next P3 run.
FX_CONTRIBUTION_EUR_VIEW_ENABLED: bool = True
FX_CONTRIBUTION_PP_LIMIT: float = 0.02
FX_RATIO_MIN_TOTAL_ANN: float = 0.01
# FND-0243: the platform's investor is EUR-domiciled, so every share class is scored on a EUR NAV. ON = readers convert a non-EUR class's
# NAV to EUR with the ECB reference rate (units of currency per EUR) of the SAME date convention as FND-0241: the end-of-period monthly rate
# for monthly NAV, the same business day's rate for daily NAV. MUST equal FX_CONTRIBUTION_EUR_VIEW_ENABLED (owner directive 2026-10-07:
# neither may be enabled alone; P2/P3 refuse to start otherwise), because with a EUR NAV the class-conversion branch of the FX view would
# convert a second time. Rates: series_macro, loaded by macro_discovery --source bce for every currency in EUR_FX_CURRENCIES.
# A P2 bundle flag on ALL metric families: turning it on must recompute EVERY fund, not only the non-EUR ones whose NAV
# fingerprint moves -- the peer-based metrics (capture, persistence) of a EUR fund change too, because its peers are now in EUR.
EUR_NAV_CONVERSION_ENABLED: bool = True
EUR_FX_CURRENCIES: tuple = ("USD", "GBP", "JPY", "CHF")
EUR_FX_MONTHLY_INDICATOR: str = "fx_eom_eur"       # EXR.M.<CCY>.EUR.SP00.E, stamped on the calendar month-end
EUR_FX_DAILY_INDICATOR: str = "fx_d_eur"           # EXR.D.<CCY>.EUR.SP00.A
# FND-0236: per-metric-family calculation versions. OFF = today's behaviour (one global CALC_VERSION and one input hash per
# fund). ON = each of the nine families has its own state row (control.fund_metric_family_state), so a change that touches one
# family (bump FAMILY_CALC_OVERRIDES[family] in utils/family_versions.py) recomputes only that family. Switch-on order:
# owner applies scripts/mig/fondos/migrate_fund_metric_family_state.py --apply, THEN this flag (P2 asserts the table at startup);
# the first run adopts every fund from its legacy hash without recomputing. ROLLBACK: set False -- the next plain run
# recomputes every fund once (the legacy hash column then holds a composite hash), no schema change needed.
FAMILY_VERSIONING_ENABLED: bool = True
# Two-tier overlap policy of the automatic incident capture (shared/backlog_client.report_incident; NORMAS_BACKLOG.md §7,
# owner safeguards S-2 / D-1). OFF = today's behaviour: only the exact (project_code, object_name, 24 h) dedup. ON = before a new
# ticket is opened the incident is compared with the OPEN tickets: HIGH confidence (names an open ticket, or the same object_name
# with text similarity >= BACKLOG_INCIDENT_HIGH_COSINE) is appended to that ticket with a log note saying why; MEDIUM
# (similarity >= BACKLOG_INCIDENT_MEDIUM_COSINE, or the same object_name with a weaker match) opens the new ticket and only
# SUGGESTS the related one. Switch-on gate (D-1): `scripts/gov/backlog/backlog_links_calibration.py --gate` reports ZERO false merges
# on the historical replay and the synthetic fixture (tests/fixtures/backlog_incident_cases.json); attach its report to the ticket.
BACKLOG_INCIDENT_AUTO_APPEND_ENABLED: bool = False
# FND-0246: the family-of-share-classes key. OFF = today's behaviour: (management company, _normalize_name(fund_name)), a ~30-character catalogue string
# whose abbreviations differ between classes of the SAME fund (451 pairs measured by FND-0244), so one fund splits into several families and P3 can put two
# classes of it in one portfolio. ON = (management company, official sub-fund name read from the KIID head, fund_master.official_fund_name); a class whose
# head carries no name (~15% of the active funds) joins the official group of its own catalogue stem ONLY when that stem maps to exactly one official group
# of the same manager, otherwise it keeps its catalogue key -- a missing extraction never splits or merges a family by itself. The key keeps currency words
# (Pictet Short-Term Money Market USD / CHF / JPY are different sub-funds). Switch-on order (owner): migration db/migrations/20261024_fund_master_official_fund_name.sql
# applied and a P1 pass done (the column is filled), THEN scripts/audit/p1/family_key_switch_diff.py read (merges, nature conflicts, P3 de-duplication and
# PRODUCTION effect), THEN this flag, THEN P1_discoverAllFunds.bat (builder + --family-nature-refresh), verify_family_refresh.py exit 0, a P3 DRAFT.
# Rollback = set it back to False and rebuild the families (no DDL). Family ids are re-issued on every builder run either way.
# ON since 2026-10-25 (owner decision), after: (1) the paired point-in-time backtest, key OFF vs ON on the full universe (260 months, same cached scores): Sharpe
# 0.5985 -> 0.6023, max drawdown -15.39% -> -14.93%, turnover +0.7 pp, i.e. neutral out of sample; (2) the read-only replay of the family arbitration under the new
# key: 11 inconsistent families, 5 of them unresolved -> after FND-0310 (the word "short" is not a structural signal), FND-0311 (English "does not have any capital
# guarantee" no longer votes Estructurado; non-adjacent natures of a same-official-name family settled by a >= 0.80 reference class) 7 inconsistent, 7 settled, 0 left;
# (3) scripts/audit/p1/family_key_switch_diff.py read (out/audit/P1/family_key_switch_diff_20261025_001153.*: families 2,880 -> 2,100, 410 merges, 26 splits).
OFFICIAL_NAME_FAMILY_KEY_ENABLED: bool = True
BACKLOG_INCIDENT_HIGH_COSINE: float = 0.70
BACKLOG_INCIDENT_MEDIUM_COSINE: float = 0.45
# Backlog v2 Phase C (FND-0334; PROPUESTA_BACKLOG_V2.md 6.4.1 / 6.4.8): a commit whose `Refs: FND-nnnn` trailer cites a ticket in OPEN or TODO moves it
# to IN_PROGRESS (actor system:sync, the commit as evidence) when scripts/gov/backlog/backlog_sync.py --apply records that commit for the first time. Never
# from BLOCKED or DEFERRED, never backward, never from a mention in the subject; closures stay manual. Owner decision 2026-10-26: forward moves are
# automatic. OFF = the sync still records the commit events and the violations, and moves nothing.
BACKLOG_AUTO_FORWARD_ENABLED: bool = True
# Backlog v3 W2 (FND-0357; owner decision 2026-10-31, doc/especificacion/ACTION_PLAN_BACKLOG_V3.md): an agent:<model> identity opens tickets, moves them (never forcing, reopening or making a
# delivery closure), records links and notes through its OWN database login (role backlog_agent, DSN FONDOS_BACKLOG_PG_DSN_AGENT in the git-ignored .env) with no terminal. The DSN is the real
# gate: without it, or with this switch OFF, every agent write takes the console path exactly as before (a person types the confirmation phrase). Rollback = set it back to False.
BACKLOG_AGENT_WRITES_ENABLED: bool = True
# Backlog v3 W3 (FND-0358; doc/especificacion/ACTION_PLAN_BACKLOG_V3.md): the CEILING of the autopilot (scripts/gov/backlog/backlog_autopilot.py). "OFF" = it only prints what it would do; "SHADOW" = it
# records the MERGE facts and writes ONE note per decision ("would move X to Y, evidence ...") and moves nothing; "ON" = it also makes the two evidence-backed moves through its own database login
# (IN_PROGRESS -> READY_FOR_DEPLOY on a merge that carries `Closes:`, READY_FOR_DEPLOY -> CLOSED as CODE_FIX / DATA_FIX when every condition holds; v3.1 adds REOPEN, UNBLOCK and UNDEFER). A run can
# only LOWER this with --mode. Backlog v3.1 (FND-0355): the ceiling is "ON" and the REAL switch is the database's own mode event (backlog.fn_autopilot_mode(), default SHADOW, set by sp_set_autopilot_mode):
# the effective mode is the lowest of the two, and when the database mode cannot be read (the `events` DDL is not applied) the run is capped at SHADOW. Nothing is written without the login
# backlog_autopilot (FONDOS_BACKLOG_PG_DSN_AUTOPILOT). Rollback = set it back to "SHADOW".
BACKLOG_AUTOPILOT_MODE: str = "ON"
# Backlog v3 W4b slice 2 (FND-0360; owner rule 2026-11-01): whether the autopilot keeps the MODULE groups, the clusters of tickets that change the same module (scripts/gov/backlog/backlog_modules.py, rules in
# shared/backlog_clusters.py). "OFF" = never; "ON" = always; "AUTO" = only while the clusters prove themselves against the OVERLAPS decisions already on record (at least 20 decided pairs inside the clusters,
# precision at least 70 %; recall is reported but never a bar), measured at most once a day. With a sample too small to prove it, AUTO stays off and writes nothing: the system turns itself on once the data
# proves it, with no person involved. Only a person edits this constant. Rollback = set it to "OFF" (the memberships already written are append-only history and stay).
BACKLOG_MODULE_CLUSTERS_MODE: str = "AUTO"
# Backlog v3 O3 (FND-0381): what one MODULE group is. "MODULE" = one group per module, holding the tickets that change it (a ticket sits in as many groups as modules it shares with another; measured 78 % precision
# on 37 decided pairs, 39 % recall); "COMPONENT" = the old unit, the connected components of the shared-module graph, which chain unrelated work into one group (64 % on 22 pairs, the largest group 70 tickets).
# The precision bar above applies to whichever unit is set. Rollback = "COMPONENT" (the memberships already written are append-only history and stay).
BACKLOG_CLUSTER_UNIT: str = "MODULE"
# Backlog v3 W4 (FND-0359; doc/especificacion/ACTION_PLAN_BACKLOG_V3.md): whether a merge that cites tickets puts the OPEN tickets it may affect on notice, with ONE note each appended as the autopilot
# (scripts/gov/backlog/backlog_impact.py, rules in shared/backlog_impact.py). Signals: a confirmed IMPACTS / OVERLAPS link, a text citation of a changed module, and (only while BACKLOG_MODULE_CLUSTERS_MODE has
# proved the facts) TARGET / TOUCHED. Fatigue guard of the NOTES, replayed on the last 45 days: a median of 1 note per merge (2 with the facts on), at most 5 tickets per merge, 1 on the weakest signal, ONE
# note per ticket per run and per 24 h (merges are coalesced), 25 tickets per run, merges older than 2 days never. The same step INVALIDATES the probe status of every affected ticket that is IN_PROGRESS or
# READY_FOR_DEPLOY (no cap): its delivery closure is then blocked by the delivery gate until its closing conditions are re-run and pass after the note (phase `probes`; NORMAS_BACKLOG section 2).
# Rollback = set it to False (notes and invalidation stop together; the gate keeps blocking what is already stale until its probes pass).
BACKLOG_IMPACT_NOTES_ENABLED: bool = True
# Backlog v3.1 (FND-0355; owner decision 2026-11-01, "no console, no click"): how the deploy watcher (scripts/gov/backlog/owner_deploy.py) applies the backlog DDL that master brings. "AUTO" = with no window,
# behind automatic gates (restore point, one transaction per phase, the drift tool must say `no drift`, automatic rollback and an incident ticket on failure; a failure or a missing restore point falls back
# to the approval window for that version). "ASK" = the approval window for every version (the previous behaviour). An unknown value is read as ASK. Rollback of this decision = set it to "ASK".
# 2026-11-02 (owner decision G8, plan Revision 2): ASK for the hours between lifting the master protection (the CI gate went with it) and the LOCAL DDL GATE of FND-0377; 2026-11-03: AUTO again, now behind that gate
# (the backlog's hermetic migration, rollback and acceptance tests on a clean clone of the commit: 587 tests, 6 minutes on the owner's machine). A gate that fails applies nothing and opens an incident; one that cannot run asks a person.
BACKLOG_AUTO_DEPLOY_MODE: str = "AUTO"
# Backlog v3.1 (FND-0363): whether the deploy watcher in AUTO mode also applies step A-2 (`revoke`: removes the direct INSERT/UPDATE privileges of backlog_writer) by itself. OFF by default because it
# changes the security posture of the backlog. ON by the owner's decision of 2026-11-01 (FND-0363): the watcher applies it, with the usual restore point, drift check, rollback and incident, as soon as the
# shadow stage shows 50 non-system transitions since the last direct write (the migrate tool refuses it before that) and nothing else is pending. A failed attempt latches itself off in the watcher's state
# (`revoke_failed`). Rollback of this decision = set it back to False (after the revoke is applied, `migrate_backlog_v2.py --phase revoke --down --apply` gives the privileges back).
BACKLOG_AUTO_REVOKE_ENABLED: bool = True
# Local delivery evidence (plan ACTION_PLAN_BACKLOG_REFACTORING, Revision 2; FND-0375; owner decision 2026-11-02: GitHub is out of the daily loop, no CI, tests run locally). False = a delivery is recognised from a
# PLAIN commit on the first-parent history of master (no merge commit, no pull request) dated at or after BACKLOG_LOCAL_DELIVERY_SINCE, and the `tests_pass` closing condition reads the local test receipt
# (scripts/gov/delivery/delivery_attest.py, shared/delivery_receipt.py) instead of GitHub check runs. True = the GitHub path of Backlog v3 (merge commits; the check runs of the pull request). Restoring GitHub = set it
# to True, re-enable Actions and re-apply the protection of master. Merge commits are read either way.
BACKLOG_GITHUB_EVIDENCE_ENABLED: bool = False
# The instant (ISO, with offset) from which a plain commit counts as a delivery while BACKLOG_GITHUB_EVIDENCE_ENABLED is False: one second after the commit that took GitHub out of the loop (7bf169e, which cites
# the closed FND-0336 for the record and must not reopen it). An older direct commit is never read as a delivery or a citation. An empty or malformed value is an error (the autopilot refuses to run), never
# "everything counts". Note the rule this makes visible: a plain commit that cites a CLOSED delivery ticket and changes code reopens it (cause INCOMPLETE_FIX), exactly as a merge did.
BACKLOG_LOCAL_DELIVERY_SINCE: str = "2026-11-02T22:22:44+01:00"
# Impact-based test selection for delivery receipts (FND-0385; owner-accepted plan 2026-11-07; shared/test_impact.py, scripts/gov/delivery/delivery_attest.py). A change under shared/ or proyecto*/ used to need the
# full suite (about 27 min). With the selector ON, a runtime change whose dependency analysis (imports, string, launcher and data edges, dynamic loaders) reaches a small, fully-known set of tests may be vouched
# for by an `impact` receipt (that set + the whole-tree policy tests); every case the analysis cannot establish (fallback rules F1..F8 of the module) stays `full`. ENABLED is the kill switch: False = exactly the
# behaviour before this ticket, no analysis at all. MODE is a CEILING, not the state: "OFF" | "SHADOW" (the selection is computed and recorded on every full run, nothing is skipped) | "AUTO" (SHADOW, and the
# receipts promote it to ENFORCE by themselves once they hold the evidence and a clean streak, and demote it on the first escape: shared/test_impact.py::effective_mode). Nobody flips the effective mode.
DELIVERY_IMPACT_SELECTION_ENABLED: bool = True
# FND-0386 (owner order 2026-11-10): a `full` receipt runs the suite as concurrent pytest shards (scripts/gov/delivery/run_pg_tests.py --shards auto: one process per suite per shard, balanced by the recorded per-file seconds) instead of
# four sequential runs: the same tests, measured 28 min -> ~8.5 min on 6 CPUs. A failing file is re-run alone to classify it (real or parallel-only); BOTH fail the receipt. Rollback = False (the sequential runs).
DELIVERY_SHARDED_RUN_ENABLED: bool = True
DELIVERY_IMPACT_SELECTION_MODE: str = "AUTO"
# Backlog v2 Phase C slice 2 (FND-0334; PROPUESTA_BACKLOG_V2.md 6.4.1 / 6.4.6): the instant from which scripts/gov/backlog/backlog_sync.py judges a commit that cites a ticket
# by its `Backlog-Gate:` trailer (an ISO timestamp WITH offset, e.g. "2026-11-02T09:00:00+01:00"). "" = the gate is NOT ARMED: the sync reports the trailers it sees and
# records no bypass, raises no hold. The owner arms it once the commit-msg hook is installed (bash scripts/gov/repo/hooks/commit-msg.sh) and hook_bypass exists (migrate --phase hook);
# an earlier commit is never judged (history has no trailers). To disarm, set it back to "": the rows already recorded stay (append-only).
BACKLOG_HOOK_EPOCH: str = ""
# Strict traceability of the commit-msg hook (owner decision 2026-10-31: built, OFF for now). ON = the hook also REJECTS a commit whose subject and `Refs:` trailer cite no
# `FND-nnnn`, except a merge, a revert, a `chore` commit (`chore:` / `chore(x):`) and any commit on a `chore/` branch (NORMAS_BACKLOG.md 4.5). OFF = such a commit goes through
# (only a malformed token is rejected). Rollback = set it back to False.
BACKLOG_REQUIRE_TICKET_ENABLED: bool = False
# Backlog v2 Phase C slice 3 (FND-0334; PROPUESTA_BACKLOG_V2.md 6.4.2 to 6.4.5): the CEILING of the collision gate: "OFF" (not evaluated: the default until the owner arms it), "AUDIT" (the commit-msg
# hook records the pairs of commits that touch a code file cited by another ticket in progress, warns, blocks nothing) or "BLOCK" (also a hold on the ticket, and the pre-push hook refuses to publish
# while a pair of the pushed commits is undecided). The EFFECTIVE mode is the lower of this and the latest backlog.gate_state event, so a retirement by the calibrator (an appended event) lowers it
# without editing this file; raising it again is a person's event with a reason. BLOCK needs 14 days of AUDIT and a share of commits that introduce a pair of 10 % or less (checked by the database).
# AUDIT since 2026-10-31 (owner decision): the DDL `--phase collision` is applied, the role backlog_adjudicator exists, and the owner wrote the gate_state event AUDIT (event 1, human:jacor,
# 2026-10-31 12:42) with gate_mode.py. The 14-day audit counts from that event. Rollback = set it back to "OFF" (the hook then does not even ask the database); the effective mode also drops to
# OFF if the calibrator retires the gate (an appended event, no edit of this file).
BACKLOG_COLLISION_GATE_MODE: str = "AUDIT"
# Backlog v2 Phase C slice 4 (FND-0334; PROPUESTA_BACKLOG_V2.md 6.4.6): where scripts/gov/backlog/backlog_sync.py reads whether `backlog-gate` is a REQUIRED status check of the branch (GitHub API). The
# token is NOT a setting: it is the environment variable BACKLOG_GATE_GITHUB_TOKEN (a fine-grained, read-only token held outside the repository and .env, typed in the owner's terminal).
BACKLOG_GATE_GITHUB_REPO: str = "jacormenzana/fondos"
BACKLOG_GATE_GITHUB_BRANCH: str = "master"
# Options of the iterative VIF (used when MACRO_VIF_ITERATIVE_ENABLED, and by the PIT variant "iterative_hy"): keep the two
# crisis factors, drop spread_ig (the near-duplicate of spread_hy), and at most n_obs / 10 factors per fund.
MACRO_ITERATIVE_VIF: dict = {
    "extra_priority": ("spread_hy", "vix_yoy"),
    "exclude": ("spread_ig",),
    "max_factors_per_obs": 10.0,
}

# Factores a proteger del filtro VIF según geografía del fondo — se suman al
# conjunto base {d_rate_eu, oil_yoy, m3_yoy} para evitar que factores
# regionales clave sean descartados por correlación con factores globales.
MACRO_GEO_FORCE_KEEP: dict = {
    "China":          {"ipc_yoy_cn", "d_rate_cn", "eur_cny_yoy"},
    "Japan":          {"ipc_yoy_jp", "d_rate_jp", "eur_jpy_yoy"},
    "North America":  {"ipc_yoy_us", "d_rate_us", "term_spread"},
    "Asia-Pacific":   {"ipc_yoy_jp", "ipc_yoy_cn", "d_rate_jp", "d_rate_cn"},
    "India":          {"ipc_yoy_us", "dxy_yoy"},
    "Latin America":  {"ipc_yoy_us", "d_rate_us", "dxy_yoy"},
    "Eastern Europe": {"ipc_yoy_eu", "d_rate_eu"},
    "Europe":         {"ipc_yoy_eu", "d_rate_eu", "eur_gbp_yoy"},
    "Middle East & Africa": {"oil_yoy", "dxy_yoy"},
}

# Factores a proteger según estado de desarrollo (se acumulan con los de geografía)
MACRO_DEV_STATUS_FORCE_KEEP: dict = {
    "Emerging": {"spread_hy", "dxy_yoy"},
    "Frontier": {"spread_hy", "dxy_yoy"},
}

PERSISTENCE_WINDOW_MONTHS: int = 36  # duración ventana rolling (3 años)
PERSISTENCE_STEP_MONTHS: int = 6     # paso entre ventanas (semestral)
PERSISTENCE_MIN_WINDOWS: int = 4     # mínimo de ventanas para calcular la métrica

CAPTURE_MIN_PERIODS: int = 12  # mínimo de periodos positivos/negativos vs benchmark

REGIME_MIN_NAV_TOTAL: int = 36            # mínimo meses totales de NAV para stats por régimen
REGIME_MIN_OBS: int = 12                  # mínimo meses en un régimen para calcular estadísticas
REGIME_MIN_OBS_SORTINO_DOWNSIDE: int = 2  # mínimo retornos negativos para downside deviation
# FND-0401 (2026-11-08): the rolling-window SLOPE snapshots (`sharpe_slope`, `return_ann_slope`) were published from 3 observations (n_obs >= 3, hard-coded) while their sibling `pctile_self` needs 12. A slope of a 3-7 point
# window sits next to the 36-point norm of every other fund and reads as a 50-400 robust deviation: 11 of the 22 funds with |MAD-Z| >= 50 on 2026-11-08 were exactly that (`sharpe_slope|rolling_3y`, source_rows 3-7, nature norm
# 35-36). Measured on the stored rows: 146 of 28,860 slope rows (0.5%, 17 funds) rest on fewer than 12 observations; 392 under 18; 612 under 24. 12 = the pctile_self floor and a third of the 36-point window.
ROLLING_SLOPE_MIN_OBS: int = 12
# FND-0405 (owner decision 2026-11-10): P2 does not publish a Sharpe / return-to-volatility ratio whose own annualised VOLATILITY is below RATIO_MIN_VOL_ANN (shared/ratio_floor.py): arithmetic on a near-zero denominator
# (live: a Sharpe of -66 on a 0.37% volatility, IE00B3L10570). 0.001 (0.1% a year) is the same number as the Sortino's guard on its downside deviation (FND-0075) and, measured by the read-only simulation
# scripts/audit/p2/p2_vol_floor_impact.py, withdraws 129 of 155,377 stored ratio rows (26 funds) with ZERO effect on the P3 selection (the since-inception Sharpe of no selected fund is under it); higher floors
# (0.003 / 0.005) moved 22-24% of the selection and need a P3 treatment of a missing Sharpe first. Applied in returns.sharpe_ratio / sharpe_ratio_from_returns / ret_vol_simple, rolling_stats._roll_sharpe and the PIT
# backtest (pit_metrics) with the same two constants, read at call time. It reaches the STORED rows only through a P2 recompute (the owner's CALC_VERSION bump); NaN is written as a NULL row, never a stale value.
# Rollback = RATIO_VOL_FLOOR_ENABLED False. NOT the audit predicate's DATA_SUSPECT_LOW_VOL_FLOOR (0.005), which removes nothing from the store.
RATIO_VOL_FLOOR_ENABLED: bool = True
RATIO_MIN_VOL_ANN: float = 0.001
# FND-0489 D1 (owner order 2026-12-08, inside the R6 window because real capital is in Defensiva): the Sharpe / Sortino subtract the MEAN monthly deposit rate over the window's return months
# (shared/risk_free.py), not the rate of the window's last month. The since-inception Sharpe took 2.5 % (Nov 2026) off a median 14-year return whose own months averaged 0.88 %, and the excess divided by the
# fund's own volatility pushed low-volatility funds down hardest (audit doc/audit/AUDIT_B5_INTEGRITY_SWEEP.md, D1: 4 of 10 PRODUCTION Defensiva funds move in the builder replica). One definition for P2
# (`run_pipeline._process_horizon`: since inception, crisis and rolling horizons; `rolling_stats.compute_rolling_rows`) and the PIT backtest (`pit_metrics`, part of its risk cache key), read at call
# time; a constant rate gives today's value bit for bit. Flipped ON together with the CALC_VERSION bump 20261208 and the full P2 recompute (the owner runs it). Rollback = False AND another recompute.
SHARPE_RF_PERIOD_MEAN_ENABLED: bool = True

# ============================================================
# v26 — Reglas del motor WARN/ALARM (fund_metric_alerts)
# ============================================================
# Fuente única de verdad para los umbrales del alarm engine.
# Cada regla: (metric, window, ref_type, warn_pctile, alarm_pctile, direction)
#   direction: 'above' → alertar si el valor > umbral (volatilidad, drawdown abs)
#              'below' → alertar si el valor < umbral (retorno, Sharpe)
# Los percentiles se calculan sobre el peer group (Fund_Nature) en la fecha
# más reciente disponible en fund_metric_timeseries.
# Fail-open: si ref_type='category' y la categoría tiene < 5 fondos con datos,
#            no se emite alerta (no hay base estadística suficiente).
# FIX-ALERT-D3 (2026-09-13, AUDITORIA_ESTADISTICA.md §2.5): VOL_CAT_P90/P97
# targeted window='rolling_6m', which has 0 rows in fund_metric_timeseries —
# the v29 curated hybrid model only tracks rolling_1y/2y/3y/5y/10y there
# (ROLLING_WINDOWS); rolling_1m/3m/6m are short-horizon (SHORT_WINDOWS,
# metric_version='d1') and live in fund_metrics.horizon, a different table
# and dimension that compute_category_snapshot()/compute_alerts() never
# read. Both rules silently never fired. Retargeted to rolling_1y, the
# shortest window this alert engine can actually see — a proper rolling_6m
# peer-alert would need a separate feature building an analogous
# category-percentile snapshot over fund_metrics' d1 rows; out of scope here.
ALERT_RULES: list[dict] = [
    # Volatilidad vs categoría: WARN si > p90, ALARM si > p97
    {
        "rule_code":   "VOL_CAT_P90",
        "metric":      "vol_ann",
        "window":      "rolling_1y",
        "ref_type":    "category",
        "level":       "WARN",
        "direction":   "above",
        "threshold_pctile": 0.90,
    },
    {
        "rule_code":   "VOL_CAT_P97",
        "metric":      "vol_ann",
        "window":      "rolling_1y",
        "ref_type":    "category",
        "level":       "ALARM",
        "direction":   "above",
        "threshold_pctile": 0.97,
    },
    # Drawdown vs categoría (valores son ≤ 0; "peor" = más negativo = below p10)
    {
        "rule_code":   "DD_CAT_P10",
        "metric":      "max_dd",
        "window":      "rolling_1y",
        "ref_type":    "category",
        "level":       "WARN",
        "direction":   "below",
        "threshold_pctile": 0.10,
    },
    {
        "rule_code":   "DD_CAT_P03",
        "metric":      "max_dd",
        "window":      "rolling_1y",
        "ref_type":    "category",
        "level":       "ALARM",
        "direction":   "below",
        "threshold_pctile": 0.03,
    },
    # Retorno vs categoría: WARN si < p10 en 3y, ALARM si < p05
    {
        "rule_code":   "RET_CAT_P10",
        "metric":      "return_ann",
        "window":      "rolling_3y",
        "ref_type":    "category",
        "level":       "WARN",
        "direction":   "below",
        "threshold_pctile": 0.10,
    },
    {
        "rule_code":   "RET_CAT_P05",
        "metric":      "return_ann",
        "window":      "rolling_3y",
        "ref_type":    "category",
        "level":       "ALARM",
        "direction":   "below",
        "threshold_pctile": 0.05,
    },
]

# Valores permitidos para fund_metric_alerts.level
METRIC_ALERT_LEVELS: list[str] = ["OK", "WARN", "ALARM"]

# Métricas para las que se mantiene serie temporal completa
# (Hybrid model: fund_metric_timeseries). El resto sólo van a fund_metrics.
# 5 series curadas: vol_ann, max_dd, return_ann, sharpe, sortino (v29).
# metric = pure indicator name; window column carries the rolling horizon.
ROLLING_TIMESERIES_METRICS: list[str] = [
    "vol_ann",
    "max_dd",
    "return_ann",
    "sharpe",
    "sortino",
]

# Ventanas que generan serie temporal (meses de ROLLING_WINDOWS + días SHORT_WINDOWS)
# Se derivan automáticamente; no duplicar aquí — usar ROLLING_WINDOWS + SHORT_WINDOWS.

# ============================================================
# Parámetros globales P3 — selección y cartera
# ============================================================

# Objetivo de la cartera (FND-0303, decision del propietario 2026-10-21): rentabilidad NOMINAL anual >= IPC + M3 + este diferencial,
# a nivel de CARTERA. Es una aspiracion que se informa (informe mensual, backtest PIT), NO una restriccion de seleccion: en
# 2005-2026 el modelo rindio 3.44% frente a 6.94% de IPC+M3. Definicion unica en shared/objective.py.
PORTFOLIO_TARGET_SPREAD: float = 0.02

# Banda NETA atendible (decision del propietario 2026-11-23, Package L): rentabilidad anual neta de costes de 3.2%-4.0% con el tope de
# drawdown del 15% sin cambios. Se informa JUNTO a IPC+M3 (informe mensual, resumen PIT), no lo sustituye y no restringe la seleccion;
# el numero es una decision, no se deriva de ninguna corrida. Definicion unica en shared/objective.py.
PORTFOLIO_NET_BAND_LOW: float = 0.032
PORTFOLIO_NET_BAND_HIGH: float = 0.040
# El tope de drawdown del mandato (15%, sin cambios) que acompana a la banda: SOLO se imprime junto a ella; no lo aplica ningun filtro de aqui.
PORTFOLIO_NET_BAND_DD_CAP: float = 0.15

# Versión de scoring activa
SCORE_VERSION: str = "v1"

# ============================================================
# Vocabularios de dominio — listas cerradas (v17)
# ============================================================
# Fuente única de verdad para valores permitidos en fund_master.
# Usar en validaciones de pipeline (P1), filtros de scoring (P3)
# y controles de calidad de dato.
#
# Convención: frozenset para O(1) lookup en validaciones,
#             list para mantener orden en exports/reports.

DOMAIN_VALUES: dict[str, list[str]] = {
    # ============================================================
    # v20 (INTEGRATED_SPEC_v20_v3 §2A.1) — design-canonical value sets.
    # config.DOMAIN_VALUES es la CAPA DE INTENCIÓN DE DISEÑO (fuente única).
    # La BD viva es "drift"; el reprocess realinea BD → este catálogo.
    # Idioma: ES en Fund_Nature/Profile/Strategy; EN en el resto (§8).
    # Casing canónico embebido aquí (ver ATTRIBUTE_CASING para la regla).
    # ============================================================

    # ── Clasificación (ES) ───────────────────────────────────────
    "Fund_Nature": [
        "Renta Variable", "Mixtos", "Renta Fija Flexible",
        "Renta Fija Corto Plazo", "Monetario", "Alternativo",
        "Restantes", "Estructurado",
    ],
    "Family": [                        # AUDIT v20: gobernada (antes sin dominio)
        "Equity Core", "Thematic Equity", "Short-Term Fixed Income",
        "Flexible Fixed Income", "High Yield", "Emerging Market Debt",
        "Inflation-Linked", "Multi-Asset", "Income Oriented",
        "Strategic Allocation", "Absolute Return", "Money Market",
        "Real Assets", "Structured", "Target Date",
    ],
    "Profile": [                       # MODIFY #2: +Agresivo (SRRI 7)
        "Conservador", "Moderado", "Dinámico", "Agresivo",
    ],
    "Strategy": [                      # MODIFY #8: eje activo/pasivo; drop ETF
        "Activo", "Indexado", "Pasivo",
    ],

    # ── Estructura del vehículo (EN) ─────────────────────────────
    "Vehicle_Structure": [             # MODIFY #1: ex-Type, repropuesta
        "Open-End UCITS", "ETF", "Fund of Funds",
        "Money Market Fund", "Structured Product",
    ],

    # ── Exposición geográfica / universo (EN) ────────────────────
    "Geography": [                     # MODIFY #4: EN, puramente espacial
        "Global", "Europe", "North America", "Asia-Pacific", "Japan",
        "China", "India", "Latin America", "Eastern Europe",
        "Middle East & Africa",
    ],
    "Development_Status": [            # CREATE: tier de desarrollo (split de Geography)
        "Developed", "Emerging", "Frontier", "Global/Mixed",
    ],
    "Investment_Universe": [           # MODIFY #5: drop 'Liquidity'
        "Global", "Regional", "Country",
    ],
    "Investment_Focus": [
        "Broad", "Sector", "Thematic",
    ],
    "Theme": [                         # KEEP (EN-homogeneizado, observado V6 §2.1)
        "Core/General", "Technology", "Artificial Intelligence", "Robotics",
        "Digital", "Cybersecurity", "Climate / Clean Energy", "Energy",
        "Healthcare", "Biotechnology", "Water", "Gold", "Mining",
        "Real Estate", "Financials", "Consumer Brands", "Silver Economy",
        "Megatrends", "Insurance", "Inflation",
    ],
    "Sector_Focus": [                  # MODIFY #6: EN; iff Investment_Focus='Sector'
        "Technology & Innovation", "Healthcare & Life Sciences",
        "Energy & Resources", "Financial Services", "Consumer",
        "Materials & Mining", "Utilities & Environment", "Real Assets",
    ],
    "Market_Cap_Focus": [              # MODIFY #7
        "Large Cap", "Mid Cap", "Small Cap", "SMID Cap", "All Cap",
        "Not Applicable",
    ],
    "Credit_Quality": [                # KEEP (umbral IG/HY→Mixed: §8-bis Q4, pendiente)
        "Investment Grade", "High Yield", "Mixed", "Not Applicable",
    ],

    # ── Estilo / estrategia de cartera (EN) ──────────────────────
    "Style_Profile": [                 # MODIFY #10
        "Value", "Growth", "Blend", "Income", "Quality", "Momentum",
        "Low Volatility", "Strategic Allocation", "Not Applicable",
    ],
    "Exposure_Bias": [                 # MODIFY #11: única dimensión direccional
        "Long Only", "Long/Short", "Market Neutral", "Net Short",
        "Not Applicable",
    ],
    "Duration_Profile": [              # CREATE: banda de duración FI (split Exposure_Bias)
        "Ultra-Short", "Short", "Intermediate", "Long", "Flexible",
        "Not Applicable",
    ],

    # ── Estructura / política (EN) ───────────────────────────────
    "Hedging_Policy": [                # MODIFY #14: absorbe Currency_Hedged
        "Hedged", "Unhedged", "Partially Hedged",
    ],
    "Replication_Method": [            # MODIFY #9: técnica; activos → Not Applicable
        "Physical", "Synthetic", "Sampling", "Not Applicable",
    ],
    "Derivatives_Usage": [             # MODIFY #12: PROPÓSITO (no YES/NO/LIMITED)
        "None", "Hedging Only", "Investment", "Both",
    ],
    "Leverage_Used": [                 # MODIFY #13: 3-estado
        "No", "Limited", "Yes",
    ],
    "Accumulation_Policy": [
        "Accumulation", "Distribution",
    ],
    "Distribution_Frequency": [        # EN
        "Monthly", "Quarterly", "Semi-Annual", "Annual",
    ],
    "Liquidity_Profile": [             # §8-bis Q1: RESTAURADA como dealing-frequency.
        # PROPUESTO (EN) — confirmar miembros antes del reprocess (§D no-fabricación).
        "Daily", "Weekly", "Bi-Weekly", "Monthly", "Not Applicable",
    ],

    # ── Estructuras especializadas (CREATE, EN) ──────────────────
    "MMF_Structure": [                 # split de Subtype (clase regulatoria MMF)
        "CNAV", "LVNAV", "VNAV", "Standard MMF", "Not Applicable",
    ],
    "Alt_Strategy": [                  # split de Subtype (estrategia alternativa)
        "Long/Short", "Market Neutral", "Global Macro",
        "Relative Value/Arbitrage", "Opportunistic", "Volatility Target",
        "Not Applicable",
    ],
    "Payoff_Profile": [                # split de Subtype (payoff estructurado)
        "Autocallable", "Capital Protected", "Fixed Coupon Band",
        "Not Applicable",
    ],

    # ── Divisa (CODE, ISO) ───────────────────────────────────────
    "Fund_Currency": ["EUR", "USD", "GBP", "CHF", "JPY", "CNH"],
    # Asset_Currency admite además el centinela categórico "MCY" (multi-divisa
    # por naturaleza, BL-ASSET-CCY-MULTI 2026-07-11): distingue "indeterminado
    # por diseño" de NULL="no descubierto". "MCY" no es un código ISO-4217
    # asignado (sin colisión). Nota: las columnas CODE se excluyen del chequeo
    # allowed-values (ver ALLOWED_VALUES_BY_COLUMN en classify_utils), así que
    # esta lista documenta el contrato de intención, no una validación dura.
    "Asset_Currency": ["EUR", "USD", "GBP", "CHF", "JPY", "CNH", "MCY"],

    # ── Flags de control / provenance (UPPER_SNAKE) ──────────────
    "Benchmark_Type": [                # §3-bis: flag de control
        "REFERENCE_INDEX", "TARGET_INDEX", "NO_BENCHMARK",
    ],
    "Fee_Known_Flag": ["EXTRACTED", "ZERO_CONFIRMED", "NOT_FOUND",
                       "ENTRY_CONDITIONAL", "EXIT_INFERRED_ZERO"],
    "Sfdr_Article": ["6", "8", "9"],
    "KID_Format": ["UCITS_KIID", "PRIIPS_KID", "UNKNOWN"],
    "Cost_Extraction_Quality": [
        "HIGH", "MEDIUM_CROSS", "MEDIUM_EUR", "MEDIUM_PCT", "LOW", "NONE",
    ],
    "SRRI_Quality_Flag": [
        "HIGH", "MEDIUM_VISUAL", "MEDIUM_TEXT", "LOW_CONFLICT", "NONE",
    ],
    "Data_Quality_Flag": ["OK", "WARN", "MISSING"],
    "SRRI_Validation_Status": [
        "MATCH", "TEXT_ONLY", "VISUAL_ONLY", "CONFLICT", "NOT_AVAILABLE",
    ],
    "Cost_Mgmt_Arbitration": [
        "AGREE", "OCR_RECOVERED", "BOTH_FAIL",
        "ONLY_BANDS_X", "ONLY_RULED", "CONFLICT",
    ],
    "Cost_Oper_Arbitration": [
        "AGREE", "OCR_RECOVERED", "BOTH_FAIL",
        "ONLY_BANDS_X", "ONLY_RULED", "CONFLICT",
    ],
}

# ============================================================
# Casing catalog (§3-bis) — regla de casing por atributo (DATO).
# La FUNCIÓN normalizadora vive en classify_utils (R-1); aquí solo el dato.
#   TITLE        → valores de característica de fondo (taxonomía/política/estructura)
#   UPPER_SNAKE  → flags internos de control/provenance/calidad/formato
#   CODE         → ISO/códigos (mayúscula)
#   NUM          → numéricos (sin casing)
# ============================================================
ATTRIBUTE_CASING: dict[str, str] = {
    # TITLE — fund-characteristic (idioma ortogonal: ES o EN)
    "Fund_Nature": "TITLE", "Profile": "TITLE", "Strategy": "TITLE",
    "Family": "TITLE",
    "Vehicle_Structure": "TITLE", "Family": "TITLE", "Geography": "TITLE",
    "Development_Status": "TITLE", "Investment_Universe": "TITLE",
    "Investment_Focus": "TITLE", "Theme": "TITLE", "Sector_Focus": "TITLE",
    "Market_Cap_Focus": "TITLE", "Credit_Quality": "TITLE",
    "Style_Profile": "TITLE", "Exposure_Bias": "TITLE",
    "Duration_Profile": "TITLE", "Hedging_Policy": "TITLE",
    "Replication_Method": "TITLE", "Derivatives_Usage": "TITLE",
    "Leverage_Used": "TITLE", "Accumulation_Policy": "TITLE",
    "Distribution_Frequency": "TITLE", "Liquidity_Profile": "TITLE",
    "MMF_Structure": "TITLE", "Alt_Strategy": "TITLE", "Payoff_Profile": "TITLE",
    # UPPER_SNAKE — control/provenance flags
    "Benchmark_Type": "UPPER_SNAKE", "Fee_Known_Flag": "UPPER_SNAKE",
    "KID_Format": "UPPER_SNAKE", "Cost_Extraction_Quality": "UPPER_SNAKE",
    "SRRI_Quality_Flag": "UPPER_SNAKE", "Data_Quality_Flag": "UPPER_SNAKE",
    "SRRI_Validation_Status": "UPPER_SNAKE",
    "Cost_Mgmt_Arbitration": "UPPER_SNAKE", "Cost_Oper_Arbitration": "UPPER_SNAKE",
    # CODE / NUM
    "Fund_Currency": "CODE", "Asset_Currency": "CODE",
    "SRRI": "NUM", "Sfdr_Article": "NUM", "Recommended_Holding_Period": "NUM",
}

# Atributos eliminados en v20 (no deben aparecer en escrituras nuevas).
V20_DELETED_ATTRIBUTES: frozenset = frozenset(
    {"Subtype", "Portfolio_Currency", "Currency_Hedged", "Is_ESG", "Type"}
)

# ============================================================
# Catálogo consolidado (§Y-1) — UN solo objeto por atributo.
#   {casing_rule, allowed_values}  (None = no lista cerrada / numérico)
# classify_utils y schema_checks DERIVAN de aquí (dependency leaf).
# ============================================================
ATTRIBUTE_CATALOG: dict[str, dict] = {
    attr: {
        "casing_rule": ATTRIBUTE_CASING.get(attr, "TITLE"),
        "allowed_values": DOMAIN_VALUES.get(attr),
    }
    for attr in set(ATTRIBUTE_CASING) | set(DOMAIN_VALUES)
}

# Conjuntos para lookup O(1) en validaciones
# ============================================================
# Legacy VALUE → v20 canonical VALUE (NO es casing; lo consume
# classify_utils.normalize_casing antes del lookup de casing).
# Fuente única de remaps de valor legacy. Distinto de un .title():
# 'PARTIAL' no casa por casing con 'Partially Hedged' (texto distinto).
# ============================================================
LEGACY_VALUE_REMAP: dict[str, dict[str, str]] = {
    "Hedging_Policy": {"PARTIAL": "Partially Hedged"},
}

DOMAIN_SETS: dict[str, frozenset] = {
    k: frozenset(v) for k, v in DOMAIN_VALUES.items()
}
