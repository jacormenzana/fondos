# Handoff: the corrected P3 model for the January 2027 build (R6 January-June 2027)

Written 2026-12-12 night, at the end of the FND-0492 session. Start with the pre-flight (`python scripts/gov/repo/preflight_check.py`), then read this page,
FND-0438 log 3789 (the owner's ruling, verbatim scope) and `doc/decisiones/D5_STOP_REDESIGN.md`. Cluster ticket: **FND-0438**. Package record to create:
`doc/backlog/PKG_P3_JANUARY_MODEL.md` (one page, rewritten in place).

## 1. Decision on record (owner, 2026-12-12; FND-0438 log 3789)
- R6 is re-run on the CORRECTED model over **January-June 2027** (one homogeneous block). The December 2026 R6 row (`b20261212145027`) is **PRE_A_PRIME**: excluded from the assessment.
- Promotion freeze moved to **2027-06-30**, entry owned by FND-0438 (`shared.config.P3_PROMOTION_FREEZE`, committed with this page).
- **A, switch ON for the January build:**
  - `P3_CLASS_ACCESS_ENABLED`: 11 of the 30 DRAFT classes are not buyable at DB (minimum above `CLASS_ACCESS_MIN_CAP` = 10,000 in the class currency); the builder then takes the next eligible ranks;
  - `CREDIT_QUALITY_FACTSHEET_ENABLED` (FND-0402 S6: owner migration + P1 pass first);
  - `P3_FEE_AWARE_CLASS_ENABLED` (cheaper class of the same fund, score tolerance 0.02).
- **A', build before the January build:**
  - FND-0444 + FND-0490 (atomic batch): FND-0444 = sub-fund identity dedup (builder + `GATE:DUPLICATE_FUND`; regression: DWS pair LU1663960265 / LU0826453069); FND-0490 = the manager rule on the house key (`shared/manager_groups.py`), one rule for the builder and the PIT (regression: the Amundi trio of the 12-08 17:18 DRAFT).
    **The FND-0490 rule is NOT fixed yet (owner, 2026-12-12, section 2a):** build it as ONE parameterised rule with the four variants below selectable (config for the live build, CLI for the PIT, part of the PIT cache key), and do not hard-code the 2-per-house count;
  - 2b: `returns.trailing_window` = the closed-month rule (`returns.closed_month_window`) for every `rolling_Ny`, momentum, `pit_metrics`, `pit_peer_metrics`; CALC_VERSION bump; full P2 recompute (fund_metrics + timeseries); cold PIT; T3 windows on the same anchor.
- **B, stay OFF (they are what R6 measures):** `PORTFOLIO_HYSTERESIS_ENABLED`, L4 fee penalty (`P3_L4_FEE_PENALTY_ENABLED`), baseline shadow arm. The forward shadows keep running.
- **C, stay OFF:** `MACRO_LEGS_*` (rejected 12-06), L1-L3, L5, L6, `SHORT_HORIZON_SCORING_ENABLED`, `ROLLING_PCTILE_P3_ENABLED`, `GEO_KIID_BENCHMARK_GUARD_ENABLED`, `GEO_FACTSHEET_TIER_ENABLED`.

## 2. Mandatory safeguards (owner order; in this order)
1. **Report label (small, first):** the `Acceso DB` header and its legend state the threshold, "10.000 en la divisa de la clase" (`CLASS_ACCESS_MIN_CAP`, read from config, never typed twice; `shared/metric_labels.py` or the header builder in `proyecto3/src/monthly_report.py`; the invariant "a legend line for every metric header" must still pass).
2. **FND-0402 check:** after the owner's migration and P1 pass, measure (read-only) how many funds the factsheet credit rule turns ineligible or leaves NULL, against the S1 chain, per nature; an anomalous rate of NULL-driven exclusions stops the flip and goes back to the owner.
3. **Pre-registration:** once A' is built and A is wired, run the read-only PIT **ON vs OFF** (all A + A' ON against today's model, ~25 min cold, owner-run if the classifier refuses a launcher) and log the new baseline (net return, Sharpe, MaxDD, turnover, FX, access) on FND-0438 AND in `D5_STOP_REDESIGN.md` **before** the January build. D5's thresholds do not change; its baseline, its window (January-June 2027, December 2026 = PRE_A_PRIME, excluded) and the freeze date (2027-06-30) are aligned there.
   - **2a. FND-0490 sensitivity, inside the same read-only PIT run** (owner, 2026-12-12; why: with the DB access filter ON the buyable retail classes concentrate in a few large houses, so a rigid 2-per-house cap on top of it may starve the optimizer and cost net return without reducing real risk: UCITS assets are segregated, and true duplication is FND-0444's job). On the DB-buyable universe, all four with FND-0444 dedup active, report net return, Sharpe, MaxDD, turnover and provider concentration (top-house weight, houses held):
     1. no global house cap (FND-0444 dedup only), or a high ceiling of 4-5 funds per house;
     2. cap by (parent house, `Fund_Nature`): 1-2 funds per house within the same nature;
     3. aggregate house weight cap (12 %-15 %), or a global count of 3 per house;
     4. global count of 2 per house (the current FND-0490 baseline).
   - **The owner sets the final FND-0490 rule from these numbers before the January build is locked.** Log the table on FND-0490 and FND-0438; do not choose the variant.
4. Only then the flips (one reviewed commit, with the owner's FND-0490 variant) and the January build.

## 3. Calendar (hard)
- **2026-12-25:** scheduled P1+P2 cycle (FND-0448). If 2b's CALC bump is committed before it, that cycle recomputes P2; otherwise the owner runs P2 by hand before the January build.
- **~2027-01-02:** the scheduled P3 monthly DRAFT (`p3_monthly_draft.py status`). Everything in sections 1-2 must be committed and verified before it, or the owner builds January by hand after.
- Time box: 3 sessions (S1 label + A' FND-0444 + the parameterised FND-0490 rule + FND-0402 check; S2 2b + recompute; S3 PIT pre-registration with the 4-way FND-0490 sensitivity, the owner's FND-0490 ruling, flips, January build check).

## 4. Tickets
- FND-0438 IN_PROGRESS (cluster, owns the freeze and R6). FND-0444 BLOCKED, FND-0490 DEFERRED, FND-0402 BLOCKED: move them with `backlog_client.transition()` when work starts (run `backlog_links.py --for` first; add a close condition to each).
- FND-0471 IN_PROGRESS: report fixes; fix 2 of log 3784 (a YTD / 12M FX-contribution column, computed once in P2) is deferred and NOT part of this package.
- FND-0480 OPEN: test isolation (pre-existing order-dependent failures, DSN in traces). FND-0494 OPEN (Strategy labels index funds Activo; not this package).

## 5. Standing orders and traps (verified this session)
- `FONDOS_ACTOR=agent:claude-opus-5-5` on every backlog write; `close_release` refuses a non-interactive process: give the owner the full line (`--release`, `--tickets`, `--log`, dry run first).
- ONE full receipt per package delivery (`delivery_attest.py --scope full`, background, ~12 min with shards). Between commits: AST, targeted tests, policy scanners (`shared/delivery_receipt.POLICY_TESTS`).
- **Before refactoring a function, grep the tests for its NAME**: source-inspection tests (AST walks of `main()` in `scripts/launch/p3_build_portfolio.py`) broke silently in FND-0492 S1 and only the package receipt caught them.
- Mixed test roots in one PG run: `run_pg_tests.py --suite-files plan.json`. No pytest-xdist.
- `shared/config.py` and `proyecto3/AGENTS.md` are CRLF: edit with the Edit tool, not a byte replace of LF text.
- Report regeneration and launchers are the owner's; check a report's seal time against the P2 run before verifying it (12-12: a report claimed regenerated predated the run).
- Owner actions still open from FND-0492: rotate the `backlog_writer` password; revert `.claude/settings.local.json` (blocks a promotion as `GATE:CODE`).
