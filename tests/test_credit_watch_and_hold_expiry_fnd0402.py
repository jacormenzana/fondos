# tests/test_credit_watch_and_hold_expiry_fnd0402.py
# -*- coding: utf-8 -*-
"""FND-0402 plan v3.2 S0: the data-hold expiry warning (shared/data_hold.py) and the factsheet credit measures + print-only credit watch (shared/credit_breakdown.py). Pure (R-7: no DB)."""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import shared.config as cfg  # noqa: E402
from shared import credit_breakdown as cb  # noqa: E402
from shared.data_hold import attention_lines, expiring  # noqa: E402

HOLDS = {
    "IE00008TZ2E8": {"ap": "FND-0402", "since": "2026-12-05", "until": "2027-03-05", "reason": "credit quality under review in the ticket"},
    "ES0116848013": {"ap": "FND-0403", "since": "2027-04-01", "until": "2027-05-01", "reason": "a hold that has not started on the dates tested"},
    "LU0000000000": {"ap": "FND-0404", "since": "bad", "until": "2027-03-01", "reason": "unreadable dates are never reported here"},
}
BAND = dict(min_weight=-10.0, sum_min=80.0, sum_max=110.0)


# ── S0a: hold expiry warning ──────────────────────────────────────────────────────────────

def test_config_ships_a_14_day_warning():
    assert cfg.P3_DATA_HOLD_WARN_DAYS == 14


def test_a_hold_far_from_its_end_is_silent():
    assert expiring(HOLDS, date(2027, 2, 18), 14) == []
    assert attention_lines(HOLDS, date(2027, 2, 18), 14) == []


def test_a_hold_inside_the_window_warns_with_the_days_left():
    out = expiring(HOLDS, date(2027, 2, 20), 14)
    assert [(i, left) for i, _, left in out] == [("IE00008TZ2E8", 13)]
    (line,) = attention_lines(HOLDS, date(2027, 2, 20), 14)
    assert "IE00008TZ2E8" in line and "expires on 2027-03-05 (13 days)" in line and "FND-0402" in line


def test_the_last_day_still_warns_and_the_day_after_reports_the_lapse():
    assert [left for _, _, left in expiring(HOLDS, date(2027, 3, 5), 14)] == [0]
    (line,) = attention_lines(HOLDS, date(2027, 3, 6), 14)
    assert "LAPSED on 2027-03-05" in line and "selectable again" in line


def test_a_hold_not_started_or_unreadable_is_not_reported():
    isins = {i for i, _, _ in expiring(HOLDS, date(2026, 12, 31), 400)}
    assert isins == {"IE00008TZ2E8"}


# ── S0b: edition measures ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("label, bucket", [("BBB-", "IG"), ("A-1+", "IG"), ("A-3", "IG"), ("BB+", "HY"), ("SD", "HY"), ("D", "HY"),
                                           (None, "UNKNOWN"), ("Other", "UNKNOWN"), ("850", "UNKNOWN"), ("", "UNKNOWN")])
def test_rating_buckets(label, bucket):
    assert cb.rating_bucket(label) == bucket


def test_full_edition_measures():
    m = cb.edition_measures([("BB", 60.0), ("BBB", 20.0), (None, 20.0)], **BAND)
    assert m["valid"] and m["S"] == 100.0 and m["M"] == 0.0 and m["R"] == 80.0 and m["U"] == 20.0
    assert m["HY_rated"] == pytest.approx(0.75) and m["HY_upper"] == pytest.approx(0.75) and m["rated_share"] == pytest.approx(0.8)


def test_truncated_edition_counts_the_cut_tail_against_it_in_hy_upper_only():
    m = cb.edition_measures([("BBB", 80.0), ("BB", 5.0)], **BAND)            # printed sum 85 % = top-10 cut: valid
    assert m["valid"] and m["M"] == pytest.approx(15.0)
    assert m["HY_rated"] == pytest.approx(5 / 85) and m["HY_upper"] == pytest.approx(20 / 100)


def test_validity_band():
    assert not cb.edition_measures([("BBB", 90.0), ("BB", -15.0)], **BAND)["valid"]
    assert cb.edition_measures([("BBB", 90.0), ("BB", -15.0)], **BAND)["invalid_reason"] == "negative_weight"
    assert cb.edition_measures([("BBB", 70.0)], **BAND)["invalid_reason"] == "sum_out_of_band"
    assert cb.edition_measures([("BBB", 115.0)], **BAND)["invalid_reason"] == "sum_out_of_band"
    assert cb.edition_measures([("BBB", 95.0), ("BB", -5.0)], **BAND)["valid"]   # a small short position is allowed
    assert cb.edition_measures([], **BAND)["invalid_reason"] == "empty"


def test_no_rated_weight_gives_no_ratio():
    m = cb.edition_measures([(None, 100.0)], **BAND)
    assert m["R"] == 0.0 and m["HY_rated"] is None and m["HY_upper"] is None


def test_config_ships_the_owner_approved_band_and_the_majority_watch_level():
    assert (cfg.CQ_EDITION_MIN_WEIGHT_PCT, cfg.CQ_EDITION_SUM_MIN_PCT, cfg.CQ_EDITION_SUM_MAX_PCT) == (-10.0, 80.0, 110.0)
    assert cfg.P3_CREDIT_WATCH_HY_RATED_MIN == 0.50


# ── S0b: watch lines (print-only) ─────────────────────────────────────────────────────────

def test_watch_prints_only_selected_funds_at_or_above_the_level():
    meas = {
        "A": {**cb.edition_measures([("BB", 50.0), ("BBB", 50.0)], **BAND), "data_as_of": date(2026, 9, 30)},
        "B": {**cb.edition_measures([("BB", 40.0), ("BBB", 60.0)], **BAND), "data_as_of": date(2026, 9, 30)},
        "C": {**cb.edition_measures([("BB", 90.0), ("BBB", 10.0)], **BAND), "data_as_of": date(2026, 9, 30)},
        "D": {**cb.edition_measures([(None, 100.0)], **BAND), "data_as_of": date(2026, 9, 30)},
    }
    lines = cb.watch_lines(meas, ["A", "B", "D", "Z"], 0.50)                   # C is not selected; Z has no edition; D has no rated weight
    assert len(lines) == 1 and lines[0].startswith("credit watch: A factsheet HY 50.0%")


def test_watch_marks_an_invalid_edition_instead_of_hiding_it():
    meas = {"A": {**cb.edition_measures([("BB", 120.0)], **BAND), "data_as_of": None}}
    (line,) = cb.watch_lines(meas, ["A"], 0.50)
    assert "edition INVALID (sum_out_of_band)" in line
