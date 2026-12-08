# Handoff: FND-0325, package `Asset_Currency` (EFFECTIVE), state of 2026-12-08 late morning

Rewrite this page in place, never amend it. It is the package's decision record and the next session's start. Approved plan (owner 2026-12-08, "Approve as written"):
S1 FND-0483 `asset_currency_source` · S2 class-tail fix + retraction · S3 sealed NAV/FX ground truth · S4 factsheet M2 fallback · S5 hermetic end-to-end test · S6 replay,
counts, handoff, one full receipt. Then FND-0486 (Development_Status of EM funds), then nothing from FND-0487 (deferred to 2027-03-01).

## 0. Owner decisions (2026-12-08, logs 3697 FND-0325 / 3698 FND-0483)
1. `Asset_Currency` = EFFECTIVE: the portfolio's currency exposure BEFORE the class hedge. The class currency (`Fund_Currency`) is never an asset currency.
2. Source hierarchy: KIID / name primary; the DB factsheet cross-validates (M1) and fills ONLY when the primary gives nothing (registry `allowed_states` =
   NOT_DISCOVERED, SECONDARY_HELD).
3. Ground truth for the S4 thresholds = realised NAV vs FX returns (B4 method) on a sealed sample, pre-registered here BEFORE the draw.
4. Factsheet fallback: `min_consecutive_editions = 1`, a config constant.
5. Closure gate: full suite, this record / `HANDOFF_FUND_RELIABILITY.md` updated, NULL-fill and discrepancy counts reported BEFORE FND-0486 starts. Full P1
   persistence + reader coverage in tests (the FND-0484 `KeyError` lesson).

## 1. Done
| Step | Commit | State |
|---|---|---|
| S1 | `32f1139` (Refs FND-0483) | `fund_master.Asset_Currency_Source` (`kiid`, `name`, `factsheet`, `unreproduced`, `wrong_doc`), derived on the effective value; the writer names it only once the column exists (`[NORM-024]`). **Owner: apply the DDL** (line in §3). Collision FND-0384 ruled NONE (adjudication 106) |
| S2 | `4f8503c` (Refs FND-0325) | class-tail guard of the name detector + retraction (`ACY_RETRACT`), behind `ASSET_CURRENCY_CLASS_TAIL_ENABLED` **OFF**; replay `scripts/audit/p1/asset_currency_replay.py` |

S2 replay (2026-12-08, 2,937 funds, all three checks PASS): 402 retractions, all `class_tail` (EUR 262, USD 131, GBP 5, CHF 2, JPY 2). The factsheet top currency equals
the old value for 182 and differs for 182; 38 have no edition. It often prints the class currency (LU0128488383 Pictet USD Govt Bonds: Euro 99.87 %), so it is NOT ground
truth. PRODUCTION counted non-EUR stays at 30.0 %; the unknown share goes from 54.5 % to 59.0 % (newest DRAFT `..._202612_b20261206020252`: 50.0 % to 59.0 %).
5 moves are held: DE000A0X7541, FR00140081Y1, IE00B8JDQ960, LU0826453069, LU1046421795. Residual, not the class tail: "EUR." as the Europe abbreviation
("FIDELITY EUR.DYNAMIC GROWTH", "JPMORGAN EUR STRAT GROWT"), "EASTERN EURO"; S3 / S4 measure them.

Baseline (step 1, log 3696): stored NULL 2,086 · EUR 554 · USD 254 · MCY 28 · GBP 10 · CHF 3 · JPY 2. NULL with a usable edition 1,829 (top share >= 0.7: 960).

## 2. Next: S3, then S4-S6
- **S3 (pre-registration first, written into this record BEFORE any draw):** the population (funds with a usable currency breakdown, a NAV series and a stored or
  candidate value), the regression (monthly class NAV returns in the class currency on EURUSD / EURGBP / EURJPY / EURCHF returns, B4 method: find it in
  `doc/audit/` before writing), the window, the decision rule that turns betas into a "true" exposure currency or MCY, the sample size and the seed. Seal the
  sample (hash of the ISIN list) before reading any outcome; holdout kept apart for S4.
- **S4:** factsheet M2 fallback only when the primary is NULL, writes `Asset_Currency_Source = 'factsheet'`, own switch OFF, `min_consecutive_editions = 1` in
  config; single-currency and MCY thresholds calibrated on S3; then calibrate the ACY M1 materiality (the FND-0484 waiver).
- **S5:** hermetic end-to-end test: `run_block` on a throwaway PG with every switch ON (none exists today: `tests/test_db_fail_soft_block_pg.py` says why).
- **S6:** universe replay (extend `asset_currency_replay.py` with S4), exposure KPI before / after, NULL-fill and discrepancy counts, this record, one full receipt.

## 3. Owner actions (cmd.exe)
```
cd /d C:\desarrollo\fondos
C:\Users\jacor\.conda\envs\des\python.exe scripts\mig\fondos\migrate_fund_master_source_column.py --column asset_currency_source
C:\Users\jacor\.conda\envs\des\python.exe scripts\mig\fondos\migrate_fund_master_source_column.py --column asset_currency_source --apply
```
Dry run first (read-only, RC 0). `--apply` adds one nullable column with a CHECK, in one transaction; it refuses while a cycle holds the lock (RC 3).
No switch flip is asked now: `ASSET_CURRENCY_CLASS_TAIL_ENABLED` waits for S3 / S4 (flipping it alone raises the unknown share to 59 % until S4 fills it).

## 4. Rules
- Preflight first; WSL keepalive before database work; leave `SKILL.md` and `.claude/settings.local.json` alone; interpreter `C:\Users\jacor\.conda\envs\des\python.exe`.
- Write regexes with the Write / Edit tools, never in a bash heredoc (it turns `\b` into a backspace: happened in S2, caught by the probe).
- Measure before deciding; no live write, switch flip, P1 pass or promotion without the owner's order. `FONDOS_ACTOR=agent:claude-opus-5-5`; trailer `Refs: FND-0325`
  in the last paragraph with Co-Authored-By; collision pairs: decide them yourself. One full receipt at the end of the package (background).

## 5. Starter prompt
```
Read doc/backlog/HANDOFF_FND0325.md. Run the preflight first, leave SKILL.md alone, start the WSL keepalive before database work.
This session: FND-0325 S3. Check whether the owner applied the asset_currency_source DDL. Find the B4 NAV-vs-FX method in doc/audit/, write the S3
pre-registration into the record and show it to me BEFORE drawing the sample. Then S4-S6 as the record says. No live write or switch flip without my order.
Replies in English, ultra-short, decision first.
```
