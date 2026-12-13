# tests/test_p2_dq_gate_fnd0438.py
# -*- coding: utf-8 -*-
"""FND-0438 audit 1 (2026-12-13): the P2 metric registry, the gate rules a, b1, b2, b3, c1, c2, the version filter of the readers and the outlier test that withdraws the groups it cannot judge.

R-7: synthetic frames, no pipeline, no DB (the stored side: proyecto2/tests/writers/test_stale_sweep_fnd0438_pg.py, tests/test_p2_run_e2e_fnd0438_pg.py).
"""
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import numpy as np
import pandas as pd
import pytest

from shared import config as cfg
from shared import p2_dq_gate as g
from shared.data_suspect import find_suspects, score_panel, skipped_groups
from shared.metric_run_version import current_mask, is_current, load_run_tokens

V = "20261213"
DATES = pd.date_range("2019-12-31", "2026-11-30", freq="ME")          # 84 month-ends: 1y, 3y and 5y windows, not 10y; crisis_2022 only


def _frame(rows):
    """rows = (isin, metric, horizon, real_flag, value, source_rows[, version])."""
    return pd.DataFrame([(r[0], r[1], r[2], r[3], "v1", r[4], r[5], r[6] if len(r) > 6 else V) for r in rows], columns=list(g.FRAME_COLUMNS)).astype({"value": float})


def _codes(findings):
    return sorted((f.rule, f.severity, f.code) for f in findings)


# ------------------------------------------------------------------------------------------------ the registry
def test_the_registry_knows_every_bounded_metric_and_the_families_are_the_pipeline_families():
    assert {d.family for d in g.REGISTRY.values()} == {"risk", "macro", "momentum", "capture", "persistence", "fx", "regime", "rolling", "short"}
    bounded = {m for m, d in g.REGISTRY.items() if d.kind == g.KIND_FRACTION}
    assert {f"{b}_{s}" for b in g.ROLLING_BASES for s in ("pctile_self", "pctile_cat")} | {"short_liquidity_flag"} <= bounded
    assert all((g.REGISTRY[m].lo, g.REGISTRY[m].hi) == (0.0, 1.0) for m in bounded)
    assert (g.REGISTRY["srri_nav"].lo, g.REGISTRY["srri_nav"].hi) == (1.0, 7.0)                          # 0 is not a class


def test_the_registry_agrees_with_the_configuration():
    assert tuple(sorted(g.ROLLING_BASES)) == tuple(sorted(cfg.ROLLING_TIMESERIES_METRICS)) and g.REGISTRY["sharpe_slope"].min_rows == cfg.ROLLING_SLOPE_MIN_OBS


def test_family_and_category_signal_of_a_metric():
    assert g.family_of("beta_anything") == "macro" and g.family_of("return_ann_expansion") == "regime" and g.family_of("vol_ann_pctile_cat") == "rolling"
    assert g.family_of("sharpe|rolling_3y|0|v1") == "risk" and g.family_of("not_a_metric") is None
    assert g.is_category_signal("sharpe_zscore_cat") and not g.is_category_signal("sharpe_pctile_self")


def test_the_audit_reads_the_same_bounds():
    """The 11 ranks and fractions the audit had no explicit [0, 1] for."""
    from shared.statistical_audit.catalog_metric_bounds import get_metric_bound
    from shared.statistical_audit.catalog_metrics import get_metric_spec
    for m in [f"{b}_{s}" for b in g.ROLLING_BASES for s in ("pctile_self", "pctile_cat")] + ["short_liquidity_flag"]:
        b = get_metric_bound(m)
        assert b is not None, m
        assert get_metric_spec(m).metric == m
    assert get_metric_spec("vol_ann_expansion").metric == "vol_ann_expansion"                             # the regime rule still applies to a regime metric


# ------------------------------------------------------------------------------------------------ rule a
@pytest.mark.parametrize("metric,value,bad", [
    ("srri_nav", 0.0, True), ("srri_nav", 1.0, False), ("srri_nav", 7.0, False), ("srri_nav", 8.0, True),
    ("return_ann", -1.0, True), ("return_ann", -0.99, False), ("return_ann_expansion", -2.1, True), ("return_ann", 40.0, False),
    ("max_dd", 0.0, False), ("max_dd", 0.01, True), ("max_dd", -1.01, True),
    ("sharpe_pctile_self", 1.0, False), ("sharpe_pctile_self", 1.2, True), ("sharpe_pctile_cat", -0.1, True), ("short_liquidity_flag", 1.01, True),
    ("sharpe", -90.0, False), ("vol_ann", -0.01, True), ("beta_x", 1e6, False),
])
def test_rule_a_a_number_outside_its_domain_is_hard(metric, value, bad):
    assert _codes(g.check_domain(_frame([("A", metric, "since_inception", 0, value, 60)]))) == ([("a", "HARD", "OUT_OF_DOMAIN")] if bad else [])


