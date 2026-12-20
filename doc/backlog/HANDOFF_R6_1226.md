# HANDOFF - PKG_R6_FREEZE: the checks after the 12-25 cycle (FND-0438)

Written 2026-12-20 from verified state. For the agent session that runs on **Saturday 2026-12-26**, after the scheduled 12-25 P1+P2 cycle has run (starts 20:00,
about 4 h 15 min). The canonical record is `doc/backlog/PKG_R6_FREEZE.md`; read it first (sections 3b, 6, 7b, 7c, 8, 9). This page only lists the steps.
The STATE_MACHINES checks run on the same day from `doc/backlog/HANDOFF_STATE_MACHINES_1226.md`. They are independent of this page. Do them first if 18:04 is near,
because its FND-0510 window ends at 18:04.

Paste to start: "Run doc/backlog/HANDOFF_R6_1226.md. Report in English, decision first."

## 0. Before anything
- Run the preflight: `C:\Users\jacor\.conda\envs\des\python.exe scripts/gov/repo/preflight_check.py` (skill `preflightCheck`). The expected dirty files are
  `.claude/settings.local.json` (modified) and `SKILL.md` (untracked). They belong to the owner: never touch them.
- Hold WSL open before any Postgres read: run `wsl -d Ubuntu -- bash -c "sleep infinity"` in the background, and stop that task by its id at the end.
- Backlog writes: set `FONDOS_ACTOR=agent:claude-opus-5-5` and `import shared.config` first. Use `shared.backlog_client.append_log(ap, actor, text)` for notes. The tables are
  `backlog.backlog` (`action_point_id`, `scenario_description`) and `backlog.backlog_logs` (`log_ts`, `username`, `comment`).
- Read the newest FND-0438 logs (4095 to 4102 on 12-20, plus anything newer). New owner messages there override this page.

## 1. State on 2026-12-20 (re-check before quoting)
- `master` = `origin/master` = `0bfdcf5`, or the commit of this handoff on top of it. No commit by the agent since then.
- **The core fixes are delivered.** The full receipt on `9e4a9b5` is PASS (10,059 passed, 0 failed, digest ae0a8274944e) and covers:
  - FND-0454 item 6 in `9b4250d`: the shadow chain starts from the newest row of an earlier month.
  - FND-0434 in `018c1cc`: duplicate rule 3, identical monthly NAV on at least 36 moving month-ends. Switch `DUPLICATE_FUND_IDENTICAL_NAV_ENABLED`, ON.
  - FND-0498 in `325f1da`: repeated weekend NAV rows are dropped. Switch `NAV_DAILY_WEEKEND_REPEAT_DROP_ENABLED`, ON. It is a P2 bundle flag of the `short` family.
  - The test fixes `7bcee90` and `9e4a9b5`.
  - Condition 1 of section 3b is met for the core.
- **The 12-25 cycle should recompute the `short` family** (variant b+). FND-0434 and FND-0454 act at build time and in the PIT, so they need no recompute.
- **Ticket states to leave as they are:**
  - FND-0434 and FND-0454 stay BLOCKED: they carry a confirmed DEPENDS_ON FND-0438, so their commits cited `Refs: FND-0438`.
  - FND-0464 stays BLOCKED.
  - FND-0515 stays DEFERRED (LOW, review 2027-08-02).
  - FND-0421, FND-0455 and FND-0384 are out of this package.
- **Credit option (ii) is quantified, not coded** (section 7b). Both scopes lower the Sharpe ratio and deepen the 2008 drawdown under today's credit tiers applied to 2005-2026 (look-ahead):

  | Arm | Sharpe | Max drawdown |
  |---|---|---|
  | Control | 0.587 | -11.07 % |
  | Narrow | 0.557 | -12.77 % |
  | Full | 0.571 | -12.74 % |

  The owner has not ruled yet.
- **Waiting on the owner:** the credit (ii) ruling (narrow, full or reject), the D4 path, and January versus February. Do not ask him again; report the new evidence.

