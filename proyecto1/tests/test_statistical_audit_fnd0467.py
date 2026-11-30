# proyecto1/tests/test_statistical_audit_fnd0467.py
# -*- coding: utf-8 -*-
"""FND-0467: the audit runner's promotion-evidence fixes. No database (R-7)."""
from __future__ import annotations

import importlib.util
import os
import sys

import pandas as pd
import pytest

_ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.statistical_audit.applicability import APPLICABILITY_POPULATION, applicability_entry  # noqa: E402

_spec = importlib.util.spec_from_file_location("run_statistical_audit_fnd0467", os.path.join(_ROOT, "scripts", "audit", "stat", "run_statistical_audit.py"))
runner = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = runner
_spec.loader.exec_module(runner)


# ---------------------------------------------------------------- D-01: the timeseries blocks see the current universe only

class _SeriesConn:
    """Summary rows (isin, real_flag, min_date, max_date, n_dates, n_rows, n_null_batch, n_below_min_obs) for every (metric, window).
    FND-0473: one call per metric with every window in params[2]; each row comes back tagged with its window_label."""

    def __init__(self, rows):
        self.rows = rows
        self.calls = []

    def execute(self, _sql, params=(), *_a, **_k):
        self.calls.append(params)
        rows = [row + (w,) for w in params[2] for row in self.rows]
        return type("Cursor", (), {"fetchall": lambda self: list(rows)})()


def test_timeseries_integrity_ignores_the_funds_outside_the_universe():
    rows = [("IN", 0, "2020-01-31", "2020-03-31", 3, 4, 0, 0), ("OUT", 0, "2020-01-31", "2020-03-31", 3, 4, 0, 0)]      # both duplicated
    run = runner.AuditRun(domain="p2_metrics")
    runner._run_timeseries_integrity(run, _SeriesConn(rows), universe={"IN"})
    duplicates = [f for f in run.findings if f["rule_id"] == "TIMESERIES_DUPLICATE"]
    assert duplicates and all(f["violating_isins"] == ("IN",) for f in duplicates)


def test_a_combination_with_only_outside_funds_is_empty_not_clean():
    run = runner.AuditRun(domain="p2_metrics")
    runner._run_timeseries_integrity(run, _SeriesConn([("OUT", 0, "2020-01-31", "2020-03-31", 3, 3, 0, 0)]), universe=set())
    assert run.findings == [] and run.skips and all(s.check == "TIMESERIES_INTEGRITY" for s in run.skips)


# ---------------------------------------------------------------- D-04: two missing batch ids are not two different ones

def _betas(beta_batch, r2_batch):
    return pd.DataFrame({"isin": ["A", "A"], "horizon": ["since_inception"] * 2, "metric_version": ["v1"] * 2, "metric": ["beta_oil", "macro_r2"],
                         "batch_id": pd.Series([beta_batch, r2_batch], dtype=object)})


@pytest.mark.parametrize("beta_batch, r2_batch, flagged", [(None, None, False), ("b1", "b1", False), ("b1", "b2", True), ("b1", None, True), (None, "b2", True)])
def test_beta_orphan_compares_batch_ids_null_safely(beta_batch, r2_batch, flagged):
    run = runner.AuditRun(domain="p2_metrics")
    runner._run_beta_orphan_check(run, _betas(beta_batch, r2_batch))
    assert any(f["rule_id"] == "BETA_ORPHAN_BATCH" for f in run.findings) is flagged


# ---------------------------------------------------------------- E1: the floor in shadow

def _pairs(n_divergent, n_total=10):
    return pd.DataFrame({"isin": [f"LU{i:02d}" for i in range(n_total)], "scalar_value": [0.5] * n_total,
                         "ts_value": [0.9] * n_divergent + [0.5] * (n_total - n_divergent)})


@pytest.mark.parametrize("n_divergent, listed", [(0, False), (1, True), (7, True), (8, False)])
def test_every_divergence_below_the_floor_is_recorded_and_named(n_divergent, listed):
    run = runner.AuditRun(domain="p2_metrics")
    runner._record_scalar_floor(run, "sharpe", "rolling_1y", _pairs(n_divergent))
    assert [e["n_divergent"] for e in run.scalar_subfloor] == ([n_divergent] if listed else [])
    stats = {s[1]: s[2] for s in run.statistics if s[0] == APPLICABILITY_POPULATION}["SCALAR_EQUALS_TIMESERIES_sharpe_rolling_1y"]
    assert (stats["n_applicable"], stats["n_violating"]) == (10, n_divergent)
    finding = runner._scalar_vs_timeseries_finding("sharpe", "rolling_1y", _pairs(n_divergent))
    assert (finding is not None) is (n_divergent >= 8)                         # the blocking floor itself is unchanged


