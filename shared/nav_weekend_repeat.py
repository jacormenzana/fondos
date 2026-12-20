"""The one rule for weekend rows of the DAILY NAV that only repeat the previous price (FND-0498).

Some sources publish a Saturday and a Sunday row that carry Friday's NAV forward. They are not prices: the fund did not deal on those
days. Read as observations they add two zero returns per week, so `short_liquidity_flag` (the share of zero daily returns over the last
126 observations) reads 0.27-0.52 for funds that move every business day (measured 2026-12-13: 33 funds, 31 above the 0.20 trust
threshold, 27 of them at 0.20 or less without the weekend rows). Above 0.20 P3 SKIPS the short drawdown and short volatility gates, so
those funds were checked less than a liquid fund should be. The same rows also shrink the daily volatility (zero returns) and bias the
AC(1) adjustment, and they shorten the calendar span of the 126 / 63 observation windows.

ON (shared.config.NAV_DAILY_WEEKEND_REPEAT_DROP_ENABLED): a row dated Saturday or Sunday whose NAV EQUALS the NAV of the row just before
it (same fund, date order, the original sequence) is dropped when the daily series is read. A weekend row with a DIFFERENT NAV is a genuine
price and is kept; a weekday row is never touched (a fund that did not move on a business day is what the liquidity flag measures).
Applied on the class-currency NAV BEFORE the EUR view (the ECB publishes no weekend rate, so the view would also carry Friday forward), by
every reader that feeds a daily calculation: P2 `db_readers.load_nav_daily` and the PIT `pit_inputs.iter_daily_chunks`. Nothing is
deleted from `fund_nav_daily`. OFF = the stored rows, bit for bit.

Do NOT flip the switch without the recompute of the family it touches (`proyecto2/src/utils/family_versions.FLAG_FAMILIES`: short): it is
a P2 bundle flag, so flipping it stales that family and the next P2 run recomputes it.

Pure module: no pipeline, DB or core.io imports (R-7).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

_WEEKEND_DAYS = (5, 6)      # Saturday, Sunday (pandas dayofweek)


def weekend_repeat_drop_enabled() -> bool:
    """Read at call time (not import time) so the switch and the tests can flip it."""
    from shared import config as _cfg
    return bool(getattr(_cfg, "NAV_DAILY_WEEKEND_REPEAT_DROP_ENABLED", False))


def weekend_repeat_mask(df: pd.DataFrame, date_col: str = "date", nav_col: str = "nav", group_col: "str | None" = None) -> pd.Series:
    """Boolean Series aligned with `df`: True for a weekend row whose NAV equals the previous row's NAV (same `group_col` value when given,
    previous in date order). Rows with a NULL NAV, the first row of a fund, and any weekday row are False."""
    if df.empty:
        return pd.Series(False, index=df.index, dtype=bool)
    dates = pd.to_datetime(df[date_col]).to_numpy()
    nav = df[nav_col].to_numpy(dtype=float)
    keys = (dates, pd.factorize(df[group_col])[0]) if group_col else (dates,)
    order = np.lexsort(keys)                                     # positions in (fund, date) order; stable on ties
    nav_s, dates_s = nav[order], dates[order]
    same = np.zeros(len(order), dtype=bool)
    same[1:] = nav_s[1:] == nav_s[:-1]                           # NaN never equals NaN
    if group_col:
        grp_s = keys[1][order]
        same[1:] &= grp_s[1:] == grp_s[:-1]                      # the first row of a fund is never a repeat
    weekend = pd.DatetimeIndex(dates_s).dayofweek.isin(_WEEKEND_DAYS)
    out = np.zeros(len(order), dtype=bool)
    out[order] = same & weekend                                  # back to the caller's row positions
    return pd.Series(out, index=df.index, dtype=bool)


def drop_weekend_repeats(df: pd.DataFrame, date_col: str = "date", nav_col: str = "nav", group_col: "str | None" = None,
                         enabled: "bool | None" = None) -> pd.DataFrame:
    """`df` without the weekend rows that only repeat the previous NAV (see the module docstring). `enabled` None = the switch.
    OFF, or nothing to drop: the same frame object is returned unchanged. Row order and index of the kept rows are preserved."""
    if not (weekend_repeat_drop_enabled() if enabled is None else enabled) or df.empty:
        return df
    mask = weekend_repeat_mask(df, date_col, nav_col, group_col)
    if not mask.any():
        return df
    return df.loc[~mask]
