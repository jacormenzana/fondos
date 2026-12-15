# Package: P3 report audit (DRAFT b20261130015713), ticket FND-0492

One page, rewritten in place (never amended). Last rewrite: 2026-12-15 (status check, read-only). **Package CLOSED:** FND-0492 closed 2026-12-12 23:04 as `CODE_FIX`, release `R2026.12-P3-REPORT-AUDIT`, full receipt PASS on `c9f685a` (logs 3787, 3788). Plan: Revision 4, approved 2026-12-12 (owner).

**Status 2026-12-15 (read first).**
- **Code and data are complete for every item due now.** The 14 package commits are on `origin/master`. The live metrics were recomputed at 2026-12-13 03:01 (CALC_VERSION `20261213`): `trailing_12m_closed` for 3,688 funds, `trailing_1m/3m/6m_closed` for 3,708.
- **Phase 2b is DELIVERED, not post-R6.** The owner ruled on 12-12 (FND-0438 log 3789), after this package closed, that R6 runs on the corrected model. `TRAILING_WINDOW_CLOSED_MONTH_ENABLED` has been ON since `3c52c70` (12-13, CALC `20261213`). Every trailing window (rolling_Ny, momentum, PIT) runs over closed months, and the T3 1/3/6-month columns exist (`14e3c64`).
- **No report shows the later changes yet.** The newest report is the 12-12 21:55 one (`b20261212145027`, MATCH). `report_integrity.py --verify` on 12-15: MATCH 2, UNSEALED 38. Report changes committed after it: `27355f8` (YTD / 12M headers say EUR), `8acc18d` (the Acceso DB threshold), `1923d2b` (one manager rule), `14e3c64` (T3 columns), `b3922a6` (exit-terms rule). The January model (`5ab651b`: class access, fee-aware class, 15 % house cap) is not in any report either.
- **First complete report:** the January DRAFT report. `P3_monthlyDraft.bat` writes it by itself, around 2027-01-05, after the 31 December prices. No manual regeneration is needed.
- **Promotion freeze:** extended to **2027-06-30** under FND-0438 (`76269ad`). Section 1 below still says 2027-05-31, the value when the package closed.

**Exit metric.** (1) The cover shows the backtest net of fees against the matched pool, at real fees (FND-0438 D1) or labelled PROVISIONAL. (2) 0 invariant violations on the regenerated report. (3) PRODUCTION FX <= 30 % (0.8 swap) or an owner-ruled exception (0.7). Time box: 3 sessions (S1 Phase 0, S2 Phase 1a + D5 draft, S3 Phase 2a + exit measurement).

