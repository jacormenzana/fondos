# PREREG — FND-0479: Layer-3 macro multipliers calibrated within each Fund_Nature

Pre-registration, written 2026-12-05 BEFORE the A2 feasibility run and before any PIT run of these legs. Owner rulings of 2026-12-05 (four rounds, plan approved the same day).
This document is the single specification of the experiment. An edit after this commit and before the git tag `prereg-fnd0479` is listed in section 10 with its reason.
Code: `proyecto3/src/macro_legs.py` (legs), `shared/config.py` (`MACRO_LEGS*`, all OFF). Audit behind it: `out/audit/fnd0479_macro/` (local, git-ignored).

## 1. Hypotheses (two families, judged separately)

| Family | Legs | Hypothesis | Months where it acts and is judged |
|---|---|---|---|
| crisis | HY malus, HY bonus, VIX malus | In Crisis_Financiera, penalising the funds most exposed to wide HY spreads and to VIX moves (net of their volatility), and favouring the least exposed, improves the risk-adjusted result | Crisis_Financiera |
| inflation | oil bonus, rate malus | In energy-shock and stagflation regimes, favouring funds that gain with oil and penalising those that lose with ECB hikes improves the risk-adjusted result | Shock_Energetico, Estanflacion (Recalentamiento and Recalentamiento_Tardio have 0 months in 2005-2026) |

The r2 leg (an always-on malus on macro_r2) was dropped by the owner (weakest rationale, highest exposure to a chance pass).

## 2. Prior exposure (disclosed; it limits what the backtest can prove)

- The same 2005-2026 history was used before for these legs: the retirement of 2026-10-04 (FND-0225, its full-universe PIT runs: no robust benefit beyond 2008-09), the in-sample evidence on the sign of beta_vix (FND-0225), and the `crisis_variants.csv` evaluation of 2026-10-04 (variants sign_raw, z_vix, z_vix_resid, z_spread x 2 cut-offs; FND-0224 phase B). The choice of a residualised VIX on the low tail was informed by that evidence.
- FND-0299: 2017-2026 is already used up as a test set; the only blind data start on 2026-11-01.
- Consequence: the PIT gate of section 6 can REJECT a family; it cannot confirm one. Confirmation comes only from the forward holdout (section 8). Every run of section 5 is recorded in `scripts/audit/p3/pit_trial_ledger.py`, and the prior trials above are counted there for the Deflated Sharpe Ratio.

## 3. The legs (frozen)

Cut-offs are computed at each scoring date, on that date's frame only, per Fund_Nature, on one row per fund family (median of its classes), before the hard filters and the sub-portfolio split. A fund is flagged when its own signal is at or beyond the cut on the leg's tail.

| Leg | Family | Signal | Tail | Quantile | Multiplier | Regimes | Neutral natures |
|---|---|---|---|---|---|---|---|
| hy_malus | crisis | beta_spread_hy | low | p20 | 0.80 | Crisis_Financiera | — |
| hy_bonus | crisis | beta_spread_hy | high | p80 | 1.15 | Crisis_Financiera | — |
| vix_malus | crisis | beta_vix residualised on vol_ann within the pool | low | p20 | 0.80 | Crisis_Financiera | Mixtos (until FND-0442) |
| oil_bonus | inflation | beta_oil | high | p80 | 1.15 | Shock_Energetico, Estanflacion, Recalentamiento | — |
| rate_malus | inflation | beta_rate_eu | low | p20 | 0.85 | Recalentamiento_Tardio, Shock_Energetico, Estanflacion | — |

