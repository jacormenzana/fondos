# Handoff: FND-0325, Hedging_Policy and the currency exposure of EUR classes, state of 2026-12-05 afternoon

Rewrite this page in place, never amend it. One package: fix the root cause, measure it, stop.

## 0. Decision needed (owner)
| # | Decision | What happens |
|---|---|---|
| 1 | Flip `HEDGING_RETRACTION_ENABLED` (`shared/config.py`, ships False) | The next P1 pass retracts the stored `Hedged` with no signal (BL-66). Either order a list-limited run of the 56 ISINs (`out/audit/fnd0325_hedge/replay/moves.csv`) or flip before the 25th and the monthly cycle applies it |
| 2 | Accept the 7 residual retractions without a document signal (section 1) or ask for a stricter rule | Today they move Hedged -> NULL / Unhedged; KPI effect 0 (EUR, asset currency NULL), 2 M&G Optimal Income J move to the MCY line |
| 3 | Next package: `Asset_Currency` from the DB factsheet currency breakdown | The lever on the 54.5 % of PRODUCTION whose exposure is unknown |

Live acceptance after the run: snapshot of the listed rows before, column diff after, stored == replay, cycle report `hedging_unsupported` = 0. If listed funds were
not rewritten, the remedy is the owner's FORCE_REFRESH (KIID status) for those ISINs only (`run_block.py` has no `--force-refresh` flag).

## 1. Delivered (commit `05451c1`, `Refs: FND-0325`; receipt: see section 3)
- **Root cause.** COALESCE never writes NULL, so the `Hedged` labels left by patterns later fixed for precision (FIX-HEDGCCY-1, FIX-HEDGE-5) stayed: R-2 step 3
  never ran. Two live defects added more: the name rule read `H INC` in `CGR GLOB H INC OP Z` as hedged (H = High), and the Spanish pattern
  "cobertura de la clase de acciones" fired on the Janus cash-position sentence. The FND-0244 drift check only looked toward Hedged. The budget
  (`shared/fx_exposure`) reads a NULL asset currency as no exposure.
- **P1 fix, behind the switch** (OFF = old behaviour, checked fund by fund by the replay): pattern fixes (`H ACC|INC|DIST` only as the class tail, `HEDGE`
  marker, cash-sentence guard); pure `kiid_parser.hedging_retraction` / `decide_hedging_retraction`: retract only when the text, the name, the characterizer,
  a truncated hedged-class code in the name (`EUH`, `EH`, `AEH`, `CH`, `... HE`, `C2 H`: keep-only) and the factsheet own-row marker (`(EURHDG)` and variants)
  all say nothing; fail-safe keeps it (WRONG_DOC, KIID < 2,000 chars, factsheet error / empty text / ambiguous rows). Pipeline BL-66, then the rules as for a
  new fund (BL-45, natural-currency default, now `classify_utils.natural_currency_hedging_default`); writer `'ow'` only on a retraction.
- **Drift both ways:** `p1p2_cycle_report.py` `hedging_unsupported` (same pure decision, whatever the switch).
- **Visibility (owner decision 12-05):** `fx_exposure` reports `unknown` (EUR, not Hedged, asset currency NULL) apart in the build / promotion log and the
  report cover; the gate rule is unchanged.
- **Replay** (`scripts/audit/p1/hedging_policy_replay.py`, read-only, 2,942 active funds): switch-OFF equivalence PASS, fixpoint PASS; 56 moves: 53 retractions
  (32 -> Unhedged by the natural default, 21 -> NULL) and 3 name-marker additions (2 Unhedged -> Hedged, 1 NULL -> Hedged; EUR, asset currency NULL, none held).
  All 15 EXPOSED retracted. Retracted against the NAV audit: 15 EXPOSED, 12 UNCERTAIN, 1 NOT TESTABLE, 11 USD classes (no KPI effect: a USD class always
  counts as USD), 14 NOT EXPOSED: 7 with EUR assets (Nordea European HY x3, Invesco Pan European High Income x4: no exposure either way) and **7 with no
  signal in any document** (`IE00BYV1RN13`, `IE00BZ090894`, `LU1112750929`, `LU1191877965`, `LU2034656020`, `LU1823601049`, `LU1992162443`). Rows stored
  Unhedged (44) or NULL (55) with a characterizer-only signal: 0 changed. Held: `IE00B7KXQ091` (Janus USD class, PRODUCTION and newest DRAFT): Hedged -> NULL,
  KPI unchanged. PRODUCTION 30.0 % non-EUR (USD 24.5 %, GBP 5.5 %), unknown 54.5 %; newest DRAFT 30.0 %, unknown 55.5 %: unchanged by the fix.

## 2. Next (not started)
- `Asset_Currency` from `silver.fund_factsheet_breakdown` (section `currency`: the portfolio mix before the class hedge; 447 of the 469 EUR Hedged classes have
  one). The factsheet never writes `fund_master` today: a P1 rule plus the owner's agreement.
- The factsheet own-row marker as a source that CREATES a Hedged value (today it only keeps one).
- The 44 Unhedged + 55 NULL rows with a characterizer-only hedge signal.
- A generic census: every COALESCE text attribute whose patterns were fixed for precision keeps its stale values the same way (one ticket if it outlives the package).

## 3. Rules and state
- Receipt of `05451c1`: FAIL, one test caused by it (a missing canned row set for the new query), fixed in the next commit; that commit's receipt is in the FND-0325 log.
- Preflight first; WSL keepalive before database work; leave `SKILL.md` alone; interpreter `C:\Users\jacor\.conda\envs\des\python.exe`.
- No live write, switch flip, P1 pass, FORCE_REFRESH or promotion without the owner's order. Backlog writes: `FONDOS_ACTOR=agent:claude-opus-5-5`.
- Collision pairs of `05451c1` decided (adjudications 91-93, NONE: FND-0239, FND-0384, FND-0438).
