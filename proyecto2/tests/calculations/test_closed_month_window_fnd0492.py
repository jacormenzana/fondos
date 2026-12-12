# -*- coding: utf-8 -*-
"""FND-0492 A1: returns.closed_month_window -- the 12-month return between two closed month-ends (no pipeline import, R-7)."""
import sys
from pathlib import Path

import pandas as pd
import pytest

_ROOT = Path(__file__).resolve().parents[3]
for p in (str(_ROOT), str(_ROOT / "proyecto2")):
    if p not in sys.path:
        sys.path.insert(0, p)

from src.calculations.returns import closed_month_window, trailing_window   # noqa: E402


def _nav(dates, navs):
    return pd.DataFrame({"date": pd.to_datetime(dates), "nav": navs})


def _monthly(start, n, last_extra=None):
    dates = list(pd.date_range(start, periods=n, freq="ME"))
    navs = [100.0 + i for i in range(n)]
    if last_extra:
        dates.append(pd.Timestamp(last_extra[0]))
        navs.append(last_extra[1])
    return _nav(dates, navs)


def test_exactly_twelve_closed_months_spans_twelve_returns():
    df = _monthly("2025-11-30", 13)                         # 2025-11-30 .. 2026-11-30
    w = closed_month_window(df, 12)
    assert w["base_date"] == pd.Timestamp("2025-11-30") and w["end_date"] == pd.Timestamp("2026-11-30")
    assert w["value"] == pytest.approx(112.0 / 100.0 - 1.0)
    assert w["n_rows"] == 13


def test_fewer_than_twelve_closed_months_gives_none():
    assert closed_month_window(_monthly("2025-12-31", 12), 12) is None   # 11 returns: young fund, no row


def test_intra_month_last_row_never_ends_the_window():
    df = _monthly("2025-11-30", 13, last_extra=("2026-12-07", 999.0))
    w = closed_month_window(df, 12)
    assert w["end_date"] == pd.Timestamp("2026-11-30")      # the open December row is ignored
    assert w["value"] == pytest.approx(112.0 / 100.0 - 1.0)


def test_last_business_day_stamp_closes_its_month():
    df = _nav(["2025-10-31", "2026-10-30"], [100.0, 110.0])  # 2026-10-30 is a Friday, within the close tolerance
    w = closed_month_window(df, 12)
    assert w["end_date"] == pd.Timestamp("2026-10-31") and w["value"] == pytest.approx(0.10)


def test_missing_base_month_gives_none():
    df = _monthly("2025-11-30", 13).drop(index=0)            # the 2025-11 close is missing
    assert closed_month_window(df, 12) is None


def test_mid_month_base_is_not_a_close():
    df = _nav(["2025-11-15", "2026-11-30"], [100.0, 110.0])
    assert closed_month_window(df, 12) is None


def test_non_positive_base_and_empty():
    assert closed_month_window(_nav(["2025-11-30", "2026-11-30"], [0.0, 1.0]), 12) is None
    assert closed_month_window(_nav([], []), 12) is None


def test_trailing_window_is_unchanged(monkeypatch):
    from shared import config
    monkeypatch.setattr(config, "TRAILING_WINDOW_CLOSED_MONTH_ENABLED", False)          # FND-0438 2b: the OFF path keeps the old window bit for bit
    """The old rolling window still drops the base month (A1 is fixed by the new horizon, never by changing trailing_window)."""
    df = _monthly("2025-11-30", 13)
    assert trailing_window(df, 12)["date"].min() == pd.Timestamp("2025-12-31")
