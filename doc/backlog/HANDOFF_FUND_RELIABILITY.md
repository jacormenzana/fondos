# Handoff: fund-system reliability, state of 2026-12-04 evening

Rewrite this page in place, never amend it.

## 0. What the next session does
**One package per session, in this order** (recommended order; the owner may change it).

| # | Work | Why now | Done when |
|---|---|---|---|
| 1 | **FND-0472 phase a1**: the point-in-time backtest applies the 84-month persistence floor through one predicate shared with live scoring | Owner ruled it 11-29 (log 3264) to start once the 12-01 DRAFT was verified (it was, 12-03). Not built: the PIT effective floor is still 54 months (log 3260), so `3_Backtesting` reports a different rule than live | tests, full receipt; the report's "no es identico a produccion" note updated |
| 2 | **FND-0415**: per-fund stale-alert cleanup in `run_pipeline._write_metric_alerts` | Approved 11-30 to build after the 12-01 DRAFT (design in log 3284). Not built; ticket still DEFERRED | tests, full receipt |
| 3 | **Plan B4**: the currency mismatches (33 funds, 21 in universe, FND-0471 log 3233), FX rate age and outliers, survivorship scenarios for the eligible pool (FND-0436) | due 12-31 | each CONFIRMED or ruled out, with rerunnable evidence |
| 4 | **B3 leftover**: the report / PIT stops evaluating windows ending after today | small | test |
| January | B5 (FND-0471 audit), B6, B7, B7b | plan calendar | see the plan |

Plan (approved 11-29, do not edit): `C:\Users\jacor\.claude\plans\pasted-content-id-b76d-execut-snappy-rocket-of-5dba3cec-2579-48f1-be6b-d116f47f7d33.md`
(backup `out/audit/fnd0469/PLAN_APPROVED_BACKUP.md`). Its repo edit lock and selection freeze were lifted by owner overrides (FND-0438 logs 3241, 3243). Sections A, B1, B2 and B3 are delivered.

Still from the plan, inside the package shown: backtest as a stored versioned artifact (B7), warn at promotion when the scenario has no report (B7),
inventory of point-in-time calculations with a truncation test (B5), delete legacy `Backtester.run()` (after R6).

## 1. Rules before anything
- `python scripts/gov/repo/preflight_check.py` first (it now also shows `MONTHLY OVERDUE`). Interpreter `C:\Users\jacor\.conda\envs\des\python.exe`. WSL keepalive before database work.
- Before a ticket: read its description and logs, then `python scripts/gov/backlog/backlog_links.py --for FND-nnnn`.
- Untracked `SKILL.md` belongs to another session: never touch it.
- Replies: English, ultra-short, decision first. Side findings get a ticket or a log line.
- The scheduled tasks run the working tree (09:00 draft, 20:00 refresh): leave no half-edited file at those times.
- Selection development is allowed (FND-0438 log 3241); once a selection rule or input changes, the R6 reading must state what changed and when.
- Not to be read (protects R6): turnover, cost or selection-difference fields of the forward shadows, and the shadow lines of the P3 build logs of 2026-11-22 and of 2026-11-27 before `4b3be73`.
- Every backlog write sets `FONDOS_ACTOR=agent:<model>`.
- No live write, switch flip, study or promotion without the owner's order. Agents cannot start launcher `.bat` files, never `-Register` tasks: give the owner the `cmd` line.
- No external alerting service (owner, 12-04): warnings stay on this PC.

