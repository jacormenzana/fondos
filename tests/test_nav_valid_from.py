# -*- coding: utf-8 -*-
"""FND-0517 S1: the ISIN vintage calibration (shared/isin_vintage.py) and the NAV valid-from state rule (shared/nav_valid.py). Pure: no database."""
from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pytest

from shared import config
from shared import isin_vintage as iv
from shared import nav_valid as nv


# ── isin_vintage ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_constants_are_the_phase0_ones():
    assert (iv.TOL_DAYS, iv.K, iv.MIN_N, iv.MIN_RHO, iv.MAX_BAND, iv.MARGIN_YEARS) == (31, 31, 30, 0.9, 2.0, 1.0)
    assert iv.APPROVED_PREFIXES == frozenset({"LU"})      # owner 2026-12-21: LU by exception, FR rejected


def test_isin_code_is_base36_of_the_nsin():
    assert iv.isin_code("LU0000000019") == int("000000001", 36)
    assert iv.isin_code("LU1111111116") < iv.isin_code("LU2222222226")
    assert iv.isin_code("IE00BHTFVY54") == int("00BHTFVY5", 36)
    for bad in (None, "", "LU12", "LU00000-0019", 42):
        assert iv.isin_code(bad) is None


def test_decimal_year():
    assert iv.decimal_year(date(2015, 1, 1)) == 2015.0
    assert iv.decimal_year(date(2015, 7, 2)) == pytest.approx(2015 + 182 / 365.25)


def test_documented_levels():
    d1, d2 = date(2010, 1, 1), date(2012, 1, 1)
    rows = [("A", "F1", d1), ("B", "F1", d2), ("C", "F2", d1), ("D", "F2", d1), ("E", "F3", d1), ("G", "F3", None), ("H", None, d1)]
    lv = iv.documented_levels(rows)
    assert lv == {"A": iv.CLASS_LEVEL, "B": iv.CLASS_LEVEL, "C": iv.FUND_LEVEL, "D": iv.FUND_LEVEL, "E": iv.LEVEL_UNKNOWN,
                  "G": iv.NO_DATE, "H": iv.LEVEL_UNKNOWN}


def _lu(i: int) -> str:
    return "LU" + np.base_repr(i, 36).rjust(9, "0") + "0"