## 2. Boundaries
- **Allowed:** read-only checks; writes under `out/` only; log-only notes on tickets; one docs commit (`doc/backlog/PKG_R6_FREEZE.md`, rewritten in place) with `Refs: FND-0438`.
- **Not allowed without a new owner go:**
  - any edit in `proyecto1/`, `proyecto2/`, `proyecto3/`, `shared/`, `scripts/launch/` or the DB;
  - credit (ii) code;
  - deleting any of the 3 data holds;
  - switching D5 section 6 back to January-June;
  - any seal, tag or dump;
  - promotions, live switch flips, ticket closes or status transitions;
  - a manual `P1P2P3_runCycle`;
  - branches, worktrees or extra clones.
- **PRODUCTION `b20261115113822` and `GATE:PROMOTION_FREEZE` stay untouched.** Read no R6 figure and no shadow comparison field.
- **If the cycle is still running, failed or left a lock, stop at step 3.1 and tell the owner.** Never rerun the cycle.

## 3. Steps
1. **The cycle ended cleanly** (section 6.1). Check:
   - `control.cycle_run`: the newest row has the launcher, status, rc and `git_commit`, and `git_commit` should be `0bfdcf5` or the handoff commit.
   - The newest `P1P2_MONTHLY_REFRESH` row is OK.
   - The cycle lock is free and no job is running.
   - The metrics sit on one `CALC_VERSION`.
   - The `short` family was re-evaluated: in `control.fund_metric_family_state`, the rows with family `short` have `calculated_at` on or after 12-25 for the
     active funds. The new flag enters `input_hash`; `family_token` may not move. If they were not re-evaluated, steps 3 and 6 still run, but report the miss first.
2. **Seal check** (section 9). Run `git rev-parse --short=12 HEAD:<folder>` for each sealed folder. The values must equal the hashes in section 9, which were updated on 12-20 at `0bfdcf5`.
   A difference means a sealed folder changed: stop and report.
3. **FND-0498 on the stored values.** Read the stored `short_liquidity_flag` for each ISIN in `out/audit/fnd0498_weekend_rows/flags_before_after_20261220.csv` (102 funds):
   ```
   select isin, value from fund_metrics where metric='short_liquidity_flag' and horizon='rolling_6m' and real_flag=0 and isin = any(%s)
   ```
   Compare each value with `flag_fixed`. Expected: all equal; a small drift is acceptable where the fund gained new NAV rows. Check that the 29 funds of `short_gates_after_20261220.csv`
   now have stored short gates. Log the counts (equal, drifted, missing) on FND-0498 and FND-0438.
4. **After-cycle checks of section 6, items 3 to 7**, each logged on its own ticket:
   - FND-0325 against the replay;
   - universe snapshot (membership changes on FND-0500);
   - Part 2 of FND-0499 (FND-0499 is CLOSED; only the read-only credit tier check of `out/audit/fnd0499_c6/HANDOFF_POST_20261225.md`, Part 2, against
     `out/audit/fnd0402_credit/s5/pit_overlay.json`);
   - Man IE00008TZ2E8, and FND-0281 / FND-0282 measured again (they expire on 01-15; act by 01-11);
   - the FND-0504 `.gate.json` reads VERIFICADO.
5. **Defensiva credit re-measure** (section 2, row "Credit, Defensiva"). On the new data, count the eligible Defensiva funds, how many of them rest on `credit_quality_source='default'`
   (Investment Grade and Mixed separately), and the held Defensiva funds that rest on a default. Use the newest DRAFT; 12-20 had ES0175414012 and FR00140081Y1, 5.5 % each.
   Compare with 12-20: 228 eligible, 43 default IG, 53 default Mixed, 2 held.
