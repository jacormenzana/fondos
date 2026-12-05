# Handoff: factsheet evidence for Credit_Quality (FND-0402)

One page, rewritten in place. State on 2026-12-05 night: **S0-S5 done and approved by the owner; S6 HELD until FND-0438 clears** (owner order). The switch is OFF; the S4 migration is live. Start with the preflight check, then read the FND-0402 logs 3496, 3515-3521 and the latest entries of FND-0438.

## Why this package
- Credit_Quality reaches selection through **one consumer**: `fund_scorer.check_hard_filters` excludes `High Yield` from Defensiva (Monetario, RF Corto, RF Flexible). **Only HY vs not-HY changes selection**; IG vs Mixed changes the label, never a portfolio.
- `classify_utils.derive_credit_quality(nature, name)` reads no KIID text (root cause). The PIT backtest reads today's value at every date (`pit_inputs.py:60`, look-ahead declared in `pit_candidates.py:22`). P2 loads it (`db_readers.py:363`) but the macro regression does not use it; the monthly report does not show it.
- **Held fund:** IE00008TZ2E8 (Defensiva, PRODUCTION and latest DRAFT) is stored `Investment Grade` with factsheet HY 81.4%. **Data hold** 2026-12-05 → **2027-03-05** (624cf77, `shared/config.py` `P3_DATA_HOLDS`). If FND-0438 is still open on 2027-02-20, propose renewing it. Release = delete the entry at the verdict.
- **Gate:** FND-0402 is BLOCKED on FND-0438 (R6, IN_PROGRESS, no closing date). Build and measurement now; live only after FND-0438. Related: FND-0397 (same fund family, BLOCKED).

## Owner design decision (log 3496)
`Credit_Quality` = **effective credit-risk exposure** (prudential). Asymmetric precedence: (1) a HY or Mixed mandate (KIID/prospectus/name) prevails; a temporary HY fall never makes it IG; (2) factsheet HY ≥ `T_hy` prevails over a silent, flexible or IG KIID; (3) IG needs both sources. Validation = fidelity + calibration. Lineage in `Credit_Quality_Source`.
Open points settled by the plan: IG unconfirmed → the S1 value with source `default`; KIID Mixed + factsheet HY ≥ `T_hy` → HY; threshold per nature, persistence by the exit band `B` on stored state; unknown codes = unknown weight; Mixtos stay out of scope.

## Verified facts (2026-12-05, read-only)
- **Writer chain:** `derive_credit_quality` (name, nature) → dead characterizer branch → P14 defaults (`pipeline.py:2179`) → inline BL-B6-HY-KIID (`pipeline.py:2214-2300`) → INTER-17 → SC-H2 (WARN). No code path produces a KIID-sourced Mixed.
- **Ratings:** `silver.fund_factsheet_breakdown`, section `credit`, S&P-style labels; HY = BB+ and below. Codes `850`, `852`, `995`, `997`, `Other` have no legend → unknown weight. `850` weighs 56.7% on average where present; 238 of 740 RF funds have ≥ 20% in unknown codes.
- **Coverage** (credit breakdown / universe): RF Corto 264/281, RF Flexible 476/530, Monetario 54/60. **1 edition per ISIN** (2,680), no history.
- **Data dates** (`data_as_of`, RF): 2026-09 370 · 08 201 · 07 34 · 06 77 · 10 29 · older 25. A 120-day limit drops ~330 of 740. `as_of` is the harvest date, not the portfolio date.
- **Top-10 truncation:** 1,061 of 2,680 editions stop at rank 10 (sum 95.2% on average); the rest sum 100.0%. **Anomalies:** 90 negative-weight rows in 48 ISINs (one at −3,155% on an unrated code); 33 editions summing outside 80–110%.
- **Share classes:** 150 multi-class families, 0 partial coverage, 0 HY spread > 5 pp → no sibling logic.
- **Disagreement** (RF Flexible / RF Corto / Monetario, rated weight ≥ 50%): stored IG 23 of 234 HY-majority; Mixed 64 of 339; HY 67 of 79 (3 IG-majority).
- **Selection exposure:** 23 of 299 Defensiva-eligible funds are HY-majority and not stored HY; best rank 19th, 0 in the top 10, 1 held. `shared/data_hold.py` has no expiry warning.

