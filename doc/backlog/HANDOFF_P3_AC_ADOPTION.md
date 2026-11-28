# Handoff: P3 fund-selection and the backlog, state of 2026-11-28 15:40 (rewritten in place)

Next package: **none ordered.** The 8 cost tickets that returned on 2026-12-15 are triaged and applied (section 3). Start with the dated checks in section 2 and ask the owner what comes next. Plan and rules: `PKG_M_ac_adoption.md`; decision record: `doc/decisiones/DECISION_P3_7_AC_ADOPTION_ROUTE.md`; pre-registration: `doc/decisiones/PREREG_P3_7.md` sections 13-14; last ranking page: `PKG_S3_backlog_ranking.md` (older than this page). Earlier versions: git history.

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
| Newest DRAFT | `cartera_shock_energetico_202611_b20261128082745`: first `P3_BASELINE_SHADOW` row, `identity MATCH`; November is captured |
| Autopilot | **SHADOW** (demoted 2026-11-27: 2 reopened closures in 30 days). Owner decision on 2026-12-03 after 20:37: check the mode first |
| Backlog | 52 open: 22 BLOCKED, 23 DEFERRED, 3 IN_PROGRESS (0239, 0384, 0438), 2 OPEN (0248, 0466), 2 READY_FOR_DEPLOY (0447, 0448). 7 HIGH |
| Deploy watcher | running at 15:40 (pid 13696, restarted by the owner). It passes every 10 minutes, publishes master and applies backlog DDL. It was dead twice on 2026-11-28, cause unknown: **FND-0466** (auto-restart, not worked). Down = pre-flight CAUTION and a cycle-report line |
| Backups | tasks are **WEEKLY** (Saturdays) with an hourly retry (owner's choice), next 2026-12-05. 2026-11-28: logical dump 12:31 OK (C: and D:), off-box 14:55 OK, rotating task 15:20 rc 0; newest complete base 20261126. No restore test. `register_backup_tasks.ps1` still says daily: never `-Register` without asking |
| Telemetry | `FONDOS_TELEMETRY=1` user variable set 2026-11-28; `control.cycle_run` had **0 rows** at 15:39 (no cycle seen since it was set) |
| Switches changed 2026-11-28 | `KIID_DEALING_FREQUENCY_ENABLED` ON |
| Switches still OFF | `CREDIT_QUALITY_HIGHYIELD_TOKEN_ENABLED`, `KID_FORMAT_EN_UCITS_COST_SIGNALS_ENABLED`, `P1_DQ_SIGNAL_DETAIL_ROWS_ENABLED`, `P3_REPORT_P1_QUALITY_ENABLED`: only after R6 |

## 2. Dates and waiting items
| When | Item |
|---|---|
| 2026-11-28 20:00 | `FondosP1P2MonthlyRefresh`: if it runs a cycle, check `control.cycle_run` has rows (FND-0239; a sign-out may be needed for scheduled tasks). Historical backfill left for later (owner) |
| by 2026-11-29 | FND-0248 (owner: repoint DBeaver and Metabase). FND-0411 returns by itself: low impact, re-date it (measurements in its log) |
| 2026-12-01 | first counted monthly build: FND-0447 closes on its `P3_MONTHLY_DRAFT` OK record |
| next monthly refresh that runs | FND-0448 needs one `P1P2_MONTHLY_REFRESH` OK record (`close_release` would accept it without: do not close early) |
| 2026-12-03 after 20:37 | autopilot decision |
| 2026-12-25 | monthly NAV refresh window for January |
| 2027-01-15 | FND-0413 with FND-0281 and FND-0282 (cost tables disagree; work them together). FND-0385 returns (FND-0387 BLOCKED on it) |
| about 2027-05 | R6 verdict on FND-0438 releases the frozen tickets (0444, 0455, 0456, 0458-0460, 0464 and others). Flip the four switches in one commit; FND-0458 also needs the cost recompute |
| 2027-05-31 | FND-0421 (fee accuracy, with 0410), FND-0418 (consistency framework, with 0412, 0416 and part of 0417), FND-0424 |

## 3. Cost-ticket triage applied on 2026-11-28 (owner approved; do not redo)
| Ticket | Outcome |
|---|---|
| 0410 | closed `REJECTED`, scope copied into 0421 |
| 0412, 0416 | closed `REJECTED`, scope copied into 0418 (the owner rule "NONE implies `Performance_Fee_Pct` = 0" stays) |
| 0413 | re-dated 2027-01-15 |
| 0417 | closed `DOC_ONLY` (`514aebf`, `R2026.11-FND-0417`): `Profile` map in `MODELO_SEMANTICO.md`; the 289 distribution funds without a frequency are an accepted gap |
| 0418, 0421, 0424 | re-dated 2027-05-31 |

Owner ruling (recorded on FND-0421): a printed maximum entry fee stays `EXTRACTED` even when the same text says the manager charges no entry cost (Carmignac, 11 universe funds).

## 4. Found and not resolved
- Universe fees marked `NOT_FOUND` rose between 2026-11-14 and 2026-11-28 (entry 26 to 40, exit 12 to 39); cause not established (log of FND-0421).
- Two base backup folders under `pitr/base` (`20261027_211745`, `20261105_183746`) have no `.complete` marker; not checked, no ticket.
- The impact selector compares a serial projection with a sharded full run (FND-0385 log).

## 5. Pitfalls (do not repeat)
- Never give the owner a close command before the delivering commit is on `origin/master` (the watcher takes up to 10 minutes): `close_release` refuses it.
- A gate check goes stale in seconds: the autopilot writes impact invalidations right after a publication. Re-check `gate_blockers` immediately before giving a `close_release` line.
- `close_release` as the owner needs `set FONDOS_ACTOR=human:<login>` in the `cmd` window; `--actor` alone fails.
- `STALE_PROBES` in SHADOW clears only with `READY_FOR_DEPLOY` + a `Closes:` commit + a publication.
- A documents-only ticket closes with `close_release.py --solution DOC_ONLY` (from IN_PROGRESS or READY_FOR_DEPLOY, with an "Owner sign-off" log row); never cite it from a code commit.
- Never name a scratchpad script after a library (`six.py` broke an import).
- Inline Python patches with nested quotes break in the shell: write a script file.
- Run full receipts and policy scanners from Git Bash, never PowerShell.
- `owner_deploy.py` reloads itself when its files change on disk: build changes in a scratchpad clone and copy them in at once.
- Re-applying the `transitions` DDL phase would re-run its blanket `GRANT`: add a new phase instead.

## 6. Starter prompt
```
Read doc/backlog/HANDOFF_P3_AC_ADOPTION.md. Run the preflight first, leave SKILL.md alone, start the WSL keepalive before database work, check the cycle lock before any edit. Check read-only: the deploy watcher runs, control.cycle_run has rows, and the dated items of section 2 that are due. Report what is due and what you recommend next. No code change, live write, switch flip or promotion without my order; selection is frozen until the R6 verdict; do not read the shadow comparison fields. Replies in English, ultra-short, decision first.
```
