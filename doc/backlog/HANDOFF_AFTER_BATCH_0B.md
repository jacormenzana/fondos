# Handoff: after batch 0b, to the January DRAFT (written 2026-12-16)

Replaces `out/audit/backlog_tiers_20261214/HANDOFF_BATCH_0B.md` (batch 0b is done). **Start with the pre-flight**
(`C:\Users\jacor\.conda\envs\des\python.exe scripts/gov/repo/preflight_check.py`). Every fact below was true on 2026-12-16 evening; check it again before acting.

## 1. State on 2026-12-16
- **Batch 0b items 1-7 delivered** (owner override of 12-15, FND-0438 logs 3923-3926): FND-0480 test part `d797acb`; FND-0499 `6844ac4` + `b511b0b`
  (CLOSED by the owner 12-16 19:02, release `R2027.01-P3-C6`); FND-0488 stale-backup warning `b052801`; January wait 7 days + refusal from day 8 `8b0651e`;
  FND-0500 table `a8690d9`; cold restore test bit-exact (log 3957); failover checklist `doc/operativos/FAILOVER_CHECKLIST.md` `d0eb976`.
- **FND-0325 currency fixes ON** by owner order 12-16 (`a4c6070` + test fix `7596fa8`; freeze exception FND-0438 log 3963; FND-0325 log 3964).
- **Receipt runner** no longer crashes on a cp1252 console (`a29f398`).
- **FND-0500 table is live** (verified read-only 12-16, log 3966): 0 rows, append-only grants. No owner step left for it.
- **Backup tasks registered by the owner 12-16:** `Fondos PG basebackup+prune` 14:48, `Fondos PG offbox copy` 14:54, `Fondos PG backup (rotating)` 15:20, Saturdays.
- **Collision queue empty** (FND-0438 / FND-0495 decided RELATED, decision 124).

## 2. Baseline (FND-0438 log 3963, supersedes 3958; `proyecto2` re-sealed 2026-12-16 for FND-0504)
HEAD `7596fa8`; full receipt PASS 9985 passed / 0 failed, digest `a58f83b7af37`.
`proyecto2` then changed by owner order (FND-0504 override of 2026-12-16, P2 report only: `export_metrics.py` and its test).
- Commits: `f984dfa` (slice 1, receipt PASS 10000 / 0), `fa818d2` (slice 2) and `4610af9` (slice 3 report part, receipt PASS 10009 / 0, digest `8783d6044ad0`).
- Plus docs-only commits `4e2cad7` and `7bab6f4`.
- No other sealed folder changed.

Sealed folders (`git rev-parse --short=12 HEAD:<folder>`):

| Folder | Hash |
|---|---|
| `proyecto1` | 0ccbeec151c4 |
| `proyecto2` | 5e7ee0bed2bb (was fa143f311152 until FND-0504) |
| `proyecto3` | 03a67a150a4e |
| `shared` | edcbff38a38f |
| `scripts/launch` | 6f089b7dfb37 (the pre-DRAFT check uses this one) |

A different hash means a sealed folder changed after 12-16: stop and report it. Universe after batch 0b: 3,775 funds / 2,942 in the universe
(`out/audit/backlog_tiers_20261214/universe_snapshots/universe_after_batch0b_20261215_2256.csv`, identical to the 12-15 snapshot).

