# Handoff: FND-0495, exit-terms data step done; prepare the January decision

**DONE 2026-12-13: the comparison ran and the owner ordered the rule ON with the other January switches. Current state: `PKG_P3_JANUARY_MODEL.md`. The rest of this page is the state before that order.**

Written 2026-12-13, rewritten the same day after the migration and the backfill. Prompt to paste in the new session:

> Start session 3 of `doc/backlog/PKG_P3_JANUARY_MODEL.md` with `doc/backlog/HANDOFF_FND0495_ACTIVATION.md`. Run the pre-flight, present the plan of the January backtest comparison, with the exit-terms
> rule as one scenario, and wait for my approval. Do not switch any rule ON.

## 1. State (re-check before quoting)
- Code: `b3922a6` on `master`, full receipt PASS (9,900 tests). `P3_EXIT_TERMS_ENABLED = False`.
- Rule: a fund is ineligible in every sub-portfolio when its KID says ELTIF or no redemption, or when dealing interval + notice is at least 10 business days. A silent KID, or one older than 3 years, only
  warns. The reference is `shared/exit_terms.py` and the Exit terms paragraph of `proyecto3/AGENTS.md`.
- The migration (run by the owner) and the backfill are **applied and verified** on 2026-12-13. **The activation is not authorised.**
- Evidence (git-ignored): `out/audit/fnd0495_shadow_20261213/`, with `REPORT.md`, the CSV files, `backfill_exit_terms.py` and `FM_before_mig.pkl` (`fund_master` before the migration: 3,775 rows, 69 columns).

## 2. Verified on the live database, 2026-12-13
- `fund_master`: 3,775 rows, three new columns, the other 69 columns identical to the copy taken before. 2,937 funds filled: 2,766 `Stated`, 163 `Not_Stated`, 8 `ELTIF`.
- `scripts/audit/p3/exit_terms_switch_diff.py`: all nine checks pass, including stored columns = the reader's output. The rule would exclude 10 ISINs and leave 240 with a warning; eligible funds
  947 -> 943 with class access OFF, 815 -> 813 with it ON. GAM IE00B3Q8M574 leaves the portfolio in both.
- The report warnings read the new columns and mark them as informative while the rule is OFF: 4 funds in PRODUCTION, 5 in the December DRAFT.
- From now on every factsheet sync refreshes the three columns by itself.

## 3. Next decision, for the owner
Activation for the January 2027 build (scheduled about 2027-01-02): GO only before that build; if it is missed, the rule stays OFF until 2027-07-01. Never during R6 (January to June 2027).
- The owner's fixed order puts the January backtest comparison first, with this rule as one scenario: session 3 of `PKG_P3_JANUARY_MODEL.md`. Still missing for it, per that page: command-line overrides for
  the three A switches and the fee columns in the point-in-time inputs. This rule needs the same kind of override.
- The backtest applies today's exit terms at every past date. It describes impact; the rule stands on principle, not on backtest results.
- The switch itself is one line in `shared/config.py`, with one full receipt, together with the other January switches.
- The December DRAFT rebuild comes last, with `--no-shadow` (FND-0438 log 3772).

## 4. Limits that stay
PRODUCTION is frozen until 2027-06-30. FND-0438 stays open. FND-0495 stays open until the activation decision. FND-0496 (silent KIDs, and the 91 funds with a KID older than 3 years), FND-0497 and FND-0498
do not block the activation.