## 1. State at closure (2026-12-12)
- **Exit, measured 2026-12-12 22:00** on the sealed report of `cartera_shock_energetico_202612_b20261212145027` (regenerated 21:55 after the owner's P2 run, batch `P2-20261212_155322-55d7a6`):
  1. **Met (PROVISIONAL, owner-accepted):** the cover shows the chained PIT backtest net of the flat 25 bp rotation cost against the costed pool: portfolio 3.77 %/yr, Sharpe 0.66, MaxDD -10.0 %; pool 3.50 %/yr, Sharpe 0.62, MaxDD -12.2 %; Sharpe difference +0.04 (90 % CI -0.13 to +0.18). Also 12M closed gross 7.94 % (100 % of invested weight) and net est. 6.03 % PROVISIONAL (51 % of invested weight; 11 of 30 classes not sold at DB).
  2. **Met:** the generator raised nothing (invariants, FND-0428 reconciliation and `[GATE:REPORT_WINDOW_SPAN]` all passed; the file was written and sealed, `report_integrity.py --verify` MATCH). Independent re-check: 30/30 held funds have a stored `trailing_12m_closed` row matching the closed-month recomputation, all windows end 2026-11, 0 span problems.
  3. **Met by the owner-ruled exception** (0.7 Option B, FND-0325 log 3771).
  - **Zero selection change, verified:** the P2 batch wrote only `trailing_12m_closed` (7,376 rows = 3,688 funds x nominal/real, 0 timeseries rows); data-suspect verdicts identical to the pre-run snapshot (5 ISINs); scorer, builder, PIT, momentum and the golden file unchanged since before S3 (`returns.py` only gained the new function); scorer golden test 9/9.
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
  - **D5:** drafted in S2, decided by the owner 2026-12-12 and committed as `doc/decisiones/D5_STOP_REDESIGN.md` (`8a0c8b7`, FND-0438 log 3774); the three readings confirmed by the owner 12-12 with the pooled precision for C3.

- **Owner rulings 2026-12-12 (final):** 0.7 Option B, PRODUCTION held at 33.5 % FX under a transitional exception, no forced trade until the single post-R6 promotion, 2027-01-31 review only (FND-0325 log 3771); December R6 row = `b20261212145027`, post-flip (FND-0438 log 3772); D1 not blocking, net figures PROVISIONAL until the real DB terms are logged (log 3773). Exit metric (3) is met by the exception.

- **S3 = Phase 2a, zero selection change** (owner order: `trailing_window`, momentum, PIT and scorer golden untouched, so 2a and 2b do NOT merge; 2b stays post-R6):
  - A1: `returns.closed_month_window` (two closed month-ends exactly 12 months apart, both required) stored as `return_cum` / `trailing_12m_closed`, nominal and real, by the risk family behind the bundle flag `CLOSED_MONTH_12M_ENABLED`; no row for a fund without 12 closed months. Report only: the data-suspect panel skips `REPORT_ONLY_HORIZONS`.
  - N4: 1_Cartera `Rent. 12M cerrados % (nominal)` + window end + excess on that basis (`N/D (<12m)` for a young fund); `Rent. 1A` left the report; `[GATE:REPORT_WINDOW_SPAN]` (`shared/report_reconciliation.check_window_span`) recomputes the window independently from the NAV. YTD stays in the FND-0428 gate.
  - G1: `Rent. neta est. 12M` (NAV 12M, already net of OCF, - DB custody (None: 0, PROVISIONAL) - (DB entry + exit) / 12 x 12); `N/D (no contratable DB)`; cover: gross and net renormalised over the weight with data, with coverage, plus the chained PIT backtest vs the costed pool.
  - Read-only preview on the 12-12 DRAFT's 30 funds (live NAV): P2 and the gate agree 30/30, all windows end 2026-11, |12M closed - rolling_1y| median 1.00 pp, max 3.80 pp. Data-suspect verdicts snapshotted before the P2 run (5 ISINs) for the zero-change check.

## 2. Owner actions (cmd.exe, repo root)
1. Done: the quarantined report was regenerated and sealed (MATCH).
2. Done 12-12: the S3 P2 run (15:53-16:01, 3,708 funds, 0 errors) and the sealed report (21:55, MATCH). **Still open on 12-15:** revert `.claude/settings.local.json` (`git checkout -- .claude/settings.local.json`). It does not affect the receipt (a clean clone of the commit), but it blocks a promotion (`GATE:CODE`). It can wait: the freeze refuses every promotion until 2027-06-30. Due before the July promotion.
3. Done 12-12: flip `6995ff6` (full receipt PASS, 9,530), P1 -> P2 -> P3. DRAFT `cartera_shock_energetico_202612_b20261212145027`; promotion refused (freeze, no sealed report, `GATE:CODE` on the owner's modified `.claude/settings.local.json`). The real build ran without `--no-shadow` (only the 12:58 dry run had it): see 0.3.
4. 0.0 (not blocking): the fees actually paid at DB (custody/platform, entry/exit, retrocessions) on FND-0438. **Owner date: 2027-01-31** (FND-0438 log 3910). Until then every net figure stays PROVISIONAL. Once they are logged, `NET_ESTIMATE_DB_CUSTODY_ANNUAL` relabels the figures with one report rerun.
5. Done: 0.7 ruled Option B (exception).
6. D5: done and confirmed (no open point).
7. ~~After closure: rotate the `backlog_writer` password.~~ **Stopped by the owner on 2026-12-14** (FND-0438 logs 3917, 3918): the password stays. Masking credentials in test output is FND-0480: its test part is batch 0b item 1, its `shared` part is batch 1.

## 3. Next (agent)
| # | Item | Depends on |
|---|---|---|
| 0.3 | **done** (FND-0438 log 3769): FX 30.0 % (12-08 DRAFTs 39.0 %, PRODUCTION 33.5 %); access 19/30; overlap 26/30 and 24/30 with the 12-08 DRAFTs, 20/30 with PRODUCTION; 0 group breaches; 1 suspected tracker pair. December's R6 row is now this build (no `--no-shadow`); agent reading: keep it (post-flip universe, normal later build under the reading rule; append-only) | — |
| 0.7 / 0.8 | **ruled** Option B (log 3771); the swap table stays on log 3770 for reference | — |
| C6 | survivorship margin for D5: moved to **FND-0499** (measured 0.11 %/yr and 0.06 pt of drawdown; READY_FOR_DEPLOY). Committed under `scripts/audit/p3/` in batch 0b item 2 (`out/audit/backlog_tiers_20261214/HANDOFF_BATCH_0B.md`) | after the 12-25 cycle |
| Close | **done**: receipt PASS `c9f685a`, FND-0492 CLOSED 2026-12-12 23:04 (`R2026.12-P3-REPORT-AUDIT`) | — |
| 2b | **done**: ON since `3c52c70` (CALC `20261213`, owner ruling FND-0438 log 3789), recomputed 12-13 03:01; T3 1/3/6-month columns in `14e3c64` | — |
| Jan report | Check the January DRAFT report, the first one with every change: `report_integrity.py --verify` MATCH, no `[GATE:REPORT_INVARIANT]` / `[GATE:REPORT_WINDOW_SPAN]` refusal, EUR headers, T3 columns, Acceso DB threshold, warning block | ~2027-01-05 |

## 4. Deviations from the plan (recorded)
- The seal logic is a small module, `proyecto3/src/report_seal.py`, shared by the generator, the gate and the CLI, so the promotion command does not import the report module. The plan's inventory named the gate and the CLI, not the module.
- The seal gate has a kill switch (`P3_REPORT_SEAL_GATE_ENABLED`, ON; False prints and blocks nothing), like every other P3 gate.
- The earlier claim that "openpyxl rewrote the file" was wrong: LibreOffice wrote it (section 1).
- Two invariants move from S2 to S3, with the closed-month window: the per-period span check and the independent closed-month re-derivation of the headline returns. On the current rolling window (A1) they would refuse every report, including the monthly DRAFT task.
- The warning block reads `fund_master.Strategy` (declared in `SELECTION_EXEMPT`, report only). `Geography` is stored in English ("North America"); the SCHEMA_REFERENCE row still lists Spanish values (doc drift, not fixed here).
- `scripts/audit/p3/b5_report_vs_gold.py` reads the weight cell both ways (fraction since S2, percent in older reports).
- S3: 2a and 2b do not merge (owner order 12-12 overrides the 0.9 merge rule): only the new horizon, `trailing_window` untouched.
- S3: the PROVISIONAL label sits in the net column's header and on the cover lines, not in each cell (a cell holds a number); setting `NET_ESTIMATE_DB_CUSTODY_ANNUAL` relabels both.
- S3: the cover's backtest line uses the PIT engine's flat 25 bp per side on the realised rotation, labelled PROVISIONAL; owner ruling 12-12: accepted for exit metric (1). The per-fund fee imputation (plan 2a (b)) is deferred to the FND-0438 cost study once the real DB fees (D1) are logged.
- S3: the span gate shares the `REPORT_RECONCILIATION_ENABLED` switch with the FND-0428 reconciliation gate (no new switch).
- After closure (12-12/13, FND-0438 log 3789): the owner ruled that R6 runs on the corrected model. Phase 2b, kept post-R6 in S3, was therefore delivered under FND-0438 (`14e3c64` shipped OFF, `3c52c70` ON with CALC `20261213`). The promotion freeze moved from 2027-05-31 to 2027-06-30 (`76269ad`).

## 5. Audit items still open (12-15; none blocks a report)
| Item | Where it stands | Owner of the work | When |
|---|---|---|---|
| Net figures PROVISIONAL; per-fund fees in the backtest (2a (b)) | Waiting for the real DB fees (D1) | owner, then FND-0438 cost study | D1 by 2027-01-31 |
| A2: one sub-fund held through two classes (DWS pair) | Shown in the warning block; the `fund_family_id` repair is not done | FND-0444 (IN_PROGRESS) | after R6 |
| A2b: US index overlap; LU0474966164 stored as `Activo` | Shown in the warning block; no cap | FND-0437 (DEFERRED), FND-0494 (OPEN) | after R6 |
| T2: 4_Rotacion sheet empty | `ROTATION_COST_GATE_ENABLED=False` | FND-0158 (BLOCKED) | after R6 |
| G4: look-through credit | Owner ruling: FND-0402 waits as a whole | FND-0402 (BLOCKED) | July 2027 |
| Currency-effect column for YTD / 12M ("fix 2" of the IE00B8JDQ960 case) | Not built; deferred until after FND-0492, no code yet | FND-0471 (IN_PROGRESS) | not scheduled |
| T1 NAV chart, G3 portfolio risk metrics, R2 typed cells, T4 VIX / China rate | Partial or optional; "later" in the plan | none | not scheduled |
| N2: PRODUCTION 33.5 % non-EUR | Owner exception (0.7 Option B); review 2027-01-31 | FND-0325 | single promotion after R6 |
| X3, B1, N7 (Shock target, alpha, regime whipsaw) | R6 governance (D5, FND-0429) | FND-0438 | R6 verdict |
| Doc drift: `SCHEMA_REFERENCE.md` lists Geography in Spanish (stored in English) | Not fixed | none | not scheduled |
