# Package: P3 report audit (DRAFT b20261130015713), ticket FND-0492

One page, rewritten in place (never amended). Last rewrite: 2026-12-12 evening, S2 (Phase 1a delivered, D5 drafted) plus 0.3 / 0.7 / 0.8 after the owner's post-flip cycle. Plan: Revision 4, approved 2026-12-12 (owner).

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
- **0.6 quarantine: done.** The 22:50 workbook, its month table and its manifest are in `out/reports/p3/borradores/quarantine/` with their hashes recorded (`.quarantine.json`). The owner regenerated it: the new file verifies MATCH (sealed 2026-12-12 11:57:34 UTC). The quarantined copy reads UNSEALED because it predates the seal; its sha256 is recorded.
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

- **S2 = Phase 1a delivered** (no selection change: scorer and builder untouched):
  - `4f3d8c1` report truth: E-01 CLI label "CLI Alemania (proxy zona euro)"; E-02/E-03 5_Macro on 36 calendar months, a missing month is a SIN DATO row and MM3/MM6 never span it; E-04 2_Regimen marks carried-forward cells `*` and prints the last published month per column; E-05 PLANO trend; E-06 objective at 2 decimals; E-07 uninvested cash vs money-market weight (16.5 % on the 17:18 DRAFT); E-08 3_Backtesting in one unit (fractions, `(pp)` headers, non-overlap note); C1 prints NO; A4 cover SRRI (17:18 DRAFT: KIID 2.7 / realised 3.7, |diff| >= 1: 25, >= 2: 8); G2 OCF / DB entry / exit columns, one scale in `shared/fee_scales.py` (also used by S3's net estimate).
  - `25914d0` warning block (`proyecto3/src/report_warnings.py`, WARN only) on the cover and in the promotion printout: suspected same-underlying pairs across any manager, houses above the cap (house key), drift names, North America index / equity share. 17:18 DRAFT: Amundi x3 and three tracker pairs; PRODUCTION: the DWS pair.
  - `f5d3758` generator invariants (`check_invariants`, `[GATE:REPORT_INVARIANT]`, raises before the file is written): unique holding identity, weights + declared cash = 1, a legend line for every metric header, one number format per column and `%` headers hold fractions (Peso, DD corto 6M and Vol ajustada 3M moved from percent units to fractions).
  - **Exit check of Phase 1a:** the 12-08 17:18 DRAFT regenerated into the scratchpad with the live DB: 0 invariant violations, sealed, warning block with the Amundi trio (110 s).
  - Found and fixed on the way: the launcher e2e stub tree lacked `report_seal.py` since S1 (`79dc4fd`), 23 e2e tests red; now copied.
  - **D5:** drafted in S2, decided by the owner 2026-12-12 and committed as `doc/decisiones/D5_STOP_REDESIGN.md` (three [reading] points to confirm by 12-31).

## 2. Owner actions (cmd.exe, repo root)
1. Done: the quarantined report was regenerated and sealed (MATCH).
2. Done 12-12: flip `6995ff6` (full receipt PASS, 9,530), P1 -> P2 -> P3. DRAFT `cartera_shock_energetico_202612_b20261212145027`; promotion refused (freeze, no sealed report, `GATE:CODE` on the owner's modified `.claude/settings.local.json`). The real build ran without `--no-shadow` (only the 12:58 dry run had it): see 0.3.
   - Optional: `scripts\launch\P3_generateReport.bat --scenario cartera_shock_energetico_202612_b20261212145027` (sealed DRAFT report; also the S3 exit baseline).
3. 0.0 (not blocking): the fees actually paid at DB (custody/platform, entry/exit, retrocessions) on FND-0438.
4. **0.7 / 0.8 ruling (FND-0325 log 3770):** swap LU1873128927 -> FR0000447823 (a broker trade the system cannot record while the freeze stands, unless you order a one-off freeze exception) OR the transitional exception (PRODUCTION held at 33.5 % until the post-R6 promotion; 2027-01-31 review).
5. D5: done (owner values 2026-12-12). Confirm or correct the three [reading] points of `doc/decisiones/D5_STOP_REDESIGN.md` before 2026-12-31 (C3 pass rule >= 3.2 %, C3 regimes, C3 failure = STOP).

## 3. Next (agent)
| # | Item | Depends on |
|---|---|---|
| 0.3 | **done** (FND-0438 log 3769): FX 30.0 % (12-08 DRAFTs 39.0 %, PRODUCTION 33.5 %); access 19/30; overlap 26/30 and 24/30 with the 12-08 DRAFTs, 20/30 with PRODUCTION; 0 group breaches; 1 suspected tracker pair. December's R6 row is now this build (no `--no-shadow`); agent reading: keep it (post-flip universe, normal later build under the reading rule; append-only) | — |
| 0.7 / 0.8 | **drafted** (FND-0325 log 3770): the smallest swap is ONE fund: LU1873128927 (GBP money-market fund, 5.5 %) -> FR0000447823 (EUR money-market fund, in the 12-12 DRAFT), FX 33.5 -> 28.0 %, stated fees 0 on both sides; or the transitional exception | owner ruling (action 4) |
| C6 | survivorship margin for D5 (830 retired 2022-2026 vs survivors by nature, read-only) | before R6 |
| S3 | Phase 2a+2b **merged** (0.9a): `trailing_window` becomes the closed-month rule for every `rolling_Ny` and momentum, CALC_VERSION bump, span gate, net estimate; in the background: timeseries recompute, PIT cold run, T3 windows; then re-run `replay_09a_a1*.py` | S2 |

## 4. Deviations from the plan (recorded)
- The seal logic is a small module, `proyecto3/src/report_seal.py`, shared by the generator, the gate and the CLI, so the promotion command does not import the report module. The plan's inventory named the gate and the CLI, not the module.
- The seal gate has a kill switch (`P3_REPORT_SEAL_GATE_ENABLED`, ON; False prints and blocks nothing), like every other P3 gate.
- The earlier claim that "openpyxl rewrote the file" was wrong: LibreOffice wrote it (section 1).
- Two invariants move from S2 to S3, with the closed-month window: the per-period span check and the independent closed-month re-derivation of the headline returns. On the current rolling window (A1) they would refuse every report, including the monthly DRAFT task.
- The warning block reads `fund_master.Strategy` (declared in `SELECTION_EXEMPT`, report only). `Geography` is stored in English ("North America"); the SCHEMA_REFERENCE row still lists Spanish values (doc drift, not fixed here).
- `scripts/audit/p3/b5_report_vs_gold.py` reads the weight cell both ways (fraction since S2, percent in older reports).
