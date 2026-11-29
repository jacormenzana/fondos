# Audit: P3 backtesting, reporting and selection integrity (2026-11-29, FND-0469)

Scope: the sheet `3_Backtesting` of the monthly report, and the failure classes it exposed, checked in the scorer, builder, point-in-time (PIT) engine and
stored metrics. All checks read-only against the live database on 2026-11-29. Lanes: **R** report (fixed here), **S** selection rule or design (frozen under
R6, FND-0438: ticket only), **P** PIT instrument (owner decision), **L** latent, later.

## 0. Bottom line

- **12-01 DRAFT inputs: no wrong stored data found.** 117 funds (30 holdings + top 50 per block of the latest DRAFT): headline returns and since-inception max
  drawdown agree with the NAV (0 mismatches), no NAV older than 60 days, no missing month, no one-month move above 35 %, one `algorithm_version`.
- **The old sheet's figures were wrong** (F1-F5). Withdrawn by commit `bb50ed6`.
- **The live scorer and the PIT engine do not select the same funds**: 16 of 30 on the same data day, fully explained (F9).
- **Two design rules strongly shape the selection** and are not obvious: a missing metric scores 0 (F8) and persistence needs 7 years of history (F9).
- **What the corrected backtest says** (2005-01 to 2025-11 starts, 25 bp per side): portfolio vs the costed eligible pool, Sharpe 0.61 vs 0.61 (difference -0.00,
  90 % interval -0.20 to +0.18): **no demonstrable selection skill**. Realised IPC+M3 beaten in 36 % of 12-month windows, mean shortfall 3.1 pp. Worst drawdown
  -14.5 % (cap 15 %). These figures are favoured by survivorship (F15).

### Verification of the fix (before commit)
- Direct recomputation from raw NAV, deposit rate, CPI and M3, outside the PIT modules, on 6 dates (one per regime plus the latest): portfolio, pool and both
  objectives agree (largest difference below 0.001 pp). USD conversion checked by hand on one fund: identical.
- `p3_pit_backtest.py --no-cache`: identical to the cached table on every month and column (CSV rounding only), so the cache holds nothing stale.
- Draft report (NO PRODUCCION): all four gates passed, 615 s, 1.9 GB peak.
- No selection module changed (`git diff` from `b689e82`).
- Delivered as `9c460cf`: full local receipt PASS (8,516 passed, 0 failed). Warm-cache report run on the clean tree: 112 s, 1.9 GB, gates passed. A cold run
  (new NAV, as on 12-01) takes about 10 minutes.
- Survivorship counts differ by definition: this audit counts raw rows (48 of 3,753 end before 2026-09); the sheet counts the funds of the PIT NAV panel whose
  last value is more than 60 days before the data end (53 of 3,739 on this run).

## 1. Findings

Format: behaviour / root cause / impact / fix and prevention / safeguard.

### F1 Critical (R) - GLOBAL row was one regime
- Behaviour: `Shock_Energetico` (67) and `GLOBAL` (263) printed identical figures.
- Cause: `fund_scores` holds only the active regime; the other 196 months were NaN, skipped per regime; GLOBAL printed `len(results)` next to means of the valid rows.
- Impact: four of five regimes silently absent; the sheet looked like a 21-year validation.
- Fix: point-in-time engine (`Backtester.for_pit().run_pit()`), which scores every month-end itself.
- Safeguard: `[GATE:BT_REGIME_COVERAGE]`, `[GATE:BT_SAMPLE_PARITY]`.

### F2 High (R) - today's objective applied to 2005-2026
- Cause: `_get_objetivo_ipc_m3` (latest date) broadcast as a scalar.
- Impact: every excess-over-objective and hit rate was measured against the wrong target.
- Fix: two columns per window, realised IPC+M3 over [t, t+12] and the objective known at t.
- Safeguard: `[GATE:BT_TARGET]` (present wherever knowable, never a single repeated value).

### F3 Critical (R) - look-ahead engine in production
- Cause: report wired to the legacy `Backtester.run()` (current scores applied to the past).
- Impact: results overstated by construction; the footnote did not say how much.
- Fix: PIT engine. Safeguard: `[GATE:BT_PIT_ENGINE]` and a test that no production module calls `.run()` on a `Backtester`.

### F4 High (R) - "benchmark" was the first 100 ISIN columns
- Cause: `backtesting._benchmark_return`. Impact: excess and hit rate against an arbitrary set.
- Fix: equal-weighted eligible pool, shown free and charged like the portfolio. Safeguard: F3's gate (the PIT table carries the pool).

### F5 High (R) - silent 6 % objective when the real one was missing
- Cause: `obj_anual = ... else 0.06`. Fix: removed; a missing objective raises. Safeguard: `[GATE:BT_TARGET]`.

### F6 High (R) - effective sample size overstated for overlapping windows
- Behaviour: 250 overlapping 12-month returns read as 51 independent ones (32 with the overlap covered; 250/12 = 21).
- Cause: `effective_sample_size` default bandwidth ignores the overlap. Fix: `overlap` argument (default unchanged; `pit_oos` passes monthly data, correct as before).
- Safeguard: test on an overlapping series.

### F7 Medium (R) - `run_pit` defaults to zero costs
- Impact: a report calling it as is would show gross returns. Fix: one constant, 25 bp per side, shared with the CLI. Safeguard: wiring test.

