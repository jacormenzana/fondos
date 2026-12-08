# Handoff: FND-0325, package `Asset_Currency` (EFFECTIVE), state of 2026-12-08 afternoon (S3 run: truth not valid, owner decision)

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
| S1 | `32f1139` (Refs FND-0483) | `fund_master.Asset_Currency_Source` (`kiid`, `name`, `factsheet`, `unreproduced`, `wrong_doc`), derived on the effective value; the writer names it only once the column exists (`[NORM-024]`). DDL **applied by the owner** (verified live 2026-12-08). Collision FND-0384 ruled NONE (adjudication 106) |
| S2 | `4f8503c` (Refs FND-0325) | class-tail guard of the name detector + retraction (`ACY_RETRACT`), behind `ASSET_CURRENCY_CLASS_TAIL_ENABLED` **OFF**; replay `scripts/audit/p1/asset_currency_replay.py` |

S2 replay (2026-12-08, 2,937 funds, all three checks PASS): 402 retractions, all `class_tail` (EUR 262, USD 131, GBP 5, CHF 2, JPY 2). The factsheet top currency equals
the old value for 182 and differs for 182; 38 have no edition. It often prints the class currency (LU0128488383 Pictet USD Govt Bonds: Euro 99.87 %), so it is NOT ground
truth. PRODUCTION counted non-EUR stays at 30.0 %; the unknown share goes from 54.5 % to 59.0 % (newest DRAFT `..._202612_b20261206020252`: 50.0 % to 59.0 %).
5 moves are held: DE000A0X7541, FR00140081Y1, IE00B8JDQ960, LU0826453069, LU1046421795. Residual, not the class tail: "EUR." as the Europe abbreviation
("FIDELITY EUR.DYNAMIC GROWTH", "JPMORGAN EUR STRAT GROWT"), "EASTERN EURO"; S3 / S4 measure them.

Baseline (step 1, log 3696): stored NULL 2,086 · EUR 554 · USD 254 · MCY 28 · GBP 10 · CHF 3 · JPY 2. NULL with a usable edition 1,829 (top share >= 0.7: 960).

## 2. Next: S3, then S4-S6

### S3 pre-registration (written 2026-12-08 BEFORE any return was read; owner: "Approve as written", D = 0.70 and the S4 bars unchanged)
**SEALED 2026-12-08:** `doc/audit/fnd0325_s3/population.csv` sha256 `45df7250d94097641ddceac91f197b9b727c3c485aa73f3726f9fe81ab7a65b1`, 1,410 families:
Tier P 110 (calibration / holdout: equity 42 / 20, fixed income 21 / 10, mixed + alt 12 / 5); Tier S 1,300 (equity 452 / 226, fixed income 269 / 134, mixed + alt
146 / 73; 1,300 not 1,304: the seal counts months inside the 60-month window, the pre-count used 120). Script `scripts/audit/nav/acy_nav_truth.py` (`seal`, then
`run --expect-sha256 <hash>`, which refuses any other file); tests `proyecto2/tests/utils/test_acy_nav_truth_fnd0325.py`.
Method source: B4 / FND-0325 hedge audit (`doc/audit/AUDIT_B4_FX_SURVIVORSHIP.md` finding 1, `scripts/audit/nav/fx_hedge_audit.py`): monthly log returns of the
last NAV of each month, x_X = dlog(X per EUR, ECB) for X in USD, GBP, JPY, CHF (`config.EUR_FX_CURRENCIES`), OLS with intercept, 90 % = 1.645 se. B4's own
signature on ONE class is too noisy to name a currency (equity: +/- 0.5 over 60 months; hedged classes alone show E up to 0.85), so the primary tier uses a
**pair of classes of the same fund**, whose difference cancels the asset return and leaves only the currency.
1. **Unit:** the fund = `fund_family_id` (one truth per family, applied to all its classes). Excluded: WRONG_DOC, a class currency outside EUR/USD/GBP/JPY/CHF.
2. **Population (counts measured 2026-12-08, no return read):** a class with >= 36 months of NAV in the window.
   - **Tier P (pair):** U = a class stored `Unhedged` with no hedge token in its name (`detect_hedged_class_currency_from_name` None); H = a class stored
     `Hedged` whose name token equals its class currency h. U = most months, H = most overlap with U, ties by ISIN. **110 families** (92 with a usable edition;
     equity 62, flexible bond 22, mixed 15, short bond 9, alternative 2; h = EUR 91, USD 17, CHF 1, GBP 1).
   - **Tier S (single):** families with a U and no pair: **1,304** (759 with an edition, 403 fixed income).
