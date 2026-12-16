# Package: P2 report remediation, ticket FND-0504

One page, rewritten in place, never amended. Last rewrite: 2026-12-16 (slices 1 and 2 delivered, slice 3 report part delivered).

**Status: OPEN, being worked.** The owner revoked the deferral to 2027-01-18 on 2026-12-16 (transition 1248). The P2 report is a standalone output that does not feed P3 (ruling 1), so its fixes are not held for the January DRAFT.
- Slices 1 and 2 are delivered before the 12-23 18:00 code cut-off, so the 12-25 cycle writes a gated report.
- Slice 3: R13 and R14 are delivered. R10 and R11 are P2 calculation changes, built after the January 2027 DRAFT sign-off (owner ruling 2026-12-16, below). P3 is not touched.

**Quarantine, replaced by the gate.** From slice 1, every `p2_metricas_*.xlsx` opens with `PUERTA DE CONTENIDO: VERIFICADO | NO VERIFICADO` on `0_Portada` and has a `<report>.gate.json` beside it.
- A NO VERIFICADO workbook is unfit for decisions.
- Reports written before slice 1 stay quarantined (log 3972).

**Exit metric:** the slice gates below, all passing on the first report after delivery. Manual close condition 265 is replaced per slice by its check plus a `tests_pass` on the delivering sha. Time box: 3 sessions, one per slice.

## 1. Object and evidence
- **What is audited:** `proyecto2/src/analysis/export_metrics.py`, a 13-sheet Excel workbook written by `scripts/launch/P2_calculateIndicators.bat` after every P2 pipeline.
- **How it was checked (2026-12-15, read-only):**
  - an independent pivot reconciled the workbook cell by cell against `gold.fund_metrics`: 3 sheets, 3,716 funds;
  - point lookups and aggregates were run on the live store.
  - The raw evidence is kept outside git in `out/audit/p2_report_audit_20261215/`: `recon.py` and the rebuilt workbook.
- **Verdict:** the values match the database. There are 0 real mismatches; 43 cells differ in the last digit (SQL rounds half-up, Python half-to-even). What the report *presents* is not reliable.
- **Numbers are dated 2026-12-15** and will move with the 12-25 cycle. The exit checks are absolute (0 or 100 %), so the change does not affect them.

## 2. Rulings (owner, 2026-12-15, binding; log 3971)
1. **Role.** The P2 report is an analyst diagnostic and quantitative audit artifact. Selection and decisions belong to P3 only.
2. **Basis.** Never mix real and nominal in one row or ratio.
   - Nominal for market comparisons, risk-return ratios (Sharpe, return/drawdown), crisis sheets and macro betas.
   - Real figures appear only in a labelled capital-preservation block. That block shows **both** of these (owner answer 2026-12-16):
     - `real (IPC)`: the stored `real_flag = 1` return, deflated by IPC only, not IPC+M3;
     - `margin vs IPC+M3+2 %`.
   - Margin units: the annualised return over horizon H minus the annual IPC+M3+2 % objective, averaged over the same H months. It is annual minus annual, never cumulative minus annual.
     - It uses `shared/objective.py` (`objective_annual`, `aspiration_annual`).
     - A missing IPC month gives no value. A missing M3 counts as 0.
     - Fewer common months than H gives n/a, never 0. The header states the month coverage.
3. **Remove `7_Candidatos`.** P2 applies no screening thresholds of its own.
4. **Output split.** The Excel is a sealed monthly audit snapshot, Apache Superset handles interactive analysis, and the HTML dashboard (`proyecto2/src/reports/rolling_dashboard.py`) is retired.

