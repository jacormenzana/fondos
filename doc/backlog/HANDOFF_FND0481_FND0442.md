# Handoff: FND-0481 (energy_sensitivity_pct 100x) and FND-0442 (Geography leftovers), after the FND-0479 verdict

> **OBSOLETE (2026-12-06):** decision B taken, FND-0481 delivered, FND-0442 Phase 0 done. Continue from `HANDOFF_FND0482_FND0442.md`.

One page, rewritten in place. Written 2026-12-06, after FND-0479 closed REJECTED, for a fresh session. It replaces `HANDOFF_FND0479.md`, which is obsolete. Paste the block below as the session's first message.

```
Continue with two LOW tickets left over from the macro line: FND-0442 (owner decision first) and FND-0481 (a small P2 fix).

DECISION NEEDED FROM THE OWNER (ask it first, in one question)
- FND-0442 is BLOCKED on FND-0438 for a reason log 3491 disproved. Choose:
  A. keep it BLOCKED until FND-0438 closes, then do the data-quality slices;
  B. unblock it now (the owner retracts the DEPENDS_ON link to FND-0438), then do part (3) first;
  C. (agent's recommendation) DEFER it with a review date (for example 2027-03-31). It is LOW and has no decision channel, and
     the working method says such items are deferred, not carried. Record the P#10 question in the deferral.

STATE (verified 2026-12-06 ~12:00; re-verify: preflight first, another session may have moved things)
- FND-0479 CLOSED REJECTED 2026-12-06 (owner force, log 3540). Verdict: doc/decisiones/RESULT_FND-0479_TRANSMISSION.md (fe65764).
  Every MACRO_LEGS_* switch stays OFF PERMANENTLY. The regime allocation (REGIME_WEIGHTS) is the only macro channel in production.
  Consequence: nothing in proyecto3/src reads beta_oil, energy_sensitivity_pct or Geography for selection. Both tickets are data
  quality only.
- Preflight: VERDICT CAUTION only because of another session's files (.claude/settings.local.json, SKILL.md: never touch them).
  Stored P2 metrics are mostly on 20261116.20261019 while the code is CALC_VERSION 20261116 (family token); check whether a
  recompute is pending before planning one.
- FND-0438 IN_PROGRESS (P3-7 cost study). FND-0402 BLOCKED (credit package). FND-0480 OPEN, not ours.

FND-0481 (OPEN, LOW, BUG): energy_sensitivity_pct understated 100x
- Root cause, verified 2026-12-06:
  - oil_yoy is in PERCENT units (proyecto2/src/calculations/macro_sensitivity.py:177, pct_change(12) * 100);
  - ENERGY_SCENARIO_SHOCK = 0.25 (shared/config.py, the FND-0234 block near line 1077) applies +25 % as 0.25.
  HY is consistent: spread_hy is a level in percent, and HY_SPREAD_SCENARIO_SHOCK = 3.0 is +300 bp.
- Fix: ENERGY_SCENARIO_SHOCK = 25.0, one constant. It feeds both the producer (macro_sensitivity.py:543) and the audit bound
  (shared/statistical_audit/catalog_metric_bounds.py:42).
- Check: the bound becomes +-5 x 25 = +-125, against +-15 for HY. Decide whether that is still a meaningful plausibility limit
  (the bound comes from MACRO_BETA_PLAUSIBLE_MAX).
- Consumers: the P2 export (proyecto2/src/analysis/export_metrics.py:863, 921), the audit catalog (catalog_metrics.py:74) and the
  cohort-check exclusions in the P2 audit skills. There is no P3 consumer.
- Tests to update:
  - proyecto2/tests/calculations/test_macro_sensitivity.py (~74-93);
  - proyecto1/tests/test_statistical_audit_metric_bounds.py (55-91: the bound is derived, so review the fixed sample value -0.09);
  - proyecto2/tests/analysis/test_export_metrics.py:439 (fixture value only).
- Stored rows: the metric is in the OLS cadence set (OLS_NON_BETA_METRICS, proyecto2/src/writers/metrics_writer.py:334). Decide
  the cheapest route that rewrites the rows: the next OLS refresh, or a CALC_VERSION bump (a full recompute of every ISIN, heavy;
  the owner launches it). Read proyecto2/AGENTS.md ("P2 recompute") first. Never patch values by SQL (P#2, P#7).
- Close condition (log 3524): tests_pass on the delivering change. After the recompute, the ratio
  energy_sensitivity_pct / beta_oil must be 25. Check it with aggregates only (NORMAS_SQL_TOKENS).
- Steps:
  1. scripts/gov/backlog/backlog_links.py --for FND-0481.
  2. add_close_condition, then transition to IN_PROGRESS.
  3. Fix, AST check, targeted tests, policy scanners (shared.delivery_receipt.POLICY_TESTS).
  4. One commit with "Closes: FND-0481" in the last paragraph, next to Co-Authored-By.
  5. One full receipt, because shared/ changed.

FND-0442 (BLOCKED, LOW, REQ): Geography leftovers of FND-0441
- Blocker: DEPENDS_ON FND-0438, confirmed 2026-11-27, because "the fix changes attributes that P3 reads". Log 3491 (2026-12-05)
  disproved that by tracing every code path:
  - P3 reads Geography only for display (monthly_report) and diagnostics (pit_p35a_prep, pit_p37_snapshot, pit_macro/pit_run);
  - fund_scorer and the FX budget (shared/fx_exposure.py) do not read it;
  - in P2 it only changes which regional factors the VIF keeps (MACRO_GEO_FORCE_KEEP), that is, stored betas that no selection
    rule reads.
  FND-0479 REJECTED also closed the last route by which Geography could reach selection: line L2, moved there by log 3500.
- Remaining scope, data quality and lineage only (logs 3490, 3493):
  (1) default Global values;
  (2) older regions that nothing reproduces;
  (3) false Global written by the KIID extractor.
  The P#10 question is also open: should a no-evidence Global be stored as NULL ("not discovered") instead of the sentinel?
- Owner rulings on record (log 3490), which still apply if the work resumes:
  - the factsheet breakdown is only the LOWEST tier, where P1 has no signal;
  - a stale breakdown never reverts to Global;
  - prospectus downloads are authorised for sealed samples.
  The factsheet-tier build was stopped at the step-0 gate (log 3491), and nothing was built.
- If A or B: evidence in doc/audit/GEO_GROUND_TRUTH_FND-0441.md. Use the crossValidateFundAttribute skill and follow the R-2 path
  (classifier, INTER rules, FORCE_REFRESH). Run tests on the 40-ISIN sample only. Read proyecto1/AGENTS.md first.
- If C: transition to DEFERRED with revisit_by, with FONDOS_ACTOR=agent:claude-opus-5-5. The link retraction in B is the owner's
  event.

STANDING ORDERS
- Never cite FND-0225 or FND-0224 in Refs:/Closes: or links (plain text only). No switch flip without an owner order. No live
  writes to fund data. "Refs:" starts an OPEN ticket and reopens a CLOSED one: cite only the ticket being worked.
- Backlog writes only through shared.backlog_client, with FONDOS_ACTOR=agent:claude-opus-5-5 set explicitly (import shared.config
  first: it loads .env). Read a ticket's description AND logs before planning work on it.
- The agent never runs close_release, a .bat cycle or the deploy watcher. A P2 recompute is launched by the owner: give the cmd line.
- Never edit, stage or test over another session's files. Python: C:\Users\jacor\.conda\envs\des\python.exe.
- Reports: English, ultra-short; lead with the decision needed, what runs and the ETA.
```
