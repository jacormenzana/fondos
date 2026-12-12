# Package: P3 report audit (DRAFT b20261130015713), ticket FND-0492

One page, rewritten in place (never amended). Last rewrite: 2026-12-12, end of S1 part 3 (0.9 done). Plan: Revision 4, approved 2026-12-12 (owner).

**Exit metric.** (1) The cover shows the backtest net of fees against the matched pool, at real fees (FND-0438 D1) or labelled PROVISIONAL. (2) 0 invariant violations on the regenerated report. (3) PRODUCTION FX <= 30 % (0.8 swap) or an owner-ruled exception (0.7). Time box: 3 sessions (S1 Phase 0, S2 Phase 1a + D5 draft, S3 Phase 2a + exit measurement).

## 1. State (read first)
- **Delivered S1 (all on `master`, `Refs: FND-0492`):**
  - `d3a5d05`: `--no-shadow` on `p3_build_portfolio.py` (0.1). A measurement build writes no R6 shadow row and prints `MEASUREMENT BUILD: no R6 evidence written` first.
  - `8730344`: `[GATE:PROMOTION_FREEZE]` (0.4). The freeze is `shared.config.P3_PROMOTION_FREEZE`, active 2026-12-12..2027-05-31.
    - Hard gate, no override; a malformed entry refuses.
    - Warns from 14 days before `until`.
    - Lifted only by deleting the entry (Phase 3 step 5).
  - `79dc4fd` + `b2d4dda`: the report seal and `[GATE:REPORT_ALTERED]` (0.5).
    - Manifest `artifacts` holds the xlsx and csv sha256; the files are read-only.
    - A report is overwritten only when it verifies MATCH; otherwise `p3_generate_report.py` exits RC 4.
    - The promotion gate refuses unless the newest report is MATCH; an ALTERED, UNSEALED or missing report refuses.
    - `scripts/audit/p3/report_integrity.py --verify` lists every report's state; `--quarantine` moves an edited report, all or nothing.
- **Tests:**
  - unit tests and PG `test_promotion_gate_negative_pg` + `test_scenario_lifecycle_pg`: 48 passed;
  - policy scanners: 252 passed.
  - No full receipt yet: it runs once, at the package delivery.
- **Live facts (12-12):**
  - `--verify`: all 38 reports are UNSEALED (written before the seal). The promotion gate therefore needs a regenerated report, which is intended.
- **N3 forensics (0.5): resolved.**
  - The 22:50 workbook (sha256 `4533278a…`) was saved by **LibreOffice Calc 26.8.3.1** at 2026-12-09 00:00:48 after 5 minutes of editing (`docProps/app.xml` `TotalTime=5`).
  - It was opened from Explorer at 23:55:25 (the Recent `.lnk`); `creator=openpyxl` is the original creator, kept by Calc.
  - No pipeline writer, scheduled task or agent session was involved: it was a manual edit (FND-0492 log 3744).
- **0.6 quarantine: done.** The 22:50 workbook, its month table and its manifest are in `out/reports/p3/borradores/quarantine/` with their hashes recorded (`.quarantine.json`). The sealed regeneration is the owner's (section 2).
- **0.10 groups: done** (`11d26e5`).
  - `shared/manager_groups.py` (29 houses, 14 hosting ManCos) and `report_integrity.py --groups`.
  - Under the house key, 6 of 26 DRAFTs breach the cap; the raw-string key catches none:
    - Amundi ×3 (12-08 17:18);
    - Deutsche Bank / DWS ×3 (11-15 00:25, including the A2 pair);
    - JPMorgan ×3 (4 October DRAFTs).
  - PRODUCTION and the 22:50 DRAFT are clean. Drift list: 0.
  - GLEIF alternative: FND-0493, deferred to 2027-06-01. Numbers on FND-0490 (log 3748).
