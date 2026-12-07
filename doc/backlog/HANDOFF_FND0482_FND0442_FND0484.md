# Handoff: FND-0442 CLOSED (part 3 REJECTED), FND-0484 delivered (Geography M1 ON, ACY waived); package finished

One page, rewritten in place. Last rewritten 2026-12-07 at the end of FND-0484 session 3 (of 3).

This package is finished. Nothing in it is left for an agent; one owner action remains (the FND-0484 close line).

- **FND-0442: CLOSED REJECTED** 2026-12-07 (owner rulings, logs 3647 and 3660; record `doc/audit/GEO_KIID_GLOBAL_FND-0442.md`, 9ea434e).
  - Part (3): 2a failed holdout A gate 2 (33 of 44, Wilson lower 0.630); 2b not viable. Both switches stay OFF.
  - A later guard study needs a NEW pre-registration. Holdout B and reserve B stay sealed: never read them.
  - Parts (1) and (2) moved to **FND-0487** (LOW, DEFERRED, review 2027-03-01).
- **FND-0486** (OPEN, LOW): emerging-markets funds stored `Global/Mixed` (abbreviated EM names; about 16 confirmed by the Geography M1).
  Fix in `classify_utils.derive_development_status` (P#7, R-2, R-5), measured old-vs-new over the universe. Not started.
- **FND-0484: delivered**, exit metric met with a waiver (record `doc/audit/SOURCE_M1_FND-0484.md`).
  - Slice 10, Geography M1, built in 4e26830 and switched ON by owner order (log 3659) in the `Closes: FND-0484` commit.
    About 27 INFO `GEO_SRC_DIVERGENCE` rows per P1 pass; it never writes a value.
  - That commit also whitelists `Development_Status` in `core/_db_utils._EFF_FIELDS_WHITELIST`. Without it, every fund of a pass would have raised
    `KeyError` once the switch was ON. A test now guards every `eff.get("...")` literal in pipeline.py.
  - Full receipt on a49929f: **PASS** (scope full, 9,409 passed). FND-0484 is READY_FOR_DEPLOY; the probe is pinned to that sha.
  - Asset_Currency is WAIVED (owner, log 3659): its M1 calibration moves to FND-0325, after the name-detector fix (`doc/backlog/HANDOFF_FND0325.md`).

Paste the block below as the next session's first message only if the owner asks to continue this line.

```
Close out FND-0484 (delivered 2026-12-07; Geography M1 ON; ACY waived to FND-0325).

START
- Preflight: python scripts/gov/repo/preflight_check.py --mine <files>.
  - .claude/settings.local.json and SKILL.md belong to another session: never touch them.
- Verify the full receipt on the Closes: FND-0484 commit: delivery_attest.py --verify <full sha>.
  - If it FAILED: re-run only the failing file, fix, commit, receipt again.
- Check FND-0442 is still CLOSED (9ea434e cites it with Refs:, docs only).
- Closing FND-0484 is the owner's: recheck bc.gate_blockers("FND-0484", "CLOSED", True) == [] after the last push,
  close_release --help for the syntax, then give him the cmd line:
  set FONDOS_ACTOR=human:<login>; dry run first; --apply; set FONDOS_ACTOR=

NEXT (owner's order)
- FND-0325 (Asset_Currency, then its M1 calibration): doc/backlog/HANDOFF_FND0325.md.
- FND-0486 (Development_Status of EM funds).
- FND-0487 is DEFERRED to 2027-03-01: do not start it.

STANDING ORDERS
- FONDOS_ACTOR=agent:claude-opus-5-5; write only through shared.backlog_client.
- Each commit cites ONE ticket: Refs/Closes in the LAST paragraph, with Co-Authored-By. Never a Refs: to a closed ticket.
- The agent never flips a switch without the owner's order, never writes live, never applies DDL, never runs close_release, a .bat cycle or the watcher.
- Between commits: AST, the targeted tests, POLICY_TESTS. ONE full receipt per slice, in the background.
- A pipeline smoke must go through the call site in run_block, not only the hook (the eff.get whitelist trap of 2026-12-07).
- Reports: English, ultra-short, decision first.
```
