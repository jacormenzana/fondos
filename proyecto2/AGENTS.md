# proyecto2 — P2 quantitative metrics (area guide)

Loaded by Claude Code the first time a file under `proyecto2/` is read (`proyecto2/CLAUDE.md` imports this file); any other agent reads it before changing code here. Cross-project rules (design principles P#1-P#11, restrictions R-1..R-8, backlog, live-store safety) are in the root `AGENTS.md` and apply here.

## P2 — Quantitative Metrics Pipeline

**Medallion layering:** DB tables follow a Bronze (raw) → Silver (normalized) → Gold (indicators) structure. See `doc/reglas/SCHEMA_REFERENCE.md` §Medallion Architecture for the full table mapping. Gold rows carry `algorithm_version` and `batch_id` audit columns (v26) linking each row to the exact `CALC_VERSION` and pipeline run that computed it.

### Module map

<!-- AUTO:BEGIN p2-module-map -->
```
proyecto2/
  src/
    analysis/
      export_metrics.py
    calculations/
      capture_ratios.py
      consistency.py
      currency_factor.py
      deflation.py
      drawdown.py
      m2_global_builder.py
      macro_sensitivity.py
      momentum.py
      peer_panel.py
      persistence.py
      regime_returns.py
      returns.py
      risk_metrics.py
      rolling_stats.py
      short_horizon.py
      srri.py
    discovery/
      macro_discovery.py
      nav_discovery.py
      source_chain.py
    pipeline/
      run_pipeline.py
    readers/
      db_readers.py
    reports/
      rolling_dashboard.py
    utils/
      family_versions.py
      fingerprint.py
      logger.py
      peer_returns.py
      time_windows.py
      validators.py
    writers/
      metrics_writer.py
  tests/
    analysis/
      test_export_metrics.py
    calculations/
      test_alert_engine_fix_20260913.py
      test_annualization_by_dates_fnd0253.py
      test_annualization_interval_fnd0240.py
      test_calculations_pg.py
      test_closed_month_window_fnd0492.py
      test_consistency.py
      test_deflation.py
      test_deflation_month_align_fnd0241.py
      test_drawdown.py
      test_eur_view_coupling_fnd0243.py
      test_floor_and_stale_rows_fnd0401.py
      test_fx_eur_view_fnd0235.py
      test_m2_global_builder_pg.py
      test_macro_sensitivity.py
      test_momentum_units_fnd0302.py
      test_p2_bundle_flags.py
      test_peer_panel_fnd0255_pg.py
      test_period_key_invariance_pg.py
      test_ratio_vol_floor_fnd0405.py
      test_regime_returns.py
      test_report_reconciliation_matches_p2_fnd0428.py
      test_returns.py
      test_risk_metrics.py
      test_rolling_stats.py
      test_short_horizon.py
      test_sortino_downside_bound.py
      test_sortino_min_downside_count_fnd0242.py
      test_srri.py
      test_trailing_window_closed_month_2b.py
      test_window_coverage_ytd_fnd0426_0427.py
    discovery/
      test_ecb_fx_series_fnd0243.py
      test_eurostat.py
      test_fred_es.py
      test_fred_es2.py
      test_historia.py
      test_macro_discovery_loaders_20260927.py
      test_macro_discovery_pg.py
      test_nav_currency_no_default_fnd0243.py
      test_nav_daily_quality_gate_fnd0177.py
      test_nav_discover_delta_fnd0296.py
      test_nav_discovery_cli_isin_split_20260927.py
      test_nav_discovery_date_types_pg.py
      test_nav_discovery_freeze_20260915.py
      test_nav_discovery_splice_20260915.py
      test_nav_discovery_writers_pg.py
      test_nav_monthly_write_20260913.py
      test_nav_source_unavailable_rc.py
      test_nav_token_renewal_fnd0295.py
      test_source_chain_fnd0256.py
      test_sovereign_yield_chain_fnd0317.py
      test_sovereign_yield_series_fnd0294.py
    pipeline/
      test_ccy_excluded_nav_check_fnd0501.py
      test_family_versioning_fnd0236_pg.py
      test_family_versioning_wiring_fnd0236.py
      test_metric_state_scoped_run_fnd0144.py
      test_min_nav_rows_clear_fnd0168.py
      test_nav_data_freshness_delta_20260927.py
      test_p2_run_e2e_fnd0438_pg.py
      test_refresh_matviews_and_update_isin.py
      test_rolling_prune_wiring_fnd0301.py
      test_run_pipeline_writes_pg.py
    readers/
      test_db_readers_misc_pg.py
      test_eur_nav_readers_fnd0243_pg.py
      test_p2_01_universe_fnd0461.py
      test_preflight.py
      test_preflight_pg.py
      test_reliability_signals.py
      test_reliability_signals_pg.py
    reports/
      test_rolling_dashboard.py
      test_rolling_dashboard_pg.py
    utils/
      test_acy_nav_truth_fnd0325.py
      test_b5_metric_basis.py
      test_family_versions.py
      test_fault_injection_fnd0392.py
      test_fingerprint.py
      test_fund_dossier_fnd0393.py
      test_fx_family_p1_flags_fnd0325.py
      test_fx_hedge_audit_fnd0325.py
      test_fx_label_audit_b4.py
      test_logger_structured.py
      test_nav_forensics_fnd0393.py
      test_validate_nav_stale_flat_20261108.py
      test_validate_nav_unshared_jump_fnd0392.py
    writers/
      test_metrics_writer_pg.py
      test_stale_sweep_fnd0438.py
      test_stale_sweep_fnd0438_pg.py
```
<!-- AUTO:END p2-module-map -->

### DB tables used by P2

| Table | Key | Contents |
|-------|-----|----------|
| `fund_nav_monthly` | `(ISIN, Date)` | Monthly NAV series (source: Morningstar) |
| `nav_sources` | `ISIN` | Morningstar ms_id + date range + status |
| `series_macro` | `(date, indicator, geography)` | All macro time series |
| `fund_metrics` | `(ISIN, metric, horizon, real_flag)` | All calculated metrics |
| `fund_nav_daily` | `(ISIN, Date)` | Daily NAV series — short-horizon source |
| `fund_metric_timeseries` | `(ISIN, metric, date, ...)` | Rolling metric series (~16.2M rows; v27, `value_nominal`/`value_real`/`has_real` — no more `real_flag` key; `gold.v_fund_metric_timeseries_long` reconstructs the long shape) |
| `fund_metric_alerts` | `(ISIN, alert_type, ...)` | Rolling-signal alerts |
| `fund_metric_state` | `ISIN` | Per-fund calc fingerprint/state (cache control) |
| `p2_pipeline_log` | `id` | Per-run traceability |

### Metric horizons

`since_inception` (always), `crisis_windows` (per `CRISIS_WINDOWS` in config), rolling windows (per `ROLLING_WINDOWS` in config), `ytd`, and `trailing_12m_closed` (FND-0492: `return_cum` between two closed month-ends 12 months apart, `returns.closed_month_window`, risk family, `CLOSED_MONTH_12M_ENABLED`; report only, never a selection input); with `TRAILING_WINDOW_CLOSED_MONTH_ENABLED` also `trailing_1m_closed` / `_3m_` / `_6m_` (`CLOSED_MONTH_SHORT_HORIZONS`, report only).  
`real_flag=0` → nominal; `real_flag=1` → deflated by IPC.

### Annualisation convention (FND-0240, FND-0253)

`returns.annualized_return` / `rolling_stats` historically took the horizon from the NUMBER OF NAV ROWS, so a monthly series with missing
months was treated as consecutive (return_ann inflated: LU1663960000 stored 20.9% vs 6.5% by dates). `ANNUALIZATION_BY_DATES_ENABLED`
(**ON since 2026-10-11**, `CALC_VERSION` 20261011) annualises by the first..last calendar month through the same `shared/annualization.years_spanned` (a dense series is
bit-identical), weights a k-month return as k months in the vol (`kweighted_std`), uses one-month returns only for consistency / regime
statistics, and is mirrored by `statistical_audit/timeseries.py` and the PIT metrics. It was flipped together with the `CALC_VERSION` bump and
the recompute of the `risk`, `rolling`, `regime`, `persistence` families (`utils/family_versions.FLAG_FAMILIES`); undoing it needs another
recompute. The build-time continuity guard (`FUND_DATA_ELIGIBILITY_ENABLED`, `P3_FUND_NAV_MIN_COVERAGE`) stays as defence in depth.

### Momentum and rolling-window conventions (FND-0302, FND-0301)

**Closed-month window (FND-0438 2b, `TRAILING_WINDOW_CLOSED_MONTH_ENABLED`, a bundle flag of risk, rolling and momentum):** ON = every trailing window runs between two CLOSED month-ends exactly N months apart, both included
(`shared/closed_month.closed_window_bounds`, the one definition for `returns.trailing_window`, `rolling_stats`, `returns.closed_month_window` and the PIT trailing metrics): N months = N monthly returns, `rolling_1y` `return_ann` = `trailing_12m_closed`,
an open month gives no time-series point, and a fund without the base close has no value (the 35-day tolerance no longer applies). OFF = `date > last - N months` (N - 1 returns). Flip only with a `CALC_VERSION` bump and the full recompute; the audit and the report mirror the switch.

`momentum_1y` / `momentum_3y` = the fund's ANNUALISED return over `returns.trailing_window(nav, N months)` (the one definition of a rolling window,
shared with the rolling horizons) minus the mean of its peers' stored `rolling_Ny` `return_ann`: same window, same units. A fund's rolling time series
is REPLACED on every run (`metrics_writer.prune_timeseries` before `write_timeseries`), so a date the run no longer computes disappears. A window the coverage rule rejects ENTIRELY produces no row; with `ROLLING_UNCOVERED_PRUNE_ENABLED` (FND-0443, ON since 2026-11-27 by owner order, after an export; False is the rollback) the pruner receives those windows and clears them too, and the audit rule `TIMESERIES_WINDOW_COVERAGE` judges the stored series.
The alert set is replaced the same way (FND-0415): `run_pipeline._write_metric_alerts` deletes, in the upsert's transaction, the `fund_metric_alerts` rows of each fund in the run's category snapshot whose (metric, window) the run did not produce (a renamed metric, a window below `MIN_PEERS`); funds outside the snapshot keep theirs.

