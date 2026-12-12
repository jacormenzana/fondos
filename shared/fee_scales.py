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
