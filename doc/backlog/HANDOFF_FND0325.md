# Handoff: FND-0325, package `Asset_Currency` (EFFECTIVE), state of 2026-12-12 evening (S1-S7 done; joint flip APPROVED, owner-run runbook ready)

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
| S3 | `17c537b` sealed, `50f7db5` result | NAV-vs-FX truth (sha256 `45df7250...`): NOT valid for S4 (pairs measure the hedge's base currency); owner chose option A |
| S4 | `3cd647f` | DB factsheet fallback from an unhedged sibling class, behind `ASSET_CURRENCY_FACTSHEET_ENABLED` **OFF**; S6 replay in the same commit |
| S5 | `c08c1bb` | `tests/test_p1_run_block_e2e_pg.py`: the CLI `run_block` pass on a throwaway PG (real `db/pg` DDL), every `*_ENABLED` ON: both classes USD / `factsheet`, one `ACY_FACTSHEET` each, second pass a fixpoint; fallback OFF writes no `factsheet` |
| S6 | `067072e` | replay counts (section 2, S4), this record, one full receipt PASS 9,515 |
| S7 | `6813e65` | `Hedging_Policy` from the class's own hedge token (`HEDGING_CLASS_TOKEN_ENABLED` **OFF**), replay S2 + S4 + S7 (section 2, S7) |

S2 replay (2026-12-08, 2,937 funds, all three checks PASS): 402 retractions, all `class_tail` (EUR 262, USD 131, GBP 5, CHF 2, JPY 2). The factsheet top currency equals
the old value for 182 and differs for 182; 38 have no edition. It often prints the class currency (LU0128488383 Pictet USD Govt Bonds: Euro 99.87 %), so it is NOT ground
truth. PRODUCTION counted non-EUR stays at 30.0 %; the unknown share goes from 54.5 % to 59.0 % (newest DRAFT `..._202612_b20261206020252`: 50.0 % to 59.0 %).
5 moves are held: DE000A0X7541, FR00140081Y1, IE00B8JDQ960, LU0826453069, LU1046421795. Residual, not the class tail: "EUR." as the Europe abbreviation
("FIDELITY EUR.DYNAMIC GROWTH", "JPMORGAN EUR STRAT GROWT"), "EASTERN EURO"; S3 / S4 measure them.

Baseline (step 1, log 3696): stored NULL 2,086 · EUR 554 · USD 254 · MCY 28 · GBP 10 · CHF 3 · JPY 2. NULL with a usable edition 1,829 (top share >= 0.7: 960).

## 2. S3-S6 (record of the measurements)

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
### S3 result (run 2026-12-08 on the sealed file; `doc/audit/fnd0325_s3/truth.csv`, `truth_summary.json`): **truth NOT VALID for S4 (owner chose option A, section S4)**
- Tier S failed its gate in every group (equity 0 / 15 agree, fixed income 3 / 8, mixed 3 / 3 under n 15): no Tier S label is used.
- Tier P decided 101 of 110 (calibration 70: USD 54, EUR 9, MCY 6, JPY 1; holdout 31: USD 24, EUR 4, MCY 3); fits are tight (residual sd median 0.0009).
- **Method flaw, found after the seal (not a code bug):** a pair measures the currency the CLASS HEDGE removes, not the portfolio's. Most hedged classes hedge
  the fund's BASE currency, so the pair returns the base currency at ~1.00: d = -x_base exactly, every other currency cancels. 91 of the 101 decided labels are
  such "pure" signatures (top share >= 0.95): USD for global thematic / tech / mining / frontier / EM funds (BGF World Mining, Templeton Frontier Markets,
  Invesco Asian Equity), EUR for European funds that hold GBP / CHF. Only 10 show a spread (look-through hedges: Vanguard Global Stock EURH USD 0.72,
  JPY 0.07, GBP 0.07), the only labels that measure EFFECTIVE exposure. Pre-registration item 10 did not name this limit.
- Consequence: an S4 threshold fitted to these labels would learn "base currency", not EFFECTIVE; the 0.80 holdout bar cannot be judged on 31 such labels.

### S4 (option A, owner OK 2026-12-08): built, switch OFF (`ASSET_CURRENCY_FACTSHEET_ENABLED`)
- Check on the 110 sealed pair families (`acy_nav_truth.py editions`, `doc/audit/fnd0325_s3/editions_check.json`): hedged and unhedged siblings print the SAME
  breakdown in 89 of 92 (total-variation distance median 0.00; 3 differ). Sanity on the decided look-through pairs: the unhedged-class 0.70 label agrees with
  9 of 10 (FAM_001029: factsheet USD 0.74, pair MCY).
- Code: `classify_utils.resolve_asset_currency_factsheet` (the framework's tier template; structural: a primary value, a stored non-factsheet value or
  WRONG_DOC is never touched; rule: top known share >= `ASSET_CURRENCY_FACTSHEET_SINGLE_SHARE` 0.70 -> that ISO code, else MCY; retention: DQ WARN
  `ACY_FACTSHEET_RETAINED`), `pick_acy_edition_class` (an unhedged class of the family, the fund first), `source_m1.load_acy_factsheet_context` (one bulk
  read), pipeline `_acy_factsheet_context` (+ [NORM-024] guard), after the S2 retraction; registry `dormant:ASSET_CURRENCY_FACTSHEET_ENABLED`; DQ codes in
  `NORMAS_IMPLEMENTACION.md`. Tests `proyecto1/tests/test_asset_currency_factsheet_fnd0325.py`; P1 suite 2,983 passed.
- **S6 replay (read-only, `asset_currency_replay.py`, S2 + S4 ON; all checks and both fixpoints PASS):** NULL-fill **1,778** (MCY 857, USD 513, EUR 352,
  JPY 24, CNY 11, GBP 9, other 12); still NULL 710. Discrepancy of the 449 primary / stored values vs the fallback's label: agree 243, differ 115 (EUR vs MCY
  42, USD vs MCY 28, USD vs EUR 19, MCY vs EUR 15, MCY vs USD 8, EUR vs USD 3), no usable unhedged-class edition 91.
