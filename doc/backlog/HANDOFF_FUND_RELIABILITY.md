# Handoff: fund-system reliability and efficiency, state of 2026-11-29 afternoon

Supersedes `HANDOFF_P3_AC_ADOPTION.md` (2026-11-28); its still-live items are carried here. Rewrite this page in place, never amend it.

## 0. EXECUTE THIS PLAN
**`C:\Users\jacor\.claude\plans\pasted-content-id-b76d-execut-snappy-rocket-of-5dba3cec-2579-48f1-be6b-d116f47f7d33.md`** (approved by the owner 2026-11-29). Read it whole before acting.
Where it and this page differ, the plan wins, **except on the repo edit lock and the selection freeze**: both are lifted by owner overrides (FND-0467 log 3240, FND-0438 logs 3241 and 3243), whatever the plan says. Do not edit or overwrite that file. Backup if it is missing: `out/audit/fnd0469/PLAN_APPROVED_BACKUP.md`.

| Order | What | By |
|---|---|---|
| **First** | Plan section A: rehearsal `scripts\launch\P3_generateReport.bat --draft` (owner runs; agent reads log and sheet). The Python entry point already ran on 11-29 with `8f04047` (all gates passed, 110 s warm) | 11-30 |
| then | Section A checks around the 12-01 09:00 draft (started 09:05; finished about 10:00, alarm 10:30) | 12-01 |
| then | Section B packages B1..B7b, one per session, by the plan's calendar | 12-07 onward |
| alongside | Section C owner decisions | 12-31 |

The plan's "On approval" list is **done** (this page; pointer file; ticket notes FND-0447, FND-0471, FND-0436, logs 3232-3234). Do not repeat it.

**Items the final plan does not list (recorded on FND-0471; fit them into the package shown):**
| Item | Package |
|---|---|
| Backtest as a stored, versioned artifact outside report rendering | B7 |
| Warn at promotion when the scenario has no report | B7 |
| Inventory of which point-in-time calculations have a truncation test | B5 |
| Delete legacy `Backtester.run()` | after R6 (a test already forbids production use) |
| Survivorship scenarios for the eligible pool, not only the portfolio (FND-0436) | B4 |

## 1. Rules before anything
- `python scripts/gov/repo/preflight_check.py` first. Interpreter `C:\Users\jacor\.conda\envs\des\python.exe`. WSL keepalive before database work.
- Untracked `SKILL.md` belongs to another session: never touch it.
- Replies: English, ultra-short, decision first. Side findings get a ticket or a log line.
- **Source, test and doc edits are allowed** (FND-0467 log 3240). The monthly tasks run the working tree (11-29 20:00, 11-30 09:00, 12-01): leave no half-edited file at those times. The other steps and checks of log 3191 still apply to the FND-0467 patch.
- **Selection development is allowed** (FND-0438 log 3241). Once a selection rule or input changes, the R6 reading must state what changed and when. The tickets that depend on FND-0438 stay linked: unlock one at a time, only if a priority case strictly needs it (log 3243).
- Still not to be read (protects the R6 study): turnover, cost or selection-difference fields of the forward shadows, and the shadow lines of the P3 build logs of 2026-11-22 and of 2026-11-27 before `4b3be73`.
- Every backlog write sets `FONDOS_ACTOR=agent:<model>` explicitly.
- No live write, switch flip, study or promotion without the owner's order. Agents cannot start launcher `.bat` files or close delivery / `DOC_ONLY` tickets: give the owner the `cmd` line.
- Do not pause the draft task. Do not run a NAV update only to measure something: stored returns would disagree with NAV and the report's reconciliation gate refuses.