def _history(*runs):
    rows = [(run_id, None, "SCALAR_EQUALS_TIMESERIES_x_rolling_1y", 100, violating) for run_id, violating in runs]
    return pd.DataFrame(rows, columns=["run_id", "finished_at", "rule_id", "n_applicable", "n_violating"])


def test_the_clean_streak_counts_consecutive_runs_without_any_divergence():
    clean = [applicability_entry("SCALAR_EQUALS_TIMESERIES_x_rolling_1y", 100, 0)]
    dirty = [applicability_entry("SCALAR_EQUALS_TIMESERIES_x_rolling_1y", 100, 1)]
    assert runner._scalar_clean_streak(clean, _history(("p2", 0), ("p1", 0)), "me") == 3
    assert runner._scalar_clean_streak(clean, _history(("p2", 2), ("p1", 0)), "me") == 1
    assert runner._scalar_clean_streak(clean, _history(("me", 0), ("p1", 0)), "me") == 2      # a stored rerun is not its own history
    assert runner._scalar_clean_streak(clean, _history(), "me") == 1
    assert runner._scalar_clean_streak(dirty, _history(("p2", 0)), "me") == 0
    assert runner._scalar_clean_streak([], _history(("p2", 0)), "me") == 0                     # nothing evaluated is not a clean run


# ---------------------------------------------------------------- D-03: a tolerated read never rolls back the snapshot

class _Recorder:
    autocommit = False

    def __init__(self):
        self.sql = []

    def execute(self, sql, *_a):
        self.sql.append(sql)

    def rollback(self):
        raise AssertionError("a bare rollback would end the snapshot")


def test_a_failed_optional_read_returns_to_a_savepoint():
    conn = _Recorder()
    with pytest.raises(RuntimeError):
        with runner._optional_read(conn):
            raise RuntimeError("unreadable")
    assert [s.split()[0] for s in conn.sql] == ["SAVEPOINT", "ROLLBACK"] and "TO SAVEPOINT" in conn.sql[1]


# ---------------------------------------------------------------- D-06: one applicability entry per rule

def _applicability(run):
    return {s[1]: (s[2]["n_applicable"], s[2]["n_violating"]) for s in run.statistics if s[0] == APPLICABILITY_POPULATION}


def test_a_rule_evaluated_in_several_slices_keeps_one_entry():
    run = runner.AuditRun(domain="p2_metrics")
    run.record_applicability("R", 5, 1)
    run.record_applicability("S", 2, 0)
    run.record_applicability("R", 7, 0)
    assert _applicability(run) == {"R": (12, 1), "S": (2, 0)}
    assert sum(1 for s in run.statistics if s[1] == "R") == 1


def test_the_two_bound_layers_of_one_column_are_recorded_apart():
    run = runner.AuditRun(domain="cost_attributes")
    frame = pd.DataFrame({"ISIN": ["A", "B", "C"], "x": [1.0, 30.0, None]})
    runner._block7(run, "x", frame, "x", runner.BoundRule("x", 0, 25, "HARD_INVARIANT"))
    runner._block7(run, "x", frame, "x", runner.BoundRule("x", 0, 10, "PLAUSIBILITY"))
    assert _applicability(run) == {"BOUND_HARD_x": (2, 1), "BOUND_PLAUSIBILITY_x": (2, 1)}
    assert {f["rule_id"] for f in run.findings} == {"BOUND_x"}                    # the finding's id is unchanged


def test_a_blocking_rule_that_tested_nothing_is_named():
    run = runner.AuditRun(domain="p2_metrics")
    run.record_applicability("MAX_DD_RANGE", 0, 0)
    run.record_applicability("TIMESERIES_GAP", 0, 0)                              # not blocking
    run.record_applicability("BOUND_PLAUSIBILITY_vol_ann", 0, 0)
    assert runner._zero_applicable_hard_rules(run) == ["MAX_DD_RANGE"]


# ---------------------------------------------------------------- D-08: findings name their funds

def test_the_two_schedule_plausibility_findings_name_their_funds():
    master = pd.DataFrame({"ISIN": ["A", "B"], "ACI_RHP": [1.0, 1.0]})
    schedule = pd.DataFrame({"ISIN": ["A", "B"], "Horizon_Years": [5.0, 5.0], "Is_RHP": [1, 1], "Total_Costs_EUR": [100.0, 5.0],
                             "Total_Costs_Pct": [9.0, 0.05], "Annual_Impact_Pct": [1.0, 1.0]})
    run = runner.AuditRun(domain="cost_attributes")
    runner._run_cost_schedule_integrity(run, master, schedule)
    named = {f["rule_id"]: f["violating_isins"] for f in run.findings}
    assert named["SCHEDULE_EUR_PCT_COHERENCE"] == ("A",) and named["SCHEDULE_EUR_MISPARSE"] == ("B",)