- Minimum: 20 families with a non-null signal per (date, Fund_Nature); below it the leg is 1.0 for that nature (never another nature's cut-off).
- VIX residual: rows with a null or non-finite beta_vix / vol_ann are dropped; the leg is 1.0 for the whole pool when fewer than 20 families remain, vol_ann is constant, or the fit is not finite.
- Product of the legs of one fund clipped to [0.70, 1.25]. No materiality floor.
- HY sign, fixed from the regressor convention only (no look at fund returns): spread_hy is the ICE BofA HY OAS LEVEL in percent (`macro_sensitivity.py`), + = wider spreads, so a low (negative) beta loses in wide-spread months: malus on p20, bonus on p80. Limitation: the regressor is the level, not the monthly change.
- Betas: P2's macro OLS (monthly log returns against factors in percent units), iterative VIF (`MACRO_VIF_ITERATIVE_ENABLED`); in the PIT, `pit_macro` variant `iterative_hy` (expanding window, publication lags, quarterly evaluation dates carried forward).

## 4. A2 — feasibility gate (return-free, before Phase 1b)

- Script: `scripts/audit/p3/macro_legs_feasibility.py` (read-only; reads no returns).
- Inputs: the newest PIT `scores_long.parquet` (OFF scores), the cached PIT betas of the `iterative_hy` variant, the cached PIT `vol_ann` panel; each beta date carried forward to the scores' month-ends (last beta date at or before the month). The keys and files used are written to the output. Approximation, stated in the output: the betas and scores come from older code than Phase 1b's.
- Statistic: for each (as_of, sub-portfolio) cell, the eligible funds are ranked by `score_final` (OFF) and by `score_final x macro_mult` (ON, the family alone); N = 10 (`max_funds_per_sub`); change = 1 - |top-N OFF ∩ top-N ON| / N. The family's figure is the mean change over the cells of its own months (section 1).
- Rule: a family whose figure is **below 5.0 %** is dropped before Phase 1b. Phase 1b runs only if at least one family passes. The verdict is logged on FND-0479.

## 5. Runs (Phase 2)

1. The 40-ISIN sample (`--sample-per-nature 4`), OFF and ON, by the agent (a smoke test, not evidence).
2. OFF full run (owner): `--macro-variant iterative_hy --keep-detail --macro-legs off`.
3. Rule-2 re-check on the OFF run's `macro_coverage.csv` (no returns): families per core nature in 2008-01..2009-06 at or above 20; min_n is lowered only if a core nature would fall back to neutral. Then the tag `prereg-fnd0479`.
4. ON per surviving family (`--macro-legs on --macro-families crisis|inflation`), reusing the OFF macro cache.
5. ON combined only if both families pass individually.

At most 3 ON runs. Each run is a trial in the ledger.

## 6. Gate (per family; all required)

| # | Criterion | crisis | inflation | combined |
|---|---|---|---|---|
| 1 | ΔSharpe ≥ 0 over the whole period and > 0 in the family's months; the 90 % block-bootstrap CI is not entirely below 0 | Crisis_Financiera | Shock_Energetico + Estanflacion | whole period and union of the three regimes |
| 2 | 0 extra months whose 12-month forward max drawdown breaches 15 %, vs OFF | whole period | whole period | whole period |
| 3 | Net return at 25 bp per side: ≥ −5 bp a year over the whole period and ≥ 0 bp in the family's months | Crisis_Financiera | Shock_Energetico + Estanflacion | union |
| 4 | Leave-2008-09-out ΔSharpe ≥ 0 | yes | yes | yes |
| 5 | Annualised turnover increase ≤ +5 pp vs OFF, in aggregate AND in each of Defensiva, Equilibrada, Dinámica | yes | yes | yes |
| P | Placebo: the family's selection-effect gain (top-N vs pool, forward returns of the OFF run) beats the placebo p95, one-sided, after Holm across the tested families | yes | yes | — |

- Placebo: one random fund-to-fund mapping within each Fund_Nature, fixed across all dates (keeps the persistence of the flags), 1,000 permutations. It calibrates the signal's selection effect, not criteria 1-5.
- Deflated Sharpe Ratio reported with the trial count of section 2 plus these runs.
- INCOMPLETE (never PASS) when: the gate self-test (synthetic planted effect passes, false-pass rate under the null ≤ α) is not green; `git diff --name-only <off_sha> <on_sha>` touches anything outside `doc/`; either manifest records uncommitted changes in `proyecto1/ proyecto2/ proyecto3/ shared/ scripts/ db/` (tracked or untracked; `.claude/`, root `*.md` and `doc/` ignored); for the crisis family, a core nature (Renta Fija Corto Plazo, Renta Fija Flexible, Mixtos, Renta Variable) has a crisis leg inactive in 2008-09 (except the VIX leg in Mixtos, neutral by rule).
- Reported, not gating: flag churn per leg month to month, depth of the worst 2008-09 drawdown ON vs OFF, active-cell coverage per leg and nature, the baseline config hash (a change of the baseline by R6 / FND-0402 before any flip means re-running the cached ON/OFF pair).

## 7. Decision

A family that passes may enter `MACRO_LEGS_ACTIVE_FAMILIES`; the master switch `MACRO_LEGS_CALIBRATED_ENABLED` flips only by owner order. A family that fails stays out; the documented contingency is variant B (a fixed common factor set and t-statistics), which needs a new ruling and is a new trial.

**Post-gate beta-regime study (owner 2026-12-05).** It runs ONLY after every gate verdict of section 6 is logged on FND-0479, never before; it plays no part in any gate decision. Its findings inform the owner's decision on variant B, whatever the gate verdicts are.
- Read-only script `scripts/audit/p3/macro_beta_regime_study.py`. It uses the production regression (`compute_macro_sensitivity`, P#11), and its output goes to `out/audit/fnd0479_macro/post_gate/`.
- Q1, stability: how much each fund's betas move across regimes. Measured as the rank correlation, within each Fund_Nature, between the beta estimated in a regime and the beta outside it.
  - Crisis_Financiera has 27 months, below the OLS minimum of 60, so per-regime betas are estimated with regime interaction terms (beta + beta × regime dummy) over the fund's full history, on a fixed small factor set.
- Q2, conditioning set: how much of the cross-sectional variation in the leg betas comes from the per-fund factor sets of the iterative VIF. Measured by comparing them with the same betas fitted on one fixed common factor set (vix_yoy, spread_hy, oil_yoy, d_rate_eu) and with their t-statistics.
- Q3, signal value: whether the regime-conditional and common-factor signals separate forward returns in crisis and inflation months better than variant A's signal. Measured as the selection effect of section 6, with its placebo.
- Same 2005-2026 history: it is exploratory, not confirmation, and it is recorded as a trial in `pit_trial_ledger`. The thresholds for pursuing variant B are set by the owner after the gate, before the study runs.

## 8. Forward holdout

`MACRO_LEGS_SHADOW_ENABLED` (owner order after the Phase 1b receipt) records the would-be multiplier in `fund_scores.score_detail` (`macro_mult_shadow`) in the monthly DRAFT builds: passive monitoring, selection stays OFF, never reads the R6 forward-shadow fields. The evidence is the FND-0299 checkpoint PIT re-runs (2028-10, 2029-10) on blind months from 2026-11-01. The crisis family is not judged there until at least one Crisis_Financiera month occurs.

## 9. Not modelled

Today's Fund_Nature and fund family applied at every date; today's vintage of revised macro series (CPI, CLI, M3) behind the regime labels and the partial betas; funds that closed before the master list existed (survivorship); the accepted residuals of the live data eligibility (as in every PIT run); per-fund factor sets of the macro OLS differ (the reason variant B exists).

## 10. Amendments after this commit

- 2026-12-05, after A2 and before the tag (owner order): section 7 gains the post-gate beta-regime study. It is scoped strictly after the gate, so it adds no pre-gate trial. It changes no parameter, criterion or run of sections 3-6.
- 2026-12-05, Phase 1b, before any OFF/ON run and before the tag (agent; the owner may veto any line before the tag): the choices section 6 leaves open, fixed in `scripts/audit/p3/macro_legs_gate.py`. No parameter of section 3 and no criterion threshold changes.
  - Series: the chained monthly series net of the trading it really does at 25 bp per side (gross_1m − 25 bp × turnover, the run's own formula); Sharpe against the cash leg; annual returns geometric, the family's months compounded over those months only.
  - Criterion 1: paired stationary bootstrap, mean block 6 months, 2,000 resamples, fixed seed; "not entirely below 0" = upper bound ≥ 0, for the whole period and for the family's months. Criterion 2: "extra" = a month whose forward 12-month path breaches −15 % ON and not OFF. Criterion 4 and the coverage rule: "2008-09" = calendar 2008 and 2009; the crisis coverage rule is INCOMPLETE if ANY Crisis_Financiera month there has a crisis leg with no flagged fund in a core nature. Criterion 5: annualised = mean monthly turnover × 12, absolute (+5 pp = +0.05); per sub-portfolio on its internal weights, rebuilt with the run's engine (INCOMPLETE if the rebuild does not reproduce the run's own turnover).
  - Inflation family months: Shock_Energetico + Estanflacion (section 6; the Recalentamiento regimes of section 1 have 0 months).
  - Placebo: selection effect on the 1-month forward return from the OFF run's NAV (the holding period of the monthly rebalanced portfolio), top 10 vs the pool of eligible OFF funds, per (month, sub-portfolio) cell of the family's months; the ON multiplier is the product of the factors the ON run recorded (`--keep-detail`); p = (1 + #placebo ≥ observed) / 1,001; Holm at α = 0.05 across crisis and inflation (both passed A2), so each family's verdict needs the other's ON run.
  - Self-test: synthetic panels, 300 null replications × 2 families and 20 planted, 199 permutations each; green = planted power ≥ 0.8 and per-family null false-pass rate ≤ α. Measured at this commit: power 1.00, per-family 0.028; family-wise 0.057 (reported, sampling error ±0.013).
  - Comparability (INCOMPLETE otherwise): both runs `--macro-variant iterative_hy`, `--hysteresis-band 0`, the same months and arguments except where they write, their cache and `--keep-detail`.
  - Section 5 step 3: `macro_coverage.csv` holds shares of funds, not families per nature, so the rule-2 re-check is `scripts/audit/p3/macro_legs_feasibility.py --rule2 --scores <OFF run>/scores_long.parquet` (return-free): families with each crisis leg's signal per core nature in every Crisis_Financiera month of 2008-01..2009-06, from the OFF run's own cached panels (keys recorded in its manifest), against the minimum of 20. A family counts when the class the run kept for it has the signal (a lower bound).
