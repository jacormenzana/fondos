# Handoff: Layer-3 macro multipliers (FND-0479)

One page, rewritten in place. Written 2026-12-05 for a fresh session. Paste the block below as the session's first message.

```
Continue FND-0479 (Layer-3 macro multipliers): read-only audit and a two-phase plan, then STOP for the owner's approval.

STATE (verified 2026-12-05; re-verify, another session may have moved things)
- FND-0479 is BLOCKED on FND-0402 (DEPENDS_ON link 832). FND-0402 S0-S5 are done and approved; S6 is held until FND-0438 (R6) clears;
  CREDIT_QUALITY_FACTSHEET_ENABLED stays OFF. Do not touch FND-0402.
- This session's work is read-only, so the block does not stop it. Any code, commit or backtest needs the owner to approve the plan AND lift the block.
- The ticket text (backlog.backlog.scenario_description) carries the premise correction measured on 2026-12-05:
  (a) beta_spread_hy is non-null for ~90% of funds (iterative VIF), not ~10%;
  (b) the 0% trigger rate was a 15-40x unit mismatch: betas are fitted on monthly log returns against factors in percent units, while the retired
      static thresholds (BETA_OIL_THRESHOLD 0.01, VIX_CRISIS_THRESHOLD 0.02, HY-spread cuts) were written for another scale.
  The multipliers were retired on 2026-10-04. Their code and constants are GONE: compute_regime_multiplier keeps only a comment, and the old values
  survive in proyecto3/src/pit_crisis_variants.py and in git history. "Restore" means re-adding, not re-tuning.
  The retirement's PIT runs used the mis-scaled thresholds and must be redone.
- Ticket logs 3498-3503. Log 3502: a document pointer with "Refs: FND-0479" once moved the ticket by mistake.

STEP 1 - preflight and context (read-only)
- C:\Users\jacor\.conda\envs\des\python.exe scripts/gov/repo/preflight_check.py --mine
  Never edit, stage or test over another session's files (.claude/settings.local.json, SKILL.md).
- Read: AGENTS.md, proyecto3/AGENTS.md (Layer 3 section), doc/backlog/HANDOFF_CREDIT_QUALITY.md ("Next package" section),
  doc/reglas/NORMAS_SQL_TOKENS.md (before any query).
- Read the code: proyecto3/src/fund_scorer.py::compute_regime_multiplier and its callers; shared/config.py (macro, VIF and regime constants);
  proyecto3/src/pit_macro.py, pit_run.py (macro_variant), pit_crisis_variants.py; scripts/launch/p3_pit_backtest.py (--macro-variant).
- Find how P2 fits the betas: the factor units, the return frequency, the VIF and which factors Geography / Development_Status protect
  (proyecto2/src/calculations/macro_sensitivity.py and proyecto2/AGENTS.md).
- Backlog reads: table backlog.backlog (text in scenario_description), logs in backlog.backlog_logs (log_ts, comment).
  Load .env with shared.config.load_env_file('.env'). Never print a DSN.

STEP 2 - empirical audit (read-only, live gold.fund_metrics)
- Verify the real column names first (information_schema). Scope as in the ticket: since_inception, real_flag = 0, in-universe funds.
  Report the calc_version mix; metrics are on mixed versions until the owner's full P2 run.
- For every macro beta (beta_oil, beta_vix, beta_spread_hy, beta_rate_eu, and any other macro_* / beta_* column found) and macro_r2, per Fund_Nature:
  coverage (n, non-null %), p1 / p5 / p25 / p50 / p75 / p95 / p99, min / max, the same for |beta|, and the share of |beta| above each retired static
  threshold (to quantify the mismatch).
- Within each nature, compare Geography_Source = 'default' against evidenced sources (the FND-0442 question): |beta| median, IQR and coverage,
  with group sizes. Say when n is too small to conclude.
- Aggregates only; any sample <= 50 rows, ordered. Put the full tables under out/audit/fnd0479_macro/.
- Log ONE summary on FND-0479 through shared.backlog_client.append_log, with FONDOS_ACTOR=agent:claude-opus-5-5 set explicitly.

STEP 3 - plan (present it, do not build it)
- Phase 1, scale and intra-nature calibration: replace the static thresholds with cross-sectional quantiles or z-scores computed strictly within each
  Fund_Nature (RF Corto / RF Flexible never compared with equity), behind a new kill switch that ships OFF.
  State: the statistic (quantile vs robust z on median/MAD), minimum n per nature and the fallback below it, how the cut-offs are kept point-in-time
  (computed at each PIT date from data available then, never from the whole series: see the 11-29 PIT look-ahead lesson), the multiplier shape and
  cap, and the tests (R-7).
- Phase 2, PIT empirical gate: p3_pit_backtest.py with the PIT macro path (--macro-variant), ON vs OFF, focused on Crisis_Financiera and the
  inflation regimes. Metrics: ranking change (rank correlation, top-N turnover), net return after costs, and how often the 15% max drawdown is
  breached. Name the pass/fail criteria the owner must fix, and the out-of-sample requirement (FND-0193 SIMPLIFY, FND-0299 checkpoints).
  Full-universe PIT runs are owner-run; give the exact cmd.exe lines.
- List the calibration parameters the owner must rule on (quantile level or z cut per leg, minimum n, multiplier size and cap, gate thresholds).
  Do not choose values for the owner.
- Flag any recurring manual step with [CARGA MANUAL] and propose its automation (D-0).

STEP 4 - gate
- STOP after the audit log and the plan. No code edits, no commits, no backtests, no switch flips, until the owner approves the plan and rules on
  the parameters.

STANDING ORDERS
- Never cite FND-0225 or FND-0224 in Refs:/Closes: or in backlog links; mention them as plain text only. Do not cite FND-0479 in a Refs: trailer
  before the owner lifts its block.
- No live writes to fund data; backlog logs through shared.backlog_client only. Pipeline runs that write go only on the 40-ISIN sample.
- Python: C:\Users\jacor\.conda\envs\des\python.exe. AST check after every Python edit; policy scanners before every commit.
- Reports: English, ultra-short, lead with the decision needed, what is running and the ETA.
```