- **0.9 done** (FND-0438 logs 3752, 3755, 3757; artifacts in `out/audit/p3_report_audit/`):
  - **A1 is selection-neutral, so 2a and 2b MERGE in S3.**
    - No live score input reads a rolling window: `momentum_rank` is the since-inception percentile; slopes, L1 and L2 are OFF; `MULT_SLOPE_*` = 1.0.
    - The suspicion predicate is the only coupling, and it flips nobody under the closed-month window. Max |z| goes from 32.9 to 42.9 (threshold 50), on `ret_vol_simple` rolling_2y of low-volatility funds. The margin is thin: re-run `replay_09a_a1*.py` after the S3 recompute.
    - Size of A1 on rolling_1y: median 1.26 pp, p90 8.3 pp; Spearman against the stored values 0.896.
  - **Group cap: not neutral.** 5 of 30 funds change, one-way turnover 7.5 %, FX 30.0 % in both. The change stays in the post-R6 batch.
  - **US-index share** from stored attributes (`Strategy` Indexado/Pasivo + North America): 17:18 DRAFT 9.0 %, 22:50 DRAFT 4.5 %, PRODUCTION 7.0 %.
    - The audit's 12.5 % includes LU0474966164 (Pictet USA Index), stored as `Activo`: P1 defect **FND-0494** (opened, not worked).
  - **Regime persistence** (PIT control run `20261205_221332`): 40 switches in 262 months; 10 whipsaws of at most 2 months.
    - Switch months carry 25.7 % of the turnover cost (23 of 91 bp/yr). A persistence rule is worth at most about 23 bp/yr.
    - Three quarters of the rotation is ranking churn inside stable regimes.

## 2. Owner actions (cmd.exe, repo root)
1. Regenerate the quarantined report, sealed: `scripts\launch\P3_generateReport.bat --scenario cartera_shock_energetico_202612_b20261208225059`.
2. FX runbook (`out/audit/fnd0325_flip/RUNBOOK.md`):
   - steps 5-6 now;
   - then `scripts\launch\P3_buildPortfolio.bat --no-shadow --dry-run`, which must print the MEASUREMENT BUILD line first;
   - then steps 7-8 with `--no-shadow` (measurement DRAFT, NOT FOR PROMOTION; the freeze refuses it anyway).
3. 0.0 (not blocking): the fees actually paid at DB (custody/platform, entry/exit, retrocessions) on FND-0438.

## 3. Next (agent)
| # | Item | Depends on |
|---|---|---|
| 0.6 | `--verify` after the regeneration: MATCH for the new file | owner action 1 |
| 0.3 | measurement DRAFT on FND-0438: diff vs the 12-08 DRAFTs and PRODUCTION (FX %, access, twins, groups); `p3_shadow_read.py` December row unchanged | owner action 2 |
| 0.7 | transitional PRODUCTION exception draft on FND-0325 (2027-01-31 = review milestone) | 0.3 numbers |
| 0.8 | swap-vs-exception table (DB-accessible, entry = exit = 0, non-duplicate, non-exposed substitutes; full-cycle cost) | 0.3 |
| S2 | Phase 1a: generator invariants, warning block, E-01..E-08, C1, A4, G2; D5 draft by 2026-12-31 | S1 |
| S3 | Phase 2a+2b **merged** (0.9a): `trailing_window` becomes the closed-month rule for every `rolling_Ny` and momentum, CALC_VERSION bump, span gate, net estimate; in the background: timeseries recompute, PIT cold run, T3 windows; then re-run `replay_09a_a1*.py` | S2 |

## 4. Deviations from the plan (recorded)
- The seal logic is a small module, `proyecto3/src/report_seal.py`, shared by the generator, the gate and the CLI, so the promotion command does not import the report module. The plan's inventory named the gate and the CLI, not the module.
- The seal gate has a kill switch (`P3_REPORT_SEAL_GATE_ENABLED`, ON; False prints and blocks nothing), like every other P3 gate.
- The earlier claim that "openpyxl rewrote the file" was wrong: LibreOffice wrote it (section 1).