## Steps (plan v3.2)
- **S0 — interim protection (shadow, not gated):** (a) generic hold expiry warning `data_hold.expiring(holds, as_of, days)`, `P3_DATA_HOLD_WARN_DAYS` = 14, printed by the P3 build, the promotion and the cycle report; (b) print-only credit watch: every selected Defensiva fund with factsheet `HY_rated` ≥ 50% (the majority level already used; no new value), retired at S6.
- **S1 — one resolver, behaviour-identical:** pure `resolve_credit_quality(...) -> (value, source)` in `classify_utils.py`; sources `name` · `default` · `regulatory` (Monetario) · `not_applicable` · `kiid` (BL-B6, moved out of `pipeline.py` unchanged); Restantes → (None, None). INTER-17 shares the helper (`Not Applicable` ⇔ `not_applicable`). Writer writes both or neither. Accept: whole-universe replay identical, pair census nature × source, R-7 tests.
- **S2 — validity and calibration (read-only), RF Corto + RF Flexible:** edition invalid if a weight < −10% or sum outside **80–110%** (invalid abstains; exclusions counted by reason). Measures: tail `M` = max(0, 100 − sum), `U` unknown, `R` rated, `HY_rated` = HY/R, `HY_upper` = (HY+M)/(R+M). Freshness asymmetric on `data_as_of`: HY at any age; IG within a window (coverage shown at 4/5/6/7 months). Tables logged on FND-0402: cumulative `HY_rated`/`HY_upper` (15–50% zone, reference classes apart); `T_hy` sensitivity grid (funds changed, Defensiva-eligible changed, the 23 named); IG-confirmed vs `default` for the label values; 850 weight × sovereign name tokens (evidence only). **STOP: the owner fixes** `T_hy` per nature and `B` (selection); `T_ig`, `CQ_IG_MIN_RATED_SHARE` (proposed 0.80), IG window (labels). The agent never derives them.
- **S3 — factsheet tier behind `CREDIT_QUALITY_FACTSHEET_ENABLED` (OFF), RF Corto + RF Flexible.** Usable edition = valid AND R ≥ 50%. One bulk loader per P1 run. Docs: `MODELO_SEMANTICO.md`, `NORMAS_IMPLEMENTACION.md` §8.
- **S4 — `Credit_Quality_Source` column:** 6-value CHECK + pair CHECK; `fund_writer` writes the pair; `SCHEMA_REFERENCE.md`, `shared/schema_checks.py`; column absent → skip with a NORM warning; no report display. The agent writes the migration; **the owner applies it**.
- **S5 — fidelity and impact (read-only):** PDF eye check n = 35 (0 errors → Wilson LB 90.1%), stratified over changed / truncated / short-term or unknown-code editions; re-parse determinism from `bronze.fund_factsheet_text` (a storage check); replay ON: changes only in RF, 0 mandate HY lowered, 0 mandate Mixed → IG, 0 guard-breaking IG, IE00008TZ2E8 → HY; named Defensiva diff (PRODUCTION, latest DRAFT, latest scoring). **PIT ON vs OFF is owner-run (~25 min, cold cache), a sensitivity upper bound only (look-ahead), never the R6 baseline of FND-0438**; note in the run manifest and the S5 report.
- **S6 — live, after FND-0438 (owner events):** migration, switch flip, P1 pass; live = pre-flip replay (delta 0); release the hold; retire the S0b watch; health line `credit_quality_health` in the P1 cycle audit (coverage, abstentions by reason, flips, retained; never blocking); one full receipt; `Closes: FND-0402`; Duration_Profile split off.

