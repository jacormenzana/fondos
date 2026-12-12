"""
proyecto3/src/scenario_lifecycle.py -- DRAFT / PRODUCTION / ARCHIVED lifecycle of portfolio scenarios (owner decision 2026-10-11).

Why: the 2026-10-10 release run exposed three coupled defects -- (1) the monthly report was hard-wired to an obsolete scenario, so it
presented a portfolio nobody had just built; (2) the build upserted `cartera_<regime>_<YYYYMM>`, destroying the previous portfolio when
rebuilt in the same month (no baseline, no rotation, no audit trail); (3) nothing distinguished the official portfolio from a test run.

Rules:
  * the builder only ever writes DRAFT, under a unique id (`build_scenario_id`), and never replaces anything that is not a DRAFT;
  * ONE scenario is PRODUCTION (DB-enforced by a partial unique index); promotion is an explicit owner command with gates;
  * the report and the rotation plan read PRODUCTION (an explicit `--scenario` is allowed but is flagged on the report);
  * until the owner applies the DDL (db/pg/30_gold.sql block `scenario_lifecycle`, scripts/mig/fondos/migrate_portfolio_scenario_status.py)
    the status column does not exist: ids are still unique (so nothing is overwritten) and the report FAILS CLOSED unless a scenario
    is given explicitly.

Pure helpers + small DB functions (R-7: no pipeline imports).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

STATUS_DRAFT = "DRAFT"
STATUS_PRODUCTION = "PRODUCTION"
STATUS_ARCHIVED = "ARCHIVED"
STATUSES = (STATUS_DRAFT, STATUS_PRODUCTION, STATUS_ARCHIVED)

# Exit code of the tools when there is no scenario to report / promote (tool range 1-99; P3_EXIT_STALE_INPUTS = 2).
EXIT_NO_SCENARIO = 3
STEP_PROMOTED = "P3_SCENARIO_PROMOTED"
STEP_BLOCKED = "P3_SCENARIO_PROMOTION_BLOCKED"
STEP_LINEAGE_SHADOW = "P3_PROMOTION_LINEAGE_SHADOW"       # FND-0306: the shadow verdicts of a real promotion attempt


class ScenarioLifecycleError(RuntimeError):
    """Base class: the caller prints the message and exits EXIT_NO_SCENARIO."""


class NoProductionScenario(ScenarioLifecycleError):
    pass


class ScenarioExists(ScenarioLifecycleError):
    pass


def build_scenario_id(regime: str, when: Optional[datetime] = None) -> str:
    """`cartera_<regime>_<YYYYMM>_b<YYYYMMDDHHMMSS>`: unique per build, sortable, still starts with the legacy `cartera_<regime>_<YYYYMM>`."""
    when = when or datetime.now()
    slug = re.sub(r"[^a-z0-9]+", "_", (regime or "desconocido").lower()).strip("_") or "desconocido"
    return f"cartera_{slug}_{when:%Y%m}_b{when:%Y%m%d%H%M%S}"


def has_status_column(conn) -> bool:
    """True once the owner applied the lifecycle DDL. Resolved through the search_path like every unqualified query of the P3 code."""
    row = conn.execute(
        "SELECT 1 FROM pg_attribute WHERE attrelid = to_regclass('portfolio_scenarios') "
        "AND attname = 'status' AND NOT attisdropped"
    ).fetchone()
    return row is not None


def get_status(conn, scenario_id: str) -> Optional[str]:
    """Status of a scenario; None = the scenario does not exist OR the lifecycle DDL is not applied (use has_status_column to tell)."""
    if not has_status_column(conn):
        return None
    row = conn.execute("SELECT status FROM portfolio_scenarios WHERE scenario_id = %s", (scenario_id,)).fetchone()
    return row[0] if row else None


def scenario_exists(conn, scenario_id: str) -> bool:
    return conn.execute("SELECT 1 FROM portfolio_scenarios WHERE scenario_id = %s", (scenario_id,)).fetchone() is not None


def production_scenario_id(conn, exclude_id: Optional[str] = None) -> Optional[str]:
    if not has_status_column(conn):
        return None
    row = conn.execute(
        "SELECT scenario_id FROM portfolio_scenarios WHERE status = 'PRODUCTION' AND scenario_id <> COALESCE(%s, '')",
        (exclude_id,)).fetchone()
    return row[0] if row else None


def latest_drafts(conn, limit: int = 3) -> list:
    """Newest DRAFT ids first, by `built_at` (timestamptz, part of the lifecycle DDL block: `created_at` is a DATE, so two builds of one day tie)."""
    if not has_status_column(conn):
        return []
    return [r[0] for r in conn.execute(
        "SELECT scenario_id FROM portfolio_scenarios WHERE status = 'DRAFT' "
        "ORDER BY built_at DESC, scenario_id DESC LIMIT %s", (limit,)).fetchall()]


def latest_draft_id(conn) -> Optional[str]:
    """The newest DRAFT (what the cycle just built) or None; the report launcher's `--draft` resolves it explicitly, never implicitly."""
    drafts = latest_drafts(conn, 1)
    return drafts[0] if drafts else None