def test_rule_a_null_is_never_out_of_domain_but_infinity_and_a_too_long_duration_are_findings():
    f = g.check_domain(_frame([("A", "srri_nav", "rolling_1y", 0, np.nan, 13), ("A", "sharpe", "rolling_1y", 0, np.inf, 13), ("A", "drawdown_duration", "rolling_1y", 0, 13, 13),
                               ("B", "drawdown_duration", "rolling_1y", 0, 12, 13)]))
    assert _codes(f) == [("a", "HARD", "LONGER_THAN_SAMPLE"), ("a", "HARD", "NOT_FINITE")] and all(x.n_rows == 1 for x in f)


def test_rule_a_an_unregistered_metric_is_a_warning():
    assert _codes(g.check_domain(_frame([("A", "brand_new", "since_inception", 0, 5, 60)]))) == [("a", "WARN", "UNREGISTERED_METRIC")]


# ------------------------------------------------------------------------------------------------ rules b1, b2
def _mass(metric, n, repeated, horizon="since_inception"):
    rng = np.random.default_rng(1)
    vals = np.r_[np.full(repeated, 0.5), rng.uniform(0.01, 0.49, n - repeated)]
    return _frame([(f"F{i}", metric, horizon, 0, v, 60) for i, v in enumerate(vals)])


@pytest.mark.parametrize("metric,repeated,expected", [
    ("sharpe", 9, []), ("sharpe", 10, [("b1", "WARN", "REPEATED_VALUE")]),                                # 10 % of a continuous group
    ("momentum_rank", 24, []), ("momentum_rank", 25, [("b2", "WARN", "REPEATED_VALUE")]),                 # 25 % of a rank group
    ("short_liquidity_flag", 90, []), ("n_obs_expansion", 90, []),                                        # allowlisted; counts are not judged
])
def test_rules_b1_and_b2_repeated_values(metric, repeated, expected):
    assert _codes(g.check_mass_points(_mass(metric, 100, repeated), 0.10, 0.25)) == expected


def test_the_allowlist_is_per_horizon_where_it_says_so_and_the_known_tie_defect_is_not_on_it():
    assert _codes(g.check_mass_points(_mass("pct_positive_months", 100, 40, "rolling_1y"), 0.10, 0.25)) == []
    assert _codes(g.check_mass_points(_mass("pct_positive_months", 100, 40, "rolling_10y"), 0.10, 0.25)) == [("b2", "WARN", "REPEATED_VALUE")]
    assert not any(k.startswith("max_dd_pctile_self") for k in g.MASS_ALLOWLIST) and all(g.MASS_ALLOWLIST.values())
    assert g.check_mass_points(_mass("sharpe", 20, 20), 0.10, 0.25) == []                                 # under MIN_GROUP rows a share says nothing


# ------------------------------------------------------------------------------------------------ rule b3 and the predicate that applies it
def test_rule_b3_mad_zero_and_a_domain_that_reaches_the_limit():
    assert g.outlier_test_defect("sharpe", 1.0, 0.0, 50) == g.REASON_MAD_ZERO
    assert g.outlier_test_defect("max_dd_pctile_self|rolling_10y|1|v1", 0.005, 0.005, 50) == g.REASON_DOMAIN          # 1.0 is an ordinary percentile and reads as 134 deviations
    assert g.outlier_test_defect("max_dd_pctile_self|rolling_3y|1|v1", 0.4, 0.2, 50) is None
    assert g.outlier_test_defect("vol_ann", 0.1, 0.0001, 50) is None                                                  # an open domain: an extreme z is what the test looks for
    assert g.domain_reach(0.008, 0.008, 0.0, 1.0) == pytest.approx(0.6745 * 124)


def _panel(metric, values):
    return pd.DataFrame([(f"F{i:03d}", "N", metric, float(v), 60) for i, v in enumerate(values)], columns=["isin", "nature", "metric", "value", "source_rows"])


