# RESULT — FND-0479 macro transmission study (one page, rewritten in place)

Specification: `doc/decisiones/PREREG_FND-0479.md` section 10, entry of 2026-12-06 (T1-T9). Outputs: `out/audit/fnd0479_macro/transmission/` (local).
State: **CLOSED — verdict REJECTED (2026-12-06).** S0 and S1 done; S2-S6 not run (owner: Option C rejected). S1 run `out/audit/fnd0479_macro/transmission/20261206_110001` (code bec31ce); d1 re-check run `20261206_112540` (code dcb2112 + label fix).

## Verdict

**No channel meets the T2 floor in any of its 25 configurations (22 in S1, plus 3 recalibrated d1 caps).** Owner decision at CP1 (2026-12-06, log 3538): Option B with automatic fallback to Option A, no S2/S3. The d1 re-check failed, so Option A applies:
- FND-0479 closes **REJECTED**, citing this page.
- Every `MACRO_LEGS_*` switch stays **OFF permanently** (`shared/config.py`). Turning one on again needs a new pre-registration and new out-of-sample evidence (FND-0299 holdout), not a flip.
- The live regime-driven allocation (`REGIME_WEIGHTS`, S0 row 1) stays the **only macro channel** in production. Macro inside a Fund_Nature is for monitoring and reporting only.

**Option B result: d1 re-check with recalibrated caps** (`20261206_112540/s1_configs.csv`). The caps were frozen in PREREG §10 and log 3538 before the run. Δ is measured against OFF.

| Cap on aggregate scenario loss | Δ real pp/yr | Δ adverse CDaR90 pp | Δ worst adverse 12m DD pp | Turnover/yr | Meets T2 |
|---|---|---|---|---|---|
| 1.0 % | −0.21 | −0.33 | +0.62 | 4.36 | no |
| 1.5 % | −0.01 | −0.22 | −0.02 | 3.81 | no |
| 2.0 % | −0.01 | 0.00 | 0.00 | 3.72 | no |

The tightest cap buys 0.6 pp of 12-month drawdown and loses 0.3 pp of CDaR90. The floor requires 2 pp. A first d1 run (`20261206_111856`) lost its 1.0 % row because the labels collided (`d1_cap{:.2f}` maps 0.010 and 0.015 to the same key). The label was fixed and the check re-run. The ledger counts both runs: 2 + 3 trials.

## Verdict per hypothesis

| H | Question | State | Reading |
|---|---|---|---|
| H1 channel | Does macro pay between asset classes rather than within a nature? | **Supported, and already exploited** | The live regime mix pays as drawdown control (S0 row 1). On top of it, an extra between-nature tilt, even with perfect regime foresight, adds nothing: a′ moves real return by −0.10..0.00 pp/yr and adverse CDaR90 by 0.0..+0.13 pp. Within-nature (b) and within-cluster (c) tilts LOSE 0.2-1.5 pp/yr, mostly through turnover (5.7-8.0 a year against 3.7). |
| H2 measurement | Are the P2 macro betas the wrong measure? | Partly answered | Market-factor exposures (Stage F: stable, cluster ARI 0.95, 87 % of portfolio weight covered) give no better selection signal than the P2 betas did. |
| H3 timing | Do the labels confirm a state too late? | **Real, but not enough** | Regime labels (sign source i): foresight (O1) vs known at t (O2) is worth 0.00-0.33 pp/yr. Continuous states (ii): foresight of next month's state is worth 1.1-1.2 pp/yr within nature and within cluster (Δ real: O1_ii_b −0.32 vs O2_ii_b −1.45 pp/yr; O1_ii_c −0.23 vs O2_ii_c −1.47). Even with perfect foresight, no selection tilt beats OFF. |
| H4 encoding cost | Do the tilts cost more than they earn? | **Yes, for selection tilts** | The b and c channels add 2-4 turnovers a year; the costs exceed any gross effect. |
| H5 power | Can 2005-2026 detect the floor? | **Yes, for the whole period** | Whole-period MDE 0.02-0.93 pp/yr, below the 1 pp floor: these are "irrelevant", not "untestable". Per regime: Crisis 4 episodes / 27 months, Estanflacion 2 / 21 (Crisis CDaR90 MDE 0.03-4.7 pp across configurations; a 4-episode bootstrap is fragile). |
| H6 segments | Does mixing segments cancel the effect? | Not supported | Between-nature means explain 24 % and between-cluster means 10 % of the cross-sectional variance of next-month returns; selecting within clusters (c) is the WORST channel. |

The one cell at its floor: the nature-level tilt with the fixed signs under perfect foresight (O1_i_a) improves CDaR90 in Crisis_Financiera months by 2.4 pp, but costs 0.34 pp/yr of real return over the whole period (the F1 limit is 0.25). The same tilt known at t (O2_i_a) costs 0.42 pp/yr.

## S1 — figures (real, net of 25 bp per side; OFF: real 1.56 %/yr, adverse CDaR90 −15.3 %, worst adverse 12-month drawdown −16.7 %, turnover 3.68/yr, zero-tilt identity exact)

