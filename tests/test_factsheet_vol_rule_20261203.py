"""
tests/test_factsheet_vol_rule_20261203.py -- FACTSHEET_VOL_AGREES (FND-0476, owner order 2026-12-03): P2's 3-year volatility against the one DB's
factsheet prints, in the post-P2 statistical audit. A review item (PLAUSIBILITY -> MAJOR, never blocks); EUR classes only, rolling_3y / nominal /
v1 rows only; flagged only when more than FACTSHEET_VOL_GAP_PP and a factor FACTSHEET_VOL_RATIO_MAX apart. R-7: no database.
"""
from __future__ import annotations

import importlib.util
import math
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from shared.statistical_audit import completeness, criticality                           # noqa: E402
from shared.statistical_audit.catalog_invariants import P2_INVARIANTS                     # noqa: E402
from shared.statistical_audit.invariants import check_invariant                           # noqa: E402

RULE = next(r for r in P2_INVARIANTS if r.rule_id == "FACTSHEET_VOL_AGREES")


def _runner():
    spec = importlib.util.spec_from_file_location("rsa_factsheet_vol", ROOT / "scripts" / "audit" / "stat" / "run_statistical_audit.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["rsa_factsheet_vol"] = mod
    spec.loader.exec_module(mod)
    return mod


class _Conn:
    def __init__(self, present):
        self.present = present

    def execute(self, sql, params=None):
        return type("R", (), {"fetchone": lambda _s: (self.present,)})()


def test_the_rule_is_a_review_item_that_never_blocks():
    rating = criticality.classify(criticality.DOMAIN_P2, RULE.bound_type, "BLOCK5", RULE.rule_id)
    assert RULE.bound_type == "PLAUSIBILITY" and rating.level == criticality.MAJOR and not rating.blocks
    assert completeness.CHECKS["FACTSHEET_VOLATILITY"] is False         # an absent source never makes a run INCOMPLETE


def test_only_a_gross_disagreement_violates():
    df = pd.DataFrame({"isin": list("ABCDEF"),
                       "vol_ann": [0.1317, 0.068, 0.2000, 0.0141, 0.0350, 0.10],
                       "factsheet_volatility": [13.53, 0.15, 9.13, 4.54, 1.40, float("nan")]})
    res = check_invariant(df, RULE)
    # A within 2 pp; B 6.65 pp but would be a currency effect (the runner never sets B for a non-EUR class: here it is a factor 45 -> flagged);
    # C 9.13 vs 20.0 (factor 2.2, 10.9 pp); D 4.54 vs 1.41 (factor 3.2, 3.1 pp); E 1.40 vs 3.50 (factor 2.5, 2.1 pp); F undecidable
    assert res.n_applicable == 5 and sorted(res.violations["isin"]) == ["B", "C", "D", "E"]
    ok = pd.DataFrame({"isin": ["G", "H"], "vol_ann": [0.0010, 0.30], "factsheet_volatility": [0.25, 33.0]})
    assert check_invariant(ok, RULE).n_violations == 0                  # G a factor 2.5 but 0.15 pp; H 3 pp but a factor 1.1


def test_the_runner_sets_the_column_on_rolling_3y_nominal_v1_rows_only(monkeypatch):
    R = _runner()
    monkeypatch.setattr(R, "_df", lambda conn, q, params=(): pd.DataFrame({"isin": ["A", "B"], "factsheet_volatility": [13.53, 9.13]}))
    wide = pd.DataFrame({"isin": ["A", "A", "A", "B", "C"], "horizon": ["rolling_3y", "rolling_3y", "rolling_5y", "rolling_3y", "rolling_3y"],
                         "real_flag": [0, 1, 0, 0, 0], "metric_version": ["v1"] * 5, "vol_ann": [0.13, 0.13, 0.12, 0.20, 0.10]})
    run = R.AuditRun(domain="p2_metrics")
    got = R._with_factsheet_volatility(run, _Conn(True), wide)
    assert [None if math.isnan(v) else v for v in got["factsheet_volatility"]] == [13.53, None, None, 9.13, None]
    assert "factsheet_volatility" not in wide.columns                    # the caller's frame is not modified


def test_an_absent_table_is_a_not_applicable_skip_and_the_rule_still_runs():
    R = _runner()
    wide = pd.DataFrame({"isin": ["A"], "horizon": ["rolling_3y"], "real_flag": [0], "metric_version": ["v1"], "vol_ann": [0.13]})
    run = R.AuditRun(domain="p2_metrics")
    got = R._with_factsheet_volatility(run, _Conn(False), wide)
    assert got["factsheet_volatility"].isna().all() and check_invariant(got, RULE).n_applicable == 0
    assert [(s.check, s.kind) for s in run.skips] == [("FACTSHEET_VOLATILITY", completeness.KIND_NOT_APPLICABLE)]
