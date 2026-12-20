# proyecto3/tests/test_identical_nav_twins_fnd0434.py
# -*- coding: utf-8 -*-
"""
FND-0434: rule 3 of proyecto3/src/duplicate_holdings.py -- two funds whose monthly NAV is the same number on enough MOVING month-ends are one fund,
whatever their manager string or family (a class whose history was mirrored or back-filled from its source class).

  * a full mirror under two manager strings and two families is a pair; the PIT twin map (twins_of) and the promotion gate (check_scenario) both get it;
  * a constant NAV (money-market at 1.0000) never matches: only months where both moved count;
  * fewer identical months than the floor, or a different value at the 4th decimal, is no pair;
  * a partial back-fill (identical history, then each class its own NAV) is a pair once the identical stretch reaches the floor;
  * switch OFF: the loader returns nothing and reads nothing, so twins_of and check_scenario are what they were.
Pure, plus a fake connection: no database (R-7).
"""

import sys
from pathlib import Path

import pandas as pd
import pytest

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from shared import config as cfg  # noqa: E402
from proyecto3.src import duplicate_holdings as dh  # noqa: E402

MONTHS = pd.date_range("2002-04-30", periods=60, freq="ME")


def _series(isin: str, start: float = 100.0, step: float = 0.37, months=MONTHS) -> list:
    return [(isin, d.date(), round(start + step * i + (i % 5) * 0.011, 4)) for i, d in enumerate(months)]


def _pairs(rows, min_months=36, decimals=4):
    return dh.identical_nav_pairs(rows, min_months=min_months, decimals=decimals)


def test_a_full_mirror_is_a_pair():
    src = _series("LU0000000001")
    mirror = [("LU3000000002", d, v) for _i, d, v in src]
    pairs = _pairs(src + mirror)
    assert [(a, b) for a, b, _ in pairs] == [("LU0000000001", "LU3000000002")]
    assert "59 moving month-ends" in pairs[0][2]


def test_constant_nav_never_matches():
    flat_a = [("A", d.date(), 1.0) for d in MONTHS]
    flat_b = [("B", d.date(), 1.0) for d in MONTHS]
    assert _pairs(flat_a + flat_b) == []


def test_below_the_floor_or_a_different_fourth_decimal_is_no_pair():
    src = _series("A")
    assert _pairs(src + [("B", d, v) for _i, d, v in src[:30]]) == []                     # 29 moving months in common
    assert _pairs(src + [("B", d, round(v + 0.0001, 4)) for _i, d, v in src]) == []       # never the same number


def test_a_partial_back_fill_is_a_pair_once_the_identical_stretch_reaches_the_floor():
    src = _series("A")
    backfilled = [("B", d, v) for _i, d, v in src[:40]] + [("B", d, round(v * 0.97, 4)) for _i, d, v in src[40:]]
    assert [(a, b) for a, b, _ in _pairs(src + backfilled)] == [("A", "B")]


def test_merge_pairs_keeps_one_entry_per_pair():
    merged = dh.merge_pairs([("A", "B", "same fund_family_id F")], [("A", "B", "identical"), ("C", "D", "identical")])
    assert merged == [("A", "B", "same fund_family_id F"), ("C", "D", "identical")]


class _Conn:
    """Answers the three reads of twins_of / check_scenario from fixed rows and records the SQL."""

    def __init__(self, holdings, nav_rows):
        self.holdings, self.nav_rows, self.sql = holdings, nav_rows, []

    def execute(self, sql, params=()):
        s = " ".join(sql.split())
        self.sql.append(s)
        rows = []
        if s.startswith("SELECT isin, fund_family_id, management_company FROM fund_master"):
            rows = self.holdings
        elif "FROM fund_nav_monthly" in s and "nav > 0" in s:
            rows = self.nav_rows                                               # rule 3: whole history
        elif "FROM fund_nav_monthly" in s:
            rows = []                                                          # rule 2's recent window: nothing in common (the pair stopped pricing)
        return type("C", (), {"fetchall": lambda _self: rows})()

    def rollback(self):
        pass


HOLDINGS = [("LU0146864797", "FAM_000562", "Deutsche"), ("LU3261874021", "FAM_000747", "DWS INVESTMENT S.A. LUXEMBOURG 3")]


def _mirror_rows():
    src = _series("LU0146864797")
    return src + [("LU3261874021", d, v) for _i, d, v in src]


def test_twins_of_and_the_gate_catch_the_mirror_when_on(monkeypatch):
    monkeypatch.setattr(cfg, "DUPLICATE_FUND_IDENTICAL_NAV_ENABLED", True, raising=False)
    monkeypatch.setattr(cfg, "DUPLICATE_FUND_IDENTICAL_NAV_MIN_MONTHS", 36, raising=False)
    monkeypatch.setattr(cfg, "DUPLICATE_FUND_IDENTICAL_NAV_DECIMALS", 4, raising=False)
    isins = ["LU0146864797", "LU3261874021"]
    tw = dh.twins_of(_Conn(HOLDINGS, _mirror_rows()), isins, "none")
    assert tw == {"LU0146864797": frozenset({"LU3261874021"}), "LU3261874021": frozenset({"LU0146864797"})}
    pairs, problem = dh.check_scenario(_Conn(HOLDINGS, _mirror_rows()), isins)
    assert problem is None and [(a, b) for a, b, _ in pairs] == [tuple(isins)]


def test_switch_off_reads_nothing_and_finds_no_pair(monkeypatch):
    monkeypatch.setattr(cfg, "DUPLICATE_FUND_IDENTICAL_NAV_ENABLED", False, raising=False)
    conn = _Conn(HOLDINGS, _mirror_rows())
    assert dh.twins_of(conn, ["LU0146864797", "LU3261874021"], "none") == {}
    assert not [s for s in conn.sql if "nav > 0" in s]
