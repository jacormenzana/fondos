# Handoff: Layer-3 macro multipliers (FND-0479), Phase 1b

One page, rewritten in place. Written 2026-12-05 at the end of Phase 1a for a fresh session. Paste the block below as the session's first message.

```
Continue FND-0479 (Layer-3 macro multipliers): Phase 1b = wire the within-nature macro legs into the scorer and the PIT, build the gate with its
self-test, ONE full receipt. Everything ships OFF. Then STOP and give the owner the cmd.exe lines of the OFF run.

STATE (verified 2026-12-05; re-verify: preflight first, another session may have moved things)
- FND-0479 IN_PROGRESS (block lifted on owner order: link 832 REJECTED, event 837). Plan approved after four owner ruling rounds.
- THE SPEC IS doc/decisiones/PREREG_FND-0479.md (committed 2d6374b, before any result). Read it first; it overrides anything else. Edits before the
  tag prereg-fnd0479 go to its section 10 with a reason.
- Phase 1a DONE (2d6374b): proyecto3/src/macro_legs.py (pure, 18 tests), shared/config.py MACRO_LEGS* (all OFF; NOT in scorer_params.yaml, frozen
  for FND-0299), scripts/audit/p3/macro_legs_feasibility.py (6 tests), sentinels synced.
- A2 PASSED for both families (log 3527): mean top-10 change crisis 26.1 %, inflation 31.0 % (threshold 5.0 %). Out: out/audit/fnd0479_macro/.
  Expect the +5 pp turnover ceiling (criterion 5) to bind.
- Audit and logs: 3522 (audit + ruling), 3527 (A2). Side ticket FND-0481 (energy_sensitivity_pct 100x, LOW) is not part of this work.

PHASE 1b (PREREG sections 5-6)
1. Scorer: in fund_scorer.score_funds_from_df, when MACRO_LEGS_CALIBRATED_ENABLED, compute macro_legs.macro_leg_multipliers(df, regime,
   families=MACRO_LEGS_ACTIVE_FAMILIES) once per call (the frame of ONE date) and multiply score_final; record the per-leg factors in mult_detail.
   MACRO_LEGS_SHADOW_ENABLED: only a macro_mult_shadow key in score_detail (selection untouched; never read the R6 forward-shadow fields).
   Load the four betas and vol_ann (since_inception) in scoring_metric_requests ONLY when a switch is ON: OFF must stay byte-identical (golden test).
2. PIT: the per-date frame must carry the pit_macro betas (variant iterative_hy) and the PIT vol_ann; add --macro-legs on|off and
   --macro-families crisis|inflation|crisis,inflation to scripts/launch/p3_pit_backtest.py (CLI, not config, so OFF and ON share one code state);
   both go into the score cache key (pit_run) and manifest.json, with code_hash (proyecto3/src/**/*.py + shared/config.py, information only) and
   the clean-tree record (proyecto1/ proyecto2/ proyecto3/ shared/ scripts/ db/; ignore .claude/, root *.md, doc/).
   Bit-exact PIT test: rows after t never change the multipliers at t.
3. Gate: scripts/audit/p3/macro_legs_gate.py --off DIR --on DIR [--family crisis|inflation|combined]: criteria 1-5 and the placebo exactly as in
   PREREG section 6 (one fund mapping per Fund_Nature fixed across dates, 1,000 permutations, p95, Holm across tested families), DSR with the
   pit_trial_ledger trial count, parity (git diff OFF..ON only doc/, clean tree), INCOMPLETE rules, reported metrics. Self-test first: a synthetic
   harness where a planted effect passes and the null false-pass rate is <= alpha.
4. P#11: pit_crisis_variants.signal's residualisation may call macro_legs (keep its MIN_GROUP=8 behaviour and tests).
5. Tests R-7, AST, policy scanners (shared.delivery_receipt.POLICY_TESTS) after the last edit, sync_agents_md --check, then commits with
   "Refs: FND-0479" in the last paragraph with Co-Authored-By; ONE full receipt in the background on the last commit
   (python scripts/gov/delivery/delivery_attest.py --scope full).
6. Agent may run the 40-ISIN PIT sample OFF and ON (--sample-per-nature 4) as a smoke test. Full-universe runs are the owner's: give him
   PREREG section 5 step 2 as a cmd.exe line, then the rule-2 re-check and the tag, then the ON lines.

STANDING ORDERS
- Never cite FND-0225 or FND-0224 in Refs:/Closes: or links (plain text only). No switch flip without an owner order. No live writes to fund data.
- The post-gate beta-regime study (PREREG section 7) runs ONLY after every gate verdict is logged. Never build or run any beta-vs-regime or
  beta-vs-return analysis before that: it would be an extra pre-gate trial (PREREG section 2).
- Backlog writes only through shared.backlog_client with FONDOS_ACTOR=agent:claude-opus-5-5 set explicitly.
- Never edit, stage or test over another session's files (today .claude/settings.local.json, SKILL.md).
- Python: C:\Users\jacor\.conda\envs\des\python.exe. Reports: English, ultra-short, lead with the decision needed, what runs, the ETA.
```
