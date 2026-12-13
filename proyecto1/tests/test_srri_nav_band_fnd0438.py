# proyecto1/tests/test_srri_nav_band_fnd0438.py
# -*- coding: utf-8 -*-
"""FND-0438 audit 1 (2026-12-13): an SRRI P2 could not compute is unknown for P1, not band 1 (the lowest volatility). Cumple R-7: only classify_utils, plus the source text of its two callers."""
import sys
from decimal import Decimal
from pathlib import Path

import pytest

_P1 = Path(__file__).resolve().parents[1]
for _p in (_P1.parent, _P1):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from core import classify_utils as cu


@pytest.mark.parametrize("stored,band", [(None, None), (0, None), (0.0, None), (-1, None), (8, None), (float("nan"), None), (float("inf"), None), ("x", None),
                                         (1, 1), (4.0, 4), (Decimal("7"), 7)])
def test_the_stored_value_is_a_band_or_unknown_and_is_never_clamped(stored, band):
    assert cu.realised_vol_band(stored) == band


def test_an_unknown_band_is_neutral_where_band_1_was_a_veto():
    for nature in ("Renta Variable", "Mixtos", "Alternativo"):
        assert cu._vol_consistency_factor(nature, cu.realised_vol_band(0)) == 1.0
    assert cu._vol_consistency_factor("Renta Variable", 1) == 0.25                       # what a stored 0 used to mean for an equity fund


def test_the_classification_with_a_stored_zero_is_the_one_without_realised_volatility():
    args = ("acme global equity fund", "The fund invests at least two thirds of its assets in shares of companies worldwide. " * 5)
    assert cu.resolve_nature_evidence(*args, srri_nav_band=cu.realised_vol_band(0)) == cu.resolve_nature_evidence(*args, srri_nav_band=None)


def test_both_readers_of_srri_nav_go_through_the_one_function():
    for name in ("pipeline.py", "fund_family_builder.py"):
        src = (_P1 / "core" / name).read_text(encoding="utf-8")
        assert "realised_vol_band(" in src and "max(1, min(7" not in src, name
