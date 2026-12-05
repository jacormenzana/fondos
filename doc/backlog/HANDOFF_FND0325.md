# Handoff: FND-0325, next package = `Asset_Currency` from the DB factsheet, state of 2026-12-05 afternoon

Rewrite this page in place, never amend it. Owner order 2026-12-05: open this package at once in the next session.

## 0. What the next session does
| # | Work | Done when |
|---|---|---|
| 1 | Read-only: how `Asset_Currency` is derived today (P1 classifier) and why it is NULL on most EUR classes; what `silver.fund_factsheet_breakdown` (section `currency`) gives per class; rule options with measured coverage and precision | evidence + plan shown to the owner before any edit |
| 2 | Fix in P1 (a rule that reads the factsheet breakdown; generic signals; behind a switch shipped OFF), tests, old-vs-new replay over the whole universe | replay: how many EUR classes get an asset currency, the exposure KPI of PRODUCTION and the newest DRAFT before / after |
| 3 | Stop and report. Switch flip and live run are the owner's order | |

Exit metric: the `unknown` share of PRODUCTION (today 54.5 %: EUR classes not Hedged with `Asset_Currency` NULL) and of the newest DRAFT (55.5 %), and the counted
non-EUR exposure after the rule (today 30.0 %, at the 30 % budget: it will likely RISE, which is the point; report it before anything else).

## 1. Verified facts (do not re-derive)
- `Hedging_Policy` part DONE and live (`deployments/20261205_FND-0325_hedging_retraction_live_record.md`): `HEDGING_RETRACTION_ENABLED` ON (`404aad0`), 56 rows
  rewritten exactly as replayed, 0 stored Hedged without a signal. The 7 retractions without a document signal were accepted by the owner.
- `shared/fx_exposure`: a EUR class counts as exposed only if not Hedged AND `Asset_Currency` is a non-EUR currency; `MCY` is shown apart; `unknown` (EUR, not
  Hedged, `Asset_Currency` NULL) is shown apart since `05451c1` (build / promotion log, report cover), never counted. The 30 % budget is a hard promotion gate
  and a construction constraint (`FX_EXPOSURE_CONSTRAINT_ENABLED`): an `Asset_Currency` rule changes WHICH funds the builder may select.
- DB factsheet (FND-0476): `silver.fund_factsheet_breakdown`, section `currency`, the portfolio's currency mix BEFORE the class hedge. On 12-05: 447 of the 469 EUR
  classes then stored Hedged have one; the 310 whose name says hedged show a median EUR weight of 3.9 %. The factsheet never writes `fund_master` today
  (`harvest/fmdb_fields.py`, `kid_pairs` audit pairs only): using it is a P1 design decision; the owner ordered it (12-05).
- Questions for step 1: threshold for a single currency vs `MCY` (P#10 sentinel); EUR-dominated mixes -> `EUR`; freshness of the breakdown (`as_of`); classes
  with no factsheet; how the rule meets the KIID-derived `Asset_Currency` (cross-validation, `crossValidateFundAttribute` skill); the effect on the builder.

## 2. Rules
- Preflight first; WSL keepalive before database work; leave `SKILL.md` alone; interpreter `C:\Users\jacor\.conda\envs\des\python.exe`.
- Read `proyecto1/AGENTS.md`, `doc/reglas/MODELO_SEMANTICO.md` (Asset_Currency, sentinels §9), the `crossValidateFundAttribute` skill. P#5 generic signals, P#10 `MCY`
  sentinel vs NULL, P#1 COALESCE (a precision fix leaves stale values: plan the retraction path from the start, FND-0325 lesson).
- Measure before deciding: read-only replay over the whole universe; no live write, switch flip, P1 pass or promotion without the owner's order.
- Backlog writes: `FONDOS_ACTOR=agent:claude-opus-5-5`; commit trailer `Refs: FND-0325` in the last paragraph with Co-Authored-By; collision pairs: decide them
  yourself (`agent_adjudicate_overlap`). One full receipt at the end (background); a failure: check whether it predates the change first.
- A working-tree run of the whole suite fails one test because of the git-ignored local file `scripts/audit/stat/run_statistical_audit_20261129.py`: not a defect.

## 3. Starter prompt
```
Read doc/backlog/HANDOFF_FND0325.md. Run the preflight first, leave SKILL.md alone, start the WSL keepalive before database work.
This session: FND-0325, package Asset_Currency from the DB factsheet. Read the ticket's description and logs and check its links before planning.
Step 1 is read-only: how Asset_Currency is derived today and why it is NULL on most EUR classes, what the factsheet currency breakdown gives, rule options with measured coverage and precision, and the effect on the exposure KPI of PRODUCTION and the newest DRAFT; show me the plan before editing.
Fix in P1 behind a switch shipped OFF, generic signals, tests, old-vs-new replay over the whole universe. No live write, switch flip, P1 pass or promotion without my order.
One full receipt at the end; if it fails, check whether the failure predates the change. Stop and report. Replies in English, ultra-short, decision first.
```