def resolve_report_scenario(conn, explicit: Optional[str] = None) -> tuple:
    """(scenario_id, is_production). Never falls back silently.

    explicit given  -> it must exist; is_production tells the report whether to print the NO PRODUCCION banner.
    explicit absent -> the PRODUCTION scenario; none (or DDL not applied) -> NoProductionScenario with the way out in the message."""
    if explicit:
        if not scenario_exists(conn, explicit):
            raise NoProductionScenario(f"el escenario '{explicit}' no existe en portfolio_scenarios")
        return explicit, get_status(conn, explicit) == STATUS_PRODUCTION
    if not has_status_column(conn):
        raise NoProductionScenario(
            "el ciclo de vida de escenarios no esta instalado (falta portfolio_scenarios.status): el owner debe aplicar "
            "scripts/mig/fondos/migrate_portfolio_scenario_status.py --apply; mientras tanto indique el escenario con --scenario ID")
    prod = production_scenario_id(conn)
    if prod is None:
        drafts = latest_drafts(conn)
        hint = f" Borradores recientes: {', '.join(drafts)}." if drafts else ""
        raise NoProductionScenario(
            "no hay ningun escenario en PRODUCCION: promueva uno con scripts\\launch\\p3_promote_scenario.py <id> "
            f"o indique --scenario ID (el informe llevara el aviso NO PRODUCCION).{hint}")
    return prod, True


def parse_declared_cash(notes: Optional[str]) -> float:
    """Structural cash the build declared in the scenario notes (`cash_weight`, share of the master portfolio); 0.0 when absent or unreadable
    (scenarios built before the declaration existed). Pure."""
    try:
        value = float(json.loads(notes or "{}").get("cash_weight", 0.0))
    except (TypeError, ValueError, AttributeError):
        return 0.0
    return value if value > 0 else 0.0


def declared_cash(conn, scenario_id: str) -> float:
    row = conn.execute("SELECT notes FROM portfolio_scenarios WHERE scenario_id = %s", (scenario_id,)).fetchone()
    return parse_declared_cash(row[0] if row else None)


# --- PRODUCTION alarm watch (FND-0289) -----------------------------------------------------------------------------------------
@dataclass(frozen=True)
class AlarmWatchRow:
    """A fund of the PRODUCTION scenario on a watched ALARM: its weight there and in the DRAFT (None = the DRAFT does not hold it)."""
    isin: str
    draft_weight: Optional[float]
    prod_weight: float
    rules: str


def alarm_watch_keys(alert_rules: list, watched: tuple) -> list:
    """(rule_code, metric, window) of each watched rule code, from ALERT_RULES: the alert rows of exactly those keys count, so a row
    left over under another metric or window name never does. Pure; an unknown code is an error (a typo would watch nothing)."""
    keys = [(r["rule_code"], r["metric"], r["window"]) for r in alert_rules if r["rule_code"] in watched]
    unknown = set(watched) - {k[0] for k in keys}
    if unknown:
        raise ValueError(f"ALARM_WATCH_RULES names rule codes absent from ALERT_RULES: {sorted(unknown)}")
    return keys


def load_alarm_watch(conn, draft_id: str, keys: list) -> list:
    """The PRODUCTION funds carrying a current ALARM on one of `keys`, with their PRODUCTION and DRAFT weights. Raises when the alerts
    cannot be read: the caller fails closed (GATE_ALARM_WATCH)."""
    codes, metrics, windows = ([k[i] for k in keys] for i in range(3))
    rows = conn.execute(
        "SELECT p.isin, d.weight, p.weight, string_agg(DISTINCT a.rule_code, ',' ORDER BY a.rule_code) "
        "FROM portfolio_weights p "
        "JOIN portfolio_scenarios s ON s.scenario_id = p.scenario_id AND s.status = 'PRODUCTION' "
        "JOIN fund_metric_alerts a ON a.isin = p.isin AND a.level = 'ALARM' "
        "AND (a.rule_code, a.metric, a.window_label) IN (SELECT * FROM unnest(%s::text[], %s::text[], %s::text[])) "
        "LEFT JOIN portfolio_weights d ON d.isin = p.isin AND d.scenario_id = %s "
        "GROUP BY p.isin, d.weight, p.weight ORDER BY p.isin",
        (codes, metrics, windows, draft_id)).fetchall()
    return [AlarmWatchRow(r[0], None if r[1] is None else float(r[1]), float(r[2]), r[3]) for r in rows]


