# -*- coding: utf-8 -*-
"""
class_access.py -- share-class access terms: the stored distributor terms and the parse canary (FND-0475).

    from shared.class_access import load_latest_terms, canary_check
    terms = load_latest_terms(conn)                      # {isin: row dict}, the latest document per ISIN
    report = canary_check(parsed_by_isin, n_attempted)   # report["verdict"]: 'ok' | 'warn' | 'withhold'

Reads `silver.fund_distributor_terms` (db/pg/20_silver.sql); written by proyecto1/harvest/p1_factsheet_sync.py. The access predicate and the sibling
search (S4) will live here too, so the report, the promotion printout and the P3 filter share one rule (P#11).

The canary checks PARSE FIDELITY, not truth: it holds what DB's factsheet prints for 12 share classes whose documents were read by hand on
2026-11-30 (Phase A, `doc/analisis/P1/ANALISIS_CLASE_ACCESO_MINIMO.md`). iShares D2 (LU1811365029) is a known DB data error kept on purpose: the
canary expects what DB prints; the KID tie-break (S4) is what makes it unknown. One mismatch warns; two or more, or a parse coverage below
CANARY_MIN_COVERAGE on a run of at least CANARY_COVERAGE_MIN_N documents, withhold the run's upsert (a template change must not overwrite good
terms with bad ones).
"""
from __future__ import annotations

from typing import Optional

TABLE = "silver.fund_distributor_terms"
DISTRIBUTOR_DB = "DB"
CANARY_MIN_COVERAGE = 0.98
CANARY_COVERAGE_MIN_N = 50          # below this many documents the coverage is reported, not gated (the canary alone judges a small run)
CANARY_WARN_AT, CANARY_WITHHOLD_AT = 1, 2
_TOL = 1e-6

# isin: (min_initial, min_ccy, min_source). None in min_ccy = not compared. Confirmed 2026-12-01 against the committed parser on the Phase A texts.
CANARY = {
    "LU0690374029": (5_000_000.0, "EUR", "own_row"),    # Fundsmith Equity I
    "LU0690375182": (2_000.0, "EUR", "own_row"),        # Fundsmith Equity T
    "IE00B8JDQ960": (5_000_000.0, "USD", "own_row"),    # PIMCO Income I
    "IE00B8N0MW85": (1_000.0, "USD", "own_row"),        # PIMCO Income E
    "LU0474963815": (50_000_000.0, "EUR", "own_row"),   # Pictet ST Money Market EUR J
    "LU1663960265": (0.0, "EUR", "own_row"),            # DWS TFC
    "FR0000989626": (0.0, "EUR", "own_row"),            # Groupama Tresorerie IC
    "LU0572586674": (0.0, "EUR", "own_row"),            # Alken Absolute Return Europe I
    "LU1761538575": (0.0, "EUR", "own_row"),            # MFS Prudent Capital W1
    "LU1331971769": (1.0, "SHR", "own_row"),            # Eleva Absolute Return Europe A1
    "LU2098119287": (None, None, "conflict"),           # Tikehau Short Duration SF: duplicate own rows across the cap
    "LU1811365029": (5_000.0, "USD", "own_row"),        # iShares EM Gov Bond D2: DB data error (prospectus USD 100,000), kept on purpose
}

_COLUMNS = ("isin", "distributor", "as_of", "as_of_source", "min_initial", "min_ccy", "min_source", "hdr_min", "row_min", "entry_applied_pct",
            "class_code", "name_stem", "parse_status", "doc_lang", "doc_href", "last_seen_at")