def test_an_ordinary_percentile_is_not_a_suspect_and_a_genuine_outlier_still_is():
    rng = np.random.default_rng(5)
    pct = _panel("max_dd_pctile_self|rolling_10y|1|v1", np.r_[np.zeros(45), rng.uniform(0.004, 0.02, 53), 1.0, 0.9])
    vol = _panel("vol_ann|rolling_5y|0|v1", np.r_[rng.normal(0.12, 0.02, 99), 9.0])
    flat = _panel("regime_coverage_ratio|since_inception|0|v1", np.r_[np.full(98, 0.43), 0.14, 0.14])
    panel = pd.concat([pct, vol, flat], ignore_index=True)
    skipped = skipped_groups(panel)
    assert dict(zip(skipped["metric"], skipped["reason"])) == {"max_dd_pctile_self|rolling_10y|1|v1": g.REASON_DOMAIN, "regime_coverage_ratio|since_inception|0|v1": g.REASON_MAD_ZERO}
    scored = score_panel(panel)
    assert scored[scored["metric"].isin(skipped["metric"])]["z"].isna().all() and scored[scored["metric"].str.startswith("vol_ann")]["z"].notna().all()
    assert [s.representative for s in find_suspects(panel)] == ["F099"]                                                # only the corrupt volatility


def test_the_limit_of_the_run_decides_which_groups_are_valid():
    panel = _panel("sharpe_pctile_self|rolling_3y|0|v1", np.linspace(0, 1, 101))                                       # reach = 0.6745 * 0.5 / 0.25 = 1.35
    assert skipped_groups(panel, min_dev=50).empty and len(skipped_groups(panel, min_dev=1.0)) == 1


# ------------------------------------------------------------------------------------------------ rule c1
def _nav(isin="A", dates=DATES):
    return pd.DataFrame({"isin": isin, "date": dates})


def _presence(df, nav):
    return g.check_presence(df, nav, rolling_windows=cfg.ROLLING_WINDOWS, crisis_windows=cfg.CRISIS_WINDOWS, min_nav_rows=cfg.MIN_NAV_ROWS, min_coverage=cfg.P3_FUND_NAV_MIN_COVERAGE,
                            max_gap_run=cfg.P3_FUND_NAV_MAX_GAP_RUN_MONTHS, tolerance_days=cfg.ROLLING_WINDOW_COVERAGE_TOLERANCE_DAYS, closed_month=cfg.TRAILING_WINDOW_CLOSED_MONTH_ENABLED)


def _healthy(isin="A"):
    crisis = [(n, w) for n, w in cfg.CRISIS_WINDOWS.items() if ((DATES >= w[0]) & (DATES <= w[1])).sum() >= cfg.MIN_NAV_ROWS]
    hs = ["since_inception"] + [h for h in cfg.ROLLING_WINDOWS if h != "rolling_10y"] + [n for n, _ in crisis]
    return [r for h in hs for r in ((isin, "return_ann", h, 0, 0.05, 60), (isin, "vol_ann", h, 0, 0.08, 60), (isin, "srri_nav", h, 0, 4, 60))]


def test_rule_c1_a_store_that_matches_the_history_has_no_finding():
    assert _presence(_frame(_healthy()), _nav()) == []


def test_rule_c1_judges_the_windows_in_both_directions():
    extra = _healthy() + [("A", "return_ann", "rolling_10y", 0, 0.05, 60), ("A", "return_ann", "crisis_2008", 0, -0.3, 18)]
    assert _codes(_presence(_frame(extra), _nav())) == [("c1", "HARD", "CRISIS_ROW_WITHOUT_HISTORY"), ("c1", "HARD", "ROLLING_ROW_WITHOUT_HISTORY")]
    lost = [r for r in _healthy() if r[2] not in ("rolling_3y", "crisis_2022")]
    assert _codes(_presence(_frame(lost), _nav())) == [("c1", "HARD", "CRISIS_HISTORY_WITHOUT_ROW"), ("c1", "HARD", "ROLLING_HISTORY_WITHOUT_ROW")]


def _swap(rows, metric, horizon, value, n=60):
    return [(r[0], r[1], r[2], r[3], value, n) if (r[1], r[2]) == (metric, horizon) else r for r in rows]


def test_rule_c1_srri_exists_exactly_when_the_volatility_does():
    assert _codes(_presence(_frame(_swap(_healthy(), "srri_nav", "rolling_1y", np.nan, 13)), _nav())) == [("c1", "HARD", "VOLATILITY_WITHOUT_SRRI")]
    assert _presence(_frame(_swap(_healthy(), "srri_nav", "rolling_1y", np.nan, 12)), _nav()) == []       # 12 NAV: no class is right
    assert _codes(_presence(_frame(_swap(_healthy(), "srri_nav", "rolling_1y", 4, 12)), _nav())) == [("c1", "HARD", "SRRI_WITHOUT_VOLATILITY")]
    assert _codes(_presence(_frame(_swap(_healthy(), "vol_ann", "rolling_3y", np.nan)), _nav())) == [("c1", "HARD", "SRRI_WITHOUT_VOLATILITY")]
    corrupt = _swap(_swap(_healthy(), "vol_ann", "rolling_3y", 6.0), "srri_nav", "rolling_3y", np.nan)
    assert _presence(_frame(corrupt), _nav()) == []                                                       # a corrupt volatility has no class


