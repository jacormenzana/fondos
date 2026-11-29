# Decision: seniority / age penalty in selection (Case 2, FND-0470 / FND-0472)

Single page, rewritten in place. State of 2026-11-29 22:30.

## Decision
**Portfolio gate: FAIL. Step 2 (unified λ(T) / prior / observability-floor engine) is NOT built. No selection rule, input or switch changed** (nothing to report under FND-0438).

- No counterfactual gives a statistically significant net Sharpe gain or drawdown reduction over the live rule at 0, 25 or 50 bp.
- On the owner's three criteria (FND-0470 log 3236), lowering the floor to 54 / 60 months is a trade-off, and none of it is significant. The live rule is: a missing metric adds 0, no rescaling, `alpha_persistence` only from 84 months.
  - **Sharpe:** the lower floors are worse (25 bp: -0.027 / -0.031).
  - **Max drawdown:** worse by 3.2 / 2.9 pp, and at 50 bp they breach the 15% mandate (-15.55% / -15.17%).
  - **IPC+M3 hit rate (12m):** better, 38.4% / 35.6% against 33.2% at 25 bp (+5.2 / +2.4 pp; not tested for significance). The breach of the drawdown mandate rules them out on the mandate, not on the Sharpe difference.
- Neutral imputation (0.50) is the worst variant: Sharpe -0.087 at 25 bp (P(better) 0.066), max drawdown -15.07% at 25 bp.

**Owner rulings 2026-11-29 ~22:50 (FND-0470 log 3263, FND-0472 log 3264):**
1. **D1: 84 months in BOTH engines.** The earlier "shorter horizon ~4.5-5 years" (log 3229 item 2) is withdrawn and phase a2 is cancelled. For the record: 54 and 60 breach the 15% drawdown mandate at 50 bp and lower the Sharpe; they raise the IPC+M3 hit rate.
2. **FND-0470 CLOSED as "current rule kept"** (event 1088, `REJECTED`, follow-up FND-0472). The 0 fill was already ruled; neutral, rescaling, the 54 / 60 floor, hard exclusion and the λ(T) engine are rejected on the net-portfolio rule (FND-0470 log 3236).
3. **FND-0472 phase a1 is the final unified rule**, now quantified. `3_Backtesting` reports the 54-month rule, which production does not run. The 54-month rule is exactly what the PIT engine applies today: its scores equal the PIT engine's on all 660,463 rows. Its figures at 25 bp: Sharpe 0.620 against 0.647, max drawdown -14.51% against -11.34%. Timing as scheduled: after the 12-01 DRAFT is verified, because it changes that sheet.

## Method (read only, full PIT universe, no sampling)
- **Script and outputs:** `out/audit/fnd0470_case2/case2_counterfactual.py` (git-ignored). Results in `case2_summary.json`, `step1a_*.csv`, `gate_table_<variant>_25bp.csv`; log in `run.log`.
- **Data:** 2005-01-31 to 2026-10-31, 262 dates, 3,739 funds, PIT `CODE_VERSION` pit-2, HEAD `a5428c4`.
- **Capture pass:** one pass of `pit_run.compute_pit_scores` with `frames_out`. Every variant rescores the same frames with the production `score_funds_from_df` and rebuilds the portfolio with `prepare_pit_backtest` / `assemble_table`. Those apply the same engine constraints, the FX budget and one fund per family.
- **Sanity checks:** rescoring reproduces the engine's scores with max |diff| 0 and identical eligibility (660,463 rows). The test-only re-implementation of `compute_base_scores` differs from production by 0 on 24 dates.
- **Inference:** Sharpe via `paired_sharpe_difference` (stationary block bootstrap, mean block 6, 2,000 resamples, 95% CI). Max drawdown difference via the same paired bootstrap. Step-1 means via the FND-0429/WP5 date-block plus family-cluster standard error.
- **Months:** finite NAV rows observable at t, the quantity P2 compares with `MIN_NAV_PERSIST`.

| Variant | Rule |
|---|---|
| `zero_p84` | **live rule (baseline)**: `alpha_persistence` NULL below 84 months, missing adds 0 |
| `pit_asis` / `zero_p54` | PIT engine today: identical scores on all rows, so its effective floor is 54 months (42 rows + 4 windows) |
| `zero_p60` | both engines at 60 months |
| `neutral_p84` | live rule, missing metric = 0.50 |
| `excl54_p84`, `excl60_p84` | live rule + hard exclusion below 54 / 60 months (Layer-1 style: ranks unchanged, fund ineligible) |

## Step 1(a): availability and score depression (eligible candidates, live rule, all date × sub-portfolio pools)
| History bucket | Share of pool | With ≥ 1 NULL scored metric | Weight missing (pts) | Score depression (pts) |
|---|---|---|---|---|
| 12-35 | 16.7% | 100% | 0.253 | 0.132 |
| 36-53 | 12.0% | 100% | 0.172 | 0.089 |
| 54-83 | 18.1% | 100% | 0.151 | 0.079 |
| ≥ 84 | 53.2% | 0.16% | 0.0004 | 0.0002 |

