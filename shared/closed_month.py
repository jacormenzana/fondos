# shared/closed_month.py
# -*- coding: utf-8 -*-
"""
The ONE definition of a trailing window between two CLOSED calendar month-ends (package January model, step 2b; FND-0438 log 3789).

Why: `returns.trailing_window` kept the rows with `date > last - N months`, which drops the base month-end: N month-end rows hold N - 1 monthly returns, so a
"1-year" figure spanned 11 months, and an open month's last NAV could end it on any day. The closed-month window runs from the row that closes the month N months
before the newest closed month to the row that closes that newest month, BOTH included: N months = N monthly returns, whatever day the series was read.

A row closes its month when it is dated within MONTH_CLOSE_TOLERANCE_DAYS of the calendar month-end (shared/nav_month_end.py, the rule of the month-end labels).
Both ends are required: a fund without the base close has NO window, never a shorter one. Rows between the ends stay as they are (gaps are judged by
shared/nav_continuity.py, not here).

Callers (P#11): P2 `returns.trailing_window` (rolling horizons, momentum), `returns.closed_month_window` (cumulative closed returns), `rolling_stats` (every point of
the rolling timeseries), and the PIT (`pit_metrics.trailing_risk_metrics`, `pit_peer_metrics.trailing_alpha_persistence`). The audit keeps its own plain-pandas copy
on purpose (shared/statistical_audit/window_coverage.py). Pure: numpy / pandas, no database; the switch is read at call time.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from shared.annualization import month_ordinals
from shared.nav_month_end import MONTH_CLOSE_TOLERANCE_DAYS
from shared.period_key import to_period_key


def closed_windows_enabled() -> bool:
    """TRAILING_WINDOW_CLOSED_MONTH_ENABLED, read at call time (tests and `--flag` can flip it)."""
    from shared import config
    return bool(getattr(config, "TRAILING_WINDOW_CLOSED_MONTH_ENABLED", False))


def closes_month(dates, tolerance_days: "int | None" = None) -> np.ndarray:
    """Boolean array: does each date close its calendar month (within the tolerance of the month-end)?"""
    d = pd.DatetimeIndex(pd.to_datetime(dates)).normalize()
    tol = MONTH_CLOSE_TOLERANCE_DAYS if tolerance_days is None else int(tolerance_days)
    return np.asarray((to_period_key(d) - d).days <= tol)


def closed_window_bounds(dates, months: int, tolerance_days: "int | None" = None) -> tuple:
    """(lo, hi): for EVERY row i of the ascending `dates`, the first and last row (both included) of the closed `months`-month window known at row i.

    hi[i] = the newest closing row at or before i (-1: none yet; equal to i when row i itself closes its month); lo[i] = the row that closes the month `months`
    before hi[i]'s month (-1: that close does not exist, so there is no window). Uses only rows up to i, so it is point-in-time."""
    if int(months) <= 0:
        raise ValueError(f"closed_window_bounds: months must be positive, got {months!r}")
    d = pd.DatetimeIndex(pd.to_datetime(dates))
    n = len(d)
    if n == 0:
        return np.empty(0, dtype=int), np.empty(0, dtype=int)
    ords = np.asarray(month_ordinals(d), dtype="int64")
    closes = closes_month(d, tolerance_days)
    hi = np.maximum.accumulate(np.where(closes, np.arange(n), -1))
    lo = np.full(n, -1, dtype=int)
    closing = np.flatnonzero(closes)
    if closing.size:
        seen = hi >= 0
        target = ords[hi[seen]] - int(months)
        k = np.searchsorted(ords[closing], target, side="right") - 1          # the last closing row of the target month
        k_safe = np.clip(k, 0, None)
        lo[seen] = np.where((k >= 0) & (ords[closing][k_safe] == target), closing[k_safe], -1)
    return lo, hi
