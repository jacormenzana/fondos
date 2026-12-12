# Package: the corrected P3 model for the January 2027 build, ticket FND-0438

One page, rewritten in place (never amended). Source of scope: owner ruling FND-0438 log 3789, adjusted by log 3791; plan `HANDOFF_P3_JANUARY_MODEL.md`.

**Exit metric.** The January 2027 DRAFT is built on the corrected model (A + A' ON), after its baseline was pre-registered (PIT ON vs OFF) on FND-0438 and in
`doc/decisiones/D5_STOP_REDESIGN.md`. Time box: 3 sessions. Hard dates: 2026-12-25 (scheduled P1+P2), about 2027-01-02 (scheduled DRAFT).

## 1. State
| Step | State |
|---|---|
| Safeguard 1, `Acceso DB` threshold in header and legend | Done, `8acc18d` |
| Safeguard 2, FND-0402 NULL-exclusion check | PASS: 0 NULL-driven exclusions; 25 of 299 Defensiva-eligible funds turn High Yield (FND-0402 log 3796) |
| Compact audit (section 2) | Done; replaces the full audit of FND-0490 log 3724 (2) by owner ruling in session, 2026-12-12 |
| A' FND-0444 + FND-0490, shipped OFF | Built (section 3), `P3_MANAGER_RULE = "legacy"`. Replay on the live database: `legacy` selects the same 30 of 30 funds as DRAFT `b20261212145027`. No full receipt yet: one, at package delivery |
| A' 2b closed-month window + CALC bump | Next, session 2. To be committed before the 2026-12-25 cycle |
| PIT ON vs OFF, 4-way FND-0490 sensitivity, owner picks the rule | Session 3 |
| Flips (one reviewed commit) and January build | After the owner's choice |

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
- **One switch, `P3_MANAGER_RULE`, so the two tickets can only release together.** `legacy` (shipped) keeps today's selection bit for bit, live and PIT. Any other value turns on, at once: the house key in the twin rule and the gate, the single count, the ISIN tie-break, and the chosen cap.
- **Values:** `none` · `count:N` (per house, whole portfolio) · `house_nature:N` (per house and `Fund_Nature`, whole portfolio) · `weight:X` (house share of the master portfolio, 0.12 = 12 %).
- **Weight cap:** select, weigh, and while a house is above the cap drop its lowest-scored fund of the sub-portfolio and select again (the mechanism of the currency budget).
- **Command (session 3, with the A switches ON):** `p3_pit_backtest.py --manager-rule-grid "legacy,none,count:5,count:4,house_nature:1,house_nature:2,weight:0.12,weight:0.15,count:3,count:2"`; output `manager_rule_experiment.csv`. Still missing for that run: command-line overrides for the three A switches, and the fee columns the fee-aware choice needs in the PIT.
- **Sensitivity arms:** `none`, `count:5`, `count:4`, `house_nature:1`, `house_nature:2`, `weight:0.12`, `weight:0.15`, `count:3`, `count:2`. The owner chooses; the agent does not.
- **PIT cache:** only scores are cached, and the rule acts after them. The rule is recorded in the manifest with its own selection key; it does not enter the score key, which would recompute identical scores for every arm.
- **Portfolio invariants (log 3724, constraint 3):** end-to-end tests on the built portfolio: no duplicate sub-fund, and the house limit holds.
