# Handoff: FND-0442 Phase 2 judged (2b not viable, 2a FAILED holdout A, nothing ships), owner decisions pending; FND-0484 close-out (Geography M1 left)

One page, rewritten in place. Last rewritten 2026-12-07 after holdout A was measured (log 3646, decision record c0e3dcc).

Phase 2 of FND-0442 has ended without a switch:
- 2b (factsheet tier) was ruled not viable by the owner (log 3643). Calibration found no T_region in any group.
- 2a (KIID benchmark guard) failed gate 2 on holdout A. Per PREREG section 7 it stays OFF.

The package's exit metric is not met. What happens next to FND-0442 part (3) is the owner's decision. FND-0484's last item, the Geography M1, is still open.

The owner's directives of 2026-12-06 stand (FND-0484 log 3576):
- every new check ships OFF;
- one full receipt per session, at its end;
- FND-0484 keeps its own 3-session time box and its own exit metric.

Paste the block below as the session's first message.

```
Continue after FND-0442 Phase 2 was judged (2a FAILED holdout A, 2b not viable: no switch ships). First collect the owner's decisions, then close out FND-0484 (Geography M1). Contract: doc/reglas/NORMAS_FUENTES_EVIDENCIA.md + shared/source_policy.py.

START
- Preflight: python scripts/gov/repo/preflight_check.py --mine <files>.
  - .claude/settings.local.json and SKILL.md belong to another session: never touch them.
- Verify the receipts:
  - delivery_attest.py --verify <full sha of 366bceb>: the last code commit (audit tool + tests; it covers 3bbd011). The run was started at the end of the last session.
  - delivery_attest.py --verify <full sha of c0e3dcc>: docs_only receipt, PASSED.
  - The previous full receipt was 27d2de4, PASS (9,400).
  - If the 366bceb receipt is missing or died with the session, run ONE receipt in the background: --head <sha of 366bceb>.
  - If it FAILS, re-run only the failing file, fix, commit.
  - A stale out/audit/delivery_attest.lock with a dead PID blocks receipts for 4 h (FND-0485). Check the PID before removing it.
- Read:
  - doc/audit/GEO_KIID_GLOBAL_FND-0442.md: "State" and the Phase 2 bullets from "Owner ruling (log 3643)" on;
  - doc/decisiones/PREREG_FND-0442.md: sections 7 and 10;
  - FND-0442 logs 3643-3646;
  - doc/audit/SOURCE_M1_FND-0484.md: status table, owner actions.
- Ask the owner, in ONE AskUserQuestion. Nothing on FND-0442 moves until he answers.
  Q1. FND-0442 part (3):
      (a) close it REJECTED: both switches failed their pre-registered gates (recommended);
      (b) order a new study: this needs a NEW pre-registration first. Holdout B and reserve B stay sealed for it: never read them.
  Q2. Should the 3 Emerging-mandate funds stored Global/Mixed get a ticket?
      This is a pre-existing Development_Status defect, found on holdout A. It is logged only (log 3646).
      If yes: open it via backlog_links.py --new, then shared.backlog_client.open_ticket, with a probe.
      Find the funds with a fresh read-only query, not from holdout A's per-fund outcomes (the tool keeps those unprinted).
  Q3. Go on with FND-0484 Geography M1 now? (recommended)
- Closing a ticket: the owner runs close_release. The agent never does.
  Recheck gate_blockers == [] after the last push, and give him the exact cmd line:
  set FONDOS_ACTOR=human:<login>; dry run first; check with --help.

STATE (verified 2026-12-07; re-verify)
- FND-0442 (IN_PROGRESS) Phase 2, final.
  - 2b NOT VIABLE (owner, log 3643; PREREG fc84682):
    - GEO_FACTSHEET_TIER_ENABLED stays OFF for good;
    - no threshold is written;
    - the factsheet CHECK DDL is no longer needed;
    - holdout B and reserve B are sealed FOR GOOD: the tool refuses them even after the freeze (3bbd011).
  - 2a was frozen at 3b8eac5 (code 3bbd011; classify_utils blob 223df41a; GEO_KIID_BENCHMARK_GUARD_ENABLED = False).
  - Holdout A opened at the floor the owner ruled (log 3645, PREREG 8599588, floor pinned 366bceb):
    - n_changed 44 over holdout 125 + reserve 77;
    - 202 funds (386e507);
    - labelled blind BEFORE measuring (049c3d6): 189 global, 7 emerging, 6 not_stated.
  - Gates (--stage measure --set holdout_a; all changed sources are in G1):
    - gate 1: 0 wrong named regions or Emerging, PASS;
    - gate 2: 33 of 44 right, Wilson lower 0.630, exact 0.620, FAIL;
    - gate 3 (reported only): 157 of 158 values that stay kiid are right.
  - The 11 errors, by cause:
    - 5 kiid->default: the KIID states a worldwide mandate and the guard drops that evidence;
    - 3 kiid->name: the KIID says nothing about geography;
    - 3 Emerging-mandate funds stored Global/Mixed: wrong before and after the switch. Without them it is 33 of 41, still a FAIL.
  - VERDICT: 2a stays OFF. The replay (diff_step2a_only.csv) and the live pass have nothing to cover. Exit metric not met.
  - Side finding (logged 3641): 28 of 59 weak FND-0441 holdout not_stated labels were wrong (label_corrections.csv, e542617).
  - Calibration inputs that remain usable (2b was off in every group):
    - T_em equity 0.344 (recall 16 of 16 emerging);
    - T_em bonds 0.9816;
    - T_em mixed: none.
    - Global-mandate funds routinely hold 92-100 % in one region, so the factsheet cannot separate a regional mandate from a concentrated global one.
- FND-0484 (IN_PROGRESS):
  - 10 of 12 policies are built, all ON by owner order:
    - FX trio: FCY, HDG; ACY silent and uncalibrated, blocked by the FND-0325 defect (log 3577);
    - CQ;
    - SRRI 2+ steps;
    - OGC 0.10;
    - NAT 0.75;
    - FEE, on any excess;
    - SECT 0.9;
    - IFOC 0.9 (EXC-IFOC-BROAD);
    - ACC 0.5.
  - NORM-021 is RETIRED (log 3628, b315e83).
  - LEFT: the Geography M1 (GEO_SRC_DIVERGENCE).
    - With 2b not viable, its input is the Emerging-share signal only: the factsheet's Emerging share against the stored Development_Status.
    - Per log 3643 it is INFO only and never writes a value.
    - Thresholds come from the calibration above (equity 0.344; bonds 0.9816; mixed none, so mixed is silent).
    - Build it OFF; calibrate its INFO count on real data; the owner flips it.
  - The divergence history is ingestion_log, step SOURCE_M1, a key=value record (divergence.parse_record). No DDL.
  - Check the record's session count against the 3-session box before starting. An overrun means stop and report.

SEQUENCE
1. Owner decisions Q1-Q3 (above). Log each ruling on its ticket.
2. Q1 (a): record the closure reason in the FND-0442 decision record (one page, in place) and give the owner the close_release line.
   Q1 (b): STOP. Draft the new pre-registration for the owner; build nothing before it is committed.
3. Q3 yes (Refs: FND-0484), the Geography M1:
   - trace consumers first (Data_Quality_Flag rank, fund_family_builder, shared/p1_quality.py excludes INFO, p1p2_cycle_report counts codes);
   - build it OFF behind a literal-named switch;
   - measure its INFO count read-only;
   - write it to doc/audit/SOURCE_M1_FND-0484.md;
   - the owner flips it.
   - Then measure FND-0484's exit metric and close on recorded evidence.
4. Rewrite this handoff in place at the end; ONE full receipt on the last code commit.
   A receipt on a docs-only HEAD does not cover code commits that were already published: check with --verify.

STANDING ORDERS
- FONDOS_ACTOR=agent:claude-opus-5-5.
  - Load .env with shared.config.load_env_file in a script.
  - Write only through shared.backlog_client: append_log, open_ticket, transition.
- Each commit cites ONE ticket: Refs/Closes in the LAST paragraph, with Co-Authored-By.
- Without the owner's explicit order the agent never flips a switch and never writes live.
- The agent never at all applies DDL, runs close_release, starts a .bat cycle or touches the watcher.
- Between commits: AST, the targeted tests, POLICY_TESTS (shared/delivery_receipt.py) and the touched area's tests.
- ONE full receipt per slice, in the background.
- Read switches with a LITERAL getattr name (a computed name makes shared/test_impact treat config as read whole: a5ed217).
- PREREG discipline:
  - amend section 10 FIRST, in its own commit, before any code or label change a ruling needs;
  - never read sealed sets (holdout B, reserve B);
  - holdout A's per-fund outcomes are not printed (the tool suppresses them).
- Labels and quotes: plain ASCII, no ';' inside a quote (the files are ';'-separated).
- Reports: English, ultra-short, decision first.
```
