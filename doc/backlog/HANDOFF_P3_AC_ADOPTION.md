# Handoff: P3 fund-selection and the backlog, state of 2026-11-28 15:00 (rewritten in place)

Next package: **triage the 8 cost tickets that all return on 2026-12-15** (section 3). Plan and rules: `PKG_M_ac_adoption.md`; decision record: `doc/decisiones/DECISION_P3_7_AC_ADOPTION_ROUTE.md`; pre-registration: `doc/decisiones/PREREG_P3_7.md` sections 13-14; last ranking page: `PKG_S3_backlog_ranking.md` (older than section 2 below). Earlier versions: git history.

## 0. How to start (standing orders)
- `python scripts/gov/repo/preflight_check.py` first. Interpreter `C:\Users\jacor\.conda\envs\des\python.exe`; backlog scripts need `import shared.config` first. WSL keepalive in the background before database work.
- Untracked `SKILL.md` belongs to another session: never touch it.
- Replies: English, ultra-short, decision first. Side findings get a ticket or a log line.
- No code change, live write, switch flip, study or promotion without the owner's order. Agents cannot start launcher `.bat` cycles and cannot close delivery or `DOC_ONLY` tickets: give the owner the `cmd` line. Check the cycle lock before any edit or commit.
- **Selection is FROZEN until the R6 verdict is recorded on FND-0438** (owner, 2026-11-27): nothing that changes what P3 selects or reads.
- **Do not read** turnover, cost or selection-difference fields of the forward shadows before the first review (about 2027-05), nor the shadow lines of the P3 build logs of 2026-11-22 and of 2026-11-27 before `4b3be73`.
- Standing orders for unattended runs cover only `FondosP1P2MonthlyRefresh` and `FondosP3MonthlyDraft` (DRAFT only, never promotes).