# ---------------------------------------------------------------- D-10: every rule the runner writes is in the catalogue it prints

def test_every_literal_rule_id_of_the_runner_is_listed_by_list_catalog():
    import ast
    source = open(os.path.join(_ROOT, "scripts", "audit", "stat", "run_statistical_audit.py"), encoding="utf-8").read()
    written = {value.value for node in ast.walk(ast.parse(source)) if isinstance(node, ast.Dict)
               for key, value in zip(node.keys, node.values)
               if isinstance(key, ast.Constant) and key.value == "rule_id" and isinstance(value, ast.Constant)}
    listed = {rule["rule_id"] for rule in runner._PROCEDURAL_RULES}
    assert written - listed == set()


# ---------------------------------------------------------------- D-05: a group that vanished is flagged, a sample never is

def _deltas(*rows):
    return type("R", (), {"deltas": pd.DataFrame(list(rows), columns=["population", "group_key", "stat_name", "previous_value", "current_value", "pct_change"])})()


def test_the_groups_that_vanished_are_one_non_blocking_item():
    run = runner.AuditRun(domain="p2_metrics")
    runner._apply_coverage_cliff_findings(run, _deltas(("GLOBAL", "gone_b", "n_valid", 10.0, float("nan"), float("nan")),
                                                       ("GLOBAL", "gone_a", "n_valid", 5.0, float("nan"), float("nan")),
                                                       ("GLOBAL", "kept", "n_valid", 100.0, 100.0, 0.0)))
    assert run.dropped_groups == ["gone_a", "gone_b"]
    assert [(f["group_key"], f["severity"], f["distance"]) for f in run.findings] == [("DROPPED_GROUPS", "WARN", 2.0)]
    assert not runner._has_blocking_findings(run)


def test_a_sample_run_raises_no_coverage_cliff():
    run = runner.AuditRun(domain="p2_metrics")
    run.scope_isins = ("LU1",)
    runner._apply_coverage_cliff_findings(run, _deltas(("GLOBAL", "g", "n_valid", 100.0, 1.0, -0.99)))
    assert run.findings == [] and run.dropped_groups == []


# ---------------------------------------------------------------- REAL_EQUALS_NOMINAL_return_cum: it tested 0 rows on every run

from shared.statistical_audit.catalog_pairs import P2_PAIRS, _ipc_eligibility  # noqa: E402
from shared.statistical_audit.comparisons import compare_pairs  # noqa: E402
from shared.statistical_audit.timeseries import nav_with_ipc, scalar_window_cpi  # noqa: E402

_MONTHS = pd.date_range("2025-10-31", periods=8, freq="ME")                    # Oct 2025 .. May 2026
_IPC = pd.DataFrame({"date": _MONTHS, "ipc_index": [100.0, 100.3, 100.6, 99.6, 99.7, 100.75, 101.1, 101.3]})


def _ytd_nav(isin="A"):
    return pd.DataFrame({"isin": isin, "date": _MONTHS, "nav": [10.0, 10.1, 10.2, 10.3, 10.4, 10.5, 10.6, 10.7]})


def _long(rows):
    cols = ["isin", "metric", "horizon", "real_flag", "metric_version", "value", "source_rows"]
    return pd.DataFrame(rows, columns=cols)


def test_scalar_window_cpi_also_returns_the_cumulative_cpi_change():
    nav = _ytd_nav()
    out = scalar_window_cpi(pd.DataFrame([("A", "ytd", "v1", 6)], columns=["isin", "horizon", "metric_version", "n_obs"]), nav, _IPC)
    ipc = nav_with_ipc(nav, _IPC).set_index("pos")["ipc_index"]
    assert out.iloc[0]["window_cpi_cum"] == pytest.approx(ipc[7] / ipc[2] - 1)          # base Dec 31 (pos 2) .. last NAV (pos 7)


def test_window_table_locates_ytd_from_return_cum_and_keeps_return_ann_first_elsewhere():
    long_df = _long([
        ("A", "return_cum", "ytd", 0, "v1", 0.049, 6), ("A", "return_cum", "ytd", 1, "v1", 0.04, 6),
        ("A", "return_ann", "rolling_1y", 0, "v1", 0.05, 8), ("A", "return_cum", "rolling_1y", 0, "v1", 0.07, 3),
        ("A", "sharpe", "short_3m", 0, "v1", 0.1, 60),                                   # a daily horizon is never located
    ])
    table = runner._scalar_window_cpi_table(long_df, _ytd_nav(), _IPC).set_index("horizon")
    assert set(table.index) == {"ytd", "rolling_1y"}
    nav = _ytd_nav()
    expected = scalar_window_cpi(pd.DataFrame([("A", "rolling_1y", "v1", 8)], columns=["isin", "horizon", "metric_version", "n_obs"]), nav, _IPC)
    assert table.loc["rolling_1y", "window_cpi_ann"] == pytest.approx(expected.iloc[0]["window_cpi_ann"])   # n_obs 8 from return_ann, not 3
    assert pd.notna(table.loc["ytd", "window_cpi_cum"])