- **Score depression** is the exact gap to neutral imputation: 0.5 × missing weight × nature bonus.
- **Missing share by metric:** `alpha_persistence` 100% below 84 months. **`capture_ratio` is also age-gated in the PIT**: 90.4% missing at 12-35 months, 17.5% at 36-53, 0.1% at 54-83. Hence the >0.075 depression for funds under 36 months; log 3235 said `alpha_persistence` was the only age-gated metric. `sharpe` 0.2-1.3%; the other metrics ≈0.
- **Small cells:** n_valid per (date, sub-portfolio, Fund_Nature) cell has median 190 for `alpha_persistence` and 252-309 for the other metrics. Cells with fewer than 10 valid values: 4.1% for persistence, 1.6-2.6% for the others; fewer than 5: 0.4-2.8%. Rank compression (1/n) is a small-cell tail, not the main effect.

## Step 1(b): top-decile membership per (date, sub-portfolio, Fund_Nature) cell, against the live rule
| Variant | Top decile retained | Entrants (main bucket) | Top-decile 12m excess vs cell median (SE, t) |
|---|---|---|---|
| `zero_p84` (base) | — | — | +1.001% (0.447, 2.24) |
| `pit_asis` = `zero_p54` | 71.0% | 9,588 (9,500 at 54-83 months) | +0.793% (0.481, 1.65) |
| `zero_p60` | 74.8% | 8,337 (8,238 at 54-83) | +0.949% (0.474, 2.00) |
| `neutral_p84` | 73.0% | 8,954 (5,555 at 12-35) | +0.679% (0.478, 1.42) |
| `excl54_p84` | 68.8% (24,302 of 33,098 units remain) | 1,530 | +1.001% (0.508, 1.97) |
| `excl60_p84` | 65.1% (23,097 units remain) | 1,566 | +0.949% (0.516, 1.84) |

- **Entrants** are the variant's top-decile units that were not in the base's top decile.
- **Fewer units under exclusion:** cells shrink when their young funds are excluded, so the top decile holds fewer units.
- **Gate candidate (pre-declared rule: best top-decile forward excess):** `excl54_p84`, at +1.0012% against the base's +1.0013%.

## Step 1(c): funds demoted by `excl54_p84` (informational; survivorship-weakened, FND-0436; cannot trigger Step 2)
- **Demoted** (10,029 unit-months, 2,111 of them on funds now retired, median 50 months of history): 12m excess vs cell median +0.92% (SE 0.49, t 1.87). Formation volatility -1.72 pp vs the cell (t -8.4).
- **Promoted** (1,427, median 116 months): +0.43% (t 1.16), volatility -0.85 pp.
- **Attrition haircut:** worst decile of the cell for the truncated months. It fired on 0 demoted or promoted units; across all scored funds, 300 dead-fund unit-dates in 250 windows. The NAV history is close to survivors-only, so this leg is weak by construction.

## Gate: built portfolio, net of rotation (`net_turnover_1m`), against `zero_p84`
| Variant | bp | Ann. return | Vol | Sharpe | Max DD | IPC+M3 hit (12m) | ΔSharpe [95% CI] | ΔMax DD [95% CI] |
|---|---|---|---|---|---|---|---|---|
| `zero_p84` | 0 / 25 / 50 | 4.73 / 3.77 / 2.82% | 4.62% | 0.845 / 0.647 / 0.447 | -10.29 / -11.34 / -12.39% | 37.2 / 33.2 / 31.6% | — | — |
| `excl54_p84` | 25 | 3.85% | 4.47% | 0.685 | -11.76% | 34.8% | +0.038 [-0.053, +0.135] | -0.42 pp [-1.30, +2.83] |
| `excl54_p84` | 0 / 50 | — | — | 0.861 / 0.508 | -10.90 / -12.62% | 36.4 / 31.2% | +0.016 [-0.074, +0.108] / +0.061 [-0.039, +0.165] | not significant |
| `excl60_p84` | 25 | 3.75% | 4.35% | 0.679 | -11.24% | 33.6% | +0.032 [-0.057, +0.132] | +0.11 pp [-1.10, +3.03] |
| `zero_p60` | 25 | 3.65% | 4.66% | 0.616 | -14.20% (50 bp: -15.17%) | 35.6% | -0.031 [-0.127, +0.067] | -2.86 pp [-4.66, +1.42] |
| `pit_asis` = `zero_p54` | 25 | 3.71% | 4.73% | 0.620 | -14.51% (50 bp: -15.55%) | 38.4% | -0.027 [-0.129, +0.091] | -3.17 pp [-5.24, +1.27] |
| `neutral_p84` | 25 | 3.43% | 4.74% | 0.560 | -15.07% | 36.0% | -0.087 [-0.183, +0.021] | -3.73 pp [-6.30, +1.36] |

- **Constraints** held in every variant: max fund weight 7%, FX-exposed weight at most 30% (the budget), mean cash 0.00-0.04%.
- **Turnover:** exclusion lowers mean turnover (0.264 / 0.252 against 0.307), which is most of its gain as cost rises.
- **Gate rule:** significant net Sharpe gain OR drawdown reduction at every cost, inside the 15% cap. `excl54_p84` is inside the cap but not significant at any cost. **FAIL.**

## What this does not settle
- **Survivorship (FND-0436):** the hard-exclusion variants look better as costs rise. Their whole advantage sits inside a CI that includes 0, and the data under them is close to survivors-only.
- **The R6 study** reads its own pre-registered measures; nothing here read the forward-shadow fields.

## Delivered
- Regression test `proyecto3/tests/test_fund_scorer_missing_metric_fnd0470.py` (`e82e03b`): a missing metric adds 0, and the `dropna()` keeps `na_option="bottom"` from scoring a NaN as the best value. Mutation check: removing the `dropna()` fails 12 of 13 cases.