def alarm_watch_increases(rows: list, tolerance: float) -> list:
    """The watched funds whose DRAFT weight exceeds their PRODUCTION weight by more than `tolerance`. Pure."""
    return [r for r in rows if r.draft_weight is not None and r.draft_weight > r.prod_weight + tolerance]


# Stable gate codes (FND-0251): every blocker and override line starts with one, so the refusals in ingestion_log can be counted per gate
# with a plain LIKE instead of parsing prose (KPI source). The text after the code is free.
GATE_STATUS, GATE_WEIGHTS, GATE_CASH, GATE_FRESHNESS, GATE_FX = "STATUS", "WEIGHTS", "CASH", "FRESHNESS", "FX"
GATE_AUDIT_STALE, GATE_DATA_COVERAGE = "AUDIT_STALE", "DATA_COVERAGE"
GATE_DATA_SCENARIO, GATE_RESIDUAL_SCENARIO, GATE_DATA_UNIVERSE = "DATA_SCENARIO", "RESIDUAL_SCENARIO", "DATA_UNIVERSE"
GATE_OVERRIDE_AP = "OVERRIDE_AP"
GATE_EXCEPTIONS = "EXCEPTIONS"                 # FND-0263: the accepted-residual history cannot be read or disagrees with its projection
# FND-0265 (two-pillar orchestrator, shared/governance/orchestrator.py): Pillar-1 checks evaluated there, written in the same format
GATE_CODE = "CODE"                             # HEAD is not origin/master, or tracked files are modified (decision D1)
GATE_MANIFEST = "MANIFEST"                     # the evidence audit run does not identify its code, configuration and data
GATE_COST = "COST"                             # an open hard defect of the cost_attributes audit on a fund of the scenario (decision D8)
GATE_ALARM_WATCH = "ALARM_WATCH"               # FND-0289: a PRODUCTION fund on a watched ALARM gets a higher weight in the DRAFT
GATE_DATA_SUSPECT = "DATA_SUSPECT"             # FND-0394: a fund of the scenario that the shared suspicion predicate flags and no verified-genuine exemption covers
GATE_METRICS_LINEAGE = "METRICS_LINEAGE"       # FND-0306: the stored P2 metrics the DRAFT was built on differ from (or cannot be compared with) those the evidence audit judged
GATE_AUDIT_IDENTITY = "AUDIT_IDENTITY"         # FND-0306: the evidence audit ran on other code or configuration than the DRAFT was built under (or either cannot be identified)
GATE_DUPLICATE_FUND = "DUPLICATE_FUND"         # FND-0446: two holdings are share classes of one sub-fund (proyecto3/src/duplicate_holdings.py); hard, no override
GATE_PROMOTION_FREEZE = "PROMOTION_FREEZE"     # FND-0492: shared.config.P3_PROMOTION_FREEZE is active (owner freeze until the R6 reading); hard, no override
GATE_REPORT_ALTERED = "REPORT_ALTERED"         # FND-0492: the scenario's newest report is not MATCH against its seal (proyecto3/src/report_seal.py); hard, no override
# Sum of weights + declared cash must be 1 within this tolerance. The builder rounds to 4 dp by largest remainder, so the exact contract is
# 1.0000; decision D2 sets the promotion tolerance to half a unit of the 4th decimal, applied by the orchestrator. The legacy gate keeps 1e-3.
WEIGHT_TOLERANCE = 5e-5
WEIGHT_TOLERANCE_LEGACY = 1e-3


def gate_line(code: str, text: str) -> str:
    """A blocker / override line: `[GATE:<code>] text` (stable prefix, counted with a plain LIKE in ingestion_log)."""
    return f"[GATE:{code}] {text}"
AP_RE = re.compile(r"^FND-\d{4}$")
# Gates a reasoned override (--accept-alarms "motivo" --ap FND-nnnn) may cover: defects ON the scenario, the audit's blind spots and the
# alarm watch (FND-0289). Everything else is hard: exposure, cash, weights, freshness, a stale audit, and universe-only defects (their way out
# is an accepted residual with its own AP and expiry, not a promotion flag).
OVERRIDABLE_GATES = frozenset({GATE_DATA_SCENARIO, GATE_RESIDUAL_SCENARIO, GATE_DATA_COVERAGE, GATE_ALARM_WATCH, GATE_DATA_SUSPECT, GATE_METRICS_LINEAGE, GATE_AUDIT_IDENTITY})