3. **Window:** the last 60 complete months (2021-12..2026-11), at least 36 months (overlapping months for a pair). Consecutive calendar months only.
4. **Regressions.** Tier P: d = EURview(U) - EURview(H) on the four x; w_X = 1[X = h] - beta_X (an unhedged class carries -w_X x_X, the hedged one -x_h).
   Tier S: EURview(U) on the four x; w_X = -beta_X. Shares: s_X = w_X, s_EUR = 1 - sum w_X, each with its se from the coefficient covariance.
5. **Decision rule** (D = 0.70, the "top share >= 0.7" line of the baseline), top = the largest share:
   - `NOT TESTABLE`: fewer than 36 months.
   - single currency `top` (EUR or X): s_top - 1.645 se_top >= 0.70, and (Tier P) residual sd of d <= 0.006 a month (1.5 x the worst same-exposure sibling
     tracking in B4, 0.004: more means currencies outside the four, so never a single currency).
   - `MCY`: s_top + 1.645 se_top < 0.70.
   - `UNDECIDABLE` otherwise; excluded from every score and counted (silent truth = UNDECIDABLE).
6. **Tier S is admitted only by a gate fixed now:** per nature group (equity / fixed income / mixed + alternative), Tier S applied to the U class of the Tier-P
   CALIBRATION families must agree with their Tier-P label in >= 90 % of the families both decide, with >= 15 such families; a group that fails stays Tier P only.
7. **Sample = census** (no draw: the truth is computed, not labelled). **Split, seed `20261208`:** within each stratum (tier x nature group) families sorted by
   sha256("20261208:" + family_id); every third (positions 3, 6, ...) is HOLDOUT, the rest CALIBRATION. The holdout is read once, in S4, after the thresholds
   are fixed on calibration.
8. **Seal before any return is read:** `doc/audit/fnd0325_s3/population.csv` (family_id, U, H, tier, stratum, split) and its sha256 written into this record and
   committed; only then the regression script runs (read-only session), writing `truth.csv` next to it.
9. **S4 scoring fixed now:** each family weighs 1 (split evenly over its classes with an edition); a candidate NULL on a decided truth is scored wrong in
   accuracy and reported apart as coverage; reported split by the class's own hedge status (a hedged class's factsheet may print the post-hedge currency).
   Thresholds (single-currency share, MCY) chosen on calibration as the most correct fills with precision >= 0.90; **acceptance on holdout: precision Wilson
   90 % lower bound >= 0.80**, else the fallback stays OFF. The same truth scores the primary (KIID / name, class tail OFF and ON) and calibrates the ACY M1
   materiality.
10. **Known limits:** currencies outside the four load on the nearest of them (mostly USD) or show as residual; Tier P relies on the hedge labels being right
    (stored AND name token required); 92 / 110 families is a thin holdout (~31), which is why Tier S has a gate rather than being dropped.
