# proyecto2/src/utils/family_versions.py
# -*- coding: utf-8 -*-
"""
Per-metric-family calculation versions and the per-fund "which families must run" decision (FND-0236).

Problem (2026-10-05 cycle): CALC_VERSION is global, so a macro-only change (bundle FND-0196/0226/0200/0202)
recomputed all nine families of every fund -- 16,158 s -- when the macro pass alone takes about 517 s.

Model
-----
* CALC_VERSION stays the GLOBAL epoch: bump it only for a change that affects every family.
* FAMILY_CALC_OVERRIDES[family] is the per-family epoch: bump only that family's entry when only that family's
  logic changed. A family's *token* is CALC_VERSION, plus "." + its override when it has one, so
  - a global bump changes every token (everything recomputes, as today), and
  - an override bump changes one token (one family recomputes).
  A family without an override has token == CALC_VERSION, i.e. the value already stored in algorithm_version.
* A family's input hash = data fingerprint (NAV + IPC, utils.fingerprint.data_fingerprint) + metric version +
  the family's token + the P2 bundle flags that belong to that family (FLAG_FAMILIES). Flipping a bundle flag
  therefore stales one family, not all of them.
* decide_fund() turns stored vs current family hashes into the set of families to run for one fund.

Dormant: nothing here is read by the pipeline until shared.config.FAMILY_VERSIONING_ENABLED is switched on
(wired in run_pipeline). Pure module: no pipeline, DB or core.io imports (R-7).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Iterable, Mapping

# The nine families selectable with --metrics (single definition; run_pipeline imports it).
ALL_FAMILIES: tuple = (
    "risk", "macro", "momentum", "capture", "persistence", "fx", "regime", "rolling", "short",
)

# Per-family epoch overrides: a family without an entry follows CALC_VERSION.
# macro 20261017 (FND-0256 / FND-0293): the euro-area, Japan and China inflation series were repaired at the source (ECB ICP discontinued, OECD MEI
# feed stopped, China loaded as a monthly rate). The OLS cadence gate (run_pipeline._ols_is_fresh) skips a fund whose betas are from this quarter
# under the same macro token and whose NAV grew < 3 rows, so without this entry NO fund would refit tonight and beta_ipc_eu / _jp / _cn would keep
# the old series until the next quarter. Only the macro family recomputes (a macro-only pass, ~9 min, not the 5 h full run).
# macro 20261018 (FND-0293 legs 3-5): China / Japan M2 now real (m2_global_yoy rebuilt without CALC_EST) and the China policy rate is the BIS
# 1-year LPR (d_rate_cn had ~no variance for a decade). Same mechanism: tonight's 20261017 would otherwise count as fresh for this quarter.
# risk / macro / persistence / rolling 20261019 (FND-0300): NAV_MONTH_END_ALIGN_ENABLED on -- monthly NAV on month-end labels (the macro OLS keeps the
# ~30% of months it dropped, persistence windows by calendar month, rolling cut-offs stamp-invariant). The flag alone already stales those four
# families (family_flags is in the hash); the epoch makes the recomputed rows recognisable in algorithm_version and makes the macro OLS refit (its
# cadence gate keys on the token). momentum 20261019 (FND-0302): momentum_1y / _3y in consistent units + deterministic peer mean.
# macro 20261206 (FND-0481): ENERGY_SCENARIO_SHOCK 0.25 -> 25.0 (oil_yoy is in percent), so energy_sensitivity_pct is rewritten; the betas
# themselves refit to the same values. Macro-only pass, same mechanism as 20261017.
FAMILY_CALC_OVERRIDES: dict = {"macro": "20261206", "risk": "20261019", "persistence": "20261019", "rolling": "20261019",
                               "momentum": "20261019"}

# shared.config.P2_BUNDLE_FLAGS -> the family (or tuple of families) each flag changes. A test asserts every bundle flag is
# mapped here, so a new flag cannot silently fall back to "recompute everything" or "recompute nothing".
FLAG_FAMILIES: dict = {
    "MACRO_VIF_ITERATIVE_ENABLED": "macro",
    "MACRO_FACTOR_CLEAN_ENABLED": "macro",
    "PERSISTENCE_FIRST_LAST_NAV_ENABLED": "persistence",
    "CAPTURE_MONTH_END_ENABLED": "capture",
    # FND-0240: returns.annualized_return feeds the risk family (return_ann, sharpe, sortino), rolling_stats the rolling one.
    "ANNUALIZATION_INTERVAL_ENABLED": ("risk", "rolling"),
    # FND-0253: annualise by DATES: returns.* (risk), rolling_stats (rolling), regime_returns (regime), persistence (persistence).
    "ANNUALIZATION_BY_DATES_ENABLED": ("risk", "rolling", "regime", "persistence"),
    # FND-0241: deflate_nav feeds risk (risk_metrics + consistency), rolling (rolling_stats) and short (daily, never aligned -> not listed).
    "DEFLATION_MONTH_ALIGN_ENABLED": ("risk", "rolling"),
    # FND-0242: sortino_ratio feeds the risk family, rolling_stats._roll_sortino the rolling one (regime path untouched).
    "SORTINO_MIN_DOWNSIDE_COUNT_ENABLED": ("risk", "rolling"),
    # FND-0235: currency_factor.compute_currency_factor is the fx family (fx_contribution_ann / _pct / fx_volatility_ann).
    "FX_CONTRIBUTION_EUR_VIEW_ENABLED": "fx",
    # FND-0243: the EUR view changes the NAV every family reads (own NAV and peer NAVs), so it stales them all.
    "EUR_NAV_CONVERSION_ENABLED": ALL_FAMILIES,
    # FND-0300: month-end labels of load_nav move the macro join, the rolling / horizon cut-offs (rolling, risk at rolling horizons) and the
    # persistence windows; capture, regime and fx already snap to month-end, momentum and short do not read the stamp.
    "NAV_MONTH_END_ALIGN_ENABLED": ("risk", "macro", "persistence", "rolling"),
    # FND-0427: window_coverage_ok gates the risk family's rolling horizons, the rolling timeseries and the momentum windows.
    "ROLLING_WINDOW_COVERAGE_ENABLED": ("risk", "rolling", "momentum"),
    # FND-0443: the pruner also clears the windows the coverage rule rejects entirely. Switching it ON recomputes the rolling family, which removes the leftovers.
    "ROLLING_UNCOVERED_PRUNE_ENABLED": "rolling",
    # FND-0426: the ytd horizon (metric return_cum) is written by the risk family.
    "YTD_METRIC_ENABLED": "risk",
    # FND-0492 A1: the trailing_12m_closed horizon (metric return_cum) is written by the risk family, like ytd.
    "CLOSED_MONTH_12M_ENABLED": "risk",
    # FND-0438 2b: returns.trailing_window feeds the risk family's rolling horizons (and the T3 closed horizons), the rolling timeseries and the momentum windows.
    "TRAILING_WINDOW_CLOSED_MONTH_ENABLED": ("risk", "rolling", "momentum"),
    # FND-0489 D1: the Sharpe / Sortino rate of the risk family's horizons (_process_horizon) and of the rolling timeseries (compute_rolling_rows).
    "SHARPE_RF_PERIOD_MEAN_ENABLED": ("risk", "rolling"),
    # FND-0325: P1 attributes the fx family reads (currency_factor: Asset_Currency picks the EUR-view currency, Hedging_Policy the hedge); no other family reads them.
    "ASSET_CURRENCY_CLASS_TAIL_ENABLED": "fx",
    "ASSET_CURRENCY_FACTSHEET_ENABLED": "fx",
    "HEDGING_CLASS_TOKEN_ENABLED": "fx",
    "ASSET_CURRENCY_FACTSHEET_COHERENCE_ENABLED": "fx",     # FND-0325 fixes (a), (b) of 2026-12-15 (OFF: no hash changes)
    "ASSET_CURRENCY_FACTSHEET_NULL_POLICY_ENABLED": "fx",
    # FND-0498: weekend repeats dropped from the daily NAV, which only the short family reads (load_nav_daily).
    "NAV_DAILY_WEEKEND_REPEAT_DROP_ENABLED": "short",
}


# Families whose values are measured against the fund's PEER GROUP (same Fund_Nature): momentum rank, capture benchmark, persistence
# peers. Their hash carries the fund's nature (FND-0292), so a reclassified fund recomputes them even though its NAV did not change.
# A test asserts this equals the registry families flagged requires_fund_nature in run_pipeline.
PEER_GROUP_FAMILIES: tuple = ("momentum", "capture", "persistence")


def flag_families(flag: str) -> tuple:
    """The families `flag` changes, always as a tuple (a flag may map to one family or several)."""
    value = FLAG_FAMILIES.get(flag, ())
    return (value,) if isinstance(value, str) else tuple(value)


def family_token(family: str, calc_version: str, overrides: Mapping | None = None) -> str:
    """The version string stored in algorithm_version / last_ols_calc_version for `family`."""
    _check_family(family)
    ov = (FAMILY_CALC_OVERRIDES if overrides is None else overrides).get(family)
    return f"{calc_version}.{ov}" if ov else calc_version


def family_flags(family: str, flags_on: Iterable[str]) -> str:
    """'+'-joined, sorted names of the enabled bundle flags that belong to `family` ('' when none)."""
    _check_family(family)
    return "+".join(sorted(f for f in flags_on if family in flag_families(f)))


def family_hash(data_fp: str, metric_version: str, family: str, calc_version: str,
                flags_on: Iterable[str] = (), overrides: Mapping | None = None, peer_key: str | None = None) -> str:
    """SHA-1 over data + metric version + family token + the family's own enabled flags, and for a PEER_GROUP_FAMILIES
    family the fund's peer key (its Fund_Nature). Without a peer key (None / '') the string is the pre-FND-0292 one."""
    raw = (f"{data_fp}||{metric_version}||{family_token(family, calc_version, overrides)}"
           f"||{family}||{family_flags(family, flags_on)}")
    if peer_key and family in PEER_GROUP_FAMILIES:
        raw += f"||peer={peer_key}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def current_family_hashes(data_fp: str, metric_version: str, calc_version: str,
                          flags_on: Iterable[str] = (), overrides: Mapping | None = None,
                          peer_key: str | None = None) -> dict:
    """{family: hash} for all nine families, for one fund's current data state (and peer key, see family_hash)."""
    flags_on = tuple(flags_on)
    return {f: family_hash(data_fp, metric_version, f, calc_version, flags_on, overrides, peer_key) for f in ALL_FAMILIES}