def _synthetic(n=60, start=2000, prefix_fn=_lu):
    """n classes in families of two (different dates), code order = launch order (20 a year), first NAV on the documented date."""
    rows = []
    for i in range(n):
        doc = date(start + i // 20, 1 + (i % 20) * 12 // 20, 1 + (i % 2) * 10)
        rows.append((prefix_fn(1000 + i * 1000), f"F{i // 2}", doc, doc))
    return rows


def test_calibration_points_keep_clean_class_level_only():
    rows = _synthetic(8)
    rows.append((_lu(999_000), "F99", date(2010, 1, 1), date(2005, 1, 1)))      # NAV far before its date: not clean
    rows.append((_lu(999_500), "F99", date(2011, 1, 1), date(2011, 1, 10)))     # clean, its family is class level
    pts = iv.calibration_points(rows)
    assert len(pts["LU"]) == 9
    assert len(iv.calibration_points(rows, exclude=[rows[0][0]])["LU"]) == 8


def test_calibrate_uses_an_approved_monotone_prefix_and_refuses_others():
    rows = _synthetic(60)
    cal = iv.calibrate("LU", iv.calibration_points(rows)["LU"])
    assert cal.used and cal.n == 60 and cal.spearman > 0.99 and cal.band_median <= 2
    assert list(cal.lower) == sorted(cal.lower)                  # monotone lower edge
    fr = iv.calibrate("FR", iv.calibration_points(rows)["LU"])
    assert not fr.used and "not approved" in fr.reason
    small = iv.calibrate("LU", iv.calibration_points(rows)["LU"][:20])
    assert not small.used and small.reason == "n<k"


def test_calibrate_refuses_a_noisy_prefix():
    rng = np.random.default_rng(1)
    pts = [(i, float(rng.integers(1990, 2025))) for i in range(80)]
    cal = iv.calibrate("LU", pts)
    assert not cal.used and cal.reason == "rho/band"


def test_lower_edge_lookup():
    cal = iv.calibrate("LU", iv.calibration_points(_synthetic(60))["LU"])
    assert iv.lower_edge(cal, cal.codes[0] - 1) is None           # below the calibrated range: no bound
    assert iv.lower_edge(cal, cal.codes[-1] + 10**6) == cal.lower[-1]
    assert iv.lower_edge(None, 5) is None and iv.lower_edge(cal, None) is None
    unused = iv.Calibration("LU", 10, None, None, False, "n<k")
    assert iv.lower_edge(unused, 5) is None
    assert iv.vintage_lo({"LU": cal}, "IE00BHTFVY54") is None


def test_younger_than_first_nav():
    assert iv.younger_than_first_nav(2012.5, date(2011, 1, 1))
    assert not iv.younger_than_first_nav(2012.0, date(2011, 1, 1))     # margin exactly 1 year: not flagged
    assert not iv.younger_than_first_nav(None, date(2011, 1, 1))


def test_spearman_handles_ties_and_constants():
    assert iv.spearman([1, 2, 3, 4], [1, 1, 2, 2]) == pytest.approx(0.894, abs=1e-3)
    assert iv.spearman([1, 2, 3], [5, 5, 5]) is None
    assert iv.spearman([1, 2], [1, 2]) is None


# ── nav_valid.decide ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
NAV0 = date(2005, 1, 31)
Y0 = iv.decimal_year(NAV0)


def test_kiid_class_launch_cuts_when_later_than_the_first_nav():
    d = nv.decide(NAV0, documented=date(2009, 1, 1), kiid_launch=date(2010, 3, 1), vintage_lo=Y0 + 5)
    assert (d.state, d.basis, d.valid_from) == (nv.CUT, nv.KIID_CLASS_LAUNCH, date(2010, 3, 1))


def test_a_kiid_date_that_agrees_with_the_nav_stops_the_factsheet():
    """The primary has evidence: the factsheet never acts, whatever it says."""
    assert nv.decide(NAV0, documented=date(2009, 1, 1), kiid_launch=NAV0 + timedelta(days=31), vintage_lo=Y0 + 5) is None
    assert nv.decide(NAV0, documented=date(2009, 1, 1), kiid_launch=date(2001, 1, 1), vintage_lo=Y0 + 5) is None


def test_factsheet_corroborated_cut():
    doc = date(2008, 6, 30)
    d = nv.decide(NAV0, documented=doc, vintage_lo=2007.5)
    assert (d.state, d.basis, d.valid_from) == (nv.CUT, nv.FACTSHEET_CORROBORATED, doc)
    assert d.evidence["gap_days"] == (NAV0 - doc).days and d.evidence["rule_version"] == nv.RULE_VERSION


def test_factsheet_much_later_than_the_vintage_is_review():
    d = nv.decide(NAV0, documented=date(2015, 6, 30), vintage_lo=2007.5)
    assert (d.state, d.basis, d.valid_from) == (nv.REVIEW, nv.DATE_DISAGREES, None)


def test_doc_after_nav_without_the_vintage_flag_is_no_action():
    assert nv.decide(NAV0, documented=date(2008, 6, 30), vintage_lo=Y0 + 0.5) is None
    assert nv.decide(NAV0, documented=date(2008, 6, 30), vintage_lo=None) is None      # non-LU: no second signal


def test_backfill_tolerance_is_31_days():
    assert nv.decide(NAV0, documented=NAV0 + timedelta(days=31), vintage_lo=2007.5) is None
    assert nv.decide(NAV0, documented=NAV0 + timedelta(days=32), vintage_lo=2007.5).state == nv.CUT


def test_source_conflict_review_only_when_nav_starts_away_from_the_date():
    doc = date(2003, 1, 1)
    far = date(2004, 6, 30)                                   # NAV starts > 31 d after the documented date
    d = nv.decide(far, documented=doc, vintage_lo=2007.0)
    assert (d.state, d.basis) == (nv.REVIEW, nv.SOURCE_CONFLICT)
    near = doc + timedelta(days=20)                           # within 31 d: the documented date stands
    assert nv.decide(near, documented=doc, vintage_lo=2007.0) is None


def test_no_documented_date_with_the_flag_is_flag_only():
    d = nv.decide(NAV0, vintage_lo=Y0 + 1.5)
    assert (d.state, d.basis, d.valid_from) == (nv.FLAG, nv.ISIN_VINTAGE_ONLY, None)
    assert nv.decide(NAV0, vintage_lo=Y0 + 0.5) is None
    assert nv.decide(NAV0) is None
    assert nv.decide(None, documented=date(2010, 1, 1)) is None


@pytest.mark.parametrize("args", [
    dict(kiid_launch=date(2010, 3, 1)), dict(documented=date(2008, 6, 30), vintage_lo=2007.5),
])
def test_every_cut_is_after_the_first_nav(args):
    d = nv.decide(NAV0, **args)
    assert d.state == nv.CUT and d.valid_from > NAV0           # the table's CHECK (valid_from > first_nav)


def test_states_and_bases_match_the_drafted_ddl():
    assert nv.STATES == ("CUT", "REVIEW", "FLAG")
    assert set(nv.BASES) == {"KIID_CLASS_LAUNCH", "FACTSHEET_CORROBORATED", "ISIN_VINTAGE_ONLY", "SOURCE_CONFLICT", "DATE_DISAGREES"}


# ── nav_relation ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_the_switch_ships_off():
    assert config.NAV_VALID_FROM_ENABLED is False
    assert nv.nav_relation("monthly") == "bronze.fund_nav_monthly"
    assert nv.nav_relation("daily") == "bronze.fund_nav_daily"


def test_nav_relation_on_reads_the_views():
    assert nv.nav_relation("monthly", enabled=True) == "silver.v_fund_nav_monthly_valid"
    assert nv.nav_relation("daily", enabled=True) == "silver.v_fund_nav_daily_valid"
    with pytest.raises(ValueError):
        nv.nav_relation("weekly")
