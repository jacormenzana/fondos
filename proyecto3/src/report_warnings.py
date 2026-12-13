# proyecto3/src/report_warnings.py
# -*- coding: utf-8 -*-
"""
Warning block of a scenario (FND-0492 Phase 1a): printed on the report cover and by the promotion command. WARN ONLY: it never
changes the selection, never blocks a promotion, and an input it cannot read is printed as such (never a silent empty block).

  - suspected same-underlying pairs: the same fund_family_id, or near-identical monthly returns ACROSS ANY MANAGER (the promotion gate's
    rule 2, proyecto3/src/duplicate_holdings.py, asks for the SAME manager; two trackers of one index also match, so these are "suspected",
    FND-0455);
  - houses above the per-manager cap under the house key (shared/manager_groups.py): the builder caps on the raw manager string (FND-0490);
  - manager strings of the scenario in the drift list (unmapped names that share a first word with another name of the universe);
  - exit terms (FND-0495): selected funds the exit-terms rule would exclude, and those whose KID does not state them or is too old; shown with the rule ON or OFF;
  - US share: index funds (stored Strategy Indexado / Pasivo, FND-0494: it undercounts) and US equity (Fund_Nature + Geography).
The pure functions take plain rows; `collect` reads the database.
"""

from datetime import date

from shared import exit_terms as _exit
from shared import manager_groups as _mg
from proyecto3.src import duplicate_holdings as _dup

US_GEOGRAPHY = "North America"      # fund_master.Geography is stored in English (the SCHEMA_REFERENCE row still lists Spanish values)
EQUITY_NATURE = "Renta Variable"
INDEX_STRATEGIES = ("Indexado", "Pasivo")
WEIGHT_ROUNDING = 0.001      # stored master weights are rounded to 4 decimals: up to 10 funds of one house add at most this
TITLE = "AVISOS (no bloquean ni cambian la seleccion; FND-0492)"


def same_underlying_suspects(holdings: list, returns: dict, *, min_corr: float, max_mad: float, min_months: int, min_vol: float) -> list:
    """[(isin_a, isin_b, reason)]: duplicate_pairs with the manager condition lifted (every holding gets the same manager key)."""
    anyone = [{**h, "manager": "*"} for h in holdings]
    pairs = _dup.duplicate_pairs(anyone, returns, min_corr=min_corr, max_mad=max_mad, min_months=min_months, min_vol=min_vol)
    return [(a, b, why.replace(", same manager", ", cualquier gestora")) for a, b, why in pairs]


def us_shares(rows) -> dict:
    """rows of (weight, fund_nature, geography, strategy) -> {'us_index': w, 'us_equity': w, 'total': w}."""
    out = {"us_index": 0.0, "us_equity": 0.0, "total": 0.0}
    for weight, nature, geography, strategy in rows:
        w = float(weight or 0.0)
        out["total"] += w
        if geography == US_GEOGRAPHY and strategy in INDEX_STRATEGIES:
            out["us_index"] += w
        if geography == US_GEOGRAPHY and nature == EQUITY_NATURE:
            out["us_equity"] += w
    return out


def warning_lines(w: dict) -> list:
    """The printable lines of a collected block `w` (keys: suspects, breaches, cap, unmapped, us, error)."""
    if w.get("error"):
        return [f"AVISOS NO CALCULABLES: {w['error']}"]
    lines = []
    for a, b, why in w["suspects"]:
        lines.append(f"Posible mismo subyacente: {a} / {b} ({why})")
    for house, isins in sorted(w["breaches"].items(), key=lambda kv: str(kv[0])):
        name = " / ".join(map(str, house)) if isinstance(house, tuple) else house
        lines.append(f"Casa gestora por encima del {w['cap']}: {name} x{len(isins)} ({', '.join(isins)})")
    for name in w["unmapped"]:
        lines.append(f"Gestora sin casa declarada (shared/manager_groups.py): {name}")
    for isin, text in sorted(w.get("exit_terms", {}).items()):
        lines.append(f"Condiciones de salida{'' if w.get('exit_rule_on') else ' (regla P3_EXIT_TERMS_ENABLED OFF, informativo)'}: {isin} {text}")
    us = w["us"]
    lines.append(f"Peso Norteamerica (Geography North America): indexados {us['us_index']:.1%} (atributo Strategy; puede infra-contar, FND-0494), "
                 f"renta variable {us['us_equity']:.1%}")
    if not w["suspects"] and not w["breaches"] and not w["unmapped"]:
        lines.insert(0, "Sin pares sospechosos, sin casas por encima del tope, sin gestoras sin casa.")
    return lines


