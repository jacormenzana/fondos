# Handoff: fund-system reliability, state of 2026-12-08

Rewrite this page in place, never amend it.

## 0. What the next session does
**One package per session, in this order** (recommended order; the owner may change it).

| # | Work | Why now | Done when |
|---|---|---|---|
| 1 | **B5 session 2** (FND-0471): the pending rows of `doc/audit/AUDIT_B5_INTEGRITY_SWEEP.md` section 1 (macro publication lags and regime history under truncation, `portfolio_builder` classes 1-3, macro regressions and `regime_returns` F10, report other sheets, FX / NAV month-end cells), then ONE full receipt for the package | owner approved B5 ahead of January (12-07) | every cell PASS / DEFECT / NOT TESTABLE with rerunnable evidence |
| 2 | B6, B7 (B7b empty: D1/D2/D3 deferred to FND-0489 after R6) | plan calendar | see the plan |

Done on 12-08: **B5 session 1** (`24249c1`, read-only, FND-0471 log 3673). PASS: independent recompute of the scored since-inception metrics (57 funds), NAV view, stored Sharpe formula, PIT truncation at two cuts (bit-identical), no swallowed error in `proyecto2/src/calculations`. DEFECTS: D1 Sharpe subtracts the LAST month's rate (6 of 30 funds move), D2 `capture_ratio` changes sign below a zero downside capture (2 of 30), D3 LOW `momentum_rank` ranks the previous run's returns (0 of 30). Scripts `scripts/audit/p2/b5_metric_basis.py`, `scripts/audit/p3/b5_pit_truncation.py` (reuse their sample and diff helpers in session 2).
Done on 12-07: sleep test diagnosed (FND-0447 log 3670: Start > Apagar with Fast Startup, not a sleep; both unclean stops were hung shutdowns, no crash); off-box backup gap opened as **FND-0488** (D: absent 12-05, tasks weekly without retry, nothing reports a missing copy).

Done on 12-05: **B3 leftover** (`b1e34a0`): `pit_backtest.forward_returns` never evaluates a window ending on a month-end not reached yet, whatever the caller (the Case 3 cut was in `run_pit` only). Plan B3 complete; FND-0448 still closes on its first OK refresh row.
**FND-0325 audit** (`cdbcce1`, read-only, owner order 12-04): of the 469 in-universe EUR classes stored `Hedged`, 15 EXPOSED (same 15 at 60 and 120 months), 338 not, 107 UNCERTAIN, 9 not testable; none in PRODUCTION or the newest DRAFT (2 in unpromoted 10-18 DRAFTs). Record: `doc/audit/AUDIT_B4_FX_SURVIVORSHIP.md` finding 1. The fix (P1 `Hedging_Policy`) is not started.

Done on 12-04: **FND-0472 phase a1** (`54004c2`) and **FND-0477** (`f4e599e`), both CLOSED (`R2026.12-P3-PERSIST-FLOOR`). FND-0478 (stale auto_publish alert) CLOSED DUPLICATED of FND-0477.
**Plan B4** done 12-04 (read-only): `doc/audit/AUDIT_B4_FX_SURVIVORSHIP.md`. No FX conversion error; rate age and ECB series PASS; first confirmed case on FND-0325 (4 EUR classes counted as not exposed).

**FND-0415** delivered `b1ac12f`: `_write_metric_alerts` deletes, in the upsert's transaction, an evaluated fund's alert rows the run did not produce (owner 12-04: no switch, low-peer windows purged too). Full receipt `b1ac12f` PASS 8862/0, published; condition 245 = `tests_pass` on that sha. CLOSED by the owner 12-04 22:31 (`R2026.12-P2-ALERT-PRUNE`). The 7,258 legacy `roll_*` rows go on the next full P2 run (6 funds not evaluated keep theirs).

Plan (approved 11-29, do not edit): `C:\Users\jacor\.claude\plans\pasted-content-id-b76d-execut-snappy-rocket-of-5dba3cec-2579-48f1-be6b-d116f47f7d33.md`
(backup `out/audit/fnd0469/PLAN_APPROVED_BACKUP.md`). Its repo edit lock and selection freeze were lifted by owner overrides (FND-0438 logs 3241, 3243). Sections A, B1, B2, B3 and B4 are delivered.

Still from the plan, inside the package shown: backtest as a stored versioned artifact (B7), warn at promotion when the scenario has no report (B7),
inventory of point-in-time calculations with a truncation test (B5), delete legacy `Backtester.run()` (after R6).