def promotion_freeze_verdict(freeze, as_of, warn_days: int) -> tuple:
    """FND-0492: (blocker text or None, [warning lines]) for shared.config.P3_PROMOTION_FREEZE on `as_of`. Pure.

    An empty / None entry = no freeze. Active while since <= as_of <= until: the text is the blocker of GATE_PROMOTION_FREEZE. A malformed entry
    (no ticket, a date that does not parse, since > until) refuses too (fail closed: a freeze nobody can read is not lifted by a typo). From
    `warn_days` before `until` the build and the promotion print a warning; a lapsed entry still listed warns until it is deleted. The freeze never
    renews or lifts by itself: lifting = deleting the entry by a reviewed commit (Phase 3 step 5), extending = moving `until`."""
    if not freeze:
        return None, []
    from shared.data_hold import parse_day
    ap, since, until = freeze.get("ap"), parse_day(freeze.get("since")), parse_day(freeze.get("until"))
    if not (isinstance(ap, str) and AP_RE.match(ap)) or since is None or until is None or since > until:
        return (f"P3_PROMOTION_FREEZE mal formado ({dict(freeze)!r}): se rechaza (fail closed); corrija la entrada o borrela por commit revisado", [])
    left = (until - as_of).days
    warnings = []
    if 0 <= left <= warn_days:
        warnings.append(f"la congelacion de promociones ({ap}) vence el {until} ({left} dias): amplie 'until' en shared.config.P3_PROMOTION_FREEZE "
                        "si la lectura R6 no ha terminado, o borre la entrada al levantarla")
    elif left < 0:
        warnings.append(f"la congelacion de promociones ({ap}) VENCIO el {until}: ya no bloquea; borre la entrada de shared.config.P3_PROMOTION_FREEZE "
                        "o amplie 'until'")
    if since <= as_of <= until:
        return (f"promociones congeladas por {ap} del {since} al {until}: {freeze.get('reason', '')} (puerta dura, sin override; se levanta "
                "borrando la entrada de shared.config.P3_PROMOTION_FREEZE por commit revisado)", warnings)
    return None, warnings


def _names(items, limit: int = 6) -> str:
    items = list(items)
    return ", ".join(items[:limit]) + (f" y {len(items) - limit} mas" if len(items) > limit else "")


@dataclass
class PromotionVerdict:
    """`blockers`: what still stops the promotion (each starts with its [GATE:CODE]). `overridden`: [(code, text)] gates the reasoned
    override covered -- the caller logs them as [OVERRIDE:<code>]; empty when no override was needed or accepted."""
    blockers: list = field(default_factory=list)
    overridden: list = field(default_factory=list)