### Idempotency & caching

Runs are idempotent via an input fingerprint: `utils/fingerprint.py::compute_input_hash()` (SHA-1 over NAV
last-date/rows/value + IPC coverage + `METRIC_VERSION` + `CALC_VERSION`) is stored in `fund_metric_state`.
Unchanged inputs → 100% cache-hit, 0 recomputed. **Bump `CALC_VERSION` (`run_pipeline.py`, currently
`"20261011"`) to force a full recompute** of all ISINs (e.g. after changing calculation logic). Enabling a P2 bundle flag
also forces it (the fingerprint includes the flags), but bump `CALC_VERSION` with it anyway: `algorithm_version` is stamped from
`CALC_VERSION` alone, so only a bump lets the beta gate and the P3 `metrics_calc_version` gate tell recomputed rows from old ones.
`CALC_VERSION` is the *global* epoch. Per-metric-family versions (FND-0236, `proyecto2/src/utils/family_versions.py`, behind
`FAMILY_VERSIONING_ENABLED`, off until the owner applies `scripts/mig/fondos/migrate_fund_metric_family_state.py`) let a change that
touches one of the nine families recompute only that family: add it to `FAMILY_CALC_OVERRIDES` instead of bumping `CALC_VERSION`.

**NAV validation runs before the cache, on every fund, every run** (`validators.validate_nav`: nulls, order, non-positive, a >8x step). On the MONTHLY series only, `validate_nav_stale_flat`
(FND-0383, `NAV_STALE_FLAT_ENABLED`, 12 identical months then a >40% move) rejects a stale carry-forward followed by a catch-up. A rejected fund is quarantined (metrics cleared, `nav_sources.data_status=INVALID_NAV`)
and re-opens by itself when its series is repaired; the daily short-horizon window keeps `validate_nav` alone. When the macro OLS has no fit for a fund (fewer than `MACRO_OLS_MIN_OBS` overlapping months), `replace_beta_set`
now deletes the betas and the other OLS outputs the fund still held from an older rule instead of leaving them behind.

