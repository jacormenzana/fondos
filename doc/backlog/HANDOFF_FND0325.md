# Handoff: FND-0325, EUR classes stored `Hedged` that carry non-EUR exposure, state of 2026-12-05

Rewrite this page in place, never amend it. One package: fix the classification root cause, measure it, stop.

## 0. What the next session does
| # | Work | Done when |
|---|---|---|
| 1 | Find why the 15 EXPOSED classes are stored `Hedged` (read code and KIID text; no edit), and what the DB factsheet can add (section 1: asset currency yes, hedge to be discovered) | root cause and evidence sources stated, shown to the owner with a plan |
| 2 | Fix it in the P1 classifier (P#7, R-2), with tests | old-vs-new replay over the whole universe: the 15 move, nothing else moves without a reason |
| 3 | Stop and report. The FORCE_REFRESH / P1 pass on the live store is the owner's order | |

Ticket: **FND-0325**, IN_PROGRESS, priority HIGH (owner 12-04). Exit metric: of the 15 EXPOSED, how many the new rule stops counting as hedged, and how many
of the 338 NOT EXPOSED it moves (target 0 without a stated reason).

## 1. Verified facts (do not re-derive)
- Audit: `scripts/audit/nav/fx_hedge_audit.py` (read-only, `cdbcce1`), evidence `out/audit/fnd0325_hedge/` (60 months) and `m120/` (120 months), record
  `doc/audit/AUDIT_B4_FX_SURVIVORSHIP.md` finding 1, ticket log 3439. 469 in-universe EUR classes stored `Hedged`: 15 EXPOSED, 338 NOT EXPOSED, 107 UNCERTAIN
  (85 equity), 9 NOT TESTABLE.
- The 15: `LU1670710075`, `LU1670710158`, `LU1670710232`, `LU1670710315`, `LU1797813448` (M&G Global Dividend), `LU1670627253` (M&G North American Dividend),
  `LU1670715207` (M&G Global Sustain Paris Aligned), `LU0817815839`, `LU0817816308` (Capital Group GHIO Z / ZD EUR), `LU0277197678` (BGF World Bond E2),
  `LU1005243255` (BGF Fixed Income Global Opp A2), `LU1811365615` (BGF Dynamic High Income D), `IE00BK26DX94` (Janus Henderson Balanced A),
  `LU0232560531` (AB Global High Yield A2), `LU0115143918` (Invesco Env Climate Opp Bond E).
- All 15 stored: `hedging_policy` Hedged, `fund_currency` EUR, `kid_currency` EUR, `asset_currency` NULL; no hedge marker in the name.
  **Hypothesis (unverified):** the label comes from the KIID-text fallback (`classify_utils.detect_currency_hedged_from_kiid`, patterns H01-H10 / U01-U08,
  called from `fund_characterizer.detect_currency_hedged`), matching generic or permissive language ("the fund may hedge", "hedged share classes are
  available") rather than a statement that THIS class is hedged.
- Consequence: `shared/fx_exposure.fund_exposure_currency` returns None for a EUR class stored Hedged, so the 30 % non-EUR budget (hard promotion gate,
  construction constraint, report cover) does not count them. `asset_currency` NULL also keeps them out if the label were Unhedged: check both.
- Held: none in PRODUCTION (`cartera_shock_energetico_202611_b20261115113822`) or the newest DRAFT (`..._202612_b20261204142615`); `LU1797813448` and
  `LU1005243255` sit in two unpromoted DRAFTs of 2026-10-18.
- Returns cannot tell a hedged EUR class from a USD class (same raw series); the audit's sibling test and the exposure signature are the evidence.
- **DB factsheet (FND-0476, `silver.fund_factsheet_breakdown`, section `currency`; owner question 12-05; not used by the audit):** 447 of the 469 have a
  currency breakdown, 14 of the 15 (55-100 % USD; `LU1005243255` has none). It is the **portfolio's mix before the class hedge**: the 310 classes whose
  name says hedged show a median EUR weight of 3.9 % (93 % under half EUR), the 137 with no marker in the name 11.1 %. So it is evidence for
  `Asset_Currency` (NULL on all 15 today, the second half of the defect), **not** for `Hedging_Policy`. Only factsheet fields audited against the KID
  exist today (`harvest/fmdb_fields.py`, `kid_pairs`): the factsheet never writes `fund_master`, so using it for `Asset_Currency` is a design decision
  (P1 rule plus the owner's agreement), not a quick fix. Still to discover: whether the factsheet's class table or header carries the full (not truncated)
  class name with its hedge marker (`fmdb_parser._NAME_TAIL` already knows `HDG` / `HEDGED`), which would be independent evidence for the hedge.
- The 137 EUR classes stored `Hedged` with no hedge marker in the name are the population whose label rests on the KIID text (or a class code) alone:
  the replay must report how each of them moves.

## 2. Rules
- `python scripts/gov/repo/preflight_check.py` first; WSL keepalive before database work; leave `SKILL.md` alone; interpreter `C:\Users\jacor\.conda\envs\des\python.exe`.
- Read `proyecto1/AGENTS.md`, `doc/reglas/MODELO_SEMANTICO.md` (Hedging_Policy, Asset_Currency) and the `crossValidateFundAttribute` skill (its bug classes:
  hedge-target confusion, permissive / secondary language, negation). Generic text signals only (P#5): no ISIN or fund name in code.
- R-2: classifier, INTER rules, then FORCE_REFRESH of the affected funds (owner's order). R-6: bounded window around the keyword. R-8: AST after every edit.
- Measure before deciding: the old-vs-new replay (memory `reference_old_vs_new_replay_and_inmemory_audit_20261113`), read-only, whole universe.
- Tests on the 40-ISIN sample only for any pipeline run. No live write, switch flip, P1 pass or promotion without the owner's order.
- Every backlog write: `FONDOS_ACTOR=agent:claude-opus-5-5`. Commit trailer `Refs: FND-0325` in the last paragraph with Co-Authored-By. A collision pair from the
  commit gate: decide it yourself (`agent_adjudicate_overlap`).
- One full receipt at the end (`delivery_attest.py --scope full`, background, about 20 min); a failure: check whether it predates the change first.
- Scheduled tasks run the working tree (09:00 draft, 20:00 refresh): no half-edited file at those times.

## 3. Starter prompt
```
Read doc/backlog/HANDOFF_FND0325.md. Run the preflight first, leave SKILL.md alone, start the WSL keepalive before database work.
This session: FND-0325 only. Read its description and logs and check its links (backlog_links.py --for FND-0325) before planning.
Step 1 is read-only: find why the 15 EXPOSED classes are stored Hedged, with evidence from the code and their KIID text, and what the DB factsheet adds (asset currency; whether it carries the hedge); show me the root cause and the plan before editing.
Fix in the P1 classifier only, generic signals, with tests and an old-vs-new replay over the whole universe. No live write, FORCE_REFRESH, P1 pass, switch flip or promotion without my order.
One full receipt at the end; if it fails, check whether the failure predates the change before fixing anything.
Stop after that and report. Replies in English, ultra-short, decision first.
```