def collect(conn, scenario_id: str) -> dict:
    """The block of `scenario_id`. A read failure returns {'error': ...} (printed), never raises: these are warnings."""
    from shared import config as cfg
    from proyecto3.src import manager_rule as _rule
    from proyecto3.src.portfolio_builder import MAX_FUNDS_PER_MGR
    rule = _rule.parse(cfg.P3_MANAGER_RULE)
    try:
        rows = conn.execute(
            "SELECT pw.isin, pw.weight, fm.Fund_Nature, fm.Geography, fm.Strategy, fm.Management_Company FROM portfolio_weights pw"
            " JOIN fund_master fm ON fm.ISIN = pw.isin WHERE pw.scenario_id = %s", (scenario_id,)).fetchall()
        isins = sorted({r[0] for r in rows})
        holdings = _dup.load_holdings(conn, isins)
        returns = _dup.load_returns(conn, isins, cfg.DUPLICATE_FUND_WINDOW_MONTHS) if len(isins) > 1 else {}
        universe = [r[0] for r in conn.execute(
            "SELECT DISTINCT management_company FROM fund_master WHERE in_current_universe = 1").fetchall()]
        exit_terms = {}
        if _exit.columns_present(conn):                          # absent until the owner applies the migration: no line rather than a false silence
            reasons, warnings = _exit.reasons_and_warnings(_exit.load_exit_terms(conn), cfg.P3_EXIT_WINDOW_MAX_BD,
                                                           _exit.oldest_kid_date(date.today(), cfg.P3_EXIT_KID_MAX_AGE_YEARS))
            exit_terms = {i: t for i in isins if (t := reasons.get(i) or warnings.get(i))}
    except Exception as exc:                                     # noqa: BLE001 -- a warning block never stops the report
        try:
            conn.rollback()                                      # leave the connection usable for the rest of the report
        except Exception:                                        # noqa: BLE001
            pass
        return {"error": f"{type(exc).__name__}: {str(exc).splitlines()[0][:160]}"}
    drift = set(_mg.drift(universe))
    return {
        "suspects": same_underlying_suspects(holdings, returns, min_corr=cfg.DUPLICATE_FUND_MIN_CORR, max_mad=cfg.DUPLICATE_FUND_MAX_MAD,
                                             min_months=cfg.DUPLICATE_FUND_MIN_MONTHS, min_vol=cfg.DUPLICATE_FUND_MIN_VOL),
        # "legacy": the houses above the old count, which the builder does not see; otherwise the houses above the rule the builder applies (expected: none)
        "breaches": (_mg.breaches([(r[0], r[5]) for r in rows], MAX_FUNDS_PER_MGR) if rule.legacy
                     else _rule.breaches(rule, [(r[0], r[5], r[2], float(r[1])) for r in rows], tolerance=WEIGHT_ROUNDING)),
        "cap": f"tope de {MAX_FUNDS_PER_MGR} fondos" if rule.legacy else rule.describe(),
        "unmapped": sorted({r[5] for r in rows if r[5] in drift}),
        "us": us_shares([(r[1], r[2], r[3], r[4]) for r in rows]),
        "exit_terms": exit_terms, "exit_rule_on": cfg.P3_EXIT_TERMS_ENABLED,
        "error": None,
    }
