# Handoff: FND-0495, finish the exit-terms data step, then prepare the January decision

Written 2026-12-13. Prompt to paste in the new session:

> Continue from `doc/backlog/HANDOFF_FND0495_ACTIVATION.md`. Run the pre-flight, do section 3, then stop and report. Do not switch any rule ON.

## 1. State (re-check before quoting)
- Code: `b3922a6` on `master`, full receipt PASS (9,900 tests). `P3_EXIT_TERMS_ENABLED = False`.
- Rule: a fund is ineligible in every sub-portfolio when its KID says ELTIF or no redemption, or when dealing interval + notice is at least 10 business days. A silent KID, or one older than 3 years, only
  warns. The reference is `shared/exit_terms.py` and the Exit terms paragraph of `proyecto3/AGENTS.md`.
- Owner authorised on 2026-12-13: the migration and the backfill. **Not authorised: the activation.**
- The migration needs the owner database login, which exists only at the owner's own console. An agent session gets exit code 2 from it. Do not look for another way: the owner runs it.
- Evidence (git-ignored): `out/audit/fnd0495_shadow_20261213/`, with `REPORT.md`, the CSV files, `backfill_exit_terms.py` and `FM_before_mig.pkl` (`fund_master` before the migration: 3,775 rows, 69 columns).

## 2. Owner command (cmd.exe, one line, about one minute)
```
cd /d C:\desarrollo\fondos && C:\Users\jacor\.conda\envs\des\python.exe scripts\mig\fondos\migrate_fund_master_kid_exit_terms.py --apply && C:\Users\jacor\.conda\envs\des\python.exe out\audit\fnd0495_shadow_20261213\backfill_exit_terms.py --apply
```
Expected: `APPLIED: ...`, then `rows 3775 -> 3775; other columns changed: none; wrong: 0; unexpected: 0` and `RESULT: PASS`. Both parts can be run again safely. Run them together: between the two, the
report's warning block cannot read the terms and prints an error line.

## 3. What the session does
1. Pre-flight: `C:\Users\jacor\.conda\envs\des\python.exe scripts/gov/repo/preflight_check.py`. `.claude/settings.local.json` and `SKILL.md` are not yours.
2. Check whether the three columns exist and are filled:
   - columns absent: give the owner the command of section 2 and wait;
   - present but empty: run `backfill_exit_terms.py --apply` (authorised; it uses the normal pipeline login and downloads nothing);
   - filled: go on.
3. Expected on the data of 2026-12-13: 2,937 funds filled, 2,766 `Stated`, 163 `Not_Stated`, 8 `ELTIF`. Compare `fund_master` with `FM_before_mig.pkl`: only the three new columns may differ, unless a
   P1 pass ran in between.
4. Run `scripts/audit/p3/exit_terms_switch_diff.py --out out/audit/fnd0495_shadow_20261213` (read-only). All checks must pass, including C5 (stored columns equal the reader), which could not run before
   the migration. Expected: 10 ISINs excluded, 240 warnings; eligible funds 947 -> 943 with class access OFF and 815 -> 813 with it ON.
5. Print the report warnings of the PRODUCTION and the newest DRAFT scenario with `proyecto3/src/report_warnings.py` (`collect` + `warning_lines`, read-only). GAM IE00B3Q8M574 must appear as a fund the
   rule would exclude, marked as informative because the rule is OFF.
6. Log the result in FND-0495 (`shared.backlog_client.append_log`, `FONDOS_ACTOR` set to your model). Stop and report.

## 4. Next decision, for the owner
Activation for the January 2027 build (scheduled about 2027-01-02): GO only before that build; if it is missed, the rule stays OFF until 2027-07-01. Never during R6 (January to June 2027).
- The owner's fixed order puts the January backtest comparison first, with this rule as one scenario: session 3 of `PKG_P3_JANUARY_MODEL.md`. Still missing for it, per that page: command-line overrides for
  the three A switches and the fee columns in the point-in-time inputs. This rule needs the same kind of override.
- The backtest applies today's exit terms at every past date. It describes impact; the rule stands on principle, not on backtest results.
- The switch itself is one line in `shared/config.py`, with one full receipt, together with the other January switches.
- The December DRAFT rebuild comes last, with `--no-shadow` (FND-0438 log 3772).

## 5. Limits that stay
PRODUCTION is frozen until 2027-06-30. FND-0438 stays open. FND-0495 stays open until the activation decision. FND-0496 (silent KIDs, and the 91 funds with a KID older than 3 years), FND-0497 and FND-0498
do not block the activation.
