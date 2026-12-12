# D5 — stop / redesign criteria of the P3 selection model

**Status: DECIDED, 2026-12-12 (owner ruling, final; FND-0492, logged on FND-0438).** Committed strictly before any R6 result is read (owner decision 5,
`HANDOFF_FUND_RELIABILITY.md` §4; deadline 2026-12-31). The values in section 3 are the owner's. The three points first written as the agent's readings
were **confirmed by the owner on 2026-12-12** (final), with one precision: the inflationary regimes are evaluated POOLED. Nothing here changes after an R6 figure has been seen.

## 1. What D5 decides, and what it does not
- **It decides**, at the R6 review (about 2027-05), whether the selection model **continues**, is **simplified** (the matched pool or the simplest
  rule at the same turnover, the PREREG_P3_7 Q2 option) or is **stopped for redesign**.
- **It does not decide** the adoption of AC (hysteresis + fee penalty). That route is PREREG_P3_7 §13-14, with its own rules 1-3 and fee coverage.
  It does not change the mandate either (30 % FX cap, 15 % drawdown).

## 2. Inputs (all fixed now)
- **Series:** the point-in-time chained 1-month series of the model, against the costed matched pool (`3_Backtesting`, engine `point_in_time`),
  extended by the R6 forward shadow months. The 2026-12 shadow row is the post-flip build `b20261212145027` (FND-0325 flip `6995ff6`); 2026-11 is pre-flip.
- **Fees:** the fees the owner actually pays (FND-0438 D1). Until they are logged, every figure is labelled **PROVISIONAL, sin custodia DB (pendiente D1)**
  (stated entry and exit fees, no DB custody; owner ruling 2026-12-12: D1 does not block).
- **Survivorship haircut (C6)** is measured empirically on 2022-2026 and subtracted before C1, C2, C2b and C3 are read.

## 3. Criteria (owner values)
| # | Criterion | Rule | Value | Binding |
|---|---|---|---|---|
| C1 | Demonstrable selection skill | Lower bound of the 90 % CI of the net-of-cost Sharpe difference (model − costed matched pool, chained) over the R6 window, net of the C6 haircut | > 0 | yes |
| C2 | Drawdown mandate | Chained max drawdown, net, after C6 | < 15.0 % | yes |
| C2b | Drawdown risk | P(drawdown > 15.0 % within 36 months), block bootstrap, net, after C6 | <= 5.0 % | yes |
| C3 | Inflationary regimes | **Primary reference: the net annual return band 3.2 %–4.0 %** in Shock_Energetico / inflationary regimes. The hit rate against IPC+M3 there is reported, never binding | band | yes (band); IPC+M3 hit: no |
| C4 | Buyable portfolio | Share of PRODUCTION weight buyable at DB once `P3_CLASS_ACCESS_ENABLED = True` (post-R6) | 100 % | yes |
| C5 | Currency | Net non-EUR exposure | <= 30 % | yes (mandate; already a hard gate) |
| C6 | Survivorship haircut | Return and drawdown gap between the funds retired 2022-2026 (their last 36 months, by nature) and the survivors of the same nature over the same months | measured before R6 (agent, read-only) | input |

**C3 pass rule (owner-confirmed 2026-12-12):** the model's net ANNUALISED return over the inflationary months below, after C6, is **>= 3.2 %** (the lower edge of the band).
A return above 4.0 % passes; the band's upper edge is the mandate's reference, not a ceiling.
**C3 regimes (owner-confirmed 2026-12-12):** `Shock_Energetico`, `Estanflacion`, `Recalentamiento_Tardio`, `Recalentamiento` (`proyecto3/AGENTS.md`, regime table),
**evaluated POOLED**: one figure over the union of the months in any of the four regimes, never per sub-regime (a short isolated sub-regime sample would give false negatives).

**Known limitation (stated now):** the panel has no fund deaths before 2022 (FND-0436, owner decision D6 still open). C6 therefore does not cover 2000-2021.

## 4. Decision matrix (read once, at R6, in this order)
| Outcome | Condition | Consequence |
|---|---|---|
| STOP for redesign | C2, C2b or C3 fails | No promotion; the risk construction is redesigned under a new pre-registration |
| CONSTRUCTION DEFECT | C4 or C5 fails (C2, C2b, C3 pass) | No promotion until the construction is fixed; the model itself is not judged |
| SIMPLIFY | C1 fails (CI lower bound <= 0), C2-C5 pass | The matched pool / simplest rule at the same turnover replaces the ranking (PREREG_P3_7 Q2); the ranking code is retired |
| CONTINUE | C1-C5 pass | The single post-R6 promotion proceeds (Phase 3 sequence, which also lifts the FND-0492 freeze); AC adoption follows its own route |
| NOT INFORMATIVE | Fee coverage or the R6 sample insufficient (PREREG_P3_7 §14 item 3) | Carried to the next review, never a PASS |

**C3 in the matrix (owner-confirmed 2026-12-12):** a C3 failure is a mandate failure, like C2: STOP for redesign.

## 5. Reference values today (in-sample, PROVISIONAL, for orientation only, NOT a reading of R6)
- **12-08 17:18 DRAFT report:**
  - Sharpe difference +0.06, 90 % CI −0.11..+0.21 (C1 would fail);
  - chained max drawdown −10.2 % (C2 passes);
  - Shock_Energetico hit vs realised IPC+M3 13 %, mean excess −6.9 pp (informative only under this D5).
- **At the stated fees:** the baseline nets 0.08 %/yr with −26.4 % drawdown (FND-0438). C2 would fail at those fees: this is why D1 matters.