## 1. State
| Item | State |
|---|---|
| PRODUCTION | `cartera_shock_energetico_202611_b20261115113822` (unchanged) |
| Newest DRAFT | `cartera_shock_energetico_202611_b20261128082745`: first `P3_BASELINE_SHADOW` row, `identity MATCH`, 0 ERROR rows; November is captured |
| Autopilot | **SHADOW**, 14 of the 20 decisions that would switch it ON by itself; 2 reopened closures in 30 days. Owner decision on 2026-12-03 after 20:37: check the mode first |
| Backlog | 56 open: 22 BLOCKED, 27 DEFERRED, 3 IN_PROGRESS, 3 READY_FOR_DEPLOY, 1 OPEN. 7 HIGH. FND-0465 closes as soon as the owner runs `close_release` after this commit |
| Backups | tasks are **WEEKLY** (Saturdays 15:00 / 15:30 / 16:00) with an hourly retry (owner's choice). Off-box PITR `OK` 2026-11-28 14:55; logical dump `20261128_1231` on C: and D:. No restore test. `register_backup_tasks.ps1` still says daily: never `-Register` without asking. The 11-27 I/O errors were the owner's own power-off |
| Deploy watcher | running (restarted 14:55). It publishes master and applies backlog DDL. A restart after a code change at 14:43 died, cause unknown (the window may have been closed). Down = pre-flight CAUTION and a cycle-report line |
| Telemetry | `FONDOS_TELEMETRY=1` user variable set 2026-11-28; `control.cycle_run` has **0 rows**. Warnings now reach the report's `[ATENCION]` lines |
| Switches changed today | `KIID_DEALING_FREQUENCY_ENABLED` ON (live P1 pass: active `Daily` 2,381, `Weekly` 4, empty 558, `T5` 0) |
| Switches still OFF | `CREDIT_QUALITY_HIGHYIELD_TOKEN_ENABLED`, `KID_FORMAT_EN_UCITS_COST_SIGNALS_ENABLED`, `P1_DQ_SIGNAL_DETAIL_ROWS_ENABLED`, `P3_REPORT_P1_QUALITY_ENABLED`: only after R6 |

Delivered on 2026-11-28 after the morning, all with a PASS receipt: `afa0f9d` lifecycle period for a returned fund (FND-0414); `dbf2925` + `5bcf77a` dealing frequency (FND-0462); `47578a4` telemetry warnings in the cycle report (FND-0239); `f54e37f` `DOC_ONLY` closure, phase `doc_only` applied 14:34; `f5ff635` watcher lock (FND-0465). Live runs: P1 pass, cost recompute, P2P3 cycle, `p1_kiid_sync --sync` and `--retire-orphans` (21 PDFs archived; prior values in `out/audit/kiid_lifecycle_before_20261128.json`).

## 2. Dates and waiting items
| When | Item |
|---|---|
| 2026-11-28 after 16:00 | check the three backup logs under `C:\data\backups` |
| by 2026-11-29 | FND-0248 (owner: repoint DBeaver and Metabase). FND-0411 returns to TODO by itself: low impact, re-date it (measurements in its log) |
| next launcher run | FND-0239: confirm `control.cycle_run` has rows (a sign-out may be needed for scheduled tasks). Historical backfill left for later (owner) |
| 2026-12-01 | first counted monthly build: FND-0447 closes on its `P3_MONTHLY_DRAFT` OK record. FND-0443 is closed, so that DRAFT is no longer blocked by it |
| next monthly refresh that runs | FND-0448 needs one `P1P2_MONTHLY_REFRESH` OK record (`close_release` would accept it without: do not close early) |
| 2026-12-03 after 20:37 | autopilot decision |
| 2026-12-15 | 8 cost tickets return together: 0410, 0412, 0413, 0416, 0417, 0418, 0421, 0424 |
| 2026-12-25 | monthly NAV refresh window for January |
| 2027-01-15 | FND-0385 returns (FND-0387 BLOCKED on it) |
| about 2027-05 | R6 verdict on FND-0438 releases the frozen tickets (0444, 0455, 0456, 0458-0460, 0464 and others). Flip the four switches in one commit; FND-0458 also needs the cost recompute |

## 3. Next package: the 12-15 batch
Measured 2026-11-28 (each in its ticket log): 0410 fee above its maximum, active funds: entry 6, exit 1. 0412 two SRRI status mismatches, both on withdrawn funds. 0413 unchanged (3 / 104 with 5 active / 28). 0416 43 / 1 / 5. 0417 289 distribution funds with no frequency. Not measured: 0418, 0421, 0424. Aim: close, merge or re-date each before it returns.

Other open, not frozen: FND-0462's 36 non-universe `T5` rows need nothing; FND-0414's two periods with no scope were accepted by the owner. Found and not fixed: the impact selector compares a serial projection with a sharded full run (FND-0385 log).

## 4. Pitfalls met on 2026-11-28 (do not repeat)
- A gate check goes stale in seconds: the autopilot writes impact invalidations right after a publication. Re-check `gate_blockers` immediately before giving a `close_release` line.
- `STALE_PROBES` in SHADOW clears only with `READY_FOR_DEPLOY` + a `Closes:` commit + a publication.
- A documents-only ticket closes with `close_release.py --solution DOC_ONLY`; never cite it from a code commit.
- Never name a scratchpad script after a library (`six.py` broke an import).
- Inline Python patches with nested quotes break in the shell: write a script file.
- Run full receipts and policy scanners from Git Bash, never PowerShell.
- `owner_deploy.py` reloads itself when its files change on disk: build changes in a scratchpad clone and copy them in at once.
- Re-applying the `transitions` DDL phase would re-run its blanket `GRANT`: add a new phase instead.

## 5. Starter prompt
```
Read doc/backlog/HANDOFF_P3_AC_ADOPTION.md. Run the preflight first, leave SKILL.md alone, start the WSL keepalive before database work, check the cycle lock before any edit. Check read-only that the deploy watcher runs, that the 2026-11-28 backups succeeded, and whether control.cycle_run has rows. Then triage the 8 cost tickets that return on 2026-12-15 (section 3), read-only, and recommend close, merge or a new date for each. No code change, live write, switch flip or promotion without my order; selection is frozen until the R6 verdict; do not read the shadow comparison fields. Replies in English, ultra-short, decision first.
```
