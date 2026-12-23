# Package: R6 reopening and seal, ticket FND-0438

One page, rewritten in place (never amended). Source of scope: owner decisions of 2026-12-20 (reopening, then conditional approval), logged on FND-0438.
It replaces `HANDOFF_AFTER_BATCH_0B.md` (deleted; its after-cycle steps and standing orders are in sections 6 and 8).

**Exit metric.** Baseline v2 and the rebuilt DRAFT pass the GO gate and the seal is recorded, so that R6 runs on one homogeneous block of 6 calendar months:
**2027-02-01 to 2027-07-31** by default, or **2027-01-01 to 2027-06-30** if the acceleration track of section 3b meets its criterion. Time box: to 2027-01-28.
One slip only, decided by the owner at NO-GO: R6 2027-03-01 to 2027-08-31.

**Dates are maximum limits (owner, 2026-12-20, second decision).** Every date in this page is a deadline, not a waiting date: as soon as a gate closes with valid
evidence, the next task starts. Quality before calendar: advancing never skips a test, a receipt, the owner's statistical audit or an HITL gate.

## 1. Decisions (owner, 2026-12-20)
- **Reopening.** The freeze start is postponed to fix the defects that can be fixed with what is known today. It supersedes: the 12-23 code cut-off
  (`HANDOFF_AFTER_BATCH_0B.md` section 4), the January-June window of `doc/decisiones/D5_STOP_REDESIGN.md` section 6, ruling 5 of
  `out/audit/backlog_tiers_20261214/REPORT.md` (one January build) and the 12-31 calendar. D5 criteria and decision matrix (sections 3 and 4) do not change.
- **No branches, no worktrees.** Shadows keep the existing in-memory mechanism; a new arm reads a throwaway database restored from the monthly dump.
- **PRODUCTION `b20261115113822`: option (a).** It stays frozen as the historical reference; `GATE:PROMOTION_FREEZE` is not lifted. Its known defects
  (one DWS sub-fund twice, GAM IE00B3Q8M574 and Man IE00008TZ2E8 stored Investment Grade but judged High Yield, 30 to 44 % of the weight not buyable at DB)
  are an **inherited historical exception**. The zero-tolerance invariants of section 4 apply to **baseline v2 and to every R6 DRAFT**, not to PRODUCTION.
  The real keep-or-sell review of those funds is on 2027-01-15, outside the model.
- **Historical compliance.** The principle is accepted (low share of 12-month windows at the objective, drawdown contained within 15 %). The figure the
  Freeze Record ratifies is read on **baseline v2** after FND-0434, not on `jan2027_baseline` (33.5 % of windows, 18 % in Shock_Energetico, max drawdown -11.1 %).
