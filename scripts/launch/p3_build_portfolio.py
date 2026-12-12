# scripts/launch/p3_build_portfolio.py
# -*- coding: utf-8 -*-
"""
Orquesta el ciclo completo de construccion de cartera P3: clasifica el
regimen actual, puntua todos los fondos (fund_scores) y construye/persiste
la cartera maestra (portfolio_scenarios, portfolio_weights).

Fase 3c (P3 optimization plan, 2026-09-18): antes, este ciclo solo se
ejecutaba a mano encadenando scripts/test/test_scorer.py +
scripts/test/test_portfolio.py (herramientas de debug de un solo paso, con
import paths desactualizados -- proyecto2.src.db en vez de shared.db) --
P3_generateReport.bat solo genera el informe a partir de lo que ya este
persistido; nada automatizaba clasificar -> puntuar -> construir en un solo
paso reproducible.

Invocado por scripts/launch/P3_buildPortfolio.bat. Tambien ejecutable
directamente para debug:
    C:\\Users\\jacor\\.conda\\envs\\des\\python.exe scripts\\launch\\p3_build_portfolio.py [scenario_id]

Opciones: --dry-run, --allow-stale, --replace-draft, --no-shadow (construccion de MEDICION: no escribe ninguna fila de las sombras
hacia delante, la evidencia de R6; el lector de R6 toma la ULTIMA fila de cada mes y una medicion la sustituiria).
"""

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_ROOT))

from shared.config import MAX_NON_EUR_UNHEDGED_WEIGHT, MAX_PORTFOLIO_CASH_WEIGHT, P3_EXIT_STALE_INPUTS
from shared.db import get_connection
from shared.eur_nav import assert_release_coupling   # FND-0243 D4
from proyecto3.src.data_freshness import check_universe_freshness, format_report, stale_checks
from proyecto3.src.regime_classifier import RegimeClassifier
from proyecto3.src.fund_scorer import score_funds
from proyecto3.src.portfolio_builder import PortfolioBuilder
from proyecto3.src import scenario_lifecycle as lifecycle
from shared import fx_exposure


def _default_scenario_id(regime: str, date=None) -> str:
    """cartera_<regimen>_<YYYYMM>_b<YYYYMMDDHHMMSS>: unico por construccion. Antes era cartera_<regimen>_<YYYYMM> y reconstruir en el
    mismo mes y regimen sobrescribia la cartera anterior (2026-10-10). `date` se conserva por compatibilidad y ya no interviene."""
    return lifecycle.build_scenario_id(regime)


MEASUREMENT_LINE = "MEASUREMENT BUILD: no R6 evidence written (--no-shadow): no hysteresis, fee-penalty or baseline shadow row."


