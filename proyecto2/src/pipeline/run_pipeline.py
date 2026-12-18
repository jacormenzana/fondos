# proyecto2/src/pipeline/run_pipeline.py
# -*- coding: utf-8 -*-
"""
Pipeline canonico de Proyecto 2 (v27 — fault-tolerant, timestamped, idempotent).

Proceso por fondo:
  1. Cargar serie NAV desde fund_nav_monthly
  2. Cargar IPC desde series_inflation
  3. Calcular metricas de riesgo + consistencia (nominal y real)
  4. Calcular para horizonte since_inception y ventanas de crisis
  5. Calcular horizontes rolling si hay suficientes datos
  6. Persistir en fund_metrics
  7. Registrar trazabilidad en p2_pipeline_log
  8. Actualizar fund_metric_state (hash de inputs, v27)

Uso:
    cd c:/desarrollo/fondos/proyecto2
    python -m src.pipeline.run_pipeline

    Opciones:
    --isin LU1234567890          procesar solo este/estos ISINs (coma-separado)
    --horizon since_inception    solo ese horizonte
    --metrics risk,macro         solo estas familias de metricas
    --from-date 2020-01-01       recortar NAV desde esta fecha antes de calcular
    --to-date   2024-12-31       recortar NAV hasta esta fecha antes de calcular
    --force                      ignorar cache de input-hash (recalcular siempre)
    --dry-run                    calcula pero no escribe en DB
    --resume                     legado: salta ISINs ya procesados hoy

Familias de metricas (--metrics):
    risk, macro, momentum, capture, persistence, fx, regime, rolling, short

--- Two-timestamp model (architectural invariant) ---
fund_metrics.load_ts            — Per-VALUE change stamp (data lineage). Advances only when a
                                  row is physically rewritten by INSERT OR REPLACE. Heterogeneous
                                  values within a single run are EXPECTED under cadence/hash-skip
                                  optimisations (e.g. EFF-1 OLS quarterly cadence leaves beta_*
                                  rows at their last-computed date; hash-skipped funds are not
                                  rewritten at all). Never touch this column to fake uniformity —
                                  a timestamp that misrepresents the computation date breaks
                                  lineage tracing.
fund_metric_state.calculated_at — Per-FUND run stamp (orchestration). Advances every cycle the
                                  pipeline touches the fund (isin_written > 0), including runs
                                  where only risk/rolling metrics were rewritten and OLS was
                                  cadence-skipped. This is the authoritative "fund processed on
                                  DATE" signal for downstream audits.

Audit classification rule for stale load_ts:
  EXPECTED  — metric is in the OLS-cadence set (beta_*, energy_sensitivity_pct,
               hy_spread_sensitivity_pct) AND fund_metric_state.calculated_at advanced today.
  ANOMALY   — stale row outside that set, OR calculated_at did NOT advance (silent write failure).
"""

import argparse
import ctypes
import hashlib  # noqa: F401 (used via fingerprint module)
import logging
import signal
import sys
import time
import traceback
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Callable
from uuid import uuid4

import pandas as pd

# -- Path setup -----------------------------------------------
_P2_DIR = Path(__file__).resolve().parent.parent.parent   # proyecto2/
_ROOT   = _P2_DIR.parent                                   # c:\desarrollo\fondos
sys.path.insert(0, str(_ROOT))
sys.path.insert(0, str(_P2_DIR))

from shared.config import RISK_FREE_RATE_ANN, METRIC_VERSION
from shared.config import CRISIS_WINDOWS, ROLLING_WINDOWS, REGION_IPC, MIN_NAV_ROWS
from shared.config import MIN_NAV_MACRO, P2_QUARANTINE_ALERT_THRESHOLD
from shared.persistence_floor import meets_persistence_floor   # FND-0472: one floor predicate for live P2 and the PIT engine
from shared.config import SHORT_WINDOWS, SHORT_WINDOW_MIN_OBS, METRIC_VERSION_SHORT
from shared.config import MIN_PEERS, REGIME_MIN_NAV_TOTAL
from shared.config import (
    ROLLING_STATS_ENABLED, ALERT_RULES, ROLLING_TIMESERIES_METRICS
)
from shared.db import get_connection, in_transaction, begin_immediate, executemany
from shared.schema_checks import assert_schema_alignment
from shared import config as shared_config                    # FND-0243: switch read at run time
from shared import p2_dq_gate                                 # FND-0438: the data-quality gate at the end of a full run
from shared.eur_nav import is_excluded as eur_excluded, ATTR as EUR_ATTR   # FND-0243
from shared.eur_nav import assert_release_coupling                          # FND-0243 D4
from src.readers.db_readers import (
    load_nav, load_nav_class_currency, get_isins_with_nav, nav_universe_exclusions, p2_01_check, load_ipc, ipc_available, load_nav_daily,
    load_rf_rate,                    # §4g — historical risk-free rate (€STR proxy)
    count_isins_with_new_nav,        # P2-04 preflight
    load_ts_cohort,                  # observability: load_ts cohort (two-timestamp model)
    count_stale_nav_funds,           # observability: NAV-staleness gate
    coverage_snapshot,               # observability: P3-consumed metric coverage
    load_latest_rolling_metrics_for_category_snapshot,   # FND-0093 category-refresh fallback
    load_peer_returns,               # FND-0392: one-month return panel by Fund_Nature (unshared NAV jump test)
)
from src.calculations.short_horizon import compute_short_horizon_metrics
from src.calculations.returns import closed_month_window, trailing_window, window_coverage_ok, ytd_return   # FND-0302, FND-0427, FND-0426, FND-0492
from src.calculations.deflation import deflate_nav                                       # FND-0426: the real YTD deflates the NAV once, like rolling_stats
from src.calculations.risk_metrics import compute_risk_metrics
from src.calculations.consistency import consistency_metrics
from src.calculations.macro_sensitivity import (
    load_macro_factors, compute_macro_sensitivity, vif_options_from_config
)
from src.calculations.regime_returns import (
    load_regime_history, compute_regime_returns
)
from src.calculations.m2_global_builder import ESTIMATE_REASON_PREFIX, build_m2_global, m2_global_needs_rebuild
from src.calculations.momentum import compute_momentum, reset_category_returns_cache
from src.calculations import peer_panel   # FND-0255: per-run peer panel cache (capture, persistence)
from src.calculations.capture_ratios import compute_capture_ratios
from src.calculations.persistence import compute_persistence
from src.calculations.currency_factor import compute_currency_factor, fx_series_missing
from src.utils.validators import validate_nav, validate_nav_stale_flat, validate_nav_unshared_jump, validate_ipc
from src.utils.time_windows import slice_window
from src.calculations.rolling_stats import (
    compute_rolling_rows,
    compute_category_snapshot,
    compute_alerts,
    compute_timeseries_snapshots,
    cat_signals_from_snapshot,
    horizon_rf_rate,                   # FND-0489 D1 (resolve_rf_rate behind it while the switch is OFF)
)
from src.utils.fingerprint import compute_input_hash, effective_calc_version, data_fingerprint
from src.utils.family_versions import (   # FND-0236 (dormant until shared.config.FAMILY_VERSIONING_ENABLED)
    ALL_FAMILIES, FLAG_FAMILIES, composite_hash, current_family_hashes, decide_fund, families_to_stamp, family_token,
)
from src.utils.logger import get_pipeline_logger
from src.writers.metrics_writer import (
    rows_from_metric_tuples as _rows_from_metric_tuples,
    write_metrics as _write_metrics,
    write_metrics_batch as _write_metrics_batch,
    write_timeseries as _write_timeseries,
    prune_timeseries as _prune_timeseries,   # FND-0301
    replace_beta_set as _replace_beta_set,
    sweep_unproduced as _sweep_unproduced,                 # FND-0438: rows an evaluated family no longer produces
    sweep_category_signals as _sweep_category_signals,
)


# ============================================================
# Graceful-abort signal handling (v27)
# ============================================================

_ABORT: bool = False          # flipped by SIGINT / SIGBREAK


def _install_signal_handlers() -> None:
    def _handler(signum, frame):
        global _ABORT
        _ABORT = True
        sys.stderr.write(
            f"\n[PIPELINE] Signal {signum} received — "
            "finishing current fund then stopping...\n"
        )
        sys.stderr.flush()

    signal.signal(signal.SIGINT, _handler)
    try:
        signal.signal(signal.SIGBREAK, _handler)   # Windows Ctrl+Break
    except AttributeError:
        pass  # non-Windows


# ============================================================
# OS sleep prevention (v27, Windows only)
# ============================================================

_ES_CONTINUOUS      = 0x80000000
_ES_SYSTEM_REQUIRED = 0x00000001


def _prevent_sleep() -> None:
    """Tell Windows not to sleep/hibernate while the pipeline runs."""
    try:
        ctypes.windll.kernel32.SetThreadExecutionState(
            _ES_CONTINUOUS | _ES_SYSTEM_REQUIRED
        )
    except Exception:
        pass  # non-Windows or permission denied — not fatal


def _allow_sleep() -> None:
    """Restore normal sleep behaviour."""
    try:
        ctypes.windll.kernel32.SetThreadExecutionState(_ES_CONTINUOUS)
    except Exception:
        pass


# ============================================================
# fund_metric_state helpers (idempotency cache, v27)
# ============================================================

def _get_stored_hash(conn: "psycopg.Connection", isin: str) -> str | None:
    """Devuelve el input_hash almacenado para (isin, METRIC_VERSION), o None."""
    ph = "%s"
    row = conn.execute(
        f"SELECT input_hash FROM fund_metric_state "
        f"WHERE isin={ph} AND metric_version={ph}",
        (isin, METRIC_VERSION),
    ).fetchone()
    return row[0] if row else None


def _upsert_metric_state(
    conn: "psycopg.Connection",
    isin: str,
    input_hash: str,
    dry_run: bool,
) -> None:
    """Persiste o actualiza el input_hash en fund_metric_state.

    EFF-2: skips own BEGIN/COMMIT when caller already has an open transaction.
    """
    if dry_run:
        return
    sql = (
        "INSERT INTO fund_metric_state (isin, metric_version, input_hash, calculated_at)"
        " VALUES (%s, %s, %s, %s)"
        " ON CONFLICT (isin, metric_version) DO UPDATE SET"
        " input_hash = excluded.input_hash, calculated_at = excluded.calculated_at"
    )
    args = (isin, METRIC_VERSION, input_hash, date.today().isoformat())
    # EFF-2: skip own transaction when the caller batches for us
    if in_transaction(conn):
        conn.execute(sql, args)
        return
    # Postgres migration addendum (2026-09-20, Stage 4): `except sqlite3.OperationalError` below is
    # deliberately left SQLite-only, not a gap. Verified live: a genuine Postgres error here
    # (tested with both a StringDataRightTruncation and a real ForeignKeyViolation) is a
    # psycopg.errors.* type, which this except clause does not match — it propagates straight
    # through, past the inner `except Exception: ROLLBACK; raise` (already dialect-generic) and
    # out of this function, exactly like SQLite's own "else: raise" branch for a non-lock error.
    # Also verified the connection survives clean and stays usable afterward. No retry-on-lock
    # loop is needed for Postgres in the first place — begin_immediate()'s own docstring already
    # explains why (MVCC + row locks block rather than raise), so there is nothing to add here.
    begin_immediate(conn)
    try:
        conn.execute(sql, args)
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    return


# ============================================================
# Per-metric-family versioning (FND-0236) — dormant while shared.config.FAMILY_VERSIONING_ENABLED is False
# ============================================================

def _family_versioning_on() -> bool:
    """Read at call time (not import time) so the switch and the tests can flip it."""
    from shared import config as _cfg
    return bool(getattr(_cfg, "FAMILY_VERSIONING_ENABLED", False))


def _algo(family: str) -> str:
    """algorithm_version written on `family`'s rows: CALC_VERSION, plus the family override once it has one.
    With the switch off (or no override) this is exactly CALC_VERSION, i.e. the value written today."""
    return family_token(family, CALC_VERSION) if _family_versioning_on() else CALC_VERSION


def _enabled_bundle_flags() -> tuple:
    """Names in shared.config.P2_BUNDLE_FLAGS that are currently on (the same set effective_calc_version() uses)."""
    from shared import config as _cfg
    return tuple(n for n in _cfg.P2_BUNDLE_FLAGS if getattr(_cfg, n, False))


def _get_family_hashes(conn: "psycopg.Connection", isin: str) -> dict:
    """{family: input_hash} stored for (isin, METRIC_VERSION); {} for a fund with no family state yet."""
    ph = "%s"
    rows = conn.execute(
        f"SELECT family, input_hash FROM fund_metric_family_state "
        f"WHERE isin={ph} AND metric_version={ph}",
        (isin, METRIC_VERSION),
    ).fetchall()
    return {r[0]: r[1] for r in rows}


def _upsert_family_state(
    conn: "psycopg.Connection",
    isin: str,
    hashes: dict,
    dry_run: bool,
) -> None:
    """Stamp the given {family: hash} for one fund. Same transaction handling as _upsert_metric_state():
    joins the caller's per-fund transaction (EFF-2) or opens its own."""
    if dry_run or not hashes:
        return
    sql = (
        "INSERT INTO fund_metric_family_state"
        " (isin, metric_version, family, input_hash, family_token, calculated_at, batch_id)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s)"
        " ON CONFLICT (isin, metric_version, family) DO UPDATE SET"
        " input_hash = excluded.input_hash, family_token = excluded.family_token,"
        " calculated_at = excluded.calculated_at, batch_id = excluded.batch_id"
    )
    today = date.today().isoformat()
    rows = [(isin, METRIC_VERSION, fam, h, family_token(fam, CALC_VERSION), today, RUN_BATCH_ID)
            for fam, h in sorted(hashes.items())]
    if in_transaction(conn):
        for r in rows:
            conn.execute(sql, r)
        return
    begin_immediate(conn)
    try:
        for r in rows:
            conn.execute(sql, r)
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise


# ============================================================
# OLS quarterly-cadence helpers (EFF-1)
# ============================================================

