# tests/test_nav_weekend_repeat_fnd0498.py
# -*- coding: utf-8 -*-
"""
FND-0498: weekend rows of the daily NAV that only repeat the previous price (shared/nav_weekend_repeat.py).

  * a Saturday / Sunday row equal to the row before it is dropped; a weekend row with another NAV (a genuine price) is kept;
  * a weekday row is never dropped, even when the NAV did not move (that is what the liquidity flag measures);
  * per fund in a long frame: the first row of a fund is never compared with another fund's last row;
  * switch OFF = identity (the same object), nothing to drop = the same object;
  * the point of the fix: a fund that moves every business day, read with its carried-forward weekend rows, gets the SAME
    short_liquidity_flag (P2 short_horizon and the PIT pit_short_horizon) as the same fund without them.
Pure: no DB, no pipeline imports (R-7).
"""

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from shared import config
from shared.nav_weekend_repeat import drop_weekend_repeats, weekend_repeat_mask


def _business_series(n: int, start: str = "2026-06-01", seed: int = 7) -> pd.DataFrame:
    """A fund that moves every business day (no zero return)."""
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range(start, periods=n)
    nav = 100.0 * np.cumprod(1.0 + rng.normal(0.0002, 0.003, n))
    return pd.DataFrame({"date": dates, "nav": nav})


def _with_weekend_repeats(bus: pd.DataFrame) -> pd.DataFrame:
    """The same fund as a source that carries Friday's NAV to Saturday and Sunday."""
    rows = []
    for d, v in zip(bus["date"], bus["nav"]):
        rows.append((d, v))
        if d.dayofweek == 4:
            rows.append((d + pd.Timedelta(days=1), v))
            rows.append((d + pd.Timedelta(days=2), v))
    return pd.DataFrame(rows, columns=["date", "nav"])


def test_drops_carried_forward_saturday_and_sunday():
    df = pd.DataFrame({"date": pd.to_datetime(["2026-12-03", "2026-12-04", "2026-12-05", "2026-12-06", "2026-12-07"]),
                       "nav": [10.0, 10.5, 10.5, 10.5, 10.7]})          # Thu, Fri, Sat (=Fri), Sun (=Sat), Mon
    out = drop_weekend_repeats(df, enabled=True)
    assert list(out["date"].dt.strftime("%a")) == ["Thu", "Fri", "Mon"]


def test_keeps_genuine_weekend_price_and_weekday_zero():
    df = pd.DataFrame({"date": pd.to_datetime(["2026-12-03", "2026-12-04", "2026-12-05", "2026-12-07", "2026-12-08"]),
                       "nav": [10.0, 10.0, 10.2, 10.3, 10.3]})          # Thu, Fri (=Thu, weekday), Sat (new price), Mon, Tue (=Mon)
    out = drop_weekend_repeats(df, enabled=True)
    assert out is df                                                  # nothing to drop: the same object


def test_unsorted_input_and_index_preserved():
    df = pd.DataFrame({"date": pd.to_datetime(["2026-12-07", "2026-12-05", "2026-12-04"]), "nav": [11.0, 10.5, 10.5]},
                      index=[30, 20, 10])
    out = drop_weekend_repeats(df, enabled=True)
    assert list(out.index) == [30, 10]                                # the Saturday repeat (index 20) goes, order kept


def test_per_fund_in_a_long_frame():
    df = pd.DataFrame({
        "isin": ["A", "A", "B", "B"],
        "date": pd.to_datetime(["2026-12-04", "2026-12-05", "2026-12-05", "2026-12-07"]),   # A: Fri, Sat(=Fri); B: Sat (first row), Mon
        "nav": [10.0, 10.0, 10.0, 10.1],
    })
    mask = weekend_repeat_mask(df, group_col="isin")
    assert mask.tolist() == [False, True, False, False]              # B's first row is not compared with A's last one


def test_null_nav_is_never_a_repeat():
    df = pd.DataFrame({"date": pd.to_datetime(["2026-12-04", "2026-12-05", "2026-12-06"]), "nav": [np.nan, np.nan, 1.0]})
    assert not weekend_repeat_mask(df).any()


def test_switch_off_is_identity(monkeypatch):
    df = _with_weekend_repeats(_business_series(30))
    monkeypatch.setattr(config, "NAV_DAILY_WEEKEND_REPEAT_DROP_ENABLED", False, raising=False)
    assert drop_weekend_repeats(df) is df
    monkeypatch.setattr(config, "NAV_DAILY_WEEKEND_REPEAT_DROP_ENABLED", True, raising=False)
    assert len(drop_weekend_repeats(df)) < len(df)


