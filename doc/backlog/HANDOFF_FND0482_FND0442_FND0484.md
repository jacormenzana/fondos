# Handoff: FND-0482 + FND-0442 (factsheet evidence framework, Geography pilot) and FND-0484 (selection cross-checks), in one session

One page, rewritten in place. Written 2026-12-06 evening. It merges `HANDOFF_FND0482_FND0442.md` (f7bd2ff, now obsolete) with the source-norm session
(cb411bd, f6b2b5f). Owner order 2026-12-06: progress both jobs in the same session. This replaces the "FND-0484 after FND-0442 closes" sequencing of
decision (b). FND-0482's 4-session time box and exit metric stay intact; FND-0484 is counted apart. Paste the block below as the session's first message.

```
Continue two jobs in one session, on one shared contract (doc/reglas/NORMAS_FUENTES_EVIDENCIA.md + shared/source_policy.py):
  JOB A = FND-0482 Phase 1 (generic DB-factsheet evidence framework shared/factsheet_evidence/ + Credit_Quality port, 0 diffs), then FND-0442 Phase 2
          (Geography M2 pilot). Plan rev. 5, approved 2026-12-06.
  JOB B = FND-0484: the M1 cross-checks (divergence at INFO, never a write) of the selection attributes against the DB factsheet, built ON job A's
          framework modules. Owner's order: FX trio (Fund_Currency, Hedging_Policy, Asset_Currency) -> Credit_Quality -> Fund_Nature -> SRRI, costs, fees.
          Every row INFO; materiality thresholds calibrated empirically BEFORE emission is activated; NORM-021 migrates to per-fund INFO rows.
Job B depends on job A's measures / divergence / calibrate modules: build those first, then alternate slices (sequence below).

START
- Preflight: python scripts/gov/repo/preflight_check.py --mine <files>. Another session's files .claude/settings.local.json and SKILL.md: never edit, stage,
  test over or revert them. One writing session at a time in the shared tree: if another session committed since f7bd2ff, read its commits first.
- Verify both receipts (full 40-char sha): python scripts/gov/delivery/delivery_attest.py --verify <sha> for cb411bd and for f6b2b5f.
  The receipt of f6b2b5f was started 2026-12-06 ~15:00 in the background; if it is missing or FAIL, bisect by re-running the failing file only.
- Ask the owner ONE question at the start, no default recorded as the owner's decision: FND-0484's time box and exit metric. Proposal: 3 sessions; exit =
  every selection policy (12) has an M1 emitter built with a calibrated materiality (status dormant:<SW> or enforced), and NORM-021 replaced.

READ FIRST (in order)
1. doc/reglas/NORMAS_FUENTES_EVIDENCIA.md: the contract. Evidence states (EVIDENCED, DEFAULT, INDETERMINATE in memory only, NOT_DISCOVERED,
   UNREPRODUCED, SECONDARY_HELD, WRONG_DOC); M1 cross-validation (never writes, INFO) vs M2 secondary classification (only in allowed_states, never in
   EVIDENCED / WRONG_DOC); evaluation order of section 3.3; section 4 divergence (INFO only: a WARN raises Data_Quality_Flag, which
   fund_family_builder rule 2-bis-B uses to arbitrate a family's Fund_Nature -> P3); section 8 SELECTION RULE (every fund_master column P3 reads has a
   policy with an M1 enforced / planned, or a SELECTION_EXEMPT reason).
2. shared/source_policy.py: POLICIES (13; the 7 selection ones added in f6b2b5f: Fund_Currency, SRRI, Ongoing_Charge, One_Off_Fees,
   Investment_Focus, Sector_Focus, Class_Access_KID; M1 planned:FND-0484, M2 forbidden), SELECTION_EXEMPT (10), governed_columns(), DIVERGENCE_CODES,
   EXC-*. tests/test_source_policy.py (in POLICY_TESTS) fails on: an undeclared non-KIID read in proyecto1/ or shared/; a selection column with no policy
   or exemption; a stale exemption; a doc table that differs from the registry; a divergence level other than INFO.
3. doc/decisiones/PREREG_FND-0442.md (frozen) and doc/audit/GEO_KIID_GLOBAL_FND-0442.md (decision record, Phase 0 results).
4. The approved FND-0482 plan, sections 4 and 7: C:\Users\jacor\.claude\plans\create-plan-binary-hummingbird-of-47a45151-f4ad-402d-b715-d21bb22a91c3.md
5. Logs: FND-0482 3555-3573 (3561 scope absorption: the norm is the contract; 3573 impact note); FND-0484 3567-3574 (3572 = decision (a) delivered);
   FND-0442 3554 (Phase 0). Pair FND-0482 / FND-0484 adjudicated RELATED (id 96).

STATE (verified 2026-12-06 ~15:15; re-verify)
- FND-0482 IN_PROGRESS (close condition tests_pass). Norm delivered (cb411bd), its exit metric met (0 unclaimed non-KIID uses).
- FND-0442 IN_PROGRESS, DEPENDS_ON FND-0482. Phase 0 DONE: Q0 parser PASS 261/261 (a561302), branch 2b open; baseline 54.4 % (df05317).
- FND-0484 IN_PROGRESS (Refs of f6b2b5f started it; close condition tests_pass id 251). Decision (a) DONE: selection rule + registry + scanner.
  Selection reads 27 fund_master columns: 17 governed by 12 policies, 10 exempt. M1 of Credit_Quality, Hedging_Policy, Asset_Currency, Fund_Nature
  -> FND-0484; Geography's M1 stays on FND-0482.
- FND-0483 OPEN (source columns for Hedging_Policy, Asset_Currency, Fund_Nature; DDL = owner). Job B needs NO source column: M1 never writes.
- FND-0481 CLOSED; pending data check after the next P2 run: median energy_sensitivity_pct / beta_oil = 25 on token 20261116.20261206.
- Time box job A: 4 sessions, 2 spent. Overrun: stop and report.

SEQUENCE (alternate slices; each commit cites ONE ticket)
S1 (A, Refs: FND-0482) shared/factsheet_evidence/ core, pure (R-7), config read from shared/source_policy.py, never a per-attribute copy:
   - measures: edition validity; weights <= 0 ignored; shares on the TOTAL printed weight; a row above 100 or a total out of tolerance = unusable.
   - divergence (M1): emits <CODE> at INFO only, never Data_Quality_Flag; history = control.audit_finding_isin (structured index) + ingestion_log (values,
     sources, edition as_of), no DDL.
   - calibrate: read-only distribution of the primary-vs-factsheet difference per policy -> proposed materiality, written to the decision record.
S2 (B, Refs: FND-0484) FX trio on the framework: comparators only (pure), calibration measured READ-ONLY (aggregates, NORMAS_SQL_TOKENS.md):
   - Fund_Currency vs fund_factsheet_profile.currency (exact; today NORM-021 aggregate count in p1_factsheet_sync, fmdb_fields.kid_pairs);
   - Hedging_Policy vs the own-class hedge marker (factsheet_hedge_evidence; EXC-HDG-KEEP stays an M2 exception, untouched);
   - Asset_Currency vs the currency breakdown (EFFECTIVE vs UNDECIDED semantics: measure first, threshold after).
   The emitter ships behind a NEW kill switch, OFF (register it in NORMAS_IMPLEMENTACION.md section 8; the M1 status becomes dormant:<SW>_ENABLED).
   A new code (e.g. FCY_SRC_DIVERGENCE) enters the registry, section 4 of the norm and NORMAS_IMPLEMENTACION.md section 4.13 in the same commit
   (the parity test enforces it). Before any new DQ code: trace its consumers (Data_Quality_Flag, family builder, monthly report p1_quality.py).
S3 (A, Refs: FND-0482) port the Credit_Quality tier (dormant, CREDIT_QUALITY_FACTSHEET_ENABLED OFF): classify_utils.resolve_credit_quality_factsheet,
   shared/credit_breakdown.py, pipeline._credit_factsheet_context; keep EXC-CQ-PRUDENTIAL. Proof: proyecto1/tests/test_credit_quality_factsheet_fnd0402.py
   green + identity replay, 0 diffs OFF and ON. More than small adapters = stop and report. Tests: N = 1 / N = 2 (one edition = shadow, two agreeing =
   write, two disagreeing = no write); M2 never acts in EVIDENCED / WRONG_DOC. Last FND-0482 commit carries Closes: FND-0482.
S4 (B, Refs: FND-0484) Credit_Quality M1 = CQ_SRC_DIVERGENCE on the ported tier (materiality calibrated, switch OFF). Then Fund_Nature (vs asset
   breakdown; M2 stays forbidden) and SRRI / Ongoing_Charge / One_Off_Fees / Investment_Focus / Sector_Focus / Class_Access_KID as the time box allows.
S5 (A, Refs: FND-0442) Phase 2 only after backlog_links --for FND-0442 is clean (FND-0482 closed):
   - 2a KIID benchmark guard: a benchmark-only Global returns None = INDETERMINATE (in memory), so M2 may act there.
   - 2b Geography M2 = config: country map in classify_utils (R-1), ISO numeric codes (036, 040, 056, 060, 076, 032, 092, 024, 068, 044, 531), Namibia
     unmapped (DB's NA), domicile guard (IE + LU >= 50 % of the total: 94 editions). geography_source 'factsheet' (SECONDARY_HELD) needs the CHECK DDL:
     [CARGA MANUAL] one-off, the owner applies it. Samples, labels, gates: PREREG sections 4-7.
CONTROLS: between commits AST, the targeted tests, POLICY_TESTS. ONE full receipt (--scope full) on the LAST commit of the session, in the background,
waited for while writing the report. Activating any emitter (switch ON) = an owner order after the calibrated threshold is in the decision record.

STANDING ORDERS
- FONDOS_ACTOR=agent:claude-opus-5-5 on every backlog write; shared.backlog_client only (append_log(ap, username, comment); update_attributes refuses
  agents). Decide collision pairs yourself (agent_adjudicate_overlap); DEPENDS_ON is stored least -> greatest id, so check the direction first.
- No switch flip, live write to fund data, DDL, close_release, .bat cycle or deploy watcher by the agent. No full suite while a long job runs.
- Refs: starts OPEN and reopens CLOSED: cite only the ticket being worked; never FND-0225 / FND-0224 / FND-0402. Trailer in the LAST paragraph with
  Co-Authored-By. CRLF files (NORMAS_IMPLEMENTACION.md, tests/test_source_policy.py, proyecto1/AGENTS.md): byte-exact edits.
- Cost log (documents read, sessions, defects) in each decision record. Reports: English, ultra-short, decision first (what runs, ETA, owner action).
```
