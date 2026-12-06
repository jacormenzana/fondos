# Handoff: FND-0442 Phase 2 (Geography pilot) waiting on two owner decisions; FND-0484 close-out (NORM-021, then Geography M1)

One page, rewritten in place. Last rewritten 2026-12-06 (late) at the end of the session that applied the owner's 2a rulings (e7f8f89, 136b8ce) and added
the kappa stage (d12fd1b).

The owner's directives of 2026-12-06 stand (FND-0484 log 3576):
- the interleaved sequence;
- FND-0484 has a 3-session time box and an exit metric of its own; FND-0442 has a 4-session box for the package;
- every new check ships OFF;
- one full receipt per session, at its end;
- stop cleanly only at the Geography DDL or at a switch-activation sign-off.

Paste the block below as the session's first message.

```
Continue FND-0442 Phase 2 (2a amended; kappa pending), then close out FND-0484. Contract: doc/reglas/NORMAS_FUENTES_EVIDENCIA.md + shared/source_policy.py.

START
- Preflight: python scripts/gov/repo/preflight_check.py --mine <files>. .claude/settings.local.json and SKILL.md belong to another session: never touch them.
- Verify the last receipt: python scripts/gov/delivery/delivery_attest.py --verify <full sha of this handoff's commit> (it covers e7f8f89, 136b8ce, d12fd1b).
  - A FAIL: re-run only the failing file, fix, commit; never one receipt per commit.
  - Receipts run in a detached clone of the commit: editing the working tree while one runs is safe.
  - A stale out/audit/delivery_attest.lock whose PID is dead blocks receipts for 4 h (FND-0485). Check the PID before removing it.
- Read: doc/decisiones/PREREG_FND-0442.md (sections 4-7, 10), doc/audit/GEO_KIID_GLOBAL_FND-0442.md ("Phase 2"), FND-0442 logs 3614-3618,
  doc/audit/SOURCE_M1_FND-0484.md (status table, owner actions).
- If the owner has filled doc/audit/geo_kiid_global/interrater_owner.csv: python scripts/audit/p1/geo_kiid_global.py --stage kappa (RC 0 = >= 0.8; RC 1 = stop,
  revisit the rules; RC 2 = not filled yet). No calibration and no holdout before it passes.
- Ask the owner the open choice: (a) build 2b up to calibration, (b) S1 NORM-021, (c) both, (a) first.

STATE (verified 2026-12-06; re-verify)
- FND-0484 (IN_PROGRESS; 2 of 3 sessions spent): 10 of 12 policies built, all ON by owner order: FX trio (FCY, HDG; ACY silent, uncalibrated),
  CQ, SRRI 2+ steps, OGC 0.10, NAT 0.75, FEE any excess, SECT 0.9, IFOC 0.9 (EXC-IFOC-BROAD), ACC 0.5 (logs 3586, 3593, 3604, 3608, 3610, 3613).
  - Left for the exit metric: the Geography M1 (GEO_SRC_DIVERGENCE, after FND-0442's tier) and the NORM-021 retirement.
  - Theme fix 9d2b9ae: 18 biotech / medtech funds refreshed (log 3611); Sector_Focus 0 rows at 0.9 since.
  - Divergence history = ingestion_log, step SOURCE_M1, key=value record (divergence.parse_record). No DDL.
  - After the next P1 pass: INFO rows per code against the record's calibrated counts (about 54 OGC, 17 NAT, 1 FEE, 0 SECT, 30 IFOC, 8 ACC, 29 FX/CQ/SRRI).
  - ACY is blocked by the primary defect logged on FND-0325 (log 3577).
- FND-0442 (IN_PROGRESS) Phase 2:
  - a7f7b44: classify_utils.geography_kiid_trace (value, signal, route); detect_geography_from_kiid = its first field; 0 diffs with the switch OFF
    over 3,775 texts. GEO_KIID_BENCHMARK_GUARD_ENABLED built, OFF. Tool scripts/audit/p1/geo_kiid_global.py. PREREG section 10 amended before the draw.
  - 9057531: sealed samples under doc/audit/geo_kiid_global/ (SAMPLES.md, sha256 per list): holdout A 125 (G1 64, G2 33, G3 28), reserve A 100,
    holdout B 80, reserve B 72 (the usable default population is only 152), dev 60. Holdouts sealed until a commit carries GEO-KIID-GLOBAL-FROZEN.
  - cae6110: the guard SKIPS a benchmark entry and keeps the other Global phrases. Dev labelled (labels_dev.csv): no wrong value in G1-G3. Receipt PASS (9,357).
  - Owner rulings (log 3617): 2a option (a); IE000FZ5BIF1 and LU0618658370 confirmed Global; the owner is labelling interrater_owner.csv (blind, 20 rows).
  - e7f8f89: PREREG section 10 amended first. 136b8ce: "in any country", "de cualquier país", "en todo el mundo" join the KIID Global list with the guard ON
    only, each inside an investment-mandate sentence (classify_utils._geo_mandate_worldwide_hit). Guard OFF: 0 diffs over 3,775 texts. Dev re-measured
    (--stage measure --set dev): G1 changed sources 3 of 3 right (2 name, 1 mandate), G2-G4 none. Corpus ON before vs after: 139 traces, lineage only,
    no Geography / Development_Status value change (log 3618). d12fd1b: --stage kappa.

SEQUENCE
S2 (Refs: FND-0442):
   - kappa on the 20 rows (--stage kappa; stop and revisit the rules below 0.8; a contested label is ruled by the owner and logged);
   - 2a: DONE (136b8ce), frozen with the rest at the freeze commit;
   - 2b: the Geography tier as a TierSpec on shared/factsheet_evidence (N=2, one edition = shadow; structural -> retention -> evidence -> fallthrough),
     the country -> region map in classify_utils.py (R-1; ISO numeric codes, Namibia = DB's NA, European Union = Europe), the domicile guard, thresholds
     T_region / T_em per nature group calibrated on the FND-0441 labelled sets + dev (zero false positives, +3 pp, hysteresis), switch
     GEO_FACTSHEET_TIER_ENABLED OFF;
   - freeze: one commit whose message carries GEO-KIID-GLOBAL-FROZEN; then the opening check (n_changed >= 55, reserve top-up in md5 order), read and
     label the holdouts, the gates of PREREG section 7 per switch; replay CSVs out/audit/fnd0442_geo/diff_step2a_only.csv, diff_step2a_2b.csv;
   - STOP at the geography_source 'factsheet' CHECK DDL: a [CARGA MANUAL] one-off for the owner, then his order for the live pass and the P2 macro refit.
S1 (Refs: FND-0484) in parallel when S2 waits on the owner: retire NORM-021 (p1_factsheet_sync.kid_audit) once every pair it counts has a per-fund
   emitter (risk_level, ogc, entry fee and the KID minimum do; check mgmt_fee_le_kid_cost, share_type, horizon); then S3, the Geography M1, on the S2
   tier's editions.

STANDING ORDERS
- FONDOS_ACTOR=agent:claude-opus-5-5 (load .env with shared.config.load_env_file in a script); shared.backlog_client only.
- Each commit cites ONE ticket, trailer in the LAST paragraph with Co-Authored-By.
- The agent never does without the owner's explicit order: a switch flip, a live write; never at all: DDL, close_release, a .bat cycle, the watcher.
- Between commits: AST, the targeted tests, POLICY_TESTS (shared/delivery_receipt.py) + the touched area's tests. ONE full receipt at the end of the session.
- Read switches with a LITERAL getattr name (a computed name makes shared/test_impact treat config as read whole: a5ed217).
- A new DQ code: trace its consumers first (Data_Quality_Flag rank, fund_family_builder, shared/p1_quality.py excludes INFO, p1p2_cycle_report counts codes).
- A sealed holdout is never read, displayed or simulated per fund before the freeze commit; only n_changed is printed.
- Reports: English, ultra-short, decision first.
```
