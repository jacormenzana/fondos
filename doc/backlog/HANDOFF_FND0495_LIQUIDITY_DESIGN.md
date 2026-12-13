# Handoff: FND-0495, design of a liquidity rule for P3 (read-only study)

Written 2026-12-13, at the end of the FND-0438 data-integrity session. This page is the complete brief of a fresh session. Reply in English, concise, decision first.

## 1. Mission (owner order, 2026-12-13)
Design-and-evidence study of how P3 should treat illiquid funds. Output: ONE report with a reasoned recommendation, for the owner to decide. **Do not propose or prepare any automatic activation of a rule.**

It is the first of three steps. The next two are NOT in this session: (2) the January-model backtest comparison, with the option the owner selects as an additional scenario; (3) the December DRAFT
rebuild, only after the January-model decisions, with `--no-shadow` and under December's rules, so that December's R6 record (`b20261212145027`, FND-0438 log 3772) stays intact.

## 2. Hard constraints
- **Strictly read-only.** No change to code, database, tickets or configuration. No commit, no ticket log, no `open_ticket` / `transition` / link / close, no launcher, no P1 / P2 / P3 run that persists.
  A new defect goes in the report as a finding, not in a ticket.
- The only files written: analysis scripts in the session scratchpad, and the report with its tables in `out/audit/fnd0495_liquidity_design/` (git-ignored).
- Database connections with `conn.read_only = True` (the server then refuses any write). Aggregates first, samples of at most 50 rows (`doc/reglas/NORMAS_SQL_TOKENS.md`).
- **The recommendation rests on investment and governance principles, never on backtest results.** Run no backtest. A ranking or portfolio replay describes impact; it is not an argument for or against an option.
- Generic signals only (P#5): no ISIN list and no fund-name list as a rule. Fund names may be used to CHECK a classification by hand, never to define it.
- If a step seems to need a write, stop and ask.

## 3. Read first
1. Pre-flight: `C:\Users\jacor\.conda\envs\des\python.exe scripts/gov/repo/preflight_check.py`. `.claude/settings.local.json` and `SKILL.md` are not yours.
2. `AGENTS.md`, `proyecto3/AGENTS.md`, `doc/reglas/PRINCIPIOS_DISENO.md`, `doc/reglas/NORMAS_FUENTES_EVIDENCIA.md` (which source may set a fund attribute).
3. FND-0495: description and log. FND-0438: logs 3789 (January model), 3824 and 3825.
4. Evidence of the previous session: `out/audit/fnd0438_p3_validation_20261213/`.

## 4. Verified facts (2026-12-13, live database after the cleanup; re-check before quoting)

**The signal in use does not measure what the owner is asking about.** `short_liquidity_flag` (P2, `proyecto2/src/calculations/short_horizon.py`) is the share of days on which the NAV equals the previous day's. It is
high for an infrequently priced fund AND for a fund whose NAV barely moves, and it can be low for a truly illiquid vehicle. P3 uses it only to decide whether daily data can be trusted: above
`SHORT_LIQUIDITY_TRUST_THRESHOLD` = 0.2 the short drawdown and short volatility gates are SKIPPED (fail-open).

| Flag at or above | Active funds with metrics | Eligible | Eligible and buyable at DB |
|---|---|---|---|
| 0.2 | 100 | 32 | 20 |
| 0.3 | 38 | 10 | 7 |
| 0.4 | 20 | 6 | 3 |
| 0.5 | 8 | 4 | 1 |
| 0.7 | 5 | 3 | 0 |

**Illiquid vehicles found so far** (text search of the KID; a starting point, not a census):

| ISIN | Fund | Flag | Today | KID wording |
|---|---|---|---|---|
| IE00B3Q8M574 | GAM Swiss Re Cat Bond | **0.032** | **HELD: 5.5 % in PRODUCTION and in the December DRAFT**, Defensiva #6 | invests in catastrophe bonds; redemption request at least 6 business days before the dealing day |
| LU0951570927 | Schroder GAIA Cat Bond | 0.76 | eligible, Defensiva #54, Equilibrada #224 | at least 80 % in catastrophe-linked products; a liquidity-risk warning |
| LU2232093869 | Partners Group ELTIF P | 0.96 | eligible, Equilibrada #512 | "the illiquidity of the underlying investments limits the ability to trade in and out" |
| LU3085135641 | DB Private Markets LC500 | 0.96 | eligible, Equilibrada #384 | 12-month redemption notice; no redemption in the first 36 months |
| LU3085135567 | DB Private Markets LC | 0.96 | ineligible only because of its real return | not read yet; same sub-fund as LC500 |
| LU2867168812, LU2867168655, LU2867168739 | Apollo ELTIF classes | none | active, no metrics yet | not read yet |
| LU3085135724, LU2232093604 | DB Private Markets LC5000, Partners Group ELTIF C | none | active, no metrics yet | not read yet |

- **A vehicle-type rule and a flag rule give opposite answers for the one fund that is held** (IE00B3Q8M574). Its `Fund_Nature` is `Renta Fija Corto Plazo`: check whether that is right, since it decides its sub-portfolio and its peers.
- **Stable-NAV funds the flag also catches:** LU0034353002 DWS Floating Rate Notes 0.52, LU2575945485 AB Fixed Maturity 2026 0.46, LU1022658667 Franklin Euro Short Duration 0.42, LU0011254512 and LU0568620560 (money market) 0.33.
- **False positives of the text search:** the KID of three Franklin Alternative Strategies classes matches "private ..." but they have daily dealing. Read the sentence; never trust the keyword alone.

**Stored attributes that look useful but are not reliable yet:**
- `fund_master.Liquidity_Profile` (dealing frequency): Daily 2,381, Weekly 4, NULL 557. `derive_liquidity_profile` defaults to Daily from the name; the KID reader (`KIID_DEALING_FREQUENCY_ENABLED`, ON, FND-0462) is the better source: check which of the two produced each value.
  The Schroder cat bond is stored as Daily; the ELTIF and the private-markets fund are NULL.
- `fund_master.Vehicle_Structure`: both private-markets families are stored as `Open-End UCITS`. Their KIDs say ELTIF / FILPE.
- `gold.rotation_costs.redemption_days` is per `Fund_Nature`, not per fund.

**Overlap with the January model:** `P3_CLASS_ACCESS_ENABLED` (today OFF, planned ON for January) already makes LU0951570927, LU2232093869 and LU3085135641 ineligible, because their minimums at DB are 1,000,000 USD,
20,000 EUR and 500,000 EUR. It is not a substitute for a liquidity rule: it judges the entry ticket, not the exit, and LU3085135567 (same fund as LC500) passes it and stays out only by its return.

## 5. Questions the report must answer, with numbers
1. **Which specific funds** each candidate definition would affect (full list in a CSV: ISIN, name, nature, flag, dealing frequency, notice, vehicle evidence with the KID sentence, eligible, buyable at DB, held).
2. **How many are genuinely illiquid vehicles** (ELTIFs, cat bonds, private markets, other with notice or lock-up). Separate three kinds of illiquidity: the fund's dealing terms (frequency, notice, lock-up, gates), the underlying
   assets, and the pricing frequency. Cat bonds and ELTIFs differ on these.
3. **How many are money-market or short-term fixed-income funds** with a naturally stable NAV that a flag-only rule would exclude wrongly, at each threshold.
4. **Impact on the eligible universe:** ISINs and fund families, per sub-portfolio and nature, with class access OFF and ON.
5. **Potential impact on rankings and selection:** Top 10 / 25 / 50 and the 30-fund portfolio per option, naming every fund that leaves or enters and what happens to IE00B3Q8M574.
6. **Pros, cons and risks of each alternative:** exclusion, score penalty, weight cap, monitoring-only, and any other worth considering (a limit on the total illiquid share; exclusion from Defensiva only; a stricter entry test).
   Include the false-positive and false-negative cost of each, what evidence it needs, its behaviour when the evidence is missing (unknown is not liquid, and it is not illiquid either), and its upkeep (D-0: flag any manual load).

Design facts to weigh:
- A **score penalty** goes against a ruling: the structural multipliers were made neutral (FND-0193 SIMPLIFY) and are not re-enabled without new out-of-sample evidence.
- A **weight cap** is coarse: weights are equal, 10 % of the sub-portfolio per fund, with a 3 % floor. A held Defensiva fund is 5.5 % of the master portfolio.
- A rule added between January and June 2027 breaks the homogeneous R6 window (FND-0438 log 3789). State the consequence of each possible date; the date is the owner's decision.
- Promotion is frozen until 2027-06-30, so nothing here changes PRODUCTION before then.
- Mandate: capital preservation against IPC+M3, maximum drawdown 15 %, 3-5 year horizon. Argue from it: what a notice period or a gate means for an investor who may have to leave in a crisis, whether smoothed pricing hides risk from the
  drawdown and volatility filters, and whether a fund that cannot be judged with the daily gates belongs in Defensiva.

## 6. How to measure the portfolio impact without writing
`out/audit/fnd0438_p3_validation_20261213/arm.py` replays the live scorer and the builder read-only (about 40 s): copy it to the scratchpad, then
`python -X utf8 arm.py C:/desarrollo/fondos full 0 <scratchpad>/BASE.pkl`. For each option, change the metrics frame or the candidates in memory between scoring and `build(..., dry_run=True, candidates=...)`.
Baseline to reproduce first: 1,410 eligible rows, 947 ISINs, 30 funds. An option that changes a fund's eligibility must be applied BEFORE the family de-duplication, or a sibling class will not take its place.

## 7. Deliverable
`out/audit/fnd0495_liquidity_design/REPORT.md` and its CSV tables, plus a short answer in the chat:
1. the recommendation and the decisions the owner must take, first;
2. the table of options with pros, cons, risks and affected funds;
3. the answers to the six questions;
4. the data defects found (candidates: `Vehicle_Structure` of ELTIFs, `Liquidity_Profile` defaults, the nature of IE00B3Q8M574) with their effect, not fixed;
5. what could not be determined, and why.

State what is measured, what is read from a KID and what is judgement. Then stop and wait for the owner.