def main(scenario_id: str | None = None, dry_run: bool = False, allow_stale: bool = False,
         replace_draft: bool = False, no_shadow: bool = False) -> int:
    assert_release_coupling()   # FND-0243 D4: EUR view and FND-0235 switches move together
    from proyecto3.src.scorer_config import assert_no_overlay
    assert_no_overlay("p3_build_portfolio")   # FND-0303: a PIT experiment's parameter overlay never builds a live portfolio
    if no_shadow:
        print(MEASUREMENT_LINE)          # printed first, so a dry run proves the launcher forwarded the flag
        print()
    conn = get_connection()
    clf  = RegimeClassifier(conn)

    # FND-0098: refuse to score/persist a portfolio from outdated NAV / macro / universe data.
    # A dry-run persists nothing, so it only warns; --allow-stale overrides (loudly) a real run.
    checks = check_universe_freshness(conn, clf)
    print(format_report(checks))
    print()
    _stale = stale_checks(checks)
    if _stale:
        _names = ", ".join(c.name for c in _stale)
        if dry_run or allow_stale:
            print(f"AVISO: entradas desactualizadas ({_names}) -- continuando por "
                  f"{'--dry-run' if dry_run else '--allow-stale'}.")
            print()
        else:
            print(f"ERROR: entradas desactualizadas ({_names}) -- abortando sin puntuar ni "
                  f"persistir. Refresque los datos (P2_discoverLoadMetrics.bat / harvest) o "
                  f"use --allow-stale bajo su responsabilidad.")
            return P3_EXIT_STALE_INPUTS

    reg  = clf.classify_current()

    if not scenario_id:
        scenario_id = _default_scenario_id(reg.regime, reg.date)

    # An --allow-stale override of a real run is never silent (FND-0244 follow-up): it is recorded BEFORE anything is persisted, and a
    # bypass that cannot be recorded does not run.
    if _stale and allow_stale and not dry_run:
        from shared.family_refresh import pending_family_refresh
        from shared.gate_bypass import record_gate_bypass
        try:
            _rec = record_gate_bypass(conn, [(c.name, c.detail) for c in _stale], scenario_id, pending_family_refresh(conn))
            conn.commit()                                       # durable BEFORE anything is scored or persisted
        except Exception as exc:
            conn.rollback()
            print(f"ERROR: no se pudo registrar la auditoria de --allow-stale ({type(exc).__name__}: {str(exc)[:160]}) -- "
                  f"abortando sin puntuar ni persistir.")
            return 1
        print(f"AUDITORIA --allow-stale registrada: ingestion_log={_rec['ingestion_log']} filas, audit_finding={_rec['audit_finding']}, "
              f"cycle_flag={'si' if _rec['cycle_flag'] else 'no'} (control.v_p3_gate_bypass las lee).")
        print()

    print(clf.current_regime_report())
    print()

    if not dry_run:
        print(f"Historico de regimenes persistido: {clf.persist_history()} filas (gold.regime_history).")
        print()

    print(f"Scenario: {scenario_id}" + (" (dry-run, sin persistir)" if dry_run else ""))
    print()

    scores = score_funds(conn, reg, dry_run=dry_run)
    if scores.empty:
        print("ERROR: score_funds no devolvio filas -- abortando "
              "(ver mensaje anterior de fund_scorer).")
        return 1
    print(f"Fondos puntuados: {len(scores)}")
    print()

    builder   = PortfolioBuilder(conn)
    try:
        portfolio = builder.build(reg, scenario_id=scenario_id, dry_run=dry_run, replace_draft=replace_draft)
    except lifecycle.ScenarioExists as exc:
        print(f"ERROR: {exc}")
        return lifecycle.EXIT_NO_SCENARIO
    print(portfolio.summary())

    # Currency exposure (owner decision 2026-10-11: budget MAX_NON_EUR_UNHEDGED_WEIGHT; binding at construction with
    # FX_EXPOSURE_CONSTRAINT_ENABLED, so an AVISO here means the constraint is off or the pool had no non-exposed funds left).
    weights = {f["isin"]: f["master_weight"] for f in portfolio.all_funds}
    expo = fx_exposure.portfolio_summary(conn, weights, MAX_NON_EUR_UNHEDGED_WEIGHT)
    print()
    print(("AVISO: " if expo["over_budget"] else "") + fx_exposure.format_line(expo))
    cash = portfolio.cash_weight
    print(("AVISO: " if cash > MAX_PORTFOLIO_CASH_WEIGHT else "")
          + f"Liquidez estructural declarada: {cash:.1%} (tope de promocion {MAX_PORTFOLIO_CASH_WEIGHT:.0%})"
          + (" -- el escenario NO sera promovible" if cash > MAX_PORTFOLIO_CASH_WEIGHT else ""))
    _selection_health(conn, scores, portfolio, reg)
    _class_access_health(conn, weights)
    _hold_and_credit_watch(conn, portfolio)
    if not dry_run:
        print(f"Escenario '{scenario_id}' creado como DRAFT. No se promueve solo: p3_promote_scenario.py {scenario_id}")
        _run_shadows(conn, builder, reg, scenario_id, portfolio, no_shadow=no_shadow)

    return 0