## 3. Findings and recommendations (R1-R19)
| R | Finding (evidence 2026-12-15) | Approach |
|---|---|---|
| R1 | 812 of 3,716 ranked funds out of the universe; 105 of 709 in `7_Candidatos`. The cover counts 3,775 funds against a universe of 2,942. No query reads `in_current_universe`. | One universe predicate shared by every query; an appendix sheet for out-of-universe funds, with the reason; cover counts from the same predicate. |
| R2 | `build_srri` (~line 605): `ws.append([])` creates no cells, so `max_row` does not move and the title overwrites the last bucket (SRRI 7, 140 funds, on 12-13). | Explicit row cursor in every builder; NULL shown as "no calculable"; test: buckets sum to the population. |
| R3 | Every ranking mixes a real return with nominal Sharpe/Sortino/DD. `4_Riesgo` divides real by nominal. About 30 joins each carry their own `real_flag`. | One column spec (metric, horizon, basis, unit, decimals) drives every sheet; the header states the basis. |
| R4 | 30 of the top 50 in `4_Riesgo` have fewer than 36 months; number 1 has 12 months. | 36-month and NAV-freshness floor from existing config; "Meses" and "Último NAV" on every ranking. |
| R5 | One `batch_id` showed different data on 12-13 and 12-15. The cause is known: the owner clean-up (FND-0438 log 3824). The report prints no data state. | Cover fingerprint **reusing `shared/governance/lineage.py`** (FND-0306, no second fingerprint): row count, max `load_ts`, generator sha, vintage breakdown. The in-place-edit blind spot is on FND-0306 (log 3973). |
| R6 | 43 last-digit differences, from rounding in SQL. | Unrounded values, rounding by `number_format`. |
| R7 | `6_Crisis` shows annualised returns for 12-20 month windows; `crisis_2020` has 0 rows; it sorts by upside (2022 rallies +116 %). | Cumulative in-window return and `max_dd`; rank on `crisis_stress_score_mdd`; compute 2020 or drop it. |
| R8 | The Ret/DD ratio mixes bases and has no history floor; the 15 % cap appears nowhere. | Calmar-type ratio on one basis, 36-month floor, flag from `PORTFOLIO_NET_BAND_DD_CAP`. |
| R9 | `7_Candidatos` is a parallel selection rule (breaks P#11). It colours **Beta Oil** as SRRI (`r[12]`), and its title covers 15 of 17 columns. | Removed (ruling 3); delivered in slice 1. |
| R10 | 23 macro betas with no adjusted R² and no t or p; 8 % show as 0.0000; an R² ≥ 0.5 is shown red (Monetario median 0.62). | Store the adjusted R² and a significance flag; show standardised, significant betas. P2 calculation change plus a `CALC_VERSION` bump. |
| R11 | Alpha persistence uses at least 8 overlapping windows; 316 funds have fewer than 12. | Count of independent windows plus a binomial band; hidden below a floor. |
| R12 | The FX share of return explodes near zero return (±500 % on 12-13). | Contribution in pp per year; share n/a under a return floor; `FX_CONTRIBUTION_PP_LIMIT` flag. |
| R13 | 13 sheets of about 3,700 rows each; stale labels ("pipeline v10"); duplicate headers; ES/EN mix. | Summary sheet first, then one sheet per question; headers generated from the spec, in one language. |
| R14 | Money-market and equity funds share one ranking. | Rank within `Fund_Nature`, plus the category percentile. |
| R15 | The report keeps no memory of earlier runs. | Snapshot per run; deltas on the summary sheet. |
| R16 | No charts. The HTML dashboard has not been produced since 2026-08-01. Three reporting surfaces. | A few mandate charts in the Excel; Superset for exploration; HTML retired (ruling 4). |
| R17 | 94 s runtime; about 200 self-joins on 1.55 M rows; 50 workbooks (139 MB) with no retention. | One wide read or a `gold` wide matview shared with Superset; keep the last 10 runs plus month-ends. |
| R18 | 26 tests check structure only. The export runs **before** the P2 audit. `--min-fondos` only warns. | Content gate after the P2 audit in the launcher; non-zero exit and `UNVERIFIED` on the cover when it fails. |
| R19 | The P2 workbook is not sealed (P3's is). | Reuse the P3 report seal; verify it, but do not gate on it (P2 is not a promotion input). |

**Files this package may change:**
- `export_metrics.py`
- `scripts/launch/P2_calculateIndicators.bat` and `scripts/launch/P1P2_runCycle.bat`: post-audit order, gate, dashboard flag
- `shared/objective.py`: read-only use
- `proyecto2/src/writers/metrics_writer.py` and `proyecto2/src/pipeline/run_pipeline.py`: provenance
- `proyecto2/tests/analysis/`
- `rolling_dashboard.py`: retirement
- the Superset datasets (P4)

## 4. Slices and their gates (one full receipt per slice)
| Slice | Scope | Gate (R18 check in the export) | State |
|---|---|---|---|
| 1 | R1, R2, R3, R4, R6, R9, R18 framework, cover banner | UNIVERSE, SRRI_BUCKETS, BASIS, HISTORY, COMPLETENESS, RECONCILIATION, UNIQUE_KEYS: FAIL = NO VERIFICADO; AUDIT_ORDER: WARN until the launcher change | delivered 2026-12-16 |
| 2 | R5, R7, R8, R12 | CRISIS_INVARIANT (cumulative in-window ≥ max DD of the window, else FAIL); crisis headers cumulative, never annualised; FX in pp/yr; `crisis_2020` dropped with its reason (see below) | delivered 2026-12-16 |
| 3 | R13, R14 (report); R10, R11 (P2 calculation) | RANK_WITHIN_NATURE; headers in Spanish only (test); every macro beta with t or p and adjusted R², and insignificant betas flagged (R10, pending) | R13/R14 delivered 2026-12-16; R10/R11 after the January DRAFT sign-off |
| optional | R15, R16, R17, R19 | if slice 3 overruns, split into a child ticket (`SPLIT_FROM` FND-0504, DEFERRED with a date) **before** FND-0504 closes | |

### Slice 1 as delivered
- **One read path.** Every sheet is pivoted in Python from two static reads: the universe (`in_current_universe = 1` joined to `nav_sources`), and a panel of `fund_metrics` restricted to the universe.
  - No query is built by string concatenation, so the SQL sweep now EXPLAINs all of them; its 11 export allowlist entries were removed.
  - Each column is declared once (`Col`: metric, horizon, `real_flag`, scale, format, basis), and the header is generated with its basis suffix.
  - Each sheet's row selection is declared once (`SHEET_SELECTION`).
- **Basis.** Everything is nominal, except `3b_Preservacion`.
  - `3b_Preservacion` shows the nominal and the `real (IPC)` return, the mean IPC+M3+2 % objective over the fund's NAV window, the margin in pp, and the objective's coverage.
  - Below `P3_FUND_NAV_MIN_COVERAGE` (80 %) coverage, the margin is n/d.
  - `4_Riesgo` uses nominal/nominal, and its 2 % return filter is gone.
  - `12_Tendencia` lost its "Ret slope" columns: P2 stores `return_ann_slope` only as real. A nominal slope needs a P2 calculation change (slice 3 candidate).
- **Rankings.** A fund gets a position only with ≥ `MIN_NAV_MACRO` (36) NAV months and a last NAV ≤ `P3_FUND_NAV_MAX_AGE_DAYS` (60) days old. The rest are listed under the ranking, with no position and with the reason.
- **R9 brought forward from slice 2.** `7_Candidatos` is removed; it was a selection rule, which ruling 3 forbids, and it mixed bases. `13_Fuera_Universo` lists the out-of-universe funds with their NAV source status.
- **Gate checks.**
  - COMPLETENESS recounts each sheet's selection with a separate SQL read. It was added because development produced an empty `8_Macro_Betas` that the other checks did not see.
  - RECONCILIATION compares a seeded sample of 50 rows per sheet with an independent read, requiring exact equality.
- **Exit codes.**
  - A NO VERIFICADO report exits 0 and prints `[GATE:P2_REPORT_UNVERIFIED]` on stderr. `--strict-gate` turns it into RC 3.
  - The launchers do not pass `--strict-gate` yet. Mapping RC 3 and moving the export after the POST audit is a separate launcher change, committed only if it carries no batch risk.
- **Live run 2026-12-16** (read-only, to a scratch folder): VERIFICADO in 49 s.
  - 2,942 funds in the universe, 833 out.
  - SRRI buckets 2,904 = population, with 106 at SRRI 7 and 5 not computable.
  - 6,150 cells reconciled with 0 differences.
  - 2,820 ranked and 84 without a position in `3_Rentabilidad`.
  - AUDIT_ORDER WARN: the last FULL P2 audit is from 12-12; the data has `load_ts` 12-13.

### Slice 2 as delivered
- **R5, data state.** The cover and `.gate.json` carry the FND-0306 lineage fingerprint of the universe's `fund_metrics`, computed by `shared/governance/lineage.py` (no second fingerprint). Alongside it:
  - rows, funds and pairs;
  - the last `load_ts`;
  - rows per `algorithm_version`;
  - the generator sha with its clean flag, and the code `CALC_VERSION`.
- **R7, crisis sheet.**
  - **Columns:** per window, the cumulative return and the max drawdown, both nominal and in-window.
  - **Cumulative return:** `(1 + return_ann) ** years - 1`, with the years P2 used (`shared.annualization`: `dense_equivalent_points` / `years_spanned`, as `returns.annualized_return`). It is computed only when the window's NAV row count equals the stored `source_rows`; otherwise it is n/d.
  - **Ranked on** `crisis_stress_score_mdd` (max DD over the regime's crisis months).
  - **Validated live:** it equals `NAV_last / NAV_first - 1` for all EUR-NAV funds (p99 difference 0). The only 12 differences are USD/GBP classes whose raw rows are labelled `EUR`, and there the report follows P2's EUR view.
- **`crisis_2020` is dropped, not computed.** The window (Feb-Apr 2020) has 3 monthly NAVs, below `MIN_NAV_ROWS` (12), so `run_pipeline` writes no row. Computing it is a P2 calculation change plus a recompute: P3 reads crisis metrics, so it waits until after the January DRAFT. The sheet states the reason. This is the original slice-2 gate item "`crisis_2020` > 0 rows", replaced because today's model cannot meet it.
- **R8.** Calmar-type ratio, nominal over nominal, with the 36-month floor from R4 and the flag `Supera DD 15%` (`PORTFOLIO_NET_BAND_DD_CAP`).
- **R12.** `fx_contribution_ann` in pp per year with the flag `Supera 2 pp/año` (`FX_CONTRIBUTION_PP_LIMIT`, the P3 rule). Rows are selected on it, so funds whose return share P2 does not publish stay listed, with that cell blank (n/d).
- **Launcher change: held, not in the 12-25 cycle.**
  - Moving the export after the POST audit would make an export failure non-fatal to step 4, which changes the step-4 RC.
  - Under `P1P2P3_runCycle` the POST audit runs inside `P3_buildPortfolio`, so moving the export after it would touch the P3 flow.
  - So AUDIT_ORDER stays a WARN.
  - **Owner ruling 2026-12-16:** the change stays out of the 12-25 cycle. The cover banner and the `.gate.json` give a gated report with no batch or P3 risk.

### Slice 3 as delivered (report part)
- **R14.** Every ranking gives the global position, the position within `Fund_Nature` and the percentile within it (100 = first).
  - New gate check RANK_WITHIN_NATURE: global positions 1..N with no gaps, and nature positions and percentiles consistent with that order.
- **R13.** Generated headers and titles are in Spanish only. Examples: "Pendiente Sharpe 3A", "Percentil Sharpe categoría", "β Petróleo", "Escenario HY +300 pb", "Meses <régimen>". A test forbids English labels.
  - The summary is the cover: the gate verdict, the data state, coverage, bases and the sheet index.
- **R10 / R11 are not delivered.**
  - Both need P2 to store new statistics and to recompute (`CALC_VERSION` or a family override): the macro OLS t/p and adjusted R² for R10, the count of independent persistence windows for R11.
  - Landing them before 12-23 changes the 12-25 cycle that feeds the frozen January model, and the betas are P3 inputs.
  - **Owner ruling 2026-12-16:** build them after the January 2027 DRAFT sign-off, together with the P2 recompute that computes `crisis_2020`. Before the 12-23 18:00 cut-off nothing touches P2 statistical calculations or P3 inputs.

## 5. Backlog record
- **FND-0504:** CHG, MEDIUM, OPEN.
  - Transitions: deferred (event 1247), reopened by owner override (1248).
  - **Logs:**
    - 3969: opening
    - 3971: rulings and units
    - 3972: quarantine
    - 3974: deferral
    - 3977: slice 1 delivered, f984dfa
    - 3978: slice 2 delivered, fa818d2; the launcher change held
    - 3979: slice 1 receipt PASS; slice 3 report part delivered, 4610af9; R10/R11 to the owner
    - 3981: owner rulings on R10/R11 and the launcher
  - **Close conditions:**
    - 265: manual, the slice gates.
    - 266: manual, the first 12-25 cycle report's `.gate.json` says VERIFICADO.
    - 267: `tests_pass` on f984dfa (PASS, 10,000 tests).
    - 269: `tests_pass` on 4610af9 (PASS, 10,009 tests), covering slices 2 and 3. It replaces 268 (fa818d2), retired by event 270.
  - 8 declared modules.
- **Links:**
  - RELATED CONFIRMED: FND-0306 (lineage fingerprint) and FND-0438 (the 12-13 clean-up).
  - REJECTED: FND-0471, FND-0239.
- **No separate lineage ticket.** The 12-13 change is explained (FND-0438 log 3824). The remaining blind spot is that `lineage.py` v1 counts rows and does not hash content. It is recorded on FND-0306 (log 3973).
- **Side finding, outside this package: FND-0501 log 3980.** 10 in-universe USD/GBP classes have every monthly NAV row up to 2026-08-31 labelled `EUR`; from 2026-09-30 the rows carry the class currency.
  - It is the same September 2026 break as FND-0501.
  - P2's EUR view may convert that history twice; IE00BWY56W81 is #1 of `3b_Preservacion`.
  - It is audited after the 12-25 cycle.