### F8 High (S) - a missing metric scores 0
- Behaviour: `compute_base_scores` adds nothing for a missing metric and does not rescale the weights. 161 of 940 distinct live candidates lack `alpha_persistence` (15 % of the score).
- Impact (counterfactual on today's data, same engine, 30 funds today of which 5 lack it):

| Treatment of a missing metric | Funds unchanged | Weight unchanged | Held without persistence |
|---|---|---|---|
| zero (today) | 30 | 100 % | 5 |
| neutral (middle rank) | 25 | 79 % | 9 |
| weights renormalised | 13 | 41 % | 22 |

- Not a defect with one right answer: zero penalises short history; the alternatives remove the penalty. **Owner decision after the R6 verdict.** Not changed.

### F9 High (P, S) - live and PIT select differently; one cause is an inconsistency
Same data day (PIT date 2026-11-30): stored DRAFT = live builder re-run (30/30); builder vs the plain engine on the same live scores 25/30 (the builder's extra
rules, e.g. the duplicate-twin skip, which the PIT does not have); **live scores vs PIT scores, same engine: 16/30, 62.5 % of weight.** Replacing the PIT inputs by
live ones step by step:

| Step | Funds in common | Cause | Nature |
|---|---|---|---|
| PIT as is | 16 | | |
| + live universe | 20 | the PIT ranks against a pool that includes retired funds | intentional (no survivorship bias) |
| + live `alpha_persistence` | 25 | `MIN_NAV_PERSIST = 84` (`shared/config.py`) gates only the live P2 pipeline; the PIT computes from 4 windows (about 54 months) | **inconsistency** |
| + live `return_ann_real` | 30 | PIT deflates with a 2-month CPI publication lag (with lag 0: identical for all 2,901 funds) | intentional (point in time) |

- The floor also decides live selection: of active funds with 60-83 months of NAV, 205 of 218 have no persistence. Without the floor, 21 of 30 holdings stay.
- Impact: the backtest speaks about a related model, not exactly the live one. The report prints the overlap of each reported scenario.
- Not changed: aligning the PIT alters an instrument used by pre-registered studies (owner decision); the floor itself is a selection rule (frozen).

### F10 Medium (L) - P2 regime metrics use unlagged labels and swallow errors
- `regime_returns.load_regime_history`: `RegimeClassifier(conn)` without publication lags; `except Exception` returns an empty frame, so the family is skipped and old rows stay.
- Impact today: none on selection (regime multipliers are 1.0). Fix later: fail loudly; decide the lag.

### F11 Low (L) - objective inputs degrade silently
- IPC averages one geography if the other is missing; a missing M3 counts as 0 (`shared/objective.py`). Series are complete today. The report's realised objective requires all three inputs.

### F12 Low (R) - two regime labellings in one report
- `2_Regimen` uses unlagged labels, the backtest lagged ones; they differ in 23 of 321 months. Stated on `3_Backtesting`.

### F13 Low (L) - positional year-on-year in `5_Macro_Indicadores`
- `pct_change(12)` by row (against R-9). No gap or duplicate month in the four series today. Fix later.

### F14 Info (L) - a fund that dies inside a window keeps its weight in cash
- The loss of that fall is not recorded, in the portfolio and in the pool (which drops it). Measured on the report run: 0 of 251 windows were affected, which is
  itself a symptom of F15. The sheet prints coverage.

### F15 High (L) - the NAV history is close to survivors-only
- Of 3,753 funds with monthly NAV, 3,705 report up to 2026-09 or later; only 48 ever stop (none before 2020).
- Cause: the catalogue is today's (FND-0198 identified the risk; retired funds are kept only from when the system began to see them).
- Impact: past returns of the portfolio AND of the pool, and every hit rate against IPC+M3, are favoured by an unknown amount. The comparison portfolio
  against pool is less affected than the absolute figures, but not immune.
- Fix: none inside this package (needs dead-fund NAV from a source). The sheet states the count, computed at each run.

## 2. Ruled out
- Duplicate rows across `metric_version` for scorer inputs: none. YTD join fan-out in `1_Cartera`: none.
- PIT score cache key includes the scorer configuration hash. Code changes still rely on the manual `CODE_VERSION` (checked by the `--no-cache` reconciliation).
- PIT `sharpe`, `max_dd`, `srri_nav`, `capture_ratio` agree with live for common funds.

## 3. Coverage matrix

C = checked with evidence above; - = not checked (wide sweep, after 12-01).

| Consumer | Silent filtering / masking | Time alignment / look-ahead | Counts, weights, basis | Parallel-path drift |
|---|---|---|---|---|
| Monthly report, backtest sheet | C F1, F5 | C F2, F3 | C F4, F6, F7 | C F3, F12 |
| Monthly report, other sheets | C (YTD join) | C F13 (macro sheet) | - | - |
| `fund_scorer` | C F8 | - | C F8 | C F9 |
| `portfolio_builder` / engine | - | - | - | C F9 (twin skip) |
| PIT engine and cache | C F14 | C F9 (lag, pool) | C F6 | C F9 |
| Stored metrics read by the DRAFT | C (section 0) | C (NAV age, gaps) | C (headline, max DD) | C F9 |
| P2 calculations (returns, rolling, momentum, peers) | - | C F10 | - | C F9 (floor) |
| FX conversion, NAV month-end alignment | - | - | - | - |

## 4. Follow-up tickets
- **FND-0470** (HIGH, frozen under R6): F8 and F9, selection design and PIT parity. Owner decisions.
- **FND-0471** (MEDIUM, after 12-01): F10, F11, F13, F14, the unchecked cells of the matrix, removal of the legacy `Backtester.run()`, a parity check.
- **FND-0436** (existing, deferred): F15 survivorship; the measurement is logged there.