def load_latest_terms(conn, distributor: str = DISTRIBUTOR_DB) -> dict:
    """{isin: {column: value}} with ONE row per ISIN: the latest document date (as_of), ties broken by the latest last_seen_at.
    Read-only. Raises when the table is absent (the migration is applied before any code that reads it)."""
    cur = conn.execute(
        "SELECT DISTINCT ON (isin) isin, distributor, as_of, as_of_source, min_initial, min_ccy, min_source, hdr_min, row_min, entry_applied_pct,"
        " class_code, name_stem, parse_status, doc_lang, doc_href, last_seen_at"
        " FROM silver.fund_distributor_terms WHERE distributor = %s ORDER BY isin, as_of DESC, last_seen_at DESC", (distributor,))
    return {row[0]: dict(zip(_COLUMNS, tuple(row))) for row in cur.fetchall()}


def terms_table_present(conn) -> bool:
    """True when the table exists (a writer checks it first and names the migration when it does not)."""
    return bool(conn.execute("SELECT to_regclass(%s) IS NOT NULL", (TABLE,)).fetchone()[0])


def _same_number(a, b) -> bool:
    if a is None or b is None:
        return a is None and b is None
    return abs(float(a) - float(b)) <= _TOL


def canary_mismatch(isin: str, terms: Optional[dict]) -> Optional[str]:
    """None when `terms` (a parse_factsheet result or a stored row) matches the canary for `isin`, else a one-line reason. Pure."""
    exp_min, exp_ccy, exp_src = CANARY[isin]
    if terms is None:
        return "not parsed"
    got_min, got_ccy, got_src = terms.get("min_initial"), terms.get("min_ccy"), terms.get("min_source")
    diffs = []
    if not _same_number(exp_min, got_min):
        diffs.append(f"min_initial {got_min!r} != {exp_min!r}")
    if exp_ccy is not None and got_ccy != exp_ccy:
        diffs.append(f"min_ccy {got_ccy!r} != {exp_ccy!r}")
    if got_src != exp_src:
        diffs.append(f"min_source {got_src!r} != {exp_src!r}")
    return "; ".join(diffs) or None


def is_covered(terms: Optional[dict]) -> bool:
    """The parser found the document's minimum statement: own row, header or a conflict between them (a conflict is a successful read whose
    verdict is unknown). Phase A: 2,942 of 2,942 texts. A hyphen-only or unreadable document is not covered. Pure."""
    return bool(terms) and terms.get("min_source") in ("own_row", "header", "conflict")


def canary_check(parsed: dict, n_attempted: int) -> dict:
    """Judge one run. `parsed` = {isin: parse result} for every document parsed this run; `n_attempted` = documents the run tried to parse
    (the coverage denominator). Coverage = covered / attempted (is_covered); it gates only from CANARY_COVERAGE_MIN_N documents up, so a small
    daily refresh is judged by the canary alone. A canary ISIN absent from `parsed` is reported as `not_checked`, not as a mismatch (a class that
    left the catalogue); the sync parses the canary documents on every run, so absence there is visible. Pure.
    Returns {verdict, coverage, coverage_gated, n_ok, n_attempted, mismatches: {isin: reason}, not_checked: [isin]}."""
    n_ok = sum(1 for t in parsed.values() if is_covered(t))
    coverage = (n_ok / n_attempted) if n_attempted else 0.0
    gated = n_attempted >= CANARY_COVERAGE_MIN_N
    mismatches, not_checked = {}, []
    for isin in CANARY:
        if isin not in parsed:
            not_checked.append(isin)
            continue
        why = canary_mismatch(isin, parsed[isin])
        if why:
            mismatches[isin] = why
    if not n_attempted or len(mismatches) >= CANARY_WITHHOLD_AT or (gated and coverage < CANARY_MIN_COVERAGE):
        verdict = "withhold"
    elif len(mismatches) >= CANARY_WARN_AT:
        verdict = "warn"
    else:
        verdict = "ok"
    return {"verdict": verdict, "coverage": coverage, "coverage_gated": gated, "n_ok": n_ok, "n_attempted": n_attempted,
            "mismatches": mismatches, "not_checked": not_checked}


# --------------------------------------------------------------------------- S4: the access predicate (one rule for report, promotion, live and PIT)

