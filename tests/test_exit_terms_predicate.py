# -*- coding: utf-8 -*-
"""Pure tests of the exit-terms rule (FND-0495, shared/exit_terms.py) and of its place in the scorer. No DB, no network (R-7)."""
import sys
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from shared import exit_terms as et  # noqa: E402

OLDEST = date(2023, 12, 13)
SUBS = ("Defensiva", "Equilibrada", "Dinamica")


def _t(basis="Stated", interval=None, notice=None):
    return dict(zip(et.COLUMNS, (basis, interval, notice)))


@pytest.mark.parametrize("terms, excluded", [
    (_t("ELTIF"), True), (_t("No_Redemption"), True), (_t("No_Redemption", 1, 0), True),
    (_t(interval=5, notice=6), True),          # weekly + 6
    (_t(interval=10), True),                   # every two weeks, exactly on the limit
    (_t(interval=21), True),
    (_t(notice=9), True),                      # frequency unknown: the notice alone reaches the limit (1 + 9)
    (_t(interval=5), False), (_t(interval=5, notice=4), False), (_t(interval=1, notice=1), False), (_t(interval=1), False), (_t(notice=5), False),
    (_t("Not_Stated"), False), (_t(None), False), (None, False),
])
def test_the_rule(terms, excluded):
    r = et.exclusion_reason(terms, 10)
    assert bool(r) is excluded and (r is None or r.startswith("exit_terms: "))


def test_silence_keeps_the_fund_with_a_warning():
    assert et.warning(_t(interval=1)) is None and et.warning(_t(interval=5, notice=2)) is None and et.warning(_t("ELTIF")) is None
    assert "not stated" in et.warning(_t("Not_Stated")) and "not evaluated" in et.warning(_t(None)) and "not evaluated" in et.warning(None)
    assert "notice 5 bd" in et.warning(_t(notice=5)) and "notice not stated" in et.warning(_t(interval=5))


def test_a_fund_is_excluded_or_warned_never_both():
    terms = {"A": _t("ELTIF"), "B": _t(interval=10), "C": _t("Not_Stated"), "D": _t(interval=1)}
    reasons, warnings = et.reasons_and_warnings(terms, 10, OLDEST)
    assert set(reasons) == {"A", "B"} and set(warnings) == {"C"}


def test_a_kid_older_than_three_years_warns_and_never_excludes():
    """Owner approval 2026-12-13: whatever an old KID says, the fund stays eligible with a warning; the limit is inclusive and an unknown date is not old."""
    def dated(d, *a, **k):
        return {**_t(*a, **k), et.KID_DATE: d}
    old, limit = date(2014, 2, 12), OLDEST
    terms = {"OLD_WEEKLY": dated(old, interval=5, notice=7), "OLD_ELTIF": dated(old, "ELTIF"), "OLD_DAILY": dated(old, interval=1),
             "AT_LIMIT": dated(limit, interval=5, notice=7), "NO_DATE": dated(None, "ELTIF"), "NEW_DAILY": dated(date(2026, 4, 1), interval=1)}
    reasons, warnings = et.reasons_and_warnings(terms, 10, OLDEST)
    assert set(reasons) == {"AT_LIMIT", "NO_DATE"} and set(warnings) == {"OLD_WEEKLY", "OLD_ELTIF", "OLD_DAILY"}
    assert "KID dated 2014-02-12" in warnings["OLD_WEEKLY"] and "= 12 >= 10" in warnings["OLD_WEEKLY"] and "it says" not in warnings["OLD_DAILY"]


def test_the_oldest_accepted_kid_date():
    from shared import config as cfg
    assert cfg.P3_EXIT_KID_MAX_AGE_YEARS == 3
    assert et.oldest_kid_date(date(2026, 12, 13), 3) == OLDEST and et.oldest_kid_date(date(2028, 2, 29), 3) == date(2025, 2, 28)


def test_the_rule_refuses_to_run_on_columns_never_filled():
    class Conn:
        def execute(self, *_):
            return self

        def fetchall(self):
            return [("A", None, None, None, None)]
    with pytest.raises(RuntimeError, match="no fund has KID exit terms"):
        et.load_exit_terms(Conn())


def test_it_ships_on_and_the_scorer_applies_it_in_every_sub_portfolio_only_when_on(monkeypatch):
    from proyecto3.src import fund_scorer as fs
    assert fs._shared_config.P3_EXIT_TERMS_ENABLED is True and fs._shared_config.P3_EXIT_WINDOW_MAX_BD == 10       # the owner's order of 2026-12-13
    monkeypatch.setattr(fs._shared_config, "P3_EXIT_TERMS_ENABLED", False)
    row = pd.Series({"exit_terms_reason": "exit_terms: ELTIF vehicle", "max_dd": -0.01, "return_ann_real": 0.05, "srri_nav": 2})
    for sub in SUBS:
        assert fs.check_hard_filters(row, sub) is None
    monkeypatch.setattr(fs._shared_config, "P3_EXIT_TERMS_ENABLED", True)
    for sub in SUBS:
        assert fs.check_hard_filters(row, sub) == "exit_terms: ELTIF vehicle"
        assert fs.check_hard_filters(row.drop("exit_terms_reason"), sub) is None                                   # an absent column never excludes
        # the publication-frequency flag alone never excludes
        assert fs.check_hard_filters(row.drop("exit_terms_reason").combine_first(pd.Series({"short_liquidity_flag__rolling_6m": 0.96})), sub) is None


def test_the_report_names_selected_funds_with_silent_or_restricted_terms():
    from proyecto3.src import report_warnings as rw
    w = {"suspects": [], "breaches": {}, "unmapped": [], "us": {"us_index": 0.0, "us_equity": 0.0, "total": 1.0}, "cap": "", "error": None,
         "exit_terms": {"XX0000000001": "exit_terms: dealing frequency not stated in the KID"}, "exit_rule_on": False}
    line = [x for x in rw.warning_lines(w) if "XX0000000001" in x]
    assert len(line) == 1 and "OFF, informativo" in line[0]
