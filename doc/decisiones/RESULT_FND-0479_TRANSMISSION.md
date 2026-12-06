# RESULT — FND-0479 macro transmission study (one page, rewritten in place)

Specification: `doc/decisiones/PREREG_FND-0479.md` section 10, entry of 2026-12-06 (T1-T9). Outputs: `out/audit/fnd0479_macro/transmission/` (local).
State: **S0 done (2026-12-06). S1 next, then Checkpoint 1 (owner Go/No-Go).**

## Verdict per hypothesis (so far)

| H | Question | State | Reading |
|---|---|---|---|
| H1 channel | Does macro pay between asset classes rather than within a nature? | **Supported by evidence on file** | The live regime-driven allocation already pays as drawdown control (S0 row 1). The within-nature uses tested so far did not pay (rows 2-4). |
| H2 measurement | Are the P2 macro betas the wrong measure? | open (S2) | FND-0225: the VIX beta carried no information beyond volatility (row 2). |
| H3 timing | Do the regime labels confirm a state too late? | open (S1 O1 − O2, S3) | The labels are coarse: Contraccion covers 47 % of months (row 7). |
| H4 encoding cost | Do binary flags cost more than they earn? | open (S5) | — |
| H5 power | Can 2005-2026 detect a modest effect at all? | open (T8) | The CPI-lag study could not (row 5). Daily NAV does not lengthen the episode history (row 8). |
| H6 segments | Does mixing segments cancel the effect? | open (S1 c, S4) | — |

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
- (none yet)
