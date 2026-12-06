# Handoff: FND-0484 (selection cross-checks), then FND-0442 (Geography pilot); FND-0482 delivered

One page, rewritten in place. Last rewritten 2026-12-06, at the end of the session that delivered ed5f3ad, a5ed217, 5b46027 and the commit that closes FND-0482.

The owner's directives of 2026-12-06 stand (FND-0484 log 3576):
- the interleaved sequence;
- FND-0484 has a 3-session time box and an exit metric of its own;
- every new check ships OFF;
- one full receipt per session, at its end;
- stop cleanly only at the Geography DDL or at a switch-activation sign-off.

Paste the block below as the session's first message.

```
Continue FND-0484 slices, then FND-0442 Phase 2. Contract: doc/reglas/NORMAS_FUENTES_EVIDENCIA.md + shared/source_policy.py.

START
- Preflight: python scripts/gov/repo/preflight_check.py --mine <files>. .claude/settings.local.json and SKILL.md belong to another session: never touch them.
- Verify the receipt of the last commit of the previous session: python scripts/gov/delivery/delivery_attest.py --verify <full sha>.
  - A FAIL: re-run only the failing file, fix, commit; never one receipt per commit.
  - A stale out/audit/delivery_attest.lock whose PID is dead blocks receipts for 4 h (FND-0485). Check the PID before removing it.
- FND-0482: delivered (689d418, receipt PASS). Moved to READY_FOR_DEPLOY 2026-12-06 17:1x after the owner's close was refused STALE_PROBES
  (the f71ace1 impact note, 16:54). Before giving the owner a close_release line, run bc.gate_blockers("FND-0482", "CLOSED", True):
  it must be empty. Never close it from the session.
- Read: doc/audit/SOURCE_M1_FND-0484.md (decision record), the FND-0484 logs from 3586 on, PREREG_FND-0442.md section 6.

STATE (verified 2026-12-06; re-verify)
- FND-0482 framework, all pure except store (shared/factsheet_evidence/):
  - measures, divergence (key=value records + parse_record), calibrate, store;
  - tier: the template, TierSpec + resolve, structural -> evidence over the latest N editions -> retention -> rules -> fallthrough.
    Credit_Quality is its N=1 configuration (classify_utils.credit_quality_tier); replay against a5ed217: 0 diffs, 643,200 cases;
  - ground_truth: sealed stratified draws in plan order, freeze marker, n_changed floor + reserve top-up. geo_ground_truth.py is its Geography
    configuration;
  - replay: COALESCE-faithful, all switch combinations, one CSV text per combination, versus().
- FND-0484, session 1 of 3 spent; 4 of 12 calibrated (FCY, HDG, CQ, SRRI).
  - LIVE since 2026-12-06 by the owner's order (log 3586): FACTSHEET_M1_FX_ENABLED ON (FCY 5 of 2,937, HDG 14 of 195; ACY silent, uncalibrated) and
    FACTSHEET_M1_CQ_ENABLED ON (CQ 3 of 92).
  - A rolled-back smoke on 42 live funds gave exactly those 22 INFO rows.
  - Divergence history = ingestion_log, step SOURCE_M1, as a key=value record (norm section 4, divergence.parse_record). No DDL.
  - LIVE since 2026-12-06 by the owner's order (log 3593): FACTSHEET_M1_SRRI_ENABLED ON at 2+ SRI steps, PRIIPs KID only (7 of 2,626;
    3 of them LU33 classes). Receipts 8774dae PASS, f71ace1 running at handoff time.
  - Ongoing_Charge measured, not built: PRIIPs 2,835 pairs, 54 / 12 / 2 above a 10 / 25 / 50 % relative gap; UCITS abstains.
  - Still planned: Fund_Nature, Ongoing_Charge, One_Off_Fees, Investment_Focus, Sector_Focus, Class_Access_KID, and Geography (moved here from FND-0482).
- After the next P1 pass: check the 29 expected INFO rows (FCY 5, HDG 14, CQ 3, SRRI 7) and the SOURCE_M1 lines.
- ACY is blocked by the primary defect logged on FND-0325 (log 3577). Recalibrate it after that fix.

SEQUENCE
S1 (Refs: FND-0484) next selection policies. Each one = config + read-only calibration + an OFF switch + codes in the registry, both norms and the record:
   - Fund_Nature (vs the asset breakdown; M2 forbidden; never derive the nature);
   - Ongoing_Charge (profile ogc_pct, percent vs ratio);
   - One_Off_Fees (DB terms entry_applied_pct);
   - Investment_Focus / Sector_Focus (breakdowns);
   - Class_Access_KID (DB terms min_initial).
   Emit through divergence.emitted (inherits the record format).
   Then retire NORM-021 (p1_factsheet_sync.kid_audit) once every pair it counts has a per-fund emitter.
S2 (Refs: FND-0442) once FND-0482 is CLOSED and backlog_links --for FND-0442 is clean:
   - Phase 2a: the KIID benchmark guard;
   - Phase 2b: the Geography tier as a TierSpec, N=2 (one edition = shadow), with ground_truth (marker GEO-KIID-GLOBAL-FROZEN, n_changed floor)
     and replay (one CSV per switch combination). Rules: PREREG_FND-0442.md.
   - The geography_source 'factsheet' CHECK DDL is a [CARGA MANUAL] one-off by the owner: STOP there.
S3 (Refs: FND-0484) the Geography M1 (GEO_SRC_DIVERGENCE), calibrated on the S2 tier's editions.

STANDING ORDERS
- FONDOS_ACTOR=agent:claude-opus-5-5 (load .env with shared.config.load_env_file in a script); shared.backlog_client only.
- Each commit cites ONE ticket, trailer in the LAST paragraph with Co-Authored-By.
- The agent never does: a switch flip, a live write, DDL, close_release, a .bat cycle or the watcher.
- Between commits: AST, the targeted tests, POLICY_TESTS (shared/delivery_receipt.py) + proyecto1/tests (~2 min). ONE full receipt at the end of the session.
- Read switches with a LITERAL getattr name (a computed name makes shared/test_impact treat config as read whole: a5ed217).
- A new DQ code: trace its consumers first (Data_Quality_Flag rank, fund_family_builder, shared/p1_quality.py excludes INFO, p1p2_cycle_report counts codes).
- Reports: English, ultra-short, decision first.
```