## 1. Rules before anything
- `python scripts/gov/repo/preflight_check.py` first (it also shows `MONTHLY OVERDUE`). Interpreter `C:\Users\jacor\.conda\envs\des\python.exe`. WSL keepalive before database work.
- Before a ticket: read its description and logs, then `python scripts/gov/backlog/backlog_links.py --for FND-nnnn`.
- Untracked `SKILL.md` belongs to another session: never touch it.
- Replies: English, ultra-short, decision first. Side findings get a ticket or a log line.
- The scheduled tasks run the working tree (09:00 draft, 20:00 refresh): leave no half-edited file at those times.
- Selection development is allowed (FND-0438 log 3241); once a selection rule or input changes, the R6 reading must state what changed and when.
- Not to be read (protects R6): turnover, cost or selection-difference fields of the forward shadows, and the shadow lines of the P3 build logs of 2026-11-22 and of 2026-11-27 before `4b3be73`.
- Every backlog write sets `FONDOS_ACTOR=agent:<model>`. A collision pair flagged by the commit gate: decide it yourself (`agent_adjudicate_overlap`).
- No live write, switch flip, study or promotion without the owner's order. Agents cannot start launcher `.bat` files, never `-Register` tasks: give the owner the `cmd` line.
- No external alerting service (owner, 12-04): warnings stay on this PC.

