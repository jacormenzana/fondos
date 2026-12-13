#!/usr/bin/env python
"""Runner for the statistical distribution audit (doc/reglas/
AUDITORIA_ESTADISTICA.md). Computes Blocks 1-7 for one domain
(costs = fund_master/fund_cost_schedule, p2 = fund_metrics) against the live
database, using only the generic functions in shared/statistical_audit/ and
the declarative catalogs — no metric or column name is decided in this file
beyond what the catalogs already say.

Deliberately NOT dependency-free, unlike scripts/gov/repo/sync_agents_md.py:
this tool needs pandas and a PostgreSQL connection and is meant to run
under the `des` Conda env like every other P1/P2 tool. It mirrors
sync_agents_md.py only in report-vs-check CLI shape and exit codes.

Fixed 2026-09-13 (AUDITORIA_ESTADISTICA.md §2.6, closing the item-4 scope
gaps from the prior version of this file):
  - VOL_ANN_EQUALS_SRRI_VOL removed from the P2 pairs catalog: investigated
    the live 100%-match finding and confirmed vol_ann(since_inception,
    nominal) and srri_volatility are mathematically identical by
    construction (same `std(ddof=1)*sqrt(12)` formula over the same NAV
    series) — not a binding defect, and the pair could never have detected
    one as specified.
  - REAL_EQUALS_NOMINAL and SCALAR_EQUALS_TIMESERIES are now wired.
    REAL_EQUALS_NOMINAL uses a single coarse ES-CPI YoY scalar as its IPC
    eligibility gate (not a per-fund/per-horizon calculation).
    SCALAR_EQUALS_TIMESERIES runs 25 separate per-(metric,window) queries
    against fund_metric_timeseries (each a clean prefix match on
    idx_fmts_isin_metric_window_real_date/idx_fmts_mwr_isin_date, ~3s each,
    ~70-90s total) rather than one combined query, which was measured at
    120s for the same total row count.
  - return_ann_nominal/return_ann_real (pivoted from real_flag) are
    derived and merged into the Block 5 invariant frame, activating
    DEFLATION_ORDER; the Sortino/Sharpe checks use columns derived from the stored pair
    (ratio_bounds.add_downside_deviation_columns, FND-0234 -- the old excess_return
    column assumed a risk-free rate P2 does not use). N_OBS_NONNEG was
    corrected to the 7 real per-regime `n_obs_{regime}` columns (the
    original bare `n_obs` never existed).

P1.1 (2026-09-15): `periodic_return_variance` (FROZEN_NAV_ZERO_VOL) is now
wired — derived directly from fund_nav_monthly (per-ISIN sample variance,
ddof=1, of monthly simple returns; see _periodic_return_variance()) rather
than from vol_ann, which would make the invariant circular and vacuously
true. Merged on isin only (broadcasts across all of that isin's
horizon/metric_version rows — the variance is a property of the NAV series,
not of any one horizon). Guarded so a run with no vol_ann column degrades to
the previous skip instead of erroring.
  - PEER segmentation (Blocks 1/4) is now wired for the 5 curated metrics
    at since_inception/nominal, segmented by Fund_Nature (min 5 peers) —
    the same scope the production category-snapshot alert engine targets,
    not all 486 groups x ~7 natures.
  - Two cost Block-5 invariants (ANNUAL_LE_ACCUMULATED,
    ANNUAL_EQUALS_TOTAL_AT_1Y) had their tolerance widened from 0.0001 to
    0.06 percentage points, grounded in the KID's own 1-decimal RIY
    publication rounding — this eliminated ~1,780 of ~2,042 false-positive
    violations while correctly preserving the genuine ~264-fund defect
    (Total_Costs_Pct/EUR duplicated identically across a fund's different
    Horizon_Years rows).

Tolerance audit + cost-schedule duplication detector (2026-09-13,
AUDITORIA_ESTADISTICA.md §2.8): OC_NOT_CONTAMINATED and SHARPE_EQUALS_SORTINO
were swept and confirmed to already be at the correct value (renamed to
FLOAT_IDENTITY_TOLERANCE, unchanged numerically); REAL_EQUALS_NOMINAL's
tolerance was tied to the same IPC_ELIGIBILITY_FLOOR constant that already
gated its eligibility (0.0001 -> 0.001); SCALAR_EQUALS_TIMESERIES was
audited and found NOT to fit any single-constant fix (per-metric divergence
never converges to a shared absolute floor) — left unresolved and flagged,
not silently widened. All tolerances now live in
shared/statistical_audit/tolerances.py as named, sweep-justified constants.
Added TOTAL_COSTS_PCT/EUR_CONSTANT_ACROSS_HORIZONS (new function #17,
check_group_constancy) to detect the cross-horizon duplication defect
itself, wired into run_cost_audit via _run_group_checks — detection only,
no repair.

Remaining scope limits (reported in the run's own output, never silently
skipped):
  - Block 6 (fund_metric_timeseries temporal integrity): gap #11 wired
    2026-09-15 -- see _run_timeseries_integrity(). Implemented as an
    aggregate MIN/MAX/COUNT query per (metric, window), NOT via
    shared.statistical_audit.timeseries.check_timeseries_integrity(), whose
    row-level DataFrame approach measured >10 minutes on this 32M-row table
    (vs. ~25s aggregated). Duplicate-key detection is a paranoia check (the
    PK should make it structurally impossible); gap detection is per-series
    (each fund's own [min,max] history), not a universe-wide calendar, so
    short/new funds are never penalized.
  - SCALAR_EQUALS_TIMESERIES: the tolerance was resolved at the cause on 2026-10-16
    (tolerances.SCALAR_TIMESERIES_TOLERANCE). The finding needs 8 divergent funds; smaller
    divergences are printed and recorded, and the floor moves to 1 after 3 clean FULL runs
    (FND-0467 E1).
  - Block 4's reconciliation against fund_metric_alerts (function #12,
    annotate_with_alerts; FND-0467: annotates, never suppresses) is wired in, gated on a freshness
    check (_alerts_are_stale) comparing the latest fund_metric_alerts.detected_at
    against the latest fund_metrics.calculation_date for the population --
    reconciliation is skipped, not silently run against stale data, when the
    alert engine hasn't run since the last P2 recompute.

D1 (FND-0134, 2026-09-28, Wave 4 boundary declaration): this module produces
the raw findings/statistics data both skills' §5 Output Format is built from --
it does NOT itself produce that section's narrative synthesis (corrections-
applied summary, residual inventory, ranked action items). That synthesis is
the calling skill session's responsibility, working from this module's
--persist'd audit_statistic/audit_finding rows or its --mode report stdout.
Deliberate, not a gap: the module stays read-only/detection-only (P#2, R-2).

Usage:
    python -X utf8 scripts/audit/stat/run_statistical_audit.py --domain costs
    python -X utf8 scripts/audit/stat/run_statistical_audit.py --domain p2 --mode check
    python -X utf8 scripts/audit/stat/run_statistical_audit.py --domain costs --persist
    python -X utf8 scripts/audit/stat/run_statistical_audit.py --domain costs --compare-to audit_20260912T223518Z

Exit codes: 0 ok; 1 --mode check found a defect (gating.is_blocking); 2 INCOMPLETE -- a required check could not run
(shared/statistical_audit/completeness.py), only while shared.config.AUDIT_COMPLETENESS_CONTRACT_ENABLED is on (FND-0261).
--persist writes the run's rows and its control.audit_run header in one transaction.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Sequence

_ROOT = Path(__file__).resolve().parents[3]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import pandas as pd

from shared.cost_rounding import aci_components_band, aci_rounding_explained   # FND-0034 (2026-11-08): one definition with P1
from shared.config import (
    AUDIT_APPLICABILITY_DROP_MODE, AUDIT_CANARIES_ENABLED, AUDIT_COMPLETENESS_CONTRACT_ENABLED, AUDIT_RESIDUAL_EXPIRY_WARN_DAYS, CRISIS_WINDOWS, MIN_NAV_ROWS, P3_FUND_NAV_MAX_AGE_DAYS,
    P3_MIN_UNIFORM_METRICS_SHARE, REPORT_ONLY_HORIZONS, ROLLING_WINDOWS,
)
from shared.db import fail_soft_block, get_connection
from shared.eur_nav import apply_eur_view_frame   # FND-0243: audit the NAV P2 computed on
from shared.nav_month_end import align_nav_long   # FND-0300: ... on the dates P2 computed on
from shared.statistical_audit.applicability import (   # D1 (FND-0392); the drop rule: FND-0393
    APPLICABILITY_DROP_PCT, APPLICABILITY_DROP_RUNS, APPLICABILITY_POPULATION, applicability_drop_finding, applicability_drops, applicability_entry,
    current_applicability, load_applicability_history,
)
from shared.statistical_audit.catalog_cost_columns import COST_COLUMNS
from shared.statistical_audit.catalog_version import compute_catalog_version
from shared.statistical_audit.catalog_group_checks import COST_GROUP_CHECKS
from shared.statistical_audit.catalog_invariants import COST_INVARIANTS, P2_INVARIANTS
from shared.statistical_audit.catalog_metric_bounds import METRIC_BOUNDS, get_metric_bound
from shared.statistical_audit.catalog_retired import RETIRED_RULES
from shared.statistical_audit.catalog_metrics import get_metric_spec
from shared.metric_run_version import current_mask, load_run_tokens
from shared.statistical_audit.catalog_pairs import COST_PAIRS, P2_PAIRS
from shared.statistical_audit.comparisons import compare_pairs
from shared.statistical_audit.distributions import (
    profile_coverage,
    profile_location,
    profile_mass_points,
    profile_moments,
)
from shared.statistical_audit.group_checks import check_group_constancy
from shared.statistical_audit import canaries as cn
from shared.statistical_audit import window_coverage as wcov   # FND-0427 ROLLING_COVERAGE
from shared.statistical_audit.catalog_group_checks import COST_GROUP_CHECKS as _CANARY_GROUP_RULES
from shared.statistical_audit.invariants import (
    BoundRule,
    check_bounds,
    check_invariant,
    expression_identifiers,
)
from shared.statistical_audit.accepted_residuals import apply_accepted, attention_lines, load_accepted
from shared.statistical_audit.gating import SAMPLE_RUN_SUFFIX, is_blocking
from shared.statistical_audit.rca import load_stale_states, tag_findings
from shared.statistical_audit.compare_runs import (
    compare_runs, compare_violators, drift_label, load_run_statistics,
)
from shared.statistical_audit.outliers import detect_outliers
from shared.statistical_audit.persistence import load_finding_isins, persist_run, statistics_to_frame
from shared.statistical_audit import completeness as cpl
from shared.statistical_audit.completeness import KIND_EMPTY, KIND_MISSING, KIND_NOT_APPLICABLE, Skip
from shared.governance.run_identity import calc_version, config_hash, git_state
from shared.statistical_audit.ratio_bounds import add_downside_deviation_columns
from shared.statistical_audit.reconcile import ALERT_LEVELS, annotate_with_alerts
from shared.statistical_audit.recompute_gate import assert_recompute_happened, capture_state
from shared.statistical_audit.snapshot import build_population, build_snapshot
from shared.statistical_audit.timeseries import build_window_deflation_frame, scalar_window_cpi
from shared.statistical_audit.tolerances import (ACI_AMORTISATION_VISIBLE_PP, ACI_COMPONENTS_TOLERANCE_PP, ACI_ORDER_TOLERANCE_PP, FLOAT_IDENTITY_TOLERANCE, IPC_ELIGIBILITY_FLOOR,
                                                 KID_ROUNDING_TOLERANCE_PP)
from shared.statistical_audit.text_evidence import aci_horizon_row_printed, aci_pair_printed, management_row_printed

MIN_PEERS = 5

# A4 (FND-0122, 2026-09-28): both skills' Block 1 mandate flagging a coverage (n_valid) drop of
# more than this fraction vs. the prior persisted run. Unlike shared/statistical_audit/tolerances.py's
# constants, this is a drift-detection threshold, not a measured comparison tolerance between two
# same-run values -- it belongs here, not in that file's audited-sweep-only scope.
COVERAGE_CLIFF_PCT = 0.02

# B1 (FND-0123, 2026-09-28): cost skill Block 6 misparse guard -- a schedule row with
# Total_Costs_EUR below this floor at Horizon_Years >= 1 has likely lost a thousands separator
# during extraction (e.g. "1.234" parsed as 1.234 EUR instead of 1234). Same reasoning class as
# COVERAGE_CLIFF_PCT: a heuristic detection threshold, not a measured comparison tolerance.
SCHEDULE_EUR_MISPARSE_FLOOR = 20

# B3 (FND-0125, 2026-09-28): both skills' snapshot contract -- per-ISIN MAX(date) settlement lag
# tolerance before a fund is held out of cross-sectional fund_metric_timeseries blocks. Same
# reasoning class as COVERAGE_CLIFF_PCT/SCHEDULE_EUR_MISPARSE_FLOOR (a stated default from the
# skill text, not a live-DB-swept comparison tolerance) -- deliberately not in tolerances.py.
SNAPSHOT_MAX_SPREAD_DAYS = 5


# ============================================================
# Backend dialect helpers (SQLite retired 2026-09-23; Postgres is primary).
# Every query below is written once, unquoted, and adapted here rather than
# duplicated per dialect.
# ============================================================

def _ph(conn) -> str:
    # Runner-local `?` -> `%s` is safe: none of these queries touch jsonb, whose
    # native `?` operator is why shared/db.py refuses a global translator.
    return "%s"


def _sql(conn, query: str, isin_filter: str = "") -> str:
    """Adapts a query written with `?` placeholders, a `{window}` slot, and an
    optional `{isin_filter}` slot for the connected backend. fund_metric_timeseries.window
    is `window_label` in Postgres (`window` is a reserved word there; db/pg/rename_map.yaml).
    `isin_filter` (from _isin_filter()) is substituted before the `?`->placeholder pass so
    its own `?`s get adapted too."""
    window_col = "window_label"
    return (
        query.replace("{window}", window_col)
        .replace("{isin_filter}", isin_filter)
        .replace("?", _ph(conn))
    )


def _isin_filter(conn, isins: "Sequence[str] | None", column: str) -> tuple[str, tuple]:
    """Wave 0 (2026-09-28, audit-skill-alignment plan): an opt-in `{isin_filter}` fragment
    so every domain query can be scoped to a fixed ISIN list -- required to validate this
    module's changes on the 40-ISIN sample (feedback_validate_on_isin_samples) instead of
    the full universe. Returns ("", ()) when isins is falsy, so every call site that always
    substitutes {isin_filter} works unchanged whether or not --isin was passed."""
    if not isins:
        return "", ()
    placeholders = ",".join(_ph(conn) for _ in isins)
    return f"AND {column} IN ({placeholders})", tuple(isins)


def _df(conn, query: str, params=()) -> pd.DataFrame:
    """pd.read_sql_query(query, conn, ...) emits a UserWarning on a plain psycopg3 connection
    ("only supports SQLAlchemy connectable ... or sqlite3 DBAPI2") on every single call -- pure log
    noise on a hermetic/live run (FND-0108). fetchall()+DataFrame(columns=...), same pattern already
    used by export_tables.py/pipeline.py/fund_scorer.py/db_readers.py for the identical reason."""
    cur = conn.execute(query, params)
    cols = [d[0] for d in cur.description]   # index, not .name: portable across psycopg3/sqlite3
    return pd.DataFrame([tuple(r) for r in cur.fetchall()], columns=cols)


def _restore_case(df: pd.DataFrame, canonical: tuple[str, ...]) -> pd.DataFrame:
    """Postgres folds unquoted result columns to lowercase; the catalogs and
    downstream code use the SQLite-declared spelling (e.g. ISIN, Fund_Nature)."""
    by_lower = {c.lower(): c for c in canonical}
    return df.rename(columns={c: by_lower[c.lower()] for c in df.columns if c.lower() in by_lower})


# ============================================================
# One read-only snapshot per run (FND-0467 D-03)
# ============================================================

def _begin_snapshot(conn: "psycopg.Connection") -> None:
    """Every statement of the detection phase reads ONE snapshot (REPEATABLE READ), and the database refuses any write (READ ONLY):
    the detection-only boundary (P#2, R-2) is enforced by the server, not by convention."""
    from psycopg import IsolationLevel
    conn.rollback()                      # the attributes can only change outside a transaction
    conn.isolation_level = IsolationLevel.REPEATABLE_READ
    conn.read_only = True


def _end_snapshot(conn: "psycopg.Connection") -> None:
    conn.rollback()
    conn.isolation_level = None
    conn.read_only = None


@contextmanager
def _optional_read(conn: "psycopg.Connection"):
    """A read whose failure the audit tolerates. A bare rollback() would end the run's snapshot, so on a real transaction the failure is
    contained in a savepoint (shared.db.fail_soft_block); any other connection object is rolled back as before. The error is re-raised."""
    if getattr(conn, "autocommit", None) is False:
        with fail_soft_block(conn):
            yield
        return
    try:
        yield
    except Exception:
        rollback = getattr(conn, "rollback", None)
        if rollback is not None:
            rollback()
        raise


# ============================================================
# Universe (FND-0467 D-01)
# ============================================================

def _universe_isins(conn: "psycopg.Connection") -> set:
    """The funds of the current universe. fund_metric_timeseries keeps the series of funds that left it, so the timeseries blocks filter
    their results by this set: every reduction there is per ISIN, so filtering the result equals filtering the input, with the SQL unchanged."""
    return {row[0] for row in conn.execute("SELECT ISIN FROM fund_master WHERE In_Current_Universe = 1").fetchall()}


# ============================================================
# Cost domain
# ============================================================

_COST_MASTER_QUERY = """
    SELECT ISIN, Ongoing_Charge_Recurrent, Entry_Fee_Pct, Exit_Fee_Pct,
           Entry_Fee_Pct_Max, Exit_Fee_Pct_Max, Management_Fee_Pct,
           Transaction_Cost_Pct, Performance_Fee_Pct, Performance_Fee_Basis,
           ACI_1Y, ACI_RHP, Cost_RHP_Years
    FROM fund_master
    WHERE In_Current_Universe = 1
    {isin_filter}
"""

_COST_SCHEDULE_QUERY = """
    SELECT s.ISIN, s.Horizon_Years, s.Is_RHP, s.Total_Costs_EUR,
           s.Total_Costs_Pct, s.Annual_Impact_Pct
    FROM fund_cost_schedule s
    JOIN fund_master m ON m.ISIN = s.ISIN
    WHERE m.In_Current_Universe = 1
    {isin_filter}
"""


_COST_MASTER_COLS = (
    "ISIN", "Ongoing_Charge_Recurrent", "Entry_Fee_Pct", "Exit_Fee_Pct",
    "Entry_Fee_Pct_Max", "Exit_Fee_Pct_Max", "Management_Fee_Pct",
    "Transaction_Cost_Pct", "Performance_Fee_Pct", "Performance_Fee_Basis",
    "ACI_1Y", "ACI_RHP", "Cost_RHP_Years",
)
_COST_SCHEDULE_COLS = (
    "ISIN", "Horizon_Years", "Is_RHP", "Total_Costs_EUR", "Total_Costs_Pct", "Annual_Impact_Pct",
)


def _run_cost_schedule_integrity(run: "AuditRun", master: pd.DataFrame, schedule: pd.DataFrame) -> None:
    """Block 6 (costs, B1/FND-0123, 2026-09-28): fund_cost_schedule <-> fund_master coherence.
    Five checks the skill mandates and the runner never implemented at all -- pure pandas on the
    two frames run_cost_audit already loaded, no new SQL.
    """
    if schedule.empty:
        run.skip("COST_SCHEDULE_INTEGRITY", KIND_EMPTY, "BLOCK6 cost schedule integrity: fund_cost_schedule is empty for this population")
        return

    # (a) EUR<->Pct coherence: a 10,000 EUR notional means Total_Costs_EUR == 100 * Total_Costs_Pct.
    coherence = schedule.dropna(subset=["Total_Costs_EUR", "Total_Costs_Pct"])
    if not coherence.empty:
        implied_pct = coherence["Total_Costs_EUR"] / 100.0
        mismatch = (implied_pct - coherence["Total_Costs_Pct"]).abs() >= KID_ROUNDING_TOLERANCE_PP
        n_mismatch = int(mismatch.sum())
        run.record_applicability("SCHEDULE_EUR_PCT_COHERENCE", len(coherence), n_mismatch)
        if n_mismatch:
            run.findings.append({
                "block": "BLOCK6", "rule_id": "SCHEDULE_EUR_PCT_COHERENCE",
                "rule_class": "PLAUSIBILITY", "severity": "WARN", "group_key": "SCHEDULE_EUR_PCT_COHERENCE",
                "value": None, "reference_value": None, "threshold": KID_ROUNDING_TOLERANCE_PP,
                "distance": float(n_mismatch),
                "evidence": f"{n_mismatch}/{len(coherence)} rows: Total_Costs_EUR/100 != Total_Costs_Pct "
                            f"beyond {KID_ROUNDING_TOLERANCE_PP}pp",
                "root_cause_candidate": "Total_Costs_EUR/Total_Costs_Pct extracted from inconsistent sources "
                                         "or a scale error",
                "violating_isins": _isins_of(coherence.loc[mismatch]),
            })

    # (b) Total_Costs_EUR < floor misparse guard (thousands-separator loss), Horizon_Years >= 1
    # only -- genuine sub-1-year horizons can legitimately carry a small EUR cost.
    candidates = schedule.dropna(subset=["Total_Costs_EUR", "Horizon_Years"])
    misparse = candidates[
        (candidates["Total_Costs_EUR"] < SCHEDULE_EUR_MISPARSE_FLOOR) & (candidates["Horizon_Years"] >= 1)
    ]
    run.record_applicability("SCHEDULE_EUR_MISPARSE", int((candidates["Horizon_Years"] >= 1).sum()), len(misparse))
    if not misparse.empty:
        run.findings.append({
            "block": "BLOCK6", "rule_id": "SCHEDULE_EUR_MISPARSE",
            "rule_class": "PLAUSIBILITY", "severity": "WARN", "group_key": "SCHEDULE_EUR_MISPARSE",
            "value": None, "reference_value": None, "threshold": SCHEDULE_EUR_MISPARSE_FLOOR,
            "distance": float(len(misparse)),
            "evidence": f"{len(misparse)} rows with Total_Costs_EUR < {SCHEDULE_EUR_MISPARSE_FLOOR} "
                        f"at Horizon_Years >= 1",
            "root_cause_candidate": "Thousands separator lost during extraction",
            "violating_isins": _isins_of(misparse),
        })

    rhp_rows = schedule[schedule["Is_RHP"] == 1]

    # (e) >1 Is_RHP=1 row per ISIN -- no UNIQUE constraint enforces this (idx_cost_schedule_rhp is
    # a plain partial index).
    rhp_counts = rhp_rows.groupby("ISIN").size()
    dup_rhp = rhp_counts[rhp_counts > 1]
    run.record_applicability("SCHEDULE_MULTIPLE_RHP_ROWS", len(rhp_counts), len(dup_rhp))
    if not dup_rhp.empty:
        run.findings.append({
            "block": "BLOCK6", "rule_id": "SCHEDULE_MULTIPLE_RHP_ROWS",
            "rule_class": "HARD_INVARIANT", "severity": "ALARM", "group_key": "SCHEDULE_MULTIPLE_RHP_ROWS",
            "value": None, "reference_value": None, "threshold": 1,
            "distance": float(len(dup_rhp)),
            "evidence": f"{len(dup_rhp)} ISINs have >1 Is_RHP=1 row (max {int(dup_rhp.max())})",
            "root_cause_candidate": "Schedule-build logic marked more than one Horizon_Years row as the RHP row",
            "violating_isins": tuple(sorted(dup_rhp.index.tolist())),
        })

    # (c) Is_RHP=1 row's Annual_Impact_Pct vs fund_master.ACI_RHP -- ACI_RHP is DERIVED from this
    # value by construction (fund_writer.py/priips_cost_extractor.py FIX-ACI-SCHEDULE-INJECT), so
    # a mismatch beyond KID rounding means the two have gone out of sync.
    rhp_join = rhp_rows.dropna(subset=["Annual_Impact_Pct"]).merge(
        master[["ISIN", "ACI_RHP"]].dropna(subset=["ACI_RHP"]), on="ISIN", how="inner",
    )
    if not rhp_join.empty:
        disagree_mask = (rhp_join["Annual_Impact_Pct"] - rhp_join["ACI_RHP"]).abs() >= KID_ROUNDING_TOLERANCE_PP
        n_disagree = int(disagree_mask.sum())
        run.record_applicability("SCHEDULE_RHP_ACI_MISMATCH", len(rhp_join), n_disagree)
        if n_disagree:
            run.findings.append({
                "block": "BLOCK6", "rule_id": "SCHEDULE_RHP_ACI_MISMATCH",
                "rule_class": "HARD_INVARIANT", "severity": "ALARM", "group_key": "SCHEDULE_RHP_ACI_MISMATCH",
                "value": None, "reference_value": None, "threshold": KID_ROUNDING_TOLERANCE_PP,
                "distance": float(n_disagree),
                "evidence": f"{n_disagree}/{len(rhp_join)} Is_RHP=1 rows: Annual_Impact_Pct != "
                            f"fund_master.ACI_RHP beyond {KID_ROUNDING_TOLERANCE_PP}pp",
                "root_cause_candidate": "fund_master.ACI_RHP and the Is_RHP=1 schedule row were written by "
                                         "different, now-diverged extraction passes",
                "violating_isins": tuple(sorted(rhp_join.loc[disagree_mask, "ISIN"].unique().tolist())),
            })

    # (d) ACI_RHP set with no Is_RHP=1 row at all for that ISIN.
    isins_with_rhp_row = set(rhp_rows["ISIN"])
    orphans = master[master["ACI_RHP"].notna() & ~master["ISIN"].isin(isins_with_rhp_row)]
    run.record_applicability("SCHEDULE_ACI_RHP_ORPHAN", int(master["ACI_RHP"].notna().sum()), len(orphans))
    if not orphans.empty:
        run.findings.append({
            "block": "BLOCK6", "rule_id": "SCHEDULE_ACI_RHP_ORPHAN",
            "rule_class": "HARD_INVARIANT", "severity": "ALARM", "group_key": "SCHEDULE_ACI_RHP_ORPHAN",
            "value": None, "reference_value": None, "threshold": None,
            "distance": float(len(orphans)),
            "evidence": f"{len(orphans)} ISINs have fund_master.ACI_RHP set but no fund_cost_schedule "
                        f"Is_RHP=1 row",
            "root_cause_candidate": "ACI_RHP set by a fallback path that never wrote/promoted a schedule row "
                                     "(see FIX-ACI-SCHEDULE-INJECT)",
            "violating_isins": tuple(sorted(orphans["ISIN"].tolist())),
        })


def _mark_printed_rises(conn: "psycopg.Connection", master: "pd.DataFrame") -> None:
    """Add the boolean column ACI_Rise_Printed to the fund_master frame, in place (owner decision 2026-11-06, FND-0276): True where ACI_RHP rises above ACI_1Y (beyond the
    published unit) AND the stored KID text prints exactly that pair next to an annual-impact wording (shared.statistical_audit.text_evidence: independent of the extractor).
    ACI_AMORTISATION_ORDER does not apply to such a fund: its rising pair is faithful to the document. Only the rising funds are looked up (a few dozen texts)."""
    master["ACI_Rise_Printed"] = False
    if master.empty or not {"ISIN", "ACI_1Y", "ACI_RHP"} <= set(master.columns):
        return
    rising = master[master["ACI_1Y"].notna() & master["ACI_RHP"].notna() & (master["ACI_RHP"] > master["ACI_1Y"] + ACI_ORDER_TOLERANCE_PP)]
    if rising.empty:
        return
    texts = {r[0]: r[1] for r in conn.execute("SELECT isin, raw_kiid_text FROM fund_kiid_metadata WHERE isin = ANY(%s)",
                                              (sorted(rising["ISIN"].tolist()),)).fetchall()}
    printed = {row.ISIN for row in rising.itertuples() if aci_pair_printed(texts.get(row.ISIN), float(row.ACI_1Y), float(row.ACI_RHP))}
    master.loc[master["ISIN"].isin(printed), "ACI_Rise_Printed"] = True


def _mark_oc_rounding(master: "pd.DataFrame") -> None:
    """Add the boolean column OC_ACI_Rounding_Explained to the fund_master frame, in place (owner decision 2026-11-08, FND-0034): True where ACI_RHP equals nothing but OC + transaction
    costs rounded to the published unit (shared.cost_rounding, the SAME definition P1 uses to accept the OC and to store the exact ACI): no entry, exit or performance fee, and
    |OC x 100 + Transaction_Cost_Pct - ACI_RHP| under half a unit. OC_NOT_CONTAMINATED does not apply to such a fund: the equality is the publisher's rounding, not a copy."""
    master["OC_ACI_Rounding_Explained"] = False
    need = {"Ongoing_Charge_Recurrent", "ACI_RHP", "Transaction_Cost_Pct"}
    if master.empty or not need <= set(master.columns):
        return
    for col in ("Entry_Fee_Pct_Max", "Exit_Fee_Pct_Max", "Performance_Fee_Pct"):
        if col not in master.columns:
            master[col] = None
    master["OC_ACI_Rounding_Explained"] = [
        bool(aci_rounding_explained(None if pd.isna(oc) else float(oc) * 100.0, aci, tc, entry, exit_, perf))
        for oc, aci, tc, entry, exit_, perf in zip(master["Ongoing_Charge_Recurrent"], master["ACI_RHP"], master["Transaction_Cost_Pct"],
                                                  master["Entry_Fee_Pct_Max"], master["Exit_Fee_Pct_Max"], master["Performance_Fee_Pct"])]


def _mark_aci_components(conn: "psycopg.Connection", master: "pd.DataFrame") -> None:
    """Add the columns ACI_RHP_VS_COMPONENTS needs to the fund_master frame, in place (package B, FND-0034, 2026-11-13): ACI_Components_Low / _High (shared.cost_rounding.aci_components_band),
    ACI_Components_Eligible (the band exists and ACI_RHP is stored) and ACI_Pair_Printed (the stored KID text prints the stored ACI_1Y / ACI_RHP pair: shared.statistical_audit.text_evidence,
    independent of the extractor). Only the eligible funds whose ACI_RHP falls outside the band are looked up (a few dozen texts)."""
    for col in ("ACI_Components_Low", "ACI_Components_High"):
        master[col] = float("nan")
    master["ACI_Components_Eligible"] = False
    master["ACI_Pair_Printed"] = False
    need = {"ISIN", "ACI_1Y", "ACI_RHP", "Management_Fee_Pct", "Transaction_Cost_Pct", "Cost_RHP_Years"}
    if master.empty or not need <= set(master.columns):
        return
    for col in ("Entry_Fee_Pct", "Exit_Fee_Pct", "Entry_Fee_Pct_Max", "Exit_Fee_Pct_Max", "Performance_Fee_Pct"):
        if col not in master.columns:
            master[col] = None
    bands = [aci_components_band(m, t, en, enm, ex, exm, pf, h) for m, t, en, enm, ex, exm, pf, h in zip(
        master["Management_Fee_Pct"], master["Transaction_Cost_Pct"], master["Entry_Fee_Pct"], master["Entry_Fee_Pct_Max"],
        master["Exit_Fee_Pct"], master["Exit_Fee_Pct_Max"], master["Performance_Fee_Pct"], master["Cost_RHP_Years"])]
    master["ACI_Components_Low"] = [float("nan") if b is None else b[0] for b in bands]
    master["ACI_Components_High"] = [float("nan") if b is None else b[1] for b in bands]
    master["ACI_Components_Eligible"] = master["ACI_Components_Low"].notna() & master["ACI_RHP"].notna()
    tol = ACI_COMPONENTS_TOLERANCE_PP
    outside = master[master["ACI_Components_Eligible"] & ~((master["ACI_RHP"] > master["ACI_Components_Low"] - tol) & (master["ACI_RHP"] < master["ACI_Components_High"] + tol))]
    if outside.empty:
        return
    texts = {r[0]: r[1] for r in conn.execute("SELECT isin, raw_kiid_text FROM fund_kiid_metadata WHERE isin = ANY(%s)", (sorted(outside["ISIN"].tolist()),)).fetchall()}
    printed = {row.ISIN for row in outside.itertuples()
               if aci_pair_printed(texts.get(row.ISIN), None if pd.isna(row.ACI_1Y) else float(row.ACI_1Y), float(row.ACI_RHP))
               or aci_horizon_row_printed(texts.get(row.ISIN), float(row.ACI_RHP))}
    master.loc[master["ISIN"].isin(printed), "ACI_Pair_Printed"] = True


def _mark_oc_is_management_row(conn: "psycopg.Connection", master: "pd.DataFrame") -> None:
    """Add the boolean column OC_Is_Management_Row to the fund_master frame, in place (package B, owner order 2026-11-13): True where the ongoing charge equals Management_Fee_Pct (the PRIIPs
    ongoing charge IS the management row, proyecto1/core/cost_scale.py) AND the stored KID text prints that management row with the normative composition wording
    (shared.statistical_audit.text_evidence.management_row_printed, independent of the extractor). OC_NOT_CONTAMINATED does not apply to such a fund: the ACI equals the OC because the publisher
    leaves the transaction cost out of it (33 of the 35 funds the rule flagged on 2026-11-13), not because the ACI was copied into the OC. Only the funds the rule would flag are looked up."""
    master["OC_Is_Management_Row"] = False
    need = {"ISIN", "Ongoing_Charge_Recurrent", "ACI_RHP", "Management_Fee_Pct"}
    if master.empty or not need <= set(master.columns):
        return
    oc_pct = master["Ongoing_Charge_Recurrent"] * 100.0
    candidates = master[master["Management_Fee_Pct"].notna() & master["ACI_RHP"].notna() & ((oc_pct - master["Management_Fee_Pct"]).abs() <= FLOAT_IDENTITY_TOLERANCE)
                        & ((oc_pct - master["ACI_RHP"]).abs() <= FLOAT_IDENTITY_TOLERANCE)]
    if candidates.empty:
        return
    texts = {r[0]: r[1] for r in conn.execute("SELECT isin, raw_kiid_text FROM fund_kiid_metadata WHERE isin = ANY(%s)", (sorted(candidates["ISIN"].tolist()),)).fetchall()}
    printed = {row.ISIN for row in candidates.itertuples() if management_row_printed(texts.get(row.ISIN), float(row.Management_Fee_Pct))}
    master.loc[master["ISIN"].isin(printed), "OC_Is_Management_Row"] = True


def _mark_equal_pairs_printed(conn: "psycopg.Connection", master: "pd.DataFrame") -> None:
    """Add the boolean column ACI_Equal_Pair_Printed to the fund_master frame, in place (package B, owner order 2026-11-13): True where ACI_1Y equals ACI_RHP, a stored entry charge
    would amortise visibly over the holding period AND the stored KID text prints exactly that pair (shared.statistical_audit.text_evidence, independent of the extractor).
    ACI_MUST_AMORTISE does not apply to such a fund: a KID may state that the entry charge is paid to a distributor and is NOT part of the costs it prints (LU1139789298: 'Annual cost
    impact 1.7% 1.7%' with an entry charge of up to 5 %), so the equal pair is faithful to the document. Only the funds the rule would flag are looked up."""
    master["ACI_Equal_Pair_Printed"] = False
    need = {"ISIN", "ACI_1Y", "ACI_RHP", "Entry_Fee_Pct", "Cost_RHP_Years"}
    if master.empty or not need <= set(master.columns):
        return
    years = master["Cost_RHP_Years"]
    amortises = (years > 1) & (master["Entry_Fee_Pct"] * 100 * (1 - 1 / years) >= ACI_AMORTISATION_VISIBLE_PP)
    candidates = master[amortises & master["ACI_1Y"].notna() & master["ACI_RHP"].notna() & (master["ACI_1Y"] == master["ACI_RHP"])]
    if candidates.empty:
        return
    texts = {r[0]: r[1] for r in conn.execute("SELECT isin, raw_kiid_text FROM fund_kiid_metadata WHERE isin = ANY(%s)", (sorted(candidates["ISIN"].tolist()),)).fetchall()}
    printed = {row.ISIN for row in candidates.itertuples() if aci_pair_printed(texts.get(row.ISIN), float(row.ACI_1Y), float(row.ACI_RHP))}
    master.loc[master["ISIN"].isin(printed), "ACI_Equal_Pair_Printed"] = True


def run_cost_audit(conn: "psycopg.Connection", isins: Sequence[str] | None = None) -> "AuditRun":
    master_filter, master_params = _isin_filter(conn, isins, "ISIN")
    schedule_filter, schedule_params = _isin_filter(conn, isins, "s.ISIN")
    master_query = _COST_MASTER_QUERY.replace("{isin_filter}", master_filter)
    schedule_query = _COST_SCHEDULE_QUERY.replace("{isin_filter}", schedule_filter)
    master = _restore_case(build_population(conn, master_query, master_params), _COST_MASTER_COLS)
    schedule = _restore_case(build_population(conn, schedule_query, schedule_params), _COST_SCHEDULE_COLS)
    _mark_printed_rises(conn, master)
    _mark_oc_rounding(master)
    _mark_aci_components(conn, master)
    _mark_equal_pairs_printed(conn, master)
    _mark_oc_is_management_row(conn, master)
    frames_by_table = {"fund_master": master, "fund_cost_schedule": schedule}

    run = AuditRun(domain="cost_attributes")
    run.universe_size = len(master)

    for column, spec in COST_COLUMNS.items():
        frame = frames_by_table[spec.table]
        if column not in frame.columns:
            run.skip("COST_COLUMN", KIND_MISSING, f"BLOCK1/4/7 {column}: not present in the queried frame")
            continue
        series = frame[column]
        is_numeric = spec.scale != "categorical"
        _block1(run, column, series, len(frame), numeric=is_numeric)

        if is_numeric:
            indexed = series.set_axis(frame["ISIN"])
            for method in ("IQR", "MAD_Z"):
                _block4(run, column, indexed, method)

        for bound in (spec.hard_bound, spec.plausibility_bound):
            if bound is None:
                continue
            rule = BoundRule(column, bound.min_value, bound.max_value, bound.bound_type)
            _block7(run, column, frame, column, rule)

    for rule in COST_PAIRS.values():
        left, right = rule.rule_id.split("__EQUALS__")
        result = compare_pairs(master, left, right, rule)
        run.record_applicability(rule.rule_id, result.n_eligible, result.n_matches)
        if result.triggered:
            run.findings.append({
                "block": "BLOCK2", "rule_id": rule.rule_id, "rule_class": "STATISTICAL_ANOMALY",
                "severity": rule.severity, "group_key": rule.rule_id,
                "value": None, "reference_value": None, "threshold": rule.tolerance,
                "distance": float(result.n_matches),
                "evidence": f"{result.n_matches}/{result.n_eligible} eligible rows within tolerance",
                "violating_isins": _isins_of(result.matched_rows),          # FND-0467 D-08
                "root_cause_candidate": rule.diagnosis,
            })

    run.populations = {"universe": len(master), "with_cost_schedule": int(schedule["ISIN"].nunique())}      # FND-0467 L-8
    _run_invariants(run, COST_INVARIANTS, [master, schedule], block="BLOCK5")
    _run_group_checks(run, COST_GROUP_CHECKS, schedule)
    _run_cost_schedule_integrity(run, master, schedule)

    return run


# ============================================================
# P2 metrics domain
# ============================================================

_P2_METRICS_QUERY = """
    SELECT fm.ISIN, fm.metric, fm.horizon, fm.value, fm.real_flag, fm.metric_version,
           fm.batch_id, m.Fund_Nature, fm.source_rows, fm.algorithm_version
    FROM fund_metrics fm
    JOIN fund_master m ON m.ISIN = fm.ISIN
    WHERE m.In_Current_Universe = 1
    {isin_filter}
"""

_P2_GROUP_KEYS = ("metric", "horizon", "real_flag", "metric_version")

_P2_SAME_GROUP_PAIRS = {
    "SHARPE_EQUALS_SORTINO": ("sharpe", "sortino"),
    "CAPTURE_UP_EQUALS_DOWN": ("upside_capture", "downside_capture"),
}

# PEER segmentation (2026-09-13, closes an item-4 scope gap): limited to the 5
# curated metrics at since_inception/nominal — the same scope the production
# category-snapshot alert engine (compute_category_snapshot) targets — rather
# than exploding across all 486 groups x ~7 Fund_Nature values, which would
# multiply runtime and audit_statistic row count for little incremental value
# beyond this core set.
_PEER_METRICS = ("vol_ann", "max_dd", "return_ann", "sharpe", "sortino")
_PEER_HORIZON = "since_inception"
_PEER_REAL_FLAG = 0

_IPC_QUERY = "SELECT date, ipc_index FROM series_inflation WHERE geography = 'ES' ORDER BY date"

# FND-0137 Section B (2026-09-29): Reference Boundary Audit + Orphaned Asset Identification
# (AUDITORIA_ESTADISTICA.md §4 Block 6, temporal integrity). INFO-severity only -- a fund whose
# NAV history predates or outlasts a macro source's coverage is an expected, correctly-handled
# degradation (deflate_nav()'s leading-gap bfill / a merge_asof backward match that's simply the
# most recent one available for a trailing date), not a defect; catalog_invariants.py's
# WINDOW_FISHER_IDENTITY (Section A) already row-checks that the degradation was applied
# correctly, so this section reports COVERAGE, not correctness.
_INFLATION_BOUNDARY_QUERY = (
    "SELECT geography, MIN(date) AS min_date, MAX(date) AS max_date FROM series_inflation "
    "GROUP BY geography ORDER BY geography"
)
_MACRO_BOUNDARY_QUERY = (
    "SELECT indicator, geography, MIN(date) AS min_date, MAX(date) AS max_date FROM series_macro "
    "GROUP BY indicator, geography ORDER BY indicator, geography"
)

# Operational lifespan comes from fund_nav_monthly (the actual deflation INPUT and the same
# population the FND-0114 investigation itself used to count the 275 affected ISINs), not from
# fund_metric_timeseries: the timeseries table only carries ROLLING-WINDOW END dates -- a strict
# subset of a fund's true lifespan that starts well after inception and would understate any
# leading-gap overrun.
_NAV_LIFESPAN_QUERY = """
    SELECT n.ISIN AS isin, MIN(n.Date) AS min_date, MAX(n.Date) AS max_date
    FROM fund_nav_monthly n
    JOIN fund_master m ON m.ISIN = n.ISIN
    WHERE m.In_Current_Universe = 1
    {isin_filter}
    GROUP BY n.ISIN
"""

# B5 (FND-0127, 2026-09-28): Block 4 <-> fund_metric_alerts reconciliation (function #12).
# FND-0467 D-02: the level, the window and the date of the nominal metric each alert was raised on, so a stale or OK row corroborates nothing.
# ({window} is the column fund_metric_alerts calls window_label: see _sql.)
_ALERTS_QUERY = """
    SELECT a.isin, a.metric, a.{window} AS alert_window, a.level, a.detected_at, f.calculation_date
    FROM fund_metric_alerts a
    JOIN fund_master m ON m.ISIN = a.isin
    LEFT JOIN (
        SELECT isin, metric, horizon, MAX(calculation_date) AS calculation_date
        FROM fund_metrics
        WHERE real_flag = 0 AND metric IN (SELECT DISTINCT metric FROM fund_metric_alerts)
        GROUP BY isin, metric, horizon
    ) f ON f.isin = a.isin AND f.metric = a.metric AND f.horizon = a.{window}
    WHERE m.In_Current_Universe = 1
    {isin_filter}
"""

_MAX_CALC_DATE_QUERY = """
    SELECT MAX(fm.calculation_date) AS max_calc_date
    FROM fund_metrics fm
    JOIN fund_master m ON m.ISIN = fm.ISIN
    WHERE m.In_Current_Universe = 1
    {isin_filter}
"""

# FND-0473 (2026-11-30, timing profile of a FULL p2 run on the live store): the two timeseries reads below were run once per (metric, window), 25 times
# each, and took 262 of the run's 390 s, mostly random heap reads (the index has no source_rows / batch_id). fund_metric_timeseries is partitioned by
# metric, so they now run ONCE PER METRIC over all its windows (one partition read instead of five) and the caller splits the rows by window_label; every
# per-(metric, window) check, finding and skip is unchanged. Measured per metric: summary ~13-21 s (was ~31 s), latest ~4 s (was ~21 s).
_SCALAR_TIMESERIES_METRICS = ("vol_ann", "max_dd", "return_ann", "sharpe", "sortino")
# B7 (FND-0129, 2026-09-28): derived from shared.config.ROLLING_WINDOWS (P#11/R-1) instead of a
# hardcoded tuple literal. No behaviour change today -- ROLLING_WINDOWS has no 1m/3m/6m keys;
# those are SHORT_WINDOWS, written into fund_metrics with metric_version='d1', not into
# fund_metric_timeseries (the P2 skill's scope text naming them here is itself stale -- Wave 3).
_SCALAR_TIMESERIES_WINDOWS = tuple(ROLLING_WINDOWS.keys())

# v27 pivot: fund_metric_timeseries no longer carries real_flag (pivoted into value_nominal/
# value_real, see db/pg/30_gold.sql) — v_fund_metric_timeseries_long reconstructs the pre-pivot
# long shape this audit still needs, losslessly.
_TS_LATEST_QUERY = """
    SELECT t.isin, t.real_flag, t.value AS ts_value, t.date, t.{window} AS window_label
    FROM v_fund_metric_timeseries_long t
    JOIN (
        SELECT isin, real_flag, {window} AS window_label, MAX(date) AS max_date
        FROM v_fund_metric_timeseries_long
        WHERE metric = ? AND {window} = ANY(?)
        {isin_filter}
        GROUP BY isin, real_flag, {window}
    ) latest ON latest.isin = t.isin AND latest.real_flag = t.real_flag AND latest.window_label = t.{window} AND latest.max_date = t.date
    WHERE t.metric = ? AND t.{window} = ANY(?)
    ORDER BY t.{window}, t.isin, t.real_flag
"""


def _pivot_by_real_flag(long_df: pd.DataFrame, metric: str) -> pd.DataFrame:
    """<metric>_nominal/<metric>_real as sibling columns of the same row
    (isin, horizon, metric_version) for one metric — needed by REAL_EQUALS_NOMINAL
    (A3, FND-0121: generalized from return_ann-only to every metric with both
    real_flag values present) and by DEFLATION_ORDER (return_ann only). Neither can
    be expressed on _pivot_all_metrics' output (there, real_flag is part of the
    index, so nominal and real values for the same metric never appear side by
    side in one row). Empty when the metric has no overlapping nominal/real rows
    (the common case — most metrics are never deflated).
    """
    join_keys = ["isin", "horizon", "metric_version"]
    subset = long_df[long_df["metric"] == metric]
    nominal = subset[subset["real_flag"] == 0][join_keys + ["value"]].rename(
        columns={"value": f"{metric}_nominal"})
    real = subset[subset["real_flag"] == 1][join_keys + ["value"]].rename(
        columns={"value": f"{metric}_real"})
    return nominal.merge(real, on=join_keys, how="inner")


# FND-0467: horizons stored on the MONTHLY NAV that carry no return_ann, so their window is located from their own metric's source_rows
# (ytd: base..last NAV, P2 _write_ytd). Never a daily short horizon: its source_rows count daily points, not monthly positions.
# FND-0492: trailing_12m_closed (return_cum only) too; its window ends at the last CLOSED month-end, one row before an open last NAV, which shifts its CPI
# window by at most one month: immaterial for the only use, the REAL_EQUALS_NOMINAL eligibility of the cumulative real row.
# FND-0438 2b: with TRAILING_WINDOW_CLOSED_MONTH_ENABLED every closed window (rolling_Ny too) is located from the last closed month-end (_closed_month_horizons).
_OWN_WINDOW_HORIZONS = frozenset({"ytd", *REPORT_ONLY_HORIZONS})


def _closed_month_horizons() -> tuple:
    """The horizons whose window ends at the fund's newest CLOSED month (FND-0438 2b); empty while the switch is OFF (they then end at the last NAV)."""
    import shared.config as _cfg
    return (*ROLLING_WINDOWS, *REPORT_ONLY_HORIZONS) if getattr(_cfg, "TRAILING_WINDOW_CLOSED_MONTH_ENABLED", False) else ()


# FND-0467: cumulative (never annualised) deflated metrics; REAL_EQUALS_NOMINAL gates them on the expected deflation gap (catalog_pairs._ipc_eligibility).
_CUMULATIVE_DEFLATED_METRICS = frozenset({"return_cum"})


def _with_deflation_gap(metric: str, pivot: pd.DataFrame) -> pd.DataFrame:
    """`pivot` plus deflation_gap = (1 + nominal) * cpi_cum / (1 + cpi_cum) for a cumulative metric (FND-0467), the |nominal - real| a correct
    deflation gives on that row; NaN (never eligible) when the window CPI is undecidable. Unchanged for any other metric."""
    if metric not in _CUMULATIVE_DEFLATED_METRICS or "window_cpi_cum" not in pivot.columns:
        return pivot
    cpi = pivot["window_cpi_cum"].astype(float)
    return pivot.assign(deflation_gap=((1 + pivot[f"{metric}_nominal"].astype(float)) * cpi / (1 + cpi)).abs())


def _scalar_window_cpi_table(
    long_df: pd.DataFrame, nav_dates: pd.DataFrame, ipc: pd.DataFrame,
) -> pd.DataFrame:
    """(isin, horizon, metric_version) -> window_cpi_ann for every stored scalar fund_metrics window (FND-0234).

    Replaces the scalar "latest ES YoY" the deflation checks used as their eligibility gate: whether deflation must
    lower a return depends on the inflation OVER THE ROW'S OWN WINDOW, not on today's. The window of every metric of
    one (isin, horizon, metric_version) is the same one return_ann was computed on, so n_obs is read from its
    nominal row. Empty when there is nothing to locate (no NAV dates or no CPI): the rules then find no eligible row,
    which is "undecidable", never "violating".
    """
    keys = ["isin", "horizon", "metric_version"]
    # FND-0467: a horizon with no return_ann (ytd: return_cum only) is located from its own nominal rows; return_ann first, so it wins elsewhere.
    is_nominal = long_df["real_flag"] == 0
    nominal = long_df[is_nominal & ((long_df["metric"] == "return_ann") | long_df["horizon"].isin(_OWN_WINDOW_HORIZONS))]
    if nominal.empty or nav_dates.empty or ipc.empty or "source_rows" not in nominal.columns:
        return pd.DataFrame(columns=keys + ["window_cpi_ann", "window_cpi_cum"])
    nominal = nominal.assign(_first=(nominal["metric"] != "return_ann").astype(int)).sort_values("_first", kind="stable")
    rows = nominal[keys + ["source_rows"]].dropna(subset=["source_rows"]).rename(columns={"source_rows": "n_obs"})
    rows = rows.drop_duplicates(subset=keys)
    # a horizon not listed here ends at the fund's last NAV (since_inception, rolling_*, ytd)
    window_ends = {name: end for name, (_start, end) in CRISIS_WINDOWS.items()}
    return scalar_window_cpi(rows, nav_dates, ipc, window_ends, closed_month_horizons=_closed_month_horizons())[keys + ["window_cpi_ann", "window_cpi_cum"]]


def _fetch_latest_timeseries_by_window(
    conn: "psycopg.Connection", metric: str, windows: Sequence[str], isins: Sequence[str] | None = None,
) -> dict:
    """{window: frame (isin, real_flag, ts_value, date)} of the latest point of every series of `metric`, for every window in `windows`, from ONE read of
    the metric's partition (FND-0473). A window with no rows maps to an empty frame with the same columns."""
    isin_filter, isin_params = _isin_filter(conn, isins, "isin")
    query = _sql(conn, _TS_LATEST_QUERY, isin_filter=isin_filter)
    windows = list(windows)
    frame = _df(conn, query, (metric, windows, *isin_params, metric, windows))
    out = {}
    for window in windows:
        part = frame[frame["window_label"] == window] if not frame.empty else frame
        out[window] = part.drop(columns=["window_label"]).reset_index(drop=True)
    return out


# v27 pivot: same reason as _TS_LATEST_QUERY above — reads the long-shape compatibility view.
# n_null_batch/n_below_min_obs (B2/FND-0124, 2026-09-28): the two Block 6 provenance checks the
# P2 skill mandates -- added as aggregate FILTER columns rather than a second query, riding the
# same GROUP BY and the same idx_fmts_mwr_isin_date-style index scan as the four columns above.
_TS_SERIES_SUMMARY_QUERY = """
    SELECT isin, real_flag,
           MIN(date) AS min_date, MAX(date) AS max_date,
           COUNT(DISTINCT date) AS n_dates, COUNT(*) AS n_rows,
           COUNT(*) FILTER (WHERE batch_id IS NULL) AS n_null_batch,
           COUNT(*) FILTER (WHERE value IS NOT NULL AND source_rows < ?) AS n_below_min_obs,
           {window} AS window_label
    FROM v_fund_metric_timeseries_long
    WHERE metric = ? AND {window} = ANY(?)
    {isin_filter}
    GROUP BY {window}, isin, real_flag
    ORDER BY {window}, isin, real_flag
"""


# FND-0114 (2026-09-29): inputs to timeseries.build_window_deflation_frame() -- the per-window
# Block 5 deflation invariants (WINDOW_NOMINAL_IDENTITY/WINDOW_DEFLATION_STRICT/
# WINDOW_FISHER_IDENTITY, catalog_invariants.py). Reads the base fund_metric_timeseries table
# directly (post-v27-pivot, nominal/real already sit side by side per row -- no long-shape view
# needed) rather than v_fund_metric_timeseries_long, since this needs both variants on one row,
# not the long/pivoted shape the view reconstructs. Step-0 timing (2026-09-29, live DB, count-only
# then full fetch): ~1.4s/window fetch x 5 windows = 7.3s total, well under the 120s gate -- no
# SQL-side prefilter needed.
_TS_WINDOW_DEFLATION_QUERY = """
    SELECT t.isin, t.date, t.value_nominal AS w_return_nominal, t.value_real AS w_return_real,
           t.source_rows AS w_n_obs
    FROM fund_metric_timeseries t
    JOIN fund_master m ON m.ISIN = t.isin
    WHERE t.metric = 'return_ann' AND t.{window} = ?
      AND t.has_real AND t.value_nominal IS NOT NULL AND t.value_real IS NOT NULL
      AND m.In_Current_Universe = 1
    {isin_filter}
"""

_NAV_DATES_QUERY = """
    SELECT n.ISIN AS isin, n.Date AS date, n.NAV AS nav
    FROM fund_nav_monthly n
    JOIN fund_master m ON m.ISIN = n.ISIN
    WHERE m.In_Current_Universe = 1
    {isin_filter}
"""


def _load_deflation_inputs(
    conn: "psycopg.Connection", isins: Sequence[str] | None = None,
) -> tuple:
    """(nav_dates, ipc): the fund_nav_monthly rows and the ES CPI both deflation frame builders read -- fetched once."""
    nav_isin_filter, nav_isin_params = _isin_filter(conn, isins, "n.ISIN")
    nav_query = _sql(conn, _NAV_DATES_QUERY, isin_filter=nav_isin_filter)
    nav_dates = apply_eur_view_frame(conn, _df(conn, nav_query, nav_isin_params))   # FND-0243 (identity while off)
    # FND-0300: the month-end labels the producer (db_readers.load_nav) put on the windows it stored (identity while off)
    nav_dates = align_nav_long(nav_dates, key="isin")
    ipc = build_population(conn, _IPC_QUERY, require_universe_filter=False)
    return nav_dates, ipc


def _build_window_deflation_frame(
    conn: "psycopg.Connection", isins: Sequence[str] | None = None,
    inputs: "tuple | None" = None,
) -> pd.DataFrame:
    """Fetches the three raw inputs (per-window return_ann pairs, NAV dates+values, ES CPI) and
    hands them to the pure builder (shared.statistical_audit.timeseries.build_window_deflation_frame,
    R-7-testable without a DB). One frame across all ROLLING_WINDOWS keys, concatenated with a
    window_label column so _run_invariants can route the 3 FND-0114 rules to it in one pass.
    Empty (not an error) when the population has no eligible rows yet -- the same "skip, don't
    fail" contract every other frame builder in this module follows.
    """
    isin_filter, isin_params = _isin_filter(conn, isins, "t.isin")
    ts_query = _sql(conn, _TS_WINDOW_DEFLATION_QUERY, isin_filter=isin_filter)
    ts_frames = []
    for window_label in ROLLING_WINDOWS:
        df = _df(conn, ts_query, (window_label, *isin_params))
        if df.empty:
            continue
        df["window_label"] = window_label
        ts_frames.append(df)
    if not ts_frames:
        return pd.DataFrame()
    ts = pd.concat(ts_frames, ignore_index=True)

    nav_dates, ipc = inputs if inputs is not None else _load_deflation_inputs(conn, isins)
    if nav_dates.empty or ipc.empty:
        return pd.DataFrame()

    return build_window_deflation_frame(ts, nav_dates, ipc)


def _month_span(min_date: str, max_date: str) -> int:
    """Inclusive month count between two 'YYYY-MM-DD' dates (e.g. same month
    -> 1). Cheap string-slice parse -- these are always month-end dates
    written by the pipeline, never free-text."""
    min_date, max_date = str(min_date), str(max_date)  # Postgres returns datetime.date
    y1, m1 = int(min_date[:4]), int(min_date[5:7])
    y2, m2 = int(max_date[:4]), int(max_date[5:7])
    return (y2 - y1) * 12 + (m2 - m1) + 1


def _timeseries_duplicate_finding(rows, group_key: str) -> "dict | None":
    """The TIMESERIES_DUPLICATE finding of one (metric, window) combo from the series summary rows (isin, real_flag, min_date, max_date, n_distinct_dates, n_rows, ...), None when no series has
    n_rows > n_distinct_dates. One definition for the run and for its liveness canary (FND-0393)."""
    n_dup_series = sum(1 for row in rows if row[5] > row[4])
    if not n_dup_series:
        return None
    return {
        "block": "BLOCK5", "rule_id": "TIMESERIES_DUPLICATE",
        "rule_class": "HARD_INVARIANT", "severity": "ALARM",
        "group_key": group_key, "value": None, "reference_value": None, "threshold": None,
        "distance": float(n_dup_series),
        "evidence": f"{n_dup_series} (isin,real_flag) series have n_rows > n_distinct_dates "
                    f"-- the PK should make this impossible",
        # FND-0262: a CRITICAL finding names its funds, or the promotion gate must assume it touches every scenario
        "violating_isins": tuple(sorted({row[0] for row in rows if row[5] > row[4]})),
        "root_cause_candidate": "Schema/migration defect, not a calculation issue",
    }


def _rolling_coverage_finding(violations: pd.DataFrame, n_checked: int) -> "dict | None":
    """The ROLLING_COVERAGE finding (FND-0427) from `window_coverage.rolling_coverage_violations`, None when every stored rolling window is covered. One definition for the run and for its
    liveness canary."""
    if violations is None or violations.empty:
        return None
    n_rows, n_funds = len(violations), violations["isin"].nunique()
    by_horizon = violations.groupby("horizon").size().to_dict()
    return {
        "block": "BLOCK5", "rule_id": "ROLLING_COVERAGE", "rule_class": "HARD_INVARIANT", "severity": "ALARM",
        "group_key": "ROLLING_COVERAGE", "value": None, "reference_value": None, "threshold": None,
        "distance": float(n_rows),
        "evidence": f"{n_rows}/{n_checked} stored rolling windows ({n_funds} funds) are not covered by the fund's NAV history: {by_horizon}",
        "violating_isins": tuple(sorted(violations["isin"].unique())),
        "root_cause_candidate": "A rolling window written without the FND-0427 coverage check (span or continuity), or rows left from before it",
    }


def _run_rolling_coverage(run: AuditRun, long_df: pd.DataFrame, nav_dates: pd.DataFrame) -> None:
    """ROLLING_COVERAGE on the stored scalar `return_ann` rolling windows. Applied only while ROLLING_WINDOW_COVERAGE_ENABLED is ON: with it OFF the stored rows legitimately carry the old
    behaviour, and a hard finding would block promotions for a state the owner has not recomputed yet."""
    import shared.config as _cfg
    if not getattr(_cfg, "ROLLING_WINDOW_COVERAGE_ENABLED", False):
        run.skip("ROLLING_COVERAGE", KIND_NOT_APPLICABLE, "ROLLING_COVERAGE: ROLLING_WINDOW_COVERAGE_ENABLED is OFF (stored windows follow the old rule)")
        return
    stored = long_df[(long_df["metric"] == "return_ann") & (long_df["real_flag"] == 0) & long_df["horizon"].isin(list(ROLLING_WINDOWS))][["isin", "horizon"]].drop_duplicates()
    if stored.empty:
        run.skip("ROLLING_COVERAGE", KIND_NOT_APPLICABLE, "ROLLING_COVERAGE: no stored rolling return_ann rows")
        return
    violations = wcov.rolling_coverage_violations(nav_dates, stored, ROLLING_WINDOWS, _cfg.ROLLING_WINDOW_COVERAGE_TOLERANCE_DAYS,
                                                  _cfg.P3_FUND_NAV_MIN_COVERAGE, _cfg.P3_FUND_NAV_MAX_GAP_RUN_MONTHS,
                                                  closed_month=_cfg.TRAILING_WINDOW_CLOSED_MONTH_ENABLED)
    run.record_applicability("ROLLING_COVERAGE", len(stored), 0 if violations is None else len(violations))
    finding = _rolling_coverage_finding(violations, len(stored))
    if finding:
        run.findings.append(finding)


def _timeseries_coverage_finding(violations: pd.DataFrame, n_checked: int) -> "dict | None":
    """The TIMESERIES_WINDOW_COVERAGE finding (FND-0443), None when no stored point is older than its NAV supports. One definition for the run and for its liveness canary."""
    if violations is None or violations.empty:
        return None
    n_pairs, n_funds = len(violations), violations["isin"].nunique()
    by_window = violations.groupby("window").size().to_dict()
    return {
        "block": "BLOCK5", "rule_id": "TIMESERIES_WINDOW_COVERAGE", "rule_class": "HARD_INVARIANT", "severity": "ALARM",
        "group_key": "TIMESERIES_WINDOW_COVERAGE", "value": None, "reference_value": None, "threshold": None,
        "distance": float(n_pairs),
        "evidence": f"{n_pairs}/{n_checked} (fund, rolling window) series start with a point the fund's NAV history does not cover ({n_funds} funds): {by_window}",
        "violating_isins": tuple(sorted(violations["isin"].unique())),
        "root_cause_candidate": "Partial-window points left in fund_metric_timeseries (FND-0443: the prune must receive the windows the coverage rule rejects), or a writer that skips the rule",
    }


def _run_timeseries_coverage(run: "AuditRun", conn: "psycopg.Connection", isins: Sequence[str] | None = None, universe: "set | None" = None) -> None:
    """TIMESERIES_WINDOW_COVERAGE on the stored rolling `return_ann` series. Applied only while ROLLING_UNCOVERED_PRUNE_ENABLED is ON: until then the leftovers are the known
    state (FND-0443) and a hard finding would only repeat it."""
    import shared.config as _cfg
    if not getattr(_cfg, "ROLLING_UNCOVERED_PRUNE_ENABLED", False):
        run.skip("TIMESERIES_WINDOW_COVERAGE", KIND_NOT_APPLICABLE, "TIMESERIES_WINDOW_COVERAGE: ROLLING_UNCOVERED_PRUNE_ENABLED is OFF (FND-0443 cleanup not ordered yet)")
        return
    scope = list(isins) if isins else None
    points = conn.execute(
        "SELECT isin, window_label, MIN(date) FROM fund_metric_timeseries WHERE metric = 'return_ann' AND window_label = ANY(%s) "
        "AND (%s::text[] IS NULL OR isin = ANY(%s::text[])) GROUP BY isin, window_label", (list(ROLLING_WINDOWS), scope, scope)).fetchall()
    if universe is not None:
        points = [p for p in points if p[0] in universe]
    if not points:
        run.skip("TIMESERIES_WINDOW_COVERAGE", KIND_NOT_APPLICABLE, "TIMESERIES_WINDOW_COVERAGE: no stored rolling time series")
        return
    first_nav = {r[0]: r[1] for r in conn.execute(
        "SELECT isin, MIN(date) FROM fund_nav_monthly WHERE (%s::text[] IS NULL OR isin = ANY(%s::text[])) GROUP BY isin", (scope, scope)).fetchall()}
    stored = pd.DataFrame([tuple(r) for r in points], columns=["isin", "window", "first_point"])
    violations = wcov.timeseries_coverage_violations(first_nav, stored, ROLLING_WINDOWS, _cfg.ROLLING_WINDOW_COVERAGE_TOLERANCE_DAYS,
                                                     closed_month=_cfg.TRAILING_WINDOW_CLOSED_MONTH_ENABLED)
    run.record_applicability("TIMESERIES_WINDOW_COVERAGE", len(stored), 0 if violations is None else len(violations))
    finding = _timeseries_coverage_finding(violations, len(stored))
    if finding:
        run.findings.append(finding)


def _run_timeseries_integrity(
    run: "AuditRun", conn: "psycopg.Connection", isins: Sequence[str] | None = None, universe: "set | None" = None,
) -> None:
    """Function #11 (gap #11, wired 2026-09-15) over each (metric, window)
    combo already scoped by _SCALAR_TIMESERIES_METRICS/_WINDOWS.

    NOT implemented via shared.statistical_audit.timeseries.
    check_timeseries_integrity() -- that function needs a full row-level
    DataFrame (isin, date, ...) per series, which on this table (32M+ rows)
    measured >10 minutes for a single (metric, window) combo, let alone all
    25. This instead pulls one aggregate row per (isin, real_flag) --
    MIN(date), MAX(date), COUNT(DISTINCT date), COUNT(*) -- and derives gap/
    duplicate counts from those four numbers (measured ~1s per combo,
    ~25s total). check_timeseries_integrity itself stays correct and tested
    for smaller-scale or ad-hoc callers; this is a deliberate, size-driven
    reimplementation of the same two checks for this one high-volume table.

    Gaps are per-series (each fund's own [min_date, max_date] span), never a
    universe-wide calendar -- a short or recently-launched fund is never
    penalized for months that simply predate its own history.
    """
    isin_filter, isin_params = _isin_filter(conn, isins, "isin")
    summary_query = _sql(conn, _TS_SERIES_SUMMARY_QUERY, isin_filter=isin_filter)
    dup_applicable = dup_violating = 0           # D1 (FND-0392): series examined / series with n_rows > n_distinct_dates, over every (metric, window)
    series_isins: set = set()                    # FND-0467 L-8: the funds that have rolling series at all
    for metric in _SCALAR_TIMESERIES_METRICS:
        by_window: dict = {window: [] for window in _SCALAR_TIMESERIES_WINDOWS}       # FND-0473: one read per metric, split by window
        for row in conn.execute(summary_query, (MIN_NAV_ROWS, metric, list(_SCALAR_TIMESERIES_WINDOWS), *isin_params)).fetchall():
            row = tuple(row)
            by_window.setdefault(row[8], []).append(row[:8])
        for window in _SCALAR_TIMESERIES_WINDOWS:
            rows = by_window[window]
            if universe is not None:
                rows = [row for row in rows if row[0] in universe]
            if not rows:
                run.skip("TIMESERIES_INTEGRITY", KIND_EMPTY, f"BLOCK5/6 TIMESERIES_INTEGRITY {metric}/{window}: no timeseries rows")
                continue
            group_key = f"{metric}|{window}"

            # PK (isin, metric, window, date, real_flag) makes n_rows > n_dates
            # structurally impossible for a fixed (metric, window) -- this is
            # a paranoia check for a schema/migration defect, not a data issue.
            n_dup_series = sum(1 for row in rows if row[5] > row[4])
            dup_applicable += len(rows)
            dup_violating += n_dup_series
            dup_finding = _timeseries_duplicate_finding(rows, group_key)
            if dup_finding is not None:
                run.findings.append(dup_finding)

            series_isins.update(row[0] for row in rows)
            n_series_with_gaps = 0
            n_gap_months = 0
            n_null_batch_total = 0
            n_below_min_obs_total = 0
            gap_isins: set = set()
            below_isins: set = set()
            for _isin, _rf, min_d, max_d, n_dates, _n_rows, n_null_batch, n_below_min_obs in rows:
                expected = _month_span(min_d, max_d)
                gap = expected - n_dates
                if gap > 0:
                    n_series_with_gaps += 1
                    n_gap_months += gap
                    gap_isins.add(_isin)
                n_null_batch_total += n_null_batch
                n_below_min_obs_total += n_below_min_obs
                if n_below_min_obs:
                    below_isins.add(_isin)
            n_rows_total = sum(row[5] for row in rows)
            run.record_applicability("TIMESERIES_GAP", len(rows), n_series_with_gaps)
            run.record_applicability("TIMESERIES_NULL_PROVENANCE", n_rows_total, n_null_batch_total)
            run.record_applicability("TIMESERIES_BELOW_MIN_OBS", n_rows_total, n_below_min_obs_total)
            if n_series_with_gaps:
                run.findings.append({
                    "block": "BLOCK4", "rule_id": "TIMESERIES_GAP",
                    "rule_class": "STATISTICAL_ANOMALY", "severity": "WARN",
                    "group_key": group_key, "value": None, "reference_value": None, "threshold": None,
                    "distance": float(n_gap_months),
                    "evidence": f"{n_gap_months} missing months across {n_series_with_gaps}/{len(rows)} "
                                f"series (within each series' own [min,max] history -- "
                                f"not vs. a universe calendar)",
                    "violating_isins": tuple(sorted(gap_isins)),     # FND-0262 / FND-0173: the triage needs the funds, not a count
                    "root_cause_candidate": "Skipped month in a fund's own rolling-metric "
                                             "history (a genuine hole, not a short/new fund)",
                })

            # B2/FND-0124 (2026-09-28): the two P2 Block 6 provenance checks the skill mandates.
            if n_null_batch_total:
                run.findings.append({
                    "block": "BLOCK6", "rule_id": "TIMESERIES_NULL_PROVENANCE",
                    "rule_class": "STATISTICAL_ANOMALY", "severity": "INFO",
                    "group_key": group_key, "value": None, "reference_value": None, "threshold": None,
                    "distance": float(n_null_batch_total),
                    "evidence": f"{n_null_batch_total} rows have batch_id IS NULL -- a NULL means the row "
                                f"predates the v26 audit columns (first-insert provenance; INSERT OR IGNORE "
                                f"preserves it)",
                    "root_cause_candidate": "Row written before the v26 batch_id/algorithm_version columns "
                                             "existed",
                })
            if n_below_min_obs_total:
                run.findings.append({
                    "block": "BLOCK6", "rule_id": "TIMESERIES_BELOW_MIN_OBS",
                    "rule_class": "STATISTICAL_ANOMALY", "severity": "WARN",
                    "group_key": group_key, "value": None, "reference_value": None,
                    "threshold": MIN_NAV_ROWS, "distance": float(n_below_min_obs_total),
                    "violating_isins": tuple(sorted(below_isins)),          # FND-0467 D-08
                    "evidence": f"{n_below_min_obs_total} rows have a non-NULL value with "
                                f"source_rows < {MIN_NAV_ROWS} (the min-obs floor compute_rolling_rows() "
                                f"uses today -- historical rows written under an earlier, lower floor are "
                                f"a plausible non-defect explanation, not just a current bug)",
                    "root_cause_candidate": "A value was written despite insufficient observations for "
                                             "that window, or MIN_NAV_ROWS was raised after these rows "
                                             "were written",
                })
    if dup_applicable:
        run.record_applicability("TIMESERIES_DUPLICATE", dup_applicable, dup_violating)
    run.populations["with_rolling_series"] = len(series_isins)


_FACTSHEET_VOL_QUERY = ("SELECT DISTINCT ON (isin) isin, volatility AS factsheet_volatility FROM silver.fund_factsheet_profile"
                        " WHERE distributor = 'DB' AND currency = 'EUR' AND volatility IS NOT NULL ORDER BY isin, as_of DESC")


def _with_factsheet_volatility(run: "AuditRun", conn: "psycopg.Connection", wide: pd.DataFrame) -> pd.DataFrame:
    """FND-0476: add `factsheet_volatility` (%), the 3-year volatility DB's latest factsheet prints for a EUR class, on the rolling_3y /
    nominal / v1 rows only; NaN on every other row (undecidable for FACTSHEET_VOL_AGREES, never a violation). P2 measures in EUR
    (apply_eur_view_frame), the factsheet in the class currency, so only EUR classes are compared. The column is ALWAYS added, so the
    rule runs (n_applicable 0 when there is nothing to compare) instead of being a MISSING skip that would make the run INCOMPLETE; an
    absent profile table (before scripts/mig/fondos/migrate_factsheet_fields.py --apply) is a NOT_APPLICABLE skip."""
    wide = wide.copy()
    wide["factsheet_volatility"] = float("nan")
    if wide.empty or "horizon" not in wide.columns:
        return wide
    if not conn.execute("SELECT to_regclass('silver.fund_factsheet_profile') IS NOT NULL").fetchone()[0]:
        run.skip("FACTSHEET_VOLATILITY", KIND_NOT_APPLICABLE,
                 "BLOCK5 FACTSHEET_VOL_AGREES: silver.fund_factsheet_profile absent (an optional external source)")
        return wide
    fv = _df(conn, _FACTSHEET_VOL_QUERY)
    if fv.empty:
        return wide
    on_key = (wide["horizon"] == "rolling_3y") & (wide["real_flag"].astype(int) == 0) & (wide["metric_version"] == "v1")
    vol = wide["isin"].map(fv.set_index("isin")["factsheet_volatility"].astype(float))
    wide["factsheet_volatility"] = vol.where(on_key)
    return wide


def _periodic_return_variance(conn: "psycopg.Connection", isins: list[str]) -> pd.DataFrame:
    """Per-ISIN sample variance (ddof=1) of monthly simple returns, derived
    directly from fund_nav_monthly -- NOT from vol_ann, which would make
    FROZEN_NAV_ZERO_VOL circular and vacuously true (P1.1, 2026-09-15).

    Returns one row per isin; the caller merges on isin only (not
    horizon/metric_version) since this is a property of the NAV series
    itself, broadcasting the same value across all of that isin's rows.
    """
    if not isins:
        return pd.DataFrame(columns=["isin", "periodic_return_variance"])
    placeholders = ",".join(_ph(conn) for _ in isins)
    nav_df = _df(
        conn,
        f"""SELECT ISIN AS isin, Date AS date, NAV AS nav FROM fund_nav_monthly
            WHERE ISIN IN ({placeholders}) ORDER BY ISIN, Date""",
        isins,
    )
    nav_df = apply_eur_view_frame(conn, nav_df)   # FND-0243: the same EUR NAV vol_ann was computed on
    if nav_df.empty:
        return pd.DataFrame(columns=["isin", "periodic_return_variance"])
    variances = (
        nav_df.groupby("isin")["nav"]
        .apply(lambda s: s.pct_change().var(ddof=1))
        .rename("periodic_return_variance")
        .reset_index()
    )
    return variances


_P2_METRICS_COLS = (
    "isin", "metric", "horizon", "value", "real_flag", "metric_version", "batch_id", "Fund_Nature", "source_rows", "algorithm_version",
)


_POINT_OR_SATURATING_METRICS = frozenset({"worst_month", "max_dd", "sortino"})


# FND-0252 (owner decision 2026-10-11): REAL_EQUALS_NOMINAL for a RATIO metric over a short crisis window. Sharpe = excess return / vol and the
# deflator moves both together, so real ~= nominal happens with the deflator fully applied. Measured on the live universe (28,522 stored
# sharpe pairs): the 13 rows that tripped the rule are all crisis_2008 / crisis_2022, their real return is 0.5-6.7 pp below nominal and their
# vol differs; the |real - nominal| counts grow in proportion to the tolerance with no spike at zero (5 / 18 / 39 / 156 / 564 / 2,051 under
# 1e-4 / 1e-3 / 3e-3 / 1e-2 / 3e-2 / 1e-1). The rule keeps its power on every other horizon, and an unapplied deflator on a crisis window is
# still caught by REAL_EQUALS_NOMINAL_return_ann, DEFLATION_ORDER and WINDOW_FISHER_IDENTITY (all level metrics, untouched).
_RATIO_CRISIS_EXEMPT_METRICS = frozenset({"sharpe"})
_CRISIS_HORIZON_PREFIX = "crisis_"


def _drop_crisis_ratio_rows(metric: str, pivot: pd.DataFrame) -> pd.DataFrame:
    """`pivot` without its crisis_* horizon rows when `metric` is a ratio the rule has no power for there (FND-0252); else unchanged."""
    if metric not in _RATIO_CRISIS_EXEMPT_METRICS or "horizon" not in pivot.columns:
        return pivot
    return pivot[~pivot["horizon"].astype(str).str.startswith(_CRISIS_HORIZON_PREFIX)]


def _deflation_meaningful(metric: str) -> bool:
    """REAL_EQUALS_NOMINAL (A3, FND-0121, 2026-09-28) only means anything for a metric whose raw
    value scales with a uniform per-run deflator (one ES-CPI scalar applied to every fund).
    Guards against a real, empirically-confirmed false-positive class (live 3-ISIN smoke test,
    2026-09-28): count/fraction/rank statistics are UNCHANGED by a uniform deflator by
    construction -- real==nominal there is guaranteed, not a defect, the exact reason
    VOL_ANN_EQUALS_SRRI_VOL was retired. drawdown_duration (count) and pct_*_months (bounded_unit,
    sign-of-return-derived) are excluded by statistical_type; *_zscore_cat/*_pctile_cat
    (rolling_stats.py) are cross-sectional standardized statistics -- a z-score or percentile
    rank is exactly invariant to scaling every peer's raw value by the same constant, regardless
    of the underlying metric's own statistical_type (return_ann_zscore_cat inherits return_ann's
    continuous_signed type via catalog_metrics.py's regime-suffix prefix match, so the suffix
    check must be independent of, not folded into, the type filter).

    FND-0174 (2026-10-01) added two more classes, both found because a 40-ISIN sample audit
    returned RC=1 on six BLOCK2 findings (BLOCK2 blocks unconditionally), and both measured
    rather than assumed:
      * any *_pctile_* rank statistic -- including *_pctile_self (rank within the fund's OWN
        history), which the cross-sectional check above missed. All 98 interior real==nominal
        pairs on the sample were EXACT rank ties (|diff| == 0.0): a rank is unchanged whenever
        deflation does not reorder it.
      * dispersion statistics (vol_*, *volatility*). A smooth deflator barely moves a standard
        deviation, so "real must visibly differ from nominal" has no power for them: an
        independent recomputation from raw NAV + CPI reproduced the stored REAL vol_ann to 1e-6
        on 12/12 flagged rows (e.g. real 0.135806 vs nominal 0.135337) -- deflation was applied.
    Deflation correctness stays covered by DEFLATION_ORDER and WINDOW_FISHER_IDENTITY (level-type
    return_ann), neither of which is touched here.

    FND-0234 (2026-10-07) added the last class: metrics whose real-vs-nominal gap is NOT set by the
    window's CPI (the rule's eligibility), so "real must visibly differ" is undecidable from stored
    values. Measured on the live universe (22,440 / 22,315 nominal-real pairs, window CPI > 0.1%):
      * worst_month, max_dd -- POINT / PATH metrics: the gap is ~|value| x the CPI of the one month
        (or the one peak-to-trough episode) that defines them, typically 0.1-0.3% x 10% = 2e-4, below
        the 1e-3 tolerance whatever the window did (1,212 / 236 hits).
      * sortino -- saturates for windows far below the MAR (crisis_2008 / crisis_2022, return -5..-50%):
        sortino ~ -1.2..-2 is nearly insensitive to a CPI shift (31 hits, all with deeply negative return).
    The exact-equality hits among worst_month (506 at <1e-9) are a real but different defect -- the
    month-end CPI alignment of deflate_nav, tracked on its own AP -- and are not decidable here (a
    zero CPI month, 5 of 320, is legitimate), so the production-side test owns it.
    """
    if metric.endswith("_zscore_cat") or "_pctile_" in metric:
        return False
    if metric in _POINT_OR_SATURATING_METRICS:
        return False
    if metric.startswith("vol_") or "volatility" in metric:
        return False
    return get_metric_spec(metric).statistical_type in ("continuous_positive", "continuous_signed")


def _run_reference_boundary_audit(run: "AuditRun", conn: "psycopg.Connection") -> None:
    """FND-0137 Section B, part 1 (Reference Boundary Audit): logs the absolute MIN/MAX date of
    every external macro source (series_inflation per geography, series_macro per
    indicator/geography) as an INFO Block 6 finding. Pure coverage reporting -- a source with a
    late start or an old MAX date is normal (macro data is published with a lag; ES CPI itself
    only starts 2000-01), not itself a defect. Run once per audit, at initialization, so the
    boundaries are visible in every report even when nothing downstream trips on them.
    """
    for geography, min_date, max_date in _df(conn, _sql(conn, _INFLATION_BOUNDARY_QUERY)).itertuples(index=False):
        run.findings.append({
            "block": "BLOCK6", "rule_id": "MACRO_SOURCE_BOUNDARY",
            "rule_class": "STATISTICAL_ANOMALY", "severity": "INFO",
            "group_key": f"series_inflation|{geography}", "value": None, "reference_value": None,
            "threshold": None, "distance": None,
            "evidence": f"coverage [{min_date}, {max_date}]",
            "root_cause_candidate": "Reference boundary, not a defect -- context for any "
                                     "leading/trailing-gap finding below",
        })
    for indicator, geography, min_date, max_date in _df(conn, _sql(conn, _MACRO_BOUNDARY_QUERY)).itertuples(index=False):
        run.findings.append({
            "block": "BLOCK6", "rule_id": "MACRO_SOURCE_BOUNDARY",
            "rule_class": "STATISTICAL_ANOMALY", "severity": "INFO",
            "group_key": f"series_macro|{indicator}|{geography}", "value": None,
            "reference_value": None, "threshold": None, "distance": None,
            "evidence": f"coverage [{min_date}, {max_date}]",
            "root_cause_candidate": "Reference boundary, not a defect -- context for any "
                                     "leading/trailing-gap finding below",
        })


def _run_orphaned_asset_check(
    run: "AuditRun", conn: "psycopg.Connection", isins: Sequence[str] | None = None,
) -> None:
    """FND-0137 Section B, part 2 (Orphaned Asset Identification): funds whose NAV lifespan
    extends beyond the ES CPI series' own coverage on either edge. INFO only, by design --
    Section A's WINDOW_FISHER_IDENTITY/WINDOW_DEFLATION_STRICT already verify, ROW BY ROW, that
    the degradation for these funds was applied CORRECTLY (deflate_nav()'s leading-gap bfill, or
    a merge_asof(backward) match against the latest known CPI point for a trailing date); this
    finding is coverage context, not a second correctness check on the same funds.

    Named CPI_COVERAGE_LEADING_GAP / CPI_COVERAGE_TRAILING_GAP to distinguish the two edges:
    leading (NAV starts before CPI coverage -- the FND-0114 population, 275/2953 live ISINs)
    needs the leading-gap bfill; trailing (NAV outlives the latest known CPI point, normal
    operational lag between NAV and CPI publication) needs no fill at all -- merge_asof(backward)
    naturally reuses the latest known value, which is correct behaviour, not a gap.
    """
    isin_filter, isin_params = _isin_filter(conn, isins, "n.ISIN")
    lifespan = _df(conn, _sql(conn, _NAV_LIFESPAN_QUERY, isin_filter=isin_filter), isin_params)
    if lifespan.empty:
        run.skip("CPI_COVERAGE", KIND_EMPTY, "BLOCK6 CPI_COVERAGE_LEADING_GAP/CPI_COVERAGE_TRAILING_GAP: no NAV rows")
        return

    ipc_bounds = _df(conn, _sql(conn, _INFLATION_BOUNDARY_QUERY))
    es_bounds = ipc_bounds[ipc_bounds["geography"] == "ES"]
    if es_bounds.empty:
        run.skip("CPI_COVERAGE", KIND_MISSING, "BLOCK6 CPI_COVERAGE_LEADING_GAP/CPI_COVERAGE_TRAILING_GAP: no ES CPI coverage")
        return
    ipc_min, ipc_max = es_bounds.iloc[0][["min_date", "max_date"]]

    lifespan["min_date"] = pd.to_datetime(lifespan["min_date"])
    lifespan["max_date"] = pd.to_datetime(lifespan["max_date"])
    leading = lifespan[lifespan["min_date"] < pd.Timestamp(ipc_min)]
    trailing = lifespan[lifespan["max_date"] > pd.Timestamp(ipc_max)]
    run.populations["with_nav"] = len(lifespan)                                    # FND-0467 L-8
    run.record_applicability("CPI_COVERAGE_LEADING_GAP", len(lifespan), len(leading))
    run.record_applicability("CPI_COVERAGE_TRAILING_GAP", len(lifespan), len(trailing))

    if not leading.empty:
        run.findings.append({
            "block": "BLOCK6", "rule_id": "CPI_COVERAGE_LEADING_GAP",
            "rule_class": "STATISTICAL_ANOMALY", "severity": "INFO",
            "group_key": "CPI_COVERAGE_LEADING_GAP", "value": None, "reference_value": None,
            "threshold": None, "distance": float(len(leading)),
            "evidence": f"{len(leading)}/{len(lifespan)} ISINs' NAV history starts before ES CPI "
                        f"coverage ({ipc_min}) -- deflate_nav()'s leading-gap bfill applies; "
                        f"verify row-by-row correctness via WINDOW_FISHER_IDENTITY (Section A), "
                        f"not here",
            "root_cause_candidate": "Expected degradation for a fund older than ES CPI coverage, "
                                     "not itself a defect",
            "violating_isins": tuple(sorted(leading["isin"].tolist())),
        })
    if not trailing.empty:
        run.findings.append({
            "block": "BLOCK6", "rule_id": "CPI_COVERAGE_TRAILING_GAP",
            "rule_class": "STATISTICAL_ANOMALY", "severity": "INFO",
            "group_key": "CPI_COVERAGE_TRAILING_GAP", "value": None, "reference_value": None,
            "threshold": None, "distance": float(len(trailing)),
            "evidence": f"{len(trailing)}/{len(lifespan)} ISINs' NAV history extends past the "
                        f"latest known ES CPI point ({ipc_max}) -- normal NAV-vs-CPI publication "
                        f"lag; deflator for those recent dates is carried forward flat via "
                        f"merge_asof(backward), not a gap needing a fill",
            "root_cause_candidate": "Normal operational lag between NAV and macro-source "
                                     "publication, not a defect",
            "violating_isins": tuple(sorted(trailing["isin"].tolist())),
        })


def _run_algorithm_version_uniformity(run: "AuditRun", conn, isins=None, loader=None) -> None:
    """ALGORITHM_VERSION_UNIFORMITY (FND-0262, decision D4 'algorithm drift'): at least P3_MIN_UNIFORM_METRICS_SHARE of the active funds
    carry their metrics on ONE CALC_VERSION -- metrics of different versions are not comparable (peer percentiles, momentum rank, the P3
    score mix them). The SAME rule and threshold as the P3 freshness gate (proyecto3/src/data_freshness.uniformity_check, P#11), read by
    the same loader. MAJOR (PLAUSIBILITY): the freshness gate already refuses a build on it; the audit records it with the run.
    Universe-level, so a --isin sample run does not evaluate it. `loader` is injectable for the tests."""
    if isins:
        run.skip("ALGORITHM_VERSION_UNIFORMITY", KIND_NOT_APPLICABLE,
                 "BLOCK6 ALGORITHM_VERSION_UNIFORMITY: a universe-level check, not evaluated on an --isin sample")
        return
    from proyecto3.src.data_freshness import load_freshness_inputs, uniformity_check
    try:
        with _optional_read(conn):
            _nav, _harvest, versions = (loader or load_freshness_inputs)(conn)
    except Exception as exc:                                     # noqa: BLE001 -- an unreadable input is a missing check, not a pass
        run.skip("ALGORITHM_VERSION_UNIFORMITY", KIND_MISSING,
                 f"BLOCK6 ALGORITHM_VERSION_UNIFORMITY: metric versions not readable ({type(exc).__name__})")
        return
    if not [v for v in versions if v is not None]:
        run.skip("ALGORITHM_VERSION_UNIFORMITY", KIND_EMPTY, "BLOCK6 ALGORITHM_VERSION_UNIFORMITY: no return_ann metrics for the active universe")
        return
    check = uniformity_check(list(versions), P3_MIN_UNIFORM_METRICS_SHARE)
    run.record_applicability("ALGORITHM_VERSION_UNIFORMITY", 1, 0 if check.ok else 1)
    if not check.ok:
        run.findings.append({
            "block": "BLOCK6", "rule_id": "ALGORITHM_VERSION_UNIFORMITY", "rule_class": "PLAUSIBILITY", "severity": "WARN",
            "group_key": "metrics_calc_version", "value": None, "reference_value": P3_MIN_UNIFORM_METRICS_SHARE,
            "threshold": P3_MIN_UNIFORM_METRICS_SHARE, "distance": None, "evidence": check.detail,
            "root_cause_candidate": "Partial refresh after a CALC_VERSION bump (or funds frozen out of the last recompute)",
        })


def _run_beta_orphan_check(run: "AuditRun", long_df: pd.DataFrame) -> None:
    """Block 6 (P2, B2/FND-0124, 2026-09-28): flags beta_* rows whose batch_id is not internally
    consistent -- either the beta_* group itself spans more than one batch_id for the same
    (isin, horizon, metric_version), or it diverges from macro_r2's batch_id there.
    replace_beta_set() (proyecto2/src/writers/metrics_writer.py) writes every beta_*/macro_r2/
    energy_sensitivity_pct/hy_spread_sensitivity_pct row of one OLS step in a single atomic
    DELETE+INSERT stamped with one batch_id -- divergence is structurally impossible for a
    healthy write, so any hit here is a genuine defect (an interrupted/partial write, or rows
    surviving from a superseded OLS run).

    Deliberately NOT compared against "the fund's latest P2 run batch": control.fund_metric_state
    carries no batch_id, and OLS is quarter-cached (last_ols_quarter) rather than recomputed every
    run, so that comparison would false-positive on every fund whose OLS legitimately didn't
    recompute this cycle.
    """
    if "batch_id" not in long_df.columns:
        run.skip("BETA_ORPHAN_BATCH", KIND_MISSING, "BLOCK6 BETA_ORPHAN_BATCH: batch_id not present in the queried frame")
        return

    join_keys = ["isin", "horizon", "metric_version"]
    beta = long_df[long_df["metric"].str.startswith("beta_")]
    if beta.empty:
        run.skip("BETA_ORPHAN_BATCH", KIND_EMPTY, "BLOCK6 BETA_ORPHAN_BATCH: no beta_* rows in this population")
        return

    split = beta.groupby(join_keys)["batch_id"].nunique(dropna=False) > 1
    n_internal = int(split.sum())

    macro_r2 = long_df[long_df["metric"] == "macro_r2"][join_keys + ["batch_id"]].rename(
        columns={"batch_id": "macro_r2_batch_id"})
    beta_batch = beta.groupby(join_keys)["batch_id"].first().reset_index()
    cross = beta_batch.merge(macro_r2, on=join_keys, how="inner")
    # FND-0467 D-04: pandas says None != None, so two rows without a batch id counted as diverging (a false hard finding)
    diverging = cross["batch_id"].ne(cross["macro_r2_batch_id"]) & ~(cross["batch_id"].isna() & cross["macro_r2_batch_id"].isna())
    n_cross = int(diverging.sum())
    # FND-0262: a CRITICAL finding names its funds (the promotion gate places it on, or off, the scenario)
    orphan_isins = tuple(sorted(set(split[split].index.get_level_values("isin")) | set(cross.loc[diverging, "isin"])))

    n_total = n_internal + n_cross
    flagged_groups = set(split[split].index) | set(map(tuple, cross.loc[diverging, join_keys].itertuples(index=False)))
    run.record_applicability("BETA_ORPHAN_BATCH", len(split), len(flagged_groups))
    if n_total:
        run.findings.append({
            "block": "BLOCK6", "rule_id": "BETA_ORPHAN_BATCH",
            "rule_class": "HARD_INVARIANT", "severity": "ALARM", "group_key": "BETA_ORPHAN_BATCH",
            "value": None, "reference_value": None, "threshold": None,
            "distance": float(n_total),
            "evidence": f"{n_internal} (isin,horizon,metric_version) groups have beta_* rows spanning "
                        f"more than one batch_id; {n_cross} groups have a beta_* batch_id diverging from "
                        f"macro_r2's -- replace_beta_set() writes both atomically, so this is structurally "
                        f"impossible for a healthy write",
            "violating_isins": orphan_isins,
            "root_cause_candidate": "Interrupted/partial OLS write, or beta_* rows surviving from a "
                                     "superseded run",
        })


def _identity_finding(rule, result, evidence_suffix: str = "") -> "dict | None":
    """The BLOCK2 finding of one cross-value identity (same-group pair or real == nominal) from its compare_pairs result, None when it did
    not trigger. One definition for the run and for its liveness canary."""
    if not result.triggered:
        return None
    return {
        "block": "BLOCK2", "rule_id": rule.rule_id, "rule_class": "STATISTICAL_ANOMALY",
        "severity": rule.severity, "group_key": rule.rule_id,
        "value": None, "reference_value": None, "threshold": rule.tolerance,
        "distance": float(result.n_matches),
        "evidence": f"{result.n_matches}/{result.n_eligible} eligible rows within tolerance{evidence_suffix}",
        "violating_isins": _isins_of(result.matched_rows),
        "root_cause_candidate": rule.diagnosis,
    }


def _scalar_compare(metric: str, window: str, merged: pd.DataFrame):
    """(rule, result) of SCALAR_EQUALS_TIMESERIES for one (metric, window)."""
    rule = replace(P2_PAIRS["SCALAR_EQUALS_TIMESERIES"], rule_id=f"SCALAR_EQUALS_TIMESERIES_{metric}_{window}")
    return rule, compare_pairs(merged, "scalar_value", "ts_value", rule)


def _scalar_vs_timeseries_finding(metric: str, window: str, merged: pd.DataFrame) -> "dict | None":
    """The SCALAR_EQUALS_TIMESERIES_<metric>_<window> finding for one (metric, window), or None. `merged` holds `scalar_value` (fund_metrics)
    and `ts_value` (latest fund_metric_timeseries snapshot) per fund. Some divergence is expected from ordinary calc-timing lag between the
    two write paths (fund_metrics is replaced fresh each run; fund_metric_timeseries is append-only per new date), so the finding needs the
    same n >= min_matches significance as the rest of the catalogue, not a zero-tolerance count. Pure (extracted for its cases, FND-0262)."""
    rule, result = _scalar_compare(metric, window, merged)
    rule_id = rule.rule_id
    n_divergent = result.n_eligible - result.n_matches
    if n_divergent < rule.min_matches:
        return None
    return {
        "block": "BLOCK2", "rule_id": rule_id, "rule_class": "STATISTICAL_ANOMALY",
        "severity": "WARN", "group_key": f"{metric}|{window}",
        "value": None, "reference_value": None, "threshold": rule.tolerance,
        "distance": float(n_divergent),
        "evidence": f"{n_divergent}/{result.n_eligible} funds diverge between "
                    f"fund_metrics scalar and latest fund_metric_timeseries snapshot",
        "violating_isins": _isins_of(result.unmatched_rows),
        "root_cause_candidate": P2_PAIRS["SCALAR_EQUALS_TIMESERIES"].diagnosis,
    }


# FND-0467 E1 (owner decision 2026-11-28, shadow first): the finding still needs min_matches divergent funds, but every smaller divergence is
# printed and recorded. The floor moves to 1 (a one-off commit) once this many FULL runs in a row show none: an uncovered hard defect on any
# fund refuses every promotion with no override, so the floor is tightened on evidence.
SCALAR_FLOOR_CLEAN_RUNS = 3
_SCALAR_RULE_PREFIX = "SCALAR_EQUALS_TIMESERIES_"


def _record_scalar_floor(run: "AuditRun", metric: str, window: str, merged: pd.DataFrame) -> None:
    rule, result = _scalar_compare(metric, window, merged)
    n_divergent = result.n_eligible - result.n_matches
    run.record_applicability(rule.rule_id, result.n_eligible, n_divergent)
    if 0 < n_divergent < rule.min_matches:
        run.scalar_subfloor.append({"rule_id": rule.rule_id, "n_divergent": n_divergent, "isins": list(_isins_of(result.unmatched_rows))})


def _scalar_clean_streak(statistics, history: pd.DataFrame, run_id: str) -> int:
    """How many FULL runs in a row, this one first, had no fund diverging in any SCALAR_EQUALS_TIMESERIES combination. A run that stored no
    such rule ends the streak: absence of evidence is not a clean run. Pure."""
    current = [stats for population, key, stats, _n in statistics if population == APPLICABILITY_POPULATION and str(key).startswith(_SCALAR_RULE_PREFIX)]
    if not current or any(stats["n_violating"] for stats in current):
        return 0
    streak = 1
    previous = history[history["run_id"] != run_id] if len(history) else history
    for stored_id in previous["run_id"].drop_duplicates() if len(previous) else []:
        rows = previous[(previous["run_id"] == stored_id) & previous["rule_id"].astype(str).str.startswith(_SCALAR_RULE_PREFIX)]
        if rows.empty or (pd.to_numeric(rows["n_violating"], errors="coerce").fillna(1) > 0).any():
            break
        streak += 1
    return streak


def _apply_scalar_floor_streak(conn: "psycopg.Connection", run: "AuditRun", run_id: str) -> None:
    if run.domain != "p2_metrics":
        return
    try:
        with _optional_read(conn):
            history = load_applicability_history(conn, run.domain, runs=SCALAR_FLOOR_CLEAN_RUNS)
    except Exception as exc:                                     # noqa: BLE001 -- information only
        print(f"[scalar-floor] history not readable ({type(exc).__name__}): streak not computed", file=sys.stderr)
        return
    run.scalar_clean_streak = _scalar_clean_streak(run.statistics, history, run_id)


def _emit_snapshot_held_out_finding(run: "AuditRun") -> None:
    """B3 (FND-0125, 2026-09-28): one aggregate INFO finding covering every ISIN the snapshot
    staleness gate held out across all (metric, window) combos -- not one finding per combo,
    which would be 25 near-duplicate lines for the same underlying stale funds. No-op when
    run.snapshot_held_out is empty (the common case)."""
    if not run.snapshot_held_out:
        return
    run.findings.append({
        "block": "BLOCK1", "rule_id": "SNAPSHOT_HELD_OUT",
        "rule_class": "STATISTICAL_ANOMALY", "severity": "INFO", "group_key": "SNAPSHOT_HELD_OUT",
        "value": None, "reference_value": None, "threshold": SNAPSHOT_MAX_SPREAD_DAYS,
        "distance": float(len(run.snapshot_held_out)),
        # FND-0251: persisted per ISIN (audit_finding_isin) so the promotion gate knows WHICH scenario funds the cross-sectional
        # blocks never looked at; the count above is its consistency check (coverage UNKNOWN when they disagree).
        "violating_isins": tuple(sorted(run.snapshot_held_out)),
        "evidence": f"{len(run.snapshot_held_out)} distinct ISINs held out of cross-sectional "
                    f"timeseries blocks (beyond {SNAPSHOT_MAX_SPREAD_DAYS} calendar days of their "
                    f"slice's max date); max observed spread {run.snapshot_max_spread_days:.0f} days",
        "root_cause_candidate": "Settlement lag or stale NAV for these funds relative to the universe",
    })


def _alerts_are_stale(max_alert_date, max_calc_date) -> bool:
    """B5 (FND-0127, 2026-09-28): the alert engine has not run since the last P2 recompute for
    this population when its latest detected_at predates the latest fund_metrics.calculation_date.
    Pure comparison, factored out of _run_alert_reconciliation() for testability without a DB.
    `max_alert_date` is a pandas Timestamp (or NaT); `max_calc_date` a datetime.date (or None).
    """
    if max_calc_date is None or pd.isna(max_alert_date):
        return False
    return max_alert_date.date() < max_calc_date


def _current_alerts(alerts_df: pd.DataFrame) -> tuple:
    """({(isin, metric, window): level} of the alerts that corroborate something, counters). A row corroborates when its level is WARN or ALARM
    and it is not older than the calculation of the metric it was raised on (no such metric row = not current). Pure."""
    counts = {"alerts_total": len(alerts_df), "alerts_ok_ignored": 0, "alerts_stale_discarded": 0, "findings_also_alerted": 0}
    current: dict = {}
    for row in alerts_df.itertuples(index=False):
        if row.level not in ALERT_LEVELS:
            counts["alerts_ok_ignored"] += 1
            continue
        if pd.isna(row.calculation_date) or pd.isna(row.detected_at) or pd.Timestamp(row.detected_at).date() < row.calculation_date:
            counts["alerts_stale_discarded"] += 1
            continue
        current[(row.isin, row.metric, row.alert_window)] = row.level
    return current, counts


def _run_alert_reconciliation(
    run: "AuditRun", conn: "psycopg.Connection", isins: Sequence[str] | None = None,
) -> None:
    """Block 4 <-> fund_metric_alerts reconciliation (function #12, B5/FND-0127; FND-0467 D-02, owner decision E2): the findings the production
    alert engine also raised are ANNOTATED ([also_alerted:LEVEL] in their evidence), never removed. Call this LAST, after every step that can
    add a BLOCK4 finding.

    Freshness gate (_alerts_are_stale): if the alert engine has not run since the last P2 recompute for this population, nothing is annotated.
    Per alert, a row older than its own metric's calculation is ignored as well (_current_alerts).
    """
    alerts_filter, alerts_params = _isin_filter(conn, isins, "a.isin")
    alerts_query = _sql(conn, _ALERTS_QUERY, isin_filter=alerts_filter)
    alerts_df = _restore_case(build_population(conn, alerts_query, alerts_params),
                              ("isin", "metric", "alert_window", "level", "detected_at", "calculation_date"))
    if alerts_df.empty:
        run.skip("ALERT_RECONCILIATION", KIND_EMPTY, "BLOCK4 ALERT_RECONCILIATION: no fund_metric_alerts rows for this population")
        return

    calc_filter, calc_params = _isin_filter(conn, isins, "m.ISIN")
    calc_query = _MAX_CALC_DATE_QUERY.replace("{isin_filter}", calc_filter)
    max_calc_date = conn.execute(calc_query, calc_params).fetchone()[0]
    max_alert_date = pd.to_datetime(alerts_df["detected_at"], utc=True).max()

    if _alerts_are_stale(max_alert_date, max_calc_date):
        run.skip(
            "ALERT_RECONCILIATION", KIND_NOT_APPLICABLE,
            f"BLOCK4 ALERT_RECONCILIATION: alerts stale (latest detected_at {max_alert_date.date()} < "
            f"latest fund_metrics.calculation_date {max_calc_date}) -- alert engine has not run since "
            f"the last P2 recompute"
        )
        return

    current, counts = _current_alerts(alerts_df)
    run.findings, counts["findings_also_alerted"] = annotate_with_alerts(run.findings, current)
    run.alert_counts = counts
    if not current:
        run.skip("ALERT_RECONCILIATION", KIND_NOT_APPLICABLE,
                 f"BLOCK4 ALERT_RECONCILIATION: none of the {counts['alerts_total']} alert rows is a current WARN or ALARM")


def run_p2_audit(conn: "psycopg.Connection", isins: Sequence[str] | None = None) -> "AuditRun":
    metrics_filter, metrics_params = _isin_filter(conn, isins, "fm.ISIN")
    metrics_query = _P2_METRICS_QUERY.replace("{isin_filter}", metrics_filter)
    long_df = _restore_case(build_population(conn, metrics_query, metrics_params), _P2_METRICS_COLS)
    # FND-0438 audit 1: the audit judges what P2 last evaluated. A leftover row (older than the last evaluation of its fund and family) is counted, never judged: it belongs to rule c2 of
    # shared/p2_dq_gate.py, and inside a group it would move the distribution the current rows are measured against.
    current = current_mask(long_df, load_run_tokens(conn))
    leftovers = int((~current).sum())
    long_df = long_df[current].drop(columns="algorithm_version").reset_index(drop=True)

    run = AuditRun(domain="p2_metrics")
    run.universe_size = int(long_df["isin"].nunique())
    universe = _universe_isins(conn)
    run.populations = {"universe": len(universe), "with_metrics": run.universe_size, "leftover_rows_not_read": leftovers}

    # FND-0137 Section B: run at initialization so the boundaries are visible in every report,
    # independent of whether anything below trips on them.
    _run_reference_boundary_audit(run, conn)
    _run_orphaned_asset_check(run, conn, isins=isins)

    for keys, group in long_df.groupby(list(_P2_GROUP_KEYS)):
        metric, horizon, real_flag, metric_version = keys
        group_key = f"{metric}|{horizon}|{real_flag}|{metric_version}"
        spec = get_metric_spec(metric)
        series = group["value"]

        _block1(run, group_key, series, len(group), numeric=True, supports_moments=spec.supports_moments,
                high_kurtosis_expected=spec.high_kurtosis_expected)

        if spec.statistical_type in ("continuous_positive", "continuous_signed", "bounded_unit"):
            indexed = series.set_axis(group["isin"])
            for method in ("IQR", "MAD_Z"):
                _block4(run, group_key, indexed, method)

        bound = get_metric_bound(metric)
        if bound is not None:
            _block7(run, group_key, group, "value", bound, horizon_column="horizon")

        if (
            metric in _PEER_METRICS and horizon == _PEER_HORIZON
            and real_flag == _PEER_REAL_FLAG and metric_version == "v1"
        ):
            for nature, peer_group in group.groupby("Fund_Nature"):
                if len(peer_group) < MIN_PEERS:
                    run.skip(
                        "PEER_SEGMENT", KIND_NOT_APPLICABLE,
                        f"BLOCK1/4 PEER:{nature} {group_key}: {len(peer_group)} < MIN_PEERS={MIN_PEERS}"
                    )
                    continue
                peer_key = f"{group_key}|PEER:{nature}"
                peer_series = peer_group["value"]
                _block1(run, group_key, peer_series, len(peer_group),
                        numeric=True, supports_moments=spec.supports_moments,
                        population=f"PEER:{nature}")
                if spec.statistical_type in ("continuous_positive", "continuous_signed", "bounded_unit"):
                    peer_indexed = peer_series.set_axis(peer_group["isin"])
                    for method in ("IQR", "MAD_Z"):
                        _block4(run, peer_key, peer_indexed, method)

    for rule_id, (metric_a, metric_b) in _P2_SAME_GROUP_PAIRS.items():
        rule = P2_PAIRS[rule_id]
        wide = _pivot_two_metrics(long_df, metric_a, metric_b)
        if wide.empty:
            run.skip("P2_PAIR", KIND_EMPTY, f"BLOCK2 {rule_id}: no overlapping rows for {metric_a}/{metric_b}")
            continue
        result = compare_pairs(wide, metric_a, metric_b, rule)
        run.record_applicability(rule.rule_id, result.n_eligible, result.n_matches)
        finding = _identity_finding(rule, result)
        if finding is not None:
            run.findings.append(finding)

    # FND-0234 (2026-10-06): the eligibility of DEFLATION_ORDER and REAL_EQUALS_NOMINAL is the CPI change over each
    # row's OWN window (window_cpi_ann), not today's YoY: a fund whose window sits in a deflationary stretch
    # legitimately has real > nominal (21 funds launched in spring 2008 were an ALARM for that).
    deflation_inputs = _load_deflation_inputs(conn, isins)
    _run_rolling_coverage(run, long_df, deflation_inputs[0])     # FND-0427 (a no-op skip while ROLLING_WINDOW_COVERAGE_ENABLED is OFF)
    scalar_cpi =_scalar_window_cpi_table(long_df, *deflation_inputs)
    cpi_keys = ["isin", "horizon", "metric_version"]
    deflation_frame = _pivot_by_real_flag(long_df, "return_ann")
    if deflation_frame.empty:
        run.skip("DEFLATION_ORDER", KIND_EMPTY, "BLOCK5 DEFLATION_ORDER: no overlapping nominal/real return_ann rows")
    else:
        deflation_frame = deflation_frame.merge(scalar_cpi, on=cpi_keys, how="left")
        if "window_cpi_ann" not in deflation_frame.columns or deflation_frame["window_cpi_ann"].isna().all():
            run.skip("DEFLATION_ORDER", KIND_EMPTY,
                     "BLOCK5 DEFLATION_ORDER / REAL_EQUALS_NOMINAL: no stored window could be located "
                     "against fund_nav_monthly + the ES CPI (undecidable, nothing evaluated)")

    # A3 (FND-0121, 2026-09-28): REAL_EQUALS_NOMINAL generalized from return_ann-only to every
    # metric with both real_flag values present (P2 skill states the rule generically, "same
    # metric"). DEFLATION_ORDER stays return_ann-only above -- ordering isn't a meaningful check
    # for e.g. vol_ann/sharpe. See _deflation_meaningful() for the false-positive guard this needs.
    n_real_nominal_checked = 0
    for metric in sorted(long_df["metric"].unique()):
        if not _deflation_meaningful(metric):
            continue
        pivot = deflation_frame if metric == "return_ann" else _pivot_by_real_flag(long_df, metric)
        if pivot.empty:
            continue
        pivot = _drop_crisis_ratio_rows(metric, pivot)               # FND-0252
        if pivot.empty:
            continue
        if "window_cpi_ann" not in pivot.columns:
            pivot = pivot.merge(scalar_cpi, on=cpi_keys, how="left")
        pivot = _with_deflation_gap(metric, pivot)                    # FND-0467
        n_real_nominal_checked += 1
        rule = replace(P2_PAIRS["REAL_EQUALS_NOMINAL"], rule_id=f"REAL_EQUALS_NOMINAL_{metric}")
        result = compare_pairs(pivot, f"{metric}_nominal", f"{metric}_real", rule)
        run.record_applicability(rule.rule_id, result.n_eligible, result.n_matches)
        gate = (f"expected deflation gap > {2 * IPC_ELIGIBILITY_FLOOR}" if "deflation_gap" in pivot.columns
                else f"window CPI > {IPC_ELIGIBILITY_FLOOR}")
        finding = _identity_finding(rule, result, f" (eligible = {gate})")
        if finding is not None:
            run.findings.append(finding)
    if n_real_nominal_checked == 0:
        run.skip("REAL_EQUALS_NOMINAL", KIND_EMPTY, "BLOCK2 REAL_EQUALS_NOMINAL: no metric has overlapping nominal/real rows")

    for metric in _SCALAR_TIMESERIES_METRICS:
        latest_by_window = _fetch_latest_timeseries_by_window(conn, metric, _SCALAR_TIMESERIES_WINDOWS, isins=isins)   # FND-0473
        for window in _SCALAR_TIMESERIES_WINDOWS:
            ts_raw = latest_by_window[window]
            if not ts_raw.empty:             # before build_snapshot: a fund outside the universe must not set a slice's max date either
                ts_raw = ts_raw[ts_raw["isin"].isin(universe)]
            if ts_raw.empty:
                run.skip("SCALAR_EQUALS_TIMESERIES", KIND_EMPTY, f"BLOCK2 SCALAR_EQUALS_TIMESERIES {metric}/{window}: no timeseries rows")
                continue
            # B3 (FND-0125, 2026-09-28): snapshot staleness/tolerance gate -- both skills mandate
            # holding funds beyond SNAPSHOT_MAX_SPREAD_DAYS of their slice's own max date out of
            # cross-sectional blocks, never silently dropping them. build_snapshot()'s
            # per-(slice_key, entity) latest-row reduction is a no-op here (ts_raw is already one
            # row per (isin, real_flag) from the SQL's own correlated MAX(date)); this call's real
            # job is the tolerance split + date-spread measurement.
            snap = build_snapshot(
                ts_raw, entity_key="isin", slice_keys=["real_flag"], date_column="date",
                tolerance_days=SNAPSHOT_MAX_SPREAD_DAYS,
            )
            run.snapshot_held_out.update(snap.held_out["isin"].tolist())
            run.snapshot_max_spread_days = max(run.snapshot_max_spread_days, snap.date_spread_days)
            ts_snapshot = snap.eligible
            if ts_snapshot.empty:
                run.skip(                       # the held-out funds are the promotion gate's DATA_COVERAGE, not a missing input
                    "SCALAR_EQUALS_TIMESERIES", KIND_NOT_APPLICABLE,
                    f"BLOCK2 SCALAR_EQUALS_TIMESERIES {metric}/{window}: all rows held out by the "
                    f"snapshot staleness gate"
                )
                continue

            # B4 (FND-0126, 2026-09-28): profile fund_metric_timeseries' own distribution as a
            # population distinct from fund_metrics' since_inception scalar -- Blocks 1/4/7 on the
            # staleness-filtered snapshot, split by real_flag. Reuses ts_snapshot as fetched for
            # SCALAR_EQUALS_TIMESERIES just below -- zero extra DB round-trips.
            ts_spec = get_metric_spec(metric)
            for real_flag_value, rf_group in ts_snapshot.groupby("real_flag"):
                ts_group_key = f"{metric}|{window}|{real_flag_value}"
                ts_series = rf_group["ts_value"]
                _block1(run, ts_group_key, ts_series, len(rf_group), numeric=True,
                        supports_moments=ts_spec.supports_moments, population="TIMESERIES")
                if ts_spec.statistical_type in ("continuous_positive", "continuous_signed", "bounded_unit"):
                    ts_indexed = ts_series.set_axis(rf_group["isin"])
                    for method in ("IQR", "MAD_Z"):
                        _block4(run, ts_group_key, ts_indexed, method)
                ts_bound = get_metric_bound(metric)
                if ts_bound is not None:
                    _block7(run, ts_group_key, rf_group, "ts_value", ts_bound)

            scalar_slice = long_df[(long_df["metric"] == metric) & (long_df["horizon"] == window)]
            merged = scalar_slice.merge(ts_snapshot, on=["isin", "real_flag"], how="inner")
            if merged.empty:
                run.skip("SCALAR_EQUALS_TIMESERIES", KIND_EMPTY, f"BLOCK2 SCALAR_EQUALS_TIMESERIES {metric}/{window}: no overlapping rows")
                continue
            renamed = merged.rename(columns={"value": "scalar_value"})
            _record_scalar_floor(run, metric, window, renamed)
            finding = _scalar_vs_timeseries_finding(metric, window, renamed)
            if finding is not None:
                run.findings.append(finding)

    _emit_snapshot_held_out_finding(run)
    _run_timeseries_integrity(run, conn, isins=isins, universe=universe)
    _run_timeseries_coverage(run, conn, isins=isins, universe=universe)             # FND-0443 (a skip while ROLLING_UNCOVERED_PRUNE_ENABLED is OFF)
    _run_algorithm_version_uniformity(run, conn, isins=isins)
    _run_beta_orphan_check(run, long_df)

    wide_for_invariants = _pivot_all_metrics(long_df)
    if not deflation_frame.empty:
        wide_for_invariants = wide_for_invariants.merge(
            deflation_frame, on=["isin", "horizon", "metric_version"], how="left",
        )
    # FND-0234: SORTINO_VS_SHARPE_UP takes its sign from the stored Sharpe, and SORTINO_DOWNSIDE_BOUND needs the implied
    # and maximum downside deviation; both come from the stored pair (no risk-free rate is assumed) plus n_obs.
    nobs_keys = ["isin", "horizon", "real_flag", "metric_version"]
    nobs = (long_df[long_df["metric"] == "return_ann"][nobs_keys + ["source_rows"]]
            .rename(columns={"source_rows": "n_obs"}).drop_duplicates(subset=nobs_keys))
    wide_for_invariants = add_downside_deviation_columns(wide_for_invariants.merge(nobs, on=nobs_keys, how="left"))
    if "vol_ann" in wide_for_invariants.columns:
        prv = _periodic_return_variance(conn, wide_for_invariants["isin"].unique().tolist())
        if not prv.empty:
            wide_for_invariants = wide_for_invariants.merge(prv, on="isin", how="left")
    wide_for_invariants = _with_factsheet_volatility(run, conn, wide_for_invariants)     # FND-0476: FACTSHEET_VOL_AGREES

    # FND-0114 (2026-09-29): separate frame -- WINDOW_NOMINAL_IDENTITY/WINDOW_DEFLATION_STRICT/
    # WINDOW_FISHER_IDENTITY need per-window rows (isin, date, window_label), which
    # wide_for_invariants (indexed by isin/horizon/real_flag/metric_version) cannot carry. Empty
    # is a legitimate "nothing eligible yet" result, not an error -- _run_invariants already
    # reports a per-rule skip when none of the frames it's given carry a rule's columns, so no
    # separate empty-check is needed here.
    window_deflation_frame = _build_window_deflation_frame(conn, isins=isins, inputs=deflation_inputs)
    _run_invariants(
        run, P2_INVARIANTS, [wide_for_invariants, window_deflation_frame], block="BLOCK5",
    )

    _run_alert_reconciliation(run, conn, isins=isins)

    return run


def _isins_of(rows) -> tuple:
    """Sorted distinct ISINs of a result frame. FND-0251: a BLOCK2 finding that names its funds is scoped to a portfolio by the
    promotion gate (shared.statistical_audit.gating); one that does not is assumed to touch every portfolio."""
    column = _isin_column(rows) if rows is not None else None       # cost frames name it ISIN, P2 frames isin (FND-0262)
    if column is None or len(rows) == 0:
        return ()
    return tuple(sorted(rows[column].dropna().astype(str).unique().tolist()))


def _pivot_two_metrics(long_df: pd.DataFrame, metric_a: str, metric_b: str) -> pd.DataFrame:
    join_keys = ["isin", "horizon", "real_flag", "metric_version"]
    left = long_df[long_df["metric"] == metric_a][join_keys + ["value"]].rename(columns={"value": metric_a})
    right = long_df[long_df["metric"] == metric_b][join_keys + ["value"]].rename(columns={"value": metric_b})
    return left.merge(right, on=join_keys, how="inner")


def _pivot_all_metrics(long_df: pd.DataFrame) -> pd.DataFrame:
    join_keys = ["isin", "horizon", "real_flag", "metric_version"]
    return long_df.pivot_table(index=join_keys, columns="metric", values="value", aggfunc="first").reset_index()


# ============================================================
# Shared block helpers
# ============================================================

class AuditRun:
    def __init__(self, domain: str):
        self.domain = domain
        self.universe_size = 0
        self.statistics: list[tuple] = []  # (population, group_key, stats_dict, n)
        self.findings: list[dict] = []
        self.skipped: list[str] = []      # the printed lines; `skips` carries the same skips classified (FND-0261)
        self.skips: list[Skip] = []
        # B3 (FND-0125, 2026-09-28): snapshot staleness gate -- populated only by run_p2_audit
        # (fund_metric_timeseries has no cost-domain equivalent); always present so _print_report
        # stays domain-agnostic (prints the line only when non-empty).
        self.snapshot_held_out: set[str] = set()
        self.snapshot_max_spread_days: float = 0.0
        # FND-0234(e): one line per finding the accepted-residual baseline downgraded or narrowed (printed by _print_report)
        self.accepted_notes: list[str] = []
        self.residual_attention: list[str] = []   # FND-0251: acceptances about to lapse (accepted_residuals.attention_lines)
        self.rca_e_tagged = 0                     # FND-0251 Commit C: findings whose root cause is a mechanical stale state
        # FND-0234(d): rows written to audit_finding_isin by _persist (0 when the table does not exist yet)
        self.persisted_isin_rows: int = 0
        self.persisted_header: bool = False       # FND-0261: control.audit_run row written by _persist
        self.scope_isins: tuple | None = None     # FND-0264: the ISINs of an --isin run, recorded in the manifest so it can certify them
        self.canaries: dict = {}                  # FND-0393: the liveness canaries of a FULL run (canaries.summarize), recorded in the manifest
        self.applicability_drops: "list | None" = None   # FND-0393: rules that tested far fewer rows than their usual level; None = not computed (OFF, a SAMPLE run, no history table)
        self.scalar_subfloor: list[dict] = []            # FND-0467 E1: divergences below SCALAR_EQUALS_TIMESERIES' min_matches
        self.populations: dict = {}                      # FND-0467 L-8: how many funds each kind of check could see
        self.invocation: dict = {}                       # FND-0467 D-09: mode and compare_to of this run, for the manifest
        self.alert_counts: dict = {}                     # FND-0467 D-02: what the alert reconciliation saw
        self.dropped_groups: list = []                   # FND-0467 D-05: baseline groups this run no longer has
        self.scalar_clean_streak: "int | None" = None    # FND-0467 E1: FULL runs in a row without any divergence; None = not computed

    def skip(self, check: str, kind: str, message: str) -> None:
        """Record a check that did not run: `check` is a key of completeness.CHECKS, `kind` MISSING / EMPTY / NOT_APPLICABLE
        (completeness.py says how each resolves in a FULL or SAMPLE run). The only way the runner skips a check (contract test)."""
        self.skips.append(Skip(check, kind, message))
        self.skipped.append(message)

    def record_applicability(self, rule_id: str, n_applicable: int, n_violating: int) -> None:
        """D1 (FND-0392): what a rule tested in this run, persisted with the other statistics (population INVARIANT, shared.statistical_audit.applicability).
        Call it for every rule that ran, violated or not: a clean rule writes no finding, so without this its history is empty.
        A rule evaluated in several slices (a bound over many groups, a series check over every metric and window) adds up in ONE entry (FND-0467
        D-06): audit_statistic has one row per (run, population, rule, statistic)."""
        for i, (population, key, stats, _n) in enumerate(self.statistics):
            if population == APPLICABILITY_POPULATION and key == rule_id:
                n_applicable += stats["n_applicable"]
                n_violating += stats["n_violating"]
                self.statistics[i] = applicability_entry(rule_id, n_applicable, n_violating)
                return
        self.statistics.append(applicability_entry(rule_id, n_applicable, n_violating))


def _block1(
    run: AuditRun, group_key: str, series: pd.Series, n_expected: int,
    numeric: bool = True, supports_moments: bool = True, population: str = "GLOBAL",
    high_kurtosis_expected: bool = False,
) -> None:
    stats: dict = profile_coverage(series, n_expected=n_expected)
    if numeric:
        stats.update(profile_location(series))
        if supports_moments:
            stats.update(profile_moments(series))
    stats.update(profile_mass_points(series))
    run.statistics.append((population, group_key, stats, stats.get("n_valid")))

    # PEER findings are additional context for a GLOBAL group already profiled above; only
    # escalate to a finding once, at GLOBAL, to avoid duplicate noise for every peer segment of
    # the same underlying group. TIMESERIES (B4/FND-0126, 2026-09-28) is NOT that -- it is a
    # genuinely distinct population (the latest fund_metric_timeseries snapshot, not the
    # fund_metrics since_inception scalar) that can carry its own independent defects, so it
    # must escalate findings on its own account, not be silently suppressed like PEER segments.
    if population.startswith("PEER:"):
        return

    if stats.get("mass_class") == "TEMPLATE_OR_DEFAULT":
        run.findings.append({
            "block": "BLOCK1", "rule_id": "DOMINANT_VALUE_CONCENTRATION",
            "rule_class": "STATISTICAL_ANOMALY", "severity": "WARN", "group_key": group_key,
            "value": stats["dominant_pct"], "reference_value": 0.40, "threshold": 0.40,
            "distance": stats["dominant_pct"] - 0.40,
            "evidence": f"dominant_value={stats['dominant_value']} at {stats['dominant_pct']:.1%}",
            "root_cause_candidate": "Template/hardcoded value or upstream bleed — not a valid population",
        })

    if stats.get("shape_status") == "OK" and (abs(stats.get("skew", 0) or 0) > 3 or (stats.get("kurtosis", 0) or 0) > 10):
        # A4 (FND-0120, 2026-09-28): regime-family groups (few obs per regime) are expected to
        # have high kurtosis by design (P2 skill Block 3 carve-out) -- route them to an INFO
        # bucket instead of the WARN a non-regime group's pathological shape gets.
        if high_kurtosis_expected:
            run.findings.append({
                "block": "BLOCK3", "rule_id": "PATHOLOGICAL_SHAPE_EXPECTED",
                "rule_class": "STATISTICAL_ANOMALY", "severity": "INFO", "group_key": group_key,
                "value": stats["skew"], "reference_value": 3.0, "threshold": 3.0,
                "distance": None,
                "evidence": f"skew={stats['skew']:.2f} kurtosis={stats['kurtosis']:.2f}",
                "root_cause_candidate": "Expected by design -- few observations per regime, not a defect",
            })
        else:
            run.findings.append({
                "block": "BLOCK3", "rule_id": "PATHOLOGICAL_SHAPE",
                "rule_class": "STATISTICAL_ANOMALY", "severity": "WARN", "group_key": group_key,
                "value": stats["skew"], "reference_value": 3.0, "threshold": 3.0,
                "distance": None,
                "evidence": f"skew={stats['skew']:.2f} kurtosis={stats['kurtosis']:.2f}",
                "root_cause_candidate": "Scale contamination or a NAV/value anomaly survived upstream guards",
            })


_OUTLIER_SEVERITY_MAP = {"OUTLIER": "WARN", "WARN": "WARN", "ALARM": "ALARM"}


def _block4(run: AuditRun, group_key: str, indexed_series: pd.Series, method: str) -> None:
    result = detect_outliers(indexed_series, method=method)
    if not result.available:
        run.skip("OUTLIER", KIND_NOT_APPLICABLE, f"BLOCK4 {group_key} [{method}]: {result.unavailable_reason}")
        return
    for isin, row in result.flags.iterrows():
        # detect_outliers uses "OUTLIER" as IQR's own severity label (outliers.py
        # has no WARN/ALARM tiering for that method); audit_finding.severity's
        # CHECK constraint only allows INFO/WARN/ALARM, so IQR hits map to WARN.
        severity = _OUTLIER_SEVERITY_MAP.get(row.get("severity"), "WARN")
        run.findings.append({
            "block": "BLOCK4", "rule_id": f"OUTLIER_{method}",
            "rule_class": "STATISTICAL_ANOMALY", "severity": severity,
            "group_key": group_key, "isin": isin if isinstance(isin, str) else None,
            "value": float(row["value"]), "reference_value": None, "threshold": None,
            "distance": float(row["robust_z"]) if "robust_z" in row.index else None,
            "evidence": ", ".join(f"{k}={v}" for k, v in row.items()),
            "root_cause_candidate": None,
        })


def _block7(
    run: AuditRun, group_key: str, frame: pd.DataFrame, value_column: str, rule: BoundRule,
    horizon_column: str | None = None,
) -> None:
    result = check_bounds(frame, value_column, rule, horizon_column=horizon_column)
    # FND-0467 D-06: the hard and the plausibility layer of one column share the finding's rule_id; their applicability is kept apart
    layer = "HARD" if rule.bound_type == "HARD_INVARIANT" else "PLAUSIBILITY"
    run.record_applicability(f"BOUND_{layer}_{rule.metric}", int(frame[value_column].notna().sum()) - result.n_carved_out, result.n_breaches)
    if result.n_breaches == 0:
        return
    run.findings.append({
        "block": "BLOCK7", "rule_id": f"BOUND_{rule.metric}", "rule_class": rule.bound_type,
        "severity": "ALARM" if rule.bound_type == "HARD_INVARIANT" else "WARN",
        "group_key": group_key, "value": None,
        "reference_value": rule.max_value if rule.max_value is not None else rule.min_value,
        "threshold": rule.max_value if rule.max_value is not None else rule.min_value,
        "distance": float(result.n_breaches),
        "evidence": f"{result.n_breaches} rows outside [{rule.min_value}, {rule.max_value}]"
                    + (f"; {result.n_carved_out} carved out under crisis_ prefix" if result.n_carved_out else ""),
        "violating_isins": _isins_of(result.breaches),   # FND-0262: a hard-bound breach is CRITICAL and must name its funds
        "root_cause_candidate": None,
    })


def _run_group_checks(run: AuditRun, rules, frame: pd.DataFrame, block: str = "BLOCK5") -> None:
    """Detection only (AUDITORIA_ESTADISTICA.md §2.7) — see group_checks.py
    for why this can't be expressed via _run_invariants/check_invariant.
    """
    for rule in rules:
        if rule.group_column not in frame.columns or rule.value_column not in frame.columns:
            run.skip(
                "GROUP_INVARIANT", KIND_MISSING,
                f"{block} {rule.rule_id}: columns not present in the queried frame "
                f"({rule.group_column!r}, {rule.value_column!r})"
            )
            continue

        result = check_group_constancy(frame, rule)
        run.record_applicability(rule.rule_id, result.n_groups_checked, result.n_violating_groups)
        if result.n_violating_groups == 0:
            continue
        group_isin_col = _isin_column(result.violations) if str(rule.group_column).lower() == "isin" else None
        run.findings.append({
            "block": block, "rule_id": rule.rule_id, "rule_class": "HARD_INVARIANT",
            "severity": "ALARM", "group_key": rule.rule_id, "value": None,
            "reference_value": None, "threshold": None,
            "distance": float(result.n_violating_groups),
            "evidence": f"{result.n_violating_groups}/{result.n_groups_checked} ISINs with "
                        f"{rule.min_group_size}+ Horizon_Years rows have identical "
                        f"{rule.value_column} across every row",
            "root_cause_candidate": rule.description,
            "violating_isins": (tuple(sorted(result.violations[group_isin_col].dropna().unique().tolist()))
                                if group_isin_col else ()),
        })


def _isin_column(df: pd.DataFrame) -> "str | None":
    """The column of `df` holding the ISIN, whatever its case (cost frames: ISIN, P2 frames: isin), else None."""
    return next((c for c in df.columns if str(c).lower() == "isin"), None)


# the hard rules of _run_cost_schedule_integrity (the other two of that function are PLAUSIBILITY)
_SCHEDULE_HARD_RULES = ("SCHEDULE_MULTIPLE_RHP_ROWS", "SCHEDULE_RHP_ACI_MISMATCH", "SCHEDULE_ACI_RHP_ORPHAN")


def run_canaries(run: AuditRun) -> dict:
    """FND-0393 (plan D1): every hard detector of the run's domain is fed a KNOWN-BAD fixture through the very functions the run uses (`_run_invariants`, `_run_group_checks`,
    `_timeseries_duplicate_finding`) on a SCRATCH run that is discarded: nothing a canary produces reaches audit_finding. A detector that does not fire is recorded as a skip of the required
    check CANARY (kind MISSING), which makes the run INCOMPLETE (never promotion evidence). A rule no fixture can violate is `unbuildable`: reported, never a failure. Returns the summary
    also stored on `run.canaries` (and in the manifest)."""
    results: dict = {}
    families = []
    if run.domain == "p2_metrics":
        families.append(("row", [r for r in P2_INVARIANTS if r.bound_type == "HARD_INVARIANT"]))
        families.append(("dup", [None]))
        families.append(("cov", [None]))                 # FND-0427 ROLLING_COVERAGE
        families.append(("tscov", [None]))               # FND-0443 TIMESERIES_WINDOW_COVERAGE
        families.append(("pair", list(_P2_SAME_GROUP_PAIRS)))       # FND-0467 D-07: the BLOCK2 identities block promotion too
        families.append(("real", [None]))
        families.append(("scalar", [None]))
        families.append(("beta", [None]))
        families.append(("bound", [b for b in METRIC_BOUNDS.values() if b.bound_type == "HARD_INVARIANT"]))
    else:
        families.append(("row", [r for r in COST_INVARIANTS if r.bound_type == "HARD_INVARIANT"]))
        families.append(("group", list(_CANARY_GROUP_RULES)))
        families.append(("schedule", list(_SCHEDULE_HARD_RULES)))
        families.append(("bound", [BoundRule(column, s.hard_bound.min_value, s.hard_bound.max_value, s.hard_bound.bound_type)
                                   for column, s in COST_COLUMNS.items() if s.hard_bound is not None and s.hard_bound.bound_type == "HARD_INVARIANT"]))
    for family, rules in families:
        for rule in rules:
            if family == "dup":
                rule_id = "TIMESERIES_DUPLICATE"
                fired = _timeseries_duplicate_finding(cn.duplicate_series_rows(), "canary|canary") is not None
            elif family == "cov":
                rule_id = "ROLLING_COVERAGE"
                _nav, _stored, _windows = cn.rolling_coverage_fixture()
                _v = wcov.rolling_coverage_violations(_nav, _stored, _windows, 35, 0.80, 6)
                fired = _rolling_coverage_finding(_v, len(_stored)) is not None
            elif family == "tscov":
                rule_id = "TIMESERIES_WINDOW_COVERAGE"
                _first, _points, _ts_windows = cn.timeseries_coverage_fixture()
                _tv = wcov.timeseries_coverage_violations(_first, _points, _ts_windows, 35)
                fired = _timeseries_coverage_finding(_tv, len(_points)) is not None
            elif family == "pair":
                rule_id = rule                                   # the family lists rule ids
                pair_rule = P2_PAIRS[rule_id]
                left, right = _P2_SAME_GROUP_PAIRS[rule_id]
                frame = cn.identity_fixture(left, right, pair_rule.min_matches)
                fired = _identity_finding(pair_rule, compare_pairs(frame, left, right, pair_rule)) is not None
            elif family == "real":
                rule_id = "REAL_EQUALS_NOMINAL"
                pair_rule = P2_PAIRS[rule_id]
                frame = cn.identity_fixture("canary_nominal", "canary_real", pair_rule.min_matches, window_cpi_ann=IPC_ELIGIBILITY_FLOOR * 10)
                fired = _identity_finding(pair_rule, compare_pairs(frame, "canary_nominal", "canary_real", pair_rule)) is not None
                # FND-0467: the cumulative gate (return_cum over ytd) must fire on the same undeflated signature
                cum_metric = sorted(_CUMULATIVE_DEFLATED_METRICS)[0]
                cum = cn.identity_fixture(f"{cum_metric}_nominal", f"{cum_metric}_real", pair_rule.min_matches, window_cpi_cum=IPC_ELIGIBILITY_FLOOR * 10)
                cum = _with_deflation_gap(cum_metric, cum)
                fired = fired and _identity_finding(pair_rule, compare_pairs(cum, f"{cum_metric}_nominal", f"{cum_metric}_real", pair_rule)) is not None
            elif family == "scalar":
                rule_id = "SCALAR_EQUALS_TIMESERIES"
                frame = cn.divergence_fixture("scalar_value", "ts_value", P2_PAIRS[rule_id].min_matches)
                fired = _scalar_vs_timeseries_finding("canary", "canary", frame) is not None
            elif family == "beta":
                rule_id = "BETA_ORPHAN_BATCH"
                scratch = AuditRun(domain=run.domain)
                _run_beta_orphan_check(scratch, cn.beta_orphan_fixture())
                fired = cn.fired(scratch.findings, rule_id)
            elif family == "schedule":
                rule_id = rule                                   # the family lists rule ids
                scratch = AuditRun(domain=run.domain)
                _run_cost_schedule_integrity(scratch, *cn.cost_schedule_fixture())
                fired = cn.fired(scratch.findings, rule_id)
            elif family == "bound":
                rule_id = f"BOUND_{rule.metric}"
                scratch = AuditRun(domain=run.domain)
                _block7(scratch, "canary", cn.bound_fixture(rule), rule.metric, rule)
                fired = cn.fired(scratch.findings, rule_id)
            else:
                rule_id = rule.rule_id
                scratch = AuditRun(domain=run.domain)
                if family == "row":
                    frame = cn.invariant_fixture(rule)
                    if frame is None:
                        results[rule_id] = "unbuildable"
                        continue
                    _run_invariants(scratch, [rule], [frame], block="CANARY")
                else:
                    _run_group_checks(scratch, [rule], cn.group_fixture(rule), block="CANARY")
                fired = cn.fired(scratch.findings, rule_id)
            results[rule_id] = "fired" if fired else "failed"
            if not fired:
                run.skip("CANARY", KIND_MISSING, f"CANARY {rule_id}: the detector did not fire on its known-bad fixture (it may no longer be evaluating live rows)")
    run.canaries = cn.summarize(results)
    return run.canaries


def _run_invariants(run: AuditRun, rules, frames: list[pd.DataFrame], block: str) -> None:
    for rule in rules:
        needed = expression_identifiers(rule.expression)
        if rule.when:
            needed |= expression_identifiers(rule.when)

        frame = next((f for f in frames if needed <= set(f.columns)), None)
        if frame is None:
            run.skip("INVARIANT", KIND_MISSING, f"{block} {rule.rule_id}: columns not present in any queried frame ({sorted(needed)})")
            continue

        result = check_invariant(frame, rule)
        run.record_applicability(rule.rule_id, result.n_applicable, result.n_violations)     # D1 (FND-0392): also when it is clean
        if result.n_violations == 0:
            continue
        # FND-0114 (2026-09-29): when the violating rows carry an isin column (the per-window
        # deflation frame does; the since_inception wide frame does too), name the affected ISINs
        # in the evidence and keep the raw list on the finding (NOT one of _FINDING_COLUMNS, so
        # emit_findings() never persists it) -- _print_report's remediation block reads it back.
        evidence = f"{result.n_violations}/{result.n_applicable} applicable rows violate"
        violating_isins: tuple[str, ...] = ()
        isin_col = _isin_column(result.violations)     # FND-0234: the cost frames spell it ISIN, the P2 frames isin
        if isin_col is not None:
            violating_isins = tuple(sorted(result.violations[isin_col].dropna().unique().tolist()))
            if violating_isins:
                evidence += f" across {len(violating_isins)} ISINs"
        run.findings.append({
            "block": block, "rule_id": rule.rule_id, "rule_class": rule.bound_type,
            "severity": "ALARM" if rule.bound_type == "HARD_INVARIANT" else "WARN",
            "group_key": rule.rule_id, "value": None, "reference_value": None, "threshold": None,
            "distance": float(result.n_violations),
            "evidence": evidence,
            "root_cause_candidate": rule.description,
            "violating_isins": violating_isins,
        })


# ============================================================
# C2 (FND-0131, 2026-09-28): --list-catalog -- rules generated inline in this file rather than
# from one of the declarative catalog dicts (COST_PAIRS, P2_PAIRS, COST_INVARIANTS, P2_INVARIANTS,
# METRIC_BOUNDS, COST_COLUMNS, COST_GROUP_CHECKS -- those are read directly by _print_catalog).
# Kept as one flat tuple, not a class hierarchy: this is a documentation registry, not executed
# logic, so a dict-of-fields per row is the simplest thing that can print itself and be diffed
# against a skill .md file by check_audit_skill_sync.py (C3).
# ============================================================

_PROCEDURAL_RULES: tuple[dict, ...] = (
    {"rule_id": "DOMINANT_VALUE_CONCENTRATION", "block": "BLOCK1", "domain": "both",
     "description": "mode% > 40% (dominant_threshold) -- template/hardcoded value or upstream bleed"},
    {"rule_id": "PATHOLOGICAL_SHAPE", "block": "BLOCK3", "domain": "both",
     "description": "|skew| > 3 or kurtosis > 10 on a non-regime, non-peer group"},
    {"rule_id": "PATHOLOGICAL_SHAPE_EXPECTED", "block": "BLOCK3", "domain": "p2",
     "description": "same threshold as PATHOLOGICAL_SHAPE but on a regime-suffixed metric "
                     "(MetricSpec.high_kurtosis_expected) -- INFO, not WARN"},
    {"rule_id": "OUTLIER_IQR / OUTLIER_MAD_Z", "block": "BLOCK4", "domain": "both",
     "description": "IQR fence (1.5x) / MAD robust-z (WARN >=3.5, ALARM >=5); skipped when "
                     "zero_pct >= 0.70 or n < 8"},
    {"rule_id": "BOUND_<metric-or-column>", "block": "BLOCK7", "domain": "both",
     "description": "value outside [min, max] from METRIC_BOUNDS (p2) or "
                     "CostColumnSpec.hard_bound/plausibility_bound (costs, both layers checked "
                     "independently); crisis_-prefixed horizons carved out (P2 only)"},
    {"rule_id": "SCHEDULE_EUR_PCT_COHERENCE", "block": "BLOCK6", "domain": "costs",
     "description": "Total_Costs_EUR/100 vs Total_Costs_Pct beyond KID_ROUNDING_TOLERANCE_PP"},
    {"rule_id": "SCHEDULE_EUR_MISPARSE", "block": "BLOCK6", "domain": "costs",
     "description": f"Total_Costs_EUR < {SCHEDULE_EUR_MISPARSE_FLOOR} at Horizon_Years >= 1"},
    {"rule_id": "SCHEDULE_MULTIPLE_RHP_ROWS", "block": "BLOCK6", "domain": "costs",
     "description": ">1 Is_RHP=1 row per ISIN (no UNIQUE constraint enforces this)"},
    {"rule_id": "SCHEDULE_RHP_ACI_MISMATCH", "block": "BLOCK6", "domain": "costs",
     "description": "Is_RHP=1 row's Annual_Impact_Pct vs fund_master.ACI_RHP beyond "
                     "KID_ROUNDING_TOLERANCE_PP"},
    {"rule_id": "SCHEDULE_ACI_RHP_ORPHAN", "block": "BLOCK6", "domain": "costs",
     "description": "fund_master.ACI_RHP set with no Is_RHP=1 schedule row"},
    {"rule_id": "BETA_ORPHAN_BATCH", "block": "BLOCK6", "domain": "p2",
     "description": "beta_* rows not internally consistent on batch_id, or diverging from "
                     "macro_r2's batch_id (same OLS-step atomic write)"},
    {"rule_id": "TIMESERIES_DUPLICATE", "block": "BLOCK5", "domain": "p2",
     "description": "n_rows > n_distinct_dates for an (isin, real_flag) series -- the PK should "
                     "make this impossible"},
    {"rule_id": "ROLLING_COVERAGE", "block": "BLOCK5", "domain": "p2",
     "description": "hard: a stored rolling-window scalar the fund's NAV history does not cover (FND-0427; only with ROLLING_WINDOW_COVERAGE_ENABLED)"},
    {"rule_id": "TIMESERIES_WINDOW_COVERAGE", "block": "BLOCK5", "domain": "p2",
     "description": "hard: a stored rolling time series that starts before the NAV supports it (FND-0443; only with ROLLING_UNCOVERED_PRUNE_ENABLED)"},
    {"rule_id": "ALGORITHM_VERSION_UNIFORMITY", "block": "BLOCK6", "domain": "p2",
     "description": "share of active funds on one CALC_VERSION below P3_MIN_UNIFORM_METRICS_SHARE (FND-0262; the P3 freshness gate's rule)"},
    {"rule_id": "TIMESERIES_GAP", "block": "BLOCK4", "domain": "p2",
     "description": "missing months within a series' own [min,max] history"},
    {"rule_id": "TIMESERIES_NULL_PROVENANCE", "block": "BLOCK6", "domain": "p2",
     "description": "batch_id IS NULL -- row predates the v26 audit columns"},
    {"rule_id": "TIMESERIES_BELOW_MIN_OBS", "block": "BLOCK6", "domain": "p2",
     "description": f"non-NULL value with source_rows < MIN_NAV_ROWS ({MIN_NAV_ROWS})"},
    {"rule_id": "SNAPSHOT_HELD_OUT", "block": "BLOCK1", "domain": "p2",
     "description": f"ISIN's latest date beyond {SNAPSHOT_MAX_SPREAD_DAYS} calendar days of its "
                     f"slice's max date -- held out of cross-sectional timeseries blocks"},
    {"rule_id": "COVERAGE_CLIFF", "block": "BLOCK1", "domain": "both",
     "description": f"n_valid drop > {COVERAGE_CLIFF_PCT:.0%} vs the prior persisted run, plus one DROPPED_GROUPS item for the groups that "
                     f"vanished entirely (--compare-to only, never in a SAMPLE run)"},
    {"rule_id": "APPLICABILITY_DROP", "block": "BLOCK1", "domain": "both",
     "description": f"a rule tested > {APPLICABILITY_DROP_PCT:.0%} fewer rows than the median of its last {APPLICABILITY_DROP_RUNS} FULL runs "
                    f"(AUDIT_APPLICABILITY_DROP_MODE: SHADOW prints and records it in the manifest, ON adds this WARN finding; FND-0393)"},
    {"rule_id": "REAL_EQUALS_NOMINAL_<metric>", "block": "BLOCK2", "domain": "p2",
     "description": "generalized per-metric from the REAL_EQUALS_NOMINAL PairRule -- one per "
                     "metric with both real_flag values present and _deflation_meaningful()"},
    {"rule_id": "SCALAR_EQUALS_TIMESERIES_<metric>_<window>", "block": "BLOCK2", "domain": "p2",
     "description": "generalized per-(metric,window) from the SCALAR_EQUALS_TIMESERIES PairRule"},
    {"rule_id": "MACRO_SOURCE_BOUNDARY", "block": "BLOCK6", "domain": "p2",
     "description": "INFO: MIN/MAX date of every series_inflation geography and series_macro "
                     "indicator/geography -- coverage context, not a defect (FND-0137 §B)"},
    {"rule_id": "CPI_COVERAGE_LEADING_GAP", "block": "BLOCK6", "domain": "p2",
     "description": "INFO: ISIN's NAV history starts before ES CPI coverage begins -- expected "
                     "degradation (deflate_nav()'s leading-gap bfill), verified row-by-row by "
                     "WINDOW_FISHER_IDENTITY, not a second correctness check here (FND-0137 §B)"},
    {"rule_id": "CPI_COVERAGE_TRAILING_GAP", "block": "BLOCK6", "domain": "p2",
     "description": "INFO: ISIN's NAV history extends past the latest known ES CPI point -- "
                     "normal NAV-vs-CPI publication lag, not a gap needing a fill (FND-0137 §B)"},
)


def _print_catalog(domain: str | None) -> None:
    show_costs = domain in (None, "costs")
    show_p2 = domain in (None, "p2")

    if show_costs:
        print("=== COST domain ===")
        print("-- Block 2 (cross-component pairs) --")
        for rule in COST_PAIRS.values():
            print(f"  {rule.rule_id:45s} tol={rule.tolerance}")
        print("-- Block 5 (invariants) --")
        for rule in COST_INVARIANTS:
            print(f"  {rule.rule_id:32s} [{rule.bound_type:16s}] {rule.expression}")
        print("-- Block 5/6 (group-constancy, function #17) --")
        for rule in COST_GROUP_CHECKS:
            print(f"  {rule.rule_id:45s} group={rule.group_column} value={rule.value_column}")
        print("-- Block 7 (bounds -- dual hard/plausibility layer) --")
        for column, spec in COST_COLUMNS.items():
            for label, bound in (("hard", spec.hard_bound), ("plausibility", spec.plausibility_bound)):
                if bound is not None:
                    print(f"  {column:28s} [{label:12s}] [{bound.min_value}, {bound.max_value}] "
                          f"({bound.bound_type})")
        print()

    if show_p2:
        print("=== P2 domain ===")
        print("-- Block 2 (cross-value pairs) --")
        for rule in P2_PAIRS.values():
            print(f"  {rule.rule_id:32s} tol={rule.tolerance}")
        print("-- Block 5 (invariants) --")
        for rule in P2_INVARIANTS:
            when = f" when {rule.when}" if rule.when else ""
            print(f"  {rule.rule_id:32s} [{rule.bound_type:16s}] {rule.expression}{when}")
        print("-- Block 7 (bounds) --")
        for metric, bound in METRIC_BOUNDS.items():
            print(f"  {metric:28s} [{bound.min_value}, {bound.max_value}] ({bound.bound_type})")
        print(f"  {'<bounded_unit metrics>':28s} [0.0, 1.0] (PLAUSIBILITY) -- generic rule, one "
              f"per bounded_unit MetricSpec not already listed above")
        print()

    print("=== Procedural rules (generated inline, not from a catalog dict) ===")
    for rule in _PROCEDURAL_RULES:
        if domain is not None and rule["domain"] not in (domain, "both"):
            continue
        print(f"  {rule['rule_id']:45s} {rule['block']:7s} [{rule['domain']:5s}] {rule['description']}")
    print()

    print("=== Retired/corrected rules (RETIRED_RULES) ===")
    for rule_id, entry in RETIRED_RULES.items():
        if entry.replaced_by is None:
            status = "removed, no replacement"
        elif entry.replaced_by == rule_id:
            status = "active under the same id -- definition corrected"
        else:
            status = f"replaced by {entry.replaced_by}"
        print(f"  {rule_id:32s} [{entry.date}] {status}")
        print(f"    {entry.reason}")


# ============================================================
# Persistence, reporting, CLI
# ============================================================

_HARD_PROCEDURAL_RULES = {
    "p2_metrics": ("TIMESERIES_DUPLICATE", "ROLLING_COVERAGE", "TIMESERIES_WINDOW_COVERAGE", "BETA_ORPHAN_BATCH", "SHARPE_EQUALS_SORTINO", "CAPTURE_UP_EQUALS_DOWN"),
    "cost_attributes": ("SCHEDULE_MULTIPLE_RHP_ROWS", "SCHEDULE_RHP_ACI_MISMATCH", "SCHEDULE_ACI_RHP_ORPHAN") + tuple(r.rule_id for r in COST_GROUP_CHECKS),
}


def _zero_applicable_hard_rules(run: "AuditRun") -> list:
    """The blocking rules that ran and tested no row at all. A warning, not INCOMPLETE (owner decision B, FND-0467)."""
    catalog = P2_INVARIANTS if run.domain == "p2_metrics" else COST_INVARIANTS
    hard = {r.rule_id for r in catalog if r.bound_type == "HARD_INVARIANT"} | set(_HARD_PROCEDURAL_RULES.get(run.domain, ()))
    prefixes = ("BOUND_HARD_",) + (("REAL_EQUALS_NOMINAL_", _SCALAR_RULE_PREFIX) if run.domain == "p2_metrics" else ())
    return sorted(key for population, key, stats, _n in run.statistics
                  if population == APPLICABILITY_POPULATION and stats["n_applicable"] == 0 and (key in hard or str(key).startswith(prefixes)))


def _runner_identity() -> dict:
    """The thresholds that live in this file (catalog_version hashes the catalogs and tolerances only) and the file's own fingerprint."""
    return {
        "runner_sha1": hashlib.sha1(Path(__file__).read_bytes().replace(b"\r\n", b"\n")).hexdigest()[:12],
        "runner_thresholds": {"MIN_PEERS": MIN_PEERS, "COVERAGE_CLIFF_PCT": COVERAGE_CLIFF_PCT, "SCHEDULE_EUR_MISPARSE_FLOOR": SCHEDULE_EUR_MISPARSE_FLOOR,
                              "SNAPSHOT_MAX_SPREAD_DAYS": SNAPSHOT_MAX_SPREAD_DAYS, "SCALAR_FLOOR_CLEAN_RUNS": SCALAR_FLOOR_CLEAN_RUNS},
    }


def _run_header(run: "AuditRun", scope: str, status: str, started_at: datetime, catalog_version: str,
                manifest: dict | None = None) -> dict:
    """control.audit_run values for this run (persistence.AUDIT_RUN_COLUMNS, plus `manifest` when given). No severity counts:
    cycle_audit_run derives those."""
    sha, clean = git_state()
    header = {"scope": scope, "status": status, "started_at": started_at, "universe_size": run.universe_size,
              "skips": cpl.skips_payload(run.skips, scope), "catalog_version": catalog_version,
              "git_commit": sha, "git_clean": clean, "config_hash": config_hash()}
    if manifest is not None:
        header["manifest"] = manifest
    return header


def _run_manifest(conn: "psycopg.Connection", run: "AuditRun") -> dict:
    """The execution manifest (FND-0263): which data the run judged. CALC_VERSION of the code, the data cut-off and the algorithm_version
    spread of the active universe (the inputs of the P3 freshness gate, read by the same function: P#11), and the run's coverage.
    Information: a read failure is recorded in the manifest, never fails the persist (rolled back first: nothing is written yet)."""
    from collections import Counter
    manifest = {"calc_version": calc_version(), "universe_size": run.universe_size,
                "snapshot_held_out": len(run.snapshot_held_out)}
    manifest.update(_runner_identity())                       # FND-0467 D-09
    manifest.update({"alerts": run.alert_counts, "dropped_groups": run.dropped_groups,
                     "populations": run.populations, "zero_applicable_hard_rules": _zero_applicable_hard_rules(run), **run.invocation,
                     "data_cutoff_scope": "universe"})        # the cut-off fields below are universe-wide even in a SAMPLE run
    if run.scope_isins:                                       # FND-0264: a sample run says WHICH funds it covered
        manifest["scope_isins"] = sorted(run.scope_isins)
    if run.canaries:                                          # FND-0393: which hard detectors proved themselves alive in this run
        manifest["canaries"] = run.canaries
    if run.applicability_drops is not None:                   # FND-0393: [] = checked and none dropped (SHADOW is judged on these manifests)
        manifest["applicability_drops"] = run.applicability_drops
    if run.domain == "p2_metrics":                            # FND-0467 E1
        manifest["scalar_ts_subfloor"] = run.scalar_subfloor
        manifest["scalar_ts_clean_streak"] = run.scalar_clean_streak
    try:
        from proyecto3.src.data_freshness import load_freshness_inputs
        with _optional_read(conn):
            nav_dates, harvest, versions = load_freshness_inputs(conn)
        nav_dates = [d for d in nav_dates if d is not None]
        manifest.update({"max_nav_date": max(nav_dates) if nav_dates else None, "newest_harvest": harvest,
                         "algorithm_versions": dict(Counter(str(v) for v in versions))})
    except Exception as exc:                                     # noqa: BLE001 -- information only
        manifest["data_cutoff_error"] = type(exc).__name__
    if run.domain == "p2_metrics":                               # FND-0306: which stored metrics this run judged (the DRAFT stamps the same, compared by the gate)
        try:
            from shared.governance import lineage
            with _optional_read(conn):
                manifest["metrics_lineage"] = lineage.compute(conn).as_dict()
        except Exception as exc:                                 # noqa: BLE001 -- information only; a header without it reads UNKNOWN, never a pass
            manifest["metrics_lineage_error"] = type(exc).__name__
    return manifest


def _persist(conn: "psycopg.Connection", run: "AuditRun", run_id: str, *, scope: str | None = None,
             started_at: datetime | None = None, manifest: dict | None = None) -> tuple[int, int]:
    """The run's rows and its control.audit_run header in ONE transaction (persistence.persist_run, FND-0261). `scope` None = derived
    from the run id (a sample run id ends in SAMPLE_RUN_SUFFIX)."""
    catalog_version = compute_catalog_version()
    scope = scope or (cpl.SCOPE_SAMPLE if run_id.endswith(SAMPLE_RUN_SUFFIX) else cpl.SCOPE_FULL)
    status = cpl.run_status(run.skips, run.findings, scope, run.domain)
    header = _run_header(run, scope, status, started_at or datetime.now(timezone.utc), catalog_version,
                         manifest if manifest is not None else _run_manifest(conn, run))
    result = persist_run(conn, run_id, run.domain, run.statistics, run.findings, catalog_version=catalog_version, header=header)
    run.persisted_isin_rows = result.n_isin_rows
    run.persisted_header = result.header_written
    return result.n_stats, result.n_findings


def _print_completeness(run: "AuditRun", scope: str, status: str) -> None:
    """The completeness verdict (FND-0261). With the switch OFF it is a shadow line: the RC does not change."""
    gaps = cpl.missing(run.skips, scope)
    mode = "" if AUDIT_COMPLETENESS_CONTRACT_ENABLED else " [shadow: AUDIT_COMPLETENESS_CONTRACT_ENABLED is OFF, the RC is unchanged]"
    print(f"Completeness: {status} (scope {scope}; {len(gaps)} required check(s) missing){mode}")
    for s in gaps:
        print(f"  x {s.check} [{s.kind}]: {s.detail}")


def _print_report(run: "AuditRun", run_id: str) -> None:
    print(f"=== Statistical audit — domain={run.domain} run_id={run_id} ===")
    print(f"Universe size: {run.universe_size}")
    if run.populations:                                           # FND-0467 L-8: the checks below do not all see the same funds
        print("Populations: " + " | ".join(f"{name.replace('_', ' ')} {count}" for name, count in run.populations.items()))
    n_rules = sum(1 for s in run.statistics if s[0] == APPLICABILITY_POPULATION)
    print(f"Groups/columns profiled: {len(run.statistics) - n_rules}" + (f" | rules with stored applicability: {n_rules}" if n_rules else ""))
    # B3 (FND-0125, 2026-09-28): printed only when non-empty -- always present on AuditRun but
    # only run_p2_audit ever populates it (fund_metric_timeseries has no cost-domain equivalent).
    if run.snapshot_held_out:
        print(f"Snapshot: max date spread {run.snapshot_max_spread_days:.0f}d, "
              f"{len(run.snapshot_held_out)} ISINs held out (tolerance {SNAPSHOT_MAX_SPREAD_DAYS}d)")
    print()
    print(f"Findings: {len(run.findings)}")
    by_block: dict[str, int] = {}
    for f in run.findings:
        by_block[f["block"]] = by_block.get(f["block"], 0) + 1
    for block, count in sorted(by_block.items()):
        print(f"  {block}: {count}")
    print()
    for f in run.findings:
        if f["block"] == "BLOCK4":
            continue  # per-ISIN outlier rows are numerous; summarized above, not listed
        print(f"  [{f['severity']}] {f['block']} {f['rule_id']} ({f['group_key']}): {f['evidence']}")
    if run.accepted_notes:                      # FND-0234(e): never silent -- say what the baseline absorbed
        print()
        print(f"Accepted residuals ({len(run.accepted_notes)} findings; scripts/audit/stat/accept_audit_residual.py):")
        for note in run.accepted_notes:
            print(f"  = {note}")
    if run.alert_counts:                                  # FND-0467 D-02
        c = run.alert_counts
        print(f"  = Alerts: {c['alerts_total']} rows ({c['alerts_ok_ignored']} OK ignored, {c['alerts_stale_discarded']} stale discarded); "
              f"{c['findings_also_alerted']} findings marked [also_alerted], none removed")
    for rule_id in _zero_applicable_hard_rules(run):      # FND-0467: a blocking rule that tested nothing is not evidence of health
        print(f"  ! {rule_id}: a blocking rule tested 0 rows")
    for entry in run.scalar_subfloor:           # FND-0467 E1: never silent below the floor
        print(f"  ~ {entry['rule_id']}: {entry['n_divergent']} fund(s) diverge, below the floor of {P2_PAIRS['SCALAR_EQUALS_TIMESERIES'].min_matches}: "
              f"{', '.join(entry['isins'])}")
    if run.scalar_clean_streak is not None:
        ready = " -- ready for floor 1" if run.scalar_clean_streak >= SCALAR_FLOOR_CLEAN_RUNS else ""
        print(f"  ~ SCALAR_EQUALS_TIMESERIES: {run.scalar_clean_streak} FULL run(s) in a row with no divergent fund (of {SCALAR_FLOOR_CLEAN_RUNS}){ready}")
    if run.rca_e_tagged:                        # FND-0251 Commit C: only mechanical states are tagged; the rest is for a human
        print(f"  = RCA-E (mechanical stale state): {run.rca_e_tagged} findings tagged in root_cause_candidate; untagged findings stay UNCLASSIFIED")
    for line in run.residual_attention:         # FND-0251: a lapse is announced, never a surprise at promotion time
        print(f"  ! {line}")
    print()
    print(f"Skipped ({len(run.skipped)}):")
    for s in run.skipped:
        print(f"  ! {s}")
    print()

    # D1 (FND-0134, 2026-09-28): this module produces the data both skills' Section 5 Output
    # Format is built from, not that section's narrative synthesis itself -- said once, here,
    # rather than only in the module docstring, so it is visible on every run.
    print("Note: narrative synthesis (corrections applied, residual inventory, ranked action "
          "items -- skill Section 5) is the calling skill session's job, built from the findings "
          "above. This module is read-only/detection-only by design (P#2, R-2).")

    # D2 (FND-0135, 2026-09-28): redirected from Gemini's CST-03 (a write path into
    # fund_cost_corrections from this runner) -- rejected, would violate the read-only boundary
    # above and duplicate persistence.preserve_and_write (function #16), which remediation owns.
    # Instead: name the actual remediation command for this run's own per-fund findings.
    if run.domain == "cost_attributes":
        isins_with_findings = sorted({f["isin"] for f in run.findings if f.get("isin")})
        if isins_with_findings:
            isin_csv = ",".join(isins_with_findings)
            print(f"Remediation: run_block.py --nature-first --master-db --recompute-costs "
                  f"--list-isin {isin_csv}")
        else:
            print("Remediation: no per-fund finding carries an ISIN this run (only "
                  "population-level findings) -- investigate the root cause before targeting a "
                  "--recompute-costs batch.")

    # FND-0114 (2026-09-29): same idea as the cost_attributes block above, for the two deflation
    # invariants (WINDOW_DEFLATION_STRICT, WINDOW_FISHER_IDENTITY) -- point straight at the
    # affected ISINs rather than leaving the reader to re-derive them from the count.
    if run.domain == "p2_metrics":
        _DEFLATION_RULES = ("WINDOW_DEFLATION_STRICT", "WINDOW_FISHER_IDENTITY")
        defl_isins = sorted({
            isin for f in run.findings if f["rule_id"] in _DEFLATION_RULES
            for isin in f.get("violating_isins", ())
        })
        if defl_isins:
            isin_csv = ",".join(defl_isins)
            print(f"\nRemediation (FND-0114 class, {len(defl_isins)} ISINs): "
                  f"run_pipeline.py --isin {isin_csv} --force")
            print("Certify with: --state-snapshot snap.json --isin <ISINs> (before) -> "
                  "run_pipeline.py --force -> --verify-recompute snap.json --isin <ISINs> "
                  "(every input_hash must change) -> re-run this audit on the same ISINs and "
                  "confirm 0 WINDOW_DEFLATION_STRICT/WINDOW_FISHER_IDENTITY violations.")


def _apply_rca_e(conn: "psycopg.Connection", run: "AuditRun") -> None:
    """FND-0251 Commit C: tag (prefix of root_cause_candidate) the findings whose violating ISINs are ALL in a mechanical stale state
    (NAV older than P3_FUND_NAV_MAX_AGE_DAYS, or metrics left on an older algorithm_version). Never infers market or engineering causes,
    never changes a severity or a gate, never fails the audit."""
    try:
        isins = {i for f in run.findings for i in (f.get("violating_isins") or ())}
        with _optional_read(conn):
            states = load_stale_states(conn, isins, P3_FUND_NAV_MAX_AGE_DAYS)
        run.rca_e_tagged = tag_findings(run.findings, states)
    except Exception as exc:                    # noqa: BLE001 -- a label never breaks the audit
        print(f"[rca-e] not applied ({type(exc).__name__})", file=sys.stderr)


def _residual_attention(conn: "psycopg.Connection", run: "AuditRun") -> None:
    """The acceptances about to lapse. Outside the snapshot on purpose: attention_lines() handles its own errors with rollback()."""
    run.residual_attention = attention_lines(conn, run.domain, AUDIT_RESIDUAL_EXPIRY_WARN_DAYS)   # no backlog lookup in the audit


def _apply_accepted_residuals(conn: "psycopg.Connection", run: "AuditRun", attention: bool = True) -> None:
    """Downgrade the findings whose violating ISINs are all accepted (shared.statistical_audit.accepted_residuals).
    Never fails the audit: a database without control.audit_accepted_finding (migration not applied) simply has no
    accepted residuals, and says so on stderr."""
    try:
        with _optional_read(conn):          # Postgres aborts the transaction on a failed statement
            accepted = load_accepted(conn, run.domain)
    except Exception as exc:
        print(f"[accepted-residuals] none applied ({type(exc).__name__}): control.audit_accepted_finding "
              "is not readable; run scripts/mig/fondos/migrate_audit_accepted_finding.py", file=sys.stderr)
        run.skip("ACCEPTED_RESIDUALS", KIND_MISSING,
                 f"accepted-residual baseline not applied: control.audit_accepted_finding is not readable ({type(exc).__name__})")
        return
    if accepted:
        run.findings, run.accepted_notes = apply_accepted(run.findings, accepted)
    if attention:
        _residual_attention(conn, run)


def _has_blocking_findings(run: "AuditRun") -> bool:
    """--mode check blocks only on defect classes: HARD_INVARIANT, BLOCK2 (scalar vs
    timeseries / deflation identities) and TIMESERIES_DUPLICATE. BLOCK4 outliers
    (OUTLIER_MAD_Z/ALARM, |robust z| >= 5) are review items, reported but non-blocking
    (FND-0175): on the 40-ISIN sample 141 of them fired with 0 defects among the
    fund-return families, and the full population produces tens of thousands, so
    blocking on them made the gate unpassable."""
    # The predicate itself lives in shared.statistical_audit.gating (FND-0251): the P3 promotion gate applies the same rule, scoped to
    # the funds of the scenario, so the two can never drift apart.
    return any(is_blocking(f.get("rule_class"), f.get("block"), f.get("rule_id"), run.domain) for f in run.findings)


def _compute_drift(conn: "psycopg.Connection", run: "AuditRun", compare_to: str):
    """Loads the prior run's persisted statistics and compares them against the current
    run's in-memory statistics. Returns None when no prior audit_statistic rows exist for
    compare_to/domain -- computed once and shared by _apply_coverage_cliff_findings (must run
    before _print_report so the finding is counted) and _print_drift_report (prints after)."""
    previous = load_run_statistics(conn, compare_to, run.domain)
    if previous.empty:
        return None
    current = statistics_to_frame(run.statistics)
    return compare_runs(previous, current)


def _apply_applicability_drops(conn, run: "AuditRun", run_id: str) -> None:
    """FND-0393 (plan D1): compare what each rule tested in this FULL run with the median of its last APPLICABILITY_DROP_RUNS stored FULL runs (shared.statistical_audit.applicability).
    AUDIT_APPLICABILITY_DROP_MODE: OFF = nothing; SHADOW = the drops go to `run.applicability_drops` (printed, in the manifest), no finding; ON = also one BLOCK1 WARN finding per drop.
    Information only: a history that cannot be read is recorded as a note, never fails the run (rolled back first: nothing is written yet)."""
    mode = str(AUDIT_APPLICABILITY_DROP_MODE).upper()
    if mode not in ("SHADOW", "ON"):
        return
    try:
        with _optional_read(conn):
            history = load_applicability_history(conn, run.domain, runs=APPLICABILITY_DROP_RUNS + 1)
    except Exception as exc:                                     # noqa: BLE001 -- information only
        run.applicability_drops = None
        print(f"[applicability-drop] history not readable ({type(exc).__name__}): not judged", file=sys.stderr)
        return
    if len(history):                                             # a run that is stored already (a re-run with the same id) is not its own history
        keep = history[history["run_id"] != run_id]["run_id"].drop_duplicates().head(APPLICABILITY_DROP_RUNS)
        history = history[history["run_id"].isin(keep)]
    run.applicability_drops = applicability_drops(current_applicability(run.statistics), history, exclude_run_id=run_id)
    if mode == "ON":
        run.findings.extend(applicability_drop_finding(d) for d in run.applicability_drops)


def _apply_coverage_cliff_findings(run: "AuditRun", result) -> None:
    """A4 (FND-0122, 2026-09-28): both skills mandate flagging a coverage (n_valid) drop of more
    than COVERAGE_CLIFF_PCT vs. the prior persisted run as an automatic Block 1 finding -- not
    just a printed drift-report line, which --compare-to already gave for free. GLOBAL-only, same
    as every other _block1 escalation (PEER segments are context for an already-flagged GLOBAL
    group, never flagged a second time)."""
    if run.scope_isins:                  # FND-0467 D-05: a sample against a baseline of any scope is not a coverage measure
        return
    n_valid_deltas = result.deltas[
        (result.deltas["stat_name"] == "n_valid") & (result.deltas["population"] == "GLOBAL")
    ]
    lost: list = []
    for _, row in n_valid_deltas.iterrows():
        pct_change = row["pct_change"]
        if pd.isna(row["current_value"]) and row["previous_value"] > 0:      # the whole group is gone: its change is NaN, not -100%
            lost.append(row["group_key"])
            continue
        if pd.isna(pct_change) or pct_change > -COVERAGE_CLIFF_PCT:
            continue
        run.findings.append({
            "block": "BLOCK1", "rule_id": "COVERAGE_CLIFF",
            "rule_class": "STATISTICAL_ANOMALY", "severity": "WARN", "group_key": row["group_key"],
            "value": row["current_value"], "reference_value": row["previous_value"],
            "threshold": -COVERAGE_CLIFF_PCT, "distance": float(pct_change),
            "evidence": f"n_valid {row['previous_value']:.0f} -> {row['current_value']:.0f} ({pct_change:+.1%})",
            "root_cause_candidate": "Upstream NAV loss or calc regression -- coverage dropped for this group",
        })
    if lost:                             # one aggregated review item (non-blocking): a retired metric is named once, a lost family cannot be silent
        run.dropped_groups = sorted(lost)
        run.findings.append({
            "block": "BLOCK1", "rule_id": "COVERAGE_CLIFF",
            "rule_class": "STATISTICAL_ANOMALY", "severity": "WARN", "group_key": "DROPPED_GROUPS",
            "value": 0.0, "reference_value": float(len(lost)), "threshold": -COVERAGE_CLIFF_PCT, "distance": float(len(lost)),
            "evidence": f"{len(lost)} groups of the baseline have no value at all: {', '.join(run.dropped_groups[:20])}",
            "root_cause_candidate": "A metric, horizon or column stopped being produced (or was retired on purpose)",
        })


def _print_drift_report(result, compare_to: str, top_n: int = 20) -> None:
    print(f"=== Drift vs run_id={compare_to} ===")
    print(f"New groups: {len(result.new_groups)}  Dropped groups: {len(result.dropped_groups)}")
    if result.new_groups:
        print(f"  + {', '.join(result.new_groups[:top_n])}")
    if result.dropped_groups:
        print(f"  - {', '.join(result.dropped_groups[:top_n])}")

    moved = result.deltas.dropna(subset=["delta"])
    moved = moved[(moved["delta"] != 0) & ~moved["is_noise"]]
    n_noise = int(((result.deltas["delta"] != 0) & result.deltas["is_noise"]).sum())
    moved = moved.sort_values("delta", key=lambda s: s.abs(), ascending=False)
    print(f"Largest deltas (top {top_n} of {len(moved)} material; {n_noise} floating-point-noise differences hidden):")
    for _, row in moved.head(top_n).iterrows():
        pct = f" ({row['pct_change']:+.1%})" if pd.notna(row["pct_change"]) else ""
        label = drift_label(row["population"], row["group_key"])
        print(f"  {label} [{row['stat_name']}]: {row['previous_value']:.6g} -> {row['current_value']:.6g}{pct}")


def _current_violators(run: "AuditRun") -> pd.DataFrame:
    """The in-memory run's violators as the frame load_finding_isins returns (rule_id, group_key, isin)."""
    rows = [(f["rule_id"], f.get("group_key") or f["rule_id"], isin)
            for f in run.findings for isin in (f.get("violating_isins") or ())]
    return pd.DataFrame(rows, columns=["rule_id", "group_key", "isin"])


def _print_violator_drift(conn: "psycopg.Connection", run: "AuditRun", compare_to: str) -> None:
    """FND-0234(d): which funds are new / resolved / unchanged per rule since `compare_to` -- not just how many rows."""
    current = _current_violators(run)
    previous = load_finding_isins(conn, compare_to, run.domain)
    if previous.empty:
        if not current.empty:
            print(f"Violators vs {compare_to}: the baseline has no ISIN detail (persisted before audit_finding_isin "
                  "existed); the next --persist run becomes the baseline.")
        return
    drift = compare_violators(previous, current)
    moved = drift[(drift["new"] > 0) | (drift["resolved"] > 0)]
    print(f"Violators vs {compare_to}: {len(drift)} rules with ISIN detail, {len(moved)} changed")
    for _, r in moved.iterrows():
        print(f"  {r['rule_id']}: +{int(r['new'])} new, -{int(r['resolved'])} resolved, {int(r['unchanged'])} unchanged")


def _print_recompute_verification(result: "RecomputeCheckResult") -> int:
    print(f"=== Recompute verification: {result.n_checked} (isin, metric_version) rows checked ===")
    if result.unchanged.empty and result.missing_after.empty:
        print("OK: every row's input_hash/calculated_at changed since the snapshot.")
        return 0
    if not result.unchanged.empty:
        print(f"! {len(result.unchanged)} rows UNCHANGED (idempotency cache bypassed processing -- "
              f"the 'after' numbers are stale, per Method Control #3):")
        for _, row in result.unchanged.iterrows():
            print(f"  {row['isin']} / {row['metric_version']}: "
                  f"input_hash={row['input_hash']} calculated_at={row['calculated_at']}")
    if not result.missing_after.empty:
        print(f"! {len(result.missing_after)} rows MISSING from the current state "
              f"(dropped from fund_metric_state since the snapshot):")
        for _, row in result.missing_after.iterrows():
            print(f"  {row['isin']} / {row['metric_version']}")
    return 1


def _resolve_run_id(run_id: str | None, isins: Sequence[str] | None, now: datetime) -> str:
    """The run id. Any run scoped with --isin ends in SAMPLE_RUN_SUFFIX, an explicit --run-id included, so a sample can never become a
    --compare-to baseline for a full-universe run (feedback_validate_on_isin_samples) nor the promotion gate's evidence
    (gating.load_scope skips the suffix). Without --isin an explicit id is kept as typed (the cycle launchers' shape)."""
    resolved = run_id or now.strftime("audit_%Y%m%dT%H%M%SZ")
    if isins and not resolved.endswith(SAMPLE_RUN_SUFFIX):
        resolved += SAMPLE_RUN_SUFFIX
    return resolved


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--domain", choices=["costs", "p2"], default=None)
    parser.add_argument("--mode", choices=["report", "check"], default="report")
    parser.add_argument("--persist", action="store_true")
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--compare-to", default=None, help="Prior run_id to diff against (function #13)")
    parser.add_argument(
        "--isin", default=None,
        help="Comma-separated ISIN list to scope the audit to (e.g. the 40-ISIN validation sample). "
             "Omit for the full In_Current_Universe population.",
    )
    parser.add_argument(
        "--state-snapshot", metavar="PATH", default=None,
        help="Capture control.fund_metric_state for --isin to PATH (JSON) and exit -- run this "
             "before applying a fix. P2 only (function #14, Method Control #3).",
    )
    parser.add_argument(
        "--verify-recompute", metavar="PATH", default=None,
        help="Compare current control.fund_metric_state for --isin against a prior "
             "--state-snapshot capture at PATH; exit 1 if any (isin, metric_version) row's "
             "input_hash/calculated_at is unchanged. P2 only (function #14, Method Control #3).",
    )
    parser.add_argument(
        "--list-catalog", action="store_true",
        help="Print every active rule (from the declarative catalogs and the procedural rules "
             "generated inline in this file) plus RETIRED_RULES, then exit. No DB connection. "
             "Combine with --domain to filter to one domain.",
    )
    args = parser.parse_args()

    isins = [i.strip() for i in args.isin.split(",") if i.strip()] if args.isin else None

    # C2 (FND-0131, 2026-09-28): standalone, no DB connection, independent of --isin/--mode.
    if args.list_catalog:
        _print_catalog(args.domain)
        return 0

    # B6 (FND-0128, 2026-09-28): --state-snapshot/--verify-recompute are a standalone P2-only
    # utility, independent of --domain/--mode -- they read/write control.fund_metric_state
    # directly and never run the audit itself.
    if args.state_snapshot or args.verify_recompute:
        if not isins:
            parser.error("--state-snapshot/--verify-recompute require --isin")
        conn = get_connection()
        try:
            current = capture_state(conn, isins)
        finally:
            conn.close()
        if args.state_snapshot:
            with open(args.state_snapshot, "w", encoding="utf-8") as f:
                json.dump(current.to_dict(orient="records"), f, indent=2)
            print(f"Captured state for {len(current)} (isin, metric_version) rows -> {args.state_snapshot}")
            return 0
        with open(args.verify_recompute, "r", encoding="utf-8") as f:
            before = pd.DataFrame(json.load(f))
        result = assert_recompute_happened(before, current)
        return _print_recompute_verification(result)

    if not args.domain:
        parser.error("--domain is required (unless --state-snapshot/--verify-recompute is given)")

    started_at = datetime.now(timezone.utc)
    run_id = _resolve_run_id(args.run_id, isins, started_at)
    scope = cpl.scope_of(isins)
    if args.run_id and run_id != args.run_id:
        print(f"[run-id] {args.run_id} -> {run_id}: a run scoped with --isin is always a sample run", file=sys.stderr)
    conn = get_connection()
    try:
        return _run_and_report(conn, args, isins, run_id, scope, started_at)
    finally:
        conn.close()


def _run_and_report(conn: "psycopg.Connection", args, isins, run_id: str, scope: str, started_at: datetime) -> int:
    """Detection inside one read-only snapshot (everything the persisted run describes is read there, the manifest included), then the report
    and, with --persist, the only write."""
    _begin_snapshot(conn)
    try:
        run = run_cost_audit(conn, isins=isins) if args.domain == "costs" else run_p2_audit(conn, isins=isins)
        run.scope_isins = tuple(isins) if isins else None
        run.invocation = {"mode": args.mode, "compare_to": args.compare_to}
        _apply_accepted_residuals(conn, run, attention=False)
        _apply_rca_e(conn, run)
        if scope == cpl.SCOPE_FULL and AUDIT_CANARIES_ENABLED:          # FND-0393: a FULL run proves its hard detectors alive before it can certify anything
            run_canaries(run)
        if scope == cpl.SCOPE_FULL:                                     # FND-0393: a rule that tested far fewer rows than its usual level has probably lost its input (SHADOW first)
            _apply_applicability_drops(conn, run, run_id)
            _apply_scalar_floor_streak(conn, run, run_id)
        drift_result = _compute_drift(conn, run, args.compare_to) if args.compare_to else None
        if drift_result is not None:
            _apply_coverage_cliff_findings(run, drift_result)
        manifest = _run_manifest(conn, run) if args.persist else None
    finally:
        _end_snapshot(conn)
    _residual_attention(conn, run)

    _print_report(run, run_id)
    status = cpl.run_status(run.skips, run.findings, scope, run.domain)
    _print_completeness(run, scope, status)
    if run.applicability_drops:                                         # FND-0393: printed in SHADOW and ON alike (ON also made a finding of each)
        print(f"Applicability drops [{str(AUDIT_APPLICABILITY_DROP_MODE).upper()}] (> {APPLICABILITY_DROP_PCT:.0%} below the median of the last {APPLICABILITY_DROP_RUNS} FULL runs):")
        for d in run.applicability_drops:
            print(f"  {d['rule_id']}: tested {d['current']:,} rows, usual {d['median']:,.0f} ({d['change']:+.0%}, {d['runs']} runs)")

    if args.compare_to:
        print()
        if drift_result is None:
            print(f"! --compare-to {args.compare_to}: no audit_statistic rows found for domain={run.domain}")
        else:
            _print_drift_report(drift_result, args.compare_to)
            _print_violator_drift(conn, run, args.compare_to)

    if args.persist:
        n_stats, n_findings = _persist(conn, run, run_id, scope=scope, started_at=started_at, manifest=manifest)
        print()
        print(f"Persisted: {n_stats} audit_statistic rows, {n_findings} audit_finding rows (run_id={run_id})")
        print(f"Run header: control.audit_run {scope}/{status}" if run.persisted_header
              else "Run header: not written (control.audit_run missing: run scripts/mig/fondos/migrate_audit_run.py --apply)")
        print(f"ISIN detail: {run.persisted_isin_rows} audit_finding_isin rows"
              + ("" if run.persisted_isin_rows or not any(f.get("violating_isins") for f in run.findings)
                 else " (table missing: run scripts/mig/fondos/migrate_audit_finding_isin.py --apply to keep the violators)"))

    return cpl.exit_code(status, contract_enabled=AUDIT_COMPLETENESS_CONTRACT_ENABLED, mode=args.mode,
                         blocking=_has_blocking_findings(run))


if __name__ == "__main__":
    sys.exit(main())