def evaluate_promotion(*, status: Optional[str], n_funds: int, weight_sum: float, stale_checks: list,
                       exposure_non_eur: float, budget: float, audit, built_at=None,
                       accept_alarms: Optional[str] = None, accept_ap: Optional[str] = None, ap_exists: Optional[bool] = None,
                       declared_cash: float = 0.0, max_cash: Optional[float] = None,
                       exceptions_problem: Optional[str] = None,
                       alarm_watch: Optional[list] = None, alarm_watch_problem: Optional[str] = None,
                       alarm_watch_tolerance: float = 1e-4,
                       data_suspects: Optional[list] = None, data_suspect_problem: Optional[str] = None,
                       lineage: Optional[tuple] = None, identity: Optional[tuple] = None,
                       duplicate_holdings: Optional[list] = None, duplicate_problem: Optional[str] = None,
                       promotion_freeze: Optional[str] = None, report_seal_problem: Optional[str] = None,
                       weight_tolerance: float = WEIGHT_TOLERANCE_LEGACY) -> PromotionVerdict:
    """Pure: why a scenario may not be promoted (empty `blockers` = promotable) and which gates a reasoned override covered.

    HARD gates, no override (owner decisions 2026-10-11): the currency-exposure budget (`shared.config.MAX_NON_EUR_UNHEDGED_WEIGHT`) and the
    declared structural cash (`MAX_PORTFOLIO_CASH_WEIGHT`) -- the mandate changes by a reviewed config commit, not at promotion time. The
    weights must add up to 1 INCLUDING the cash the build declared.

    Data gates (FND-0251), from `audit` (shared.statistical_audit.gating.AuditScope of the latest persisted p2_metrics run):
      * AUDIT_STALE       no persisted run, or older than the DRAFT build: the evidence does not describe this scenario. No override.
      * DATA_SCENARIO     an open hard defect touches a fund of the scenario (or cannot be placed). Reasoned override with an AP.
      * RESIDUAL_SCENARIO an ACTIVE accepted residual sits on a fund of the scenario: a residual is tolerated in the universe, never in
                          a portfolio. Reasoned override with an AP.
      * DATA_COVERAGE     funds of the scenario the audit did not check (held out of the snapshot, outside the audited population), or
                          coverage UNKNOWN. Reasoned override with an AP.
      * DATA_UNIVERSE     an open hard defect outside the scenario that no active residual covers. No override: accept it with
                          scripts/audit/stat/accept_audit_residual.py (AP + expiry), which is its own audited step.
    Statistical anomalies on the scenario's funds are information (the selection picks score extremes), never a blocker.

    `accept_alarms` is the reason and `accept_ap` the owning ticket (FND-nnnn); `ap_exists` is the backlog lookup (True = the ticket exists: the override applies;
    False = it does not exist: refused; None = it could not be checked: refused too, FAIL-CLOSED since 2026-11-19, owner ruling, FND-0433. Before that None was "a warning, not a blocker").
    It is read only when an override is asked for AND there is something soft to override: hard gates and a promotion with nothing to override are unaffected.

    `exceptions_problem` (FND-0263, only with shared.config.AUDIT_EXCEPTION_EVENTS_ENABLED): why the accepted-residual history cannot be
    trusted (unreadable, or the projection disagrees with it). EXCEPTIONS is hard, no override: the residuals the gate just read may be
    wrong, so neither DATA_UNIVERSE nor RESIDUAL_SCENARIO can be evaluated.

    `alarm_watch` (FND-0289, only with shared.config.ALARM_WATCH_GATE_ENABLED; None = not evaluated): the AlarmWatchRow list of
    load_alarm_watch. ALARM_WATCH, reasoned override with an AP, for every watched fund whose DRAFT weight exceeds its PRODUCTION weight
    by more than `alarm_watch_tolerance`; `alarm_watch_problem` (the alerts could not be read) refuses under the same code (fail closed).

    `data_suspects` (FND-0394, only with shared.config.DATA_SUSPECT_ENABLED; None = not evaluated): [(isin, reason)] of the funds of the scenario that the shared
    suspicion predicate flags and no verified-genuine exemption covers. DATA_SUSPECT, reasoned override with an AP (the way out of a genuine extreme performer is an
    exemption with its own ticket and expiry, not a promotion flag, but a person may knowingly promote); `data_suspect_problem` (the panel could not be read) refuses
    under the same code (fail closed).

    `lineage` (FND-0306, only with shared.config.PROMOTION_AUDIT_IDENTITY_GATE_ENABLED; None = not evaluated, which is what the SHADOW mode passes): the
    (state, detail) of shared.governance.lineage.verdict for the DRAFT stamp against the evidence audit's. Anything but MATCH is METRICS_LINEAGE, reasoned override
    with an AP: MISMATCH (P2 recomputed after the build or the audit), UNKNOWN (a stamp is missing: never a silent pass) and AMBIGUOUS (too few real stamps).

    `identity` (FND-0306, same switch; None = not evaluated): the (state, detail) of shared.governance.run_identity.identity_verdict, the DRAFT's build identity (git sha, clean
    flag, configuration hash) against the evidence audit header. Anything but MATCH is AUDIT_IDENTITY, reasoned override with an AP.

    `duplicate_holdings` (FND-0446, only with shared.config.DUPLICATE_FUND_GATE_ENABLED; None = not evaluated): [(isin_a, isin_b, reason)] of
    proyecto3.src.duplicate_holdings.check_scenario, the pairs of the scenario's funds that are share classes of one sub-fund. DUPLICATE_FUND is HARD,
    no override (the portfolio is rebuilt); `duplicate_problem` (the inputs could not be read) refuses under the same code (fail closed).

    `promotion_freeze` (FND-0492; None = no active freeze): the blocker text of promotion_freeze_verdict. PROMOTION_FREEZE is HARD, no override.

    `report_seal_problem` (FND-0492, only with shared.config.P3_REPORT_SEAL_GATE_ENABLED; None = the newest report is MATCH or not evaluated): why the
    scenario's report cannot be trusted (report_seal.scenario_seal_problem: none, ALTERED or UNSEALED). REPORT_ALTERED is HARD, no override."""
    if max_cash is None:
        from shared.config import MAX_PORTFOLIO_CASH_WEIGHT as max_cash
    hard: list = []
    soft: list = []                                              # (code, text): what the reasoned override can cover

    g = gate_line

    if status is None:
        hard.append(g(GATE_STATUS, "el escenario no existe o el ciclo de vida no esta instalado"))
    elif status != STATUS_DRAFT:
        hard.append(g(GATE_STATUS, f"el escenario esta en {status}: solo un DRAFT se promueve"))
    if n_funds <= 0:
        hard.append(g(GATE_WEIGHTS, "el escenario no tiene pesos"))
    elif abs(weight_sum + declared_cash - 1.0) > weight_tolerance:
        hard.append(g(GATE_WEIGHTS, f"los pesos suman {weight_sum:.4f}, no 1.0" if declared_cash <= 0 else
                      f"los pesos suman {weight_sum:.4f} + liquidez declarada {declared_cash:.4f}, no 1.0"))
    if declared_cash > max_cash + 1e-9:
        hard.append(g(GATE_CASH, f"liquidez estructural declarada {declared_cash:.1%} excede el tope {max_cash:.0%} (puerta dura: sin override; "
                      "faltan fondos elegibles no expuestos: refresque datos, amplie el universo o cambie el tope por commit revisado)"))
    if stale_checks:
        hard.append(g(GATE_FRESHNESS, "entradas desactualizadas en la puerta de frescura de P3: " + ", ".join(stale_checks)))
    if exposure_non_eur > budget + 1e-9:
        hard.append(g(GATE_FX, f"exposicion no-EUR {exposure_non_eur:.1%} excede el presupuesto {budget:.0%} (puerta dura: sin override; "
                      "reconstruya la cartera)"))
    # FND-0446: at most one share class of one sub-fund (None = not evaluated); an unreadable input refuses (fail closed). Hard, no override.
    if duplicate_problem:
        hard.append(g(GATE_DUPLICATE_FUND, f"no se pudo comprobar si la cartera repite un fondo ({duplicate_problem}): puerta dura, sin override"))
    for a, b, why in (duplicate_holdings or []):
        hard.append(g(GATE_DUPLICATE_FUND, f"{a} y {b} son clases del mismo fondo ({why}): puerta dura, sin override; reconstruya la cartera"))
    if promotion_freeze:                                         # FND-0492: owner freeze until the R6 reading; hard, no override
        hard.append(g(GATE_PROMOTION_FREEZE, promotion_freeze))
    if report_seal_problem:                                      # FND-0492: the report the owner reads must be the one the generator wrote
        hard.append(g(GATE_REPORT_ALTERED, f"{report_seal_problem} (puerta dura, sin override)"))

    # --- data gates --------------------------------------------------------------------------------------------------------------
    if exceptions_problem:
        hard.append(g(GATE_EXCEPTIONS, f"el historial de residuales aceptados no es fiable (sin override): {exceptions_problem}"))
    if not audit.has_run:
        why = getattr(audit, "selection_note", "")
        hard.append(g(GATE_AUDIT_STALE, "no hay ninguna auditoria persistida del dominio p2_metrics (sin override): ejecute "
                      "run_statistical_audit.py --domain p2 --persist" + (f" [{why}]" if why else "")))
    elif built_at is not None and audit.run_ts is not None and audit.run_ts < built_at:
        hard.append(g(GATE_AUDIT_STALE, f"la ultima auditoria persistida ({audit.run_id}, {audit.run_ts:%Y-%m-%d %H:%M}) es anterior a la "
                      f"construccion del DRAFT ({built_at:%Y-%m-%d %H:%M}): no describe esta cartera (sin override). Ejecute "
                      "run_statistical_audit.py --domain p2 --persist"))
    if audit.has_run:
        for d in audit.on_scenario:
            who = (f"{len(d.isins)} fondos de la cartera: {_names(d.isins)}" if d.isins
                   else "sin ISIN atribuible: se asume que toca la cartera")
            soft.append((GATE_DATA_SCENARIO, g(GATE_DATA_SCENARIO, f"defecto duro {d.rule_id} abierto, {who} ({d.evidence[:140]})")))
        for rule_id, isin, ap_id, expires_at in audit.residuals_on_scenario:
            soft.append((GATE_RESIDUAL_SCENARIO, g(GATE_RESIDUAL_SCENARIO,
                         f"residual aceptado {rule_id} sobre {isin} ({ap_id}, hasta {expires_at}) y el fondo esta en la cartera: un "
                         "residual se tolera en el universo, no en una cartera")))
        if audit.coverage != "OK":
            soft.append((GATE_DATA_COVERAGE, g(GATE_DATA_COVERAGE, f"cobertura de la auditoria DESCONOCIDA: {audit.coverage_detail}")))
        if audit.held_out_on_scenario:
            soft.append((GATE_DATA_COVERAGE, g(GATE_DATA_COVERAGE, f"{len(audit.held_out_on_scenario)} fondos de la cartera quedaron fuera de los "
                         f"bloques transversales de la auditoria (NAV desfasado): {_names(audit.held_out_on_scenario)}")))
        if audit.outside_population:
            soft.append((GATE_DATA_COVERAGE, g(GATE_DATA_COVERAGE, f"{len(audit.outside_population)} fondos de la cartera ya no estan en el "
                         f"universo auditado (In_Current_Universe != 1): {_names(audit.outside_population)}")))
        for d in audit.universe_only:
            hard.append(g(GATE_DATA_UNIVERSE, f"defecto duro {d.rule_id} abierto fuera de la cartera, {len(d.isins)} fondos "
                          f"({_names(d.isins)}) sin residual aceptado vigente (sin override): accept_audit_residual.py --domain p2 "
                          f"--rule {d.rule_id} --ap FND-nnnn --reason \"...\" --apply"))

    # --- PRODUCTION alarm watch (FND-0289) ---------------------------------------------------------------------------------------
    if alarm_watch_problem:
        soft.append((GATE_ALARM_WATCH, g(GATE_ALARM_WATCH, f"no se pudieron leer las alarmas de fund_metric_alerts ({alarm_watch_problem}): "
                     "la vigilancia de fondos en PRODUCCION no se puede comprobar")))
    for r in alarm_watch_increases(alarm_watch or [], alarm_watch_tolerance):
        soft.append((GATE_ALARM_WATCH, g(GATE_ALARM_WATCH, f"{r.isin} en ALARM ({r.rules}) sube de {r.prod_weight:.4f} en PRODUCCION a "
                     f"{r.draft_weight:.4f} en el DRAFT: un fondo en alarma no gana peso")))

    # --- data suspicion on the scenario's funds (FND-0394) --------------------------------------------------------------------
    if data_suspect_problem:
        soft.append((GATE_DATA_SUSPECT, g(GATE_DATA_SUSPECT, f"no se pudo evaluar la sospecha de datos de los fondos de la cartera ({data_suspect_problem}): "
                    "no se puede comprobar")))
    for isin, reason in (data_suspects or []):
        soft.append((GATE_DATA_SUSPECT, g(GATE_DATA_SUSPECT, f"{isin} es sospechoso y esta en la cartera: {reason}")))

    # --- metrics lineage: did the evidence audit judge the stored metrics the DRAFT was built on? (FND-0306) -------------------
    if lineage is not None and lineage[0] != "MATCH":
        soft.append((GATE_METRICS_LINEAGE, g(GATE_METRICS_LINEAGE, f"linaje de metricas {lineage[0]}: {lineage[1]} (reconstruya el DRAFT y vuelva a "
                     "auditar con run_statistical_audit.py --domain p2 --persist; un sello ausente nunca se da por bueno)")))

    if identity is not None and identity[0] != "MATCH":
        soft.append((GATE_AUDIT_IDENTITY, g(GATE_AUDIT_IDENTITY, f"identidad de la auditoria {identity[0]}: {identity[1]} (reconstruya el DRAFT y vuelva a auditar "
                     "con el mismo codigo y configuracion; una identidad ausente nunca se da por buena)")))

    verdict = PromotionVerdict(blockers=hard)
    if not soft:
        return verdict
    reason = (accept_alarms or "").strip()
    ap = (accept_ap or "").strip().upper()
    if reason and AP_RE.match(ap) and ap_exists is True:           # FND-0433: fail-closed, only a VERIFIED ticket covers an override (None = could not be checked)
        verdict.overridden = list(soft)
    else:
        verdict.blockers.extend(text for _code, text in soft)
        if reason and not AP_RE.match(ap):
            verdict.blockers.append(g(GATE_OVERRIDE_AP, "--accept-alarms exige --ap FND-nnnn (el ticket que corrige la causa): sin el, "
                                      "el override no se aplica"))
        elif reason and ap_exists is False:
            verdict.blockers.append(g(GATE_OVERRIDE_AP, f"--ap {ap} no existe en gestion.backlog: el override no se aplica"))
        elif reason and ap_exists is None:
            verdict.blockers.append(g(GATE_OVERRIDE_AP, f"--ap {ap} no se pudo comprobar en gestion.backlog (FONDOS_BACKLOG_PG_DSN no definida o sin conexion): "
                                      "el override no se aplica; con la comprobacion caida la promocion se rechaza (fail-closed, decision del propietario "
                                      "2026-11-19, FND-0433). Restablezca la conexion y repita"))
        else:
            verdict.blockers.append("(--accept-alarms \"motivo\" --ap FND-nnnn cubre los defectos y huecos de cobertura de la CARTERA "
                                    "y la vigilancia de alarmas)")
    return verdict


