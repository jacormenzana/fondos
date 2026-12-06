# Handoff: FND-0442 Phase 2 (Geography pilot) waiting on two owner decisions; FND-0484 close-out (NORM-021, then Geography M1)

One page, rewritten in place. Last rewritten 2026-12-06 at the end of the session that delivered FND-0484 slices 4-9 + all their switches, the theme fix
9d2b9ae, and FND-0442 Phase 2 up to the dev labels (a7f7b44, 9057531, cae6110).

The owner's directives of 2026-12-06 stand (FND-0484 log 3576):
- the interleaved sequence;
- FND-0484 has a 3-session time box and an exit metric of its own; FND-0442 has a 4-session box for the package;
- every new check ships OFF;
- one full receipt per session, at its end;
- stop cleanly only at the Geography DDL or at a switch-activation sign-off.

Paste the block below as the session's first message.

```
Continue FND-0442 Phase 2 (after the owner's two rulings), then close out FND-0484. Contract: doc/reglas/NORMAS_FUENTES_EVIDENCIA.md + shared/source_policy.py.

START
- Preflight: python scripts/gov/repo/preflight_check.py --mine <files>. .claude/settings.local.json and SKILL.md belong to another session: never touch them.
- Verify the last receipt: python scripts/gov/delivery/delivery_attest.py --verify <full sha of cae6110> (it also covers 68776cd).
  - A FAIL: re-run only the failing file, fix, commit; never one receipt per commit.
  - Receipts run in a detached clone of the commit: editing the working tree while one runs is safe.
  - A stale out/audit/delivery_attest.lock whose PID is dead blocks receipts for 4 h (FND-0485). Check the PID before removing it.
- Read: doc/decisiones/PREREG_FND-0442.md (sections 4-7, 10), doc/audit/GEO_KIID_GLOBAL_FND-0442.md ("Phase 2"), FND-0442 logs 3614-3616,
  doc/audit/SOURCE_M1_FND-0484.md (status table, owner actions).
- Ask the owner for the two FND-0442 rulings below if they are not in the FND-0442 log yet. Do not open a holdout before them.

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
  - cae6110: the guard SKIPS a benchmark entry and keeps the other Global phrases (None only when none matches, never a later group). Dev labelled
    (labels_dev.csv): no wrong value in G1-G3. 2a simulated ON on dev G1: 8 stay kiid, 4 name, 1 mandate, 2 default although the document states a
    global mandate (IE00BRJG6X20 "in any country", LU1502282632 "en todo el mundo"): 5 of 7 changed sources right, below the 90 % gate.
  - Owner rulings pending (log 3616):
    1. 2a: (a) amend it (PREREG section 10) to add the generic worldwide phrases dev shows ("in any country" / "de cualquier país", "en todo el mundo"
       bounded to an investing sentence) to the KIID Global list and re-measure on dev; or (b) keep 2a OFF and go on with 2b alone. Recommended: (a).
    2. Blind inter-rater: the owner labels doc/audit/geo_kiid_global/interrater_owner.csv (20 dev rows, md5 order) from the documents, without
       reading labels_dev.csv; kappa >= 0.8 is needed before calibration. Also confirm two labels: IE000FZ5BIF1 (passive, developed-countries index read
       as the mandate) and LU0618658370 (North America + Europe = Global by the derivation).

SEQUENCE
S2 (Refs: FND-0442), after the rulings:
   - compute kappa on the 20 rows (stop and revisit the rules below 0.8; a contested label is ruled by the owner and logged);
   - 2a per ruling: if (a), amend PREREG section 10 FIRST, add the phrases with tests, re-measure dev (G1 changed-source precision, G2/G3 unchanged);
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