| Channel | Best configuration | Δ real pp/yr | Δ adverse CDaR90 pp | Δ worst adverse 12m DD pp | Turnover/yr | Meets T2 |
|---|---|---|---|---|---|---|
| a nature mean | O1_ii_a | −0.10 | −0.24 | 0.00 | 4.77 | no |
| a′ sub-portfolio reweighting | O2_ii_a′ / O1_ii_a′ | 0.00 / −0.01 | +0.06 / +0.01 | +0.04 / −0.02 | 3.74 | no |
| b within nature | O1_ii_b | −0.32 | −0.79 | +0.24 | 7.93 | no |
| c within PIT cluster | O1_ii_c | −0.23 | −0.19 | +1.16 | 7.96 | no |
| d2 continuous risk penalty | γ 0.10 | −0.30 | +0.33 | +0.52 | 3.97 | no |
| d1 aggregate cap | 5/10/15 % (never binding); recalibrated 1.0 % | 0 / −0.21 | 0 / −0.33 | 0 / +0.62 | 3.68 / 4.36 | no (see Verdict) |

Full table: `s1_configs.csv`; cells and MDE: `s1_cells.csv`; Stage M coefficients: `s1_summary.json`.

## S0 — evidence already on file (no new computation)

| # | Channel | Evidence | Reading |
|---|---|---|---|
| 1 | Allocation: regime → sub-portfolio mix (LIVE, `REGIME_WEIGHTS`) | FND-0193 ablation A3, verdict-of-record run 20261019_080808 (`value_FND-0193/ablations.csv`, `REPORT.md`), 260 months. Model with the regime mix vs the static mix: max drawdown −14.2 % vs −20.5 % (6.3 pp better); probability of a 15 % drawdown within 36 months 2.4 % vs 10.1 %; annual return 4.02 % vs 4.32 %; Sharpe 0.682 vs 0.639 (90 % CI of the difference −0.08..+0.15). Same comparison on the eligible pool (B-POOL vs B-STATIC): max drawdown −12.6 % vs −16.8 %, Sharpe 0.614 vs 0.569. The layer was KEPT on the drawdown rule. | **Macro information already earns its place here, as drawdown control (the mandate), at about 0.3 pp/yr of nominal return.** How much of it is a single episode is measured in S1 (T8). |
| 2 | Within nature: VIX beta | FND-0225 logs 612/614 (runs 20261004_165611, 20261004_172934): z_vix IC against forward 12-month drawdown +0.04 (crisis) vs +0.60 for plain low volatility; the part net of volatility had the wrong sign (−0.15). The corrected leg's benefit came from 2008-09 only (2016-20: −2.9 pp return). | No information beyond volatility, one episode. This is why A1.2 puts volatility in as a control. |
| 3 | Within nature: HY-spread beta | FND-0225 log 614: −0.9 pp return / −0.1 pp drawdown in crisis, about 0 elsewhere. | No value. |
| 4 | Within nature: calibrated legs | FND-0479 gate (logs 3532-3533): crisis and inflation both FAIL (Sharpe, net return, leave-2008-09-out, turnover +24 / +80 pp, placebo p 0.99 / 0.48). | Fails as encoded. |
| 5 | Timing of the regime input | P3-8 CPI-lag study (`doc/audit/P3_8_REGIME_CPI_REPORT.md`): only 15-18 of 321 months change label; MDE 0.19-0.25 pp above the 0.10 pp margin. | Not testable with this design (power). |
| 6 | Score multipliers by regime | FND-0193 A1: removing Layer 3 changed Sharpe by −0.0003 (CI ±0.058); retired 2026-10-19. | No value. |
| 7 | Regime labels 2005-2026 | `gold.regime_history` (flat-tree-v2): Contraccion 121 months, Shock_Energetico 68, Expansion 29, Crisis_Financiera 27, Estanflacion 19, both Recalentamiento labels 0. | Coarse: one label for almost half the history. |
| 8 | Data depth | `bronze.fund_nav_daily`: median first date 2012-08 (10th percentile 2000-06). `bronze.series_macro` has DE 10-year yield, HY OAS, WTI, VIX and EUR/USD from 2000, and **no equity index**. | Daily NAV adds no episodes; the equity factors come from the French library (T3). |

Side fact (not this study; FND-0158 / P3-7 AC arm): in the same study the 10 % hysteresis band gave Sharpe 0.682 with 15.8 % monthly turnover, against 0.544 with 29.8 % at band 0. The live flag is OFF, so the live turnover is about 360 %/yr.

## Checkpoint log
- 2026-12-06 CP1 reached: no channel kept; the d1 caps never bound, so d1 was untested. Options A / B / C were put to the owner.
- 2026-12-06 Owner: Option B with fallback to A, no S2/S3 (log 3538). The d1 re-check failed the floor, so Option A applies: REJECTED, `MACRO_LEGS_*` permanently OFF, regime allocation is the only macro channel.
