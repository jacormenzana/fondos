# D5 — stop / redesign criteria of the P3 selection model (DRAFT)

**Status: DRAFT, 2026-12-12 (FND-0492 S2).** It is NOT D5 until the owner sets every value marked **[OWNER]** and it is committed as
`D5_STOP_REDESIGN.md`. **Deadline 2026-12-31**, strictly before any R6 result is read (owner decision 5, `HANDOFF_FUND_RELIABILITY.md` §4).
The numbers shown next to [OWNER] are the assistant's proposals, derived from the mandate and the plan. They are not decisions.

## 1. What D5 decides, and what it does not
- **It decides**, at the R6 review (about 2027-05), whether the selection model **continues**, is **simplified** (the matched pool or the simplest
  rule at the same turnover, the PREREG_P3_7 Q2 option) or is **stopped for redesign**.
- **It does not decide** the adoption of AC (hysteresis + fee penalty). That route is PREREG_P3_7 §13-14, with its own rules 1-3 and fee coverage.
  It does not change the mandate either (30 % FX cap, 15 % drawdown).

## 2. Inputs (all fixed now)
- **Series:** the point-in-time chained 1-month series of the model, against the costed matched pool (`3_Backtesting`, engine `point_in_time`),
  extended by the R6 forward shadow months.
- **Fees:** the fees the owner actually pays (FND-0438 D1). Until they exist, every figure is labelled **PROVISIONAL** (stated fees, no DB custody).
- **Survivorship margin (C6)** is subtracted before C1 and C2 are read.

## 3. Criteria
| # | Criterion | Rule (proposal) | Value |
|---|---|---|---|
| C1 | Demonstrable selection skill | Lower bound of the 90 % CI of the Sharpe difference (model − costed matched pool, chained, net of fees, after C6) | > 0 **[OWNER]** |
| C2 | Drawdown mandate | Chained max drawdown, net, after C6 | < 15 % **[OWNER: confirm]** |
| C2b | Drawdown risk | P(drawdown > 15 % within 36 months), block bootstrap | <= 5 % **[OWNER]** |
| C3 | Inflationary regimes | Hit rate against IPC+M3 in Shock_Energetico windows; or the net band (3.2-4.0 %) as the primary reference there | hit >= 40 % **[OWNER: floor, or band as the reference]** |
| C4 | Buyable portfolio | Share of PRODUCTION weight buyable at DB with `P3_CLASS_ACCESS_ENABLED` ON | 100 % **[OWNER: confirm]** |
| C5 | Currency | Net non-EUR exposure | <= 30 % (mandate; already a hard gate) |
| C6 | Survivorship margin | Return and drawdown gap between the 830 funds retired 2022-2026 (their last 36 months, by nature) and the survivors of the same nature over the same months; subtracted from C1-C3 | measured before R6 (agent, read-only) |

**Known limitation (stated now):** the panel has no fund deaths before 2022 (FND-0436, owner decision D6 still open). C6 therefore does not cover 2000-2021.

## 4. Decision matrix (read once, at R6, in this order)
| Outcome | Condition | Consequence |
|---|---|---|
| STOP for redesign | C2 or C2b fails | No promotion; the risk construction is redesigned under a new pre-registration |
| CONSTRUCTION DEFECT | C4 or C5 fails (C2 passes) | No promotion until the construction is fixed; the model itself is not judged |
| SIMPLIFY | C1 fails (CI includes or is below 0), C2-C5 pass | The matched pool / simplest rule at the same turnover replaces the ranking (PREREG_P3_7 Q2); the ranking code is retired |
| CONTINUE | C1-C5 pass | The single post-R6 promotion proceeds (Phase 3 sequence); AC adoption follows its own route |
| NOT INFORMATIVE | Fee coverage or the R6 sample insufficient (PREREG_P3_7 §14 item 3) | Carried to the next review, never a PASS |

C3 informs the owner's reading. It does not change the outcome unless the owner makes it binding: **[OWNER: binding / informative]**.

## 5. Reference values today (in-sample, PROVISIONAL, for orientation only, NOT a reading of R6)
- **12-08 17:18 DRAFT report:**
  - Sharpe difference +0.06, 90 % CI −0.11..+0.21 (C1 would fail);
  - chained max drawdown −10.2 % (C2 passes);
  - Shock_Energetico hit vs realised IPC+M3 13 %, mean excess −6.9 pp (C3 would fail at a 40 % floor; the audit's X3).
- **At the stated fees:** the baseline nets 0.08 %/yr with −26.4 % drawdown (FND-0438). C2 would fail at those fees: this is why D1 matters.
