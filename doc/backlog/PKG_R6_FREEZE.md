# Package: R6 reopening and seal, ticket FND-0438

One page, rewritten in place (never amended). Source of scope: owner decisions of 2026-12-20 (reopening, then conditional approval), logged on FND-0438.
It replaces `HANDOFF_AFTER_BATCH_0B.md` (deleted; its after-cycle steps and standing orders are in sections 6 and 8).

**Exit metric.** Baseline v2 and the rebuilt DRAFT pass the GO gate of 2027-01-26 and the seal is recorded on 2027-01-28, so that R6 runs on one homogeneous block
from **2027-02-01 to 2027-07-31** (6 calendar months). Time box: to 2027-01-28. One slip only, decided by the owner at NO-GO: R6 2027-03-01 to 2027-08-31.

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

**Measured read-only on 2026-12-20:**
| Item | Result | Verdict |
|---|---|---|
| D2, FND-0464 | 0 stale rows read by the scorer on 1,558,771 stored rows (family tokens, `shared/metric_run_version.py`); no other selection path reads `fund_metrics` | P3 part resolved; pruning LOW |
| D6 | The preflight's "7" are 7 funds (2,265 rows) on 20261003, all STALE_FROZEN since 2022-02, out of the universe, no family token, never scored or held. The preflight compares the raw family token (`20261213.xxxxxxxx`) with `CALC_VERSION`: false positive | Fix the preflight comparison (in scope, small) |
| `bronze.series_benchmark` | 0 rows, never written; no production reader (seed and one backlog probe only); planned factor library, never built | Placeholder, out of scope |
| FND-0421 | Entry pair conflicts 6 in the universe (1 eligible, 0 held); exit 1 (1 eligible, 0 held). An unknown fee never wins the fee-aware choice (`fund_scorer._fee_aware_pick`) | Immaterial, out |
| FND-0455 | 12-20 eligible set: 157 twin pairs, 148 across families, 5 in the audited distinct-sub-fund allowlist; 0 allowlisted pairs touch a held fund; the 7 pairs touching held funds are classes of one sub-fund (PIMCO Income vs Income II the only doubtful one) | Immaterial, out |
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
| 12-28 | **Credit gap** (43 eligible Defensiva funds and 2 held on a default Investment Grade): (i) documented exception, (ii) a fix that fits before 01-15 (store "not confirmed" instead of the default, with an explicit P3 treatment of an unconfirmed grade), or (iii) the single slip to 03-01 |
| 01-08 | D4, data holds: a standing hold class reviewed at the R6 verdict, or a 90-day renewal plan; zero universe changes inside R6 either way |
| 01-12 | FND-0281 / FND-0282 acceptances |
| 01-15 | GAM and Man: keep or sell (real holdings, outside the model) |
| 01-26 | GO / NO-GO |

## 8. Standing orders
- No live switch flips, promotions, ticket closes, launcher runs or DDL by the agent. Owner steps: one cmd command each, full paths, never a typed password.
- Do not read the shadow comparison fields before the R6 review. Read no R6 figure.
- Backlog writes with `FONDOS_ACTOR=agent:<model>`; redact test output (`postgresql://user:***@`); long suites in the background.
- A switch change: grep the switch AND the parameter keys its reader builds, run every test naming either, then commit.
- One full receipt per slice delivery, started in the background on the slice's last commit.
- The owner handles `.claude/settings.local.json` (modified) and the root `SKILL.md` (untracked): never touch them.

## 9. Sealed folders (reference until the seal; `git rev-parse --short=12 HEAD:<folder>` on 2026-12-20, HEAD `36e9284`)
| Folder | Hash | Last change |
|---|---|---|
| `proyecto1` | 0ccbeec151c4 | |
| `proyecto2` | 14db6a476ba8 | FND-0501 (`3eac1f1`, `4144289`), owner-approved |
| `proyecto3` | 03a67a150a4e | |
| `shared` | 131a5bfaaa33 | FND-0510 (`603fdaa`, `shared/backlog_client.py` only) |
| `scripts/launch` | 6f089b7dfb37 | |

A hash that changes during a no-commit window (12-25 cycle, 01-01 to the January DRAFT) means a sealed folder changed: stop and report.