def _ols_is_fresh(
    conn: "psycopg.Connection",
    isin: str,
    nav_count: int,
    current_quarter: str,
    force: bool = False,
) -> bool:
    """True if OLS betas are still fresh: computed this quarter, under the current
    CALC_VERSION, and NAV grew < 3 rows.

    The CALC_VERSION leg matters: a version bump changes the OLS logic, so betas computed under an
    older version are stale even inside the same quarter. Without it the 2026-10-04 bump bypassed the
    input-hash cache but every fund skipped OLS (ols_funds=0) and the macro rows stayed on the old
    version. A NULL last_ols_calc_version (row written before the column existed) counts as stale.

    When force=True always returns False so --force guarantees a full OLS recompute
    (not just a hash-cache bypass) even within the same quarter.

    When this returns True the beta set is NOT rewritten, so its load_ts stays
    at the date it was last computed.  This is EXPECTED behaviour under the
    two-timestamp model: load_ts = per-value change stamp, not a run stamp.
    See module docstring for the full model and audit classification rules.
    """
    if force:
        return False
    ph = "%s"
    row = conn.execute(
        f"SELECT last_ols_quarter, last_ols_nav_count, last_ols_calc_version FROM fund_metric_state "
        f"WHERE isin={ph} AND metric_version={ph}",
        (isin, METRIC_VERSION),
    ).fetchone()
    if not row or row[0] is None:
        return False
    return (row[0] == current_quarter and row[2] == _algo("macro")      # FND-0236: the macro family's own token
            and (nav_count - (row[1] or 0)) < 3)


def _update_ols_state(
    conn: "psycopg.Connection",
    isin: str,
    current_quarter: str,
    nav_count: int,
    dry_run: bool,
) -> None:
    """Record that OLS was computed for this fund in current_quarter under CALC_VERSION."""
    if dry_run:
        return
    ph = "%s"
    conn.execute(
        f"UPDATE fund_metric_state SET last_ols_quarter={ph}, last_ols_nav_count={ph}, "
        f"last_ols_calc_version={ph} WHERE isin={ph} AND metric_version={ph}",
        (current_quarter, nav_count, _algo("macro"), isin, METRIC_VERSION),
    )


# ============================================================
# Helpers de escritura
# ============================================================
# rows_from_metric_tuples / write_metrics / write_timeseries / replace_beta_set
# viven en src.writers.metrics_writer (P0, 2026-09-15) -- extraidos para ser
# testables bajo R-7 sin importar este modulo. Importados arriba con sus
# nombres historicos (_write_metrics etc.) para no tocar cada call site.


@dataclass(frozen=True)
class _FundMetricCtx:
    """Per-fund state shared by the metric-family registry below (P2
    canonicalización, 2026-09-14). Bundles what each compute_xxx() call
    needs so MetricFamilySpec entries can stay declarative — no per-family
    argument marshalling scattered through the per-fund loop."""
    isin: str
    conn: "psycopg.Connection"
    nav_df: pd.DataFrame
    fund_nature: str | None
    fund_currency: str | None
    hedging_policy: str | None
    asset_currency: str | None
    regime_df: pd.DataFrame
    has_macro: bool
    macro_loaded: bool = True       # the macro factor table itself is available (has_macro also asks for the fund's own history)


@dataclass(frozen=True)
class MetricFamilySpec:
    """Declarative per-fund metric family: name (the --metrics/_want() key),
    fn (ctx -> list[(metric, value, real_flag)]), and the gates deciding
    whether it runs for a given fund. Gate fields are plain data, in the
    same spirit as shared/config.py's threshold catalog (ALERT_RULES etc.)
    — adding a metric family means one list entry in
    _PER_FUND_METRIC_FAMILIES, not a copy-pasted dispatch block (this
    exact block was duplicated 7x before the 2026-09-14 refactor).

    Scope note: only families with a uniform "guard + compute + write via
    _write_metrics/_replace_beta_set" shape are registry-driven (momentum,
    capture, persistence, fx, regime). risk/consistency/srri (DataFrame
    return contract), short-horizon (nested per-window loop with its own
    logging), macro sensitivity (OLS quarterly-cadence gate, EFF-1), and
    rolling/alerts (cross-sectional, multi-stage) stay as explicit code —
    forcing genuinely different shapes into one interface would reduce
    clarity, not improve it.
    """
    name: str
    fn: Callable[["_FundMetricCtx"], list[tuple]]
    horizon: str = "since_inception"
    min_obs: int | None = None
    # FND-0472: a shared predicate on the NAV row count, for a floor that another engine must apply identically (None = no gate)
    sample_gate: Callable[[int], bool] | None = None
    requires_fund_nature: bool = False
    requires_has_macro: bool = False
    requires_nonempty_regime: bool = False
    writer: Callable[..., int] = _write_metrics
    # FND-0438: asked only when the family published nothing for a fund: is the GLOBAL input it reads available? False = an outage, so the fund's stored rows are kept, not swept as "no longer
    # produced" (None = the family has no global input beyond the gates above).
    inputs_present: Callable[["_FundMetricCtx"], bool] | None = None


_PER_FUND_METRIC_FAMILIES: list[MetricFamilySpec] = [
    MetricFamilySpec(
        "momentum",
        lambda ctx: compute_momentum(ctx.isin, ctx.fund_nature, ctx.nav_df, ctx.conn),
        requires_fund_nature=True, requires_has_macro=True,
    ),
    MetricFamilySpec(
        "capture",
        lambda ctx: compute_capture_ratios(ctx.isin, ctx.fund_nature, ctx.nav_df, ctx.conn),
        requires_fund_nature=True, requires_has_macro=True,
    ),
    MetricFamilySpec(
        "persistence",
        lambda ctx: compute_persistence(ctx.isin, ctx.fund_nature, ctx.nav_df, ctx.conn),
        requires_fund_nature=True, sample_gate=meets_persistence_floor,
    ),
    MetricFamilySpec(
        "fx",
        lambda ctx: compute_currency_factor(
            ctx.isin, ctx.fund_currency, ctx.hedging_policy, ctx.nav_df, ctx.conn,
            asset_currency=ctx.asset_currency,
        ),
        inputs_present=lambda ctx: not fx_series_missing(ctx.conn, ctx.fund_currency, ctx.asset_currency),
    ),
    MetricFamilySpec(
        "regime",
        lambda ctx: compute_regime_returns(ctx.nav_df, ctx.regime_df),
        min_obs=REGIME_MIN_NAV_TOTAL, requires_nonempty_regime=True,
    ),
]


def _run_metric_family(
    spec: MetricFamilySpec,
    ctx: _FundMetricCtx,
    dry_run: bool,
    want_fn: Callable[[str], bool],
) -> int:
    """Evaluate one MetricFamilySpec's gates against ctx; if they pass,
    compute and write. Returns rows written (0 if gated out or _want()=False)."""
    if not want_fn(spec.name):
        return 0
    if spec.requires_fund_nature and not ctx.fund_nature:
        return 0
    if spec.requires_has_macro and not ctx.has_macro:
        return 0
    if spec.requires_nonempty_regime and ctx.regime_df.empty:
        return 0
    if spec.min_obs is not None and len(ctx.nav_df) < spec.min_obs:
        return 0
    if spec.sample_gate is not None and not spec.sample_gate(len(ctx.nav_df)):
        return 0
    result = spec.fn(ctx)
    rows = _rows_from_metric_tuples(result, len(ctx.nav_df))
    written = spec.writer(
        ctx.conn, ctx.isin, rows, spec.horizon, dry_run,
        algorithm_version=_algo(spec.name), batch_id=RUN_BATCH_ID, metric_version=METRIC_VERSION,
    )
    return written


def _family_evaluated(spec: MetricFamilySpec, ctx: _FundMetricCtx, written: int, want_fn: Callable[[str], bool]) -> bool:
    """Did this run establish what `spec` publishes for the fund, "nothing" included? Only then may the rows it did not rewrite be swept (FND-0438). A gate on the FUND (its history, its nature, its sample) is an
    answer: the family has nothing to say about it today. A missing GLOBAL input (macro factors, regime history, an FX series) is not: an outage must never delete."""
    if not want_fn(spec.name):
        return False
    if (spec.requires_has_macro and not ctx.macro_loaded) or (spec.requires_nonempty_regime and ctx.regime_df.empty):
        return False
    return written > 0 or spec.inputs_present is None or spec.inputs_present(ctx)


def _write_metric_alerts(
    conn: "psycopg.Connection",
    alert_rows: list[dict],
    dry_run: bool,
    logger=None,
) -> int:
    """Escribe fund_metric_alerts (estado actual — INSERT OR REPLACE).

    La tabla es current-state: se sobreescribe la alerta existente.
    Devuelve el nº de filas escritas.

    FND-0415: the upsert key holds the metric name, so a rename (roll_max_dd -> max_dd) or a
    (metric, window) the run no longer evaluates left its old row behind for good. In the SAME
    transaction as the upsert, each fund present in `alert_rows` loses the rows whose
    (metric, window_label) this run did not produce: its alert set is replaced, as
    prune_timeseries replaces its rolling series. A fund absent from `alert_rows` (outside the
    run's category snapshot) is not touched; a dry run writes and deletes nothing.
    """
    if not alert_rows or dry_run:
        return 0
    sql = """
        INSERT INTO fund_metric_alerts
            (isin, metric, window_label, level, rule_code,
             value, reference_value, ref_type)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (isin, metric, window_label) DO UPDATE SET
            level = excluded.level, rule_code = excluded.rule_code,
            value = excluded.value, reference_value = excluded.reference_value,
            ref_type = excluded.ref_type, detected_at = DEFAULT
    """
    data = [
        (
            r["isin"], r["metric"], r["window"],
            r["level"], r["rule_code"],
            r.get("value"), r.get("reference_value"), r.get("ref_type"),
        )
        for r in alert_rows
    ]
    produced = sorted({(r["isin"], r["metric"], r["window"]) for r in alert_rows})
    prune_sql = """
        DELETE FROM fund_metric_alerts a
        WHERE a.isin = ANY(%s)
          AND NOT EXISTS (
              SELECT 1 FROM unnest(%s::text[], %s::text[], %s::text[]) AS p(isin, metric, window_label)
              WHERE p.isin = a.isin AND p.metric = a.metric AND p.window_label = a.window_label)
    """
    # `except sqlite3.OperationalError` below: SQLite-only by design, verified safe under Postgres
    # — see _upsert_metric_state()'s comment above for the full reasoning (same retry-wrapper shape).
    begin_immediate(conn)
    try:
        executemany(conn, sql, data)
        n_pruned = conn.execute(prune_sql, (
            sorted({k[0] for k in produced}),
            [k[0] for k in produced], [k[1] for k in produced], [k[2] for k in produced],
        )).rowcount
        conn.execute("COMMIT")
        if n_pruned and logger is not None:
            logger.info(f"[ROLLING] FND-0415: {n_pruned} alertas obsoletas eliminadas (fondos evaluados en esta corrida)")
        return len(data)
    except Exception:
        conn.execute("ROLLBACK")
        raise


def _quarantine_invalid_nav(
    conn: "psycopg.Connection",
    isin: str,
    dry_run: bool,
) -> int:
    """FND-0164: fail closed when validate_nav() rejects a fund's NAV series.

    Skipping the fund (the previous behaviour) left its OLD metrics, rolling series, alerts and
    input hash in place, so a fund whose Morningstar series is garbage (>8x jumps) kept
    metrics with false -97% drawdowns and stayed eligible for P3 scoring. Now the fund's derived
    rows are removed and nav_sources.data_status is set to 'INVALID_NAV'. Recovery is automatic:
    once validate_nav() passes again the next run recomputes the fund (its hash is gone) and
    _clear_invalid_nav_flag() puts data_status back to 'OK'. Returns the metric rows deleted.
    """
    if dry_run:
        return 0
    begin_immediate(conn)
    try:
        n = _delete_fund_derived_rows(conn, isin)
        conn.execute(
            "UPDATE nav_sources SET data_status='INVALID_NAV' WHERE isin=%s", (isin,)
        )
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    return n


def _validate_ccy_excluded_nav(conn: "psycopg.Connection", isin: str) -> tuple:
    """FND-0501 step 4: the price checks for a fund the EUR view excludes, run on its class-currency series (load_nav
    returns such a fund empty, so validate_nav never ran and LU2536453348 / LU2536454403, x1013 and x0.028 jumps, stayed
    'OK'). Same two checks as the main path's monthly series: validate_nav, then validate_nav_stale_flat. (ok, err)."""
    raw = load_nav_class_currency(conn, isin)
    if raw.empty:
        return True, None
    ok, err = validate_nav(raw)
    if ok:
        ok, err = validate_nav_stale_flat(raw)
    return ok, err


def _reset_invalid_nav_flag(conn: "psycopg.Connection", isin: str, dry_run: bool) -> None:
    """FND-0501 step 4: an excluded fund never reaches the compute, so the reset after a successful compute never runs
    for it; once its class-currency series passes the checks again, INVALID_NAV goes back to 'OK' here. Own transaction,
    like _quarantine_invalid_nav."""
    if dry_run:
        return
    begin_immediate(conn)
    try:
        conn.execute("UPDATE nav_sources SET data_status='OK' WHERE isin=%s AND data_status='INVALID_NAV'", (isin,))
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise


def _delete_fund_derived_rows(conn: "psycopg.Connection", isin: str) -> int:
    """Delete everything P2 derived for one fund (metrics, rolling series, alerts, cache hash).
    Runs inside the caller's transaction. Returns the fund_metrics rows deleted."""
    n = conn.execute("DELETE FROM fund_metrics WHERE isin=%s", (isin,)).rowcount
    conn.execute("DELETE FROM fund_metric_timeseries WHERE isin=%s", (isin,))
    conn.execute("DELETE FROM fund_metric_alerts WHERE isin=%s", (isin,))
    conn.execute("DELETE FROM fund_metric_state WHERE isin=%s", (isin,))
    return n


def _clear_short_horizon_rows(
    conn: "psycopg.Connection",
    isin: str,
    horizon: str,
    dry_run: bool,
) -> int:
    """FND-0177: the daily tail window of a short horizon failed validate_nav(). Remove that
    horizon's metrics so an earlier run's values (computed before the glitch entered the window)
    are not served as current. Runs inside the caller's per-fund transaction (no BEGIN/COMMIT here)
    and touches only this horizon: the fund's monthly metrics and its eligibility are unaffected.
    Recovery is automatic once the window is clean again. Returns the rows deleted."""
    if dry_run:
        return 0
    return conn.execute(
        "DELETE FROM fund_metrics WHERE isin=%s AND horizon=%s", (isin, horizon)
    ).rowcount