**Unshared one-month jump (FND-0392, `NAV_UNSHARED_JUMP_MODE`, `ON` since 2026-11-15 with a 12-month recency window, `SHADOW` from 2026-11-08, FND-0393):** the window (`NAV_UNSHARED_JUMP_RECENT_MONTHS`, counted back from the fund's own newest NAV month, 0 = whole history) keeps old re-pricings (2000 - 2022 in the census) from quarantining a fund for good; the live census names one fund. `validate_nav_unshared_jump` flags a monthly NAV that moves `NAV_UNSHARED_JUMP_MIN_ABS_RET` (35%) or more in ONE calendar month while its `Fund_Nature` peers did not
(at least `NAV_UNSHARED_JUMP_MIN_PEERS` report that month and at most `NAV_UNSHARED_JUMP_MAX_PEER_SHARE` moved the same way): the level shift that passes both rules above (a +92.9% month, momentum_1y +2,264%). The peer panel is
`utils/peer_returns.py` (canonical period key, consecutive months only, the fund never its own peer), read once per run by `db_readers.load_peer_returns`. `SHADOW` writes a `NAV_JUMP_SHADOW` row to `p2_pipeline_log` and quarantines nothing; `ON`
quarantines like any `validate_nav` failure. The thresholds are not calibrated on the whole universe yet (WS1, FND-0393). Measure the validators with `python scripts/audit/nav/fault_injection_run.py` (hermetic: it injects known corruption classes,
`shared/fault_injection.py`, into the fixture `tests/fixtures/fault_injection/`, rebuilt read-only by `fault_injection_fixture.py`; `--min-recall 0.95` is the gate). Every audit run also stores, per rule, `n_applicable` / `n_violating`
(`control.audit_statistic`, population `INVARIANT`, `shared/statistical_audit/applicability.py`), so a clean rule leaves a trace; `shared/family_scope.py` reduces per-ISIN flags to per-family ones.

**Minimum sample before publishing (FND-0401):** a regime statistic (return_ann / vol_ann / sharpe / sortino / max_dd of a regime, the two `crisis_stress_score_*`) is published only when the fund has `REGIME_MIN_OBS` (12) months in that regime, and a rolling slope
(`sharpe_slope`, `return_ann_slope`) only from `ROLLING_SLOPE_MIN_OBS` (12) points. A statistic a run stops producing is DELETED by the stale-row sweep (next paragraph), so a fund that falls below the floor
loses the old row instead of keeping it. A fund served from the cache keeps its rows until its inputs change; the one-shot catch-up is `scripts/mig/fondos/clean_stale_metric_rows.py` (dry run by default, `--apply` is owner-only). Raising the regime floor (24 would leave 2 of the 22 extreme
funds) is a policy decision, not a default. Read-only investigation tools: `scripts/audit/nav/nav_forensics.py` (verdict per extreme fund), `scripts/audit/nav/fund_dossier.py` (one fund: anomalous rows with a STALE_REGIME / SMALL_SLOPE / SMALL_SAMPLE flag, calendar returns, downside drill-down),
`scripts/audit/p3/nature_move_impact.py` (simulates a `Fund_Nature` change through the P3 builder without writing).

**Stale-row sweep (FND-0438, `P2_STALE_ROW_SWEEP_ENABLED` ON, replaces FND-0401's partial deletion):** P2 upserts, so a row a family no longer produces (a currency contribution of a fund that became hedged, a percentile on fewer than 12 points, a crisis window the NAV
does not fill) used to keep its old value. At the end of each recomputed fund, inside its transaction, `metrics_writer.sweep_unproduced` deletes every `fund_metrics` row with another `batch_id` whose family the run EVALUATED (the owner family comes from the registry in `shared/p2_dq_gate.py`);
`sweep_category_signals` does the same for `*_pctile_cat` / `*_zscore_cat` after the category snapshot. Never deleted: a family that did not run, or whose GLOBAL input is missing (no macro factors, regime history, FX series, daily NAV or CPI: an outage is not an answer, `run_pipeline._family_evaluated`),
an unregistered metric, anything in a `--from-date` / `--to-date` run. `rows_swept=` in RUN_SUMMARY, one `SWEEP` row per fund in `p2_pipeline_log`. Rows of funds served from the cache: one-shot `scripts/mig/fondos/clean_srri_zero_and_leftover_rows.py` (dry run by default, `--apply` is owner-only).

**Data-quality gate (FND-0438, `shared/p2_dq_gate.py`, `P2_DQ_GATE_MODE` = `OFF` | `SHADOW` | `ENFORCE`, ships `SHADOW`):** after the last write of a full run (not of a targeted `--isin` one) and before the matview refresh, the declarative registry (family, kind, domain, minimum sample and NULL meaning of every metric; the
audit's bounds and the suspicion predicate read the same one) is checked against the stored universe. Rules: `a` domain, `b1` / `b2` one repeated value on >= 10 % of a continuous or >= 25 % of a rank group, `b3` groups whose robust outlier test is not valid, `c1` presence against the NAV history and SRRI against
volatility, `c2` row version against the last evaluation of its family. `a`, `c1`, `c2` are HARD. SHADOW logs everything (step `DQ_GATE`, one row per rule) and changes nothing; ENFORCE + a HARD finding = status ERROR and no matview refresh. Read-only by hand: `python -m shared.p2_dq_gate`.
A new metric must be registered there, or the gate warns and the sweep ignores it.

**`srri_nav` is 1-7 or NULL (FND-0438):** NULL = not computable (fewer than 13 NAV, or a volatility above 500 %). It was 0 until 2026-12-13, which P1 read as the lowest volatility band and P3 as the lowest risk.

**Volatility floor for the ratios (FND-0405, `RATIO_VOL_FLOOR_ENABLED` ON, `RATIO_MIN_VOL_ANN` = 0.001, `shared/ratio_floor.py`):** P2 does not publish a Sharpe, a per-regime Sharpe or a `ret_vol_simple` whose own annualised volatility is below 0.1% a year (`returns.sharpe_ratio`,
`sharpe_ratio_from_returns`, `ret_vol_simple`, `rolling_stats._roll_sharpe`): arithmetic on a near-zero denominator (a Sharpe of -66 on a 0.37% volatility). The ratio is NaN, which the writer stores as a NULL row (`value = excluded.value`, never a stale value). Same number as the Sortino's guard on the downside
deviation (FND-0075, unchanged). The PIT backtest applies the same floor from the same constants and the floor is part of its risk cache key (`pit_run.risk_cache_flags`). Measured by the read-only `scripts/audit/p2/p2_vol_floor_impact.py`: 129 of 155,377 stored ratio rows (26 funds) and no effect on the P3 selection; higher floors (0.003 / 0.005) moved 22-24%
of the selection because P3 reads a missing metric as 0 of its weight, so they need a P3 treatment first. It reaches the STORED rows only through a P2 recompute (the owner's `CALC_VERSION` bump); rollback = switch OFF. Not the audit predicate's `DATA_SUSPECT_LOW_VOL_FLOOR` (0.005), which removes nothing from the store.

### Macro factors (OLS model — machine-verified)

<!-- AUTO:BEGIN macro-factors -->
| Factor key | Metric |
|------------|--------|
| `d_rate_eu` | `beta_rate_eu` |
| `m3_yoy` | `beta_m3_yoy` |
| `ipc_yoy_es` | `beta_ipc_es` |
| `ipc_yoy_eu` | `beta_ipc_eu` |
| `ipc_yoy_us` | `beta_ipc_us` |
| `ipc_yoy_jp` | `beta_ipc_jp` |
| `ipc_yoy_cn` | `beta_ipc_cn` |
| `d_rate_us` | `beta_rate_us` |
| `d_rate_jp` | `beta_rate_jp` |
| `d_rate_cn` | `beta_rate_cn` |
| `oil_yoy` | `beta_oil` |
| `copper_yoy` | `beta_copper` |
| `cli_yoy_eu` | `beta_cli_eu` |
| `cli_yoy_us` | `beta_cli_us` |
| `dxy_yoy` | `beta_dxy` |
| `gold_yoy` | `beta_gold` |
| `spread_hy` | `beta_spread_hy` |
| `spread_ig` | `beta_spread_ig` |
| `vix_yoy` | `beta_vix` |
| `term_spread` | `beta_term_spread` |
| `eur_jpy_yoy` | `beta_eur_jpy` |
| `eur_gbp_yoy` | `beta_eur_gbp` |
| `eur_cny_yoy` | `beta_eur_cny` |
<!-- AUTO:END macro-factors -->

2 additional derived metrics (computed at runtime, not in `_FACTOR_TO_METRIC`): `energy_sensitivity_pct`, `hy_spread_sensitivity_pct`.  
VIF filter applied; factors with VIF > 10 excluded.

**`gold_yoy` / `beta_gold` is a metals beta, not a gold beta** (FND-0320): the `gold` indicator is FRED `PPICMM`, the US PPI for primary metals, not a gold price. It is deliberately not renamed (a factor-key change forces a P2 macro recompute); see `doc/reglas/PROVENANCE_DATOS_MACRO.md` §2.

### Data discovery (run before pipeline)

#### Registered macro data sources (machine-verified)

<!-- AUTO:BEGIN data-sources -->
| Source | Loader |
|--------|--------|
| `ine` | `load_ine_ipc` |
| `bce` | `load_bce_series` |
| `fred` | `load_fred_series` |
| `eurostat` | `load_eurostat_series` |
<!-- AUTO:END data-sources -->

#### Commands

```batch
# NAV discovery (verify fund exists in Morningstar)
python -m proyecto2.src.discovery.nav_discovery --mode discover

# NAV load (historical, one-time)
python -m proyecto2.src.discovery.nav_discovery --mode load --desde 2000-01-01

# NAV update (monthly)
python -m proyecto2.src.discovery.nav_discovery --mode update

# Macro data (one source or all)
python -m proyecto2.src.discovery.macro_discovery --source eurostat
python -m proyecto2.src.discovery.macro_discovery --source all
```

### Launcher commands

**P2 data discovery (run before pipeline — macro + NAV):**
```batch
scripts\launch\P2_discoverLoadMetrics.bat
```
Runs macro discovery (BCE, FRED, Eurostat) → NAV discover → NAV load in sequence.
Log: `proyecto2/log/log_P2_discoverMetrics_YYYYMMDD_HHMMSS.log`.

Individual steps (debug / single-source):
```batch
python -X utf8 -m proyecto2.src.discovery.nav_discovery --mode discover
python -X utf8 -m proyecto2.src.discovery.nav_discovery --mode load --desde 2000-01-01
python -X utf8 -m proyecto2.src.discovery.nav_discovery --mode update
python -X utf8 -m proyecto2.src.discovery.macro_discovery --source bce
python -X utf8 -m proyecto2.src.discovery.macro_discovery --source fred
python -X utf8 -m proyecto2.src.discovery.macro_discovery --source eurostat
python -X utf8 -m proyecto2.src.discovery.macro_discovery --source all
```

**P2 full pipeline (two-phase: pipeline → export_metrics on RC=0):**
```batch
scripts\launch\P2_calculateIndicators.bat
```
Or standalone pipeline only (debug/single ISIN):
```batch
cd C:\desarrollo\fondos
python -X utf8 -m proyecto2.src.pipeline.run_pipeline
```

**P2 single ISIN (debug):**
```batch
python -X utf8 -m proyecto2.src.pipeline.run_pipeline --isin LU1234567890 --dry-run
```
