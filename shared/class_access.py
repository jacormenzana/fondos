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