def test_eligibility_on_the_expected_deflation_gap_wins_and_needs_twice_the_tolerance():
    df = pd.DataFrame({"deflation_gap": [0.0015, 0.0025, float("nan")], "window_cpi_ann": [0.05, 0.05, 0.05]})
    assert _ipc_eligibility(df).tolist() == [False, True, False]


def test_gap_is_added_only_for_a_cumulative_metric():
    pivot = pd.DataFrame({"return_cum_nominal": [0.1], "return_cum_real": [0.08], "window_cpi_cum": [0.02]})
    assert runner._with_deflation_gap("return_cum", pivot)["deflation_gap"].iloc[0] == pytest.approx(1.1 * 0.02 / 1.02)
    other = pd.DataFrame({"return_ann_nominal": [0.1], "window_cpi_cum": [0.02]})
    assert "deflation_gap" not in runner._with_deflation_gap("return_ann", other).columns


def _cum_pivot(nominal, cpi_cum, deflated):
    real = [(1 + n) / (1 + c) - 1 if deflated else n for n, c in zip(nominal, cpi_cum)]
    return runner._with_deflation_gap("return_cum", pd.DataFrame(
        {"isin": [f"F{i}" for i in range(len(nominal))], "return_cum_nominal": nominal, "return_cum_real": real, "window_cpi_cum": cpi_cum}))


def test_a_correct_deflation_over_a_low_cpi_window_never_matches():
    rule = P2_PAIRS["REAL_EQUALS_NOMINAL"]
    nominal = [-0.3, -0.1, 0.0, 0.05, 0.2] * 4                                          # 20 funds, one shared early-year window
    for cpi in (0.0012, 0.0021, 0.004, 0.02):
        result = compare_pairs(_cum_pivot(nominal, [cpi] * 20, deflated=True), "return_cum_nominal", "return_cum_real", rule)
        assert result.n_matches == 0, cpi


def test_an_undeflated_return_cum_is_a_blocking_finding_once_eligible():
    rule = P2_PAIRS["REAL_EQUALS_NOMINAL"]
    result = compare_pairs(_cum_pivot([0.05] * 10, [0.02] * 10, deflated=False), "return_cum_nominal", "return_cum_real", rule)
    assert result.n_eligible == 10 and result.n_matches == 10 and result.triggered


# ---------------------------------------------------------------- FND-0473: one partition read per metric, split by window

def test_the_series_summary_is_read_once_per_metric_for_every_window():
    conn = _SeriesConn([("IN", 0, "2020-01-31", "2020-03-31", 3, 3, 0, 0)])
    run = runner.AuditRun(domain="p2_metrics")
    runner._run_timeseries_integrity(run, conn, universe={"IN"})
    assert [p[1] for p in conn.calls] == list(runner._SCALAR_TIMESERIES_METRICS)
    assert all(list(p[2]) == list(runner._SCALAR_TIMESERIES_WINDOWS) for p in conn.calls)
    assert not run.skips                                                    # every (metric, window) got its rows back


class _LatestConn:
    """The latest-point query: rows (isin, real_flag, ts_value, date, window_label) for the windows in params[1]."""

    def __init__(self, rows):
        self.rows, self.calls = rows, []

    def execute(self, _sql, params=(), *_a, **_k):
        self.calls.append(params)
        rows = [r for r in self.rows if r[4] in params[1]]
        return type("Cursor", (), {"description": [("isin",), ("real_flag",), ("ts_value",), ("date",), ("window_label",)],
                                   "fetchall": lambda self: list(rows)})()


def test_the_latest_points_are_read_once_and_split_by_window():
    rows = [("A", 0, 0.1, "2026-10-31", "rolling_1y"), ("A", 1, 0.08, "2026-10-31", "rolling_1y"), ("B", 0, 0.3, "2026-09-30", "rolling_3y")]
    conn = _LatestConn(rows)
    got = runner._fetch_latest_timeseries_by_window(conn, "vol_ann", ("rolling_1y", "rolling_2y", "rolling_3y"))
    assert len(conn.calls) == 1 and conn.calls[0][0] == "vol_ann" and conn.calls[0][2] == "vol_ann"
    assert list(got) == ["rolling_1y", "rolling_2y", "rolling_3y"]
    assert list(got["rolling_1y"].columns) == ["isin", "real_flag", "ts_value", "date"] and len(got["rolling_1y"]) == 2
    assert got["rolling_2y"].empty and list(got["rolling_2y"].columns) == ["isin", "real_flag", "ts_value", "date"]
    assert got["rolling_3y"]["isin"].tolist() == ["B"]
