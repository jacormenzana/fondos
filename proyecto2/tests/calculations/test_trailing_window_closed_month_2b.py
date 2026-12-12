# -*- coding: utf-8 -*-
"""Package January model, step 2b (FND-0438 log 3789): with TRAILING_WINDOW_CLOSED_MONTH_ENABLED every trailing window runs between two closed month-ends exactly N months
apart, both included. Same rule in the scalar horizons, the rolling timeseries, momentum, the audit mirror and the report recomputation. Hermetic (R-7)."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

_ROOT = Path(__file__).resolve().parents[3]
for p in (str(_ROOT), str(_ROOT / "proyecto2")):
    if p not in sys.path:
        sys.path.insert(0, p)

from shared import config, report_reconciliation as rr   # noqa: E402
from shared.closed_month import closed_window_bounds   # noqa: E402
from shared.statistical_audit import window_coverage as wc   # noqa: E402
from shared.statistical_audit.timeseries import scalar_window_cpi   # noqa: E402
from src.calculations import momentum as mom   # noqa: E402
from src.calculations.returns import (annualized_return, closed_month_window, rolling_window_admissible, trailing_window,   # noqa: E402
                                      window_coverage_ok)
from src.calculations.rolling_stats import compute_rolling_rows   # noqa: E402

WINDOWS = {"rolling_1y": 12, "rolling_3y": 36}


@pytest.fixture(autouse=True)
def _on(monkeypatch):
    monkeypatch.setattr(config, "TRAILING_WINDOW_CLOSED_MONTH_ENABLED", True)


def _nav(first="2018-01-31", last="2026-10-31", extra=None, drop=()):
    d = pd.date_range(first, last, freq="ME")
    rng = np.random.default_rng(5)
    df = pd.DataFrame({"date": d, "nav": 100.0 * np.cumprod(1.0 + rng.normal(0.004, 0.02, len(d)))})
    df = df[~df["date"].isin(pd.to_datetime(list(drop)))]
    if extra:
        df = pd.concat([df, pd.DataFrame({"date": [pd.Timestamp(extra)], "nav": [df["nav"].iloc[-1] * 1.5]})])
    return df.reset_index(drop=True)


CASES = {
    "month_end": _nav(),
    "open_last_month": _nav(extra="2026-11-12"),
    "gap_inside": _nav(drop=["2026-03-31"]),
    "business_day_stamps": _nav().assign(date=lambda x: x["date"] - pd.to_timedelta(np.arange(len(x)) % 4, unit="D")),
}


@pytest.mark.parametrize("case", sorted(CASES))
def test_the_window_holds_n_monthly_returns_between_two_closes(case):
    nav = CASES[case]
    w = trailing_window(nav, 12)
    assert (w["date"].iloc[0].year, w["date"].iloc[0].month) == (2025, 10) and (w["date"].iloc[-1].year, w["date"].iloc[-1].month) == (2026, 10)
    assert len(w) == (12 if case == "gap_inside" else 13)
    assert annualized_return(w["nav"], 12, dates=w["date"]) == pytest.approx(closed_month_window(nav, 12)["value"], rel=1e-12)


def test_the_result_does_not_depend_on_row_order_or_on_the_open_month():
    nav = _nav()
    a = trailing_window(nav, 36)
    pd.testing.assert_frame_equal(a, trailing_window(CASES["open_last_month"].sample(frac=1.0, random_state=1), 36))


def test_no_base_close_means_no_window_never_a_shorter_one():
    young = _nav("2023-10-31")                                     # 37 month-ends
    assert len(trailing_window(young, 36)) == 37 and window_coverage_ok(young, 36)
    assert trailing_window(young.iloc[1:], 36).empty and not window_coverage_ok(young.iloc[1:], 36)
    missing_base = _nav(drop=["2025-10-31"])
    assert trailing_window(missing_base, 12).empty and not rolling_window_admissible(missing_base, 12, 12)
    assert trailing_window(pd.DataFrame(columns=["date", "nav"]), 12).empty


def test_a_long_hole_inside_the_window_is_still_refused():
    hole = _nav(drop=[str(d.date()) for d in pd.date_range("2025-01-31", "2025-07-31", freq="ME")])
    assert not trailing_window(hole, 36).empty and not window_coverage_ok(hole, 36)


def test_bounds_are_point_in_time():
    nav = CASES["open_last_month"]
    lo, hi = closed_window_bounds(nav["date"], 12)
    for i in (0, 11, 12, 40, len(nav) - 2, len(nav) - 1):
        l2, h2 = closed_window_bounds(nav["date"].iloc[:i + 1], 12)
        assert (lo[i], hi[i]) == (l2[-1], h2[-1])
    assert hi[-1] == len(nav) - 2 and lo[11] == -1 and lo[12] == 0
    with pytest.raises(ValueError):
        closed_window_bounds(nav["date"], 0)


@pytest.mark.parametrize("case", sorted(CASES))
def test_every_timeseries_point_is_the_scalar_window_at_that_date(case):
    nav = CASES[case]
    rows = [r for r in compute_rolling_rows("X", nav, WINDOWS, min_obs=12) if r["metric"] == "return_ann"]
    assert rows
    for r in rows:
        upto = nav[nav["date"] <= pd.Timestamp(r["date"])]
        w = trailing_window(upto, WINDOWS[r["window"]])
        assert r["source_rows"] == len(w) and r["date"] == w["date"].iloc[-1].date().isoformat()
        assert r["value"] == pytest.approx(annualized_return(w["nav"], 12, dates=w["date"]), rel=1e-12)
    last = {w: max(r["date"] for r in rows if r["window"] == w) for w in WINDOWS}
    assert all(pd.Timestamp(d) <= pd.Timestamp("2026-10-31") for d in last.values())        # an open month has no point


def test_the_timeseries_reports_the_windows_it_cannot_cover_and_daily_series_are_untouched(monkeypatch):
    unc = set()
    compute_rolling_rows("X", _nav("2025-03-31"), WINDOWS, min_obs=12, uncovered_windows=unc)
    assert "rolling_3y" in unc
    days = pd.bdate_range("2026-01-02", "2026-10-30")
    daily = pd.DataFrame({"date": days, "nav": 100.0 * 1.0002 ** np.arange(len(days))})
    on = compute_rolling_rows("X", daily, {"rolling_6m": 6}, min_obs=15, periods_per_year=252)
    monkeypatch.setattr(config, "TRAILING_WINDOW_CLOSED_MONTH_ENABLED", False)
    assert on and on == compute_rolling_rows("X", daily, {"rolling_6m": 6}, min_obs=15, periods_per_year=252)


class _Conn:
    def __init__(self, value):
        self.value = value

    def execute(self, sql, params=None):
        rows = [(f"P{i}", self.value) for i in range(6)] if params[0] == "rolling_1y" else []
        return type("R", (), {"fetchall": lambda _self: rows})()


@pytest.mark.parametrize("coverage", [True, False])
def test_momentum_uses_the_closed_window_of_the_peers(monkeypatch, coverage):
    monkeypatch.setattr(config, "ROLLING_WINDOW_COVERAGE_ENABLED", coverage)
    nav = CASES["open_last_month"]
    for frame, expected in ((nav, True), (_nav("2025-11-30"), False)):
        mom.reset_category_returns_cache()
        out = {m: v for m, v, _ in mom.compute_momentum("F", "Mixtos", frame, _Conn(0.01))}
        assert ("momentum_1y" in out) is expected
        if expected:
            assert out["momentum_1y"] == pytest.approx(closed_month_window(nav, 12)["value"] - 0.01, rel=1e-12)
    mom.reset_category_returns_cache()


@pytest.mark.parametrize("case", sorted(CASES))
def test_the_audit_mirror_judges_the_stored_window_like_the_writer(case):
    nav = CASES[case]
    frames = {"FULL": nav, "NOBASE": nav[nav["date"] >= "2025-11-01"], "EDGE": nav[nav["date"] >= "2025-10-01"]}
    nd = pd.concat([f.assign(isin=k)[["isin", "date"]] for k, f in frames.items()])
    stored = pd.DataFrame([(k, "rolling_1y") for k in frames], columns=["isin", "horizon"])
    bad = set(wc.rolling_coverage_violations(nd, stored, WINDOWS, 35, config.P3_FUND_NAV_MIN_COVERAGE, config.P3_FUND_NAV_MAX_GAP_RUN_MONTHS, closed_month=True)["isin"])
    assert bad == {k for k, f in frames.items() if not window_coverage_ok(f.reset_index(drop=True), 12)} == {"NOBASE"}


def test_the_audit_span_of_the_earliest_point_has_no_tolerance():
    first = {"A": pd.Timestamp("2023-10-31"), "B": pd.Timestamp("2023-11-30")}
    pts = pd.DataFrame([("A", "rolling_3y", "2026-10-31"), ("B", "rolling_3y", "2026-10-31")], columns=["isin", "window", "first_point"])
    assert set(wc.timeseries_coverage_violations(first, pts, WINDOWS, 35, closed_month=True)["isin"]) == {"B"}
    assert wc.timeseries_coverage_violations(first, pts, WINDOWS, 35).empty                                     # the old rule tolerated one month


def test_the_audit_locates_the_cpi_window_from_the_last_closed_month():
    nav = CASES["open_last_month"].assign(isin="X")
    months = pd.date_range("2017-12-01", "2026-12-01", freq="MS")
    ipc = pd.DataFrame({"date": months, "ipc_index": 100.0 + np.arange(len(months)) ** 1.5})
    rows = pd.DataFrame([("X", "rolling_1y", "v1", 13)], columns=["isin", "horizon", "metric_version", "n_obs"])
    got = scalar_window_cpi(rows, nav, ipc, closed_month_horizons=("rolling_1y",))["window_cpi_cum"].iloc[0]
    at = ipc.assign(m=ipc["date"].dt.to_period("M")).set_index("m")["ipc_index"]
    assert got == pytest.approx(at["2026-10"] / at["2025-10"] - 1.0, rel=1e-12)
    assert scalar_window_cpi(rows, nav, ipc)["window_cpi_cum"].iloc[0] != pytest.approx(got, rel=1e-6)          # located from the open last NAV


@pytest.mark.parametrize("case", sorted(CASES))
def test_the_report_recomputation_matches_p2(case):
    nav = CASES[case]
    w = trailing_window(nav, 12)
    for by_dates in (True, False):
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(config, "ANNUALIZATION_BY_DATES_ENABLED", by_dates)
            p2 = annualized_return(w["nav"], 12, dates=w["date"])
        assert rr.recompute_headline(nav, by_dates=by_dates, closed_window=True)["ret_1y"] == pytest.approx(p2, rel=1e-12)
    w3 = trailing_window(nav, 36)
    ok = [("X", "3A", 36, True, annualized_return(w3["nav"], 12, dates=w3["date"]), nav), ("X", "3M", 3, False, closed_month_window(nav, 3)["value"], nav),
          ("X", "5A", 60, True, None, nav)]
    rr.check_closed_windows(ok)
    with pytest.raises(rr.ReportWindowSpanError, match="3M"):
        rr.check_closed_windows([("X", "3M", 3, False, closed_month_window(nav, 3)["value"] + 0.001, nav)])
    with pytest.raises(rr.ReportWindowSpanError, match="no tiene|no 60|has no 60"):
        rr.check_closed_windows([("X", "5A", 60, True, 0.05, _nav("2025-01-31"))])


def test_the_report_only_horizons_never_reach_the_selection_panel():
    assert set(config.CLOSED_MONTH_SHORT_HORIZONS) < set(config.REPORT_ONLY_HORIZONS) and set(config.REPORT_ONLY_HORIZONS) <= set(config.HORIZONS)