def composite_hash(family_hashes: Mapping) -> str:
    """One stable hash over every family's hash. Stamped in fund_metric_state.input_hash while family versioning is
    on, so readers of that column (recompute_gate, audit tooling) still see a value that changes iff anything did."""
    raw = "||".join(f"{f}={family_hashes[f]}" for f in sorted(family_hashes))
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class FundDecision:
    """What to do for one fund. `run` = families to compute; `stamp` = families whose state row is written after
    a successful per-fund transaction; `cache_hit` = nothing to compute; `seed` = lazily adopted from the legacy
    global hash (no recompute)."""
    run: frozenset
    stamp: frozenset
    cache_hit: bool
    seed: bool
    reason: str


def decide_fund(wanted: Iterable[str], stored: Mapping, current: Mapping, *, force: bool = False,
                legacy_stored: str | None = None, legacy_current: str | None = None) -> FundDecision:
    """Which families to run for one fund.

    wanted         families requested (--metrics filter; all nine when unscoped)
    stored         {family: hash} read from the per-family state table ({} when the fund has no rows)
    current        {family: hash} from current_family_hashes()
    force          --force / force_recalc: run every wanted family regardless of state
    legacy_stored  fund_metric_state.input_hash as stored before family versioning
    legacy_current the same hash computed the pre-versioning way (global CALC_VERSION + all enabled flags)

    Lazy seeding: a fund with NO family rows whose legacy hash still matches was fully up to date under the old
    scheme, so every family is adopted as current without recomputing -- the first run after enabling the switch
    costs nothing. Any other fund without rows computes the wanted families.
    """
    wanted = frozenset(wanted)
    unknown = wanted - set(ALL_FAMILIES)
    if unknown:
        raise ValueError(f"unknown metric families: {sorted(unknown)}")
    all_f = frozenset(ALL_FAMILIES)
    if force:
        return FundDecision(wanted, wanted, False, False, "force")
    if not stored:
        if legacy_stored is not None and legacy_stored == legacy_current:
            return FundDecision(frozenset(), all_f, True, True, "seeded from legacy hash")
        return FundDecision(wanted, wanted, False, False, "no family state")
    stale = frozenset(f for f in wanted if stored.get(f) != current[f])
    if not stale:
        return FundDecision(frozenset(), frozenset(), True, False, "all wanted families current")
    return FundDecision(stale, stale, False, False, "stale: " + ",".join(sorted(stale)))


def families_to_stamp(decision: FundDecision, stored: Mapping, current: Mapping, rows_written: int) -> frozenset:
    """Families to record once the fund's transaction has succeeded.

    A fund that wrote rows is stamped for every family the decision evaluated (the pre-versioning rule: "wrote something =
    up to date"). An ESTABLISHED fund (every family outside this run's set already current) is stamped even when the run
    wrote nothing: a family it never qualifies for (macro on a history too short for the OLS) writes no rows by design,
    and without a stamp it would be re-evaluated -- and the run counted as "processed" -- on every future run. A new fund
    that wrote nothing is not stamped, as before.
    """
    if rows_written > 0:
        return decision.stamp
    established = bool(stored) and all(stored.get(f) == current[f] for f in ALL_FAMILIES if f not in decision.run)
    return decision.stamp if established else frozenset()


def _check_family(family: str) -> None:
    if family not in ALL_FAMILIES:
        raise ValueError(f"unknown metric family: {family!r}")
