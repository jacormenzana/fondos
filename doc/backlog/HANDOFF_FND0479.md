# Handoff: Layer-3 macro multipliers (FND-0479), after the gate (the owner's decision on variant B)

**OBSOLETE (2026-12-06):** FND-0479 is CLOSED REJECTED (`doc/decisiones/RESULT_FND-0479_TRANSMISSION.md`); next: `doc/backlog/HANDOFF_FND0481_FND0442.md`.

One page, rewritten in place. Written 2026-12-06 at the end of Phase 2 for a fresh session. Paste the block below as the session's first message.

```
Continue FND-0479 (Layer-3 macro multipliers): the gate is done (both families FAIL). Next = the owner's decision on the post-gate study.

STATE (verified 2026-12-06; re-verify: preflight first, another session may have moved things)
- FND-0479 IN_PROGRESS. SPEC doc/decisiones/PREREG_FND-0479.md (frozen by tag prereg-fnd0479 = 8cab5cc; later edits only as section 10
  amendments with a reason).
- Phase 1b delivered (0748f3e, 10bbe32, caae882, 8cab5cc; full receipt on 8cab5cc PASS, 9149 passed).
- Phase 2 (logs 3532-3533): OFF out/reports/pit_backtest/20261205_221332; rule 2 PASS (min 46 families); ON crisis 20261205_233940,
  ON inflation 20261206_000544; all on 8cab5cc, clean tree, same risk/macro panels; gate self-test GREEN; nothing INCOMPLETE.
  CRISIS FAIL: Sharpe ON-OFF -0.022 whole, -0.20 family months; net -0.09 pp/yr; turnover +24 pp/yr; placebo p 0.99; worst 2008-09 DD
  -10.1% vs -8.4%. INFLATION FAIL: Sharpe -0.055, -0.09 family months; net -0.23 pp/yr; turnover +80 pp/yr; placebo p 0.48 (Holm 0.95).
  Combined ON not run (PREREG 5). JSON: out/audit/fnd0479_macro/gate/. Both families stay out; every MACRO_LEGS_* switch stays OFF.

OWNER DECISION PENDING (PREREG section 7)
- Either set the thresholds for pursuing variant B BEFORE the post-gate beta-regime study runs (agent's proposal, not yet the owner's:
  pursue B only if a family's Q3 signal beats its placebo at p < 0.05 AND improves on variant A's selection effect), then the agent builds
  and runs scripts/audit/p3/macro_beta_regime_study.py (read-only, PREREG 7 Q1-Q3, output out/audit/fnd0479_macro/post_gate/, recorded as
  an exploratory trial in pit_trial_ledger), one session;
- or close FND-0479 on the gate evidence (close_release.py, dry run first; the owner runs the live close).
- MACRO_LEGS_SHADOW_ENABLED (PREREG 8): moot while both families fail; only by owner order.

STANDING ORDERS
- Never cite FND-0225 or FND-0224 in Refs:/Closes: or links (plain text only). No switch flip without an owner order. No live writes to fund data.
- Record the owner's thresholds verbatim (log on FND-0479 + PREREG section 10) before writing a line of the study.
- Backlog writes only through shared.backlog_client with FONDOS_ACTOR=agent:claude-opus-5-5 set explicitly (import shared.config first: it loads .env).
- Never edit, stage or test over another session's files (2026-12-05: .claude/settings.local.json, SKILL.md).
- Python: C:\Users\jacor\.conda\envs\des\python.exe. Reports: English, ultra-short, lead with the decision needed, what runs, the ETA.
```
