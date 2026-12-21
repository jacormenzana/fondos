# -*- coding: utf-8 -*-
"""ISIN vintage: how old an ISIN is, read from its own national code (FND-0517). Pure: no database, no pipeline import.

An ISIN is a country prefix, a 9-character national code (NSIN) and a check digit. Within one numbering agency the NSIN grows with time, so the code
of a class bounds its launch year from below: an ISIN cannot exist before it was allocated. The signal is a SIGNAL, never a date: it only corroborates
(or contradicts) a documented launch date against the first NAV row.

Calibration (the Phase 0 method of the R6 freeze audit, unchanged):
- points: per prefix, the classes whose documented launch date (DB factsheet) is CLASS_LEVEL (the family has >= 2 dated classes with different
  dates) and whose first monthly NAV lies within TOL_DAYS of that date; the NSIN is read as a base-36 integer, so pure digits keep their order;
- band at a code: [q05, q95] of the documented launch years of the K nearest points in code order, made monotone (cumulative max of the lower edge
  from the left, cumulative min of the upper edge from the right);
- used only if n >= MIN_N, Spearman(code, year) >= MIN_RHO and the median band width <= MAX_BAND years, AND the prefix is approved;
- signal = the lower edge; below the calibrated code range there is no bound (None).

Approved prefixes (owner ruling 2026-12-21, FND-0517 S0): LU only. Its held-out precision is 89.6 % (249 true / 29 false flags, 5-fold), under the
90 % bar the owner set for a second signal; he accepted LU as an explicit exception. FR was rejected (its 100 % rests on factsheet dates that are
themselves relaunch dates); IE, DE and ES do not calibrate. A new prefix needs a new owner decision and its own held-out measurement.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Iterable, Optional

import numpy as np

TOL_DAYS = 31            # a documented date and the first NAV "agree" within this many days
K = 31                   # nearest calibration points per band
MIN_N = 30
MIN_RHO = 0.9
MAX_BAND = 2.0           # years, median band width
MARGIN_YEARS = 1.0       # the ISIN is "younger than its first NAV" when the lower edge exceeds the first-NAV year by more than this
APPROVED_PREFIXES = frozenset({"LU"})   # owner 2026-12-21 (see the module docstring)

CLASS_LEVEL, FUND_LEVEL, LEVEL_UNKNOWN, NO_DATE = "CLASS_LEVEL", "FUND_LEVEL", "LEVEL_UNKNOWN", "NONE"


def isin_code(isin: Optional[str]) -> Optional[int]:
    """The NSIN of an ISIN (characters 3-11, the check digit dropped) as a base-36 integer; None for a malformed ISIN."""
    if not isinstance(isin, str) or len(isin) < 11:
        return None
    nsin = isin[2:11]
    return int(nsin, 36) if nsin.isalnum() and nsin.isascii() else None


def decimal_year(d: date) -> float:
    """2015-01-01 -> 2015.0; the day of the year over 365.25 (the Phase 0 scale)."""
    return d.year + (d.timetuple().tm_yday - 1) / 365.25


def documented_levels(rows: Iterable[tuple]) -> dict:
    """{isin: level} from (isin, family_id, documented_date) rows. CLASS_LEVEL = the family has >= 2 dated classes with different dates;
    FUND_LEVEL = >= 2 dated classes sharing one date; LEVEL_UNKNOWN = the only dated class of its family (or no family); NONE = no date."""
    rows = list(rows)
    fam: dict = {}
    for isin, family, doc in rows:
        if doc is not None and family is not None:
            fam.setdefault(family, []).append(doc)
    out = {}
    for isin, family, doc in rows:
        if doc is None:
            out[isin] = NO_DATE
            continue
        dates = fam.get(family, []) if family is not None else []
        if len(dates) >= 2:
            out[isin] = CLASS_LEVEL if len(set(dates)) > 1 else FUND_LEVEL
        else:
            out[isin] = LEVEL_UNKNOWN
    return out


def calibration_points(rows: Iterable[tuple], exclude: Iterable[str] = ()) -> dict:
    """{prefix: [(code, documented decimal year), ...]} from (isin, family_id, documented_date, first_nav) rows: the CLASS_LEVEL classes whose first
    NAV lies within TOL_DAYS of the documented date. `exclude` drops named ISINs (an audit's controls); production passes none."""
    rows = list(rows)
    level = documented_levels((r[0], r[1], r[2]) for r in rows)
    skip = set(exclude)
    out: dict = {}
    for isin, _family, doc, first_nav in rows:
        if isin in skip or doc is None or first_nav is None or level.get(isin) != CLASS_LEVEL:
            continue
        if abs((first_nav - doc).days) > TOL_DAYS:
            continue
        code = isin_code(isin)
        if code is not None:
            out.setdefault(isin[:2], []).append((code, decimal_year(doc)))
    return out


@dataclass(frozen=True)
class Calibration:
    prefix: str
    n: int
    spearman: Optional[float]
    band_median: Optional[float]
    used: bool
    reason: str
    codes: tuple = ()
    lower: tuple = ()


def _ranks(x: np.ndarray) -> np.ndarray:
    """Average ranks (ties share their mean rank), as pandas' rank()."""
    order = np.argsort(x, kind="mergesort")
    r = np.empty(len(x), dtype=float)
    r[order] = np.arange(1, len(x) + 1)
    for v in np.unique(x):
        m = x == v
        if m.sum() > 1:
            r[m] = r[m].mean()
    return r


def spearman(a, b) -> Optional[float]:
    a, b = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
    if len(a) < 3:
        return None
    ra, rb = _ranks(a), _ranks(b)
    if ra.std() == 0 or rb.std() == 0:
        return None
    return float(np.corrcoef(ra, rb)[0, 1])


def calibrate(prefix: str, points: Iterable[tuple]) -> Calibration:
    """The band of one prefix from its (code, year) points. `used` needs the statistics AND an approved prefix."""
    pts = sorted(points, key=lambda p: p[0])
    n = len(pts)
    codes = np.array([p[0] for p in pts], dtype=float)
    years = np.array([p[1] for p in pts], dtype=float)
    rho = spearman(codes, years)
    if n < K:
        return Calibration(prefix, n, rho, None, False, "n<k")
    lo, hi = [], []
    for i in range(n):
        a = max(0, min(i - K // 2, n - K))
        w = years[a:a + K]
        lo.append(np.quantile(w, 0.05))
        hi.append(np.quantile(w, 0.95))
    lo_m = np.maximum.accumulate(np.array(lo))
    hi_m = np.minimum.accumulate(np.array(hi)[::-1])[::-1]
    med = float(np.median(hi_m - lo_m))
    stats_ok = bool(n >= MIN_N and rho is not None and rho >= MIN_RHO and med <= MAX_BAND)
    approved = prefix in APPROVED_PREFIXES
    used = stats_ok and approved
    reason = "" if used else ("rho/band" if not stats_ok else "prefix not approved (owner 2026-12-21)")
    return Calibration(prefix, n, rho, med, used, reason, tuple(int(c) for c in codes), tuple(float(x) for x in lo_m))


def calibrate_all(points_by_prefix: dict) -> dict:
    """{prefix: Calibration} for every prefix with points (used or not, so the reason is on record)."""
    return {p: calibrate(p, pts) for p, pts in points_by_prefix.items()}


def lower_edge(cal: Optional[Calibration], code: Optional[int]) -> Optional[float]:
    """The vintage lower edge at a code, or None (prefix not used, malformed ISIN, or a code below the calibrated range)."""
    if cal is None or not cal.used or code is None:
        return None
    j = int(np.searchsorted(np.array(cal.codes), code, side="right")) - 1
    return cal.lower[j] if j >= 0 else None


def vintage_lo(calibrations: dict, isin: str) -> Optional[float]:
    return lower_edge(calibrations.get(isin[:2]) if isinstance(isin, str) else None, isin_code(isin))


def younger_than_first_nav(lower: Optional[float], first_nav: Optional[date]) -> bool:
    """The vintage flag: the ISIN's lower edge exceeds the first-NAV year by more than MARGIN_YEARS (the NAV predates the ISIN)."""
    return lower is not None and first_nav is not None and lower - decimal_year(first_nav) > MARGIN_YEARS