## 2. State (verify before relying on it)
| Item | State |
|---|---|
| Git | last code and report delivery `f253893` (`master` = `origin/master` before this page's commit); untracked `SKILL.md` |
| Reporting cases (11-29) | Case 4 (identical Sharpe horizons): closed, no defect, no new columns (FND-0471 logs 3244, 3245). Case 3 (inconsistent indicators): delivered `f33ca8a`, `01bd983`, `cfb2baf` (logs 3250-3253). Case 1 (return reconciliation engine vs report): delivered `8f04047` (one eligible pool, one chained cost, one Sharpe; gates `check_pool_parity` and table = verdict Sharpe; real-data proof on FND-0471 log 3255) and its leftovers `c1f5889` (one flat-series floor, N/D rotation cost; log 3256); nothing of Case 1 open. Case 2 (seniority / age penalty, FND-0470/0472): portfolio gate FAIL, no rule changed, Step 2 not built; full-universe PIT counterfactual in `doc/decisiones/DECISION_SENIORITY_PENALTY_FND-0470.md`, test `e82e03b` |
| Monthly task triggers | Missing at 11-29 20:02 (the 11-29 20:00 refresh did not run); back by 20:43 (next draft 11-30 09:00, refresh 11-30 20:00). Removed twice (11-28, 11-29), cause not recorded |
| PRODUCTION / newest DRAFT | `cartera_shock_energetico_202611_b20261115113822` / `..._b20261128175533` |
| Autopilot | SHADOW (moves nothing) |
| Backlog (11-29 11:35) | 56 not closed: 22 BLOCKED, 23 DEFERRED, 4 IN_PROGRESS, 5 OPEN, 2 READY_FOR_DEPLOY |
| Delivered 11-29 | FND-0469 CLOSED: `3_Backtesting` is the point-in-time backtest with gates (`bb50ed6`, `9c460cf`, `f253893`) |
| Open follow-ups | FND-0470 (selection design, OPEN since 11-29: case by case, after the reporting discrepancies are fixed), FND-0471 (audit sweep), FND-0472 (one persistence-floor predicate), FND-0436 (survivorship) |
| Monthly tasks | `FondosP3MonthlyDraft` missed 11-29 09:00, next 11-30 09:00 (builds nothing, November done); `FondosP1P2MonthlyRefresh` 11-29 20:00 |
| Saved patch | `out/fnd0467/fnd0467_slices1-3_20261128_2320.patch` applies (`git apply --3way --check`) |
| Backups | weekly, Saturdays, next 12-05. Never `-Register` without asking (`register_backup_tasks.ps1` still says daily) |
| Switches OFF (flip only on the owner's order) | `CREDIT_QUALITY_HIGHYIELD_TOKEN_ENABLED`, `KID_FORMAT_EN_UCITS_COST_SIGNALS_ENABLED`, `P1_DQ_SIGNAL_DETAIL_ROWS_ENABLED`, `P3_REPORT_P1_QUALITY_ENABLED` |

## 3. Facts not repeated in the plan (do not re-derive)
Audit: `doc/audit/AUDIT_P3_BACKTEST_INTEGRITY_FND-0469.md`. Scripts: `out/audit/fnd0469/scripts/`. Test report: `out/audit/bt_fix_20261129/`.
- Portfolio vs costed eligible pool (2005-2025 starts, 25 bp): Sharpe 0.61 vs 0.61, no demonstrable selection skill. Realised IPC+M3 beaten in 36% of 12-month windows (mean -3.1 pp). Max drawdown -14.5% (cap 15%).
- Stored data behind the DRAFT: no defect in 117 funds (NAV vs stored returns and max drawdown).
- Live vs PIT, same day: 16 of 30 = retired funds in the ranking pool (+4), 84-month persistence floor only in live (+5), 2-month CPI lag in PIT (+5). Live builder vs engine on the same scores: 25 of 30.
- A missing metric scores 0; no `Fund_Nature` lacks a base metric entirely. Persistence floor simulated on live (not applied): 60 months keeps 24/30, 54 keeps 22/30.
- PIT report: about 615 s cold, 112 s warm, 1.9 GB. Full receipt about 10 min.
- The new report has been run only through the Python entry point, never through the `.bat`.

## 4. Decisions the owner still owes
| # | Question | Recommendation |
|---|---|---|
| D1 | FND-0470 persistence floor (ruled: "the shorter horizon, ~4.5-5 years", same rule live and PIT). Measured 11-29 (Case 2): 54 / 60 lower the Sharpe, breach the 15% max drawdown at 50 bp, raise the IPC+M3 hit rate; none significant | keep 84 in both engines (FND-0472 a1); confirm or withdraw the ruling |
| D2 | When to apply it (the freeze no longer blocks it; it changes what the R6 study measures) | after the reporting discrepancies |
| D3 | Backtest both floors read-only first? | DONE 11-29 (Case 2, decision page above) |
| D4 | Month-end timing of the NAV load and the draft (plan B3), by 12-18 | decide from measured publication delay |
| D5 | Criteria to stop or redesign the model (plan section C), by 12-31, before any R6 result is read | write them down |
| D6 | Data source for dead funds (FND-0436) | open |

Already ruled (FND-0470): missing metric keeps 0, no rescaling; neutralise only if not applicable by metric type (no case today).

## 5. Other dated items
| When | Item |
|---|---|
| 11-29 20:00 | refresh; a STALE result (rc 6) with a cached P2 run is the known FND-0448 defect |
| 12-01 | FND-0447 closes on its December OK record |
| 12-03 after 20:37 | autopilot decision |
| 12-25 | monthly NAV refresh window opens |
| 2027-01-15 | FND-0413 with 0281 and 0282; FND-0385 returns |
| about 2027-05 | R6 verdict releases the tickets still linked to FND-0438; flip the four switches in one commit |
| 2027-05-31 | FND-0421, 0418, 0424 |
| open | FND-0248 (owner: repoint DBeaver / Metabase), FND-0411 (re-date), FND-0239 (`control.cycle_run` has 2 rows: check it), FND-0466 (watcher auto-restart), FND-0464 (linked to FND-0438), FND-0468 |

## 6. Pitfalls
- Files with a date in the name are silently git-ignored (`*_2026[0-9]*`).
- Report gate codes: `BT_PIT_ENGINE`, `BT_REGIME_COVERAGE`, `BT_SAMPLE_PARITY`, `BT_TARGET`. A report failure does not undo the DRAFT.
- Inline Python with quotes breaks in PowerShell: write a script file. Never name one after a library.
- Receipts and policy scanners from Git Bash only.
- `close_release`: only after the commit is on `origin/master`; needs `set FONDOS_ACTOR=human:<login>` (clear it after). Re-check `gate_blockers` just before giving the line.
- `STALE_PROBES` in SHADOW: `READY_FOR_DEPLOY` + a `Closes:` commit + the next publication; add `tests_pass [sha]` and retire the unnamed one.
- A `Refs:` trailer moves an OPEN ticket to IN_PROGRESS and reopens a closed one.

## 7. Starter prompt
```
Read doc/backlog/HANDOFF_FUND_RELIABILITY.md and then execute the plan in
C:\Users\jacor\.claude\plans\pasted-content-id-b76d-execut-snappy-rocket-of-5dba3cec-2579-48f1-be6b-d116f47f7d33.md
(the plan wins where they differ, except as section 0 says). Run the preflight first, leave SKILL.md alone, start the WSL keepalive before database work.
This session: plan section A only (12-01 readiness).
Give me the exact commands for the steps I must run myself, with times, and read the results when I tell you they ran.
Repo edits are allowed, but leave no half-edited file when a monthly task runs. Do not read the shadow comparison fields. No live write, switch flip or promotion without my order.
Stop after section A and report. Replies in English, ultra-short, decision first.
```