def promotion_blockers(**kw) -> list:
    """Thin wrapper over evaluate_promotion for callers that only need the refusal list."""
    return evaluate_promotion(**kw).blockers


def signoff_line(audit, overridden: list, ap: Optional[str] = None, reason: Optional[str] = None) -> str:
    """One machine-readable line for the promotion note: what the data gate looked at and what it let through. The audit trail of a
    promotion (ingestion_log, step P3_SCENARIO_PROMOTED) carries it, so 'what was accepted' is in the record, not in a chat."""
    parts = [f"audit {audit.run_id or 'none'}",
             f"defects on scenario {sum(len(d.isins) or 1 for d in audit.on_scenario)}",
             f"universe-only open {sum(len(d.isins) for d in audit.universe_only)}",
             f"anomalies on scenario {len(audit.anomalies_on_scenario)} (informational)"]
    if audit.covered_by_residual:
        aps = sorted({r[2] for r in audit.covered_by_residual})
        until = min(r[3] for r in audit.covered_by_residual)
        parts.append(f"covered by residual {len({r[1] for r in audit.covered_by_residual})} ISINs ({', '.join(aps)}, until {until})")
    for code, _text in overridden:
        parts.append(f"[OVERRIDE:{code}] {ap}: {(reason or '').strip()}")
    return "; ".join(parts)


