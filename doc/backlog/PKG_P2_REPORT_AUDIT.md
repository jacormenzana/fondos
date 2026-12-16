# Package: P2 report remediation, ticket FND-0504

One page, rewritten in place, never amended. Last rewrite: 2026-12-16 (package opened).

**Status: DEFERRED.** The code is queued as one package after the January 2027 DRAFT is built and signed off and the 12-25 freeze is lifted (owner directive, 2026-12-15).
- `revisit_by` 2027-01-18. Only the date brings the ticket back; the event text is informative.
- On 01-18, if the DRAFT is not signed off, the ticket goes back to DEFERRED with a new date.

**Quarantine until FND-0504 closes:** every `out/reports/p2/p2_metricas_*.xlsx` is unfit for decisions without a manual review of universe membership and of the real/nominal basis. This includes the reports of the 12-25 cycle and January 2027 (log 3972).
- `[CARGA MANUAL]` until slice 1 delivers the automated replacement: the `UNVERIFIED` cover banner and the R18 gate.

**Exit metric:** the slice gates below, all passing on the first report after delivery (manual close condition 265, replaced per slice by a `db_check` plus a `tests_pass` on the delivering sha). Time box: 3 sessions, one per slice.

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
| R9 | `7_Candidatos` is a parallel selection rule (breaks P#11). It colours **Beta Oil** as SRRI (`r[12]`), and its title covers 15 of 17 columns. | Removed (ruling 3). |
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
| Slice | Scope | Gate added (`db_check`) |
|---|---|---|
| 1 | R1, R2, R3, R4, R6, R18 framework, `UNVERIFIED` cover banner | 0 out-of-universe rows; 0 lost buckets; 0 mixed-basis rows or ratios; 0 ranked funds under the history floor; 100 % cell reconciliation; report built after the P2 audit |
| 2 | R5, R7, R8, R9, R12 | `crisis_2020` > 0 rows and crisis figures cumulative in-window; FX in pp/yr, n/a under the return floor; `7_Candidatos` absent |
| 3 | R10, R11, R13, R14 | every macro beta with t or p and adjusted R²; insignificant betas flagged |
| optional | R15, R16, R17, R19 | if slice 3 overruns, split into a child ticket (`SPLIT_FROM` FND-0504, DEFERRED with a date) **before** FND-0504 closes |

## 5. Backlog record
- **FND-0504:** CHG, MEDIUM, DEFERRED.
  - Logs: 3969 (opening), 3971 (rulings and units), 3972 (quarantine), 3974 (deferral).
  - 8 declared modules; manual close condition 265.
- **Links:**
  - RELATED CONFIRMED: FND-0306 (lineage fingerprint) and FND-0438 (the 12-13 clean-up, the freeze and the January DRAFT).
  - REJECTED: FND-0471, FND-0239.
- **No separate lineage ticket.** The 12-13 change is explained (FND-0438 log 3824). The remaining blind spot is that `lineage.py` v1 counts rows and does not hash content. It is recorded on FND-0306 (log 3973).