def _clear_insufficient_history(
    conn: "psycopg.Connection",
    isin: str,
    dry_run: bool,
) -> int:
    """FND-0168: a fund whose FULL monthly NAV series is shorter than MIN_NAV_ROWS cannot be
    computed, and the plain `continue` it used to get left whatever metrics an earlier run wrote,
    so P3 kept scoring it on stale values and the freshness gate counted it as an old CALC_VERSION.
    Same fail-closed treatment as _quarantine_invalid_nav, minus the nav_sources flag: the NAV is
    not invalid, just short, and the fund recovers by itself once it has MIN_NAV_ROWS observations
    (its hash is gone, so the next run recomputes it). Returns the metric rows deleted."""
    if dry_run:
        return 0
    begin_immediate(conn)
    try:
        n = _delete_fund_derived_rows(conn, isin)
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    return n


def _alert_quarantine(run_id: str, n_quarantined: int) -> None:
    """FND-0164: open (or append to) a backlog ticket when a run quarantines more funds than
    P2_QUARANTINE_ALERT_THRESHOLD. A handful is normal Morningstar noise; a spike is a source problem.
    Inert without FONDOS_BACKLOG_PG_DSN and never raises (shared.backlog_client contract)."""
    try:
        from shared.backlog_client import report_incident
        report_incident(
            object_name="P2 NAV quarantine",
            object_type="JOB",
            title=f"P2 run quarantined {n_quarantined} funds with invalid NAV (> {P2_QUARANTINE_ALERT_THRESHOLD})",
            scenario_description=(
                f"run_id={run_id}: validate_nav() rejected {n_quarantined} funds; their metrics were cleared "
                "and nav_sources.data_status set to INVALID_NAV. Query p2_pipeline_log WHERE step='NAV_LOAD' "
                "AND status='QUARANTINE' for the list; compare the Morningstar chart payloads (FND-0164)."
            ),
        )
    except Exception:
        pass


def _log(
    conn: "psycopg.Connection",
    isin: str,
    step: str,
    status: str,
    horizon: str | None,
    message: str | None,
    dry_run: bool,
) -> None:
    """EFF-2: skips own BEGIN/COMMIT when caller already has an open transaction."""
    if dry_run:
        return
    ph = "%s"
    sql = (
        "INSERT INTO p2_pipeline_log"
        " (isin, step, status, horizon, metric_version, message, batch_id)"
        f" VALUES ({ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph})"
    )
    args = (isin, step, status, horizon, METRIC_VERSION, message, RUN_BATCH_ID)
    # EFF-2: skip own transaction when the caller batches for us
    if in_transaction(conn):
        conn.execute(sql, args)
        return
    # `except sqlite3.OperationalError` below: SQLite-only by design, verified safe under Postgres
    # — see _upsert_metric_state()'s comment above for the full reasoning (same retry-wrapper shape).
    begin_immediate(conn)
    try:
        conn.execute(sql, args)
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    return


# ============================================================
# Calculo de un horizonte
# ============================================================

def _nav_data_freshness_delta(
    nav_df: pd.DataFrame, horizon: str, as_of: "pd.Timestamp | None" = None,
) -> list[dict]:
    """FND-0021 (2026-09-27, BI-02): days since the fund's last NAV, as one fund_metrics row.

    Only meaningful on since_inception -- a crisis/rolling horizon slice ends years ago by
    construction, so the same computation there would always report a large, misleading delta.
    Pure (no DB, no clock dependency beyond the optional `as_of` override) so it is directly
    testable; `_process_horizon` is the only caller and appends the result to its own metric list.

    Scope note: the ticket's other half ("auto-trigger FORCE_REFRESH if >45 days") is deliberately
    NOT implemented -- it would be P2 writing into P1's fund_kiid_metadata.KIID_Status, a new
    cross-layer write with no existing precedent (AGENTS.md's only P1<-P2 feedback is P1 READING
    P2's srri_nav, never P2 writing into P1's tables), and the same class of "automate an action
    with a real side effect" decision this session deferred to the owner elsewhere (FND-0100).
    """
    if horizon != "since_inception" or nav_df.empty:
        return []
    last_nav_date = pd.to_datetime(nav_df["date"]).max()
    today = as_of if as_of is not None else pd.Timestamp.today().normalize()
    delta_days = (today - last_nav_date).days
    return [{
        "metric": "nav_data_freshness_delta", "value": float(delta_days),
        "real_flag": 0, "source_rows": len(nav_df),
    }]


def _process_horizon(
    isin: str,
    nav_df: pd.DataFrame,
    ipc_df: pd.DataFrame | None,
    horizon: str,
    conn: "psycopg.Connection",
    dry_run: bool,
    rf_rate_df: pd.DataFrame | None = None,
) -> int:
    """Calcula y persiste todas las metricas para un horizonte dado."""
    if len(nav_df) < MIN_NAV_ROWS:
        _log(conn, isin, "CALC", "SKIP", horizon,
             f"Solo {len(nav_df)} filas NAV (minimo {MIN_NAV_ROWS})", dry_run)
        return 0

    # -- Tipo libre de riesgo alineado a la fecha fin de este horizonte -----
    # AUDITORIA_ESTADISTICA.md §2.9 (2026-09-13): esta llamada usaba antes
    # RISK_FREE_RATE_ANN plana mientras compute_rolling_rows() (write-path de
    # fund_metric_timeseries) ya usaba rf_series alineada por fecha (§4g) —
    # una asimetria de FORMULA real entre los dos write-paths de sharpe/
    # sortino (SCALAR_EQUALS_TIMESERIES), no solo staleness de datos.
    # resolve_rf_rate replica el mismo ffill/bfill para un solo punto.
    # FND-0489 D1: con SHARPE_RF_PERIOD_MEAN_ENABLED, la media del tipo mensual sobre los meses de rentabilidad de la ventana
    # (shared/risk_free.py, misma definicion que compute_rolling_rows y el PIT); OFF = el tipo del ultimo mes (resolve_rf_rate).
    rf_for_horizon = horizon_rf_rate(nav_df["date"], rf_rate_df, RISK_FREE_RATE_ANN)

    # -- Metricas de riesgo ------------------------------------
    risk_df = compute_risk_metrics(nav_df, ipc_df, rf_for_horizon)
    risk_metrics = risk_df.to_dict("records")
    for m in risk_metrics:
        m["source_rows"] = len(nav_df)

    # -- Metricas de consistencia ------------------------------
    cons_metrics = []
    for metric, value, real_flag in consistency_metrics(nav_df, ipc_df):
        cons_metrics.append({
            "metric": metric,
            "value": value,
            "real_flag": real_flag,
            "source_rows": len(nav_df),
        })

    cons_metrics += _nav_data_freshness_delta(nav_df, horizon)

    all_metrics = risk_metrics + cons_metrics
    written = _write_metrics(
        conn, isin, all_metrics, horizon, dry_run,
        algorithm_version=_algo("risk"), batch_id=RUN_BATCH_ID, metric_version=METRIC_VERSION,
    )
    _log(conn, isin, "CALC", "OK", horizon,
         f"{written} metricas calculadas", dry_run)
    return written


def _write_ytd(
    isin: str,
    nav_df: pd.DataFrame,
    ipc_df: "pd.DataFrame | None",
    conn: "psycopg.Connection",
    dry_run: bool,
) -> int:
    """FND-0426: the year-to-date return (metric `return_cum`, horizon `ytd`), nominal and, when CPI is available, real.

    Cumulative, never annualized, from `returns.ytd_return` (base = last NAV on or before the prior Dec 31 within YTD_BASE_MAX_STALENESS_BDAYS business days;
    a fund launched this year gets the return since its first NAV under metric_version 'ytd_partial'). The fund's `ytd` rows are REPLACED on every call:
    a stale base writes no row, and a fund moving between 'v1' and 'ytd_partial' (a year change) cannot leave the other version behind.
    Runs inside the per-fund transaction of the caller; returns the rows written."""
    _clear_short_horizon_rows(conn, isin, "ytd", dry_run)
    nominal = ytd_return(nav_df)
    if nominal is None:
        return 0
    in_window = (nav_df["date"] >= nominal["base_date"]) & (nav_df["date"] <= nominal["end_date"])
    n_rows = int(in_window.sum())
    metrics = [{"metric": "return_cum", "value": nominal["value"], "real_flag": 0, "source_rows": n_rows}]
    if ipc_df is not None and not ipc_df.empty:
        df_real = deflate_nav(nav_df[["date", "nav"]], ipc_df)
        if not df_real.empty:
            real = ytd_return(pd.DataFrame({"date": df_real["date"], "nav": df_real["nav_real"]}))
            if real is not None:
                metrics.append({"metric": "return_cum", "value": real["value"], "real_flag": 1, "source_rows": n_rows})
    written = _write_metrics(
        conn, isin, metrics, "ytd", dry_run,
        algorithm_version=_algo("risk"), batch_id=RUN_BATCH_ID,
        metric_version="ytd_partial" if nominal["partial"] else METRIC_VERSION,
    )
    _log(conn, isin, "CALC", "OK", "ytd", f"{written} metricas calculadas", dry_run)
    return written


def _write_closed_return(
    isin: str,
    nav_df: pd.DataFrame,
    ipc_df: "pd.DataFrame | None",
    conn: "psycopg.Connection",
    dry_run: bool,
    horizon: str,
    months: int,
) -> int:
    """FND-0492 A1 / FND-0438 2b: the return between two closed month-ends `months` apart (metric `return_cum`, horizon `trailing_<N>m_closed`), nominal and, when CPI is available, real
    over the SAME two month-ends (`returns.closed_month_window`). The fund's rows are REPLACED on every call: a fund without those two closes writes no row and keeps
    none from an earlier run. Report only (no selection input reads it). Runs inside the per-fund transaction of the caller; returns the rows written."""
    _clear_short_horizon_rows(conn, isin, horizon, dry_run)
    nominal = closed_month_window(nav_df, months)
    if nominal is None:
        return 0
    metrics = [{"metric": "return_cum", "value": nominal["value"], "real_flag": 0, "source_rows": nominal["n_rows"]}]
    if ipc_df is not None and not ipc_df.empty:
        df_real = deflate_nav(nav_df[["date", "nav"]], ipc_df)
        if not df_real.empty:
            real = closed_month_window(pd.DataFrame({"date": df_real["date"], "nav": df_real["nav_real"]}), months)
            if real is not None and real["end_date"] == nominal["end_date"] and real["base_date"] == nominal["base_date"]:
                metrics.append({"metric": "return_cum", "value": real["value"], "real_flag": 1, "source_rows": real["n_rows"]})
    written = _write_metrics(
        conn, isin, metrics, horizon, dry_run,
        algorithm_version=_algo("risk"), batch_id=RUN_BATCH_ID, metric_version=METRIC_VERSION,
    )
    _log(conn, isin, "CALC", "OK", horizon, f"{written} metricas calculadas", dry_run)
    return written


# ============================================================
# Pipeline principal
# ============================================================

# All metric families available via --metrics.
# None means "all".
_ALL_METRIC_FAMILIES = frozenset(ALL_FAMILIES)     # single definition: utils/family_versions.py (FND-0236)


def _covers_all_families(metrics_filter: "list[str] | None") -> bool:
    """True when a run recomputes every metric family (FND-0144).

    Only such a run may stamp fund_metric_state's per-fund input hash.
    """
    return metrics_filter is None or _ALL_METRIC_FAMILIES <= set(metrics_filter)