ACCESSIBLE, INACCESSIBLE, UNKNOWN = "accessible", "inaccessible", "unknown"
STALE_DAYS = 120                    # a factsheet older than this keeps its last verdict, flagged (expiry never re-admits an excluded class)
REASON_CODE = "class_access"        # prefix of fund_scores.exclusion_reason, like wrong_doc / nav_stale
SHARE_UNIT = "SHR"
_NOT_STATED = "Not_Stated"
_RESTRICTED = ("Institutional Only", "Professional Only")


def _value(amount, unit, nav):
    """A minimum in money: nominal in its own currency; a share count at the stored NAV (a flagged proxy). None when it cannot be valued. Pure."""
    if amount is None or unit is None:
        return None
    if unit == SHARE_UNIT:
        return None if nav is None else float(amount) * float(nav)
    return float(amount)


def class_verdict(terms: Optional[dict], kid: Optional[dict], nav, cap: float, run_date, restriction_filter: bool = False) -> dict:
    """The verdict of ONE share class before the sibling rule (decision record, "Rules adopted from the evidence"). Pure.
    `terms` = the latest stored distributor row (load_latest_terms) or None; `kid` = {investor_restriction, kid_min_initial, kid_min_ccy} or None;
    `nav` = today's stored NAV (only used for a share-count minimum); `cap` = CLASS_ACCESS_MIN_CAP (nominal, the minimum's own currency).
    Order: restriction (only when restriction_filter), then DB's minimum against the cap, then the KID tie-break (an explicit KID minimum that gives
    a different verdict makes DB's minimum unknown). Returns {verdict, basis, value, ccy, flags}."""
    kid = kid or {}
    flags = []
    restriction = kid.get("investor_restriction")
    if restriction in _RESTRICTED:
        if restriction_filter:
            return {"verdict": INACCESSIBLE, "basis": "restriction", "value": None, "ccy": None, "flags": [f"restriction={restriction}"]}
        flags.append(f"restriction_reported={restriction}")          # recorded and reported, never filtered on while the switch is OFF
    if not terms:
        return {"verdict": UNKNOWN, "basis": "no_terms", "value": None, "ccy": None, "flags": flags}
    as_of = terms.get("as_of")
    if as_of is not None and run_date is not None and (run_date - as_of).days > STALE_DAYS:
        flags.append(f"stale_factsheet as_of={as_of}")
    amount, unit = terms.get("min_initial"), terms.get("min_ccy")
    if amount is None:
        basis = "conflict" if terms.get("min_source") == "conflict" else "min_unknown"
        return {"verdict": UNKNOWN, "basis": basis, "value": None, "ccy": unit, "flags": flags}
    value = _value(amount, unit, nav)
    if value is None:
        return {"verdict": UNKNOWN, "basis": "shares_no_nav", "value": None, "ccy": unit, "flags": flags}
    if unit == SHARE_UNIT:
        flags.append(f"shares_at_nav {float(amount):g} x {float(nav):g}")
    verdict = ACCESSIBLE if value <= cap else INACCESSIBLE
    kid_unit = kid.get("kid_min_ccy")
    if kid_unit not in (None, _NOT_STATED):
        kid_value = _value(kid.get("kid_min_initial"), kid_unit, nav)
        if kid_value is not None and (kid_value <= cap) != (verdict == ACCESSIBLE):
            return {"verdict": UNKNOWN, "basis": "kid_disagrees", "value": value, "ccy": unit,
                    "flags": flags + [f"kid_min {kid.get('kid_min_initial')} {kid_unit}"]}
    return {"verdict": verdict, "basis": "db_minimum", "value": value, "ccy": unit, "flags": flags}


