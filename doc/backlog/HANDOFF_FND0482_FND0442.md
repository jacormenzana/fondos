# Handoff: FND-0482 (factsheet evidence framework, Phase 1), then FND-0442 (Geography pilot, Phase 2)

One page, rewritten in place. Written 2026-12-06 after Phase 0 of the FND-0442 package closed. It replaces `HANDOFF_FND0481_FND0442.md` (its decision was taken: B, unblock; FND-0481 delivered). Paste the block below as the session's first message.

```
Continue the FND-0442 package (plan rev. 5, approved 2026-12-06), Phase 1: build the generic DB-factsheet evidence framework (FND-0482) and port the Credit_Quality tier onto it.

READ FIRST (in order)
- doc/reglas/NORMAS_FUENTES_EVIDENCIA.md   the framework's contract (2026-12-06): evidence states, M1 / M2, divergence at INFO, EXC-*;
                                           the attribute config IS shared/source_policy.py (secondary_may_act, active_exceptions);
                                           tests/test_source_policy.py fails on any undeclared non-KIID read
- doc/decisiones/PREREG_FND-0442.md        the frozen specification (never edited for results)
- doc/audit/GEO_KIID_GLOBAL_FND-0442.md    the decision record: Phase 0 results and the design inputs
- the approved plan, sections 4 (Phase 1) and 7 (verification): C:\Users\jacor\.claude\plans\create-plan-binary-hummingbird-of-47a45151-f4ad-402d-b715-d21bb22a91c3.md
- FND-0482 description and logs; FND-0442 logs (3554 = Phase 0)

STATE (verified 2026-12-06; re-verify: preflight first, another session may have moved things)
- Phase 0 DONE: Q0 parser check PASS (261/261 rows, a561302), so branch 2b is open; vocabulary, consumer re-test and baseline (54.4 %) in df05317.
- FND-0482 OPEN (MEDIUM), close condition tests_pass; FND-0442 IN_PROGRESS, DEPENDS_ON FND-0482 (CONFIRMED).
- FND-0481 READY_FOR_DEPLOY, gates clean at 2026-12-06; the owner closes it (line below). Its macro refit runs at the next P2 run; then check the median energy_sensitivity_pct / beta_oil = 25 on token 20261116.20261206.

PHASE 1 (1 to 1.5 sessions; Refs: FND-0482 only, never FND-0402 / FND-0442; Closes: FND-0482 on the last commit)
1. shared/factsheet_evidence/, pure modules (R-7): measures, tier, calibrate, ground_truth, replay, divergence (plan section 4).
   - tier: structural -> retention -> threshold WITH hysteresis and min_consecutive_editions (int; Credit = 1, Geography = 2),
     read statelessly from the last N valid editions of silver.fund_factsheet_breakdown; N = 2 with one edition = shadow, writes nothing.
   - measures: weights <= 0 ignored; shares on the TOTAL printed weight; an edition with a row above 100 or a total out of tolerance is unusable.
   - ground_truth: generalise scripts/audit/p1/geo_ground_truth.py (sealed draw, ordered reserve, n_changed floor printed alone before opening).
2. Port the Credit_Quality tier: classify_utils.resolve_credit_quality_factsheet (:7907), shared/credit_breakdown.py, pipeline._credit_factsheet_context (:342).
   Proof: proyecto1/tests/test_credit_quality_factsheet_fnd0402.py green + an identity replay, 0 diffs OFF and ON. More than small adapters needed = stop and report.
3. Tests for N = 1 and N = 2 (one edition = shadow, two agreeing = write, two disagreeing = no write), no new state.
4. Between commits: AST, targeted tests, policy scanners (shared.delivery_receipt.POLICY_TESTS). ONE full receipt at the end of the phase, in the background.

THEN PHASE 2 (FND-0442; Refs: FND-0442): backlog_links --for FND-0442 clean first; country map in classify_utils (R-1) with the ISO numeric codes,
Namibia = unmapped (DB's NA), a domicile guard (IE/LU >= 50 % of the total: 94 editions); samples, labels and gates as PREREG sections 4-7.

STANDING ORDERS
- FONDOS_ACTOR=agent:claude-opus-5-5 on every backlog write; the single door (shared.backlog_client) only.
- No switch flip, live write to fund data, DDL, close_release, .bat cycle or deploy watcher by the agent.
- Never edit, stage or test over another session's files (.claude/settings.local.json, SKILL.md were dirty on 2026-12-06).
- Never cite FND-0225 / FND-0224. Refs: starts OPEN and reopens CLOSED: cite only the ticket being worked.
- Time box: 4 sessions for the package (1 spent). Overrun: stop and report. Cost log in the decision record.
- English, ultra-short, decision first.

OWNER LINE (FND-0481; re-check gates right before giving it: bc.gate_blockers('FND-0481','CLOSED',True) == [])
  set FONDOS_ACTOR=human:jacor
  C:\Users\jacor\.conda\envs\des\python.exe scripts\gov\backlog\close_release.py --release R2026.12-P2-ENERGY-SHOCK --tickets FND-0481 --log "ENERGY_SCENARIO_SHOCK 25.0 in oil_yoy units (ddc011d, receipt PASS 55629c06dc6d); macro refit at the next P2 run"
  then the same line with --apply
```