def _run_shadows(conn, builder, reg, scenario_id, portfolio, no_shadow: bool = False) -> int:
    """The three forward shadows of a persisted DRAFT, in order; returns how many ran. With `no_shadow` (a measurement build, plan of
    2026-12-12, item 0.1) none runs: the R6 reader (scripts/audit/p3/p3_shadow_read.py) takes the LAST shadow row of each calendar month,
    so a measurement build would replace the month's R6 evidence."""
    if no_shadow:
        print(MEASUREMENT_LINE)
        return 0
    for shadow in (_hysteresis_shadow, _fee_penalty_shadow, _baseline_shadow):
        shadow(conn, builder, reg, scenario_id, portfolio)
    return 3


_FLAGS = ("--dry-run", "--allow-stale", "--replace-draft", "--no-shadow")


def parse_args(argv: list) -> dict:
    """The launcher's argv (P3_buildPortfolio.bat forwards everything but its own audit options) as main()'s keyword arguments."""
    positional = [a for a in argv if a not in _FLAGS]
    return dict(scenario_id=positional[0] if positional else None, dry_run="--dry-run" in argv, allow_stale="--allow-stale" in argv,
                replace_draft="--replace-draft" in argv, no_shadow="--no-shadow" in argv)


def _selection_health(conn, scores, portfolio, reg) -> None:
    """FND-0430 / P3-1.6: the live selection_health block (report-only). Fail-soft by construction: it returns nothing, so it can never change the DRAFT, the RC or a gate; every read runs in its own
    savepoint, so a failed query cannot leave the build's transaction aborted for what follows (the hysteresis shadow)."""
    try:
        import datetime as dt
        from shared.config import P3_SELECTION_HEALTH_ENABLED, P3_SELECTION_HEALTH_LIMITS, SHORT_HORIZON_SCORING_ENABLED
        from proyecto3.src import fund_scorer
        from proyecto3.src import selection_health as health

        def own_savepoint(read):
            def run(c, *args):
                with c.transaction():
                    return read(c, *args)
            return run

        weights = {}
        for sub, w in fund_scorer.SUBPORTFOLIO_WEIGHTS.items():          # the base-score weights compute_base_scores applies, short-horizon ones included when that switch is on
            weights[sub] = {**dict(w), **(dict(fund_scorer.SHORT_HORIZON_WEIGHTS.get(sub, {})) if SHORT_HORIZON_SCORING_ENABLED else {})}
        line = health.run_live(
            conn, scores, portfolio, enabled=P3_SELECTION_HEALTH_ENABLED, limits=P3_SELECTION_HEALTH_LIMITS, today=dt.date.today(), weights=weights,
            load_previous=own_savepoint(health.load_previous_run), load_managers=own_savepoint(health.load_managers),
            load_metrics=own_savepoint(lambda c: fund_scorer.load_fund_metrics_for_scoring(c, regime=reg.regime)))
        if line:
            print()
            print(line)
    except Exception as exc:                                  # noqa: BLE001 -- the monitors report; they never refuse a build
        print(f"AVISO: selection_health not run ({type(exc).__name__}: {str(exc)[:160]})")


def _class_access_health(conn, weights) -> None:
    """FND-0475 S4: the class_access_health line (report-only). Fail-soft and in its own savepoint, like _selection_health: it can never change the DRAFT,
    the RC or a gate. Silent before the FND-0475 migrations."""
    try:
        import datetime as dt
        from shared import class_access, config
        with conn.transaction():
            if not class_access.inputs_present(conn):
                return
            eff = class_access.access_verdicts(conn, dt.date.today(), config.CLASS_ACCESS_MIN_CAP, config.CLASS_ACCESS_RESTRICTION_FILTER_ENABLED)
            active = {r[0] for r in conn.execute("SELECT isin FROM fund_master WHERE in_current_universe = 1").fetchall()}
            failing = class_access.factsheet_failing(conn)
        print(class_access.health_line(eff, active, sorted(weights), failing))
    except Exception as exc:                                  # noqa: BLE001 -- a monitor reports; it never refuses a build
        print(f"AVISO: class_access_health not run ({type(exc).__name__}: {str(exc)[:160]})")


