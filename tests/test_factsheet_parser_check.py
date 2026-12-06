"""FND-0442 Phase 0: the pure pieces of scripts/audit/p1/factsheet_parser_check.py (no database, no PDF)."""
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))
sys.path.insert(0, str(_ROOT / "scripts" / "audit" / "p1"))

import factsheet_parser_check as F  # noqa: E402


@pytest.mark.parametrize("total, bucket", [(None, "none"), (60.0, "<75"), (75.0, "75-100"), (100.0, "75-100"), (100.00005, "75-100"), (100.5, ">100")])
def test_total_bucket(total, bucket):
    assert F.total_bucket(total) == bucket


def test_identical_rows_agree_fully():
    rows = {"X": {1: ("United States", 60.5), 2: ("Japan", 10.0)}}
    r = F.compare(rows, rows)
    assert (r["rows"], r["agree"], r["editions"], r["editions_ok"], r["bad"]) == (2, 2, 1, 1, [])


def test_label_case_and_spacing_are_not_a_difference_but_a_weight_beyond_the_tolerance_is():
    parsed = {"X": {1: ("United States ", 60.5), 2: ("Japan", 10.0)}}
    read = {"X": {1: ("united states", 60.5), 2: ("Japan", 10.02)}}
    r = F.compare(parsed, read)
    assert (r["agree"], r["editions_ok"]) == (1, 0) and r["bad"][0][:2] == ("X", 2)


def test_a_missing_or_extra_row_counts_against_the_parser():
    parsed = {"X": {1: ("France", 50.0)}}
    read = {"X": {1: ("France", 50.0), 2: ("Other", 5.0)}}
    r = F.compare(parsed, read)
    assert (r["rows"], r["agree"]) == (2, 1)
    r2 = F.compare({"X": {1: ("France", 50.0), 2: ("Spain", 1.0)}}, {"X": {1: ("France", 50.0)}})
    assert (r2["rows"], r2["agree"]) == (2, 1)


def test_a_null_weight_never_agrees():
    r = F.compare({"X": {1: ("France", None)}}, {"X": {1: ("France", 50.0)}})
    assert r["agree"] == 0


def test_wilson_lower_bound():
    assert F.wilson_lower(0, 0) == 0.0
    assert F.wilson_lower(60, 60) == pytest.approx(60 / (60 + 1.6449 ** 2), abs=1e-9)        # all right: n / (n + z^2)
    assert 0.85 < F.wilson_lower(95, 100) < 0.95
