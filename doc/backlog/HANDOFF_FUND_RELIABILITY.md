# Handoff: fund-system reliability, state of 2026-12-08 (afternoon)

Rewrite this page in place, never amend it.

## 0. What the next session does
**One package per session, in this order** (recommended order; the owner may change it).

| # | Work | Why now | Done when |
|---|---|---|---|
| 1 | **Finish FND-0489 D1** (code done `73397ea`, switch OFF): the owner's flip (section 0.1), then he runs the recompute and the DRAFT build; the agent then reads the selection diff (Defensiva first) and writes the FND-0438 log line with the first affected scenario | real capital in Defensiva; the owner holds new Defensiva capital until the corrected DRAFT is built and reviewed | flip committed with its own full receipt; recompute + DRAFT RC 0; diff recorded on FND-0489 and in `AUDIT_B5_INTEGRITY_SWEEP.md` |
| 2 | **B5 session 2** (FND-0471), only AFTER item 1 is deployed and verified, on the new `CALC_VERSION`: the four control blocks in section 0.2 plus the pending rows of `AUDIT_B5_INTEGRITY_SWEEP.md` section 1, then ONE full receipt | owner order 12-08 | every cell PASS / DEFECT / NOT TESTABLE with rerunnable evidence; the four gates of 0.2 PASS or a ticket per defect |
| 3 | B6, B7 | plan calendar | see the plan |

### 0.1 D1: delivered and what is left (owner 12-08: scope A, plan approved)
- **Delivered `73397ea`** (published): `shared/risk_free.py` = the mean monthly deposit rate over the window's return months (first+1 .. last), one helper for
  P2 horizons (`rolling_stats.horizon_rf_rate` in `_process_horizon`), the P2 rolling series, the PIT expanding and trailing windows (in the PIT risk cache key)
  and the clean-room `shadow_reconciliation`. Switch `SHARPE_RF_PERIOD_MEAN_ENABLED` = **False** (a P2 bundle flag, families risk + rolling; OFF changes no
  fingerprint). Evidence in `AUDIT_B5_INTEGRITY_SWEEP.md` D1. Full receipt: see section 2.
- **The flip was refused to the agent** (switch change, classifier). It is two lines: `shared/config.py` `SHARPE_RF_PERIOD_MEAN_ENABLED: bool = True` and
  `proyecto2/src/pipeline/run_pipeline.py` `CALC_VERSION = "20261208"` (and the `"20261116"` in root `AGENTS.md`). The non-pg suite was already run with the
  switch forced ON (all pass bar one hook test that only fails outside the hermetic run). The flip commit needs its own full receipt BEFORE the recompute.
- **Owner lines after the flip** (cmd.exe): `cd /d C:\desarrollo\fondos` then `scripts\launch\P2P3_runCycle.bat --no-discover --force` (pure recompute + DRAFT
  + POST audit + report; data were refreshed 12-04/12-06; about 2-4 h). Promotion stays his decision.
- Predicted (FND-0489 log 3680, builder replica): D1 replaces 4 of 10 PRODUCTION Defensiva funds (LU0474963815, LU1873128927, LU0987193777, LU2095450123),
  5 of 10 of the newest DRAFT (also FR00140081Y1); joining FR0000978371, LU0099730524, IE00B138GV00, IE00B905SX62, ES0175414012. D2 and D3 stay on FND-0489 after R6.

### 0.2 B5 session 2: owner's mandatory controls (2026-12-08; run only after D1 is deployed and verified)
1. **Look-ahead (strict PIT):** macro inputs filtered by publication date, not period end; flash values overwritten in place (vintage exposure measured, a
   conservative lag floor if no vintages); forward-fill with an explicit staleness cap, never interpolated; rolling / expanding macro regressions (transforms,
   standardisation, betas, R2) use only observations <= t - lag, no full-sample centring; young-fund fallback uses pre-cutoff data only; EUR conversion by
   share-class currency, hedged classes not converted twice, holiday carry-forward backward only; non-EUR crosses scanned for 0 / NULL / holiday spikes;
   retired funds eligible before retirement only. **Gate:** extend the 2019-12 / 2024-06 truncation test through FX-adjusted NAVs, macro features, betas,
   composite scores and the final P3 selections and weights: any diff > 1e-15 fails. A leak is fixed in a shared causal helper with a cut-off-invariance
   test and a before / after count for Defensiva, Equilibrada, Dinamica.
