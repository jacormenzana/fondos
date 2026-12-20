# Package: the corrected P3 model for the January 2027 build, ticket FND-0438

One page, rewritten in place (never amended). Source of scope: owner ruling FND-0438 log 3789, adjusted by log 3791; plan `HANDOFF_P3_JANUARY_MODEL.md`.

**Exit metric.** The January 2027 DRAFT is built on the corrected model (A + A' ON), after its baseline was pre-registered (PIT ON vs OFF) on FND-0438 and in
`doc/decisiones/D5_STOP_REDESIGN.md`. Time box: 3 sessions. Hard dates: 2026-12-25 (scheduled P1+P2), about 2027-01-05 (scheduled DRAFT, on the 31-Dec close).

**Reopening of 2026-12-20 (owner).** The model settings of this package stay as signed off. What changes: the January DRAFT is labelled `PRE_R6` (excluded from R6),
the official R6 baseline becomes baseline v2 (rebuild of 2027-01-18 to 01-20), and R6 runs 2027-02-01 to 2027-07-31. Scope, calendar and gates:
`doc/backlog/PKG_R6_FREEZE.md`, which carries the remaining steps below from now on.

## 1. State (2026-12-13)
**Decided by the owner on 2026-12-13:** manager rule `weight:0.15`; `P3_CLASS_ACCESS_ENABLED`, `P3_FEE_AWARE_CLASS_ENABLED`, `CREDIT_QUALITY_FACTSHEET_ENABLED` and `P3_EXIT_TERMS_ENABLED` ON. The official baseline is in
`doc/decisiones/D5_STOP_REDESIGN.md` section 6.

| Step | State |
|---|---|
| Safeguard 1, `Acceso DB` threshold in header and legend | Done, `8acc18d` |
| Safeguard 2, FND-0402 NULL-exclusion check | PASS: 0 NULL-driven exclusions; 25 of 299 Defensiva-eligible funds turn High Yield (FND-0402 log 3796) |
| Compact audit (section 2) | Done; replaces the full audit of FND-0490 log 3724 (2) by owner ruling in session, 2026-12-12 |
| A' FND-0444 + FND-0490 (section 3) | Built; ON with `weight:0.15` |
| A' 2b closed-month window (section 4) | Built in `14e3c64`, P2 recomputed |
| FND-0495 exit terms | Migration and backfill live: 3 columns, 2,937 of 3,775 funds filled; rule ON |
| PIT comparison and baseline | Done: plan FND-0438 log 3844, results log 3849, baseline run `jan2027_baseline` |
| Check of the live builder, read-only, 2026-12-13 | 30 funds, 25 houses, largest house 9 %, currency 30 %, no excluded class held, no sub-fund twice |

**Left, in this order (2026-12-20; tracked in `PKG_R6_FREEZE.md`):**
1. 2026-12-25, scheduled P1+P2 cycle. The credit tier already reached `fund_master` with the manual cycles of 12-18/19 (426 universe funds sourced `factsheet`); compare the changed funds with the 282 of the simulation after the cycle.
2. About 2027-01-05, scheduled DRAFT: the first one on this model, labelled `PRE_R6` (not an R6 month).
3. The final rebuild of the December DRAFT with `--no-shadow`: not before the seal of 2027-01-28 (no manual build until then).
4. FND-0499 (C6 haircut): CLOSED 2026-12-16; its part 2 runs after the 12-25 cycle.

PRODUCTION does not change before the R6 reading (`P3_PROMOTION_FREEZE` until 2027-07-31 from the seal).

## 2. Compact transversal audit (FND-0444, FND-0490, FND-0489, FND-0470)
Read-only, 2026-12-12, scoring run of that day (942 eligible funds), `DUPLICATE_FUND_*` thresholds unchanged.

| # | Shared assumption | Found | Consequence for the batch |
|---|---|---|---|
| 1 | "Same manager" = the raw `management_company` string (twin rule, promotion gate, cap) | False: one house has several legal names. With the house name as key the twin rule finds 245 pairs instead of 187 (58 added, 0 lost). The DWS pair LU0826453069 / LU1663960265 (correlation 1.0000) is one of them | One switch moves the twin rule, the gate and the cap to the house together |
| 2 | One house key fits both uses | False: `group_key` gives each fund of a hosting ManCo its own key. Right for the cap; for the twin rule it would hide two classes of one hosted fund | Twin key = the mapped house, else the normalised manager string (only widens today's rule) |
| 3 | `GATE:DUPLICATE_FUND` passing means no duplicate | False: **PRODUCTION `b20261115113822` holds the DWS pair** (3.5 % + 3.5 % of the portfolio in one sub-fund). Both December DRAFTs are clean | Closed by 1; PRODUCTION is replaced only by a post-freeze promotion |
| 4 | Live and PIT apply one construction rule | False twice: live counts each fund twice against the cap (FND-0490), and the PIT has no twin rule | Live stops re-counting; the PIT receives the twins. Twins are a static identity taken from the last 36 months, so a class dead before that window is deduplicated by family only |
| 5 | Equal scores have a defined order | False: no ISIN tie-break. 14 to 16 buyable candidates per sub-portfolio sit in exact ties. Missing metrics score 0 (FND-0470, ruling kept), which makes ties more likely, not wrong | Tie-break: score descending, then ISIN ascending |
| 6 | Family dedup could keep a class that cannot be bought | No defect: an ineligible class scores 0 and the fee-aware choice only takes eligible classes | None |
| 7 | FND-0489 parity (D2 capture sign, D3 momentum lag) affects construction | No: both act on scores, upstream, equally in every PIT arm | Stay deferred; they do not bias the ON vs OFF comparison |
| 8 | The cap leaves enough choice on buyable funds | Open, the owner's question: 207 / 422 / 423 buyable candidates over 63 / 95 / 96 houses (Defensiva / Equilibrada / Dinamica); DWS is the largest (18 / 54 / 47) | Measured by the 4-way sensitivity |

## 3. Design of the A' batch (FND-0444 + FND-0490)
- **One switch, `P3_MANAGER_RULE`, so the two tickets can only release together.** `legacy` (the value until 2026-12-13) keeps the old selection bit for bit, live and PIT. Any other value turns on, at once: the house key in the twin rule and the gate, the single count, the ISIN tie-break, and the chosen cap.
- **Values:** `none` · `count:N` (per house, whole portfolio) · `house_nature:N` (per house and `Fund_Nature`, whole portfolio) · `weight:X` (house share of the master portfolio, 0.12 = 12 %).
- **Weight cap:** select, weigh, and while a house is above the cap drop its lowest-scored fund of the sub-portfolio and select again (the mechanism of the currency budget).
- **Command used:** `p3_pit_backtest.py --manager-rule-grid "legacy,none,count:5,count:4,house_nature:1,house_nature:2,weight:0.12,weight:0.15,count:3,count:2"`, with `--switch NAME=0|1` for class access, fee-aware class and exit terms; output `manager_rule_experiment.csv`.
- **Sensitivity arms:** `none`, `count:5`, `count:4`, `house_nature:1`, `house_nature:2`, `weight:0.12`, `weight:0.15`, `count:3`, `count:2`. The owner chose `weight:0.15`.
- **PIT cache:** only scores are cached, and the rule acts after them. The rule is recorded in the manifest with its own selection key; it does not enter the score key, which would recompute identical scores for every arm.
- **Portfolio invariants (log 3724, constraint 3):** end-to-end tests on the built portfolio: no duplicate sub-fund, and the house limit holds.

## 4. Design of 2b (the closed-month window)
- **Rule:** a trailing window runs between two closed month-ends exactly N months apart, both included: N months hold N monthly returns. A fund without the base close has no value, never a shorter window. One definition, `shared/closed_month.py`.
- **Where:** `rolling_Ny` of `fund_metrics` and of the time series, `momentum_1y` / `_3y`, the closed 12 months of FND-0492, the PIT trailing metrics (only read by variants that are OFF; their cache keys carry the rule). The audit and the report recompute it on their own.
- **T3:** P2 stores the closed 1, 3 and 6 months; `1_Cartera` ends with 1M, 3M, 6M and annualised 3Y and 5Y on the same anchor as the 12 months, each checked against the NAV.
- **Measured, read-only, 2026-12-13** (`out/audit/january_model/`): OFF reproduces the stored values exactly on the 40-fund sample; ON, `rolling_1y` equals the stored closed 12 months on 38 of 38 funds. Change on the sample, median (10 % to 90 %), in points: 1Y 0.0 (-2.0 to 1.4), 3Y 0.9 (0.1 to 1.9), 5Y 0.1 (-0.1 to 0.8).
- **Funds that lose a value** (2,909 in the universe with 12 months or more): 1Y 13, 2Y 6, 3Y 2, 5Y 5, 10Y 14. In 39 of the 40 cases the fund is up to one month too young, which the old 35-day tolerance let through.
- **Selection:** no live score input reads a rolling window. The one coupling is the data-suspicion panel (largest |z| 42.9 against a limit of 50 in the 0.9 replay): re-run `out/audit/p3_report_audit/replay_09a_a1.py` after the recompute.
- **Between the switch and the recompute** the report gate finds the old stored 3Y / 5Y values and refuses the report. Intended: no report mixes the two windows.
- **Known limit:** `momentum_1y` / `_3y` subtract the peers' values of the previous run (audit B5, D3), so they mix both windows until the second run after the switch. P3 does not score them.
