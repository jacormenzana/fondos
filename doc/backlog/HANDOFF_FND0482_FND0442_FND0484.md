# Handoff: FND-0482 (factsheet evidence framework) + FND-0484 (selection cross-checks), then FND-0442 (Geography pilot)

One page, rewritten in place. Last rewritten 2026-12-06 (end of the session that delivered 59bbcc4, 903ef64, e751a58 and 3c8886b). The owner's directives of
2026-12-06 (FND-0484 log 3576) stand: interleaved sequence; FND-0484 has a 3-session time box and an exit metric of its own; every check ships OFF; one full
receipt at the end of the session; stop cleanly only at the Geography DDL or at a switch-activation sign-off. Paste the block below as the session's first message.

```
Continue FND-0482 (close it), then FND-0484 slices, then FND-0442 Phase 2. Contract: doc/reglas/NORMAS_FUENTES_EVIDENCIA.md + shared/source_policy.py.

START
- Preflight: python scripts/gov/repo/preflight_check.py --mine <files>. .claude/settings.local.json and SKILL.md belong to another session: never touch them.
- Verify the receipt of the last commit of the previous session (python scripts/gov/delivery/delivery_attest.py --verify <full sha>; it was started in the
  background at the end of that session). A FAIL: re-run only the failing file, fix, commit; never one receipt per commit.
- Read: doc/audit/SOURCE_M1_FND-0484.md (FND-0484 decision record), FND-0482 / FND-0484 logs from 3576 on, the ticket text of FND-0482 (its modules list).

STATE (verified 2026-12-06; re-verify)
- FND-0482 IN_PROGRESS, 3 of its 4 sessions spent. Built: shared/factsheet_evidence/ measures (edition measure, stateless edition rule N=1/N=2),
  divergence (M1, INFO only), calibrate (exact / numeric / zero-FP + margin, Wilson), store (the one edition reader). Credit_Quality tier ported (e751a58):
  identity replay 0 diffs (2,680 editions; 643,200 tier cases ON), FND-0402 tests green. NOT built yet, and in the ticket's scope: `tier` (the resolver
  template: structural -> retention -> threshold with hysteresis and min_consecutive_editions -> fallthrough), `ground_truth` (generalised from
  scripts/audit/p1/geo_ground_truth.py: sealed stratified samples, reserve, n_changed floor before opening), `replay` (COALESCE-faithful, one CSV per
  switch combination). FND-0442 Phase 2 needs all three.
- FND-0484 IN_PROGRESS, session 1 of 3 spent. LIVE since 2026-12-06 by owner order (log 3586): FX trio (FACTSHEET_M1_FX_ENABLED ON; FCY exact
  5/2,937, HDG exact on a present marker 14/195, ACY built but UNCALIBRATED -> silent) and Credit_Quality (FACTSHEET_M1_CQ_ENABLED ON; exact ordinal
  steps 3/92). New slices still ship OFF. Calibration: python scripts/audit/p1/factsheet_m1_calibration.py (read-only, ~25 s).
- After the next P1 pass, check the 22 expected INFO rows (FCY 5, HDG 14, CQ 3) and the SOURCE_M1 lines (divergence.parse_record reads them).
- ACY is blocked by a primary defect logged on FND-0325 (log 3577): classify_utils.detect_asset_currency_from_name returns the class currency
  ('D EUR AC', '(EUR) ACC', 'E2 EUR'); 213 of 450 such values diverge. Recalibrate ACY only after FND-0325 fixes it.
- Divergence history RULED (owner 2026-12-06, log 3586): ingestion_log, step SOURCE_M1, structured key=value record (divergence.RECORD_KEYS,
  parse_record); no DDL on control.audit_finding. Norm section 4 amended. Every new emitter uses divergence.emitted, so it inherits the format.
- Collision pairs decided this session: 97 (FND-0325/FND-0484 RELATED), 98 (FND-0384/FND-0484 NONE).

SEQUENCE
S1 (Refs: FND-0482) tier template as configuration on measures.edition_rule; port resolve_credit_quality_factsheet onto it (N=1, hysteresis band,
   retention WARN, EXC-CQ-PRUDENTIAL kept) and prove 0 diffs with scripts/audit/p1/credit_quality_port_replay.py --base <sha before>; tests N=1 / N=2.
S2 (Refs: FND-0482) ground_truth + replay modules (pure; geo_ground_truth.py becomes their Geography configuration). The LAST FND-0482 commit carries
   Closes: FND-0482; that commit is the one the session's single full receipt runs on (the tests_pass probe needs a receipt on that exact sha), so put the
   FND-0482 closing commit LAST in the session, or run FND-0484 slices before it.
S3 (Refs: FND-0484) next selection policies, each as config + read-only calibration + OFF switch + codes in the registry, both norms, the record:
   Fund_Nature (vs the asset breakdown; M2 forbidden; never derive the nature), SRRI (profile risk_level), Ongoing_Charge (profile ogc_pct, percent vs
   ratio), One_Off_Fees (DB terms entry_applied_pct), Investment_Focus / Sector_Focus (breakdowns), Class_Access_KID (DB terms min_initial). Then retire
   NORM-021 (p1_factsheet_sync.kid_audit) once every pair it counts has a per-fund emitter.
S4 (Refs: FND-0442) only after FND-0482 is CLOSED and backlog_links --for FND-0442 is clean: Phase 2a KIID benchmark guard, 2b Geography M2 as config
   (PREREG_FND-0442.md). The geography_source 'factsheet' CHECK DDL is [CARGA MANUAL] one-off by the owner: STOP there.

STANDING ORDERS
- FONDOS_ACTOR=agent:claude-opus-5-5 (load .env with shared.config.load_env_file in a script); shared.backlog_client only.
- Each commit cites ONE ticket; trailer in the LAST paragraph with Co-Authored-By. No switch flip, live write, DDL, close_release, .bat or watcher by the
  agent. Between commits: AST, targeted tests, POLICY_TESTS (shared/delivery_receipt.py) + proyecto1/tests (~70 s). ONE full receipt at session end.
- A new DQ code: trace consumers first (Data_Quality_Flag rank, fund_family_builder, shared/p1_quality.py excludes INFO, p1p2_cycle_report counts codes).
- Reports: English, ultra-short, decision first.
```