2. **P2 vs P3 consistency:** diff the two engines on rf and Sharpe / Sortino windows (post-D1; `regime_returns` still uses the flat 4 %), eligibility filters
   (nature, class, investor type, minimum investment from `silver.fund_distributor_terms` / KIID, young funds), FX source and missing data, macro lags /
   lookbacks / shrinkage, winsorisation, NULL handling, normalisation. **Gate:** both engines on 2019-12, 2024-06 and the latest date over one universe:
   eligible sets, sub-metrics and composite scores agree to 1e-12 (1e-15 where deterministic), or the difference is unified or documented as a boundary.
3. **The 9/10 Equilibrada gap:** builder and the session-1 simulator on the newest DRAFT's inputs, dumping stage A (eligible set), B (sub-metrics and
   composite per ISIN), C (tie-break order: an explicit deterministic tie-breaker such as ISIN ASC), D (constraints: weight bounds, nature quotas, 15 %
   drawdown cap, return band, turnover). **Gate:** name the 2 diverging ISINs, the stage and the root cause; patch the inconsistent rule; 10/10 in all three
   sub-portfolios (Dinamica's 6/10 is the duplicate-twin rule the replica lacks: part of this gate).
4. **Closure:** remaining report sheets match `gold` (FX denominators, no stale cache); a new HIGH defect: classify its effect on the three sub-portfolios,
   ticket it, and pause before touching frozen R6 code unless authorised; ONE full receipt; update the audit record and this page.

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
| Git | `73397ea` (FND-0489 D1, switch OFF) published 12-08; the deploy watcher is UP again (started 12-08 07:56). Full receipt of `73397ea`: PASS, 9,434 passed / 0 failed (digest dee47c3f74f3). Logs: FND-0489 3689, FND-0438 freeze exception 3690 |
| FND-0489 | IN_PROGRESS (12-08, scope A); collision pair with FND-0471 decided RELATED (adjudication 105) |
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
| 1 | FND-0325 (priority HIGH, set 12-05): S1-S6 done 12-08 (c08c1bb), both switches OFF; flip preconditions (hedge-token Hedging_Policy defect, 25 classes; PRODUCTION 33.5 % real non-EUR) in `doc/backlog/HANDOFF_FND0325.md` section 3 |
| 2 | Sleep test still NOT run: 12-04 and 12-06 were Start > Apagar with Fast Startup ON (FND-0447 log 3670); since then only a 3-second suspend (12-07 21:23) and Fast Startup boots (BootType 0x1, 12-07 18:12 and 12-08 07:54). Repeat with Start > Suspender over a scheduled task time; the TaskScheduler/Operational log is enabled since 12-07 |
| 2b | D1 flip (section 0.1): his order, then the recompute and DRAFT lines |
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
First tell me: whether master is published (deploy watcher) and whether the sleep test (section 3, item 2) was run.
This session: work item 1 only (finish FND-0489 D1, section 0.1). State first: is SHARPE_RF_PERIOD_MEAN_ENABLED ON and CALC_VERSION 20261208
committed with a passing full receipt, and did my P2P3 recompute + DRAFT build end RC 0? Then read the DRAFT's selection diff against PRODUCTION
(Defensiva first), record it on FND-0489 and in doc/audit/AUDIT_B5_INTEGRITY_SWEEP.md, and log the first affected scenario on FND-0438.
Do not read the shadow comparison fields. No live write, switch flip or promotion without my order.
Stop after that item and report. B5 session 2 (section 0.2) is the next session. Replies in English, ultra-short, decision first.
```