def _hold_and_credit_watch(conn, portfolio) -> None:
    """FND-0402 S0 (report-only): data holds about to expire or already lapsed, and the credit watch over the selected Defensiva funds. Fail-soft, the read in its own savepoint:
    it can never change the DRAFT, the RC or a gate."""
    try:
        import datetime as dt
        from shared import config, credit_breakdown, data_hold
        for line in data_hold.attention_lines(config.P3_DATA_HOLDS, dt.date.today(), config.P3_DATA_HOLD_WARN_DAYS):
            print(f"AVISO: {line}")
        from proyecto3.src import scenario_lifecycle                # FND-0492: the promotion freeze's expiry warning (the build itself is never refused)
        _, freeze_warnings = scenario_lifecycle.promotion_freeze_verdict(config.P3_PROMOTION_FREEZE, dt.date.today(), config.P3_PROMOTION_FREEZE_WARN_DAYS)
        for line in freeze_warnings:
            print(f"AVISO: {line}")
        defensiva = [f["isin"] for f in portfolio.all_funds if f.get("subportfolio") == "Defensiva"]
        for line in credit_breakdown.watch(conn, defensiva):
            print(f"AVISO: {line}")
    except Exception as exc:                                  # noqa: BLE001 -- a monitor reports; it never refuses a build
        print(f"AVISO: hold / credit watch not run ({type(exc).__name__}: {str(exc)[:160]})")


def _hysteresis_shadow(conn, builder, reg, scenario_id, portfolio) -> None:
    """FND-0158: the monthly hysteresis SHADOW, after the DRAFT is persisted. Fail-soft by construction: nothing here can change the DRAFT or the RC."""
    try:
        from shared.config import P3_HYSTERESIS_SHADOW_ENABLED, P3_SHADOW_COMPARISON_DISPLAY_ENABLED, ROTATION_COST_GATE_ENABLED
        from proyecto3.src import hysteresis_shadow as shadow
        from proyecto3.src.portfolio_builder import HYSTERESIS_BAND, estimate_rotation_cost
        ident = portfolio.macro_context.get("build_identity") or {}
        line = shadow.shadow_after_build(
            conn, builder, reg, scenario_id, portfolio, enabled=P3_HYSTERESIS_SHADOW_ENABLED, band=HYSTERESIS_BAND,
            cost_fn=lambda out, into: estimate_rotation_cost(conn, out, into), identity=dict(ident),
            rotation_gate_enabled=ROTATION_COST_GATE_ENABLED, show_comparisons=P3_SHADOW_COMPARISON_DISPLAY_ENABLED)
        if line:
            print()
            print(line)
    except Exception as exc:                                  # noqa: BLE001 -- the shadow measures; it never refuses a build
        print(f"AVISO: hysteresis shadow not run ({type(exc).__name__}: {str(exc)[:160]})")