# Bump this string whenever the calculation logic changes to force a
# cache-miss in fund_metric_state even when NAV/IPC inputs are unchanged.
CALC_VERSION: str = "20261213"  # v45 (FND-0438 2b, 2026-12-13): TRAILING_WINDOW_CLOSED_MONTH_ENABLED on: every trailing window runs between two closed month-ends N months apart (rolling_Ny scalar and time series, momentum_1y / _3y) and the closed 1 / 3 / 6 month returns exist. v44 (FND-0426 + FND-0427, 2026-11-16): ROLLING_WINDOW_COVERAGE_ENABLED and YTD_METRIC_ENABLED on: a rolling_Ny value is written only when the NAV history covers N years (span 35 days, continuity), and the cumulative `ytd` metric exists; the risk, rolling and momentum families recompute, the selection diff precedes any promotion. v43 (FND-0405 + FND-0401, 2026-11-12): volatility floor 0.001 on the Sharpe / Sortino / return-to-volatility ratios (RATIO_VOL_FLOOR_ENABLED), minimum-sample floors for slopes and regime statistics;
# the bump makes algorithm_version tell the rows recomputed with the floor from the 20261011 ones (expected: 129 of 155,377 ratio rows withdrawn on 26 funds, selection unchanged). v42 (FND-0253, 2026-10-11): annualise by DATES, not by NAV rows (ANNUALIZATION_BY_DATES_ENABLED on): risk, rolling, regime and
# persistence families; only the 5 funds with an internal NAV gap change value, the bump makes algorithm_version tell recomputed rows from the
# 20261010 ones. v41 (FND-0243 + FND-0235 + FND-0240/0241/0242 release, 2026-10-10): EUR view of every NAV, FX view on the EUR
# investor, interval annualization, month-aligned CPI lookup, Sortino downside-count guard. The fingerprint already changes with the
# switches; the bump makes algorithm_version change too, so beta_shift_audit and the P3 metrics_calc_version gate can tell recomputed rows
# from pre-release rows (with 20261004 kept, both would pass on a half-finished run). v40 (FND-0196, FND-0226, FND-0200, FND-0202): the P2 recompute bundle switched on together (iterative VIF with spread_hy / vix_yoy
# protected and spread_ig dropped, macro factor cleaning of the CN CPI zeros / inf, alpha_persistence peer return from first/last NAV instead of MAX/MIN, capture ratios on a
# month-end grid; flags in shared/config.py) -> next full P2 recomputes every fund (the fingerprint also includes the flags); v39 (FND-0181): beta_m2_global retired from the OLS factor set (VIF 25-532, dropped for every fund; other factors
# are re-screened without it) -> next full P2 recomputes every fund; v38 (FND-0176): m2_global_yoy was garbage (JP unit scale x1e6 + CN/JP extension never ran,
# so the global sum was a constant and YoY ~0 after 2017) -> beta_m2_global 600-1,100 on 172 funds; series rebuilt,
# builder fixed, near-constant factor guard added in macro_sensitivity. Previous: v37 (FND-0138): short_horizon.py kept its own deflation copy
# (exact reindex + ffill().bfill()) that lost the pre-window IPC anchor and gave each short window's
# first date a LATER month's CPI -- 118/120 sampled live windows differed, up to 2.1 pp on
# rolling_6m short_return_cum_real (real_flag=1, metric_version d1). Now calls deflate_nav().
# Only the d1 real metric changes value; the bump forces the recompute (owner-run).
#
# v36 (FND-0114): rolling_stats.py::compute_rolling_rows() was
# the last module still reimplementing deflation locally (exact-date merge + positional
# ffill/bfill) instead of calling deflate_nav() -- the same class of defect v35 already fixed in
# consistency.py, duplicated here (P#11). The positional ffill/bfill could, in theory, backfill a
# NAV date earlier than the first available IPC observation with a LATER ipc value (look-ahead)
# instead of the earliest known one; 0 live ISINs are affected today (verified 2026-09-27,
# 3,711/3,711 nominal/real pairs match exactly) because ipc_df is passed unsliced here too, but
# the structural risk remained for any fund whose NAV history starts before IPC coverage begins.
# Switched compute_rolling_rows() to call deflate_nav() directly; the two consolidated
# diagnostics reasons ("no-date-match"/"ipc0-zero") became one ("deflation-unavailable") since
# deflate_nav() doesn't expose which internal branch produced an empty result.
#
# v35: deflate_nav() switched from
# reindex+ffill+bfill to pd.merge_asof(direction='backward'), and
# run_pipeline.py stopped pre-slicing ipc_df to each window before calling
# it. v34's reindex-based fix (previous CALC_VERSION) closed the systemic
# inner-join bug but left a second, narrower one: reindex(nav_df['date'])
# can only ffill using values that survive the reindex, so a window's own
# FIRST date (if it doesn't exactly match an IPC date) had no earlier
# anchor to propagate from and silently bfilled a LATER ipc value instead —
# this broke SCALAR_EQUALS_TIMESERIES specifically for rolling_3y (not
# 1y/2y/5y/10y, whose windows more often happened to start on an
# ipc-aligned date). merge_asof searches ipc_df's actual range regardless
# of reindex-target overlap, and the caller no longer restricts that range.
# Also fixed the same inner-join bug in consistency.py::consistency_metrics
# (it had reimplemented deflation locally instead of calling deflate_nav).

# ── v26 audit columns ──────────────────────────────────────────────────────
# RUN_BATCH_ID is set once at the start of run() and written to every Gold row
# produced in that invocation. It correlates fund_metrics / fund_metric_timeseries
# rows and p2_pipeline_log entries back to a single pipeline run.
# Initialized here as a sentinel; actual value is always set before any write.
RUN_BATCH_ID: str = ""


def _new_batch_id() -> str:
    """Return a unique, human-readable batch id for the current run.

    Format: ``P2-YYYYMMDD_HHMMSS-<6-hex>``
    Pure function (no side effects) — easy to unit-test (R-7).
    """
    return f"P2-{datetime.now():%Y%m%d_%H%M%S}-{uuid4().hex[:6]}"

# P3-consumed metric surface — used by [COVERAGE] observability line to baseline
# distinct-ISIN coverage across runs. Update this tuple whenever P3's scoring
# model adds or removes a consumed metric. Source of truth: proyecto3/AGENTS.md, Scoring Layer 2.
#
# NOTE: P3 fund_scorer loads return_ann with real_flag=1 and renames it to
# return_ann_real internally.  coverage_snapshot() queries by DB metric name;
# "return_ann" (no suffix) covers both nominal and real rows and gives the
# correct ISIN count.  Do NOT use "return_ann_real" here — it is a P3-internal
# alias, not a metric stored in fund_metrics.
_P3_CONSUMED_METRICS: tuple[str, ...] = (
    "return_ann",          # DB name; P3 reads real_flag=1 and aliases → return_ann_real
    "sharpe",
    "max_dd",
    "alpha_persistence",
    "capture_ratio",
    "momentum_rank",
)


def _run_dq_gate(conn, logger) -> bool:
    """The data-quality gate on the whole stored universe (shared/p2_dq_gate.py, FND-0438), read-only, after the last write and before the matviews. Logs the full result and leaves one p2_pipeline_log row per
    rule (step DQ_GATE, the rule in `horizon`). Returns False only when the run must fail: mode ENFORCE and a HARD finding, or a gate that could not run (what was not established is not a pass).
    In SHADOW nothing it finds, and no error of its own, changes the run."""
    mode = str(shared_config.P2_DQ_GATE_MODE).upper()
    if mode == "OFF":
        return True
    t0 = time.time()
    try:
        res = p2_dq_gate.run_gate(conn, mode)
        conn.rollback()                                          # end the read transaction before the log rows
        for line in p2_dq_gate.report_lines(res, mode):
            logger.info(line)
        logger.info(f"[P2-DQ-GATE] evaluated in {time.time() - t0:.0f}s")
        for rule in p2_dq_gate.RULES:
            found = [f"{f.severity} {f.code} {f.n_rows} rows/{f.n_funds} funds: {f.detail}" for f in res.findings if f.rule == rule]
            _log(conn, None, "DQ_GATE", res.rule_status(rule), rule, (f"mode={mode} " + (" || ".join(found) or "no finding"))[:4000], False)
        return mode != "ENFORCE" or res.verdict != "FAIL"
    except Exception as exc:  # noqa: BLE001 -- a defect of the gate must not stop a run in SHADOW
        conn.rollback()
        logger.warning(f"[P2-DQ-GATE] mode={mode}: the gate did not run ({type(exc).__name__}: {exc})")
        return mode != "ENFORCE"


def _refresh_gold_matviews(conn, logger) -> bool:
    """Refreshes the BI matviews (gold.mv_*) once, after the last per-ISIN commit (FND-0077).
    Non-fatal by design: a stale BI layer must not fail a P2 run whose metrics are already
    committed. Returns True on success. No-op (False) on SQLite, which has no matviews."""
    try:
        conn.execute("SELECT control.refresh_gold_matviews()")
        conn.commit()
        logger.info("[MATVIEW] gold.mv_* refreshed")
        return True
    except Exception as exc:
        try:
            conn.rollback()
        except Exception:
            pass
        logger.warning(f"[MATVIEW] refresh_gold_matviews failed (non-fatal): {exc}")
        return False