def record_lineage_shadow(conn, scenario_id: str, username: str, results: dict) -> None:
    """ONE `ingestion_log` row (step P3_PROMOTION_LINEAGE_SHADOW, status SHADOW) with the three lineage verdicts of a real promotion attempt while
    PROMOTION_AUDIT_IDENTITY_GATE_ENABLED is OFF (FND-0306): the measurement the owner asked for before the gate may refuse. Commits only its own insert; the
    caller treats a failure as a warning (the promotion decision never depends on it)."""
    parts = " | ".join(f"{name}={state}: {detail}" for name, (state, detail) in sorted(results.items()))
    message = f"lineage shadow for scenario {scenario_id} by {username}: {parts}"
    try:
        conn.execute("INSERT INTO ingestion_log (isin, step, status, message, created_at) VALUES (NULL, %s, 'SHADOW', %s, now())",
                     (STEP_LINEAGE_SHADOW, message[:4000]))
        conn.commit()
    except Exception:                                        # noqa: BLE001
        try:
            conn.rollback()
        except Exception:                                    # noqa: BLE001
            pass
        raise


def record_blocked(conn, scenario_id: str, username: str, blockers: list) -> None:
    """Audit row for a refused promotion (ONE `ingestion_log` row, step P3_SCENARIO_PROMOTION_BLOCKED): a refusal leaves a trace.
    Commits only its own insert; never raises into the caller's refusal path (the refusal stands whether or not the row is written)."""
    message = f"promotion of scenario {scenario_id} refused for {username}: " + " | ".join(blockers)
    try:
        conn.execute("INSERT INTO ingestion_log (isin, step, status, message, created_at) VALUES (NULL, %s, 'BLOCKED', %s, now())",
                     (STEP_BLOCKED, message[:4000]))
        conn.commit()
    except Exception:                                        # noqa: BLE001 -- the audit write must not mask the refusal
        try:
            conn.rollback()
        except Exception:                                    # noqa: BLE001
            pass
        raise