- **FND-0464:** its P3 part is resolved by `34ef22f` (the scorer never reads a row older than its family's last evaluation; measured below). The leftover
  pruning and the report-reader guard go to a LOW ticket.
- **Scheduled tasks run unchanged** (section 3). No manual `P1P2P3_runCycle` until the seal.

## 2. Scope (closed on 2026-12-28; nothing enters after that date)
**Core (the reason for the delay):**
| Ticket | Defect | Effect on decision data |
|---|---|---|
| FND-0434 | LU3261874021 (a 2026 ISIN) carries LU0146864797's NAV back to 2002. `jan2027_baseline` holds both in 10 months (2005-10 to 2006-04, 2008-03 to 2008-06, up to 7 % together) | Historical baseline: one fund held twice. Fix: generic identical-NAV detector (no ISIN named) and exclusion from P2 and the PIT panel, plus a scan for other pairs |
| FND-0498 | Weekend rows repeating Friday's NAV inflate the zero-return share (64 funds with weekend rows in 120 days, 42 in the universe, 7 eligible, 0 held) | `short_liquidity_flag`, read by the scorer (exit-terms / liquidity) |
| FND-0454 item 6 | The fee-penalty and hysteresis shadow chains start from the last stored row of any date, so same-month rebuilds advance them | Integrity of the R6 shadow evidence |

**Seal and operations (in only while they do not threaten the 01-15 cut-off; a late one moves to Block C):** D3 + FND-0306 (value-level checksum
manifest of sealed scenarios, weights and scores, checked daily by the preflight; the current lineage hash misses in-place edits), D5 / D7 (FND-0511
B-Minimal, FND-0513 skip design; **FND-0513 is either delivered by 01-15 or explicitly deferred until after the seal**, so `scripts/launch` does not change
after the seal), FND-0500 (P1 exit writer and backfill), FND-0507 + D6 (report `generator_clean` flag; preflight version comparison).

**Privilege hardening (owner, 2026-12-22):** FND-0520 (LOW): the two auto-updatable silver views writable by `fondos_app` (`v_fund_master_label`, `v_cost_arbitration_overall`)
and the `db/pg/00_roles_schemas.sql:92` re-grant that undoes the append-only REVOKEs (`20_silver.sql:474`, `:569`, `:572`): view REVOKEs in the DDL, an owner migration,
a retroactive block that keeps the REVOKEs, a hermetic privilege checker. Code slice 12-28 to 12-31 (sealed-folder commits are allowed then, so its one `OWNER_TOOLS` line in
`shared/owner_vault.py` needs no seal exception), after FND-0517 S3, so the two do not collide on `OWNER_TOOLS` and section 9.

**Dormant-period flat NAV, investigation and disposition only (owner, 2026-12-22):** FND-0519 (MEDIUM): triage of the 144 ISINs whose >= 3-month identical monthly NAV runs
(`bronze.fund_nav_monthly`) survive the planned FND-0517 cuts (109 in the current universe, 35 outside), into dormancy, suspended NAV or stale provider pricing, read from the NAV
series and the source feed, before or with the FND-0438 baseline v2 rebuild. **No code and no metric exclusion rule is pre-committed:** any code change needs the triage findings
and the owner's go; the outcome may be an owner disposition (flag, exclude or accept) instead of a rule.

**Measured read-only on 2026-12-20:**
| Item | Result | Verdict |
|---|---|---|
| D2, FND-0464 | 0 stale rows read by the scorer on 1,558,771 stored rows (family tokens, `shared/metric_run_version.py`); no other selection path reads `fund_metrics` | P3 part resolved; pruning LOW |
| D6 | The preflight's "7" are 7 funds (2,265 rows) on 20261003, all STALE_FROZEN since 2022-02, out of the universe, no family token, never scored or held. The preflight compares the raw family token (`20261213.xxxxxxxx`) with `CALC_VERSION`: false positive | Fix the preflight comparison (in scope, small) |
| `bronze.series_benchmark` | 0 rows, never written; no production reader (seed and one backlog probe only); planned factor library, never built | Placeholder, out of scope |
| FND-0421 | Entry pair conflicts 6 in the universe (1 eligible, 0 held); exit 1 (1 eligible, 0 held). An unknown fee never wins the fee-aware choice (`fund_scorer._fee_aware_pick`) | Immaterial, out |
| FND-0455 | 12-20 eligible set: 157 twin pairs, 148 across families, 5 in the audited distinct-sub-fund allowlist; 0 allowlisted pairs touch a held fund; the 7 pairs touching held funds are classes of one sub-fund except PIMCO Income (IE00B8K7V925, held, since 2012, FAM_001681) vs Income II (IE00BDTM8703, since 2018, FAM_001682): probably two distinct sub-funds matched by the returns rule, but Income II scores 0.354 against 0.885 and would not be selected anyway | Immaterial, out (FND-0455 stays BLOCKED) |
| FND-0384 | P3 reads neither `fund_cost_schedule` nor ACI; the ticket is the register of 8 accepted residual funds | No decision effect, out |
| Credit, Defensiva | Factsheet tier already live (426 universe funds sourced `factsheet`, landed with the 12-18/19 cycles). Eligible Defensiva 228, of which **43 (19 %) Investment Grade by default**; **2 held Defensiva funds rest on a default** (ES0175414012, FR00140081Y1, 5.5 % each) | **Material. Owner decision on 12-28** (section 7) |

**Out (Block B and C):** FND-0503, 0502, 0489 D2/D3, 0158, 0437, the 5 FND-0402 improvements (unless the owner rules otherwise on the credit gap), FND-0455, 0421, 0384,
0468, 0486, 0494, 0398, 0491 (attributes selection does not read), FND-0029 and 0324 (external sources), FND-0281/0282 (own dates: decision 01-12, expiry 01-15).

## 3. Calendar
| Date | Milestone | Gate (evidence generated by script) |
|---|---|---|
| 12-21 to 12-23 | Read-only work, designs | No commit to a sealed folder |
| 12-25 20:00 | Scheduled P1+P2 cycle, unsealed reference | Cycle lock free afterwards, `P1P2_MONTHLY_REFRESH` row OK |
| 12-26 to 12-27 | After-cycle checks (section 6); STATE_MACHINES 12-26 checks | Logged on the tickets |
| **12-28** | **Scope closed** | Credit-gap ruling; final IN list |
| 12-28 to 12-31, 01-06 to 01-15 | Code slices | AST check, targeted tests, policy scanners per commit |
| 01-01 to January DRAFT (about 01-05) | **No commit to a sealed folder**; the January DRAFT builds by itself, labelled `PRE_R6` | DRAFT captured; seal check before |
| 01-08 | D4 proposal (data holds) | Owner ruling; any code by 01-15 |
| **01-15 18:00** | **Code cut-off** | Zero half-done work |
| 01-18 to 01-20 | Recovery checkpoint [HITL], consolidated rebuild, baseline v2, rebuilt DRAFT | Dumps of `fondos` and `gestion` + tag before; diff report after |
| 01-21 to 01-25 | Validation | One full receipt; owner's manual statistical audit; SQL reconciliation; restorability test |
| **01-26** | **GO / NO-GO** | Section 4 |
| **01-28** | **Seal** [HITL] | Freeze Record, tag, final dumps; `P3_PROMOTION_FREEZE` `until` = 2027-07-31 in the seal commit |
| 01-29 to 01-31 | Buffer | |
| **02-01 to 07-31** | **R6** | First row: the February DRAFT (about 02-02); review after July |

**Scheduled tasks:** `FondosP1P2MonthlyRefresh` (daily 20:00; full cycle from day 25, and daily from 01-01 while January has no DRAFT) and
`FondosP3MonthlyDraft` (daily 09:00; December is already captured; January builds on the 31-Dec close) run unchanged. The December DRAFTs and the January
DRAFT are `PRE_R6` and excluded from the R6 assessment.

**Measured run times (machine time of the rebuild block, about 5.5 h, so 01-18 to 01-20 leaves room for one full rerun):**
| Step | Measured | Source |
|---|---|---|
| Full P1+P2 cycle | 4 h 15 min (12-18: 20:25 to 00:40) | `proyecto1/log/log_P1P2_runCycle_20261218_202525.log` |
| P2 full recompute | 122 to 140 min (6 runs, 12-04 to 12-18) | `control.p2_pipeline_log` |
| PIT baseline | 1.4 min warm; 6 to 10 min cold (last 5 cold runs), 32 min worst | `out/reports/pit_backtest/*/timings.json` |
| P3 DRAFT build + report | about 7 min (12-20: build 00:14:07, report to 00:21) | `proyecto3/log/` |
| Statistical audit | p2 FULL 4.9 min mean, 9 min max (49 runs); costs under 1 min | `control.audit_run` |
| Full receipt | 11.4 to 12.5 min | `out/audit/delivery_receipts.jsonl` |
| Dump of `fondos` + `gestion` | about 1.5 min + copy to D: | `C:\data\backups\backup_rotating.log` |

Note on the run times: the 4 h 15 min of the P1+P2 cycle INCLUDE the P2 recompute (12-18: P1 part 20:25 to 22:17, P2 22:17 to about 00:33, reports to 00:40).

## 3b. Acceleration track (proposed 2026-12-20; every step needs the owner's HITL go)
**Criterion for the January 2027 DRAFT to be the first R6 row (all five, before that DRAFT is built; otherwise it stays `PRE_R6` and R6 is February to July, with no action needed):**
1. The core fixes (FND-0434, FND-0498, FND-0454 item 6) and, if approved, credit option (ii) are committed with a full receipt PASS by 2026-12-31.
2. The consolidated rebuild is done (P2 recomputed with the fixes) and baseline v2 is run and logged on FND-0438 before the January DRAFT is built (pre-registration).
3. The GO verdict of section 4 is recorded: invariants, tolerances, the owner's statistical audit, the restorability test on D:, the SQL reconciliation.
4. The seal (Freeze Record, tag, dumps) is recorded before the January DRAFT build starts, and the build's seal check finds the sealed hashes.
5. The owner's decision is logged on FND-0438 and D5 section 6 returns to 2027-01-01 to 2027-06-30 (`P3_PROMOTION_FREEZE` `until` stays 2027-06-30: no config change).

**Critical path.** The January DRAFT builds by itself on the 31-Dec close, which loads about 01-05 (`p1p2_monthly_refresh.py` close wait). Everything must be sealed before then.
| Step | Depends on | Effort | Blocks the January start? |
|---|---|---|---|
| Credit (ii) quantification, PIT overlay (section 7b), on today's data | Owner go for a read-only PIT run | 0.5 session, 2 runs of 6 to 32 min | Yes: it decides whether (ii) enters |
| FND-0434 mirror exclusion (generic identical-NAV detector, PIT panel and P2 alert) | Code go | 1.5 to 2 sessions | Yes (core) |
| FND-0498 weekend-row filter in the liquidity flag | Code go | 1 session | Yes (core) |
| FND-0454 item 6, shadow chain anchored on the previous month | Code go | 1 session | Yes (core) |
| Credit (ii) rule (section 7b) | Owner approval after the quantification | 1.5 to 2 sessions | Yes, if approved |
| Diff and evidence generator (rebuild vs reference, baseline v2 vs v1) | None | 1 session | Yes (GO needs it) |
| D3 checksum manifest of sealed rows (outside sealed folders) | None | 1 session | Yes (seal needs it) |
| FND-0507 + D6 preflight | None | 0.5 session | No |
| FND-0511 B-Minimal, FND-0513, FND-0500 | Seal scope | 1, 1, 1 sessions | No, if the seal is scoped to model files (below); else they move after R6 |
| Consolidated rebuild: P1+P2 cycle with the fixes, PIT baseline v2, rebuilt DRAFT | All code | About 5.5 h machine time | Yes |
| Validation: full receipt, owner's statistical audit (2 runs, 5 to 10 min each), restore test from D:, SQL reconciliation | Rebuild | About half a day | Yes |
| GO / NO-GO, seal | Validation | Owner decision; about 1 h | Yes |

**Status 2026-12-20 (owner go "CONDITIONAL GO-AHEAD", dated 12-21):** the three core fixes are committed, each with its own tests. Receipts: `9b4250d` full PASS; `018c1cc` and `325f1da` full FAIL on test defects only (toy schema without `fund_nav_monthly`, a bare `src` import, a cluster-wide role-DDL race in `pg_fresh_db`), fixed in `7bcee90` and `9e4a9b5`; full receipt on `9e4a9b5` PASS (10,059 passed), published. Condition 1 of the January criterion is met for the core (credit (ii) pending the owner's ruling).
| Fix | Commit | What changed | Effect, measured on live data |
|---|---|---|---|
| FND-0454 item 6 | `9b4250d` | `hysteresis_shadow._last_row`: the chain's base is the newest row of an EARLIER month (all three shadows) | Shadow measurement only |
| FND-0434 | `018c1cc` | Duplicate rule 3 (`duplicate_holdings`): identical monthly NAV on >= 36 moving month-ends = one fund, any manager or family; builder, PIT, gate. `DUPLICATE_FUND_IDENTICAL_NAV_ENABLED` | Adds 2 twin pairs (the mirror pair, LU0099730524 / LU0787086031); none held live. The defect is holding one fund twice, which the twin map stops, so no P2 exclusion was built |
| FND-0498 | `325f1da` | `shared/nav_weekend_repeat.py` in P2 `load_nav_daily` and the PIT daily chunks; `NAV_DAILY_WEEKEND_REPEAT_DROP_ENABLED`, a bundle flag of the short family | 130,427 repeated weekend rows dropped (181 genuine kept); 29 universe funds regain their short gates, 18 of them then fail one in some sub-portfolio; none held |
With passing receipts before 12-25 18:00, the 12-25 cycle recomputes the short family (variant b+); FND-0434 and FND-0454 act at build time and in the PIT, no recompute needed.
FND-0434 and FND-0454 carry a confirmed DEPENDS_ON FND-0438, so their commits cite `Refs: FND-0438` and the tickets stay BLOCKED until the owner retracts the link or FND-0438 closes.

**Independent of the 12-25 cycle (can start on the owner's go):** the code of FND-0434, FND-0498, FND-0454 item 6 and credit (ii); the diff generator; the D3 manifest; the preflight fix;
the first credit quantification. **Dependent on it:** the credit re-check, the after-cycle checks of section 6. Order of slices: FND-0434 → FND-0498 → FND-0454 item 6 → credit (ii) →
diff generator and D3 manifest → FND-0507 + D6, one full receipt per slice delivery. Commits to sealed folders start only after the owner decides between January and February (owner rule).

**Conditions that make it feasible:**
- **(a) Code closed in December (by 12-30):** code go for the core on 12-21; credit (ii) decided on the pre-cycle quantification by 12-23 (re-checked after the 12-25 cycle);
  about 7 to 8 agent sessions between 12-21 and 12-30, outside the 12-25 cycle (20:00 to about 01:00); the ops items (FND-0511, 0513, 0500) taken off the critical path.
- **(b) R6 from 2027-01-01:** (a), plus the rebuild by 12-31 [HITL], the owner available for the statistical audit on 12-31 or 01-02, D: connected on 01-02 for the restore test,
  GO / NO-GO by 01-03 and the seal by 01-04. No buffer: any failed gate moves the start to February by itself (the January DRAFT is then `PRE_R6`).
- **Variant (b+):** if the core lands with its receipts before 12-25 18:00, the scheduled 12-25 cycle performs the P2 recompute and the separate rebuild is not needed. It needs the code go on 12-21.
- **Seal scoped to model files: ADOPTED, conditional (owner, 2026-12-22).** The D3 manifest seals the model files (scoring, selection, construction, metrics, `CALC_VERSION`, switches,
  and every reader, transform or gate whose edit can change R6 portfolio or metric outputs or what gets promoted) instead of whole folders, so operational code (backup status, the
  scheduling of the monthly tasks, the backlog client, the exit writer) can still change during R6. **Condition MET 2026-12-23:** D3 built in `1a0d4061` and verified
  (full receipt PASS); the D3 manifest is the active seal (section 9) and FND-0511, FND-0513, FND-0500 are unblocked. Draft boundary: `out/audit/fnd0519_20261222/D3_BOUNDARY_DRAFT.md`. Binding rules:
  - **Schema:** root `db/pg/` is model-sealed (`00_roles_schemas.sql`, `10_bronze.sql`, `20_silver.sql`, `30_gold.sql`, `35_control.sql`, `40_matviews.sql`, `rename_map.yaml`, which
    P2 readers, `portfolio_builder` and `schema_checks` read; the FND-0517 views `silver.v_fund_nav_*_valid` read by `shared/nav_valid.py`). `db/pg_backlog/` is operational.
  - **Promotion and release gates are model-sealed:** `scripts/launch/p3_promote_scenario.py` (hard gates: promotion freeze, data suspects, lineage, duplicates, alarm watch,
    no-overlay) and `scripts/launch/release_check.py` with its launchers `FND-0246.bat` / `FND-0246_V2.bat` (it refuses a release recompute unless the switches are on).
  - **Orchestration that can bypass a gate is model-sealed:** `scripts/launch/*.bat` and `lib/*` (they carry the python invocations, their arguments and the handling of gate exit codes),
    `cycle_sequence.py`, `p1p2_state.py` (resume can skip phases), `p3_monthly_draft.py` (it selects the audit evidence run of the DRAFT). `p1p2_monthly_refresh.py` stays
    operational: it decides only when a cycle runs, and the P3 freshness and data gates (`p3_freshness_check.py`, `proyecto3/src/data_freshness.py`, `scenario_lifecycle.py`) re-check the inputs in sealed code.
  - **Audit evidence is model-sealed:** `shared/statistical_audit/*` and `scripts/audit/stat/run_statistical_audit.py`, outside the five folders, because the data gates of
    `scenario_lifecycle.py` read the latest persisted p2 audit run.
  - **`shared/owner_vault.py` stays operational** only with an explicit owner review and a `tests/test_owner_vault.py` pass for every new `OWNER_TOOLS` entry (owner scripts can still
    change tables the model reads).
  - **`shared/config.py` stays model-sealed.** No FND-0511 or FND-0513 flag or setting may be added to it.
  - **Auto-trace limit:** recomputing the `shared/` closure from Python imports (AST) catches direct imports only, not subprocess invocations (the `.bat` launchers,
    `p1_cost_recompute.py`, `p1p2_state.py`, `p3_pit_variants.py`), dynamic imports (`importlib` in `proyecto1/core/pipeline.py`, `proyecto1/blocks/restantes.py`, `__import__` in
    `cost_arbitration.py`), SQL views and functions, external config files (`proyecto3/config/scorer_params.yaml`, `db/pg/rename_map.yaml`) or environment overlays
    (`FONDOS_SCORER_PARAMS_OVERLAY`). D3 keeps an explicit static supplement list for those, in addition to the globs and the computed closure.
  - **FND-0500 scope:** the exit writer is a standalone post-P1 step that compares current membership with the last recorded event per fund; no edit to `proyecto1/core/fund_writer.py`.

## 4. GO / NO-GO (2027-01-26)
**Deterministic invariants, zero tolerance, never overridden by a statistical tolerance**, on baseline v2 and the rebuilt DRAFT: 30 funds; no sub-fund twice
(including NAV mirrors); no house above 15 %; non-EUR exposure 30 % or less; 0 % of the weight not buyable at DB; no excluded class held (exit terms, data
holds, WRONG_DOC); weights sum to 1; PIT maximum drawdown 15 % or less; sealed folder hashes, switches and `CALC_VERSION` equal to the sealed values;
`GATE:PROMOTION_FREEZE` active.

**Calibrated tolerances** (from `jan2027_baseline`: monthly turnover P25 15 %, P50 26 %, P75 38.5 %, P95 80 %; 262 monthly returns, volatility 4.73 %):
| Comparison | Threshold | Basis |
|---|---|---|
| Same code, same data | Bit-exact | Cold-restore test of 12-16 |
| Baseline v2 vs `jan2027_baseline` | Every difference attributed to an in-scope fix (FND-0434, FND-0498) or to new data; an unattributed one is NO-GO. Pre-registered warning: Sharpe more than 0.05 lower means owner review | Replay tolerance is technical precision, not sampling (sampling SE of the annual mean is about 1.0 pp) |
| Rebuilt DRAFT vs January `PRE_R6` DRAFT | 100 % of fund changes attributed; turnover above 15 % explained fund by fund; above 38.5 % NO-GO | Historical turnover dispersion |
| Historical compliance (12-month windows at the objective) | A fall of more than 4.8 pp from baseline v2's own reading is explained; any fall with the same data is a defect | Overlapping windows: about 21 independent years, one year is about 12 windows |
| Concentration, turnover | Largest house 15 % (hard); mean turnover within 2 pp of 30.4 % | Baseline |

**Restorability gate (before the seal):** a real restore, not a file check, of the off-box copy on D: into a throwaway postgres:17: the logical dumps of
`fondos` and `gestion` (row counts and the sealed-row checksums equal), and a point-in-time restore from the newest complete base on D:. The 12-19
base has no `.complete` marker on D: (off-box log 2026-12-19 23:03): it is re-copied and verified, or replaced by a newer complete base.

**Manual statistical audit [CARGA MANUAL, owner, once per gate]:**
`C:\Users\jacor\.conda\envs\des\python.exe scripts\audit\stat\run_statistical_audit.py --domain p2 --mode check --persist`, then the same with `--domain costs`.

**NO-GO** = any open material defect, a broken invariant, an unexplained shift above its threshold, or a missing receipt. The owner then chooses: the single
slip (R6 03-01 to 08-31) or a documented exception.

## 5. Shadow and recovery
- **Shadows:** the three existing streams (hysteresis, fee penalty, baseline) append one row each to `control.ingestion_log` per build and never write a
  DRAFT. Any new arm: in memory, reading a throwaway postgres:17 restored from the monthly dump, with its own `FONDOS_ENV_FILE` in the scratchpad; zero grants on the live store.
- **Recovery:** `doc/operativos/FAILOVER_CHECKLIST.md`, extended before 01-18 with the ordered checkpoints (git tag, `fondos` + `gestion` restore, `CALC_VERSION`,
  outputs) and the integrity checks after a restore.

## 6. After the 2026-12-25 cycle (read-only unless stated)
1. The cycle ended cleanly: cycle lock free, newest `P1P2_MONTHLY_REFRESH` row OK, P2 complete. If not: stop and tell the owner; never rerun the cycle.
2. Seal check against section 9.
3. FND-0325: stored `Asset_Currency` against `out/audit/fnd0325_fx_fixes/replay_changes.csv` (waiver of 12-19 for the 4 WRONG_DOC funds). Log on FND-0325.
4. Universe snapshot: `python out/audit/backlog_tiers_20261214/universe_snapshot.py after_cycle_202612`; compare with `universe_before_cycle_202612_20261215_2018.csv`; membership changes on FND-0500.
5. FND-0499 part 2 (credit tier check, `out/audit/fnd0499_c6/HANDOFF_POST_20261225.md`) and the credit-gap re-measure of section 2. Log on FND-0438.
6. Man IE00008TZ2E8 after the factsheet rule; FND-0281 / FND-0282 measured again.
7. FND-0504: the P2 report's `.gate.json` says VERIFICADO.

## 7. Open owner decisions
| Date | Decision |
|---|---|
| 12-28 at the latest | **Credit gap**: the owner leans to (ii), conditional on the measurements of section 7b; else (i) documented exception or (iii) the single slip to 03-01 |
| 12-28 at the latest | **Acceleration track** (section 3b): code in December, R6 from January, seal scoped to model files |
| With the credit decision | D4, data holds (section 7c) |
| 01-12 | FND-0281 / FND-0282 acceptances |
| 01-15 | GAM and Man: keep or sell (real holdings, outside the model) |
| 01-26 | GO / NO-GO |

### 7b. Credit option (ii): design and test plan (2026-12-20, no code before the owner's approval)
- **Facts (2026-12-20, DRAFT `b20261220001410`).** The portfolio sums to 1; Defensiva weighs 55 % with 10 funds at 10 % of the block each, so **5.5 % is of the whole portfolio**.
  The two held funds on a default are ES0175414012 (Dunas Valor Equilibrio, rank 7 in Defensiva, score 0.867) and FR00140081Y1 (Carmignac Credit 2027, rank 10, 0.842).
  Eligible Defensiva funds whose credit source is `default`: 43 Renta Fija Corto Plazo stored Investment Grade and 53 Renta Fija Flexible stored Mixed.
  The only P3 reader is the hard filter "High Yield is excluded from Defensiva" (`fund_scorer.check_hard_filters`); a default value passes it unchecked.
- **Rule proposed, P3 only, no P1 change and no data migration.** "Not confirmed" is already stored: `credit_quality_source = 'default'`. New switch, OFF until the seal:
  in Defensiva, a fund whose credit source is `default` is excluded with the reason "credit not confirmed". Two scopes for the owner: **narrow** (default AND Investment Grade: 43 funds)
  or **full** (any default: 96 funds; a default Mixed passes the High Yield filter the same way). Equilibrada and Dinamica are unchanged.
  Storing a literal "not confirmed" value in P1 and reading the KID's credit limits stay among the 5 deferred FND-0402 improvements.
- **History 2005 to 2026.** The point-in-time backtest already applies today's attributes to every past date (D5 section 6, the documented look-ahead limit, as for class
  access, exit terms and the credit tier). The rule therefore uses today's credit source on every date; no historical factsheet is needed and the 5 deferred improvements stay closed.
- **Quantification before any code (read-only, writes only under `out/`).** Two PIT runs with `--attribute-overlay`, setting `Credit_Quality = 'High Yield'` in memory for the
  narrow and the full set (an exact simulation of the exclusion, since only the Defensiva filter reads the value), with the same settings as `jan2027_baseline`; plus the same overlay on
  the live builder. Read: eligible funds, the Defensiva selection (expected: the two held funds replaced by the next confirmed candidates, LU0987193777 0.840 and LU1046547540 0.827),
  net return, volatility, Sharpe, maximum drawdown, turnover. Run once on today's data and again after the 12-25 cycle.
- **Result (2026-12-20, `out/credit_opt_ii_eval_20261220/comparison.md`; three PIT arms, same flags, weight:0.15, January switches ON; control = today's attributes).**
  **Look-ahead:** every arm applies today's credit tier and overlay to 2005-2026; the figures isolate the rule under that assumption and are not out of sample.
  | Arm | Return | Vol | Sharpe | Max DD | Defensiva eligible, mean / last |
  |---|---|---|---|---|---|
  | Control | 3.57 % | 4.76 % | 0.587 | -11.07 % | 231 / 344 |
  | Narrow (112 default IG -> HY) | 3.46 % | 4.82 % | 0.557 | -12.77 % | 203 / 300 |
  | Full (294 default -> HY) | 3.49 % | 4.75 % | 0.571 | -12.74 % | 167 / 248 |
  The whole difference is 2008 (narrow -1.68 pp, full -1.42 pp; trough 2008-09 in every arm): both scopes push out of Defensiva four short-term funds whose tier is
  only a default (DWS Float Rate Notes, UBS (Lux) Bond EUR, Invesco Euro Ultrashort, DWS Covered Bond, about 7 % each) and the replacements lost more. At the last date both
  replace ES0175414012 (narrow by LU1799936510, full by LU1748855837). Reading: "default" is not evidence of high yield; on this history (ii) costs Sharpe and drawdown in both
  scopes. Re-run after the 12-25 cycle as ordered. Side finding: LU3105996113 (a 2026-vintage ISIN) is held at 7 % in 2008 by control and full: a possible back-filled history
  that rule 3 does not catch (no identical twin stored).
- **Tests:** the filter on a pure frame (default IG excluded, confirmed IG kept, HY excluded as before, other blocks unchanged, switch OFF identical bit for bit); the PIT carries the
  source column into the score cache key; a portfolio test with no default-sourced fund in Defensiva. **Effort:** 1.5 to 2 sessions plus the two PIT runs.

### 7c. D4, data holds (proposal 2026-12-20)
- **Today:** 3 holds, all owned by FND-0402: IE00008TZ2E8 (Man, until 03-05) and IE00BDZRWZ54 / IE00BDZRXR46 (Neuberger, until 03-14). `shared/data_hold.py` caps a hold at
  90 days and a renewal is a commit to `shared/config.py`.
- **Finding:** Man is now stored High Yield from the factsheet, so the Defensiva filter already excludes it: its hold is redundant. The two Neuberger classes are still a default Investment Grade.
- **Option A (recommended, zero manual load):** if credit (ii) is approved, the rule excludes the Neuberger classes by evidence, and all three holds are deleted in the seal commit:
  no hold can lapse inside R6. Check before deleting: the overlay run shows the three funds excluded without their holds.
- **If (ii) is rejected:** the Neuberger classes have no evidence-based exclusion, so Option A falls away; Option B (or keeping the holds past the seal with a dated owner decision) applies.
- **Option B:** a standing hold class reviewed at the R6 verdict (a small change in `shared/data_hold.py` with tests, before the code cut-off).
- **Option C (not recommended):** two 90-day renewals inside R6, about 03-01 and 05-30. That is two commits to a sealed folder during the window [CARGA MANUAL], and a missed one changes the universe mid-window.

## 8. Standing orders
- No live switch flips, promotions, ticket closes, launcher runs or DDL by the agent. Owner steps: one cmd command each, full paths, never a typed password.
- Do not read the shadow comparison fields before the R6 review. Read no R6 figure.
- Backlog writes with `FONDOS_ACTOR=agent:<model>`; redact test output (`postgresql://user:***@`); long suites in the background.
- A switch change: grep the switch AND the parameter keys its reader builds, run every test naming either, then commit.
- One full receipt per slice delivery, started in the background on the slice's last commit.
- The owner handles `.claude/settings.local.json` (modified) and the root `SKILL.md` (untracked): never touch them.

## 9. Seal: the D3 manifest of the R6 model files (active since 2026-12-23); the folder hashes below are history
**Active seal (section 3b, condition met):** `scripts/gov/repo/d3_manifest.json`, digest `a64d6080b9e38bbbf98670f57ad3cacdaa4eb11051bb8944ed9311c21bbece6a`, built by `1a0d4061`
(full receipt PASS, 10,181 passed, 0 failed, digest `55bafac5e402`). 190 explicit + 95 import-closure + 1 static-supplement files; 3 operational exclusions, each with
its guard (`shared/owner_vault.py`, `shared/backlog_client.py`, `shared/backup_status.py`); `shared/env_guard.py` ruled MODEL-SEALED; `scripts/launch/p1p2_monthly_refresh.py`
sealed (owner, option 1: `build_waits` gates the DRAFT build). Check: `python scripts/gov/repo/d3_manifest.py --verify` (the pre-flight runs it as section `[7]`).
- **Regenerate** with `python scripts/gov/repo/d3_manifest.py --rebuild` in the commit that changes a sealed file, and right after FND-0517 S3 and FND-0520 land (before 01-01).
- **Unblocked under section 3b:** FND-0511 (backup scripts and `shared/backup_status.py`), FND-0500 (standalone post-P1 exit writer, no sealed-file edit), FND-0513
  (its task registration in `scripts/mnt/sched/`; its `pending --notify` edit touches the sealed `p1p2_monthly_refresh.py`, so it lands before the seal or after R6).
- A D3 `--verify` failure during a no-commit window (12-25 cycle, 01-01 to the January DRAFT) means a sealed file changed: stop and report.

**History, folder hashes** (`git rev-parse --short=12 HEAD:<folder>`; chain `0bfdcf5` (2026-12-20, after the core fixes) -> `eb99eb9` -> `730648f` -> `c759b68`, unchanged at `1a0d4061`; kept for audit, no longer the seal):
| Folder | 0bfdcf5 | eb99eb9 | 730648f | c759b68 (current) | Last change |
|---|---|---|---|---|---|
| `proyecto1` | 0ccbeec151c4 | 0ccbeec151c4 | a8c7700c5958 | a8c7700c5958 | FND-0517 S1 (`730648f`): `core/kiid_class_launch.py`, sentinel |
| `proyecto2` | 9a1a07a3a42e | 9a1a07a3a42e | 9a1a07a3a42e | 9a1a07a3a42e | FND-0498 (`325f1da`), owner go 12-21 |
| `proyecto3` | 16f31227993f | 300efe4410a2 | 300efe4410a2 | 300efe4410a2 | credit option (ii) `P3_CREDIT_DEFAULT_AS_HY` (`eb99eb9`); before: FND-0454 item 6 (`9b4250d`), FND-0434 (`018c1cc`, `7bcee90`) |
| `shared` | f1479d46bb12 | 81e0644b7acf | ffa913925df3 | f3fba5091d98 | `eb99eb9` credit rule + switch; `730648f` `isin_vintage`, `nav_valid`, source policy, `NAV_VALID_FROM_ENABLED` OFF; `c759b68` FND-0517 S2: one `OWNER_TOOLS` line, owner seal exception (FND-0517, log 4161) |
| `scripts/launch` | 6f089b7dfb37 | 6f089b7dfb37 | 6f089b7dfb37 | 6f089b7dfb37 | |

Under the D3 seal a folder hash may change with an operational edit; only the D3 check decides.
The 12-26 after-cycle steps are listed in `doc/backlog/HANDOFF_R6_1226.md`.