### S3 result (run 2026-12-08 on the sealed file; `doc/audit/fnd0325_s3/truth.csv`, `truth_summary.json`): **truth NOT VALID for S4; S4 stopped, owner decision**
- Tier S failed its gate in every group (equity 0 / 15 agree, fixed income 3 / 8, mixed 3 / 3 under n 15): no Tier S label is used.
- Tier P decided 101 of 110 (calibration 70: USD 54, EUR 9, MCY 6, JPY 1; holdout 31: USD 24, EUR 4, MCY 3); fits are tight (residual sd median 0.0009).
- **Method flaw, found after the seal (not a code bug):** a pair measures the currency the CLASS HEDGE removes, not the portfolio's. Most hedged classes hedge
  the fund's BASE currency, so the pair returns the base currency at ~1.00: d = -x_base exactly, every other currency cancels. 91 of the 101 decided labels are
  such "pure" signatures (top share >= 0.95): USD for global thematic / tech / mining / frontier / EM funds (BGF World Mining, Templeton Frontier Markets,
  Invesco Asian Equity), EUR for European funds that hold GBP / CHF. Only 10 show a spread (look-through hedges: Vanguard Global Stock EURH USD 0.72,
  JPY 0.07, GBP 0.07), the only labels that measure EFFECTIVE exposure. Pre-registration item 10 did not name this limit.
- Consequence: an S4 threshold fitted to these labels would learn "base currency", not EFFECTIVE; the 0.80 holdout bar cannot be judged on 31 such labels.

- **S4:** factsheet M2 fallback only when the primary is NULL, writes `Asset_Currency_Source = 'factsheet'`, own switch OFF, `min_consecutive_editions = 1` in
  config; single-currency and MCY thresholds calibrated on S3; then calibrate the ACY M1 materiality (the FND-0484 waiver).
- **S5:** hermetic end-to-end test: `run_block` on a throwaway PG with every switch ON (none exists today: `tests/test_db_fail_soft_block_pg.py` says why).
- **S6:** universe replay (extend `asset_currency_replay.py` with S4), exposure KPI before / after, NULL-fill and discrepancy counts, this record, one full receipt.

## 3. Owner actions
**Decision pending (2026-12-08): how S4 proceeds without a valid NAV truth.** No switch flip is asked (`ASSET_CURRENCY_CLASS_TAIL_ENABLED` OFF).
- **A (recommended): a structural fallback, no threshold fitted.** Read the factsheet breakdown only from an UNHEDGED class of the family (before the hedge
  by construction) and label it with the truth's own rule (D = 0.70: single currency if top >= 0.70, else MCY). Check first, on the 110 pair families, that
  hedged classes print a different breakdown from their unhedged sibling (the post-hedge printing, measurable without truth). Switch OFF; the 10 look-through
  pairs are a sanity check, not an acceptance bar.
- **B:** S3 v2, re-pre-registered: Tier S with a local-currency market control (removes the equity-FX correlation that sank the gate). Research, 1-2 sessions,
  uncertain.
- **C:** hand labels from documents on a sealed sample (~60 funds). `[CARGA MANUAL]` one-off.

## 4. Rules
- Preflight first; WSL keepalive before database work; leave `SKILL.md` and `.claude/settings.local.json` alone; interpreter `C:\Users\jacor\.conda\envs\des\python.exe`.
- Write regexes with the Write / Edit tools, never in a bash heredoc (it turns `\b` into a backspace: happened in S2, caught by the probe).
- Measure before deciding; no live write, switch flip, P1 pass or promotion without the owner's order. `FONDOS_ACTOR=agent:claude-opus-5-5`; trailer `Refs: FND-0325`
  in the last paragraph with Co-Authored-By; collision pairs: decide them yourself. One full receipt at the end of the package (background).

## 5. Starter prompt
```
Read doc/backlog/HANDOFF_FND0325.md. Run the preflight first, leave SKILL.md alone, start the WSL keepalive before database work.
This session: FND-0325 S3. The asset_currency_source DDL is applied. Find the B4 NAV-vs-FX method in doc/audit/, write the S3
pre-registration into the record and show it to me BEFORE drawing the sample. Then S4-S6 as the record says. No live write or switch flip without my order.
Replies in English, ultra-short, decision first.
```