## Results S3-S5 (2026-12-05)
- **S3+S4** `8a293ba`: owner values (log 3515) `T_hy` RF Corto 0.40 / RF Flexible 0.50, `B` 0.10, `T_ig` 0.15, IG rated cap 0.80, IG window 6 months; switch OFF. `Credit_Quality_Source` migration `db/migrations/20261205_fund_master_credit_quality_source.sql`, owner command `python scripts/mig/fondos/migrate_fund_master_credit_quality_source.py --apply` (dry run first). Before it the writer skips the column with one `[NORM-022]` line (34-ISIN P1 run, RC 0: stored = S1 pair for all 34).
- **S5 impact** (`scripts/audit/p1/credit_quality_factsheet_s5.py impact`, tier ON in memory): checks PASS (0 outside RF, 0 mandate HY lowered, 0 mandate Mixed to IG, 0 IG guard breaks, fixpoint, pair contract, IE00008TZ2E8 -> HY). 279 in-universe value changes: RF Corto IG -> HY 25, IG -> Mixed 48; RF Flexible Mixed -> HY 64, Mixed -> IG 140, IG -> Mixed 2. **Selection:** 25 of 299 Defensiva-eligible funds (scoring 2026-12-04) turn HY, best rank 19, 0 in the top 10; held: only IE00008TZ2E8 (PRODUCTION and newest DRAFT, already on hold).
- **S5 fidelity** (sample sealed before any PDF read, digest `8dd049f2...`, log 3517): eye check **35/35** crops match the stored rows (label, weight, order, data month; Wilson LB 90.1%); storage re-parse identical for 445 of 445 (sample + every changed fund); PDF on disk = stored version 35/35; independent pdfplumber read agrees 26/35 and reads an ordered subset in 9 (lines shared with pie-chart labels; 0 contradicting values).
- **PIT ON vs OFF: SKIPPED by the owner (2026-12-05); the R6 baseline is untouched.** The tool stays available: `p3_pit_backtest.py --attribute-overlay out/audit/fnd0402_credit/s5/pit_overlay.json` (in memory, sha256 in the manifest, its own cache key; a sensitivity upper bound only, never a baseline; regenerate the file with `impact` first).
- **Receipt:** one full receipt for the package, `delivery_attest --scope full` on `ebf4330`: PASS, 9,090 passed, 0 failed, 0 errors, 54 skipped (log 3520). **Owner approval of S5:** log 3521.

## S6 pre-flip state (verified 2026-12-05, read-only)
- **Code:** `master` at `ebf4330`; `CREDIT_QUALITY_FACTSHEET_ENABLED = False` (`shared/config.py`); owner values of log 3515 in config.
- **Database:** `silver.fund_master.credit_quality_source` live (text, nullable) with `fund_master_credit_quality_source_check` (closed vocabulary) and `fund_master_credit_quality_source_pair`; 3,775 rows, source NULL on all (no P1 pass since the migration). The next P1 pass (switch OFF) writes the S1 source (`name`/`default`/`regulatory`/`not_applicable`/`kiid`) of every fund it processes; no value changes.
- **Hold:** IE00008TZ2E8 in `P3_DATA_HOLDS` until 2027-03-05; if FND-0438 is still open on 2027-02-20, propose renewing it. The S0b credit watch still prints.
- **S6 sequence, only after FND-0438 clears:** (1) preflight; confirm a P1 pass has filled `credit_quality_source` (0 NULL where `credit_quality` is set); (2) re-run `credit_quality_factsheet_s5.py impact` on the day: checks PASS and the delta still the reviewed one; (3) owner flips the switch; P1 pass; live state = the pre-flip replay (delta 0); (4) move `Credit_Quality_Source` from `FND0402_FUND_MASTER_OPTIONAL` into `FUND_MASTER_COLUMNS_CURRENT` (`shared/schema_checks.py`); (5) release the hold, retire the S0b watch, add `credit_quality_health` to the P1 cycle audit; (6) one full receipt; `Closes: FND-0402`; split off Duration_Profile.
- **Optional:** re-apply `db/pg_bi_compat/bi_compat.sql` (already regenerated) so the Superset compatibility view shows the column.

