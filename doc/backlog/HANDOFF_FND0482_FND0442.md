# Handoff: FND-0482 (factsheet evidence framework, Phase 1), then FND-0442 (Geography pilot, Phase 2)

> **OBSOLETE (2026-12-06 evening):** superseded by `HANDOFF_FND0482_FND0442_FND0484.md` (both jobs in one session, owner order).

One page, rewritten in place. Rewritten 2026-12-06 evening, after Phase 0 of the FND-0442 package and the source-evidence norm (cb411bd, f6b2b5f). It replaces `HANDOFF_FND0481_FND0442.md` (obsolete). Paste the block below as the session's first message.

```
Continue the FND-0482 / FND-0442 package (plan rev. 5, approved 2026-12-06). Phase 1: build the generic DB-factsheet evidence framework
shared/factsheet_evidence/ (FND-0482) on the contract of the source-evidence norm, and port the Credit_Quality tier onto it with zero diffs.

START
- Run the preflight first (python scripts/gov/repo/preflight_check.py --mine <files>). On 2026-12-06 it was CAUTION: 8 jobs running (likely the full
  receipt of cb411bd) and another session's files .claude/settings.local.json and SKILL.md: never edit, stage, test over or revert them.
- Verify the cb411bd receipt passed: python scripts/gov/delivery/delivery_attest.py --verify <full 40-char sha of cb411bd>.

READ FIRST (in order)
1. doc/reglas/NORMAS_FUENTES_EVIDENCIA.md: the framework's CONTRACT (owner requirement 2026-12-06). Evidence states (EVIDENCED, DEFAULT,
   INDETERMINATE in memory only, NOT_DISCOVERED, UNREPRODUCED, SECONDARY_HELD, WRONG_DOC); M1 cross-validation (never writes, divergence at INFO)
   vs M2 secondary classification (only in the policy's allowed_states, never in EVIDENCED / WRONG_DOC); evaluation order of section 3.3.
2. shared/source_policy.py: the attribute config the framework READS (POLICIES, SOURCE_VALUE_STATE, EXC-*). tests/test_source_policy.py (in
   POLICY_TESTS) fails on any undeclared non-KIID read: every new loader or code path must be claimed in its policy.
3. doc/decisiones/PREREG_FND-0442.md (frozen spec) and doc/audit/GEO_KIID_GLOBAL_FND-0442.md (decision record: Phase 0 results, design inputs).
4. The approved plan, sections 4 and 7: C:\Users\jacor\.claude\plans\create-plan-binary-hummingbird-of-47a45151-f4ad-402d-b715-d21bb22a91c3.md
5. FND-0482 logs 3555-3573 (3561 = scope absorption: the norm is the contract; 3570 = FND-0484 adjudicated RELATED); FND-0442 log 3554 (Phase 0).

STATE (verified 2026-12-06; re-verify)
- FND-0481 CLOSED. Pending data check after the next P2 run: median energy_sensitivity_pct / beta_oil = 25 on token 20261116.20261206.
- Phase 0 DONE: Q0 parser PASS 261/261 (a561302): branch 2b open. Vocabulary, consumer re-test, baseline 54.4 % (df05317).
- FND-0482 IN_PROGRESS (MEDIUM, close condition tests_pass). Norm delivered (cb411bd); its exit metric met (0 unclaimed non-KIID uses).
- FND-0442 IN_PROGRESS, DEPENDS_ON FND-0482 (CONFIRMED). FND-0484 (selection M1 emitters) starts only after FND-0442 closes (owner decision b);
  FND-0483 (source columns for Hedging_Policy, Asset_Currency, Fund_Nature) OPEN. Both share shared/source_policy.py: edit only the Geography /
  Credit entries and the framework hooks; one writing session at a time.
- Time box: 4 sessions for the package; 2 spent (Phase 0; the norm). Overrun: stop and report.

PHASE 1 (FND-0482; Refs: FND-0482 only, never FND-0402 / FND-0442 / FND-0484; Closes: FND-0482 on the last commit)
1. shared/factsheet_evidence/, pure modules (R-7), config from shared/source_policy.py, never a per-attribute copy:
   - measures: edition validity; weights <= 0 ignored; shares on the TOTAL printed weight; a row above 100 or a total out of tolerance = unusable.
   - tier (M2): the norm's order: validity -> min_consecutive_editions (Credit 1, Geography 2; read statelessly from the last N valid editions of
     silver.fund_factsheet_breakdown; N = 2 with one edition = shadow, writes nothing) -> freshness -> retention without silent revert ->
     threshold with hysteresis -> else the primary value. Acts only in the policy's allowed_states.
   - divergence (M1): emits <ATTR>_SRC_DIVERGENCE at INFO only (never Data_Quality_Flag); GEO_SRC_DIVERGENCE materiality is calibrated in FND-0482.
   - calibrate, ground_truth (generalise scripts/audit/p1/geo_ground_truth.py: sealed draw, ordered reserve, n_changed floor before opening),
     replay (COALESCE-faithful, one CSV per switch combination).
2. Port the Credit_Quality tier (dormant: CREDIT_QUALITY_FACTSHEET_ENABLED OFF): classify_utils.resolve_credit_quality_factsheet (:7907),
   shared/credit_breakdown.py, pipeline._credit_factsheet_context (:342); keep EXC-CQ-PRUDENTIAL. Proof: proyecto1/tests/
   test_credit_quality_factsheet_fnd0402.py green + identity replay, 0 diffs OFF and ON. More than small adapters = stop and report.
3. Tests: N = 1 and N = 2 (one edition = shadow, two agreeing = write, two disagreeing = no write); M2 never acts in EVIDENCED / WRONG_DOC.
4. Between commits: AST, targeted tests, POLICY_TESTS. ONE full receipt at the end of the phase, in the background.

THEN PHASE 2 (FND-0442; Refs: FND-0442): backlog_links --for FND-0442 clean first.
- 2a KIID benchmark guard: a benchmark-only Global returns None = INDETERMINATE (in memory), so M2 may act there.
- 2b Geography M2 = config: country map in classify_utils (R-1) with the ISO numeric codes (036, 040, 056, 060, 076, 032, 092, 024, 068, 044, 531),
  Namibia = unmapped (DB's NA), domicile guard (IE + LU >= 50 % of the total: 94 editions). The literal geography_source 'factsheet'
  (SECONDARY_HELD) needs the CHECK DDL: [CARGA MANUAL] one-off, the owner applies it. Samples, labels, gates: PREREG sections 4-7.

STANDING ORDERS
- FONDOS_ACTOR=agent:claude-opus-5-5 on every backlog write; shared.backlog_client only.
- No switch flip, live write to fund data, DDL, close_release, .bat cycle or deploy watcher by the agent. No full suite while a long job runs.
- Never cite FND-0225 / FND-0224. Refs: starts OPEN and reopens CLOSED: cite only the ticket being worked.
- Cost log (documents read, sessions, defects) in the decision record. English, ultra-short, decision first.
```
