# shared/p2_dq_gate.py
# -*- coding: utf-8 -*-
"""The declarative registry of the P2 metrics and the deterministic data-quality gate built on it (FND-0438 audit 1, 2026-12-13).

REGISTRY (single source, P#11): for every metric P2 writes to fund_metrics, its family (the --metrics key of run_pipeline that owns it), its kind, its mathematical domain, the minimum sample behind a
number and what a NULL means. Four readers, so they cannot disagree: this gate, the outlier test (`shared/data_suspect.py`, rule b3), the statistical audit (`statistical_audit/catalog_metrics.py` and
`catalog_metric_bounds.py`) and the row-lineage filter (`shared/metric_run_version.py`, which needs the family of a metric).

RULES of the gate (severity HARD = fails the run once P2_DQ_GATE_MODE is ENFORCE; WARN = reported only):
  a   HARD  a number outside its domain, a non-finite number, a duration longer than its sample. A metric name that is not in the registry is a WARN: register it here.
  b1  WARN  one value on >= P2_DQ_MASS_CONTINUOUS of a continuous metric group (a default written in place of NULL shows here first).
  b2  WARN  one value on >= P2_DQ_MASS_FRACTION of a rank / fraction group, except the groups of MASS_ALLOWLIST (each with its reason).
  b3  WARN  the group's robust outlier test is not valid: MAD = 0 (z undefined), or a value INSIDE the domain can reach the limit (z cannot separate a fault from a normal value). `data_suspect` withdraws
            exactly these groups from its predicate.
  c1  HARD  history and presence disagree, both ways: a rolling or crisis window with a row and no history behind it, or with the history and no row; srri_nav against vol_ann; a number on less than its
            minimum sample; a NULL on a metric that never writes one.
  c2  HARD  a row of an evaluated fund and family that does not carry the version that family was last evaluated on (a leftover the run should have deleted).

0 is never "not computable" in this table: the only NULL-like value is NULL (P#10). Pure except `run_gate` / `load_*`; no pipeline import (R-7).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from typing import Iterable, Mapping, Optional

import numpy as np
import pandas as pd

from shared import config as _cfg
from shared.regime_taxonomy import REGIME_SUFFIX

MAD_SCALE = 0.6745            # modified z = 0.6745 * (x - median) / MAD, as data_suspect and the audit's OUTLIER_MAD_Z

KIND_CONTINUOUS = "continuous"
KIND_FRACTION = "fraction"    # a rank, a percentile or a share: every value of [0, 1] is ordinary
KIND_COUNT = "count"
KIND_ORDINAL = "ordinal"

NULL_NOT_COMPUTABLE = "not computable on this sample"
NULL_RATIO_FLOOR = "the denominator (volatility or downside deviation) is below its floor"
NULL_NEVER_RECOVERED = "the fund never recovered its previous peak: a censored value, not a missing one"
NULL_BETA_BREAKER = "attempted, and withdrawn by the beta circuit breaker"
NULL_NEVER = "never NULL: no row is written instead"


@dataclass(frozen=True)
class MetricDef:
    """One metric. `lo` / `hi` = the mathematical domain (None = open); `lo_open` = `lo` itself is impossible; `min_rows` = the smallest source_rows behind a NUMBER;
    `below_rows` = the value must also be smaller than its source_rows (a duration cannot outlast its sample)."""
    metric: str
    family: str
    kind: str
    lo: Optional[float] = None
    hi: Optional[float] = None
    lo_open: bool = False
    min_rows: int = 1
    null_means: str = NULL_NEVER
    below_rows: bool = False

    @property
    def bounded(self) -> bool:
        return self.lo is not None and self.hi is not None


_N = int(_cfg.MIN_NAV_ROWS)
_SRRI_N = 13                  # srri.compute_srri: 13 NAV -> 12 monthly returns
_FXC = float(_cfg.FX_CONTRIBUTION_PCT_CLAMP)


def _d(metric, family, kind, lo=None, hi=None, **kw) -> MetricDef:
    return MetricDef(metric, family, kind, lo, hi, **kw)


_DEFS = (
    # ---- risk (since_inception, crisis_*, rolling_Ny; return_cum at ytd / trailing_Nm_closed)
    _d("return_ann", "risk", KIND_CONTINUOUS, -1.0, None, lo_open=True, min_rows=_N, null_means=NULL_NOT_COMPUTABLE),
    _d("return_cum", "risk", KIND_CONTINUOUS, -1.0, None, lo_open=True, min_rows=2),
    _d("vol_ann", "risk", KIND_CONTINUOUS, 0.0, None, min_rows=_N, null_means=NULL_NOT_COMPUTABLE),
    _d("sharpe", "risk", KIND_CONTINUOUS, min_rows=_N, null_means=NULL_RATIO_FLOOR),
    _d("sortino", "risk", KIND_CONTINUOUS, min_rows=_N, null_means=NULL_RATIO_FLOOR),
    _d("ret_vol_simple", "risk", KIND_CONTINUOUS, min_rows=_N, null_means=NULL_RATIO_FLOOR),
    _d("max_dd", "risk", KIND_CONTINUOUS, -1.0, 0.0, min_rows=_N, null_means=NULL_NOT_COMPUTABLE),
    _d("drawdown_duration", "risk", KIND_COUNT, 0.0, None, min_rows=_N, null_means=NULL_NOT_COMPUTABLE, below_rows=True),
    _d("time_to_recovery", "risk", KIND_COUNT, 0.0, None, min_rows=_N, null_means=NULL_NEVER_RECOVERED, below_rows=True),
    _d("srri_nav", "risk", KIND_ORDINAL, 1.0, 7.0, min_rows=_SRRI_N, null_means=NULL_NOT_COMPUTABLE),
    _d("srri_volatility", "risk", KIND_CONTINUOUS, 0.0, None, min_rows=_SRRI_N, null_means=NULL_NOT_COMPUTABLE),
    _d("pct_positive_months", "risk", KIND_FRACTION, 0.0, 1.0, min_rows=_N),
    _d("pct_negative_months", "risk", KIND_FRACTION, 0.0, 1.0, min_rows=_N),
    _d("pct_severe_loss_months", "risk", KIND_FRACTION, 0.0, 1.0, min_rows=_N),
    _d("worst_month", "risk", KIND_CONTINUOUS, -1.0, None, lo_open=True, min_rows=_N, null_means=NULL_NOT_COMPUTABLE),
    _d("nav_data_freshness_delta", "risk", KIND_COUNT, 0.0, None),
    # ---- macro
    _d("macro_r2", "macro", KIND_FRACTION, 0.0, 1.0, min_rows=_N),
    _d("macro_alpha", "macro", KIND_CONTINUOUS, min_rows=_N),
    _d("macro_n_obs", "macro", KIND_COUNT, 0.0, None, min_rows=_N),
    _d("energy_sensitivity_pct", "macro", KIND_CONTINUOUS, min_rows=_N),
    _d("hy_spread_sensitivity_pct", "macro", KIND_CONTINUOUS, min_rows=_N),
    # ---- peer group
    _d("momentum_1y", "momentum", KIND_CONTINUOUS, min_rows=_N),
    _d("momentum_3y", "momentum", KIND_CONTINUOUS, min_rows=_N),
    _d("momentum_rank", "momentum", KIND_FRACTION, 0.0, 1.0, min_rows=_N),
    _d("upside_capture", "capture", KIND_CONTINUOUS, -5.0, 5.0, min_rows=_N),          # the writer clamps at +-5
    _d("downside_capture", "capture", KIND_CONTINUOUS, -5.0, 5.0, min_rows=_N),
    _d("capture_ratio", "capture", KIND_CONTINUOUS, -5.0, 5.0, min_rows=_N),
    _d("alpha_persistence", "persistence", KIND_FRACTION, 0.0, 1.0, min_rows=_N),
    _d("alpha_persistence_n", "persistence", KIND_COUNT, 0.0, None, min_rows=_N),
    # ---- currency
    _d("fx_contribution_ann", "fx", KIND_CONTINUOUS, -1.0, None, lo_open=True, min_rows=_N),
    _d("fx_contribution_pct", "fx", KIND_CONTINUOUS, -_FXC, _FXC, min_rows=_N),
    _d("fx_volatility_ann", "fx", KIND_CONTINUOUS, 0.0, None, min_rows=_N),
    # ---- regime (the per-regime statistics are generated below from the taxonomy)
    _d("regime_coverage_ratio", "regime", KIND_FRACTION, 0.0, 1.0, min_rows=_N),
    _d("crisis_stress_score_mdd", "regime", KIND_CONTINUOUS, -1.0, 0.0, min_rows=_N),
    _d("crisis_stress_score_ttr", "regime", KIND_COUNT, 0.0, None, min_rows=_N, null_means=NULL_NEVER_RECOVERED, below_rows=True),
    # ---- short horizons (daily NAV, metric_version d1)
    _d("short_return_cum", "short", KIND_CONTINUOUS, -1.0, None, lo_open=True, null_means=NULL_NOT_COMPUTABLE),
    _d("short_return_cum_real", "short", KIND_CONTINUOUS, -1.0, None, lo_open=True, null_means=NULL_NOT_COMPUTABLE),
    _d("short_max_drawdown", "short", KIND_CONTINUOUS, -1.0, 0.0, null_means=NULL_NOT_COMPUTABLE),
    _d("short_vol_ann", "short", KIND_CONTINUOUS, 0.0, None, null_means=NULL_NOT_COMPUTABLE),
    _d("short_vol_adj", "short", KIND_CONTINUOUS, 0.0, None, null_means=NULL_NOT_COMPUTABLE),
    _d("short_liquidity_flag", "short", KIND_FRACTION, 0.0, 1.0, null_means=NULL_NOT_COMPUTABLE),
)

ROLLING_BASES = ("vol_ann", "max_dd", "return_ann", "sharpe", "sortino")         # shared.config.ROLLING_TIMESERIES_METRICS (a test keeps them equal)
CATEGORY_SUFFIXES = ("_pctile_cat", "_zscore_cat")                                # cross-sectional: written after the per-fund loop


def _build_registry() -> dict:
    reg = {d.metric: d for d in _DEFS}
    for base in ROLLING_BASES:
        reg[f"{base}_pctile_self"] = _d(f"{base}_pctile_self", "rolling", KIND_FRACTION, 0.0, 1.0, min_rows=12)
        reg[f"{base}_pctile_cat"] = _d(f"{base}_pctile_cat", "rolling", KIND_FRACTION, 0.0, 1.0)
        reg[f"{base}_zscore_cat"] = _d(f"{base}_zscore_cat", "rolling", KIND_CONTINUOUS)
    for base in ("sharpe", "return_ann"):
        reg[f"{base}_slope"] = _d(f"{base}_slope", "rolling", KIND_CONTINUOUS, min_rows=int(_cfg.ROLLING_SLOPE_MIN_OBS))
    for suffix in REGIME_SUFFIX.values():
        reg[f"n_obs_{suffix}"] = _d(f"n_obs_{suffix}", "regime", KIND_COUNT, 0.0, None, min_rows=_N)
        for base in ROLLING_BASES:                                                # the same five statistics, conditioned on the regime
            reg[f"{base}_{suffix}"] = replace(reg[base], metric=f"{base}_{suffix}", family="regime")
    return reg


REGISTRY: dict = _build_registry()
_BETA = _d("beta_*", "macro", KIND_CONTINUOUS, min_rows=_N, null_means=NULL_BETA_BREAKER)

# Rank / fraction groups where one repeated value is the normal state of the metric, with the reason. Key = metric, or "metric|horizon". Nothing else belongs here: a mass that comes from how P2
# computes the number (max_dd_pctile_self at 10 years: ties with the fund's own minimum) must keep warning until the computation changes.
MASS_ALLOWLIST: dict = {
    "short_liquidity_flag": "0 = the daily NAV moved every day: the normal state of a liquid fund",
    "pct_severe_loss_months": "0 = no month lost more than the threshold: the normal state of a low-risk fund",
    "regime_coverage_ratio": "a share of 7 regimes: at most 8 distinct values",
    "alpha_persistence": "a share of a handful of 36-month windows: few distinct values by construction",
    **{f"{m}|{h}": f"a share of {n} monthly returns: at most {n + 1} distinct values"
       for m in ("pct_positive_months", "pct_negative_months") for h, n in (("rolling_1y", 12), ("crisis_2022", 11), ("crisis_2008", 17))},
}

SEV_HARD, SEV_WARN = "HARD", "WARN"
MODES = ("OFF", "SHADOW", "ENFORCE")
MIN_GROUP = 30                # a repeated-value share on fewer rows says nothing
FRAME_COLUMNS = ("isin", "metric", "horizon", "real_flag", "metric_version", "value", "source_rows", "algorithm_version")
_GROUP = ["metric", "horizon", "real_flag", "metric_version"]


def metric_def(metric: str) -> Optional[MetricDef]:
    """The registry entry of a metric name, or of a four-part key 'metric|horizon|real_flag|version'; None when it is not registered. Pure."""
    name = str(metric).split("|", 1)[0]
    if name in REGISTRY:
        return REGISTRY[name]
    return replace(_BETA, metric=name) if name.startswith("beta_") else None


def family_of(metric: str) -> Optional[str]:
    """The P2 family that writes a metric; None when the metric is not registered (nothing may be deleted or judged stale on a guess). Pure."""
    d = metric_def(metric)
    return d.family if d else None


def is_category_signal(metric: str) -> bool:
    return str(metric).endswith(CATEGORY_SUFFIXES)


# ---- rule b3: is the robust outlier test of a group valid? -------------------------------------------------------------------------------------------------------------------

REASON_MAD_ZERO, REASON_DOMAIN = "MAD_ZERO", "DOMAIN_REACHES_LIMIT"


def domain_reach(median: float, mad: float, lo: float, hi: float) -> float:
    """The largest |modified z| a value inside [lo, hi] can have. Pure."""
    return MAD_SCALE * max(median - lo, hi - median) / mad


def outlier_test_defect(metric: str, median: float, mad: float, limit: float) -> Optional[str]:
    """Why a robust z of this group says nothing about a fault: REASON_MAD_ZERO, or REASON_DOMAIN when the metric has a closed domain and a value inside it can reach `limit`. None = the test is valid.
    An open domain is never a reason by itself: there an extreme z is exactly what the test looks for. Pure."""
    if not mad > 0:
        return REASON_MAD_ZERO
    d = metric_def(metric)
    if d is not None and d.bounded and domain_reach(median, mad, d.lo, d.hi) >= limit:
        return REASON_DOMAIN
    return None


def invalid_outlier_groups(df: pd.DataFrame, limit: float, group: str = "metric", value: str = "value", min_n: int = 5) -> pd.DataFrame:
    """The groups of `df` whose outlier test is not valid: columns group, reason, n, median, mad, reach. Groups below `min_n` finite values are not judged (the test does not run on them). Pure."""
    v = df[[group, value]]
    v = v[np.isfinite(v[value].astype(float))]
    g = v.groupby(group)[value]
    med, n = g.median(), g.count()
    mad = (v[value] - v[group].map(med)).abs().groupby(v[group]).median()
    out = []
    for key in med.index[n >= min_n]:
        reason = outlier_test_defect(key, med[key], mad[key], limit)
        if reason:
            d = metric_def(key)
            reach = domain_reach(med[key], mad[key], d.lo, d.hi) if reason == REASON_DOMAIN else float("nan")
            out.append((key, reason, int(n[key]), float(med[key]), float(mad[key]), reach))
    return pd.DataFrame(out, columns=[group, "reason", "n", "median", "mad", "reach"])


# ---- the gate --------------------------------------------------------------------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Finding:
    rule: str
    severity: str
    code: str
    n_rows: int
    n_funds: int
    detail: str


@dataclass
class GateResult:
    findings: list = field(default_factory=list)
    checked: dict = field(default_factory=dict)          # what each rule looked at, so "no finding" and "nothing checked" are not the same line

    @property
    def verdict(self) -> str:
        sev = {f.severity for f in self.findings}
        return "FAIL" if SEV_HARD in sev else ("WARN" if sev else "PASS")

    def rule_status(self, rule: str) -> str:
        sev = {f.severity for f in self.findings if f.rule == rule}
        return "FAIL" if SEV_HARD in sev else ("WARN" if sev else "PASS")


RULES = ("a", "b1", "b2", "b3", "c1", "c2")


def _sample(keys: Iterable, n: int = 5) -> str:
    u = sorted({str(k) for k in keys})
    return ", ".join(u[:n]) + (f", +{len(u) - n} more" if len(u) > n else "")


def _finding(rule, severity, code, rows: pd.DataFrame, extra: str = "") -> Finding:
    where = _sample(rows["metric"] + "|" + rows["horizon"])
    return Finding(rule, severity, code, len(rows), int(rows["isin"].nunique()), f"{where}; funds {_sample(rows['isin'])}" + (f"; {extra}" if extra else ""))


def check_domain(df: pd.DataFrame) -> list:
    """Rule a."""
    out = []
    defs = {m: metric_def(m) for m in df["metric"].unique()}
    unknown = df[df["metric"].map(lambda m: defs[m] is None)]
    if len(unknown):
        out.append(_finding("a", SEV_WARN, "UNREGISTERED_METRIC", unknown, "register it in shared/p2_dq_gate.REGISTRY"))
    v = df[df["value"].notna()]
    inf = v[~np.isfinite(v["value"].astype(float))]
    if len(inf):
        out.append(_finding("a", SEV_HARD, "NOT_FINITE", inf))
    for metric, rows in v.groupby("metric", sort=True):
        d = defs[metric]
        if d is None:
            continue
        bad = pd.Series(False, index=rows.index)
        if d.lo is not None:
            bad |= (rows["value"] <= d.lo) if d.lo_open else (rows["value"] < d.lo)
        if d.hi is not None:
            bad |= rows["value"] > d.hi
        bad &= np.isfinite(rows["value"].astype(float))
        if bad.any():
            b = rows[bad]
            out.append(_finding("a", SEV_HARD, "OUT_OF_DOMAIN", b, f"domain {'(' if d.lo_open else '['}{d.lo}, {d.hi}], stored {b['value'].min():g} .. {b['value'].max():g}"))
        if d.below_rows:
            long = rows[rows["source_rows"].notna() & (rows["value"] > rows["source_rows"].astype(float) - 1)]
            if len(long):
                out.append(_finding("a", SEV_HARD, "LONGER_THAN_SAMPLE", long))
    return out


def check_mass_points(df: pd.DataFrame, continuous_share: float, fraction_share: float) -> list:
    """Rules b1 and b2."""
    out = []
    v = df[df["value"].notna()]
    for (metric, horizon, rf, mv), rows in v.groupby(_GROUP, sort=True):
        d = metric_def(metric)
        if d is None or d.kind not in (KIND_CONTINUOUS, KIND_FRACTION) or len(rows) < MIN_GROUP:
            continue
        counts = rows["value"].value_counts()
        share = counts.iloc[0] / len(rows)
        is_fraction = d.kind == KIND_FRACTION
        if share < (fraction_share if is_fraction else continuous_share):
            continue
        if is_fraction and (metric in MASS_ALLOWLIST or f"{metric}|{horizon}" in MASS_ALLOWLIST):
            continue
        hit = rows[rows["value"] == counts.index[0]]
        out.append(Finding("b2" if is_fraction else "b1", SEV_WARN, "REPEATED_VALUE", len(hit), int(hit["isin"].nunique()),
                           f"{metric}|{horizon}|{rf}|{mv}: {counts.index[0]:g} on {share:.1%} of {len(rows)} rows"))
    return out


def check_outlier_validity(df: pd.DataFrame, limit: float) -> list:
    """Rule b3."""
    keyed = pd.DataFrame({"metric": df["metric"] + "|" + df["horizon"] + "|" + df["real_flag"].astype(str) + "|" + df["metric_version"], "value": df["value"]})
    bad = invalid_outlier_groups(keyed[keyed["value"].notna()], limit)
    return [Finding("b3", SEV_WARN, r.reason, int(r.n), 0, f"{r.metric}: median {r.median:.4g}, MAD {r.mad:.4g}" + (f", an in-domain value reaches |z| {r.reach:.0f} (limit {limit:g})"
                    if r.reason == REASON_DOMAIN else "") + "; withdrawn from the outlier test") for r in bad.itertuples()]


def check_presence(df: pd.DataFrame, nav_dates: pd.DataFrame, *, rolling_windows: Mapping, crisis_windows: Mapping, min_nav_rows: int, min_coverage: float, max_gap_run: int,
                   tolerance_days: int, closed_month: bool) -> list:
    """Rule c1. Presence is judged on the nominal return_ann row, which P2 writes for every window it computes (NULL included)."""
    from shared.statistical_audit.window_coverage import rolling_coverage_violations   # lazy: the audit catalogues read this module's registry
    out = []
    funds = sorted(df["isin"].unique())
    base = df[(df["metric"] == "return_ann") & (df["real_flag"] == 0) & (df["metric_version"] == _cfg.METRIC_VERSION)]
    have = set(zip(base["isin"], base["horizon"]))
    nav = nav_dates.assign(date=pd.to_datetime(nav_dates["date"]))

    def report(code, pairs):
        if pairs:
            out.append(Finding("c1", SEV_HARD, code, len(pairs), len({i for i, _ in pairs}), _sample(f"{i}|{h}" for i, h in pairs)))

    pairs = pd.DataFrame([(i, h) for i in funds for h in rolling_windows], columns=["isin", "horizon"])
    refused = rolling_coverage_violations(nav[nav["isin"].isin(funds)], pairs, dict(rolling_windows), tolerance_days, min_coverage, max_gap_run, closed_month)
    refused = set(zip(refused["isin"], refused["horizon"]))
    allp = set(pairs.itertuples(index=False, name=None))
    report("ROLLING_ROW_WITHOUT_HISTORY", sorted(refused & have))
    report("ROLLING_HISTORY_WITHOUT_ROW", sorted((allp - refused) - have))

    for name, (start, end) in crisis_windows.items():
        inside = nav[(nav["date"] >= pd.Timestamp(start)) & (nav["date"] <= pd.Timestamp(end))].groupby("isin").size()
        enough = set(inside.index[inside >= min_nav_rows]) & set(funds)
        present = {i for i, h in have if h == name}
        report("CRISIS_ROW_WITHOUT_HISTORY", sorted((i, name) for i in present - enough))
        report("CRISIS_HISTORY_WITHOUT_ROW", sorted((i, name) for i in enough - present))

    # srri_nav is the bucket of vol_ann: a number exists exactly when the volatility does, on at least 13 NAV
    s = df[df["metric"] == "srri_nav"][["isin", "horizon", "value", "source_rows"]]
    w = df[(df["metric"] == "vol_ann") & (df["real_flag"] == 0)][["isin", "horizon", "value"]].rename(columns={"value": "vol"})
    m = s.merge(w, on=["isin", "horizon"], how="left").assign(metric="srri_nav")
    ok = m["vol"].notna() & (m["vol"] <= SRRI_VOL_CAP) & ~(m["source_rows"].astype(float) < _SRRI_N)          # an unknown sample size is not a small one
    for code, rows in (("SRRI_WITHOUT_VOLATILITY", m[m["value"].notna() & ~ok]), ("VOLATILITY_WITHOUT_SRRI", m[m["value"].isna() & ok])):
        if len(rows):
            out.append(_finding("c1", SEV_HARD, code, rows))

    never = df[df["value"].isna() & df["metric"].map({m_: bool(metric_def(m_)) and metric_def(m_).null_means == NULL_NEVER for m_ in df["metric"].unique()})]
    if len(never):
        out.append(_finding("c1", SEV_HARD, "UNEXPECTED_NULL", never, "the registry says this metric writes no row instead of a NULL"))

    mins = df["metric"].map({m_: (metric_def(m_).min_rows if metric_def(m_) else 1) for m_ in df["metric"].unique()})
    thin = df[df["value"].notna() & df["source_rows"].notna() & (df["source_rows"].astype(float) < mins) & (df["metric"] != "srri_nav")]
    if len(thin):
        out.append(_finding("c1", SEV_HARD, "VALUE_BELOW_MINIMUM_SAMPLE", thin))
    return out


SRRI_VOL_CAP = 5.0            # srri.compute_srri _VOL_SANITY_CAP: above it the series is corrupt and has no class (a test keeps them equal)


def check_lineage(df: pd.DataFrame, tokens: Mapping) -> list:
    """Rule c2."""
    from shared.metric_run_version import current_mask
    stale = df[~current_mask(df, tokens)]
    return [_finding("c2", SEV_HARD, "NOT_THE_EVALUATED_VERSION", stale, f"versions {_sample(stale['algorithm_version'])}")] if len(stale) else []


def evaluate(df: pd.DataFrame, nav_dates: pd.DataFrame, tokens: Mapping) -> GateResult:
    """All the rules on one frame (FRAME_COLUMNS). Pure but for the thresholds, which are read from shared.config."""
    df = df.reset_index(drop=True)
    res = GateResult(checked={"rows": len(df), "funds": int(df["isin"].nunique()), "groups": int(df.groupby(_GROUP).ngroups), "nav_funds": int(nav_dates["isin"].nunique()), "run_versions": len(tokens)})
    if df.empty:
        return res
    res.findings += check_domain(df)
    res.findings += check_mass_points(df, _cfg.P2_DQ_MASS_CONTINUOUS, _cfg.P2_DQ_MASS_FRACTION)
    res.findings += check_outlier_validity(df, _cfg.DATA_SUSPECT_MIN_DEV)
    res.findings += check_presence(df, nav_dates, rolling_windows=_cfg.ROLLING_WINDOWS, crisis_windows=_cfg.CRISIS_WINDOWS, min_nav_rows=_cfg.MIN_NAV_ROWS, min_coverage=_cfg.P3_FUND_NAV_MIN_COVERAGE,
                                   max_gap_run=_cfg.P3_FUND_NAV_MAX_GAP_RUN_MONTHS, tolerance_days=_cfg.ROLLING_WINDOW_COVERAGE_TOLERANCE_DAYS, closed_month=_cfg.TRAILING_WINDOW_CLOSED_MONTH_ENABLED)
    res.findings += check_lineage(df, tokens)
    return res


def load_frame(conn: "psycopg.Connection") -> pd.DataFrame:
    """The stored metrics of the funds in the universe (FRAME_COLUMNS). Read-only."""
    rows = conn.execute(
        "SELECT m.isin, m.metric, m.horizon, m.real_flag, m.metric_version, m.value, m.source_rows, m.algorithm_version "
        "FROM fund_metrics m JOIN fund_master f ON f.isin = m.isin WHERE f.in_current_universe = 1").fetchall()
    return pd.DataFrame([tuple(r) for r in rows], columns=list(FRAME_COLUMNS))


def load_nav_dates(conn: "psycopg.Connection") -> pd.DataFrame:
    rows = conn.execute("SELECT n.isin, n.date FROM fund_nav_monthly n JOIN fund_master f ON f.isin = n.isin WHERE f.in_current_universe = 1 AND n.nav IS NOT NULL").fetchall()
    return pd.DataFrame([tuple(r) for r in rows], columns=["isin", "date"])


def report_lines(res: GateResult, mode: str) -> list:
    """The whole result as log lines: the verdict, one line per rule, one per finding. Pure."""
    c = res.checked
    lines = [f"[P2-DQ-GATE] mode={mode} verdict={res.verdict} rows={c.get('rows')} funds={c.get('funds')} groups={c.get('groups')} run_versions={c.get('run_versions')}"]
    for rule in RULES:
        fs = [f for f in res.findings if f.rule == rule]
        lines.append(f"[P2-DQ-GATE] rule {rule}: {res.rule_status(rule)} ({len(fs)} finding(s), {sum(f.n_rows for f in fs)} row(s))")
        lines += [f"[P2-DQ-GATE]   {rule} {f.severity} {f.code}: {f.n_rows} row(s), {f.n_funds} fund(s): {f.detail}" for f in fs]
    return lines


def run_gate(conn: "psycopg.Connection", mode: str) -> Optional[GateResult]:
    """Load, evaluate and return the result; None when the mode is OFF. Read-only: the caller logs it and decides what a FAIL means in its mode."""
    mode = str(mode).upper()
    if mode not in MODES:
        raise ValueError(f"P2_DQ_GATE_MODE must be one of {MODES}, not {mode!r}")
    if mode == "OFF":
        return None
    from shared.metric_run_version import load_run_tokens
    return evaluate(load_frame(conn), load_nav_dates(conn), load_run_tokens(conn))


def main(argv=None) -> int:
    """Read-only run of the gate on the live store: `python -m shared.p2_dq_gate`. RC 1 when the verdict is FAIL."""
    from shared.db import get_connection
    conn = get_connection()
    conn.read_only = True
    res = run_gate(conn, "SHADOW")
    print("\n".join(report_lines(res, "SHADOW")))
    return 1 if res.verdict == "FAIL" else 0


if __name__ == "__main__":
    raise SystemExit(main())
