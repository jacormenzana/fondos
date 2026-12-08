# Audit: B5 integrity sweep of the P2 metrics and the P3 point-in-time chain (FND-0471)

Plan B5 (approved 2026-11-29, started 2026-12-07 on the owner's order, ahead of its January slot). Read-only: no pipeline run, no live write, no
full-universe run of a pipeline stage. This page is rewritten in place; it is the package's single record.

**Exit criterion (plan):** every cell PASS / DEFECT / NOT TESTABLE with rerunnable evidence. **State: session 1 of 2 done.**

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
| Publication lags of the macro inputs vs the regime labels; regime history under truncation | pending (session 2) | |
| `portfolio_builder` / engine: silent filtering, alignment, counts and weights | pending (session 2) | |
| Macro regressions (`macro_sensitivity.py`) and `regime_returns` (F10) | pending (session 2) | |
| Monthly report, other sheets: counts, parallel-path drift | pending (session 2) | |
| FX conversion, NAV month-end alignment | pending (session 2; B4's evidence covers FX conversion and rate age) | |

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

## 3. Method and reproduction
- `python scripts/audit/p2/b5_metric_basis.py` (about 2 min): recompute, loader, Sharpe basis, momentum, capture, and each variant through
  `fund_scorer.score_funds_from_df` and the builder replica of `scripts/audit/p3/nature_move_impact.py`. Output `out/audit/b5/b5_metric_basis.json`.
- `python scripts/audit/p3/b5_pit_truncation.py` (about 1 min): truncation test. Output `out/audit/b5/b5_pit_truncation.json`.
- Sample (both scripts): the funds of the newest DRAFT plus 4 in-universe funds per Fund_Nature in md5 order (57 funds). Universe-level checks read
  stored values only.
- Replica fidelity against the newest DRAFT (`..._b20261206020252`): Defensiva 10/10, Equilibrada 9/10, Dinamica 6/10 (the replica does not apply the
  duplicate-fund twin rule). D1 and D2 act in Defensiva and Equilibrada, where the replica reproduces the DRAFT.
- Tests of the pure parts: `proyecto2/tests/utils/test_b5_metric_basis.py`.