6. **Repeat of the credit (ii) backtests** into a new folder. Run it in the background: 3 arms, 6 to 32 min each when cold.
   ```
   D=out/credit_opt_ii_eval_20261226; mkdir -p $D
   C:/Users/jacor/.conda/envs/des/python.exe out/credit_opt_ii_eval_20261220/build_overlays.py $D
   sed "s#credit_opt_ii_eval_20261220#credit_opt_ii_eval_20261226#" out/credit_opt_ii_eval_20261220/run_arms.sh > $D/run_arms.sh
   cp out/credit_opt_ii_eval_20261220/compare_arms.py $D/
   bash $D/run_arms.sh      # wait for ALL_DONE in $D/rc.txt, then: python $D/compare_arms.py
   ```
   - `build_overlays.py` rebuilds the narrow and full sets from today's `credit_quality_source`; the sets may change with the cycle. Report the new set sizes next to 112 and 294.
   - `compare_arms.py` reads its own folder.
   - Same flags as 12-20: weight:0.15, the January switches ON, 25 bp, start 2005-01-31.
   - Put the new table beside the 12-20 table: return, volatility, Sharpe, maximum drawdown, eligible Defensiva (mean and last), the year of the gap (2008 on 12-20), and the replacements at the last date.
   - Keep the look-ahead caveat in every line you report: today's tiers are applied to 2005-2026, so the result is not out of sample.
   - Also check again the side finding LU3105996113: a 2026-vintage ISIN held at 7 % in 2008. Is it a back-filled history that rule 3 cannot see? Report it; do not fix it.
7. **D4 equivalence check, read-only, BEFORE anyone proposes deleting a hold.** Build one table, one row per hold ISIN (`shared.config.P3_DATA_HOLDS`):

   | ISIN | Hold reason (as recorded) | Stored credit and source now | Excluded without the hold? By which rule, in which sub-portfolios | Original reason left uncovered? |
   |---|---|---|---|---|
   | IE00008TZ2E8 (Man) | IG nature/name-derived; factsheet 81 % HY | expected High Yield, factsheet | Defensiva: the HY hard filter | see below |
   | IE00BDZRWZ54 (Neuberger) | IG default; 49 % HY in the rated part | expected IG, default | only under credit (ii), Defensiva | see below |
   | IE00BDZRXR46 (Neuberger) | same | same | same | see below |

   - Produce the "excluded without the hold" column with the live scorer's `check_hard_filters` on a frame with the hold removed in memory. Under (ii), use the narrow or full overlay of step 6. Never edit config.
   - **Known gap to state plainly:** a hold excludes a fund from EVERY sub-portfolio, but the HY filter and the (ii) rule act only in Defensiva. Once a hold is deleted, the fund can enter
     Equilibrada or Dinamica. So for each ISIN, also report whether it is eligible there and where it would rank in the newest scoring.
   - The holds were about credit quality, which only Defensiva reads. If they are eligible elsewhere, the owner decides whether that is acceptable.
   - Do not call the holds equivalent unless every row is covered in every sub-portfolio, or the owner accepts the exposure in writing.
   - If (ii) is rejected, the Neuberger rows stay uncovered and Option A of section 7c falls away.
8. **Record.** Rewrite in place:
   - section 6 of `PKG_R6_FREEZE.md` with the results (one line each);
   - section 7b with the 12-26 credit table;
   - section 7c with the D4 table.

   Commit with `Refs: FND-0438` in the last paragraph, next to `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`, message via `-F`; stage only that file.
   Before committing, check the policy scanners only if you touched a `.py` in the repo (you should not have). Log a summary on FND-0438. Update the memory entry
   `project_r6_freeze_phase0_20261220.md`.

## 4. Report to the owner (decision first, English, ultra-short)
1. Did the cycle end cleanly, and is the seal check equal?
2. Credit (ii) on the new data: narrow / full / control, with the look-ahead caveat. Put his pending ruling first. The 12-28 deadline for scope and credit still holds (section 7).
3. D4 table and the sub-portfolio gap. Ask him to choose Option A, B or keep-past-seal, depending on the credit ruling.
4. January versus February. State which of the five conditions of section 3b are met. Condition 1 is met for the core and is pending for (ii). Conditions 2 to 5 need his go:
   - the rebuild or baseline v2;
   - GO / NO-GO and the statistical audit he runs himself;
   - the seal before the January DRAFT (about 01-05).

   Without them, February is the automatic fallback and needs no action.
5. Anything found in steps 3 to 5 that needs a ticket. Prefer widening an existing ticket. Run `backlog_links.py --new` first.

Next slices (only on the owner's go, section 3b order): credit (ii) rule if approved → diff and evidence generator → D3 checksum manifest (model files only) → FND-0507 + D6 preflight.
No commit to a sealed folder from 01-01 until the January DRAFT is captured.