def sibling_key(stem, class_code) -> Optional[str]:
    """The sub-fund identity of the sibling rule: the class-table name stem, ONLY when the row carries a quoted class code. Measured 2026-12-02 on the
    2,942 active classes:
      * a coded stem is the text before the quote on the same line, so it is the full sub-fund name: 533 multi-class groups, none mixing sub-funds;
      * an uncoded stem can be a wrapped fragment ("MORGAN STANLEY INVESTMENT FUNDS GLOBAL" groups Global Brands, Opportunity, Insight, Quality ...),
        so it never links (the conservative direction: an unknown class then stays eligible, flagged);
      * the manager is NOT part of the key: fund_master.management_company names the same sub-fund with different legal entities in 42 of the
        533 coded groups (JPM EUR Standard Money Market VNAV: "JPMORGAN FUNDS" / "JPMORGAN LIQUIDITY FUNDS").
    None when either is missing. Pure."""
    s, c = (stem or "").strip().upper(), (class_code or "").strip()
    return s if s and c else None


def apply_sibling_rule(verdicts: dict, keys: dict, buyable=None) -> dict:
    """{isin: class_verdict} + {isin: sibling_key} -> {isin: verdict + effective, sibling}. Pure.
    effective: 'eligible' | 'excluded'. Inaccessible -> excluded. Unknown -> excluded ONLY when the same sub-fund has an accessible class (the
    sibling is named); otherwise eligible and flagged. Accessible -> eligible. `buyable` (a set, None = all) limits which classes may serve as the
    sibling: only a class in today's universe can be bought instead (a retired class keeps its old terms row)."""
    accessible_by_key = {}
    for isin in sorted(verdicts):
        k = keys.get(isin)
        if k is not None and verdicts[isin]["verdict"] == ACCESSIBLE and (buyable is None or isin in buyable):
            accessible_by_key.setdefault(k, isin)
    out = {}
    for isin, v in verdicts.items():
        sibling, effective = None, "eligible"
        if v["verdict"] == INACCESSIBLE:
            effective = "excluded"
        elif v["verdict"] == UNKNOWN:
            k = keys.get(isin)
            sibling = accessible_by_key.get(k) if k is not None else None
            if sibling is not None and sibling != isin:
                effective = "excluded"
            else:
                sibling = None
        out[isin] = {**v, "effective": effective, "sibling": sibling}
    return out


def best_accessible_sibling(isin: str, effective: dict, keys: dict, buyable=None) -> Optional[str]:
    """An accessible class of the same sub-fund as `isin` (the first by ISIN; only classes in `buyable` when given), else None. Pure."""
    k = keys.get(isin)
    if k is None:
        return None
    return next((i for i in sorted(effective) if i != isin and keys.get(i) == k and effective[i]["verdict"] == ACCESSIBLE
                 and (buyable is None or i in buyable)), None)


def exclusion_reason(v: dict) -> Optional[str]:
    """The fund_scores.exclusion_reason text of an excluded class, else None. Pure."""
    if v.get("effective") != "excluded":
        return None
    if v["verdict"] == INACCESSIBLE:
        what = "investor restriction" if v["basis"] == "restriction" else f"minimum {v['value']:,.0f} {v['ccy']}"
        return f"{REASON_CODE}: {what} above the access cap"
    return f"{REASON_CODE}: minimum unknown ({v['basis']}), accessible sibling {v['sibling']}"