## S3 evaluation order (owner notes 2026-12-05)
1. **Structural:** `not_applicable` (INTER-17 natures), `regulatory` (Monetario), `name`/`kiid` mandates. A fund whose nature changed is never kept on an old factsheet value.
2. **Retention guard:** stored source `factsheet` + edition missing / invalid / R < 50% → keep (value, source), DQ WARN `CQ_FACTSHEET_RETAINED` (→ `_STALE` after 12 months, non-blocking); stop there, no silent revert. Higher layers still win.
3. **Rule 2 + hysteresis:** `HY_rated` ≥ `T_hy` → HY (`factsheet`). A stored (HY, factsheet) leaves HY only when `HY_rated` < `T_hy − B` on a usable edition (short circuit, never reaches rule 3).
4. **Rule 3** (usable edition below `T_hy`): IG if no HY/Mixed mandate AND `HY_upper` < `T_ig` AND rated share ≥ cap AND `data_as_of` in the IG window; mid-band `T_ig` ≤ `HY_rated` < `T_hy` → Mixed (source `factsheet` unless already a `name`/`kiid` Mixed, which keeps its source). A mandate Mixed is never raised to IG.
5. **Fallback:** the S1 value and source (`default` = IG unconfirmed).

## Review map
| Point | Control | Step |
|---|---|---|
| R1-A unrated / dilution | `HY_rated`, `HY_upper`, rated-share cap | S2, S3 |
| R1-B Mixed mandate | Rule 1 extended | S1, S3 |
| R1-C extremes-only calibration | Whole-universe tables before values | S2 |
| R1-D orphan `regulatory`, INTER-17 | Shared helper, pair CHECK | S1, S4 |
| R2-1 effort on label-only rules | Selection vs label values separated | S2 |
| R2-2 freshness | Asymmetric, on `data_as_of`, measured | S2, S3 |
| R2-3 top-10 truncation | `M` as unknown; `HY_upper` for IG | S2, S3 |
| R2-4 bad weights | Edition validity, abstain | S2 |
| R2-5 hold lapses before FND-0438 | Expiry warning, credit watch | S0 |
| R2-6 PIT effect unmeasured | PIT ON vs OFF, sensitivity only | S5 |
| R2-7 weak fidelity test | n = 35 eye check; re-parse relabelled | S5 |
| R2-8 threshold churn | Exit band `B` on stored state | S3 |
| R2-9 no monitoring | Health line | S6 |
| R2-10 unasked report display | Dropped | S4 |
| R3-1 revert via R < 50% | Retention guard first, DQ WARN | S3 |
| R3-2 Mixed without R floor / lineage overwrite | Usable edition; mandate source kept | S3 |
| R3-3 validity floor too strict | 80–110%, exclusions by reason | S2 |
| R3-4 R6 baseline contamination | PIT ON = upper bound; R6 intact | S5 |

## Standing orders and method
- Only trailer `Refs: FND-0402` (BLOCKED: the hook moves only OPEN/TODO). FND-0479, FND-0225, FND-0224 and FND-0442 are named as plain text, never in `Refs:`/`Closes:`.
- No live fund-data writes, switch flips or DDL by the agent; writing runs on the 40-ISIN sample only; read-only whole-universe replays allowed. AST after every edit, policy scanners before every commit, one full receipt for the package (background).
- Critical files: `proyecto1/core/classify_utils.py`, `pipeline.py`, `fund_writer.py`, `shared/config.py`, `shared/data_hold.py`, `scripts/launch/p3_build_portfolio.py`, `p3_promote_scenario.py`, `db/pg/20_silver.sql` + migration, new `scripts/audit/p1/credit_quality_replay.py` and `credit_quality_calibration.py`.

## Next package: the macro layer (FND-0479, DEPENDS_ON FND-0402)
Starts when FND-0402 closes. Phase 1: intra-nature calibration (quantiles / z-scores within each `Fund_Nature`; constants re-added, not re-tuned). Phase 2: PIT gate on `Crisis_Financiera` and inflation regimes (needs the PIT macro path); switch ships OFF. The 2026-10-04 retirement (FND-0225, closed) rested on a coverage artifact and a unit mismatch: `beta_spread_hy` is now non-null for 2,660 of 2,942 funds (iterative VIF); what remains is magnitude (median |beta_vix| ~1e-4). Prior evidence: `proyecto3/AGENTS.md` Layer 3, `proyecto3/src/pit_crisis_variants.py`.

## Not this package
Mixtos · the dead characterizer branch · KIID Mixed detection · Geography (FND-0442, data quality only) · the SRRI pair · RHP / Accumulation · P3 factsheet attributes.