- **Exposure KPI: PRODUCTION 30.0 % -> 39.0 % non-EUR, OVER the 30 % budget** (newest DRAFT 30.0 -> 34.5 %); unknown share 54.5 -> 15.5 %. Two causes:
  (a) REAL: IE00BYX5MX67 Fidelity S&P 500 EUR unhedged = USD 3.5 %, invisible until now (PRODUCTION truly at 33.5 %); (b) FALSE: IE00008TZ2E8 Man Dynamic
  Income **EURHDG**, `Hedging_Policy` NULL, gets its unhedged sibling's GBP (+5.5 %). **Precondition of the flip:** 25 EUR classes carry a hedge token
  (EURH / EURHDG) but are not stored `Hedged` (14 NULL, 11 `Unhedged`); `fx_exposure` would count them exposed once S4 fills them. A `Hedging_Policy` defect
  (widened onto FND-0325, no new ticket).
- **S5:** done (`c08c1bb`, 2 passed in the hermetic runner). The DQ table holds only the current pass's issues, so an unchanged factsheet value carries no
  `ACY_FACTSHEET` row on the second pass; `ingestion_log` keeps the two lines of the first.
- **S6:** done: the counts above are the closure-gate report (decision 5) that FND-0486 waits for.

### S7 (owner approved 2026-12-08, built 2026-12-12, `6813e65`): switch OFF (`HEDGING_CLASS_TOKEN_ENABLED`)
- Root cause: the name patterns need a word boundary before HDG / HEDGED, which `EURHDG` has not (R-5). With the FND-0243 class token
  (`detect_hedged_class_currency_from_name`, one currency), **109** active classes were not stored `Hedged` (EUR 88: 45 NULL, 43 `Unhedged`; USD 19; GBP 2).
  For 13 EUR classes the KIID text decided `Unhedged` first. Every such text is about something else: the portfolio against its base currency (JPM "hedging approach:
  typically unhedged"), risk boilerplate ("a hedged or unhedged currency class"), or the investor compensation scheme (`no está cubierta por el plan de
  compensación`: a pattern false positive in `ES_UNHEDGED`, reported, not fixed here).
- Code: `kiid_parser.hedging_from_class_token`; the token decides BEFORE the KIID text in `parse_kiid_generic` PASO 7 and in `derive_hedging_policy` (the one
  definition the cycle report, M1 and the retraction read). The name is a primary signal: no M2 write, no source column needed (FND-0483 untouched).
  Tests `proyecto1/tests/test_hedging_class_token_fnd0325.py`; P1 suite 2,964 passed.
- Replay (read-only, `asset_currency_replay.py`, `out/audit/fnd0325_acy/replay_s7/`): switch-OFF equivalence PASS; every move NULL / `Unhedged` -> `Hedged` on a
  token PASS; OFF pass = stored for 2,937. The **25** EUR classes that S4 fills with a non-EUR currency are exactly the 25 of the precondition: all fixed.
  S7 moves held: IE00008TZ2E8 (PRODUCTION), IE000MI53C66 (PRODUCTION and both 12-08 DRAFTs).
- **Exposure KPI (non-EUR, budget 30 %):**

| Scenario | today | S2 + S4 | S7 alone | **S2 + S4 + S7** | unknown after |
|---|---|---|---|---|---|
| PRODUCTION `..._202611_b20261115113822` | 30.0 % | 39.0 % | 30.0 % | **33.5 %** (USD 28.0, GBP 5.5) | 10.0 % |
| DRAFT `..._202612_b20261208171806` (D1) | 30.0 % | 39.0 % | 30.0 % | **39.0 %** (USD) | 9.0 % |
| DRAFT `..._202612_b20261208225059` (newest) | 30.0 % | 39.0 % | 30.0 % | **39.0 %** (USD) | 6.5 % |

  PRODUCTION: the false GBP 5.5 % from IE00008TZ2E8 disappears; what remains over budget is real (IE00BYX5MX67 Fidelity S&P 500 EUR unhedged, USD 3.5 %; the GBP
  5.5 % is LU1873128927 JPM GBP Liquidity, a GBP class). DRAFTs: +9 points of real USD invisible today, from EUR classes of US equity funds (IE00BYX5MX67 3.5,
  LU0672672143 JPM US Select 3.5, LU0996179429 Amundi S&P 500 1.0, LU2092974778 CT Global Tech 1.0). MCY (not budgeted) 17.0 / 13.5 / 12.5 %.

## 3. Owner actions
**Decision 3 RULED 2026-12-12 (log 3731):** the 30.0 % non-EUR cap stays a HARD promotion gate, no relaxation; hidden FX risk is resolved before any promotion.
**Joint flip S2 + S4 + S7 APPROVED** (FND-0438 freeze exception log 3735). Runbook: `out/audit/fnd0325_flip/RUNBOOK.md` (`apply_flip.py`: 18 replacements in 8
files, dry run checked; patched tests pass with the switches ON; in-memory ON run of the P1 suite + `tests/`: only the four "ships OFF" assertions failed).
P2: `7674d73` makes the three switches fx-family bundle flags; the runbook forces `--metrics fx` because P2 aborts without new NAV. Side ticket: FND-0491
(ES_UNHEDGED compensation-scheme false positive, DEFERRED to 2027-06-01). The flip is ONE change of three switches, `HEDGING_CLASS_TOKEN_ENABLED` +
`ASSET_CURRENCY_CLASS_TAIL_ENABLED` + `ASSET_CURRENCY_FACTSHEET_ENABLED` (S2 alone raises the unknown share to 59 %; S4 without S7 counts the 25 hedged classes as
exposed), then a P1 pass and a DRAFT (owner-run) and an FND-0438 freeze-exception line (it changes `fx_exposure`, a construction constraint, inside R6).

## 4. Rules
- Preflight first; WSL keepalive before database work; leave `SKILL.md` and `.claude/settings.local.json` alone; interpreter `C:\Users\jacor\.conda\envs\des\python.exe`.
- Write regexes with the Write / Edit tools, never in a bash heredoc (it turns `\b` into a backspace: happened in S2, caught by the probe).
- Measure before deciding; no live write, switch flip, P1 pass or promotion without the owner's order. `FONDOS_ACTOR=agent:claude-opus-5-5`; trailer `Refs: FND-0325`
  in the last paragraph with Co-Authored-By; collision pairs: decide them yourself. One full receipt at the end of the package (background).

## 5. Starter prompt
```
Read doc/backlog/HANDOFF_FND0325.md. Run the preflight first, leave SKILL.md alone, start the WSL keepalive before database work.
Superseded: the next session starts from doc/backlog/HANDOFF_FUND_RELIABILITY.md section 8.
Replies in English, ultra-short, decision first.
```
