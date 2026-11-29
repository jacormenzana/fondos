"""The one definition of the portfolio objective (FND-0303, owner decision 2026-10-21).

Two numbers, both NOMINAL and annual, both at PORTFOLIO level:

  * the BASE objective   IPC + M3          the capital-preservation reference every fund and every report has always used;
  * the ASPIRATION       IPC + M3 + 2 pp   (`shared.config.PORTFOLIO_TARGET_SPREAD`): reported against, never a selection constraint.
                                           Measured on the PIT backtest (2005-2026) the model earned 3.44% against 6.94% for the base
                                           objective, so no filter could turn the aspiration into a constraint without emptying the
                                           portfolio.

IPC is the mean of the ES and EU year-on-year inflation, M3 is the euro-area M3 year-on-year in percent (`series_macro`). Without M3
the objective is the IPC alone. The year-on-year base is the same calendar month a year earlier (R-9: a date, never a row offset).
Every consumer (monthly report, PIT backtest through `RegimeClassifier.absolute_target_annual`) calls this module (P#11).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from shared import config


def objective_annual(ipc_yoy, m3_yoy_pct=None):
    """IPC + M3 as an annual fraction. `ipc_yoy` is a fraction (0.04 = 4%), `m3_yoy_pct` is in percent (3.5 = 3.5%).

    Scalars in, scalar (or None) out; Series in, Series out (NaN where IPC is NaN; a missing M3 counts as 0, as the PIT always did)."""
    if isinstance(ipc_yoy, pd.Series):
        m3 = 0.0 if m3_yoy_pct is None else (m3_yoy_pct / 100.0).fillna(0.0)
        return (ipc_yoy + m3).where(ipc_yoy.notna())
    if ipc_yoy is None or pd.isna(ipc_yoy):
        return None
    return float(ipc_yoy) + (0.0 if m3_yoy_pct is None or pd.isna(m3_yoy_pct) else float(m3_yoy_pct) / 100.0)


def aspiration_annual(base_annual, spread: "float | None" = None):
    """IPC + M3 + spread (default `config.PORTFOLIO_TARGET_SPREAD`); None / NaN stay None / NaN."""
    add = config.PORTFOLIO_TARGET_SPREAD if spread is None else spread
    if base_annual is None:
        return None
    return base_annual + add


def net_band_text() -> str:
    """The owner's attainable NET band as text, e.g. '3.2%-4.0%' (Package L; `config.PORTFOLIO_NET_BAND_LOW` / `_HIGH`)."""
    return f"{config.PORTFOLIO_NET_BAND_LOW * 100:.1f}%-{config.PORTFOLIO_NET_BAND_HIGH * 100:.1f}%"


def net_band_position(net_annual):
    """'BELOW' / 'INSIDE' / 'ABOVE' the owner's net band (both edges inside); None when the return is unknown.

    The band is reported next to IPC+M3, never instead of it, and never constrains the selection."""
    if net_annual is None or pd.isna(net_annual):
        return None
    if net_annual < config.PORTFOLIO_NET_BAND_LOW:
        return "BELOW"
    if net_annual > config.PORTFOLIO_NET_BAND_HIGH:
        return "ABOVE"
    return "INSIDE"


def monthly_equivalent(annual):
    """Compound monthly rate equivalent to an annual fraction; None stays None."""
    if annual is None:
        return None
    return (1.0 + annual) ** (1.0 / 12.0) - 1.0


def yoy_from_levels(level_now, level_year_ago):
    """Year-on-year fraction from two index levels; None when either is missing or the base is not positive."""
    if level_now is None or level_year_ago is None or level_year_ago <= 0:
        return None
    return (level_now - level_year_ago) / level_year_ago


def yoy_by_date(levels: pd.Series) -> pd.Series:
    """Year-on-year fraction of a monthly level series, the base read 12 CALENDAR months earlier on the canonical period key
    (R-9, shared/period_key.py), never 12 rows back: a missing month leaves its own value and the one a year later NaN instead of
    silently re-basing on another month. Indexed by the period key (month-end); NaN where the base is missing or not positive."""
    from shared.period_key import period_ordinals, to_period_key
    key = to_period_key(levels.index)
    vals = pd.Series(levels.to_numpy(dtype=float), index=key)
    vals = vals[~vals.index.duplicated(keep="last")]
    ords = np.asarray(period_ordinals(vals.index))
    pos = {int(o): k for k, o in enumerate(ords)}
    v = vals.to_numpy()
    base = np.array([v[pos[o - 12]] if (o - 12) in pos else np.nan for o in ords], dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        out = np.where(base > 0, v / base - 1.0, np.nan)
    return pd.Series(out, index=vals.index)


# The inputs of the objective, as columns of RegimeClassifier._macro (IPC yoy fractions; M3 yoy in percent).
OBJECTIVE_INPUTS = ("ipc_yoy_es", "ipc_yoy_eu", "m3_yoy")


def last_common_month(macro: pd.DataFrame, columns=OBJECTIVE_INPUTS):
    """The last month for which EVERY input of the objective has a real value (a forward-filled month is not a published one);
    None when an input has no value at all. The one cut-off of the objective for every sheet of the monthly report (Case 3, 2026-11-29)."""
    ends = [macro[c].last_valid_index() if c in macro.columns else None for c in columns]
    if any(e is None for e in ends):
        return None
    return min(pd.Timestamp(e) for e in ends)


def objective_snapshot(macro: pd.DataFrame) -> dict:
    """The objective as published at the last month where IPC (ES and EU) and M3 are all real, from the classifier's own unlagged
    columns (no second computation of the yoy): {'date', 'ipc_yoy', 'm3_yoy' (fraction), 'objetivo_anual', 'objetivo_mensual',
    'aspiracion_anual', 'aspiracion_mensual'}; every value None when an input is missing. It is the value the realised objective of
    3_Backtesting reads at its `realised_end`, so the cover, 1_Cartera and 3_Backtesting cannot quote two different objectives."""
    end = last_common_month(macro)
    keys = ("ipc_yoy", "m3_yoy", "objetivo_anual", "objetivo_mensual", "aspiracion_anual", "aspiracion_mensual")
    if end is None or "ipc_yoy_avg" not in macro.columns:
        return {"date": end, **{k: None for k in keys}}
    ipc, m3_pct = float(macro.at[end, "ipc_yoy_avg"]), float(macro.at[end, "m3_yoy"])
    base = objective_annual(ipc, m3_pct)
    asp = aspiration_annual(base)
    return {"date": end, "ipc_yoy": ipc, "m3_yoy": m3_pct / 100.0, "objetivo_anual": base, "objetivo_mensual": monthly_equivalent(base),
            "aspiracion_anual": asp, "aspiracion_mensual": monthly_equivalent(asp)}