def promote(conn, scenario_id: str, username: str, note: str = "") -> Optional[str]:
    """DRAFT -> PRODUCTION in ONE transaction: the previous PRODUCTION becomes ARCHIVED and is recorded in `supersedes`, and the audit row
    (control.ingestion_log, step P3_SCENARIO_PROMOTED) commits with it -- a promotion that cannot be audited does not happen.
    Returns the superseded id (or None). Raises ScenarioLifecycleError when the scenario is not a DRAFT."""
    try:
        prev = production_scenario_id(conn, exclude_id=scenario_id)
        conn.execute("UPDATE portfolio_scenarios SET status = 'ARCHIVED' WHERE status = 'PRODUCTION'")
        cur = conn.execute(
            "UPDATE portfolio_scenarios SET status = 'PRODUCTION', promoted_at = now(), promoted_by = %s, supersedes = %s "
            "WHERE scenario_id = %s AND status = 'DRAFT'", (username, prev, scenario_id))
        if cur.rowcount != 1:
            raise ScenarioLifecycleError(f"'{scenario_id}' no es un DRAFT existente: no se promueve")
        message = (f"scenario {scenario_id} promoted to PRODUCTION by {username}; supersedes {prev or 'none'}"
                   + (f"; {note}" if note else ""))
        conn.execute("INSERT INTO ingestion_log (isin, step, status, message, created_at) VALUES (NULL, %s, 'OK', %s, now())",
                     (STEP_PROMOTED, message))
        conn.commit()
        return prev
    except Exception:
        conn.rollback()
        raise
