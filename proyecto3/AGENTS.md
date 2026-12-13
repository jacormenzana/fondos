# proyecto3 — P3 scoring and portfolio (area guide)

Loaded by Claude Code the first time a file under `proyecto3/` is read (`proyecto3/CLAUDE.md` imports this file); any other agent reads it before changing code here. Cross-project rules (design principles P#1-P#11, restrictions R-1..R-8, backlog, live-store safety) are in the root `AGENTS.md` and apply here.

## P3 — Scoring & Portfolio

### Module map

<!-- AUTO:BEGIN p3-module-map -->
| Module | Folder |
|--------|--------|
| `backtest_inference.py` | `proyecto3/src` |
| `backtest_report.py` | `proyecto3/src` |
| `backtesting.py` | `proyecto3/src` |
| `baseline_shadow.py` | `proyecto3/src` |
| `data_freshness.py` | `proyecto3/src` |
| `duplicate_holdings.py` | `proyecto3/src` |
| `fee_penalty_shadow.py` | `proyecto3/src` |
| `fund_scorer.py` | `proyecto3/src` |
| `hysteresis_shadow.py` | `proyecto3/src` |
| `macro_legs.py` | `proyecto3/src` |
| `manager_rule.py` | `proyecto3/src` |
| `monthly_report.py` | `proyecto3/src` |
| `pit_backtest.py` | `proyecto3/src` |
| `pit_baselines.py` | `proyecto3/src` |
| `pit_benchmarks.py` | `proyecto3/src` |
| `pit_cache.py` | `proyecto3/src` |
| `pit_candidates.py` | `proyecto3/src` |
| `pit_cdar.py` | `proyecto3/src` |
| `pit_cost_check.py` | `proyecto3/src` |
| `pit_crisis_decompose.py` | `proyecto3/src` |
| `pit_crisis_diagnostic.py` | `proyecto3/src` |
| `pit_crisis_variants.py` | `proyecto3/src` |
| `pit_inputs.py` | `proyecto3/src` |
| `pit_macro.py` | `proyecto3/src` |
| `pit_macro_transmission.py` | `proyecto3/src` |
| `pit_metrics.py` | `proyecto3/src` |
| `pit_oos.py` | `proyecto3/src` |
| `pit_p35a_eval.py` | `proyecto3/src` |
| `pit_p35a_prep.py` | `proyecto3/src` |
| `pit_p37_eval.py` | `proyecto3/src` |
| `pit_p37_snapshot.py` | `proyecto3/src` |
| `pit_p38_regime.py` | `proyecto3/src` |
| `pit_p39_eval.py` | `proyecto3/src` |
| `pit_peer_metrics.py` | `proyecto3/src` |
| `pit_run.py` | `proyecto3/src` |
| `pit_seal.py` | `proyecto3/src` |
| `pit_selection_test.py` | `proyecto3/src` |
| `pit_short_horizon.py` | `proyecto3/src` |
| `pit_value.py` | `proyecto3/src` |
| `portfolio_builder.py` | `proyecto3/src` |
| `portfolio_engine.py` | `proyecto3/src` |
| `ranking_levers.py` | `proyecto3/src` |
| `regime_classifier.py` | `proyecto3/src` |
| `report_seal.py` | `proyecto3/src` |
| `report_warnings.py` | `proyecto3/src` |
| `scenario_lifecycle.py` | `proyecto3/src` |
| `score_candidates.py` | `proyecto3/src` |
| `scorer_config.py` | `proyecto3/src` |
| `selection_health.py` | `proyecto3/src` |
<!-- AUTO:END p3-module-map -->

### Regime classification (7 regimes, priority order)

| Regime | Trigger |
|--------|---------|
| `Crisis_Financiera` | HY spread > 600bps AND VIX YoY > 30% |
| `Shock_Energetico` | WTI oil YoY > 25% |
| `Estanflacion` | CLI < 100 AND IPC > 3% (`regime_classifier.py:398`) |
| `Contraccion` | CLI < 100 without IPC > 3%; also the fail-safe for a missing CLI, and CLI ≥ 100 with deposit rate < 1% (`:392-393,411-413`) |
| `Recalentamiento_Tardio` | CLI ≥ 100, IPC > 4% and the 3-month change of the deposit rate > 0 |
| `Recalentamiento` | CLI ≥ 100, IPC > 4% and rates not rising |
| `Expansion` | Residual case: CLI ≥ 100, deposit rate ≥ 1%, IPC up to 4% (`:415`) |

Sub-portfolio keys in code and YAML are spelled `Dinamica` (no accent); the tables here keep the accent for reading only.

### Sub-portfolio weights by regime

| Regime | Defensiva | Equilibrada | Dinámica |
|--------|-----------|-------------|----------|
| Crisis_Financiera | 70% | 25% | 5% |
| Shock_Energetico | 55% | 35% | 10% |
| Estanflacion | 50% | 35% | 15% |
| Contraccion | 60% | 35% | 5% |
| Recalentamiento_Tardio | 40% | 40% | 20% |
| Recalentamiento | 30% | 40% | 30% |
| Expansion | 20% | 45% | 35% |

### Scoring (fund_scorer.py)

**Layer 1 – Hard filters (auto-exclude):** max_drawdown above sub-portfolio limit; return_ann_real below limit; SRRI_nav > 5 or unknown (NULL: P2 could not compute it, FND-0438) in Defensiva; Credit_Quality = High Yield in Defensiva.

**Layer 2 – Base score weights (vary by sub-portfolio):**

| Metric | Defensiva | Equilibrada | Dinámica |
|--------|-----------|-------------|----------|
| return_ann_real | 20% | 25% | 30% |
| sharpe | 25% | 20% | 15% |
| max_drawdown | 30% | 20% | 15% |
| alpha_persistence | 15% | 15% | 15% |
| capture_ratio | 5% | 10% | 15% |
| momentum_rank | 5% | 10% | 10% |

**Layer 3 – Structural multipliers: NEUTRAL since the FND-0193 SIMPLIFY verdict (2026-10-19).** Every `MULT_*` in `proyecto3/config/scorer_params.yaml` is 1.0, so the final score is the base score: removing the layer changed the out-of-sample Sharpe by −0.0003 (90 % CI −0.058..+0.058) with the same drawdown (`doc/decisiones/SIMPLIFY_RUNBOOK_FND-0193.md`; the previous values — FX ×0.80, alpha ×1.15, empirical regime-return and crisis-stress multipliers — are in the file's previous commit; the code paths go after two stable cycles). Do not re-enable a multiplier without new out-of-sample evidence (FND-0299 checkpoints). The macro multipliers (beta_oil, beta_rate_eu, macro_r2, crisis beta_spread_hy / beta_vix) were **retired 2026-10-04** (FND-0225): the oil / VIX / HY legs never fired in production (threshold scale and sign), and the full-universe PIT backtests showed no robust benefit beyond one episode (2008-09). The scorer no longer reads the macro betas; P2 still computes them. Do not reintroduce without out-of-sample validation (FND-0193). **FND-0479 (2026-12-05):** the retirement's thresholds were 7-118x off the betas' scale (monthly log returns against factors in percent units), so its PIT runs did not test the design. The legs are being re-added as cut-offs computed per scoring date WITHIN each Fund_Nature (`proyecto3/src/macro_legs.py`; families crisis = HY + VIX, inflation = oil + rate; r2 dropped), all behind `MACRO_LEGS_CALIBRATED_ENABLED` (OFF); the experiment, its gate and its frozen parameters are `doc/decisiones/PREREG_FND-0479.md`. Wired (Phase 1b): `score_funds_from_df` computes the legs once per call on the date's frame and multiplies `score_final` of eligible funds (factors in `mult_detail` as `macro_<leg>`, `macro_cap`; `multiplier` stays the regime one); OFF loads no beta and is byte-identical (golden `proyecto3/tests/golden_scorer_off_fnd0479.json`); `MACRO_LEGS_SHADOW_ENABLED` only adds `macro_mult_shadow` to the detail. The PIT takes them from the CLI, not config (`p3_pit_backtest.py --macro-variant iterative_hy --macro-legs on|off --macro-families crisis|inflation`, part of the score cache key when on; the manifest records them with `code_hash` and `clean_tree`); the rule-2 re-check is `scripts/audit/p3/macro_legs_feasibility.py --rule2` and the gate is `scripts/audit/p3/macro_legs_gate.py` (`--self-test` first). **Verdict 2026-12-06: REJECTED.** The gate failed both families, and the transmission study found no channel at the mandate floor: not within a nature, not within a return cluster, not as a scenario-loss cap (`doc/decisiones/RESULT_FND-0479_TRANSMISSION.md`). Every `MACRO_LEGS_*` switch stays OFF permanently. Re-enabling needs a new pre-registration and new out-of-sample evidence, never a flip. The regime allocation (`REGIME_WEIGHTS`) is the only macro channel in production.

### Portfolio construction constraints

Max 10 funds/sub-portfolio · max 20% per fund · max 2 funds per manager (a count, global across sub-portfolios — there is no weight cap per manager) · min 3% per fund · max 5 same Fund_Nature per sub-portfolio.  
One fund per family (`fund_family_id`), and, as the FND-0444 fallback (`P3_BUILDER_DUPLICATE_FUND_ENABLED`, ON since 2026-11-27, because the family key splits share classes of one sub-fund), the builder also skips a candidate whose twin by the promotion gate's rule (`proyecto3/src/duplicate_holdings.py`: same manager, near-identical monthly returns, volatility floor `DUPLICATE_FUND_MIN_VOL`) is already chosen; the live build and both forward shadows share it. **Known difference:** the PIT backtest dedupes by family only (its published results predate the rule). Retire the fallback when FND-0444 repairs the key.  
**Manager rule (FND-0444 + FND-0490, `shared.config.P3_MANAGER_RULE`, `"weight:0.15"` since 2026-12-13 by the owner's choice: no house above 15 % of the master portfolio; definition `proyecto3/src/manager_rule.py`):** one switch, because the two tickets release together. `legacy` = the rules above bit for bit: the raw manager string is the key, so the cap and the duplicate rule miss a house with two legal names, and the live builder counts each fund twice against the cap. `none` · `count:N` · `house_nature:N` · `weight:X` (share of the master portfolio) = the house key (`shared/manager_groups.py`) in the cap, the duplicate rule and `[GATE:DUPLICATE_FUND]`, one count per fund, equal scores ordered by ISIN, and the duplicate rule in the PIT too (`PitInputs.twins`; `build_weights` refuses to run without it). The owner sets the value from the sensitivity `p3_pit_backtest.py --manager-rule-grid "legacy,none,count:5,..."` (`manager_rule_experiment.csv`; `--manager-rule` sets the rule of the main run). The rule acts after the scores, so it is in no PIT cache key; the manifest records it.  
Weight method: `equal` (FND-0193 SIMPLIFY, 2026-10-19: score weighting did not earn its place out of sample; the score still ranks and selects; the hysteresis bonus to incumbents is OFF, `PORTFOLIO_HYSTERESIS_ENABLED = False` in `shared/config.py`, so with the switch OFF no previous portfolio is loaded and no bonus applies, and the band is 0.10 in `shared/config.py`, 0.05 as the `PortfolioConstraints` default and a 0-0.40 grid in the PIT experiments; `portfolio_builder.WEIGHT_METHOD`). Sub-portfolio and master weights sum to exactly 1.0000 (largest-remainder rounding, never a weight past
its bound); the currency budget is a construction constraint too (see "Scenario lifecycle & currency exposure").

### Monthly report (monthly_report.py)

`generate_report(conn)` (default `out/reports/p3/`, `shared.config.REPORT_DIRS["p3"]`; P1 exports go to `out/reports/p1/`, P2 metrics to `out/reports/p2/`) → Excel with sheets: `0_Portada`, `1_Cartera`, `2_Regimen`, `3_Backtesting`, `4_Rotacion`, `5_Macro_Indicadores`. `4_Rotacion` only shows the rotation plan the builder persisted in the scenario (needs `ROTATION_COST_GATE_ENABLED` and a previous portfolio); otherwise it says so.

**`3_Backtesting` is the POINT-IN-TIME backtest (FND-0469)**, never `Backtester.run()` (look-ahead; a test forbids it in production). Figures and gates live in the pure `backtest_report.py`: `[GATE:BT_PIT_ENGINE]`, `[GATE:BT_REGIME_COVERAGE]`, `[GATE:BT_SAMPLE_PARITY]`, `[GATE:BT_TARGET]` raise and no report file is written.
It shows both objectives (realised IPC+M3 over the window, and the one known at its start), the eligible pool free and costed (25 bp), a verdict, and how much of the reported scenario the PIT engine would select; the month table and a manifest are saved beside the Excel file. The PIT cache is content-hashed: new NAV means a cold run (about 10 min).
Known differences with the live scorer (audit `doc/audit/AUDIT_P3_BACKTEST_INTEGRITY_FND-0469.md`): CPI publication lag and retired funds in the ranking pool; the NAV history is close to survivors-only. The persistence floor `MIN_NAV_PERSIST` (84 months) is the same in both engines since FND-0472 (`shared/persistence_floor.py`, one predicate for live P2 and the PIT).

### Scenario lifecycle & currency exposure (`scenario_lifecycle.py`, `shared/fx_exposure.py`)

A portfolio scenario is `DRAFT` → `PRODUCTION` → `ARCHIVED` (`portfolio_scenarios.status`; one PRODUCTION row, DB-enforced). The build
(`p3_build_portfolio.py`) only writes a DRAFT, under a unique id `cartera_<regime>_<YYYYMM>_b<YYYYMMDDHHMMSS>`, and never replaces anything that is not
a DRAFT (`--replace-draft` replaces a DRAFT). Promotion is an owner command, `scripts\launch\p3_promote_scenario.py <id>`, gated on: DRAFT with weights
summing to 1, no stale input in the P3 freshness gate, net non-EUR exposure ≤ `MAX_NON_EUR_UNHEDGED_WEIGHT` (30%, `shared/fx_exposure.py`: a foreign
class counts as exposed whatever it hedges inside; a EUR class only if unhedged with non-EUR assets), at most one share class of one sub-fund (`[GATE:DUPLICATE_FUND]`, hard, no override, FND-0446,
`proyecto3/src/duplicate_holdings.py`: the same `fund_family_id`, or the same manager with near-identical monthly returns in the EUR or own-currency view, so a family the key split is still caught; an unreadable input refuses) and the **data gate** (FND-0251): the evidence run (FND-0261,
`AUDIT_COMPLETENESS_CONTRACT_ENABLED` ON: the latest `control.audit_run` header of a FULL-scope, not INCOMPLETE `p2_metrics` audit; a sample or INCOMPLETE run is
never evidence, an INCOMPLETE run exits 2; contract and header: `doc/reglas/AUDITORIA_ESTADISTICA.md` §6.4) must be newer than the DRAFT build and have no open *hard defect* (`HARD_INVARIANT`, `BLOCK2`, `TIMESERIES_DUPLICATE`:
`shared/statistical_audit/gating.py`, the same predicate as the audit's `--mode check`) on a fund of the scenario; a hard defect outside it needs an
active accepted residual (`accept_audit_residual.py`, AP + expiry: a GRANT then a separate `--approve`, recorded in the append-only
`control.audit_exception_event`; with `AUDIT_EXCEPTION_EVENTS_ENABLED` ON an unreadable or inconsistent history refuses as `[GATE:EXCEPTIONS]`, FND-0263,
`doc/reglas/GOBIERNO_CONTROLES.md` §5), and an accepted residual never covers a selected fund. Statistical anomalies
(`OUTLIER_MAD_Z`) on the scenario's funds are listed and never block. A fund already in PRODUCTION that carries a `DD_CAT_P03` / `VOL_CAT_P97`
ALARM in `fund_metric_alerts` may not gain weight in the DRAFT (`[GATE:ALARM_WATCH]`, `ALARM_WATCH_GATE_ENABLED`, FND-0289; same reasoned override). **Metrics lineage (FND-0306, `PROMOTION_AUDIT_IDENTITY_GATE_ENABLED`, ships OFF = SHADOW):** the DRAFT stamps in its notes (`metrics_lineage`) a fingerprint of the stored `fund_metrics` it was built on (`shared/governance/lineage.py`: fund, `algorithm_version`, `batch_id`, row count; universe and scenario), the p2 audit's manifest carries the universe one, and `p3_promote_scenario.py` always prints three verdicts (DRAFT vs audit, DRAFT vs now for the universe and for the scenario's funds) and writes one `P3_PROMOTION_LINEAGE_SHADOW` row per real attempt; with the switch ON a verdict other than MATCH refuses as `[GATE:METRICS_LINEAGE]` (control `D-LINEAGE`, same reasoned override; a missing stamp is UNKNOWN, never a pass). The DRAFT also stamps its build identity (`build_identity`: git sha, clean flag, `config_hash`, `run_identity.build_identity`) and the same script prints and, with the same switch ON, enforces its comparison with the evidence audit header (`[GATE:AUDIT_IDENTITY]`, control `D-AUDIT-IDENTITY`): another sha or `config_hash` is a MISMATCH (a docs-only commit moves the sha too: the shadow measures how often), equal shas on a tree with modified tracked files are UNKNOWN. The exposure limit is a **hard gate with no override** (the mandate changes in
`shared/config.py` by a reviewed commit, not at promotion time); only the data gates on the scenario's own funds take a written reason **and the owning
ticket** (`--accept-alarms "motivo" --ap FND-nnnn`; the ticket must exist AND be verified in `gestion.backlog`: one that cannot be checked because the backlog is unreachable refuses the override, fail-closed, owner ruling 2026-11-19, FND-0433), logged in `ingestion_log` as `[OVERRIDE:<gate>]`; every refusal carries a stable `[GATE:<X>]`
code and residuals about to lapse are warned `AUDIT_RESIDUAL_EXPIRY_WARN_DAYS` ahead. The build-time counterpart is
`FUND_DATA_ELIGIBILITY_ENABLED` (**ON since 2026-10-11**; `fund_scorer.load_eligibility_inputs` / `check_hard_filters`): a fund whose monthly NAV is older than
`P3_FUND_NAV_MAX_AGE_DAYS`, that carries an active accepted residual, or whose own monthly NAV span is too sparse (coverage < `P3_FUND_NAV_MIN_COVERAGE` or a run of
`P3_FUND_NAV_MAX_GAP_RUN_MONTHS` missing months: P2 annualises by rows, not dates, FND-0253) is ineligible, so the builder never selects what the gate would refuse; read
`scripts/audit/p3/eligibility_switch_diff.py` (read-only ON/OFF eligible-set diff) shows what it changes; the PIT backtest applies the same rule (FND-0254): a fund's stale-NAV drop uses the same `P3_FUND_NAV_MAX_AGE_DAYS` and the NAV-continuity test is evaluated from the rows observable at each date (`shared/nav_continuity.py`, one predicate for both), except accepted audit residuals, which are today's governance decisions and would be look-ahead. The build declares its structural cash
(`cash_weight` in the scenario notes: a sub-portfolio short of eligible non-exposed funds holds the residue as cash, FND-0187, and prints which one
and why); the gate requires weights + declared cash = 1 with cash ≤ `MAX_PORTFOLIO_CASH_WEIGHT` (10%, also a hard gate), and a refused promotion
writes one `P3_SCENARIO_PROMOTION_BLOCKED` row to `ingestion_log`. The report and the rotation plan read PRODUCTION; with
none (or before the owner applies `scripts/mig/fondos/migrate_portfolio_scenario_status.py`) the report fails closed (RC 3) unless `--scenario ID` or `--draft`
(the newest DRAFT) is given, in which case it is marked NO PRODUCCION and written under its own file name in the `borradores\` subfolder of the
output directory, never next to the official report. The cycle launchers (`P2P3_runCycle.bat`,
`P1P2P3_runCycle.bat`) report the DRAFT they just built with `--draft`; the official report is the owner's `P3_generateReport.bat` after promotion. Cover sheet
shows the scenario and its currency exposure. The limit is also a **construction constraint** (`FX_EXPOSURE_CONSTRAINT_ENABLED`,
`portfolio_engine.select_within_exposure`): each sub-portfolio drops its lowest-scored exposed fund and re-selects until its exposed weight is within
the budget, so a DRAFT is promotable by construction (a residue the non-exposed pool cannot absorb is held as cash). It is the safety net under the
regime-evidence FX neutralisation, which stays dormant until its PIT validation. The legacy backtester and the PIT backtest build under the same
constraint (`score_candidates.exposure_constrained`; flags in `PitInputs.fx_exposed`, loaded by `pit_inputs.load_fx_exposed`, deliberately not a column
of `attrs`, which feeds the PIT score cache keys), so a PIT run evaluates the model production runs.

**Valid-document eligibility (FND-0323 D1, `P3_WRONG_DOC_EXCLUSION_ENABLED`, **ON since 2026-10-25**):** an ISIN whose `KIID_Status` is `WRONG_DOC` has no valid document, so with the switch ON it is
ineligible in P3 (`exclusion_reason` `wrong_doc: ...`, score 0) -- P3 eligibility only: P1 already drops it from every block and P2 keeps computing its metrics. One predicate and
one reason text for both paths (`shared/doc_eligibility.py`); live it is a `doc_status_reason` column added by `fund_scorer.load_fund_metrics_for_scoring` and read first by
`check_hard_filters`; the PIT backtest gets the same column from `pit_inputs.load_attributes` (it is part of the score cache key because scores depend on it) and applies today's
status at every date (`KIID_Status` has no history; the run manifest says so). Validate with `scripts/audit/p3/wrong_doc_switch_diff.py` (read-only, 40-ISIN sample, live and PIT).

**Exit terms (FND-0495, `P3_EXIT_TERMS_ENABLED`, **ON** since 2026-12-13 for the January 2027 build; never switched inside R6):** a fund whose KID says ELTIF or no
redemption, or whose longest dealing interval + redemption notice is at least `P3_EXIT_WINDOW_MAX_BD` (10) business days, is ineligible in every sub-portfolio. One predicate,
`shared/exit_terms.py`, for the live scorer and the PIT inputs; silence, and a KID older than `P3_EXIT_KID_MAX_AGE_YEARS` (3), never exclude: they give a warning (report cover and promotion print, rule ON or OFF). `short_liquidity_flag`
measures how often a price is published, not whether the fund can be left: it plays no part here.

**Class access at DB (FND-0475, `P3_CLASS_ACCESS_ENABLED`, **ON** since 2026-12-13 for the January 2027 build, after the full PIT ON-vs-OFF comparison):** a share class the owner
cannot buy at Deutsche Bank (DB's printed minimum above `CLASS_ACCESS_MIN_CAP`, 10,000 nominal; the KID minimum as tie-break; the sibling rule on the sub-fund key) is ineligible
(`exclusion_reason` `class_access: ...`, score 0), read second by `check_hard_filters`, right after WRONG_DOC. One predicate for both paths (`shared/class_access.access_reasons`):
a `class_access_reason` column added by `load_fund_metrics_for_scoring`, and by `pit_inputs` for the PIT backtest (today's terms at every date). OFF = no query, no column.
Shown read-only whatever the switch: the report's access column (`monthly_report`, `access_view`, which names an accessible class of the same sub-fund), the promotion printout
and the `class_access_health` line. A clean status alone never excludes; the KID investor restriction is recorded, never filtered (`CLASS_ACCESS_RESTRICTION_FILTER_ENABLED` OFF).
Validate with `scripts/audit/p3/class_access_switch_diff.py`. Terms: `silver.fund_distributor_terms`, written by P1 (`proyecto1/AGENTS.md`, DB factsheet state machine).

**Data hold (owner order 2026-11-08, `P3_DATA_HOLD_ENABLED`, ON):** a fund under human review is ineligible in P3 (`exclusion_reason` `data_hold: <ticket> until <date> (<why>)`, score 0) while its entry in `shared.config.P3_DATA_HOLDS`
is active. Each entry carries its ticket, `since` / `until` (at most 90 days: it lapses by itself, `shared/data_hold.py`) and a reason; the audit evidence stays visible, unlike an accepted residual. It is a `data_hold_reason` column added by
`load_fund_metrics_for_scoring` and read second by `check_hard_filters`, independent of `FUND_DATA_ELIGIBILITY_ENABLED`; the PIT backtest does not carry it. Release early by deleting the entry once the ticket has its verdict. It acts at the
next scoring run (a stored `fund_scores` row is not rewritten by the config change).

**Promotion freeze (FND-0492, `shared.config.P3_PROMOTION_FREEZE`):** while the entry is active (`since` <= today <= `until`, 2026-12-12..2027-06-30, owner ruling 2026-12-12: R6 = January-June 2027 on the corrected model, entry owned by FND-0438) `p3_promote_scenario.py` refuses every scenario as `[GATE:PROMOTION_FREEZE]` (control `G-PROMOTION-FREEZE`, hard, no override; a malformed entry refuses; `scenario_lifecycle.promotion_freeze_verdict`). Building DRAFTs is unaffected; the build and the promotion warn from `P3_PROMOTION_FREEZE_WARN_DAYS` before `until`. It never lifts by itself: lifting = deleting the entry (the post-R6 single promotion), extending = moving `until`. Measurement builds that must leave no R6 evidence use `P3_buildPortfolio.bat --no-shadow`.

**Report seal (FND-0492, `proyecto3/src/report_seal.py`):** `generate_report` writes the sha256 of the workbook and its month table into the manifest (`artifacts`) after the last save and makes the files read-only; it replaces a report of the same name only when it verifies MATCH (an ALTERED or UNSEALED one stops the run before any sheet is built; `p3_generate_report.py` exits 4). Promotion refuses as `[GATE:REPORT_ALTERED]` (control `T-REPORT-SEAL`, `P3_REPORT_SEAL_GATE_ENABLED`, hard) unless the scenario's newest report in `borradores` is MATCH and none is ALTERED. `scripts/audit/p3/report_integrity.py --verify` lists every report's state; `--quarantine FILE` moves an edited one and its evidence to `<folder>/quarantine/` with the hashes recorded.

**Warning block (FND-0492 Phase 1a, `proyecto3/src/report_warnings.py`, WARN only):** the cover and the promotion printout list suspected same-underlying pairs (same family, or near-identical returns across ANY manager: index trackers match too), houses above the per-manager cap under the house key (`shared/manager_groups.py`; under `P3_MANAGER_RULE = "legacy"` the builder caps on the raw string; under any other value the line lists breaches of that rule, so it should be empty), manager strings in the drift list, and the North America index / equity share (stored `Strategy`, which undercounts: FND-0494). It never blocks or changes the selection; an unreadable input prints `AVISOS NO CALCULABLES`. Fees in `1_Cartera` (OCF, DB entry, exit) are brought to one scale in `shared/fee_scales.py`.

**Closed 12 months, span gate, net estimate (FND-0492 S3, report only):** `1_Cartera` shows `Rent. 12M cerrados % (nominal, EUR)` (like `Rent. YTD % (nominal, EUR)`: the EUR view of a foreign class, FX effect included, FND-0471) = the P2 row `return_cum` / `trailing_12m_closed` (`returns.closed_month_window`: two CLOSED month-ends exactly 12 months apart, `CLOSED_MONTH_12M_ENABLED`), its window end, and the excess against the annual objective on that basis; a fund without 12 closed months shows `N/D (<12m)`. `Rent. 1A` (rolling_1y, which drops its base month) left the report; the data-suspect panel skips `REPORT_ONLY_HORIZONS`, so the selection cannot move. With `TRAILING_WINDOW_CLOSED_MONTH_ENABLED` (FND-0438 2b) the sheet ends with the closed 1M / 3M / 6M and the annualised 3Y / 5Y columns on the same anchor, each checked against the NAV by the same gate (`check_closed_windows`), and the PIT trailing metrics use the same closed window (`shared/closed_month.py`; their cache keys carry the rule). `[GATE:REPORT_WINDOW_SPAN]` (`shared/report_reconciliation.check_window_span`, behind `REPORT_RECONCILIATION_ENABLED`) recomputes the window independently from the NAV: a fund with 12 closed months must store exactly that return, a young fund none. `Rent. neta est. 12M` = the 12-month NAV return (already net of OCF) - DB custody (`NET_ESTIMATE_DB_CUSTODY_ANNUAL`, None = unknown, 0 and labelled `PROVISIONAL, sin custodia DB (pendiente D1)`) - (DB entry + exit) / 12 x 12 (`shared/fee_scales.net_estimate_12m`); `N/D (no contratable DB)` for a class DB does not sell. The cover shows both figures renormalised over the weight that has them, with the coverage, and the chained PIT backtest against the costed pool (rotation at 25 bp per side, flat).

**Verified-genuine exemptions (FND-0394, `shared/data_exemption.py`, `shared.config.DATA_SUSPECT_EXEMPTIONS`):** the data-suspicion predicate (`shared/data_suspect.py`, `DATA_SUSPECT_ENABLED` ON since 2026-11-12 by owner decision, `shared/config.py:701-703`; OFF is the rollback) flags statistical extremes; an exemption records that a human
verified named QUANTITIES (`metric|horizon`) of one fund and its family as real (ticket with the evidence, `since` / `until` at most 180 days, reason, evidence), so they stop counting for the DEVIATION and INTEGRITY tiers; a NAV-level flag is never exempted. It warns
`DATA_SUSPECT_EXEMPTION_WARN_DAYS` (7) before `until` (cycle report and promotion output), then exempts exactly ONE more P3 build (`exemption_grace`: the first scenario created after `until`, derived from `gold.portfolio_scenarios`, no stored state), then lapses.
Consumers pass `load_effective_exemptions(conn)` to `find_suspects`; `scripts/audit/nav/data_suspect_report.py` (read-only) prints the suspects with and without them. First case: ES0116848013 (`sortino|crisis_2022`, FND-0403).

**Suspicion barriers (FND-0394 phase 2, all behind `DATA_SUSPECT_ENABLED`, ON since 2026-11-12; with it OFF, the rollback, nothing is read, printed or changed):** (1) live scorer: `load_fund_metrics_for_scoring` adds `data_suspect_reason` (every share class of a suspect family) and `exemption_grace`; `check_hard_filters` returns the reason (`data_suspect: ...`, after the data hold, before the data-eligibility rules); a fund in its one grace build stays eligible and carries `exemption_grace: ...` in `fund_scores.notes` and `score_detail`. (2) promotion gate `D-DATA-SUSPECT` (`GATE_DATA_SUSPECT`, `shared/governance/controls.py:172-176`, status ENFORCED): a suspect fund in the scenario is a soft blocker covered by `--accept-alarms` + `--ap`; an unreadable panel refuses (fail closed). (3) PIT backtest: at EACH date the predicate judges the metrics observable then (`pit_suspect_reasons`, months of NAV as the sample size) and feeds the scorer's own filter through `data_suspect_reason`; only the exemption registry is today's decision (grace excluded); part of the cache key only when ON. Read the diff before anyone switches it on: `python scripts/audit/nav/data_suspect_report.py --diff` (read-only, eligible set OFF versus ON, PRODUCTION funds marked).
**Groups without a valid outlier test (FND-0438, rule b3 of `shared/p2_dq_gate.py`):** a metric group whose MAD is 0, or where a value INSIDE the metric's mathematical domain can reach `DATA_SUSPECT_MIN_DEV`, is withdrawn from the predicate and logged (`data_suspect.skipped_groups`): its z cannot tell a fault from an ordinary
value. Measured 2026-12-13: 512 of 512 suspects were such values (507 `max_dd_pctile_self|rolling_10y` at real, 5 `short_liquidity_flag|rolling_6m`).
**Leftover rows are not read (FND-0438, `shared/metric_run_version.py`):** the scorer, the suspicion panel and the P2 audit drop a `fund_metrics` row older than the version its fund and family were last evaluated on (`control.fund_metric_family_state`); a fund or family without state is not judged. The scorer prints how many.
**Degenerate ratios (structural rule for money-market / constant-NAV funds, FND-0404):** a Sharpe / Sortino / return-to-volatility row whose OWN volatility denominator (`vol_ann` of the same horizon or regime; the smallest across nominal and real variants) is below
`DATA_SUSPECT_LOW_VOL_FLOOR` (0.005 = the first SRRI boundary: volatility < 0.5% is risk class 1; 0 = off) is arithmetic on a near-zero denominator and does not count for the DEVIATION or INTEGRITY tier. It reads the denominator the fund has, never its nature or name; an unknown
denominator is not degenerate; the fund's other metrics still count; `degenerate_hits` / the report list every withdrawn row; the PIT run applies it with the `vol_ann` observable at each date. Measured 2026-11-09: 150 of the 153 adequate ratio rows at |z| >= 20 sit under the floor. It makes
the per-fund exemption unnecessary for this class (IE00B3L10570); the rule does not change what P2 publishes (that root-cause option is a separate decision).

### Data-freshness gate (`data_freshness.py`)

`scripts/launch/p3_build_portfolio.py` checks input freshness **before** scoring or persisting and
exits `P3_EXIT_STALE_INPUTS` (2) if it fails: the 10th percentile of each active fund's newest
monthly NAV, the last valid date of each regime input, the newest harvest, and that at least
`P3_MIN_UNIFORM_METRICS_SHARE` of the active funds have their metrics on ONE `CALC_VERSION` (a partial
refresh after a version bump would mix incomparable metrics). The check is universe-level (a few frozen
funds do not block a run); limits live in `shared/config.py::P3_FRESHNESS_MAX_AGE_DAYS`.
`--allow-stale` overrides (and is audited: `P3_STALE_BYPASS` rows in `ingestion_log` before anything is scored; see `NORMAS_IMPLEMENTACION.md` §5d); `--dry-run` only warns.
A composite regime input (`ipc_yoy_avg` = mean of the ES and EU CPI legs) is also judged leg by leg against each series' own limit (`macro_legs:<input>`, `shared/macro_freshness.py`, FND-0256, `P3_MACRO_LEG_CHECK_ENABLED` ON since 2026-11-13; OFF = SHADOW: printed as "would block", never refusing): a dead leg no longer hides behind the live one.
A further universe check, `family_refresh_pending`, is STALE while any active fund whose `Fund_Nature` the family builder rewrote still awaits `run_block.py --family-nature-refresh`.

### DB tables used by P3

| Table | Contents |
|-------|----------|
| `fund_scores` | Per-fund scores by sub-portfolio and regime |
| `portfolio_scenarios` | Built portfolios per scenario |
| `portfolio_weights` | Fund weights within each scenario |

### Launcher commands

**P3 monthly report** (the PRODUCTION scenario; `--scenario ID` for another one, marked NO PRODUCCION):
```batch
scripts\launch\P3_generateReport.bat
```

**P3 point-in-time backtest (read-only on the DB; full universe is owner-run, ~20-25 min cold / <1 min warm cache):**
```batch
C:\Users\jacor\.conda\envs\des\python.exe -X utf8 scripts\launch\p3_pit_backtest.py --dry-run
C:\Users\jacor\.conda\envs\des\python.exe -X utf8 scripts\launch\p3_pit_backtest.py --sample-per-nature 4
C:\Users\jacor\.conda\envs\des\python.exe -X utf8 scripts\launch\p3_pit_backtest.py
```
Artifacts per run in `out\reports\pit_backtest\<STAMP>\` (inside the project; `--out-dir` overrides) (manifest, timings, summary, monthly table,
cost sensitivity 0/25/50 bp, hysteresis/turnover experiment, series stats, universe/short-gate coverage, all PIT scores); log in
`proyecto3/log/log_P3_pitBacktest_<STAMP>.log`; parquet cache in `proyecto3/cache/pit/` (git-ignored, `--no-cache` to bypass).
Model comparison without touching the configuration (FND-0438): `--switch NAME=0|1` (repeatable; `P3_CLASS_ACCESS_ENABLED`, `P3_FEE_AWARE_CLASS_ENABLED`, `P3_EXIT_TERMS_ENABLED`)
sets a switch for that run only and the manifest records it; the factsheet credit tier is compared with `--attribute-overlay`. `--manager-rule-grid` also writes each rule's monthly
series and weights (`manager_rule_series.parquet`, `manager_rule_weights.parquet`), its foreign-currency weight, and its result at the stated entry and exit fees.