def _fee_penalty_shadow(conn, builder, reg, scenario_id, portfolio) -> None:
    """P3-7: the monthly forward SHADOW of the AC arm (band + one-off fee penalty), after the DRAFT is persisted and after the hysteresis shadow. Fail-soft by construction: nothing here can change the
    DRAFT or the RC, and nothing is persisted but one ingestion_log row (the penalty scores are recomputed in memory)."""
    try:
        from shared.config import P3_FEE_PENALTY_SHADOW_ENABLED, P3_FEE_PENALTY_SHADOW_H_YEARS, P3_SHADOW_COMPARISON_DISPLAY_ENABLED, ROTATION_COST_GATE_ENABLED
        from proyecto3.src import fee_penalty_shadow as penalty
        from proyecto3.src import fund_scorer
        from proyecto3.src import ranking_levers as RL
        from proyecto3.src.portfolio_builder import HYSTERESIS_BAND, estimate_rotation_cost
        ident = portfolio.macro_context.get("build_identity") or {}
        line = penalty.shadow_after_build(
            conn, builder, reg, scenario_id, portfolio, enabled=P3_FEE_PENALTY_SHADOW_ENABLED, band=HYSTERESIS_BAND, h_years=P3_FEE_PENALTY_SHADOW_H_YEARS,
            rescore=lambda: penalty.rescore_candidates(
                conn, reg.regime, P3_FEE_PENALTY_SHADOW_H_YEARS, load_metrics=fund_scorer.load_fund_metrics_for_scoring,
                score_from_df=fund_scorer.score_funds_from_df, base_levers=RL.LeverConfig.from_config(), count_unknown_fees=RL.l4_penalty),
            cost_fn=lambda out, into: estimate_rotation_cost(conn, out, into), identity=dict(ident), rotation_gate_enabled=ROTATION_COST_GATE_ENABLED,
            show_comparisons=P3_SHADOW_COMPARISON_DISPLAY_ENABLED)
        if line:
            print()
            print(line)
    except Exception as exc:                                  # noqa: BLE001 -- the shadow measures; it never refuses a build
        print(f"AVISO: fee-penalty shadow not run ({type(exc).__name__}: {str(exc)[:160]})")


def _baseline_shadow(conn, builder, reg, scenario_id, portfolio) -> None:
    """FND-0445: the BASELINE shadow (arm L: no fee penalty, no incumbents), after the DRAFT is persisted and after the other two shadows (its first chain row reads the AC row of an earlier build).
    Fail-soft by construction: nothing here can change the DRAFT or the RC, and nothing is persisted but ingestion_log rows."""
    try:
        import pandas as pd
        from shared.config import (P3_BASELINE_SHADOW_ENABLED, P3_L4_FEE_PENALTY_ENABLED, P3_L4_H_YEARS, PORTFOLIO_HYSTERESIS_ENABLED,
                                   ROTATION_COST_GATE_ENABLED)
        from proyecto3.src import baseline_shadow as baseline
        from proyecto3.src import fund_scorer
        from proyecto3.src import ranking_levers as RL
        from proyecto3.src.portfolio_builder import estimate_rotation_cost
        from proyecto3.src.score_candidates import load_current_candidates
        ident = portfolio.macro_context.get("build_identity") or {}
        line = baseline.shadow_after_build(
            conn, builder, reg, scenario_id, portfolio, enabled=P3_BASELINE_SHADOW_ENABLED,
            live_flags={"PORTFOLIO_HYSTERESIS_ENABLED": PORTFOLIO_HYSTERESIS_ENABLED, "P3_L4_FEE_PENALTY_ENABLED": P3_L4_FEE_PENALTY_ENABLED,
                        "P3_L4_H_YEARS": P3_L4_H_YEARS},
            rescore=lambda: baseline.rescore_candidates(
                conn, reg.regime, load_metrics=fund_scorer.load_fund_metrics_for_scoring,
                score_from_df=fund_scorer.score_funds_from_df, base_levers=RL.LeverConfig.from_config()),
            # the live pool block by block, as build() read it: ties keep the order the DRAFT saw
            live_order=lambda: pd.concat([load_current_candidates(conn, "v1", reg.regime, sub) for sub in reg.weights], ignore_index=True),
            cost_fn=lambda out, into: estimate_rotation_cost(conn, out, into), identity=dict(ident), rotation_gate_enabled=ROTATION_COST_GATE_ENABLED)
        if line:
            print()
            print(line)
    except Exception as exc:                                  # noqa: BLE001 -- the shadow measures; it never refuses a build
        print(f"AVISO: baseline shadow not run ({type(exc).__name__}: {str(exc)[:160]})")


if __name__ == "__main__":
    _kw = parse_args(sys.argv[1:])

    from shared.backlog_client import capture_exceptions
    with capture_exceptions(object_name="p3_build_portfolio.py", object_type="JOB"):
        _rc = main(**_kw)
    sys.exit(_rc)
