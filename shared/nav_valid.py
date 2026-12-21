# -*- coding: utf-8 -*-
"""From which date a class's NAV is its own (FND-0517). Pure: no database, no pipeline import.

Some share classes carry NAV rows from before their own launch (the source's extended performance, or a predecessor's series). Bronze is never
deleted or updated: one recorded valid-from date per class (silver.fund_nav_valid_from) is applied at load time through two views, and
`nav_relation(kind)` is the one switch point the metric readers use (behind NAV_VALID_FROM_ENABLED, shipped OFF).

`decide()` is the state rule (owner rulings 2026-12-21: FND-0438 log 4151 and the FND-0517 S0 decisions), first match wins:

| State / basis | Condition | valid_from |
|---|---|---|
| CUT KIID_CLASS_LAUNCH | a class-level launch date in the KIID (primary source), later than the first NAV by > TOL_DAYS | the KIID date |
| (none) | a class-level KIID launch date that does not postdate the first NAV: the primary has evidence, the factsheet never acts | -- |
| CUT FACTSHEET_CORROBORATED | DB factsheet date > TOL_DAYS after the first NAV, the ISIN vintage flag (LU only), and the factsheet year <= vintage edge + 2 | the factsheet date |
| REVIEW DATE_DISAGREES | as above, but the factsheet year > vintage edge + 2 (a cut there would drop the class's own early NAV) | -- |
| REVIEW SOURCE_CONFLICT | factsheet date not after the first NAV, vintage edge > factsheet year + 1, vintage flag, and NAV starts > TOL_DAYS from the date | -- |
| FLAG ISIN_VINTAGE_ONLY | no documented date and the vintage flag | -- |
| (none) | everything else, among them a SOURCE_CONFLICT whose NAV starts within TOL_DAYS of the date (the documented date stands) | -- |

REVIEW and FLAG never cut. A KIID launch known only to the month or the year is taken at its FIRST day (the earliest possible launch), so a cut
never drops a row the class may own.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Optional

from shared.isin_vintage import TOL_DAYS, decimal_year, younger_than_first_nav

RULE_VERSION = "fnd0517-s1-20261221"
CUT, REVIEW, FLAG = "CUT", "REVIEW", "FLAG"
STATES = (CUT, REVIEW, FLAG)
KIID_CLASS_LAUNCH, FACTSHEET_CORROBORATED, ISIN_VINTAGE_ONLY, SOURCE_CONFLICT, DATE_DISAGREES = (
    "KIID_CLASS_LAUNCH", "FACTSHEET_CORROBORATED", "ISIN_VINTAGE_ONLY", "SOURCE_CONFLICT", "DATE_DISAGREES")
BASES = (KIID_CLASS_LAUNCH, FACTSHEET_CORROBORATED, ISIN_VINTAGE_ONLY, SOURCE_CONFLICT, DATE_DISAGREES)
DOC_AFTER_VINTAGE_MAX_YEARS = 2.0     # a factsheet date later than vintage edge + this is not a safe cut (S0c: 11 of the 249 LU)

# kind -> (raw relation, valid view); the views exist only after the S2 migration
RELATIONS = {
    "monthly": ("bronze.fund_nav_monthly", "silver.v_fund_nav_monthly_valid"),
    "daily": ("bronze.fund_nav_daily", "silver.v_fund_nav_daily_valid"),
}


def nav_relation(kind: str, enabled: Optional[bool] = None) -> str:
    """The relation a metric reader selects NAV from: the valid view when NAV_VALID_FROM_ENABLED, else the raw bronze table."""
    if kind not in RELATIONS:
        raise ValueError(f"nav_relation: kind {kind!r} not in {sorted(RELATIONS)}")
    if enabled is None:
        from shared import config
        enabled = bool(getattr(config, "NAV_VALID_FROM_ENABLED", False))
    return RELATIONS[kind][1] if enabled else RELATIONS[kind][0]


@dataclass(frozen=True)
class Decision:
    state: str
    basis: str
    valid_from: Optional[date]
    evidence: dict = field(default_factory=dict)


def decide(first_nav: date, documented: Optional[date] = None, kiid_launch: Optional[date] = None,
           vintage_lo: Optional[float] = None) -> Optional[Decision]:
    """The state of one class (table in the module docstring), or None (no action). `documented` = the DB factsheet launch date,
    `kiid_launch` = a CLASS-level launch date read from the KIID (proyecto1/core/kiid_class_launch.py), `vintage_lo` = the ISIN vintage lower
    edge (shared/isin_vintage.py; None where the prefix is not approved)."""
    if first_nav is None:
        return None
    tol = timedelta(days=TOL_DAYS)
    ev = {"first_nav": first_nav.isoformat(), "rule_version": RULE_VERSION}
    if kiid_launch is not None:
        ev["kiid_launch"] = kiid_launch.isoformat()
        if kiid_launch > first_nav + tol:
            return Decision(CUT, KIID_CLASS_LAUNCH, kiid_launch, ev)
        return None
    flag = younger_than_first_nav(vintage_lo, first_nav)
    if vintage_lo is not None:
        ev["vintage_lo"] = round(float(vintage_lo), 2)
        ev["vintage_margin_years"] = round(float(vintage_lo) - decimal_year(first_nav), 2)
    if documented is None:
        return Decision(FLAG, ISIN_VINTAGE_ONLY, None, ev) if flag else None
    ev["documented"] = documented.isoformat()
    gap_days = (first_nav - documented).days
    ev["gap_days"] = gap_days
    if not flag:
        return None
    if gap_days < -TOL_DAYS:
        if decimal_year(documented) <= vintage_lo + DOC_AFTER_VINTAGE_MAX_YEARS:
            return Decision(CUT, FACTSHEET_CORROBORATED, documented, ev)
        return Decision(REVIEW, DATE_DISAGREES, None, ev)
    if vintage_lo > documented.year + 1 and abs(gap_days) > TOL_DAYS:
        return Decision(REVIEW, SOURCE_CONFLICT, None, ev)
    return None