def test_rule_c1_unexpected_null_and_a_number_below_its_minimum_sample():
    assert _codes(_presence(_frame(_healthy() + [("A", "momentum_rank", "since_inception", 0, np.nan, 60)]), _nav())) == [("c1", "HARD", "UNEXPECTED_NULL")]
    assert _presence(_frame(_healthy() + [("A", "sharpe", "since_inception", 0, np.nan, 60)]), _nav()) == []             # the volatility floor: an explained NULL
    assert _codes(_presence(_frame(_healthy() + [("A", "sharpe_slope", "rolling_3y", 0, 0.1, 5)]), _nav())) == [("c1", "HARD", "VALUE_BELOW_MINIMUM_SAMPLE")]


# ------------------------------------------------------------------------------------------------ rule c2 and the readers' version filter
@pytest.mark.parametrize("version,token,current", [
    ("20261213", "20261213", True), ("20261214", "20261213", True), ("20261212", "20261213", False), ("20261213.20261019", "20261213.20261019", True),
    ("20261213", "20261213.20261019", False), ("PRE_V26_UNKNOWN", "20261213", False), (None, "20261213", False), (float("nan"), "20261213", False), ("20200101", None, True),
])
def test_is_current(version, token, current):
    assert is_current(version, token) is current


def test_the_mask_judges_each_fund_and_family_on_its_own_last_evaluation():
    df = _frame([("A", "sharpe", "since_inception", 0, 1, 60, V), ("A", "fx_volatility_ann", "since_inception", 0, 1, 60, "20261001"), ("FROZEN", "sharpe", "since_inception", 0, 1, 60, "20261001"),
                 ("NOSTATE", "sharpe", "since_inception", 0, 1, 60, "20250101"), ("A", "unknown_metric", "since_inception", 0, 1, 60, "20250101")])
    tokens = {("A", "risk"): V, ("A", "fx"): V, ("FROZEN", "risk"): "20261001"}
    assert current_mask(df, tokens).tolist() == [True, False, True, True, True]                            # frozen funds keep their own version; without a token nothing is judged
    assert current_mask(df, {}).all() and current_mask(df.iloc[:0], tokens).empty
    f = g.check_lineage(df, tokens)
    assert _codes(f) == [("c2", "HARD", "NOT_THE_EVALUATED_VERSION")] and f[0].n_rows == 1


def test_no_tokens_are_read_while_family_versioning_is_off(monkeypatch):
    monkeypatch.setattr(cfg, "FAMILY_VERSIONING_ENABLED", False)
    assert load_run_tokens(None) == {}                                                                     # the connection is not even used


# ------------------------------------------------------------------------------------------------ the whole gate
def test_evaluate_reports_every_rule_and_the_verdict():
    ok = g.evaluate(_frame(_healthy()), _nav(), {("A", "risk"): V})
    assert ok.verdict == "PASS" and all(ok.rule_status(r) == "PASS" for r in g.RULES) and ok.checked["rows"] == len(_healthy())
    bad = g.evaluate(_frame(_swap(_healthy(), "srri_nav", "since_inception", 0)), _nav(), {("A", "risk"): "20270101"})
    assert bad.verdict == "FAIL" and bad.rule_status("a") == "FAIL" and bad.rule_status("c2") == "FAIL" and bad.rule_status("b1") == "PASS"
    lines = g.report_lines(bad, "SHADOW")
    assert "mode=SHADOW verdict=FAIL" in lines[0] and all(any(f"rule {r}:" in x for x in lines) for r in g.RULES)
    assert g.evaluate(_frame([]), _nav(), {}).verdict == "PASS"


def test_the_gate_ships_in_shadow_and_refuses_a_mode_it_does_not_know():
    assert cfg.P2_DQ_GATE_MODE == "SHADOW" and cfg.P2_DQ_MASS_CONTINUOUS == 0.10 and cfg.P2_DQ_MASS_FRACTION == 0.25
    assert g.run_gate(None, "OFF") is None
    with pytest.raises(ValueError):
        g.run_gate(None, "ON")