## 2. State (verify before relying on it)
| Item | State |
|---|---|
| Git | `24249c1` (B5 session 1) and this handoff committed 12-08; the preflight of 12-08 showed the **deploy watcher DOWN**, so master is not published until the owner restarts it (`python scripts/gov/backlog/owner_deploy.py watch`, or log on again) |
| Last cycle | `P1P2P3_runCycle` 12-04 10:38-16:29, RC 0; freshness gate all OK (NAV p10 12-02); P2 audit PASS_WITH_WARNINGS (`post_20261204_142806_p2`) |
| PRODUCTION / newest DRAFT | `cartera_shock_energetico_202611_b20261115113822` / `cartera_shock_energetico_202612_b20261206020252` (built 12-06, not promoted; the 12-04 DRAFT had 11 of 30 funds not accessible at DB, report-only) |
| Backtest | since `54004c2` the PIT applies the 84-month floor; the next `3_Backtesting` recomputes the peer and score caches (cold, about 10 min) and reports the live rule (Case 2 at 25 bp: Sharpe 0.647, max DD -11.34%) |
| Autopilot | SHADOW (moves nothing) |
| Backlog not closed | re-read with the preflight (FND-0415 closed 12-04) |
| Monthly tasks | both have WakeToRun. The 12-04 09:00 draft run logged "nothing overdue" |
| Switches | `P3_CLASS_ACCESS_ENABLED` OFF (owner's order after the R6 verdict); the four of FND-0456/0458/0459 are ON since `3ac7ebe` |

**Monthly flow as delivered (12-03/04):** both monthly launchers start WSL and wait for the database (`p1p2_state.py db-up`); the draft waits on days 1-3 (RC 2) for the closed
month's prices and builds on day 4 regardless; each scheduled run ends with `p1p2_monthly_refresh.py overdue --notify` (message box; the same lines in the preflight).
Limit accepted: nothing alerts while the PC is off or a task never starts.

## 3. Open with the owner
| # | Item |
|---|---|
| 1 | FND-0325 (priority HIGH, set 12-05): its fix runs in its own session from `doc/backlog/HANDOFF_FND0325.md` |
| 2 | Sleep test still NOT run: 12-04 and 12-06 were Start > Apagar with Fast Startup ON (FND-0447 log 3670). Repeat with Start > Suspender; the TaskScheduler/Operational log is enabled since 12-07, so a missed catch-up now leaves a record |
| 2b | D1 / D2 / D3 RULED 12-08: after R6, together, after the D2 design is validated and B5 session 2 is done (FND-0489 DEFERRED). Open: does R6 involve real money in Defensiva now? If yes, the exception applies |
| 2c | FND-0488: plug in the external disk D: and run 'Fondos PG offbox copy' and 'Fondos PG backup (rotating)' once (last off-box copy 11-28) |
| 3 | Did the 12-04 "Fondos TEST" message box appear? A box from a scheduled run has never been seen (it only shows when something is overdue) |
| 4 | 12-04 cycle: report written 14:43, end line 16:29, no work logged between. Cause unverified (a click in the cmd window pausing it is one possibility) |
| 5 | 12-04 telemetry `STEP_SLOW`: P2_DISCOVER 5371 s, P2_CALC 7425 s (3646 funds recalculated). That the baseline comes from cached runs is unverified; no ticket |
| 6 | D5: criteria to stop or redesign the model, recorded on FND-0438 by **12-31**, before any R6 result is read |
| 7 | D6: data source for dead funds (FND-0436) |
| 8 | Promotion of the newest DRAFT (12-06): his decision; look at the inaccessible funds first |

Ruled, do not reopen: persistence from 84 months in both engines (now built); a missing metric scores 0; month-end timing (B3 "as recommended"); sleep, not shutdown, from day 25 to day 4.

## 4. Dated items
| When | Item |
|---|---|
| 12-25 | monthly NAV refresh window opens; FND-0448 closes on its first OK row |
| 12-31 | D5; FND-0389 returns |
| 2027-01-01..04 | first live test of the month-end wait (01-01 is a holiday) |
| 2027-01-15 | FND-0413 with 0281 and 0282; FND-0385 returns |
| about 2027-05 | R6 verdict releases the tickets still linked to FND-0438 |
| 2027-05-31 | FND-0421, 0418, 0424 |
| open | FND-0248 (owner: repoint DBeaver / Metabase), FND-0411 (re-date), FND-0239, FND-0466 (watcher auto-restart), FND-0464, FND-0468 |

## 5. Facts not to re-derive
Audit: `doc/audit/AUDIT_P3_BACKTEST_INTEGRITY_FND-0469.md`. Persistence evidence: `doc/decisiones/DECISION_SENIORITY_PENALTY_FND-0470.md`, test `e82e03b`.
- Portfolio vs costed eligible pool (2005-2025 starts, 25 bp): Sharpe 0.61 vs 0.61, no demonstrable selection skill. Realised IPC+M3 beaten in 36% of 12-month windows. Max drawdown -14.5% (cap 15%), measured under the old 54-month PIT floor.
- At 84 months (25 bp): Sharpe 0.647 vs 0.620, max drawdown -11.34% vs -14.51%, top decile retained 71.0% (log 3260).
- PIT mechanics alone score persistence from 54 months after a fund's first NAV (fourth 36-month window, step 6); the floor now holds it to the 84th observation.
- Source publishes the month-end NAV within one business day (probe `out/audit/pub_delay/`, 40/40 at T+3).
- PIT report: about 615 s cold, 112 s warm, 1.9 GB. Full receipt about 10 min (594 s on 12-04).

## 6. Pitfalls
- Test selector links by name: an import or script path reachable from `delivery_attest.py`, or a script named in `scripts/launch/lib/common.bat`, widens test selection.
  Run `tests/test_test_impact_real_tree.py` on a clean clone (the working tree has a git-ignored dated `.py` that fails one test there). Receipt failures: `out/audit/delivery_attest_last_failure.log`.
- A receipt failure may predate your change: run the failing test on a `git archive` of the previous commit (in the scratchpad; delete it after, it may hold a `.env` copy) before assuming it is yours.
- P1 modules are reachable as `core.*` and `proyecto1.core.*`; only `classify_utils` is aliased (FND-0477). `test_classify_utils_single_copy_fnd0477.py` fails if run_block's import graph loads any P1 module twice.
- Files with a date in the name are silently git-ignored (`*_2026[0-9]*`).
- Report gate codes: `BT_PIT_ENGINE`, `BT_REGIME_COVERAGE`, `BT_SAMPLE_PARITY`, `BT_TARGET`. A report failure does not undo the DRAFT.
- Inline Python with quotes breaks in PowerShell: write a script file. Bash heredocs halve backslashes.
- `close_release`: only after the commit is on `origin/master`; needs `set FONDOS_ACTOR=human:<login>` (clear it after) and a `tests_pass` condition NAMING the full sha of a PASS receipt. Re-check `gate_blockers` just before giving the line.
- A `Refs:` trailer moves an OPEN ticket to IN_PROGRESS and reopens a closed one.

## 7. Starter prompt
```
Read doc/backlog/HANDOFF_FUND_RELIABILITY.md. Run the preflight first, leave SKILL.md alone, start the WSL keepalive before database work.
First tell me: whether the sleep test (section 3, item 2) was run, and whether master is published (deploy watcher).
This session: work item 1 only (B5 session 2, plan approved 12-07). Read FND-0471 log 3673 and the B5 record first; reuse the session-1 scripts' sample and diff helpers.
Repo edits are allowed, but leave no half-edited file when a monthly task runs. Do not read the shadow comparison fields. No live write, switch flip or promotion without my order.
One full receipt at the end; if it fails, check whether the failure predates the change before fixing anything.
Stop after that item and report. Replies in English, ultra-short, decision first.
```