def load_access_inputs(conn, isins=None) -> tuple:
    """(terms, kid, nav, keys, buyable) for every fund of fund_master (or `isins`): the latest distributor terms, the KID access columns, the latest
    stored monthly NAV, the sibling key and today's universe (the classes that can serve as a sibling). Read-only; raises when the terms table or the
    KID columns are absent (the switch is OFF until both exist). The stored NAV is a total-return index: for a distributing class it can differ from
    the price per share, which is why a share-count value is flagged as a proxy."""
    terms = load_latest_terms(conn)
    if isins is None:
        rows = conn.execute("SELECT isin, investor_restriction, kid_min_initial, kid_min_ccy, in_current_universe"
                            " FROM fund_master").fetchall()
    else:
        rows = conn.execute("SELECT isin, investor_restriction, kid_min_initial, kid_min_ccy, in_current_universe"
                            " FROM fund_master WHERE isin = ANY(%s)", (list(isins),)).fetchall()
    kid, keys, buyable = {}, {}, set()
    for isin, restriction, kmin, kccy, active in rows:
        kid[isin] = {"investor_restriction": restriction, "kid_min_initial": kmin, "kid_min_ccy": kccy}
        if active == 1:
            buyable.add(isin)
        t = terms.get(isin)
        keys[isin] = sibling_key(t.get("name_stem"), t.get("class_code")) if t else None
    shr = sorted(i for i, t in terms.items() if t.get("min_ccy") == SHARE_UNIT and i in kid)
    nav = {}
    if shr:
        nav = {r[0]: r[1] for r in conn.execute(
            "SELECT DISTINCT ON (isin) isin, nav FROM fund_nav_monthly WHERE isin = ANY(%s) AND nav IS NOT NULL ORDER BY isin, date DESC",
            (shr,)).fetchall()}
    return terms, kid, nav, keys, buyable


def access_verdicts(conn, run_date, cap: float, restriction_filter: bool = False, isins=None) -> dict:
    """{isin: effective verdict} for every fund of fund_master (or `isins`): class_verdict, then the sibling rule. Read-only."""
    terms, kid, nav, keys, buyable = load_access_inputs(conn, isins)
    verdicts = {i: class_verdict(terms.get(i), kid[i], nav.get(i), cap, run_date, restriction_filter) for i in kid}
    return apply_sibling_rule(verdicts, keys, buyable)


def access_reasons(conn, run_date, cap: float, restriction_filter: bool = False) -> dict:
    """{isin: exclusion reason} for the excluded classes: the column the live scorer and the PIT inputs add behind P3_CLASS_ACCESS_ENABLED (the
    scorer's own check_hard_filters applies it, P#11). Read-only."""
    eff = access_verdicts(conn, run_date, cap, restriction_filter)
    return {i: r for i, v in eff.items() if (r := exclusion_reason(v))}


KID_COLUMNS = ("investor_restriction", "kid_min_initial", "kid_min_ccy")   # fund_master, written by p1_factsheet_sync (S3)


def kid_columns_present(conn) -> bool:
    """True when the three fund_master KID access columns exist (scripts/mig/fondos/migrate_fund_master_kid_access_terms.py). Read-only."""
    return conn.execute(
        "SELECT count(*) FROM pg_attribute WHERE attrelid = 'silver.fund_master'::regclass AND NOT attisdropped AND attname = ANY(%s)",
        (list(KID_COLUMNS),)).fetchone()[0] == len(KID_COLUMNS)


def inputs_present(conn) -> bool:
    """True when the terms table and the three fund_master KID columns exist (both migrations applied). Read-only."""
    return terms_table_present(conn) and kid_columns_present(conn)


def access_note(v: Optional[dict], sibling: Optional[str]) -> tuple:
    """(kind, note) of one class for the report's access column and the promotion printout (Spanish, like both outputs). kind: 'ok' | 'no' | 'unknown'
    | 'na'. `sibling` = an accessible class of the same sub-fund, named for an inaccessible or unknown one. Pure."""
    if not v:
        return "na", "N/D"
    flags = [f for f in v["flags"] if not f.startswith("shares_at_nav")]
    shr = " (participaciones valoradas al VL, aproximado)" if any(f.startswith("shares_at_nav") for f in v["flags"]) else ""
    tail = (f"; alternativa accesible {sibling}" if sibling else "") + (f" [{'; '.join(flags)}]" if flags else "")
    if v["verdict"] == ACCESSIBLE:
        return "ok", f"Accesible: minimo {v['value']:,.0f} {v['ccy']}{shr}" + (f" [{'; '.join(flags)}]" if flags else "")
    if v["verdict"] == INACCESSIBLE:
        what = "restriccion de inversor" if v["basis"] == "restriction" else f"minimo {v['value']:,.0f} {v['ccy']}{shr}"
        return "no", f"NO accesible: {what}" + tail
    return "unknown", f"Desconocido ({v['basis']})" + (" -> excluida con el filtro" if v.get("effective") == "excluded" else "") + tail