## 3. Sat 2026-12-19 (the owner connects D: before 14:48): DONE EARLY on 2026-12-16
**Done on 2026-12-16 (FND-0488 log 3982).** The owner re-registered the tasks, and Task Scheduler caught up the missed 14:48 start with D: connected.
- Off-box copy: `OFFBOX BACKUP OK`.
- Rotating dump: `RESULT: OK`, with SHA-256 match.
- Failover kit in `D:\desarrollo\fondos\db\backups\failover\`: 111 files, `SHA256SUMS.txt` verified.
- Pre-flight `[6]` is clean, with no `BACKUP:` line.
- FND-0488 is READY_FOR_DEPLOY with close condition 271 (`tests_pass` 7596fa8).

What is left for 12-19: confirm that the Saturday runs fire unattended, by reading the three task logs after 15:30 (a run may skip the base backup as not due). The original steps follow, for the record.

1. After 15:30 read the three task logs: the off-box copy must say `OFFBOX BACKUP OK` with a matching SHA-256.
2. Copy to `D:\desarrollo\fondos\db\backups\failover\` (create it): `doc/operativos/FAILOVER_CHECKLIST.md`,
   `out/audit/backlog_tiers_20261214/batch0b/restore6_compare.py` (and the other `restore6_*` scripts and outputs, 49 MB), and the baseline run
   `out/reports/pit_backtest/jan2027_baseline/` (12 MB). Write `SHA256SUMS.txt` there and check it against the sources.
3. Pre-flight section `[6]` and the daily message box must show no `BACKUP:` line (FND-0488, `shared/backup_status.attention_lines`).
4. Then FND-0488: re-check `backlog_client.gate_blockers('FND-0488', 'CLOSED', delivery=True)`; log the result; give the owner the dry-run
   `close_release.py` line (`set FONDOS_ACTOR=human:jacor` first; check `--help` before writing it). The autopilot is in SHADOW: it closes nothing.

## 4. Hard cut-off: 2026-12-23 18:00
No commit touching `proyecto1/2/3`, `shared` or `scripts/launch` after it. Unfinished work waits until after 12-25. Zero half-committed work.
The owner handles `.claude/settings.local.json` (modified) and the root `SKILL.md` (untracked) before 12-24: never touch them.

## 5. After the 2026-12-25 cycle, before the January DRAFT (read-only unless stated)
1. **The cycle ended cleanly:** cycle lock free, newest `P1P2_MONTHLY_REFRESH` row OK, P2 complete, fx family recomputed (the FND-0325 switches are
   P2 bundle flags of `fx`). If not: stop and tell the owner; never rerun the cycle.
2. **Seal check** against section 2.
3. **FND-0325:** compare stored `Asset_Currency` with `out/audit/fnd0325_fx_fixes/replay_changes.csv` (173 fills, 38 clears expected; known errors
   1 wrong fill LU2034656020 and 3 wrong clears). Explain every other difference (a newer factsheet edition is the expected cause). Log on FND-0325.
4. **Universe snapshot after the cycle:** `python out/audit/backlog_tiers_20261214/universe_snapshot.py after_cycle_202612`; compare with the
   before-cycle file (`universe_before_cycle_202612_20261215_2018.csv`); record every membership change with its date on FND-0500.
5. **FND-0499 Part 2** (credit tier check): `out/audit/fnd0499_c6/HANDOFF_POST_20261225.md`, section "PART 2". Log on FND-0438.
6. **Man IE00008TZ2E8:** check the factsheet credit rule made it High Yield (its hold lapses 2027-03-05). Measure FND-0281 / FND-0282 again.
7. **FND-0500 P1 writer + backfill:** a code change, so only after the cycle and with the owner's go-ahead for the slice.

## 6. Dates
| Date | Owner | Agent |
|---|---|---|
| Sat 12-19 < 14:48 | Connect D: (optional: section 3 done 12-16) | Read the Saturday task logs only |
| 12-23 18:00 | — | Code cut-off |
| 12-25 | Cycle runs by itself | Section 5 after it; FND-0504 condition 266: the P2 report's `.gate.json` says VERIFICADO; FND-0501 log 3980 audit of the 10 currency-label classes |
| ~Tue 01-05 | January DRAFT builds by itself once the 31 Dec prices and a P2 run after them are loaded (refuses and alerts daily from day 8) | Seal check before; then the monthly archive (dump + backtest + copy to D:) |
| 01-12 | Approve the FND-0281 / 0282 acceptances | Dry-run commands: permanent where the document is the cause, 90 days otherwise; withdraw those already repaired |
| 01-15 | GAM IE00B3Q8M574 and Man IE00008TZ2E8: keep or sell | One page: replacements from the January DRAFT, portfolio before and after, money on the way earns 0 %; DB must confirm transfer or sale and the real exit fee (GAM's KID allows up to 3 %); check the prospectus readings of the 3 funds of FND-0496 are still current |
| 01-15 page, 01-31 ruling | How C1, C3 and FND-0429 are read; his real DB fees (D1) | `out/audit/backlog_tiers_20261214/REPORT.md` 4.1 page: C3 both ways and a concrete rule (minimum inflationary months in R6 and an annualised floor) for "full series passes, R6 alone fails"; the FND-0429 criteria; C1 and C3 figures repeated by a second route (today one script each, `evidence/c1.py`, `evidence/c3.py`). Ruled before the February build shows the first R6 return |

## 7. Standing orders
- No live switch flips, promotions, ticket closes, launcher runs or DDL by the agent. Owner steps: one cmd command each, full paths, never a typed password.
- Do not read the shadow comparison fields before the R6 review. Read no R6 figure.
- PRODUCTION `b20261115113822` stays frozen until 2027-06-30; the January model switches do not change before the R6 reading.
- Backlog writes with `FONDOS_ACTOR=agent:<model>`; redact every test output (`postgresql://user:***@`); long suites in the background.
- A switch change: grep the switch AND the parameter keys its reader builds, run every test naming either, then commit.
- Reports lead with what runs, when it ends and whether the owner must act. English, short.
