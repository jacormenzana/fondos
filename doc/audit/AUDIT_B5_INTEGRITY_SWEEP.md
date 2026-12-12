# Audit: B5 integrity sweep of the P2 metrics and the P3 point-in-time chain (FND-0471)

Plan B5 (approved 2026-11-29, started 2026-12-07 on the owner's order, ahead of its January slot). Read-only: no pipeline run, no live write, no
full-universe run of a pipeline stage. This page is rewritten in place; it is the package's single record.

**Exit criterion (plan):** every cell PASS / DEFECT / NOT TESTABLE with rerunnable evidence. **State: both sessions done (session 2: 2026-12-08, on
`CALC_VERSION` 20261208, DRAFT `cartera_shock_energetico_202612_b20261208171806`).** Every cell below has a verdict; the four session-2 gates (owner, 12-08):
control 1 PASS, control 2 PASS with documented boundaries, control 3 PASS (30 / 30 after the replica fix), control 4 PASS. New defect: **FND-0490**
(MEDIUM, live builder, not fixed: frozen R6 code).

## 0. Decisions
- **Ruled 2026-12-08 (owner, FND-0471 log 3678):** D1, D2 and D3 after the R6 verdict, unless R6 involves real investment in Defensiva.
- **Exception triggered the same day (FND-0489 log 3680), scope A (owner, 2026-12-08):** D1 alone now, inside the R6 window; D2 and D3 stay on
  **FND-0489** until after R6. Plan 0.1 approved as written. The owner holds new Defensiva capital until the corrected DRAFT is built and reviewed.
- **D1 deployed 2026-12-08** (`SHARPE_RF_PERIOD_MEAN_ENABLED` ON with `CALC_VERSION` 20261208, commit `2d492b4`, the owner's own commit; code `73397ea`).
  Full receipt PASS 9,498 at `2d492b4`. Owner-run `P2P3_runCycle --no-discover --force`: P2, DRAFT, POST audit and report all RC 0. First affected
  scenario `cartera_shock_energetico_202612_b20261208171806` (FND-0438 log 3715). Selection result: D1 below, FND-0489 log 3714. Not promoted.

## 1. Matrix

| Cell | Verdict | Evidence |
|---|---|---|
| P2 since-inception metrics, independent recompute (return_ann nominal and real, vol_ann, max_dd, sharpe) | **PASS** | 57 funds x 5 metrics, max abs difference 1.3e-15 (`b5_metric_basis.py`, section `recompute`) |
| P2 NAV view (`db_readers.load_nav`), rows in / out | **PASS** | 57 funds: 0 raw rows dropped, 0 duplicate months |
| P2 calculations, silent filtering / masking | **PASS**, 1 note | No error is swallowed in `proyecto2/src/calculations/`. Short data gives NaN or no row (read as 0 by the scorer: F8, ruled). Per-fund errors in `run_pipeline` roll back, keep the fund's previous rows and are counted in `RUN_SUMMARY` (`errors=0` in the last 4 runs). Note: the capture metrics are clamped to +-5 (61 in-universe `capture_ratio` values at the bound), see D2 |
| P2 calculations, counts / weights / basis | **DEFECT** x3 | D1, D2, D3 below |
| P2 Sharpe stored = its stated formula | **PASS** | 3,716 funds: stored = (return_ann - rf of the last month) / vol_ann exactly |
| PIT chain, time alignment (truncation) | **PASS** | `b5_pit_truncation.py`: `compute_pit_scores` (no cache) on the 57-fund panel full vs cut at 2019-12-31 and at 2024-06-30 (monthly NAV, daily NAV, CPI, rate): every metric frame the scorer reads (180 and 234 dates) and every score (5,592 and 9,468 rows) bit-identical |
| `fund_scorer`, time alignment | **PASS** by construction | The live scorer reads the stored state at build time, nothing dated later can exist. Its time risks are staleness: the month-end timing (B3, done) and D3 |
| Strict PIT, whole chain (control 1): EUR-view month-end NAV, regime history and objective, group-B betas, frames, scores, final weights / cash / selections | **PASS** | `b5_strict_pit.py`: every time-dated input cut at T BEFORE any derivation (raw monthly and daily NAV and FX rates before conversion and labels; `series_macro` rows before the classifier and the macro-factor builder); at 2019-12-31 and 2024-06-30 every compared cell is bit-identical (tolerance 1e-15): panel 241 / 295 dates, regime history 238 / 292 rows (0 labels differ), betas 60 / 78 dates (12 funds, `iterative_hy`), frames 180 / 234, scores 6,761 / 10,930 rows, weights 3,261 / 4,799 positions, 0 dates with another selection. The rebuilt panel equals `load_nav_panel` (0 cells differ) |
| Publication lags of the macro inputs vs the regime labels; vintages | **PASS** / vintages **NOT TESTABLE** | Lags applied before every derivation (truncation above). `series_macro` has no vintage store: each indicator's whole history was reloaded in place on 1-3 days (12-06 / 12-08), so every stored value is the latest revision. The fixed lag floor (2 months for CPI, CLI, M3, M2, unemployment) is the conservative proxy; CLI revisions are the residual exposure |
| Forward fill of the regime inputs | **PASS** (note) | No regime input is ever carried forward after the lags (max age 0 months over 311-324 months, grid complete). `classify_historical` has no staleness cap: harmless today, latent if a series dies (the live freshness gate covers the build) |
| FX conversion, NAV month-end alignment | **PASS** | Code: conversion by the class currency (`fund_currency`), never by hedging, so a EUR-hedged class is not converted and nothing twice; rate taken backward only (`merge_asof`, 5-day tolerance). Truncation above covers conversion and labels. Rates 1999-2026: 0 NULL, 0 non-positive, 0 reversed spikes, max gap 5 days; the largest move is CHF 2015-01 (real). B4 covers labels and rate age |
| Retired / dead funds | **PASS** | 5,669 positions of the full PIT run: 0 held with a newest observable NAV older than the stale limit |
| P2 vs P3 engines (control 2) | **PASS**, boundaries documented | `b5_engine_parity.py`, full universe. (a) PIT = the independent kernel (equal to stored P2 to 1.3e-15, session 1) at 2019-12, 2024-06 and 2026-11-30 on 3,020 / 3,602 / 3,664 funds: max_dd and real return exact, Sharpe <= 1.2e-14 (one 2019 fund with 12 rows, young, outside the scored set, differs by 0.04). (b) Live = the kernel on P2's NAV view: 2,899 funds, max_dd and real return exact, Sharpe <= 1.1e-14. (c) Live vs PIT at the latest date differ by construction: 2,889 of 2,899 funds have an open-month NAV (12-01/12-03) that P2 scores and the PIT drops (owner ruling 11-29 r1, Case 3 D2); the CPI lag (PIT 2 months, live none: `proyecto3/AGENTS.md`); D3 momentum (FND-0489). alpha_persistence agrees exactly (2,458). Eligibility differs on 10 of 2,511 rows (7 real-return thresholds, 3 data-suspect flags). Boundaries also: data hold and accepted residuals live only; class access OFF in both (section 3 item 6 of the handoff) |
| `portfolio_builder` / engine: silent filtering, counts and weights (control 3) | **DEFECT** FND-0490; replica **fixed** | `b5_replica_gap.py` on the DRAFT's own stored candidates. Stage A: eligible sets equal (299 / 569 / 541). Stage B: stored = in-memory scores, max |d| 0. Stage C: one exact tie in the top 40 (Dinamica, 1.0129, LU0987206694 / LU1670606760; stored scores have 4 decimals), not at a selection boundary; the engine sorts by score only, with no ISIN tie-break (logged on FND-0490). Stage D: real builder = DRAFT 30 / 30. The session-1 replica (10 / 7 / 4) gave PRODUCTION incumbents the hysteresis bonus the live build has OFF (Equilibrada 7 -> 9, Dinamica 4 -> 8), lacked the duplicate-fund twin rule (Dinamica 8 -> 10), and counted the manager cap once where `build()` counts it twice (Equilibrada 9 -> 10). Fix: `nature_move_impact.build_selection` now calls the real builder (dry run): 30 / 30 |
| Macro regressions (`macro_sensitivity.py`) and `regime_returns` (F10) | **PASS** / **DEFECT** LOW (F10, no selection effect) | PIT group-B betas bit-identical under truncation (above). P2 `load_macro_factors` uses positional `pct_change(12)` / `diff`: equal to by-date on today's complete grid (latent R-9 note). `regime_returns.load_regime_history` swallows every exception into an empty frame, and its per-regime Sharpe / Sortino use the flat 4 %: not scored while the Layer-3 multipliers are 1.0 (FND-0193); kept on FND-0471 F10 |
| Monthly report, other sheets (control 4) | **PASS** | `b5_report_vs_gold.py` on the DRAFT workbook: 30 / 30 rows of 1_Cartera equal `gold.portfolio_weights`, the stored `fund_scores` of the build's run, `fund_metrics` (real return, max drawdown) and the last NAV date; the cover's regime, sub-portfolio weights, non-EUR exposure (30.0 % recomputed now, same denominator) and declared cash (0) equal the stored state; 2_Regimen's distribution equals the live classifier. Note: in December, 1_Cartera's "Rent. 1A" spans 11 months (shown in its window column) and equals YTD |

## 2. Findings

### D1 High (S) - since-inception Sharpe subtracts today's rate from a whole-life return
- `run_pipeline._process_horizon` passes `resolve_rf_rate(last NAV date)` to `compute_risk_metrics`: for `since_inception` every in-universe fund subtracts
  2.5 % (the deposit rate of November 2026) from an annualised return over a median 14.2 years (5-95 %: 3.8-27.0), whose own mean rate is 0.88 % (0.57-2.5 %).
  The PIT does the same at each date (`pit_metrics`: rf of month t), so the backtest history carries the same tilt with the rate of each date.
- Effect: the excess term `rf_end - rf_mean` is divided by the fund's own volatility, so low-volatility funds are pushed down hardest. Rank correlation,
  stored vs period-mean rate, within nature: Monetario 0.26, RF Corto 0.59, Alternativo 0.68, RF Flexible 0.86, Mixtos 0.93, Renta Variable 0.99.
- **Selection** (builder replica, PRODUCTION regime and weights): 6 of 30 funds change, turnover 31 %: Defensiva 5 out
  (FR00140081Y1, LU0474963815, LU0987193777, LU1873128927, LU2095450123), 5 in; Equilibrada 1 out (LU0826453069), 1 in.
- Rolling windows use the end-date rate too (`compute_rolling_rows`); the error grows with the window length.
- Fix (B7b, built 2026-12-08): `shared/risk_free.py`, the mean monthly deposit rate over the window's return months (first month + 1 .. last), each
  month at its own rate (the `resolve_rf_rate` fill). Used by P2 `_process_horizon` (via `rolling_stats.horizon_rf_rate`: since inception, crisis,
  rolling horizons), `compute_rolling_rows` (each window point its own window) and the PIT (`pit_metrics`: expanding from the fund's first month,
  trailing from the window's first month; key of the PIT risk cache), mirrored in the clean-room `shadow_reconciliation`. Switch
  `SHARPE_RF_PERIOD_MEAN_ENABLED`, in `P2_BUNDLE_FLAGS` (families risk, rolling). Evidence: a constant rate gives today's value bit for bit (P2
  rolling rows and PIT frames, ON vs OFF); P2 scalar = P2 rolling = PIT on the same window; the PIT value at t is unchanged when every later rate is
  rewritten (`proyecto3/tests/test_sharpe_rf_period_mean_fnd0489.py`, 18 tests); `b5_pit_truncation.py` with the switch ON: bit-identical at both cuts
  (180 / 234 frames, 5,592 / 9,468 scores; `out/audit/fnd0489/`). Predicted selection effect: the builder replica above (log 3680).
- **Measured after deployment** (DRAFT `cartera_shock_energetico_202612_b20261208171806` vs PRODUCTION `cartera_shock_energetico_202611_b20261115113822`;
  read-only `out/audit/fnd0489_flip/selection_diff.py`): Defensiva 5 of 10 kept. The 4 predicted funds left (LU0474963815, LU0987193777, LU1873128927,
  LU2095450123); IE00008TZ2E8 also left, under its data hold, not D1. The 5 predicted funds joined (ES0175414012, FR0000978371, IE00B138GV00,
  IE00B905SX62, LU0099730524). Against the 12-06 DRAFT, the same change plus FR00140081Y1 out, as predicted. Equilibrada 7 of 10 kept (the replica
  predicted 9: its known Equilibrada gap, session 2 Control 3); Dinamica 4 of 10. Class access (report-only, `P3_CLASS_ACCESS_ENABLED` OFF):
  11 of 30 funds cannot be bought at DB, 6 of 10 in Defensiva, including 4 of the 5 joiners.
- `regime_returns` (per-regime Sharpe / Sortino) subtracts the flat `RISK_FREE_RATE_ANN` (4 %), a third convention; not scored while the Layer-3
  multipliers are neutral (FND-0193), so not changed here: listed for B5 session 2 (Control 2).

### D2 Medium (S) - capture_ratio changes sign when the fund gains in its peers' down months
- `capture_ratio = upside_capture / downside_capture` (`capture_ratios.py`; the PIT replicates it). A negative downside capture (the best defensive
  behaviour) gives a negative ratio, ranked worst; a downside capture near 0 explodes to the +5 clamp.
- In the universe: 108 funds with a negative downside capture, 104 of them with a negative ratio (Monetario 44 of 60, RF Corto 26, RF Flexible 13,
  Mixtos 9, Alternativo 9, Renta Variable 3); 41 at +5, 20 at -5.
- **Selection** with the monotone repair (negative downside and non-negative upside -> +5): 2 of 30 funds change (Defensiva: FR00140081Y1, LU0987193777
  out; IE00B138GV00, LU1799936510 in), turnover 11 %.
- Fix (B7b): a measure monotone in both captures (for example the difference, or the ratio with the sign case ranked first); a design choice, yours.

### D3 Low (L) - momentum_rank is ranked on the previous run's returns, against all funds of the nature
- `momentum.load_category_returns` reads the stored since-inception `return_ann` ONCE per nature and run, before the run writes its own: the fund's
  rank uses the previous run's value of itself and of every peer. Peers include funds out of the universe (for example Renta Variable 2,013 vs 1,619).
  A fund served from the cache keeps its old rank while its peers move.
- Measured: 2,665 of 2,823 in-universe values differ from the rank of the current stored returns (median 0.010, max 0.29; 1,392 by more than 0.01).
  **Selection:** 0 of 30 change, with either the current values or in-universe peers only.
- Fix: rank in a post-pass after every return is written. The PIT is not affected (it ranks the expanding returns of each date).

### D4 Medium (S) - the live builder counts each selected fund twice against the global manager cap (FND-0490)
- `PortfolioBuilder.build()` lets the engine (`select_within_exposure` -> `select_candidates`) increment `mgr_global` for each pick, then adds every fund
  of the sub-portfolio again. A manager with one fund in an earlier sub-portfolio is blocked in all later ones, so the live rule is not the documented
  "max 2 per manager, global". The PIT (`select_and_weight`) counts once: live and PIT build under different rules.
- Effect on the 12-08 DRAFT: 1 of 30 (Equilibrada: LU0826453069 is blocked by LU0099730524 in Defensiva and would replace IE00BDZS0987). Defensiva and
  Dinamica unchanged.
- Not fixed: a live selection change inside the R6 window (frozen code); needs the owner's order and a FND-0438 freeze-exception line.

## 3. Method and reproduction
- `python scripts/audit/p2/b5_metric_basis.py` (about 2 min): recompute, loader, Sharpe basis, momentum, capture, and each variant through
  `fund_scorer.score_funds_from_df` and the builder replica of `scripts/audit/p3/nature_move_impact.py`. Output `out/audit/b5/b5_metric_basis.json`.
- `python scripts/audit/p3/b5_pit_truncation.py` (about 1 min): truncation test. Output `out/audit/b5/b5_pit_truncation.json`.
- Sample (both scripts): the funds of the newest DRAFT plus 4 in-universe funds per Fund_Nature in md5 order (57 funds). Universe-level checks read
  stored values only.
- Replica fidelity in session 1 (`..._b20261206020252`): Defensiva 10/10, Equilibrada 9/10, Dinamica 6/10; its causes are control 3 above. Since session 2
  the replica IS the builder (`nature_move_impact.build_selection` -> `PortfolioBuilder.build(dry_run=True)`): 30/30 on the 12-08 DRAFT. Session-1
  selection deltas were measured with the old replica; the deployed D1 result (section 2) is the real one.
- Tests of the pure parts: `proyecto2/tests/utils/test_b5_metric_basis.py`.
- Session 2 (outputs in `out/audit/b5/`): `python scripts/audit/p3/b5_strict_pit.py` (about 2.5 min, control 1), `python scripts/audit/p3/b5_engine_parity.py`
  (about 4 min with the PIT cache warm, control 2), `python scripts/audit/p3/b5_replica_gap.py` (about 3 min, control 3), `python scripts/audit/p3/b5_report_vs_gold.py`
  (seconds, control 4). All read-only on the database; the parity script reads the PIT parquet cache and adds content-addressed entries on a miss.