def access_view(conn, isins, run_date, cap: float, restriction_filter: bool = False) -> dict:
    """{isin: (kind, note)} for the given classes: read-only, never filters. Empty when the inputs are absent (a database before the migrations):
    the caller shows N/D. The sibling search runs over the whole universe."""
    if not inputs_present(conn):
        return {}
    terms, kid, nav, keys, buyable = load_access_inputs(conn)
    verdicts = {i: class_verdict(terms.get(i), kid[i], nav.get(i), cap, run_date, restriction_filter) for i in kid}
    eff = apply_sibling_rule(verdicts, keys, buyable)
    out = {}
    for i in isins:
        v = eff.get(i)
        sib = (v.get("sibling") or best_accessible_sibling(i, eff, keys, buyable)) if v and v["verdict"] != ACCESSIBLE else None
        out[i] = access_note(v, sib)
    return out


def health_line(effective: dict, active, draft=(), failing=None) -> str:
    """The one-line `class_access_health` of a P3 build (report-only, never blocks): the active universe's verdicts and the DRAFT's classes that
    cannot be bought. `active` = today's universe; `draft` = the DRAFT's ISINs; `failing` = factsheet_failing() (None: store absent, not shown). Pure."""
    h = health_counts({i: v for i, v in effective.items() if i in active})
    bad = sorted(i for i in draft if i in effective and effective[i]["verdict"] != ACCESSIBLE)
    return (f"class_access_health (report-only) | active: accessible {h['accessible']}, inaccessible {h['inaccessible']}, unknown {h['unknown']} "
            f"(conflict {h['conflict']}, kid_disagrees {h['kid_disagrees']}), stale {h['stale']}, excluded with the filter ON {h['excluded']} | "
            f"DRAFT: {len(bad)} of {len(tuple(draft))} not accessible" + (f" ({', '.join(bad)})" if bad else "")
            + (f" | factsheet downloads failing {FAILING_RUNS}+ runs: {len(failing)}" + (f" ({', '.join(failing[:10])})" if failing else "")
               if failing is not None else ""))


FAILING_RUNS = 3                    # consecutive failed factsheet downloads from which the sync's report and class_access_health warn


def factsheet_failing(conn, min_fails: int = FAILING_RUNS):
    """Sorted ISINs whose factsheet download failed `min_fails` runs in a row (control.factsheet_sources, FND-0475 S1b); None while the store
    is absent. Read-only."""
    if not conn.execute("SELECT to_regclass('control.factsheet_sources') IS NOT NULL").fetchone()[0]:
        return None
    return [r[0] for r in conn.execute("SELECT isin FROM control.factsheet_sources WHERE distributor = %s AND status = 'NOT_FOUND'"
                                       " AND fail_count >= %s ORDER BY isin", (DISTRIBUTOR_DB, min_fails)).fetchall()]


def health_counts(effective: dict) -> dict:
    """The class_access_health numbers: verdicts, exclusions, unknown bases and stale factsheets. Pure."""
    from collections import Counter
    c = Counter(v["verdict"] for v in effective.values())
    return {"accessible": c[ACCESSIBLE], "inaccessible": c[INACCESSIBLE], "unknown": c[UNKNOWN],
            "excluded": sum(1 for v in effective.values() if v["effective"] == "excluded"),
            "unknown_excluded_by_sibling": sum(1 for v in effective.values() if v["verdict"] == UNKNOWN and v["effective"] == "excluded"),
            "conflict": sum(1 for v in effective.values() if v["basis"] == "conflict"),
            "kid_disagrees": sum(1 for v in effective.values() if v["basis"] == "kid_disagrees"),
            "stale": sum(1 for v in effective.values() if any(f.startswith("stale_factsheet") for f in v["flags"]))}
