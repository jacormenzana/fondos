# Handoff: Layer-3 macro multipliers (FND-0479), Phase 2 (the PIT runs and the gate)

One page, rewritten in place. Written 2026-12-05 at the end of Phase 1b for a fresh session. Paste the block below as the session's first message.

```
Continue FND-0479 (Layer-3 macro multipliers): Phase 2 = the owner's full-universe PIT runs, the rule-2 re-check, the tag, the gate verdicts.
Agent: read-only checks and the gate only; every full-universe run is the owner's. No switch flip.

STATE (verified 2026-12-05; re-verify: preflight first, another session may have moved things)
- FND-0479 IN_PROGRESS. THE SPEC IS doc/decisiones/PREREG_FND-0479.md; its section 10 now also fixes the gate's implementation choices (written
  before any OFF/ON run; the owner may veto a line before the tag). Edits before the tag go to section 10 with a reason.
- Phase 1b DONE (0748f3e, 10bbe32, caae882 + the commit that carries this page; log 3530): legs wired into fund_scorer (OFF byte-identical,
  golden), PIT CLI --macro-legs on|off --macro-families, manifest records macro_legs, git_sha_full, code_hash, clean_tree, scorer_cfg,
  cache_keys. Gate scripts/audit/p3/macro_legs_gate.py (self-test GREEN: power 1.00, null false-pass 0.028). Rule-2 tool:
  scripts/audit/p3/macro_legs_feasibility.py --rule2. The receipt on caae882 FAILED on one name-scan test (manifest key renamed scorer_cfg);
  the full receipt runs on the commit that carries this page: `delivery_attest.py --verify <git log -1 --format=%H -- doc/backlog/HANDOFF_FND0479.md>`.
- Rule-2 preview on the 2026-11-19 full scores (their own panels): PASS, minimum 45 families per core nature and crisis leg.
- Expect criterion 5 (+5 pp annual turnover, aggregate and per sub-portfolio) to bind: A2 changed 26-31 % of the top-10 in the family months.

OWNER STEPS (cmd.exe, from C:\desarrollo\fondos, a clean code tree: no uncommitted change under proyecto1-3, shared, scripts, db)
1 OFF:  C:\Users\jacor\.conda\envs\des\python.exe -X utf8 scripts\launch\p3_pit_backtest.py --macro-variant iterative_hy --keep-detail --macro-legs off --macro-workers 4
2 Rule 2 (agent may run it; return-free): ...python.exe -X utf8 scripts\audit\p3\macro_legs_feasibility.py --rule2 --scores out\reports\pit_backtest\<OFF>\scores_long.parquet
  PASS -> 3. SHORT -> the owner rules on min_n (PREREG 5.3), a section 10 amendment, then 3.
3 Tag:  git tag -a prereg-fnd0479 -m "FND-0479 PREREG frozen before the ON runs"
4 ON:   the line of 1 with --macro-legs on --macro-families crisis ; then again with --macro-families inflation (macro cache reused)
5 Gate (agent may run it; read-only):
  ...python.exe -X utf8 scripts\audit\p3\macro_legs_gate.py --off <OFF> --on <ON crisis> --family crisis --peer inflation=<ON inflation>
  ...python.exe -X utf8 scripts\audit\p3\macro_legs_gate.py --off <OFF> --on <ON inflation> --family inflation --peer crisis=<ON crisis>
6 Combined ON (--macro-families crisis,inflation) and its gate (--family combined) ONLY if both families PASS. At most 3 ON runs (PREREG 5).
Log each verdict on FND-0479 (JSON in out/audit/fnd0479_macro/gate/). A FAIL is a valid outcome; INCOMPLETE is never a PASS: fix the cause, re-run.

STANDING ORDERS
- Never cite FND-0225 or FND-0224 in Refs:/Closes: or links (plain text only). No switch flip without an owner order. No live writes to fund data.
- The post-gate beta-regime study (PREREG section 7) runs ONLY after every gate verdict is logged; nothing beta-vs-regime or beta-vs-return before.
- MACRO_LEGS_SHADOW_ENABLED (forward holdout, PREREG 8) only by owner order.
- Backlog writes only through shared.backlog_client with FONDOS_ACTOR=agent:claude-opus-5-5 set explicitly (import shared.config first: it loads .env).
- Never edit, stage or test over another session's files (2026-12-05: .claude/settings.local.json, SKILL.md).
- Python: C:\Users\jacor\.conda\envs\des\python.exe. Reports: English, ultra-short, lead with the decision needed, what runs, the ETA.
```