## 2. State (verify before relying on it)
| Item | State |
|---|---|
| Git | last code delivery `bb0a939`, full receipt PASS 8828/0; `master` = `origin/master` before this page's commit; deploy watcher running since 12-04 10:35 |
| Last cycle | `P1P2P3_runCycle` 12-04 10:38-16:29, RC 0; freshness gate all OK (NAV p10 12-02); P2 audit PASS_WITH_WARNINGS (`post_20261204_142806_p2`) |
| PRODUCTION / newest DRAFT | `cartera_shock_energetico_202611_b20261115113822` / `cartera_shock_energetico_202612_b20261204142615` (not promoted; `class_access_health`: 11 of its 30 funds not accessible at DB, report-only) |
| Autopilot | SHADOW (moves nothing) |
| Backlog not closed | 16 BLOCKED, 23 DEFERRED, 6 IN_PROGRESS, 3 OPEN, 2 READY_FOR_DEPLOY (FND-0447, FND-0448) |
| Monthly tasks | both have WakeToRun (re-registered by the owner). The 12-04 09:00 draft run logged "nothing overdue" |
| Switches | `P3_CLASS_ACCESS_ENABLED` OFF (owner's order after the R6 verdict); the four of FND-0456/0458/0459 are ON since `3ac7ebe` |

**Monthly flow as delivered (12-03/04):** both monthly launchers start WSL and wait for the database (`p1p2_state.py db-up`); the draft waits on days 1-3 (RC 2) for the closed
month's prices and builds on day 4 regardless; each scheduled run ends with `p1p2_monthly_refresh.py overdue --notify` (message box; the same lines in the preflight).
Limit accepted: nothing alerts while the PC is off or a task never starts.

## 3. Open with the owner
| # | Item |
|---|---|
| 1 | Sleep test, night of 12-04: `proyecto3/log/log_P3_monthlyDraft_20261205_*.log` must start about 09:00 (later = the PC did not wake) |
| 2 | Did the 12-04 "Fondos TEST" message box appear? A box from a scheduled run has never been seen (it only shows when something is overdue) |
| 3 | 12-04 cycle: report written 14:43, end line 16:29, no work logged between. Cause unverified (a click in the cmd window pausing it is one possibility) |
| 4 | 12-04 telemetry `STEP_SLOW`: P2_DISCOVER 5371 s, P2_CALC 7425 s (3646 funds recalculated). That the baseline comes from cached runs is unverified; no ticket |
| 5 | D5: criteria to stop or redesign the model, recorded on FND-0438 by **12-31**, before any R6 result is read |
| 6 | D6: data source for dead funds (FND-0436) |
| 7 | Promotion of the 12-04 DRAFT: his decision; look at the 11 inaccessible funds first |

Ruled, do not reopen: persistence from 84 months in both engines; a missing metric scores 0; month-end timing (B3 "as recommended"); sleep, not shutdown, from day 25 to day 4.

## 4. Dated items
| When | Item |
|---|---|
| 12-25 | monthly NAV refresh window opens; FND-0448 closes on its first OK row |
| 12-31 | B4; D5; FND-0389 returns |
| 2027-01-01..04 | first live test of the month-end wait (01-01 is a holiday) |
| 2027-01-15 | FND-0413 with 0281 and 0282; FND-0385 returns |
| about 2027-05 | R6 verdict releases the tickets still linked to FND-0438 |
| 2027-05-31 | FND-0421, 0418, 0424 |
| open | FND-0248 (owner: repoint DBeaver / Metabase), FND-0411 (re-date), FND-0239, FND-0466 (watcher auto-restart), FND-0464, FND-0468 |

## 5. Facts not to re-derive
Audit: `doc/audit/AUDIT_P3_BACKTEST_INTEGRITY_FND-0469.md`. Persistence evidence: `doc/decisiones/DECISION_SENIORITY_PENALTY_FND-0470.md`, test `e82e03b`.
- Portfolio vs costed eligible pool (2005-2025 starts, 25 bp): Sharpe 0.61 vs 0.61, no demonstrable selection skill. Realised IPC+M3 beaten in 36% of 12-month windows. Max drawdown -14.5% (cap 15%).
- At 84 months (25 bp): Sharpe 0.647 vs 0.620 today, max drawdown -11.34% vs -14.51%, top decile retained 71.0% (log 3260).
- Source publishes the month-end NAV within one business day (probe `out/audit/pub_delay/`, 40/40 at T+3).
- PIT report: about 615 s cold, 112 s warm, 1.9 GB. Full receipt about 10-15 min.

## 6. Pitfalls
- Test selector links by name: an import or script path reachable from `delivery_attest.py`, or a script named in `scripts/launch/lib/common.bat`, widens test selection.
  Run `tests/test_test_impact_real_tree.py` on a clean clone (the working tree has a git-ignored dated `.py` that fails one test there). Receipt failures: `out/audit/delivery_attest_last_failure.log`.
- Files with a date in the name are silently git-ignored (`*_2026[0-9]*`).
- Report gate codes: `BT_PIT_ENGINE`, `BT_REGIME_COVERAGE`, `BT_SAMPLE_PARITY`, `BT_TARGET`. A report failure does not undo the DRAFT.
- Inline Python with quotes breaks in PowerShell: write a script file. Bash heredocs halve backslashes.
- `close_release`: only after the commit is on `origin/master`; needs `set FONDOS_ACTOR=human:<login>` (clear it after). Re-check `gate_blockers` just before giving the line.
- A `Refs:` trailer moves an OPEN ticket to IN_PROGRESS and reopens a closed one.

## 7. Starter prompt
```
Read doc/backlog/HANDOFF_FUND_RELIABILITY.md. Run the preflight first, leave SKILL.md alone, start the WSL keepalive before database work.
First check the sleep test (section 3, item 1) and tell me the result.
This session: work item 1 only (FND-0472 phase a1). Read the ticket and its logs and check its links before planning; show me the plan before editing.
Repo edits are allowed, but leave no half-edited file when a monthly task runs. Do not read the shadow comparison fields. No live write, switch flip or promotion without my order.
Stop after that item and report. Replies in English, ultra-short, decision first.
```