def test_empty_frame():
    df = pd.DataFrame(columns=["date", "nav"])
    assert drop_weekend_repeats(df, enabled=True) is df
    assert weekend_repeat_mask(df).empty


def test_p2_liquidity_flag_equals_flag_without_weekend_rows():
    from proyecto2.src.calculations.short_horizon import _liquidity_flag     # package path: a bare `src` clashes in the full suite

    bus = _business_series(200)
    raw = _with_weekend_repeats(bus)
    tail = config.SHORT_WINDOWS["rolling_6m"]
    flag_raw = _liquidity_flag(raw.tail(tail)["nav"].reset_index(drop=True))
    flag_bus = _liquidity_flag(bus.tail(tail)["nav"].reset_index(drop=True))
    cleaned = drop_weekend_repeats(raw, enabled=True).reset_index(drop=True)
    flag_clean = _liquidity_flag(cleaned.tail(tail)["nav"].reset_index(drop=True))
    assert flag_raw > 0.2                                             # above P3's trust threshold: short gates skipped
    assert flag_bus == 0.0
    assert flag_clean == flag_bus
    pd.testing.assert_frame_equal(cleaned, bus)                      # the business-day series, row for row


def test_pit_liquidity_flag_equals_flag_without_weekend_rows():
    from proyecto3.src.pit_short_horizon import short_gate_metrics

    bus = _business_series(200).assign(isin="X")
    raw = _with_weekend_repeats(bus[["date", "nav"]]).assign(isin="X")
    at = pd.DatetimeIndex([bus["date"].iloc[-1]])
    m_raw, _ = short_gate_metrics(raw, at)
    m_clean, _ = short_gate_metrics(drop_weekend_repeats(raw, group_col="isin", enabled=True), at)
    m_bus, _ = short_gate_metrics(bus, at)
    assert m_raw["short_liquidity_flag_6m"].iloc[0, 0] > 0.2
    for m in m_bus:
        pd.testing.assert_frame_equal(m_clean[m], m_bus[m])


# ---- wiring: both daily readers apply the rule, before the EUR view ------------------------------------------------------------------------------------
class _Conn:
    def __init__(self, rows):
        self.rows = rows

    def execute(self, sql, params=()):
        rows = self.rows
        return type("C", (), {"fetchall": lambda _self: rows})()


_ROWS = [(pd.Timestamp("2026-12-04").date(), 10.5), (pd.Timestamp("2026-12-05").date(), 10.5), (pd.Timestamp("2026-12-06").date(), 10.5),
         (pd.Timestamp("2026-12-07").date(), 10.7)]


@pytest.mark.parametrize("on, expected", [(True, ["Fri", "Mon"]), (False, ["Fri", "Sat", "Sun", "Mon"])])
def test_p2_load_nav_daily_drops_the_repeats_before_the_eur_view(monkeypatch, on, expected):
    from proyecto2.src.readers import db_readers
    seen = {}

    def _eur(_conn, _isin, df):
        seen["rows"] = len(df)
        return df

    monkeypatch.setattr(db_readers, "apply_eur_view", _eur)
    monkeypatch.setattr(config, "NAV_DAILY_WEEKEND_REPEAT_DROP_ENABLED", on, raising=False)
    out = db_readers.load_nav_daily(_Conn(_ROWS), "X")
    assert list(out["date"].dt.strftime("%a")) == expected and seen["rows"] == len(expected)
    assert list(out.index) == list(range(len(expected)))


@pytest.mark.parametrize("on, expected", [(True, 2), (False, 4)])
def test_pit_daily_chunks_drop_the_repeats_before_the_eur_view(monkeypatch, on, expected):
    from proyecto3.src import pit_inputs
    seen = {}

    def _eur(_conn, df):
        seen["rows"] = len(df)
        return df

    monkeypatch.setattr(pit_inputs, "apply_eur_view_frame", _eur)
    monkeypatch.setattr(config, "NAV_DAILY_WEEKEND_REPEAT_DROP_ENABLED", on, raising=False)
    (chunk,) = list(pit_inputs.iter_daily_chunks(_Conn([("X", d, v) for d, v in _ROWS]), ["X"]))
    assert len(chunk) == expected and seen["rows"] == expected
