"""The risk-free rate a Sharpe / Sortino subtracts: the mean over the window's return months (FND-0489 D1, owner order 2026-12-08).

Why. P2 subtracted the deposit rate of the LAST month of the window from a return annualised over the whole window: a since-inception
Sharpe over a median 14 years took 2.5 % (November 2026) off a return whose own months averaged 0.88 %. The excess `rf_end - rf_mean`,
divided by the fund's own volatility, pushed low-volatility funds down hardest (money-market classes in Defensiva). The PIT backtest did
the same with the rate of each date. Audit: doc/audit/AUDIT_B5_INTEGRITY_SWEEP.md, finding D1.

Definition. The rate of a window whose NAV rows fall in calendar months a .. b (a < b) is the arithmetic mean of the monthly deposit rate
over the months of its returns, a+1 .. b, each month at its own rate (the rate at or before that month, the earliest one before the
series starts, the latest one after it ends: the same fill as `rolling_stats.resolve_rf_rate`). A window inside one month (a == b)
takes that month's rate. Only calendar months count, so a NAV gap is spanned month by month and a NAV dated on the last business day
belongs to its calendar month. The mean is computed as `r[a+1] + cumsum(r - r[a+1]) / count`, sequentially, so that

  * a constant rate gives exactly that rate (bit for bit: today's value under a flat curve),
  * the expanding means of one start month (the PIT) and the scalar mean of each window (P2 since inception, crisis, rolling horizons,
    the rolling time series) are the SAME floating-point operations, hence bit-identical on the same window,
  * the mean at month t reads only rates of months <= t (point-in-time safe).

One definition for P2 and P3 (P#11), behind `shared.config.SHARPE_RF_PERIOD_MEAN_ENABLED`, read at CALL time; OFF = the rate of the last
month, as before. Pure: numpy only, no database, no pipeline import (R-7).
"""
from __future__ import annotations

import numpy as np

from shared import config as _cfg
from shared.annualization import month_ordinals


def period_mean_enabled() -> bool:
    """True while the Sharpe / Sortino subtract the window's mean rate (FND-0489 D1); False = the rate of the window's last month."""
    return bool(getattr(_cfg, "SHARPE_RF_PERIOD_MEAN_ENABLED", False))


class MonthlyRates:
    """The deposit rate of every calendar month, filled like `resolve_rf_rate` (ffill, bfill before the series), or a constant `fallback`
    when there is no series. Built once per run (or per backtest) from a frame with columns `date`, `rate` (decimal)."""

    __slots__ = ("first", "rates", "fallback")

    def __init__(self, rf, fallback: float):
        self.fallback = float(fallback)
        self.first = None
        self.rates = None
        if rf is None or len(rf) == 0:
            return
        months = np.asarray(month_ordinals(rf["date"]), dtype="int64")
        values = np.asarray(rf["rate"], dtype=float)
        order = np.argsort(months, kind="stable")
        months, values = months[order], values[order]
        keep = np.isfinite(values)
        months, values = months[keep], values[keep]
        if len(months) == 0:
            return
        last_of_month = np.r_[months[1:] != months[:-1], True]       # several rows in one month: the last one (resolve_rf_rate keeps the last)
        months, values = months[last_of_month], values[last_of_month]
        first = int(months[0])
        dense = np.full(int(months[-1]) - first + 1, np.nan)
        dense[months - first] = values
        idx = np.where(np.isfinite(dense), np.arange(len(dense)), 0)   # forward fill between observed months
        np.maximum.accumulate(idx, out=idx)
        self.first = first
        self.rates = dense[idx]

    def at(self, months) -> np.ndarray:
        """The rate of each calendar month ordinal in `months`."""
        m = np.asarray(months, dtype="int64")
        if self.rates is None:
            return np.full(m.shape, self.fallback, dtype=float)
        return self.rates[np.clip(m - self.first, 0, len(self.rates) - 1)]


def expanding_mean_rates(table: MonthlyRates, start_month: int, end_months) -> np.ndarray:
    """For each end month e in `end_months` (each >= start_month), the mean rate over months start_month+1 .. e (the rate of start_month
    when e == start_month). The value at e reads only rates of months <= e. One cumulative sum, so the result at e is bit-identical to
    `window_mean_rate(table, start_month, e)`."""
    ends = np.asarray(end_months, dtype="int64")
    out = np.empty(ends.shape, dtype=float)
    if ends.size == 0:
        return out
    a = int(start_month)
    count = ends - a
    if (count < 0).any():
        raise ValueError("expanding_mean_rates: an end month precedes the start month")
    same = count == 0
    if same.any():
        out[same] = table.at([a])[0]
    if (~same).any():
        r = table.at(np.arange(a + 1, int(ends.max()) + 1))
        base = r[0]
        cs = np.cumsum(r - base)
        c = count[~same]
        out[~same] = base + cs[c - 1] / c
    return out


def window_mean_rate(table: MonthlyRates, start_month: int, end_month: int) -> float:
    """The mean rate of the window whose rows fall in months start_month .. end_month (see the module docstring)."""
    return float(expanding_mean_rates(table, int(start_month), np.array([int(end_month)]))[0])


def window_rate_for_dates(dates, rf, fallback: float) -> float:
    """The rate of the window spanned by `dates` (its NAV dates, any order): convenience for a caller that holds the rate frame, not a table."""
    m = np.asarray(month_ordinals(dates), dtype="int64")
    return window_mean_rate(MonthlyRates(rf, fallback), int(m.min()), int(m.max()))
