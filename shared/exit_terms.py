# shared/exit_terms.py
# -*- coding: utf-8 -*-
"""
FND-0495 -- ONE definition of "the owner could be unable to leave this fund in time", from the exit terms its KID states.

The terms are three fund_master columns written by proyecto1/harvest/p1_factsheet_sync.sync_exit_terms with proyecto1/core/kid_exit_terms.py. With
`P3_EXIT_TERMS_ENABLED` the live scorer (proyecto3/src/fund_scorer) and the PIT inputs (proyecto3/src/pit_inputs) read the same reasons from here and the
scorer's own check_hard_filters applies them (P#11).

The rule (owner directive 2026-12-13), in every sub-portfolio: ineligible when the vehicle is an ELTIF, when the KID allows no redemption, or when the longest
dealing interval plus the redemption notice reaches the limit. An unknown part counts as its shortest value, so a notice alone can exclude and silence never
does: a fund whose KID does not state the dealing frequency stays eligible and carries a warning. A KID older than `P3_EXIT_KID_MAX_AGE_YEARS` excludes nothing
either, whatever it says: the fund stays eligible with a warning until its current terms are checked (a 2014 KIID said weekly, the 2026 prospectus daily). A KID
with no known date is judged on its terms. Read-only, no DDL.
"""
from __future__ import annotations

from datetime import date
from typing import Optional

COLUMNS = ("kid_exit_basis", "kid_dealing_interval_bd", "kid_redemption_notice_bd")
KID_DATE = "kid_date"                                       # fund_kiid_metadata.kiid_published_date, next to the three columns in each fund's terms
REASON_CODE = "exit_terms"                                  # prefix of fund_scores.exclusion_reason
CLOSED = {"ELTIF": "ELTIF vehicle", "No_Redemption": "the KID allows no redemption (or only after a lock-up)"}
DAILY_BD = 1


def exit_window_bd(interval: Optional[int], notice: Optional[int]) -> int:
    """Longest wait in business days between deciding to leave and the dealing day, taking an unstated part at its shortest (a daily fund, no notice). Pure."""
    return int(interval if interval is not None else DAILY_BD) + int(notice or 0)


def exclusion_reason(terms: Optional[dict], max_bd: int) -> Optional[str]:
    """The fund_scores.exclusion_reason text of a fund the rule excludes, else None (also for no terms at all). Pure."""
    if not terms:
        return None
    basis, interval, notice = (terms.get(c) for c in COLUMNS)
    if basis in CLOSED:
        return f"{REASON_CODE}: {CLOSED[basis]}"
    window = exit_window_bd(interval, notice)
    if window >= max_bd:
        return f"{REASON_CODE}: dealing every {interval if interval is not None else '?'} bd + notice {notice or 0} bd = {window} >= {max_bd}"
    return None


def warning(terms: Optional[dict]) -> Optional[str]:
    """Why the rule could not judge a fund it keeps: the KID's dealing frequency is unknown, or a non-daily fund states no notice. None = fully judged or excluded
    by its vehicle. Pure."""
    basis, interval, notice = (terms.get(c) for c in COLUMNS) if terms else (None, None, None)
    if basis in CLOSED:
        return None
    if basis is None:
        return f"{REASON_CODE}: KID not evaluated"
    if interval is None:
        return f"{REASON_CODE}: dealing frequency not stated in the KID" + (f" (notice {notice} bd)" if notice else "")
    if interval > DAILY_BD and notice is None:
        return f"{REASON_CODE}: deals every {interval} bd, notice not stated in the KID"
    return None


def oldest_kid_date(today: date, max_age_years: int) -> date:
    """The earliest publication date a KID may have and still exclude a fund (the same day `max_age_years` years ago). Pure."""
    try:
        return today.replace(year=today.year - max_age_years)
    except ValueError:                                       # 29 February
        return today.replace(year=today.year - max_age_years, day=28)


def stale_warning(terms: Optional[dict], max_bd: int, oldest: date) -> Optional[str]:
    """The warning of a fund whose KID is older than `oldest`, naming the exclusion it would have caused, else None (also when the date is unknown). Pure."""
    published = (terms or {}).get(KID_DATE)
    if published is None or published >= oldest:
        return None
    reason = exclusion_reason(terms, max_bd)
    return (f"{REASON_CODE}: KID dated {published.isoformat()}, too old to judge the terms; check the prospectus"
            + (f" (it says {reason.removeprefix(REASON_CODE + ': ')})" if reason else ""))


def reasons_and_warnings(terms: dict, max_bd: int, oldest: date) -> tuple:
    """({isin: exclusion reason}, {isin: warning}) of every fund in `terms`; a fund is in at most one of the two. Pure."""
    stale = {i: w for i, t in terms.items() if (w := stale_warning(t, max_bd, oldest))}
    reasons = {i: r for i, t in terms.items() if i not in stale and (r := exclusion_reason(t, max_bd))}
    return reasons, {i: w for i, t in terms.items() if i not in reasons and (w := stale.get(i) or warning(t))}


def columns_present(conn) -> bool:
    """True when the three columns exist (scripts/mig/fondos/migrate_fund_master_kid_exit_terms.py applied). Read-only."""
    return conn.execute(
        "SELECT count(*) FROM pg_attribute WHERE attrelid = 'silver.fund_master'::regclass AND NOT attisdropped AND attname = ANY(%s)",
        (list(COLUMNS),)).fetchone()[0] == len(COLUMNS)


def load_exit_terms(conn) -> dict:
    """{isin: {column: value, KID_DATE: date or None}} for every fund of fund_master. Read-only; raises while the columns are absent or were never filled: the rule must never run as if
    every KID were silent."""
    rows = conn.execute("SELECT fm.isin, fm.kid_exit_basis, fm.kid_dealing_interval_bd, fm.kid_redemption_notice_bd, km.kiid_published_date"
                        " FROM silver.fund_master fm LEFT JOIN bronze.fund_kiid_metadata km ON km.isin = fm.isin AND km.kiid_class = 1").fetchall()
    if not any(r[1] for r in rows):
        raise RuntimeError("P3_EXIT_TERMS_ENABLED is ON but no fund has KID exit terms: run proyecto1/harvest/p1_factsheet_sync.py --sync first")
    return {r[0]: dict(zip((*COLUMNS, KID_DATE), r[1:])) for r in rows}