def run(
    isins: list[str] | None = None,
    horizons_filter: list[str] | None = None,
    metrics_filter: list[str] | None = None,    # v27 — metric families
    from_date: str | None = None,               # v27 — NAV start clip
    to_date: str | None = None,                 # v27 — NAV end clip
    force: bool = False,                        # v27 — bypass hash cache
    dry_run: bool = False,
    resume: bool = False,
    max_new_per_run: int = 0,                   # §4d — cap cold-start (0 = unlimited)
                                                  # FONDOS_DB_BACKEND (default "sqlite"); explicit
                                                  # "sqlite"/"postgres" overrides it for this run
                                                  # only, without touching the global switch.
) -> int:
    """
    Ejecuta el pipeline P2 completo o parcial.

    Todos los parámetros son opcionales; sin ellos procesa 3219 fondos completo.
    Consulta la docstring del módulo para descripción de cada parámetro.
    """
    # ---- Setup ------------------------------------------------
    global _ABORT, RUN_BATCH_ID
    _ABORT = False
    RUN_BATCH_ID = _new_batch_id()   # v26: unique id for this run; written to every Gold row
    # FND-0064: freeze this run's own category-returns cache so every fund in the same category
    # sees the same peer snapshot, regardless of where it falls in this run's processing order
    # (momentum.py's per-run cache would otherwise carry over from any earlier call in this process).
    reset_category_returns_cache()
    _install_signal_handlers()
    _prevent_sleep()

    # Line-buffered stdout/stderr — output visible inmediatamente en log
    try:
        sys.stdout.reconfigure(line_buffering=True)
        sys.stderr.reconfigure(line_buffering=True)
    except AttributeError:
        pass  # fallback: -u flag en el .bat garantiza unbuffered

    run_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    logger = get_pipeline_logger(run_id)

    # Validate metric families
    if metrics_filter is not None:
        unknown = set(metrics_filter) - _ALL_METRIC_FAMILIES
        if unknown:
            n_warnings += 1
            logger.warning(
                f"[PIPELINE] Familias de metricas desconocidas ignoradas: {unknown}"
            )
            metrics_filter = [f for f in metrics_filter if f in _ALL_METRIC_FAMILIES]

    def _want(family: str) -> bool:
        """True si la familia debe calcularse según metrics_filter."""
        return metrics_filter is None or family in metrics_filter

    # FND-0236: per-metric-family versioning. `_wanted_families` = what --metrics asks for; inside the fund loop `_wantf`
    # narrows that to the families the decision says are stale (identical to `_want` while the switch is off).
    _fam_on = _family_versioning_on()
    _wanted_families = frozenset(ALL_FAMILIES if metrics_filter is None else metrics_filter)
    _wantf = _want

    # Backfill flag (defined before try so finally can reference it)
    _is_backfill    = False
    _backfill_reason = ""

    # Counters (defined before try so finally can always reference them)
    t_run_start   = time.time()
    status        = "OK"
    n_processed   = 0
    n_skipped     = 0
    n_errors      = 0
    n_warnings    = 0   # P2-12: logger.warning() call count for RUN_SUMMARY
    n_quarantined = 0   # FND-0164: funds whose NAV failed validate_nav() and were cleared
    n_ccy_excluded = 0  # FND-0243: funds excluded from the EUR view (class currency unknown / no ECB rates)

    def _ccy_summary() -> str:
        # Present only with the EUR view on, so the summary line is byte-identical while it is dormant.
        return f" ccy_excluded={n_ccy_excluded}" if shared_config.EUR_NAV_CONVERSION_ENABLED else ""
    n_ols_funds = n_cond_funds = n_beta_nulled = 0   # FND-0208: macro OLS guard trip rates (calibration evidence)
    fam_run_counts = {f: 0 for f in ALL_FAMILIES}   # FND-0236: funds per family actually run (versioning ON only)
    n_family_seeded = 0                              # FND-0236: funds adopted from the legacy hash, nothing recomputed

    def _fam_summary() -> str:
        """FND-0236: ' fam_run=risk:12,macro:3073,... fam_seeded=N' for the run summary ('' while versioning is off)."""
        if not _fam_on:
            return ""
        return (" fam_run=" + ",".join(f"{f}:{n}" for f, n in fam_run_counts.items())
                + f" fam_seeded={n_family_seeded}")
    defl_skipped  = 0   # v27 pivot: ISINs where rolling_stats.py couldn't build a real series
    ts_pruned_total = 0  # FND-0301: stale rolling rows removed (or, with --dry-run, that WOULD be): reconcile it against the read-only preview
    rows_swept    = 0    # FND-0438: fund_metrics rows deleted because the run no longer produces them
    total_written = 0
    total         = 0
    conn          = None

    try:
        logger.info(
            f"[RUN START] run_id={run_id} dry_run={dry_run} "
            f"metrics_filter={metrics_filter} from_date={from_date} "
            f"to_date={to_date} force={force}"
        )

        assert_release_coupling()   # FND-0243 D4: refuse an inconsistent EUR-view switch state before any connection
        conn = get_connection()
        # FND-0255: build each nature's peer panel once for this run (capture / persistence) instead of re-reading it per fund; bound to this connection
        # and released in the `finally` below. No-op while PEER_PANEL_CACHE_ENABLED is off.
        peer_panel.start_run(conn)

        # EFF-1: the OLS cadence columns (last_ols_quarter / last_ols_nav_count / last_ols_calc_version)
        # are defined in db/pg/35_control.sql. Even a no-op ALTER ... IF NOT EXISTS requires table
        # ownership, so it cannot be issued at runtime under the least-privilege fondos_app role
        # (FND-0072). Instead, fail here, before any work, if the migration has not been applied --
        # not per fund in the middle of a multi-hour run. Scoped to fund_metric_state on purpose.
        assert_schema_alignment(
            conn, tables=("fund_metric_state", "fund_metric_family_state") if _fam_on else ("fund_metric_state",))

        # ── v26: Backfill detection ──────────────────────────────────────────
        # A run is a "backfill" when it forces recomputation of previously
        # calculated rows, either explicitly (--force) or because the algorithm
        # version changed (CALC_VERSION bump). Backfill runs are logged with
        # BACKFILL_START / BACKFILL_END markers in p2_pipeline_log for auditability.
        if force:
            _is_backfill = True
            _backfill_reason = f"--force flag | CALC_VERSION={CALC_VERSION}"
        else:
            try:
                _stored_algo = conn.execute(
                    "SELECT algorithm_version FROM fund_metrics "
                    "WHERE algorithm_version IS NOT NULL LIMIT 1"
                ).fetchone()
                # FND-0236: with versioning on, a row may legitimately carry a family token (CALC_VERSION.override);
                # drift means "not any current token". With it off the set is {CALC_VERSION}: unchanged behaviour.
                _current_tokens = ({family_token(f, CALC_VERSION) for f in ALL_FAMILIES}
                                   if _fam_on else {CALC_VERSION})
                if _stored_algo and _stored_algo[0] and _stored_algo[0] not in _current_tokens:
                    _is_backfill = True
                    _backfill_reason = (
                        f"CALC_VERSION drift: stored={_stored_algo[0]} "
                        f"current={CALC_VERSION}"
                    )
            except Exception:
                # column may not exist yet on first run after migration. Roll back: on Postgres a
                # failed statement aborts the transaction, and every later statement would fail
                # with InFailedSqlTransaction (2026-09-26 transaction-poisoning audit).
                conn.rollback()

        if _is_backfill and not dry_run:
            try:
                ph = "%s"
                conn.execute(
                    "INSERT INTO p2_pipeline_log"
                    " (isin, step, status, horizon, metric_version, message, batch_id)"
                    f" VALUES (NULL, 'BACKFILL_START', 'INFO', NULL, {ph}, {ph}, {ph})",
                    (METRIC_VERSION, _backfill_reason, RUN_BATCH_ID),
                )
                conn.commit()
            except Exception:
                conn.rollback()  # never block the pipeline on audit logging, nor leave the txn aborted
            logger.info(
                f"[BACKFILL] Full recompute initiated | batch_id={RUN_BATCH_ID} | "
                f"reason: {_backfill_reason}"
            )
        # ────────────────────────────────────────────────────────────────────

        # -- Cargar IPC --------------------------------------------
        if not ipc_available(conn, REGION_IPC):
            n_warnings += 1
            logger.warning(
                f"[IPC] No hay datos para '{REGION_IPC}' en series_inflation. "
                "Solo metricas nominales. Carga IPC con macro_discovery antes de P2."
            )
            ipc_df = None
        else:
            ipc_df = load_ipc(conn, REGION_IPC)
            ok, err = validate_ipc(ipc_df)
            if not ok:
                n_warnings += 1
                logger.warning(f"[IPC] Invalido ({err}) — solo metricas nominales")
                ipc_df = None

        # -- Cargar serie RF histórica (§4g — tipo depósito BCE, proxy €STR) ----
        rf_rate_df = load_rf_rate(conn)
        if rf_rate_df.empty:
            n_warnings += 1
            logger.warning(
                "[RF] Sin serie rate_deposit/EU en series_macro — "
                f"Sharpe/Sortino rolling usarán RISK_FREE_RATE_ANN plana ({RISK_FREE_RATE_ANN:.1%}). "
                "Carga datos BCE con macro_discovery antes de P2."
            )
        else:
            logger.info(
                f"[RF] Serie rate_deposit/EU cargada: {len(rf_rate_df)} meses "
                f"({rf_rate_df['date'].min().date()} → {rf_rate_df['date'].max().date()})"
            )

        # -- Cargar factores macro (una vez para todos los fondos) --
        macro_df = load_macro_factors(conn)
        if macro_df.empty:
            n_warnings += 1
            logger.warning(
                "[MacroFactors] Sin factores macro. "
                "Ejecuta macro_discovery antes de P2."
            )
        else:
            excluded = [c for c in ["spread_ig"] if c not in macro_df.columns]
            if excluded:
                logger.warning(
                    f"  [MacroFactors] Factores excluidos por cobertura "
                    f"insuficiente: {excluded}"
                )
            logger.info(
                f"Factores macro: {list(macro_df.columns)} ({len(macro_df)} meses)"
            )

            # -- Auto-build M2 Global si no existe aún ----------------------
            # FND-0176: rebuild also when the stored series is stale or zero-filled, not only when absent.
            _m2_rebuild, _m2_why = ("m2_global_yoy" not in macro_df.columns, "ausente")
            if not _m2_rebuild:
                _m2_rebuild, _m2_why = m2_global_needs_rebuild(conn)
            if _m2_rebuild:
                logger.info(f"  [M2_Global] Reconstruyendo ({_m2_why})...")
                # FND-0293: when the trigger is "estimates precede observed M2" the individual m2_yoy CN / JP rows are stale too -> full rebuild
                rows_built = build_m2_global(conn, dry_run=dry_run, only_global=(
                    "m2_global_yoy" in macro_df.columns and not str(_m2_why).startswith(ESTIMATE_REASON_PREFIX)))
                if rows_built > 0:
                    logger.info(
                        f"  [M2_Global] {rows_built} registros construidos. "
                        "Recargando factores..."
                    )
                    macro_df = load_macro_factors(conn)
                else:
                    n_warnings += 1
                    logger.warning(
                        "  [M2_Global] No se pudo construir (datos insuficientes)"
                    )

        # -- Cargar historico de regimenes --
        regime_df = load_regime_history(conn)
        if regime_df.empty:
            n_warnings += 1
            logger.warning(
                "[RegimeReturns] Sin historico de regimenes. "
                "Ejecuta macro_discovery y m2_global_builder antes de P2."
            )
        else:
            n_reg = (
                regime_df["regime"].nunique()
                if "regime" in regime_df.columns
                else "?"
            )
            logger.info(
                f"[RegimeReturns] Historico cargado: {len(regime_df)} meses | "
                f"{n_reg} regimenes distintos"
            )

        # -- Universo de ISINs -------------------------------------
        _isins_explicit = isins is not None  # P2-04: bypass preflight on targeted runs
        if isins is None:
            # P2-01 fix: get_isins_with_nav keeps ISINs present in fund_master
            # (INNER JOIN) and not STALE_FROZEN. FND-0461: each exclusion is
            # counted by its cause, so only a missing fund_master row (or counts
            # that do not reconcile) is a warning; STALE_FROZEN is by design.
            isins = get_isins_with_nav(conn)
            _p201_warn, _p201_msg = p2_01_check(nav_universe_exclusions(conn), len(isins))
            if _p201_warn:
                n_warnings += 1
                logger.warning(_p201_msg)
            else:
                logger.info(_p201_msg)

        if not isins:
            logger.info(
                "No hay ISINs con datos NAV en fund_nav_monthly. "
                "Pipeline finalizado."
            )
            return

        # RECALCULATE_METRICS forzados (siempre consultados)
        force_recalc_isins: set[str] = {
            r[0] for r in conn.execute(
                "SELECT isin FROM nav_sources WHERE data_status='RECALCULATE_METRICS'"
            ).fetchall()
        }

        # ── P2-04 Preflight: abort early when no new NAV ──────────────────────
        if not force and not _isins_explicit:
            _pf_new, _pf_never, _pf_total = count_isins_with_new_nav(
                conn, METRIC_VERSION
            )
            _pf_forced = len(force_recalc_isins)

            # Also gate on IPC freshness: new IPC rows change every fund's
            # input hash even when NAV is unchanged.  A single global check
            # suffices because IPC is a shared time series.
            _ph_pf = "%s"
            _pf_last_calc = conn.execute(
                f"SELECT MAX(calculated_at) FROM fund_metric_state "
                f"WHERE metric_version={_ph_pf}",
                (METRIC_VERSION,),
            ).fetchone()[0]
            _pf_ipc_max = conn.execute(
                "SELECT MAX(date) FROM series_inflation WHERE geography='ES'"
            ).fetchone()[0]
            _pf_ipc_newer = bool(
                _pf_ipc_max and _pf_last_calc and _pf_ipc_max > _pf_last_calc
            )

            _pf_need = _pf_new + _pf_never + _pf_forced
            logger.info(
                f"[P2-04] Preflight: {_pf_total} ISINs universo | "
                f"{_pf_never} sin calculo previo | "
                f"{_pf_new} con NAV nuevo | "
                f"{_pf_forced} forzados (RECALCULATE_METRICS) | "
                f"IPC {'ACTUALIZADO' if _pf_ipc_newer else 'sin cambios'}"
            )

            if _pf_need == 0 and not _pf_ipc_newer:
                logger.info(
                    "[P2-04] ABORT: Sin datos nuevos desde el ultimo calculo. "
                    "Usa --force para recalcular igualmente."
                )
                _log(
                    conn, None, "PREFLIGHT", "ABORT_NO_NEW_NAV", None,
                    f"0/{_pf_total} ISINs con datos nuevos — todos up-to-date",
                    dry_run,
                )
                return 0  # P2-12: clean abort → rc=0
        # ──────────────────────────────────────────────────────────────────────

        # Legacy --resume (today-based skip)
        if resume and not dry_run:
            today_str = date.today().isoformat()
            _ph_resume = "%s"
            done = {r[0] for r in conn.execute(
                f"SELECT DISTINCT isin FROM fund_metrics "
                f"WHERE calculation_date = {_ph_resume} AND metric_version = {_ph_resume}",
                (today_str, METRIC_VERSION)
            ).fetchall()}
            isins = [i for i in isins if i not in done or i in force_recalc_isins]
            logger.info(
                f"  [Resume] {len(done)} fondos ya procesados hoy → saltados. "
                f"{len(force_recalc_isins)} con RECALCULATE_METRICS forzados. "
                f"{len(isins)} pendientes."
            )
            if not isins:
                logger.info(
                    "Pipeline completado (todos los fondos ya procesados hoy)."
                )
                return

        # §4d: throttle new-fund cold-starts to avoid runtime spikes on large intakes.
        # New funds = ISINs with no fund_metric_state row → full OLS + series backfill.
        # Deferred ISINs are NOT dropped — they have no state row and will be picked up
        # automatically on the next run.
        if max_new_per_run > 0 and not force:
            import random as _random
            _existing_state = {r[0] for r in conn.execute(
                "SELECT isin FROM fund_metric_state"
            ).fetchall()}
            _new_isins = [i for i in isins if i not in _existing_state]
            if len(_new_isins) > max_new_per_run:
                _deferred = set(_random.sample(_new_isins, len(_new_isins) - max_new_per_run))
                isins = [i for i in isins if i not in _deferred]
                logger.info(
                    f"[P2-THROTTLE] §4d — {len(_new_isins)} fondos nuevos sin estado previo; "
                    f"procesando {max_new_per_run}, diferidos {len(_deferred)} fondos "
                    f"para la siguiente ejecucion (sin fund_metric_state → reprocesados automaticamente)."
                )

        total = len(isins)
        # EFF-1: OLS quarter identifier (YYYY-Q) — stable for the whole run
        current_quarter = f"{date.today().year}-{(date.today().month - 1) // 3 + 1}"
        # In-memory collection for cross-sectional rolling snapshot (avoids 2.5h SQL
        # on 16.6M-row fund_metric_timeseries; fund→{(metric,window,flag):(date,val)}).
        _latest_roll: dict[str, dict[tuple, tuple]] = {}
        logger.info(
            f"Procesando {total} fondos | dry_run={dry_run} | "
            f"OLS cadencia trimestral Q{current_quarter} | "
            f"IPC={'SI' if ipc_df is not None else 'NO'}"
        )

        # FND-0392 (WS0.5 of FND-0391): the peer panel the unshared one-month NAV jump test judges a series against. Loaded once and only while the mode is not OFF; a failed read never
        # stops the run, the test is then simply not evaluated (as with the mode OFF).
        _jump_mode = str(getattr(shared_config, "NAV_UNSHARED_JUMP_MODE", "OFF")).upper()
        _peer_returns = None
        if _jump_mode in ("SHADOW", "ON"):
            try:
                _peer_returns = load_peer_returns(conn)
                logger.info(f"[NAV-JUMP] modo {_jump_mode}: panel de pares cargado ({_peer_returns.n_funds()} fondos)")
            except Exception as exc:  # noqa: BLE001
                logger.warning(f"[NAV-JUMP] no se pudo cargar el panel de pares ({type(exc).__name__}: {exc}); la prueba no se evalua en esta ejecucion")
                _jump_mode = "OFF"

        # ================================================================
        # Per-fund loop
        # ================================================================
        for idx, isin in enumerate(isins, 1):

            # Graceful-abort (SIGINT / SIGBREAK)
            if _ABORT:
                status = "ABORTED"
                n_warnings += 1
                logger.warning(
                    f"[PIPELINE] Abort solicitado — "
                    f"deteniendo tras {n_processed} fondos procesados."
                )
                break

            t_fund = time.time()
            logger.info(
                "", extra=dict(
                    p2_idx=idx, p2_total=total, p2_isin=isin,
                    p2_evt="START", p2_detail="", p2_count="", p2_dur_ms=0,
                )
            )

            _fund_txn_open = False   # EFF-2: guard for per-fund txn rollback in except
            try:
                # ---- NAV load + validation ---------------------------
                nav_df = load_nav(conn, isin)
                # ---- FND-0243: EUR view excluded the fund (owner decision D3) ------------
                # Its class currency is unknown or has no ECB rates, so no EUR metric can be computed; the
                # metrics an earlier run wrote on the class-currency NAV are cleared (fail-closed, same as
                # FND-0168) so P3 never scores them. It recovers by itself once the currency is resolved.
                if eur_excluded(nav_df):
                    # FND-0501 step 4: the price checks first, on the class-currency series, so a garbage series shows INVALID_NAV, not 'OK'
                    if shared_config.NAV_VALIDATE_CCY_EXCLUDED_ENABLED:
                        ok_x, err_x = _validate_ccy_excluded_nav(conn, isin)
                        if not ok_x:
                            n_warnings += 1
                            _log(conn, isin, "NAV_LOAD", "WARN", None, f"{err_x} (serie en divisa de clase; excluido de la vista EUR)", dry_run)
                            n_cleared = _quarantine_invalid_nav(conn, isin, dry_run)   # FND-0164
                            n_quarantined += 1
                            _log(conn, isin, "NAV_LOAD", "QUARANTINE", None,
                                 f"{n_cleared} filas fund_metrics eliminadas; data_status=INVALID_NAV", dry_run)
                            n_skipped += 1
                            continue
                        _reset_invalid_nav_flag(conn, isin, dry_run)
                    n_cleared = _clear_insufficient_history(conn, isin, dry_run)
                    _log(conn, isin, "NAV_LOAD", "CCY_EXCLUDED", None,
                         f"{nav_df.attrs[EUR_ATTR]}: sin divisa de clase convertible a EUR; "
                         f"{n_cleared} filas fund_metrics eliminadas", dry_run)
                    n_ccy_excluded += 1
                    n_skipped += 1
                    continue
                if nav_df.empty:
                    logger.debug(
                        "", extra=dict(
                            p2_idx=idx, p2_total=total, p2_isin=isin,
                            p2_evt="SKIP", p2_detail="sin NAV",
                            p2_count="", p2_dur_ms=round((time.time() - t_fund) * 1000),
                        )
                    )
                    _log(conn, isin, "NAV_LOAD", "SKIP", None, "Sin datos NAV", dry_run)
                    n_skipped += 1
                    continue

                ok, err = validate_nav(nav_df)
                if ok:
                    ok, err = validate_nav_stale_flat(nav_df)               # FND-0383: monthly series only (the daily window below keeps validate_nav alone)
                if ok and _peer_returns is not None:                         # FND-0392: a one-month move the fund's peers did not make (SHADOW logs it, ON quarantines)
                    try:
                        ok_j, err_j = validate_nav_unshared_jump(nav_df, _peer_returns, isin)
                    except Exception as exc:  # noqa: BLE001 -- a defect of this test must never stop the run
                        ok_j, err_j = True, None
                        logger.warning(f"[NAV-JUMP] {isin}: la prueba fallo ({type(exc).__name__}: {exc}); se ignora")
                    if not ok_j:
                        if _jump_mode == "ON":
                            ok, err = False, err_j
                        else:
                            _log(conn, isin, "NAV_JUMP_SHADOW", "WARN", None, err_j, dry_run)
                if not ok:
                    n_warnings += 1
                    logger.warning(
                        "", extra=dict(
                            p2_idx=idx, p2_total=total, p2_isin=isin,
                            p2_evt="SKIP", p2_detail=f"NAV invalido: {err}",
                            p2_count="", p2_dur_ms=round((time.time() - t_fund) * 1000),
                        )
                    )
                    _log(conn, isin, "NAV_LOAD", "WARN", None, err, dry_run)
                    n_cleared = _quarantine_invalid_nav(conn, isin, dry_run)   # FND-0164
                    n_quarantined += 1
                    if n_cleared:
                        _log(conn, isin, "NAV_LOAD", "QUARANTINE", None,
                             f"{n_cleared} filas fund_metrics eliminadas; data_status=INVALID_NAV",
                             dry_run)
                    n_skipped += 1
                    continue

                # ---- Insufficient history (FND-0168) ------------------
                # Judged on the FULL series, before any --from-date/--to-date clipping: a long fund
                # that a targeted recalc merely clipped short must keep its metrics.
                if len(nav_df) < MIN_NAV_ROWS:
                    n_cleared = _clear_insufficient_history(conn, isin, dry_run)
                    if n_cleared:
                        _log(conn, isin, "CALC", "SKIP", None,
                             f"Solo {len(nav_df)} filas NAV (minimo {MIN_NAV_ROWS}); "
                             f"{n_cleared} filas fund_metrics obsoletas eliminadas", dry_run)
                    logger.debug(
                        "", extra=dict(
                            p2_idx=idx, p2_total=total, p2_isin=isin,
                            p2_evt="SKIP", p2_detail=f"historial insuficiente ({len(nav_df)} filas)",
                            p2_count=n_cleared, p2_dur_ms=round((time.time() - t_fund) * 1000),
                        )
                    )
                    n_skipped += 1
                    continue

                # ---- Input-hash idempotency (v27) --------------------
                # Hash computed on FULL nav_df (before any date clipping)
                # so it represents the true data state.
                current_hash = compute_input_hash(
                    nav_df, ipc_df, METRIC_VERSION, effective_calc_version(CALC_VERSION)
                )
                # FND-0236: with the switch on, the decision is per metric family (utils/family_versions.decide_fund);
                # `current_hash` above stays the LEGACY hash, used here only to adopt funds without family state.
                _fam_dec = None
                _fam_cur: dict = {}
                _fam_stored: dict = {}
                if _fam_on:
                    # FND-0292: the peer-group families also depend on the fund's Fund_Nature (its peers), not only on its NAV.
                    _nat_row = conn.execute("SELECT Fund_Nature FROM fund_master WHERE ISIN=%s", (isin,)).fetchone()
                    _fam_cur = current_family_hashes(
                        data_fingerprint(nav_df, ipc_df), METRIC_VERSION, CALC_VERSION, _enabled_bundle_flags(),
                        peer_key=_nat_row[0] if _nat_row else None,
                    )
                    _fam_stored = _get_family_hashes(conn, isin)
                    _fam_dec = decide_fund(
                        _wanted_families, _fam_stored, _fam_cur,
                        force=force or isin in force_recalc_isins,
                        legacy_stored=None if _fam_stored else _get_stored_hash(conn, isin),
                        legacy_current=current_hash,
                    )
                    if _fam_dec.seed:
                        _upsert_family_state(conn, isin, _fam_cur, dry_run)
                        if not dry_run:
                            conn.execute("COMMIT")      # adopted: nothing else will be written for this fund
                        n_family_seeded += 1
                    if _fam_dec.cache_hit:
                        logger.debug(
                            "", extra=dict(
                                p2_idx=idx, p2_total=total, p2_isin=isin,
                                p2_evt="Cache hit", p2_detail=f"families: {_fam_dec.reason}",
                                p2_count="", p2_dur_ms=round((time.time() - t_fund) * 1000),
                            )
                        )
                        n_skipped += 1
                        continue
                    for _f in _fam_dec.run:
                        fam_run_counts[_f] += 1
                elif not force and isin not in force_recalc_isins:
                    stored_hash = _get_stored_hash(conn, isin)
                    if stored_hash == current_hash:
                        elapsed_ms = round((time.time() - t_fund) * 1000)
                        logger.debug(
                            "", extra=dict(
                                p2_idx=idx, p2_total=total, p2_isin=isin,
                                p2_evt="Cache hit", p2_detail=f"hash={current_hash[:8]}",
                                p2_count="", p2_dur_ms=elapsed_ms,
                            )
                        )
                        n_skipped += 1
                        continue

                _wantf = _want if _fam_dec is None else (lambda fam, _run=_fam_dec.run: fam in _run)

                # ---- Optional date-range clipping --------------------
                # (--from-date / --to-date: targeted recalc of a sub-period)
                if from_date:
                    nav_df = nav_df[
                        nav_df["date"] >= pd.Timestamp(from_date)
                    ].reset_index(drop=True)
                if to_date:
                    nav_df = nav_df[
                        nav_df["date"] <= pd.Timestamp(to_date)
                    ].reset_index(drop=True)
                if len(nav_df) < MIN_NAV_ROWS:
                    logger.debug(
                        f"  [{idx}/{total}] {isin} -> NAV demasiado corto "
                        "tras recorte de fechas, saltado"
                    )
                    n_skipped += 1
                    continue

                isin_written = 0
                _evaluated: set = set()     # FND-0438: families whose answer for this fund is known today (what they did not rewrite is swept before the commit)
                _defl_diag: list[dict] = []

                # EFF-2: single transaction for ALL per-fund writes.
                # All write helpers (_write_metrics, _write_timeseries,
                # _replace_beta_set, _log, _upsert_metric_state) check
                # conn.in_transaction and skip their own BEGIN/COMMIT when True.
                # This collapses ~40 lock-acquire/WAL-frame cycles per fund into 1.
                # Reads inside the transaction (load_nav_daily, benchmark lookups,
                # fund_master SELECT) are safe: WAL gives a consistent snapshot.
                _fund_txn_open = False
                if not dry_run:
                    begin_immediate(conn)
                    _fund_txn_open = True

                # ---- Since inception ---------------------------------
                if _wantf("risk"):
                    _evaluated.add("risk")
                    if horizons_filter is None or "since_inception" in horizons_filter:
                        isin_written += _process_horizon(
                            isin, nav_df, ipc_df, "since_inception", conn, dry_run,
                            rf_rate_df=rf_rate_df,
                        )

                # ---- Ventanas de crisis ------------------------------
                if _wantf("risk"):
                    for crisis_name, (start, end) in CRISIS_WINDOWS.items():
                        if horizons_filter and crisis_name not in horizons_filter:
                            continue
                        nav_w = slice_window(nav_df, start, end)
                        if len(nav_w) < MIN_NAV_ROWS:
                            continue
                        # ipc_df pasado SIN recortar (root-cause fix 2026-09-18):
                        # deflate_nav() usa merge_asof(direction='backward'), que
                        # necesita poder buscar hacia atras del inicio de la
                        # ventana para resolver correctamente su propio borde --
                        # recortar ipc_df aqui le quitaba esa capacidad y
                        # corrompia el real_flag=1 de cada ventana. Ver
                        # deflation.py::deflate_nav docstring para el detalle.
                        isin_written += _process_horizon(
                            isin, nav_w, ipc_df, crisis_name, conn, dry_run,
                            rf_rate_df=rf_rate_df,
                        )

                # ---- Horizontes rolling ------------------------------
                # REL-3: date-based slicing (tail(N) puede excluir meses con
                # retraso puntual de publicación).
                if _wantf("risk"):
                    for horizon_name, months in ROLLING_WINDOWS.items():
                        if horizons_filter and horizon_name not in horizons_filter:
                            continue
                        nav_w = trailing_window(nav_df, months)      # FND-0302: the one definition of a rolling window (momentum shares it)
                        if shared_config.ROLLING_WINDOW_COVERAGE_ENABLED and not window_coverage_ok(nav_df, months):
                            # FND-0427: the history does not cover this horizon. No value is written, and an earlier run's row (a partial window
                            # stored as if it were the full horizon) must not be served as current: delete this (isin, horizon).
                            _clear_short_horizon_rows(conn, isin, horizon_name, dry_run)
                            _log(conn, isin, "CALC", "SKIP", horizon_name,
                                 f"Historial no cubre la ventana ({len(nav_w)} filas en {months} meses)", dry_run)
                            continue
                        if len(nav_w) < MIN_NAV_ROWS:
                            continue
                        # ipc_df pasado SIN recortar -- ver comentario identico
                        # arriba (ventanas de crisis), misma causa raiz.
                        isin_written += _process_horizon(
                            isin, nav_w, ipc_df, horizon_name, conn, dry_run,
                            rf_rate_df=rf_rate_df,
                        )

                    # ---- Year to date (FND-0426) ---------------------
                    if shared_config.YTD_METRIC_ENABLED and (horizons_filter is None or "ytd" in horizons_filter):
                        isin_written += _write_ytd(isin, nav_df, ipc_df, conn, dry_run)

                    # ---- Closed 12 months (FND-0492 A1, report only) ----
                    if shared_config.CLOSED_MONTH_12M_ENABLED and (horizons_filter is None
                                                                    or shared_config.CLOSED_MONTH_12M_HORIZON in horizons_filter):
                        isin_written += _write_closed_return(isin, nav_df, ipc_df, conn, dry_run, shared_config.CLOSED_MONTH_12M_HORIZON, 12)
                    # ---- Closed 1 / 3 / 6 months (FND-0438 2b, T3, report only), on the same anchor ----
                    if shared_config.TRAILING_WINDOW_CLOSED_MONTH_ENABLED:
                        for _h, _m in shared_config.CLOSED_MONTH_SHORT_HORIZONS.items():
                            if horizons_filter is None or _h in horizons_filter:
                                isin_written += _write_closed_return(isin, nav_df, ipc_df, conn, dry_run, _h, _m)

                # ---- Horizontes cortos diarios (v24) -----------------
                if _wantf("short"):
                    nav_daily = load_nav_daily(conn, isin)
                    if not nav_daily.empty:      # no daily series at all is a missing input: nothing is swept
                        _evaluated.add("short")
                        for sh_name, sh_days in SHORT_WINDOWS.items():
                            if horizons_filter and sh_name not in horizons_filter:
                                continue
                            nav_sh  = nav_daily.tail(sh_days).reset_index(drop=True)
                            min_obs = SHORT_WINDOW_MIN_OBS.get(sh_name, 15)
                            if len(nav_sh) < min_obs:
                                _log(conn, isin, "CALC", "SKIP", sh_name,
                                     f"Solo {len(nav_sh)} filas NAV diario "
                                     f"(min {min_obs})", dry_run)
                                continue
                            # FND-0177: validate_nav() above only sees the MONTHLY series; scale
                            # glitches that exist only in fund_nav_daily would reach the short
                            # windows unchecked. Validate the exact window used, and fail closed
                            # for THIS horizon only (the fund's monthly metrics are unaffected).
                            ok_sh, err_sh = validate_nav(nav_sh)
                            if not ok_sh:
                                n_warnings += 1
                                n_sh = _clear_short_horizon_rows(conn, isin, sh_name, dry_run)
                                _log(conn, isin, "CALC", "WARN", sh_name,
                                     f"NAV diario invalido en la ventana ({err_sh}); "
                                     f"{n_sh} filas fund_metrics de {sh_name} eliminadas", dry_run)
                                continue
                            sh_list = compute_short_horizon_metrics(nav_sh, ipc_df)
                            sh_rows = _rows_from_metric_tuples(sh_list, len(nav_sh))
                            isin_written += _write_metrics(
                                conn, isin, sh_rows, sh_name, dry_run,
                                algorithm_version=_algo("short"), batch_id=RUN_BATCH_ID,
                                metric_version=METRIC_VERSION_SHORT,
                            )
                            if sh_rows:
                                _log(conn, isin, "CALC", "OK", sh_name,
                                     f"{len(sh_rows)} metricas cortas (d1)", dry_run)

                # ---- Atributos del fondo ----------------------------
                _ph_fm = "%s"
                _fm = conn.execute(
                    f"""SELECT Fund_Nature, Fund_Currency, Hedging_Policy,
                              Asset_Currency, Geography, Development_Status
                       FROM fund_master WHERE ISIN={_ph_fm}""", (isin,)
                ).fetchone()
                fund_nature        = _fm[0] if _fm else None
                fund_currency      = _fm[1] if _fm else None
                hedging_policy     = _fm[2] if _fm else None
                asset_currency     = _fm[3] if _fm else None
                geography          = _fm[4] if _fm else None
                development_status = _fm[5] if _fm else None

                # ---- Familias que requieren macro data availability --
                _has_macro = not macro_df.empty and len(nav_df) >= MIN_NAV_MACRO
                _ols_ran   = False   # EFF-1: tracks whether OLS was computed this fund

                if _has_macro:
                    # -- Sensibilidad macro (OLS quarterly cadence, EFF-1) --
                    if _wantf("macro"):
                        _skip_ols = _ols_is_fresh(conn, isin, len(nav_df), current_quarter, force=force)
                        if _skip_ols:
                            logger.debug(
                                "", extra=dict(
                                    p2_idx=idx, p2_total=total, p2_isin=isin,
                                    p2_evt="OLS skip",
                                    p2_detail=f"fresh Q{current_quarter}",
                                    p2_count=len(nav_df),
                                    p2_dur_ms=round((time.time() - t_fund) * 1000),
                                )
                            )
                        else:
                            _ols_diag: dict = {}
                            sens_list = compute_macro_sensitivity(
                                nav_df, macro_df,
                                geography=geography,
                                development_status=development_status,
                                diagnostics=_ols_diag,
                                **vif_options_from_config(),            # FND-0196: {} while the flag is off
                            )
                            if sens_list:
                                n_ols_funds += 1
                            if _ols_diag:
                                # FND-0208: condition-guard drops / post-OLS beta circuit breaker
                                n_cond_funds += bool(_ols_diag.get("cond_dropped"))
                                n_beta_nulled += len(_ols_diag.get("beta_nulled", ()))
                                _msg = (f"[FND-0208] macro OLS guards: cond_dropped={_ols_diag.get('cond_dropped', [])} "
                                        f"beta_nulled={_ols_diag.get('beta_nulled', [])}")
                                logger.warning(f"{isin} {_msg}")
                                _log(conn, isin, "CALC", "WARN", "since_inception", _msg, dry_run)
                            sens_rows = _rows_from_metric_tuples(sens_list, len(nav_df))
                            # Use _replace_beta_set (delete+insert, one transaction)
                            # so VIF-dropped factors from prior runs are cleaned up.
                            # Non-beta derived metrics (energy_sensitivity_pct,
                            # hy_spread_sensitivity_pct, macro_r2) are also in
                            # sens_rows and are handled by the INSERT OR REPLACE
                            # inside the helper — orphan risk there is negligible
                            # since they are always recomputed when OLS runs.
                            isin_written += _replace_beta_set(
                                conn, isin, sens_rows, "since_inception", dry_run,
                                algorithm_version=_algo("macro"), batch_id=RUN_BATCH_ID,
                                metric_version=METRIC_VERSION,
                            )
                            _ols_ran = True

                # -- Momentum / Capture / Persistencia / FX / Regimen --
                # Registry-driven (P2 canonicalización, 2026-09-14): these 5
                # families share the exact "gate + compute + _write_metrics"
                # shape (previously a copy-pasted block each). See
                # MetricFamilySpec / _PER_FUND_METRIC_FAMILIES above for the
                # gate definitions this loop evaluates, and the docstring
                # there for which families are deliberately NOT registry-driven.
                _fund_ctx = _FundMetricCtx(
                    isin=isin, conn=conn, nav_df=nav_df,
                    fund_nature=fund_nature, fund_currency=fund_currency,
                    hedging_policy=hedging_policy, asset_currency=asset_currency,
                    regime_df=regime_df, has_macro=_has_macro, macro_loaded=not macro_df.empty,
                )
                for _spec in _PER_FUND_METRIC_FAMILIES:
                    _n_spec = _run_metric_family(_spec, _fund_ctx, dry_run, _wantf)
                    isin_written += _n_spec
                    if _family_evaluated(_spec, _fund_ctx, _n_spec, _wantf):
                        _evaluated.add(_spec.name)
                # The macro OLS: evaluated when it ran, or when the fund's own history is too short for it; a fit kept by its quarterly cadence is current, not a leftover.
                if _ols_ran or (_wantf("macro") and not macro_df.empty and not _has_macro):
                    _evaluated.add("macro")

                # -- Indicadores rolling (v26 — ROLLING_STATS_ENABLED) --
                # v28: pctile_self computed here from roll_rows (already in RAM),
                # eliminating the post-loop full-table read for the self-percentile.
                if _wantf("rolling") and ROLLING_STATS_ENABLED:
                    _evaluated.add("rolling")
                    _uncovered: set = set()          # FND-0443: windows the coverage rule rejected; the pruner clears their old rows
                    roll_rows = compute_rolling_rows(
                        isin, nav_df,
                        rolling_windows=ROLLING_WINDOWS,
                        min_obs=MIN_NAV_ROWS,
                        ipc_df=ipc_df,
                        periods_per_year=12,
                        risk_free_rate=RISK_FREE_RATE_ANN,         # fallback scalar
                        rf_series=rf_rate_df if not rf_rate_df.empty else None,  # §4g
                        deflation_diagnostics=_defl_diag,
                        uncovered_windows=_uncovered,
                    )
                    # v27 pivot follow-up (§pivot plan "Deflation detection"): rolling_stats.py's
                    # exact-date IPC merge can skip a whole ISIN's real series (never a single date
                    # -- the merge is followed by ffill/bfill). Zero live ISINs hit this as of
                    # 2026-09-27 (3,711/3,711 paired), but has_real=false now always has a visible
                    # cause instead of silently looking identical to "not yet computed".
                    for _diag in _defl_diag:
                        n_warnings += 1
                        defl_skipped += 1
                        logger.warning(
                            "", extra=dict(
                                p2_idx=idx, p2_total=total, p2_isin=isin,
                                p2_evt="DEFL-SKIP", p2_detail=_diag["reason"],
                                p2_count="", p2_dur_ms="",
                            )
                        )
                    # FND-0301: the fund's rolling history is replaced, not only upserted: dates this run no longer computes (provisional
                    # open-month rows, business-day stamps now on a month-end label) are removed in the same per-fund transaction. With
                    # --dry-run nothing is deleted and the count is what WOULD go (the pre-flight preview).
                    if not shared_config.ROLLING_UNCOVERED_PRUNE_ENABLED:      # FND-0443 (OFF): deleting the leftovers is the owner's order
                        _uncovered.clear()
                    ts_pruned = _prune_timeseries(conn, isin, roll_rows, dry_run, uncovered_windows=_uncovered)
                    ts_pruned_total += ts_pruned
                    if ts_pruned:
                        _log(conn, isin, "ROLLING", "PRUNE", "all_windows",
                             f"{ts_pruned} filas timeseries rolling {'a podar (dry-run)' if dry_run else 'podadas'}", dry_run)
                    ts_written = _write_timeseries(
                        conn, roll_rows, dry_run,
                        algorithm_version=_algo("rolling"), batch_id=RUN_BATCH_ID,
                    )
                    if ts_written:
                        _log(conn, isin, "ROLLING", "OK", "all_windows",
                             f"{ts_written} filas timeseries rolling", dry_run)

                    # Collect latest (date, value) per (metric, window, real_flag) for
                    # post-loop cross-sectional snapshot — avoids the 2.5h SQL query.
                    if roll_rows:
                        fund_latest: dict = {}
                        for _r in roll_rows:
                            _k = (_r["metric"], _r["window"], int(_r["real_flag"]))
                            _ex = fund_latest.get(_k)
                            if _ex is None or _r["date"] > _ex[0]:
                                fund_latest[_k] = (_r["date"], _r["value"])
                        if fund_latest:
                            _latest_roll[isin] = fund_latest

                    # pctile_self: percentil temporal del último valor vs propio
                    # historial. roll_rows ya está en RAM — no se necesita leer la DB.
                    if roll_rows:
                        fund_ts_df = pd.DataFrame(roll_rows)
                        self_snaps = compute_timeseries_snapshots(
                            fund_ts_df, category_df=None, min_self_obs=12
                        )
                        self_by: dict[str, list] = {}
                        for r in self_snaps:
                            self_by.setdefault(r["window"], []).append({
                                "metric":      r["metric"],
                                "value":       r["value"],
                                "real_flag":   r["real_flag"],
                                "source_rows": r.get("source_rows"),
                            })
                        for w_name, w_rows in self_by.items():
                            isin_written += _write_metrics(
                                conn, isin, w_rows, w_name, dry_run,
                                algorithm_version=_algo("rolling"), batch_id=RUN_BATCH_ID,
                                metric_version=METRIC_VERSION,
                            )

                # ---- What the evaluated families no longer produce (FND-0438, FND-0401) ----
                # Same transaction as the writes above. Not on a clipped series (--from-date / --to-date): there a missing window says nothing about the fund.
                if shared_config.P2_STALE_ROW_SWEEP_ENABLED and not (from_date or to_date):
                    _n_swept = _sweep_unproduced(conn, isin, _evaluated, RUN_BATCH_ID, dry_run, horizons=horizons_filter,
                                                 real_available=ipc_df is not None and not _defl_diag)
                    rows_swept += _n_swept
                    if _n_swept:
                        _log(conn, isin, "SWEEP", "OK", None, f"{_n_swept} filas fund_metrics que la ejecucion ya no produce, eliminadas", dry_run)

                # v25: consumir flag RECALCULATE_METRICS (inside per-fund txn)
                if isin_written > 0 and not dry_run:
                    ph = "%s"
                    conn.execute(
                        "UPDATE nav_sources SET data_status='OK' "
                        f"WHERE isin={ph} AND data_status IN ('RECALCULATE_METRICS','INVALID_NAV')",
                        (isin,)
                    )

                # v27: upsert input-hash para skip en proximas ejecuciones
                # FND-0144: fund_metric_state holds ONE hash per fund with no family dimension, so
                # only a run covering every family may stamp it. A scoped --metrics run would
                # otherwise mark the fund as up to date and the next plain run would cache-hit,
                # freezing the families that were not recomputed at the old CALC_VERSION.
                # FND-0236: with versioning on, an established fund is also stamped when this run wrote nothing
                # (a family it never qualifies for) -- see family_versions.families_to_stamp().
                _stamp = (families_to_stamp(_fam_dec, _fam_stored, _fam_cur, isin_written)
                          if _fam_dec is not None else frozenset())
                if isin_written > 0 or _stamp:
                    if _fam_dec is not None:
                        # FND-0236: stamp exactly the families this run evaluated (a scoped run records its own
                        # families instead of being unrecorded); the legacy row, kept for its readers, is stamped
                        # with a composite hash only once every family is current.
                        _upsert_family_state(conn, isin, {f: _fam_cur[f] for f in _stamp}, dry_run)
                        if all(f in _stamp or _fam_stored.get(f) == _fam_cur[f] for f in ALL_FAMILIES):
                            _upsert_metric_state(conn, isin, composite_hash(_fam_cur), dry_run)
                    elif _covers_all_families(metrics_filter):
                        _upsert_metric_state(conn, isin, current_hash, dry_run)
                    # EFF-1: persist OLS quarter so next run in same quarter skips
                    if _ols_ran:
                        _update_ols_state(conn, isin, current_quarter, len(nav_df), dry_run)

                # EFF-2: commit the single per-fund transaction
                if _fund_txn_open:
                    conn.execute("COMMIT")
                    _fund_txn_open = False

                total_written += isin_written
                elapsed_ms = round((time.time() - t_fund) * 1000)
                logger.info(
                    "", extra=dict(
                        p2_idx=idx, p2_total=total, p2_isin=isin,
                        p2_evt="END", p2_detail="",
                        p2_count=isin_written, p2_dur_ms=elapsed_ms,
                    )
                )

                n_processed += 1

            except Exception as exc:
                # EFF-2: rollback the per-fund transaction on any error
                if _fund_txn_open:
                    try:
                        conn.execute("ROLLBACK")
                    except Exception:
                        pass
                    _fund_txn_open = False
                n_errors += 1
                elapsed_ms = round((time.time() - t_fund) * 1000)
                logger.error(
                    traceback.format_exc(), extra=dict(
                        p2_idx=idx, p2_total=total, p2_isin=isin,
                        p2_evt="FUND-ERR", p2_detail=str(exc),
                        p2_count="", p2_dur_ms=elapsed_ms,
                    )
                )
                # Never abort the batch for one fund's error
                continue

        # -- Alarm engine (cross-seccional, post-loop) -----------------
        # v28 memory fix: read ONLY the latest date per (metric,window,real_flag)
        # instead of the full fund_metric_timeseries table (~14 M rows / 5 GB).
        # pctile_self is now computed per-fund in the loop above;
        # this block only needs to produce pctile_cat, zscore_cat, and alerts.
        # Guard: skip on --dry-run (diagnostic runs must not load the cross-fund data).
        # P2-05: skip cross-sectional snapshot when nothing was recomputed this run.
        # _latest_roll is empty → fallback DB query (16.6M-row scan) would fire
        # for no benefit; the previous run's snapshot is still correct.
        # FND-0236: with versioning on, `n_processed > 0` can be true because of a non-rolling family (e.g. a macro-only
        # change); the cross-sectional snapshot then has no fresh per-fund input and must not fall back to the full scan.
        if (_want("rolling") and ROLLING_STATS_ENABLED and not dry_run and n_processed > 0
                and (not _fam_on or fam_run_counts["rolling"] > 0)):
            logger.info(
                "[ROLLING] Calculando snapshot cross-seccional (ultima fecha)..."
            )
            try:
                # Build latest_df for cross-sectional category snapshot.
                # PRIMARY PATH: in-memory collection from per-fund loop (_latest_roll).
                #   Populated for all funds processed in THIS run (not hash-skipped).
                #   Avoids the 2.5h SQL self-join on 16.6M rows.
                # FALLBACK PATH: DB query when most funds were hash-skipped (monthly
                #   incremental runs); DB query is slow but necessary for full coverage.
                if len(_latest_roll) >= max(50, total // 10):
                    logger.info(
                        f"[ROLLING] Usando coleccion en memoria: "
                        f"{len(_latest_roll)} fondos procesados"
                    )
                    _fn_map = {r[0]: r[1] for r in conn.execute(
                        "SELECT ISIN, Fund_Nature FROM fund_master"
                    ).fetchall()}
                    _recs = []
                    for _isin_k, _mv in _latest_roll.items():
                        _fn = _fn_map.get(_isin_k)
                        for (_m, _w, _f), (_dv, _val) in _mv.items():
                            _recs.append({
                                "isin": _isin_k, "metric": _m, "window": _w,
                                "date": _dv, "value": _val, "real_flag": _f,
                                "Fund_Nature": _fn,
                            })
                    latest_df = pd.DataFrame(_recs) if _recs else pd.DataFrame()
                else:
                    # Fallback: DB query (slow on large timeseries; correct for
                    # hash-skip-dominated runs). compute_category_snapshot handles
                    # per-fund latest internally after BUG-ROLL-LATEST-B fix.
                    logger.info(
                        f"[ROLLING] Fallback DB query (solo {len(_latest_roll)} "
                        "fondos en memoria — mayoría hash-skipped)"
                    )
                    # This is the exact self-join the migration plan calls out as the reason
                    # gold.mv_fmts_peer_stats/mv_fmts_latest exist (2.5h against the base tables on
                    # the full 32M-row table) — left querying the base tables (see db_readers.py::
                    # load_latest_rolling_metrics_for_category_snapshot for the query itself)
                    # deliberately, since this fallback path only ever runs on a small in-memory
                    # subset (len(_latest_roll) < max(50, total//10)); redirecting it to the
                    # matviews is a Stage 9/cutover-time performance decision, not a correctness one.
                    _latest_cols = ["isin", "metric", "window", "date", "value", "real_flag",
                                    "Fund_Nature"]
                    # FND-0093 (2026-09-27): this fallback path only refreshed the category
                    # (pctile_cat/zscore_cat) signals for 3 of the 5 curated metrics
                    # (compute_rolling_rows in rolling_stats.py computes vol_ann/max_dd/return_ann/
                    # sharpe/sortino) -- sharpe/sortino category rows went stale on any
                    # hash-skip-dominated run (the common case: most funds cached, only a few
                    # recomputed, which is exactly when this DB-query fallback -- not the in-memory
                    # path above, which already carries all 5 -- fires). No fix needed for a fund's
                    # OWN sharpe/sortino value, only for its category rank among peers. Extracted into
                    # db_readers.py::load_latest_rolling_metrics_for_category_snapshot() so the metric
                    # list has one place to be correct (CATEGORY_SNAPSHOT_METRICS) and is testable.
                    _latest_rows = load_latest_rolling_metrics_for_category_snapshot(conn)
                    latest_df = pd.DataFrame(_latest_rows, columns=_latest_cols)
                if not latest_df.empty:
                    # compute_category_snapshot expects 'date' column —
                    # latest_df already has it (the latest date only).
                    cat_df = compute_category_snapshot(latest_df, min_peers=MIN_PEERS)

                    # Cat signals (pctile_cat, zscore_cat) extracted directly
                    # from cat_df — no full-history pass needed (RC-2 fix).
                    cat_sig_rows = cat_signals_from_snapshot(cat_df)
                    cat_by: dict[tuple, list] = {}
                    for r in cat_sig_rows:
                        key = (r["isin"], r["window"])
                        cat_by.setdefault(key, []).append({
                            "metric":      r["metric"],
                            "value":       r["value"],
                            "real_flag":   r["real_flag"],
                            "source_rows": r.get("source_rows"),
                        })
                    # FND-0092: ONE transaction / chunked executemany for the whole universe (was one
                    # BEGIN/COMMIT per (fund, window): ~17k commits, ~15 min on Postgres).
                    n_cat = _write_metrics_batch(
                        conn, [(s_isin, s_window, s_rows) for (s_isin, s_window), s_rows in cat_by.items()],
                        dry_run,
                        algorithm_version=_algo("rolling"), batch_id=RUN_BATCH_ID,
                        metric_version=METRIC_VERSION,
                    )
                    logger.info(
                        f"[ROLLING] {len(cat_sig_rows)} señales de categoria → "
                        f"{n_cat} escritas en fund_metrics"
                    )
                    if n_cat and shared_config.P2_STALE_ROW_SWEEP_ENABLED:      # FND-0438: a fund of the snapshot whose base statistic is NULL today keeps no old rank
                        _n_cat_swept = _sweep_category_signals(conn, latest_df["isin"].unique(), RUN_BATCH_ID, dry_run, real_available=ipc_df is not None)
                        rows_swept += _n_cat_swept
                        logger.info(f"[ROLLING] {_n_cat_swept} señales de categoria obsoletas eliminadas")

                    al_rows  = compute_alerts(cat_df, ALERT_RULES, min_peers=MIN_PEERS)
                    n_alerts = _write_metric_alerts(conn, al_rows, dry_run, logger=logger)
                    logger.info(
                        f"[ROLLING] {len(al_rows)} alertas evaluadas, "
                        f"{n_alerts} escritas"
                    )
                else:
                    logger.info(
                        "[ROLLING] fund_metric_timeseries vacía — "
                        "snapshots de categoria y alertas omitidos"
                    )
            except Exception as exc:
                n_warnings += 1
                logger.warning(
                    f"[ROLLING] Motor rolling falló (no fatal): {exc}\n"
                    f"{traceback.format_exc()}"
                )
                # Non-fatal, so the run continues on this connection (matview refresh, RUN_SUMMARY):
                # clear a Postgres-aborted transaction first (transaction-poisoning audit).
                conn.rollback()

        # FND-0438: the data-quality gate judges the whole store, so it runs once per full run, not for a targeted --isin recalculation.
        _gate_ok = True
        if not dry_run and total_written > 0 and not _isins_explicit:
            _gate_ok = _run_dq_gate(conn, logger)
        if not _gate_ok:
            status = "ERROR"
            logger.critical("[P2-DQ-GATE] ENFORCE: the stored metrics do not pass the gate; matviews NOT refreshed")
        # BI layer: refresh once, after every per-ISIN commit and the rolling engine.
        elif not dry_run and total_written > 0 and not _refresh_gold_matviews(conn, logger):
            n_warnings += 1

    except Exception as exc:
        status = "ERROR"
        logger.critical(
            f"[PIPELINE] Error fatal no controlado: {exc}\n"
            f"{traceback.format_exc()}"
        )
        # P2-12: swallow here so finally runs and rc=2 is returned to __main__
        # The finally block writes RUN_SUMMARY on this same connection: clear an aborted
        # Postgres transaction first or the ERROR summary would silently fail to persist.
        if conn is not None:
            try:
                conn.rollback()
            except Exception:
                pass  # connection already unusable; the finally block guards its own writes

    finally:
        elapsed_total = time.time() - t_run_start
        logger.info(
            f"[RUN END] run_id={run_id} status={status} "
            f"processed={n_processed} skipped={n_skipped} errors={n_errors} "
            f"warnings={n_warnings} defl_skipped={defl_skipped} total_written={total_written} ts_pruned={ts_pruned_total} rows_swept={rows_swept} "
            f"quarantined={n_quarantined} ols_funds={n_ols_funds} cond_guard_funds={n_cond_funds} "
            f"betas_nulled={n_beta_nulled} elapsed={elapsed_total:.0f}s{_fam_summary()}{_ccy_summary()}"
        )
        if n_quarantined > P2_QUARANTINE_ALERT_THRESHOLD and not dry_run:
            _alert_quarantine(run_id, n_quarantined)    # FND-0164: no more silent anomalies
        sys.stdout.flush()
        sys.stderr.flush()
        # P2-12: persist RUN_SUMMARY row for operational observability
        if conn is not None and not dry_run:
            try:
                _ph = "%s"
                begin_immediate(conn)
                conn.execute(
                    "INSERT INTO p2_pipeline_log"
                    " (isin, step, status, horizon, metric_version, message, batch_id)"
                    f" VALUES (NULL, 'RUN_SUMMARY', {_ph}, NULL, {_ph}, {_ph}, {_ph})",
                    (
                        status,
                        METRIC_VERSION,
                        (
                            f"run_id={run_id} processed={n_processed} "
                            f"skipped={n_skipped} errors={n_errors} "
                            f"warnings={n_warnings} defl_skipped={defl_skipped} "
                            f"written={total_written} ts_pruned={ts_pruned_total} rows_swept={rows_swept} quarantined={n_quarantined} "
                            f"ols_funds={n_ols_funds} cond_guard_funds={n_cond_funds} "
                            f"betas_nulled={n_beta_nulled} elapsed={elapsed_total:.0f}s{_fam_summary()}{_ccy_summary()}"
                        ),
                        RUN_BATCH_ID,
                    ),
                )
                conn.execute("COMMIT")
            except Exception:
                conn.rollback()  # never crash in finally; leave no aborted txn for what follows

            # v26: BACKFILL_END marker (logged after RUN_SUMMARY so it's always last)
            if _is_backfill:
                try:
                    _ph = "%s"
                    begin_immediate(conn)
                    conn.execute(
                        "INSERT INTO p2_pipeline_log"
                        " (isin, step, status, horizon, metric_version, message, batch_id)"
                        f" VALUES (NULL, 'BACKFILL_END', {_ph}, NULL, {_ph}, {_ph}, {_ph})",
                        (
                            status,
                            METRIC_VERSION,
                            (
                                f"batch_id={RUN_BATCH_ID} recomputed={n_processed} "
                                f"errors={n_errors} elapsed={elapsed_total:.0f}s"
                            ),
                            RUN_BATCH_ID,
                        ),
                    )
                    conn.execute("COMMIT")
                except Exception:
                    conn.rollback()  # never crash in finally; leave no aborted txn for what follows

        # ── Observability signals ─────────────────────────────────────────────
        # Three diagnostic lines emitted after every non-dry run that processed
        # at least one fund. Each is independently try/except-guarded so one
        # failing query never silences the others or crashes the pipeline.
        # Canonical documentation for interpretation lives in the two audit
        # skills (pipelineP2Audit §3 Step 2, pipelineP1P2Audit §3 Step 5).
        if conn is not None and not dry_run and n_processed > 0:
            _obs_today = date.today().isoformat()
            # run_start_iso: calendar day when run() was invoked.  Overnight P2
            # runs begin ~21:00 and finish ~02:40, crossing midnight.  fund_metric_state
            # is stamped with date.today() at write time, so two consecutive calendar
            # days appear.  Using run_start_iso as a lower bound ensures all funds
            # touched by this run are counted — not just those stamped on _obs_today.
            _run_start_iso = f"{run_id[:4]}-{run_id[4:6]}-{run_id[6:8]}"

            # [RUN COHORT] load_ts spread — two-timestamp model (see module docstring).
            # EXPECTED: stale rows are beta_* / energy_sensitivity_pct /
            # hy_spread_sensitivity_pct (EFF-1 cadence). Everything else is ANOMALY.
            try:
                cohort_rows = load_ts_cohort(conn, METRIC_VERSION, _run_start_iso)
                cohort_str = ", ".join(
                    f"{r[0]}: {r[1]}" for r in cohort_rows
                ) if cohort_rows else "none"
                logger.info(
                    f"[RUN COHORT] load_ts spread for funds processed this run "
                    f"({METRIC_VERSION}, run_start={_run_start_iso}): {cohort_str}"
                )
            except Exception:
                pass  # never crash in finally

            # [NAV STALE] funds recomputed on prices > 60d old.
            # Stale prices yield inaccurate vol/sharpe/drawdown even though the
            # fingerprint hash matched NAV row count. Cause: nav_discovery skipped.
            try:
                n_stale = count_stale_nav_funds(
                    conn, METRIC_VERSION, _run_start_iso,
                    max_age_days=60, as_of_iso=_obs_today,
                )
                if n_stale > 0:
                    logger.warning(
                        f"[NAV STALE] {n_stale} fund(s) recomputed on NAV older than 60d "
                        "— run nav_discovery --mode update, then P2 with --force"
                    )
                else:
                    logger.info(
                        "[NAV STALE] All recomputed funds have fresh NAV (<= 60d old)"
                    )
            except Exception:
                pass  # never crash in finally

            # [COVERAGE] distinct non-NULL ISIN count per P3-consumed metric.
            # Diff this line run-over-run from the log. A drop > ~2% is a regression
            # signal (upstream NAV loss or calc failure) and must be triaged.
            try:
                cov = coverage_snapshot(conn, list(_P3_CONSUMED_METRICS))
                cov_str = "  ".join(f"{m}={n}" for m, n in cov)
                logger.info(f"[COVERAGE] {cov_str}")
            except Exception:
                pass  # never crash in finally

        peer_panel.reset()
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
        _allow_sleep()

    # P2-12: deterministic exit codes — 0=OK/ABORT, 1=fund errors, 2=fatal
    return 2 if status == "ERROR" else (1 if n_errors > 0 else 0)


# ============================================================
# Entry point
# ============================================================

if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Pipeline de calculo P2 (v27 — fault-tolerant, timestamped, idempotent)"
    )
    parser.add_argument(
        "--isin", default=None,
        help="Procesar solo este/estos ISINs (coma-separado, p.ej. LU0070214613,IE0001257090)"
    )
    parser.add_argument(
        "--horizon", default=None,
        help="Solo este horizonte (ej: since_inception, rolling_1y)"
    )
    parser.add_argument(
        "--metrics", default=None,
        help=(
            "Familias de metricas a calcular, separadas por coma. "
            f"Disponibles: {', '.join(sorted(_ALL_METRIC_FAMILIES))}. "
            "Si se omite, se calculan todas las familias."
        )
    )
    parser.add_argument(
        "--from-date", default=None, dest="from_date",
        help="Recortar NAV desde esta fecha antes de calcular (YYYY-MM-DD). "
             "Recomendado usar con --force para evitar cache hit."
    )
    parser.add_argument(
        "--to-date", default=None, dest="to_date",
        help="Recortar NAV hasta esta fecha antes de calcular (YYYY-MM-DD). "
             "Recomendado usar con --force para evitar cache hit."
    )
    parser.add_argument(
        "--force", action="store_true",
        help="Ignorar cache de input-hash y recalcular siempre. "
             "Usar tras cambios en la logica de calculo o con --from-date/--to-date."
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Calcula pero no escribe en DB (modo diagnostico)"
    )
    parser.add_argument(
        "--resume", action="store_true",
        help="Legado: salta ISINs ya procesados hoy. "
             "Preferir el hash-skip automatico sobre este flag."
    )
    parser.add_argument(
        "--max-new-per-run", type=int, default=0, dest="max_new_per_run",
        help="§4d — cap de fondos nuevos (sin fund_metric_state) por ejecucion. "
             "0 = sin limite (default). Ej: --max-new-per-run 100 distribuye "
             "un intake masivo en multiples ejecuciones sin comprometer el SLA."
    )
    args = parser.parse_args()

    from shared.backlog_client import capture_exceptions
    with capture_exceptions(object_name="run_pipeline.py", object_type="JOB"):
        _rc = run(  # P2-12: propagate exit code (0=OK, 1=fund errors, 2=fatal)
            isins=[i.strip().upper() for i in args.isin.split(",") if i.strip()]
                   if args.isin else None,
            horizons_filter=[args.horizon] if args.horizon else None,
            metrics_filter=[m.strip() for m in args.metrics.split(",") if m.strip()]
                           if args.metrics else None,
            from_date=args.from_date,
            to_date=args.to_date,
            force=args.force,
            dry_run=args.dry_run,
            resume=args.resume,
            max_new_per_run=args.max_new_per_run,
        )
    sys.exit(_rc)
