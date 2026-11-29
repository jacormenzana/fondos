# proyecto1/tests/test_statistical_audit_reconcile.py
# -*- coding: utf-8 -*-
"""shared/statistical_audit/reconcile.py (function #12): the audit's per-fund findings the production alert engine also raised are ANNOTATED,
never removed (FND-0467 D-02, owner decision E2). R-7: no pipeline.py, no core.io."""

import datetime as dt
import importlib.util
import os
import sys

import pandas as pd
import pytest

_ROOT_DIR = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
if _ROOT_DIR not in sys.path:
    sys.path.insert(0, _ROOT_DIR)

from shared.statistical_audit.reconcile import annotate_with_alerts, isin_metric_window_key  # noqa: E402

_spec = importlib.util.spec_from_file_location("run_statistical_audit_reconcile", os.path.join(_ROOT_DIR, "scripts", "audit", "stat", "run_statistical_audit.py"))
runner = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = runner
_spec.loader.exec_module(runner)


def _finding(isin="ES0001", group_key="vol_ann|rolling_1y|0|v1"):
    return {"block": "BLOCK4", "rule_id": "OUTLIER_IQR", "severity": "WARN", "group_key": group_key, "isin": isin, "evidence": "x"}


@pytest.mark.parametrize("group_key, key", [
    ("vol_ann|rolling_1y|0|v1", ("ES0001", "vol_ann", "rolling_1y")),
    ("vol_ann|rolling_1y|0", ("ES0001", "vol_ann", "rolling_1y")),                     # the timeseries population
    ("vol_ann|since_inception|0|v1", ("ES0001", "vol_ann", "since_inception")),
    ("vol_ann|rolling_1y|1|v1", None),                                                  # the real series: the engine never evaluates it
    ("DOMINANT_VALUE_CONCENTRATION", None), (None, None),
])
def test_the_key_is_fund_metric_window_of_the_nominal_series(group_key, key):
    assert isin_metric_window_key(_finding(group_key=group_key)) == key


def test_a_group_level_finding_has_no_key():
    assert isin_metric_window_key(_finding(isin=None)) is None


def test_a_matching_finding_is_marked_and_kept():
    findings = [_finding()]
    out, n = annotate_with_alerts(findings, {("ES0001", "vol_ann", "rolling_1y"): "WARN"})
    assert n == 1 and out[0]["evidence"] == "x [also_alerted:WARN]"
    assert {k: v for k, v in out[0].items() if k != "evidence"} == {k: v for k, v in findings[0].items() if k != "evidence"}
    assert findings[0]["evidence"] == "x"                                              # the input is not mutated


@pytest.mark.parametrize("alert_key", [("ES0002", "vol_ann", "rolling_1y"), ("ES0001", "max_dd", "rolling_1y"), ("ES0001", "vol_ann", "rolling_3y")])
def test_another_fund_metric_or_window_does_not_match(alert_key):
    findings = [_finding()]
    assert annotate_with_alerts(findings, {alert_key: "ALARM"}) == (findings, 0)


def test_only_current_warn_and_alarm_rows_corroborate():
    today, before = dt.date(2026, 11, 28), dt.date(2026, 11, 1)
    rows = [("A", "vol_ann", "rolling_1y", "OK", today, today), ("B", "vol_ann", "rolling_1y", "WARN", today, today),
            ("C", "vol_ann", "rolling_1y", "ALARM", before, today), ("D", "roll_max_dd", "rolling_1y", "ALARM", today, None)]
    frame = pd.DataFrame(rows, columns=["isin", "metric", "alert_window", "level", "detected_at", "calculation_date"])
    current, counts = runner._current_alerts(frame)
    assert current == {("B", "vol_ann", "rolling_1y"): "WARN"}
    assert counts == {"alerts_total": 4, "alerts_ok_ignored": 1, "alerts_stale_discarded": 2, "findings_also_alerted": 0}
