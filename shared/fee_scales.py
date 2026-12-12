# shared/fee_scales.py
# -*- coding: utf-8 -*-
"""
ONE place where the stored fee columns are brought to one scale (FND-0492 / FND-0471 G2).

The stored cost columns do not share a unit (SCHEMA_REFERENCE.md "Costes y condiciones", FND-0462):
  fund_master.Ongoing_Charge_Recurrent   RATIO   (0.0075 = 0.75 %)
  fund_master.Exit_Fee_Pct               RATIO   (0.01 = 1 %)
  silver.fund_distributor_terms.entry_applied_pct   PERCENT  (2.0 = 2 %): what Deutsche Bank charges on subscription
Every reader that prints or subtracts a fee goes through `to_ratio`, so a percent is never added to a ratio. A value outside
[0, FEE_RATIO_MAX] after conversion is not a fee (an extraction or scale error): None, shown as N/D, never clipped. Pure.
"""

from typing import Optional

RATIO = "ratio"
PERCENT = "percent"
FEE_RATIO_MAX = 0.10            # no ongoing, entry or exit fee in the universe is above 10 %; above it the value is a scale error

# The unit of each stored fee column (the reader names the column, never the unit)
COLUMN_UNITS = {
    "ongoing_charge_recurrent": RATIO,
    "exit_fee_pct": RATIO,
    "entry_fee_pct": RATIO,
    "entry_applied_pct": PERCENT,
}


def to_ratio(value, column: str) -> Optional[float]:
    """The stored `value` of `column` as a ratio in [0, FEE_RATIO_MAX], or None (missing, not a number, out of range)."""
    unit = COLUMN_UNITS[column.lower()]
    if value is None:
        return None
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    if v != v:                  # NaN
        return None
    if unit == PERCENT:
        v = v / 100.0
    return v if 0.0 <= v <= FEE_RATIO_MAX else None


# ---- FND-0492 G1: the net-of-fees 12-month estimate (report only) ---------------------------------------------------------------------------------
# NAV returns are already net of the OCF, so the OCF is never subtracted. What the NAV does not carry is subtracted: the DB custody / platform rate (unknown until
# FND-0438 D1: shared.config.NET_ESTIMATE_DB_CUSTODY_ANNUAL is None, the term is 0 and every figure is PROVISIONAL) and the one-off entry and exit fees,
# amortised over H months (shared.config.NET_ESTIMATE_FEE_AMORTISATION_MONTHS):
#     net_12m = gross_12m(NAV) - custody_annual - (entry + exit) / H * 12
# Turnover cost belongs to the backtest aggregate, never to a row.
NET_ESTIMATE_FORMULA = "neta est. 12M = rent. 12M cerrados (VL, ya neta de OCF) - custodia DB anual - (entrada DB + salida) / H x 12"


def net_estimate_12m(gross_12m, entry_ratio, exit_ratio, custody_annual: Optional[float] = None, amortisation_months: int = 12) -> Optional[float]:
    """The net 12-month estimate (a fraction) or None when the gross return or either one-off fee is unknown (a NULL never enters the sum). Fees are RATIOS
    (`to_ratio` first); custody None = unknown, counted as 0 (the caller labels the figure PROVISIONAL)."""
    if gross_12m is None or entry_ratio is None or exit_ratio is None or amortisation_months <= 0:
        return None
    try:
        g = float(gross_12m)
    except (TypeError, ValueError):
        return None
    if g != g:
        return None
    return g - float(custody_annual or 0.0) - (float(entry_ratio) + float(exit_ratio)) / amortisation_months * 12


def weighted_with_coverage(rows) -> dict:
    """{value, coverage}: the weight-renormalised mean of the valid values of `rows` = (weight, value or None), and the share of the total weight it covers.
    value None when no row is valid (never 0). Pure."""
    total = sum(float(w) for w, _ in rows if w is not None)
    valid = [(float(w), float(v)) for w, v in rows if w is not None and v is not None]
    wv = sum(w for w, _ in valid)
    return {"value": (sum(w * v for w, v in valid) / wv) if wv > 0 else None, "coverage": (wv / total) if total > 0 else 0.0}
