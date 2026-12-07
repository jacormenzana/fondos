# FND-0484: M1 cross-checks of the selection attributes against the DB factsheet (decision record)

One page, rewritten in place. Contract: `doc/reglas/NORMAS_FUENTES_EVIDENCIA.md` (sections 4 and 8); registry: `shared/source_policy.py`; framework: `shared/factsheet_evidence/` (FND-0482).

## Exit metric, time box, state

- **Exit metric** (owner, 2026-12-06, log 3576): every one of the 12 selection policies has a factsheet M1 cross-check with an empirically calibrated threshold, and NORM-021 is retired.
- **Time box:** 3 sessions, tracked apart from FND-0482. Session 1 started 2026-12-06; session 3 (the last) 2026-12-07.
- **Exit metric MET 2026-12-07** (session 3 of 3, within the box): 11 of 12 policies have a calibrated M1, all ON; `Asset_Currency` is WAIVED by the owner
  (log 3659): its calibration moves to FND-0325 and is done after the name-detector fix (log 3577); NORM-021 retired (log 3628).
- **Switch policy:** every check ships OFF. Only the owner turns a switch ON, once its measured threshold is recorded here.
- **Owner rulings of 2026-12-06** (log 3586):
  - `FACTSHEET_M1_FX_ENABLED` ON;
  - `FACTSHEET_M1_CQ_ENABLED` ON;
  - `ingestion_log` is the divergence history, in a structured key=value record, with no DDL (section "Contract gap" below).

| Policy | M1 status | Code | Materiality | Calibrated here |
|---|---|---|---|---|
| `Fund_Currency` | **ON** (`enforced:FACTSHEET_M1_FX_ENABLED`, 2026-12-06) | `FCY_SRC_DIVERGENCE` | `exact` | yes (5 of 2,937) |
| `Hedging_Policy` | **ON** (same switch) | `HDG_SRC_DIVERGENCE` | `exact`, present marker only | yes (14 of 195) |
| `Asset_Currency` | switch ON, silent (no materiality) | `ACY_SRC_DIVERGENCE` | **uncalibrated**: it never emits | blocked by a primary defect (below) |
| `Credit_Quality` | **ON** (`enforced:FACTSHEET_M1_CQ_ENABLED`, 2026-12-06) | `CQ_SRC_DIVERGENCE` | `exact`, ordinal steps IG < Mixed < High Yield | yes (3 of 92) |
| `SRRI` | **ON** (`enforced:FACTSHEET_M1_SRRI_ENABLED`, 2026-12-06) | `SRRI_SRC_DIVERGENCE` | **2+ SRI steps** (registry `1`), PRIIPs KID only, the pass's extraction only | yes (7 of 2,626 at 2+ steps; 105 at exact) |
| `Ongoing_Charge` | **ON** (`enforced:FACTSHEET_M1_OGC_ENABLED`, 2026-12-06) | `OGC_SRC_DIVERGENCE` | relative gap above **0.10** (owner, log 3604), PRIIPs KID only, the pass's resolution only | yes (54 of 2,835 at 0.10; 12 at 0.25; 2 at 0.50) |
| `Fund_Nature` | **ON** (`enforced:FACTSHEET_M1_NATURE_ENABLED`, 2026-12-06) | `NAT_SRC_DIVERGENCE` | contradicting share of known assets above **0.75** (owner, log 3608), RV and RF / Monetario only, the documentary vote only | yes (17 of 2,094 at 0.75; 24 at 0.5) |
| `One_Off_Fees` (entry fee) | **ON** (`enforced:FACTSHEET_M1_FEE_ENABLED`, 2026-12-06) | `FEE_SRC_DIVERGENCE` | any applied excess over the KID maximum (registry `0`), PRIIPs KID only, the pass's extraction only | yes (1 of 2,157) |
| `Sector_Focus` | **ON** (`enforced:FACTSHEET_M1_SECTOR_ENABLED`, 2026-12-06) | `SECT_SRC_DIVERGENCE` | largest GICS share outside the focus above **0.9** (owner, log 3610), RV only, the documentary chain only | yes (18 of 312 at 0.9; 23 at 0.75) |
| `Investment_Focus` | **ON** (`enforced:FACTSHEET_M1_IFOCUS_ENABLED`, 2026-12-06) | `IFOC_SRC_DIVERGENCE` | largest GICS share of a `Broad` fund above **0.9** (owner ruling, log 3610), RV only, through `EXC-IFOC-BROAD` | yes (30 of 1,187) |
| `Class_Access_KID` (minimum) | **ON** (`enforced:FACTSHEET_M1_ACCESS_ENABLED`, 2026-12-06) | `ACC_SRC_DIVERGENCE` | relative gap of the minimum above **0.5** (owner, log 3613), same unit only | yes (8 of 257; the same 8 at any threshold below 0.8) |
| `Geography` | **ON** (`enforced:FACTSHEET_M1_GEO_ENABLED`, 2026-12-07, log 3659) | `GEO_SRC_DIVERGENCE` | Emerging share / T_em of the nature group above **1.0** (T_em: equity 0.344, bonds 0.9816, mixed none = silent); non-emerging pairs only | yes (27 of 1,622) |

NORM-021 (`p1_factsheet_sync.kid_audit`): **retired** 2026-12-07 (owner ruling, log 3628). Criterion as ruled: every pair of a GOVERNED attribute has a per-fund M1 emitter: `currency` (FCY), `risk_level` (SRRI), `ogc` (OGC). `share_type` (Accumulation_Policy), `horizon` (Recommended_Holding_Period) and `mgmt_fee_le_kid_cost` (Management_Fee_Pct) are not selection attributes (P3 reads none, `shared/source_policy.py` governs none): measured on demand with `scripts/audit/p1/factsheet_fields_audit.py`, the same `fmdb_fields.kid_pairs` rule.

## How M1 judges (applies to every slice)

- **Primary value:** the value this P1 pass re-derives from its primary signals (KIID text, name, KIID benchmark).
  - The value is EVIDENCED only when that re-derivation reproduces the final value.
  - A default, a propagated value or a held value is never judged: it is M2's business (FND-0483), not M1's.
- **Secondary value:** the latest factsheet edition. Every section has exactly one edition per ISIN today (2,680 to 2,942 ISINs per section).
- **Divergence:** a distance above the materiality writes one INFO DQ row, `<CODE>`, plus one `SOURCE_M1` line in `ingestion_log`.
  - Both messages carry the same structured record: `[<CODE>] v=1 isin=... attribute=... outcome=... primary=... primary_source=... secondary=...
    secondary_source=... as_of=... distance=... materiality=... rule=... extractor=...`.
  - Values are JSON. `divergence.parse_record` reads any line back into a dict.
- **Convergence:** writes no DQ row and one `<PREFIX>_SRC_CONVERGED` line.
- **Consumers traced before adding the codes:**
  - `Data_Quality_Flag`: INFO has no rank in `DATA_QUALITY_SEVERITY`, so it never moves, and the family builder is unaffected.
  - `shared/p1_quality.py`: excludes INFO rows.
  - `p1p2_cycle_report`: counts codes by level (informative only).
- **Volume when ON:** about one history line per compared fund and code per P1 pass, roughly 3,500 `ingestion_log` rows. About 390 stored factsheet texts are parsed per pass for the hedge marker. Measured run time: 22 s for the whole universe.

## Slice 1: FX trio (session 1, 2026-12-06)

Script: `python scripts/audit/p1/factsheet_m1_calibration.py` (read-only). Universe: 2,942 funds.

**Fund_Currency vs profile `currency`** (exact):
- 2,937 compared, 5 diverge (0.17 %), 3 not discovered, 2 with no profile.
- The divergent funds: IE00BZ60KV97, LU1076337663, LU1291103171 and LU1291108485 (USD vs EUR), and LU0213961682 (EUR vs SGD).
- **Materiality `exact`**: the class currency is a single code, so a difference has no tolerance band.

**Hedging_Policy vs the hedge marker on the class's own rows** (`classify_utils.factsheet_hedge_marker`):
- 390 funds have an evidenced value. 2,166 are not reproduced (mostly the natural-currency `Unhedged` default) and 386 are NULL.
- 195 of the 390 carry no marker, so M1 abstains on them. Class names often omit the H, so a missing marker is not evidence of an unhedged class (the same reading as EXC-HDG-KEEP).
- Of the 195 with a marker: 181 agree and 14 diverge. All 14 are evidenced `Unhedged` against a factsheet that marks every own row as hedged: LU0159050771, LU0329204977, LU0329206915, LU0573573127, LU0900508002, LU0940708216, LU1720111282, LU1720112504, LU2029569048, LU2257619812, LU2339910239, LU2872701516, LU2896230278, LU2909822947.
- **Materiality `exact`**, on a present marker only. The 14 feed the 30 % FX budget gate directly; they are candidate KIID / name derivation defects to read.

**Asset_Currency vs the currency breakdown** (distance = 1 − share of the declared currency; `MCY`: the largest share):
- 738 compared and 49 abstain (an invalid edition, or under 50 % of the printed total mapped to an ISO code).
- The distribution is bimodal: q50 = 0.24, q75 = 0.85. Divergences at threshold 0.5: 283 (38 %); at 0.9: 156 (21 %). The unlabelled q95 proposal degenerates to 1.0, which would emit nothing.
- **Root cause is in the primary, not the factsheet.**
  - `classify_utils.detect_asset_currency_from_name` returns the share-class currency for name tails it does not mask: `D EUR AC`, `(EUR) ACC`, `E2 EUR`, `EUR DH ACC`.
  - Name-derived values equal to the class currency diverge in 213 of 450 cases; name-derived values that differ from it, in 4 of 16; values derived from the KIID text, in 66 of 272.
- **Decision:** the materiality stays uncalibrated, so the check never emits even with the switch ON. Calibrating on a polluted primary would set the threshold where it hides the defect.
- The defect is recorded on FND-0325 (log 3577; its open Asset_Currency package), not as a new ticket. Recalibrate after the fix is live.
- The UNDECIDED semantics (declared mandate vs exposure) are still the owner's call. This measure is its input.

## Slice 2: Credit_Quality (session 1, 2026-12-06, on the tier ported by FND-0482 in e751a58)

**Rule.**
- The primary is this pass's final pair. Only sources `kiid` / `name` are EVIDENCED and judged.
- Not judged:
  - `default` (695 funds): M2 business, the FND-0402 S6 tier;
  - a held `factsheet` value: EXC-CQ-PRUDENTIAL;
  - `regulatory` / `not_applicable`: their natures have no threshold, so the edition gives no reading.
- The secondary is the edition's own reading: the ported tier run with no memory and no evidence. Rule 2 gives High Yield; rule 3 gives IG or the Mixed mid-band.
- An edition with no usable reading abstains, for example an IG outside the 6-month window.

**Result** (same script, section Credit_Quality):
- 92 compared, 89 agree, 3 diverge by one step, none by two.
- The three divergences:
  - IE000VA5W9H0: name says IG, factsheet reads Mixed;
  - LU3103685635: name says IG, factsheet reads Mixed;
  - LU0170994346: name says Mixed, factsheet reads High Yield (69 % HY of the rated weight).
- **Materiality `exact`**: one step is already material for a prudential, EFFECTIVE attribute that feeds the Defensiva High Yield filter.

**Not M1:** 25 funds hold a `default` Investment Grade that the factsheet reads as High Yield. That is exactly what the dormant FND-0402 S6 tier would change. It is reported here, never emitted.

## Slice 3: SRRI built (OFF), Ongoing_Charge measured (2026-12-06, aggregates on the live store, read-only)

These numbers come from the STORED values. The emitter will judge the pass's re-derivation, so its counts may differ slightly.

**SRRI vs profile `risk_level`.** 2,767 pairs; 177 differ (6.4 %), 44 of them by 2 steps or more. Split by document:

| KID format | Pairs | Differ | By 2+ steps |
|---|---|---|---|
| PRIIPs KID, SRRI_Validation_Status MATCH | 2,542 | 100 (3.9 %) | 7 |
| PRIIPs KID, TEXT_ONLY / VISUAL_ONLY | 84 | 5 | 0 |
| PRIIPs KID, CONFLICT | 60 | 9 | 2 |
| UCITS KIID (any status) | 78 | 63 | 34 |

- **UCITS KIIDs.** The factsheet prints the PRIIPs SRI, and a UCITS KIID uses the SRRI, another scale. M1 must **abstain** on a UCITS KIID: judging it would flag the scale, not a defect.
- **CONFLICT.** The visual and textual readings disagree, so the primary is INDETERMINATE and M1 abstains.
- **Timing.** Among the PRIIPs MATCH pairs, the KID is more than a year older than the factsheet edition in 15 % of the diverging funds and in 6 % of the agreeing ones. The median ages are 224 and 253 days. Timing explains part of the gap, not most.
- **Proposed rule.** Judge only `kid_format = 'PRIIPS_KID'` with an evidenced primary.
- **Materiality: owner's choice at activation.**
  - `exact` (about 105 INFO rows): the same declared integer on the same scale;
  - 2 steps or more (about 7 rows).
- **Built, switch OFF** (`FACTSHEET_M1_SRRI_ENABLED`, code `SRRI_SRC_DIVERGENCE`).
  - The judgement: `source_m1.srri_judgement`, `srri_state` and `srri_distance`.
  - The pipeline hook: `_srri_m1_context` / `_srri_m1_issues`. The KID format is the record's, else the stored one (R-4).
  - Registry materiality: `exact`.
- **Calibration** (`factsheet_m1_calibration.py`, SRRI section, judged by the emitter's own function on the stored extraction):

  | Converged | Diverged | No factsheet value | Not a PRIIPs KID | CONFLICT | No SRRI |
  |---|---|---|---|---|---|
  | 2,521 | 105 (4 %) | 165 | 80 | 64 | 7 |

  - Distances: q99 = 1 step, max 5. Seven diverge by 2+ steps.
  - The three largest are new LU33 classes whose KID reads 2 against factsheet 7, 6 and 5: LU3324642480, LU3324642563, LU3324643025. They are candidates to read: a KID parse error or a factsheet glitch.
- **Smoke.** The pipeline hook ran with the switch forced ON in memory only, on 40 live funds, in one transaction rolled back at the end:
  - 4 INFO divergences;
  - 38 SOURCE_M1 lines, all parsed by `parse_record`;
  - 5 funds went through the stored-format fallback.

**Ongoing_Charge (ratio) vs profile `ogc_pct` (percent).** No scale error: no pair is off by a factor of 50 or more.

| KID format | Pairs | Median gap | q90 | q95 | q99 | Relative gap over 10 % / 25 % / 50 % |
|---|---|---|---|---|---|---|
| PRIIPs KID | 2,835 | 0.00 pp | 0.01 | 0.03 | 0.19 | 54 / 12 / 2 |
| UCITS KIID | 82 | 0.095 pp | 0.37 | 0.60 | 0.93 | 38 / 11 / 2 |

- 1,975 PRIIPs pairs are equal.
- The relative gap is |a − b| / max(a, b).
- **Proposed rule.** Judge only PRIIPs KIDs, for the same reason as SRRI: a UCITS OCF is an older document. Use a relative distance, with the materiality from `calibrate.propose_numeric` on the re-derived primary when the emitter is built.
- **Primary state.** The pass's source from `cost_scale.resolve_ongoing_charge` must not be `none`.

**Side finding.** About 80 universe funds still hold a UCITS KIID (pre-2023 format) while their factsheet reflects a current PRIIPs KID. Their primary document looks stale. That is a KIID-refresh question, not an M1 one; it is logged on FND-0484.

## Slice 4: Ongoing_Charge built, ON at 0.10 by the owner's order (2026-12-06, log 3604)

- **Built.** Switch `FACTSHEET_M1_OGC_ENABLED` (OFF), code `OGC_SRC_DIVERGENCE` (INFO).
  - The judgement: `source_m1.ogc_judgement`, `ogc_state` and `ogc_distance`. The distance is the relative gap abs(a - b) / max(a, b) between the pass's
    ratio and the factsheet's `ogc_pct` / 100. The record's `as_of` is the profile's `ogc_date`.
  - Judged only on a PRIIPs KID, and only when `cost_scale.resolve_ongoing_charge` resolved the value this pass (source not `none`).
  - The pipeline hook: `_ogc_m1_context` / `_ogc_m1_issues`. The KID format is the pass's own detection, else the stored one (R-4).
  - **One move in `pipeline.py`:** the ongoing-charge resolution now runs before the M1 hooks and the DQ rollup, so its INFO row joins this pass's DQ issues.
    Nothing between the old and the new place reads or writes the cost fields (the ACI refinement and the mismatch log stay where they were). A test pins the order.
- **Calibration** (`factsheet_m1_calibration.py`, Ongoing_Charge section, the stored ratio judged by the emitter's own function):

  | Converged | Diverged at 0.10 | Not a PRIIPs KID | No resolution | No factsheet value |
  |---|---|---|---|---|
  | 2,781 | 54 (1.9 %) | 85 | 19 | 3 |

  - Relative gap: q90 0.010, q95 0.027, q99 0.15, max 0.83. `propose_numeric` (floor 0.10) proposes 0.10.
  - Above 0.10 / 0.25 / 0.50: 54 / 12 / 2. The two largest: ES0145553022 (KID 0.09 % vs factsheet 0.54 %) and ES0122762000 (0.53 % vs 0.22 %).
- **Smoke.** The pipeline hook ran with the switch forced ON in memory only, on 40 live funds, in one transaction rolled back at the end:
  - 4 INFO divergences (3 known large gaps plus LU1433245245 at 0.16);
  - 40 SOURCE_M1 lines, all parsed by `parse_record`;
  - 5 funds went through the stored-format fallback.

## Slice 5: Fund_Nature built, ON at 0.75 by the owner's order (2026-12-06, log 3608)

- **Built.** Switch `FACTSHEET_M1_NATURE_ENABLED` (OFF), code `NAT_SRC_DIVERGENCE` (INFO). It never writes the nature: M2 stays forbidden.
  - The secondary: the equity share of the latest asset edition's KNOWN assets (equity, bonds, cash; `source_m1.equity_share`). Derivatives, funds /
    ETFs, real estate, commodities and `Other` carry no class. The edition abstains when less than half of its printed total has a class, or when it is invalid.
  - The distance (`nature_distance`): 1 - equity share for Renta Variable; the equity share for RF Flexible, RF Corto Plazo and Monetario.
    Mixtos, Alternativo, Estructurado and Restantes abstain: a breakdown cannot refute them.
  - The primary state (`nature_state`): EVIDENCED only when the classifier's documentary vote (`resolve_nature_evidence`'s primary with no benchmark,
    Morningstar or volatility input) gives the final nature, at the coarse level. An arbitrated, family-corrected or held nature is UNREPRODUCED.
  - The pipeline hook: `_nature_m1_context` / `_nature_m1_issues`, after the Ongoing_Charge hook.
- **Calibration** (`factsheet_m1_calibration.py`, Fund_Nature section; the documentary vote re-run on the stored KIID text and name):

  | Converged | Diverged at 0.5 | No usable edition | Nature abstains | Unreproduced |
  |---|---|---|---|---|
  | 2,070 | 24 (1.15 %) | 329 | 301 | 218 |

  - Contradicting share: q90 0.044, q95 0.081, q99 0.59. `propose_numeric` (floor 0.5) proposes 0.5: the majority of the known assets.
  - Above 0.25 / 0.50 / 0.75 / 0.90: RV 25 / 19 / 16 / 15 of 1,373; RF Flexible 7 / 5 / 1 / 0 of 430; RF Corto Plazo 1 / 0 / 0 / 0 of 252; Monetario 0 of 39.
- **What the divergences are** (read on the top cases):
  - **Candidates to read (likely misclassified):** long/short, market-neutral, volatility and absolute-return funds classified Renta Variable, such as AQR
    Delphi (LU1842779305 family, 2.65 % equity), Pictet TR Atlas (LU1433232854), Amundi Volatility Euro (LU0272941971); multi-asset funds classified RF
    Flexible, such as DB PrivatMandat Wachstum (LU0193173233, 85 % equity of known assets).
  - **Structural false positives:** synthetic or derivative-overlay equity funds whose breakdown shows only the collateral (bonds, cash), such as
    IE0003NS1VX6 (Optimized Equity Income) and IE00B1W56J03 (an index fund printed as 101.78 % cash). An INFO row on them is noise, never a defect.
- **Smoke.** The pipeline hook ran with the switch forced ON in memory only, on 40 live funds, in one transaction rolled back at the end:
  3 INFO divergences (the three seeded known cases) and 29 SOURCE_M1 lines, all parsed by `parse_record`.

## Slice 6: One_Off_Fees (entry fee) built, ON by the owner's order (2026-12-06, log 3608)

- **Built.** Switch `FACTSHEET_M1_FEE_ENABLED` (OFF), code `FEE_SRC_DIVERGENCE` (INFO).
  - The secondary: DB's latest applied entry fee (`silver.fund_distributor_terms.entry_applied_pct`, `source_m1.load_fee_context`).
  - The distance (`fee_distance`): the applied fee's excess over the KID maximum, in percentage points. The KID prints a MAXIMUM, so DB charging less
    is never a divergence. The exit fee has no secondary: the factsheet prints none.
  - The primary state (`fee_state`): EVIDENCED only when this pass extracted the maximum (`Entry_Fee_Pct_Max` in the record); a CACHED pass abstains.
  - The pipeline hook: `_fee_m1_context` / `_fee_m1_issues`, after the Fund_Nature hook. The KID format is the pass's detection, else the stored one (R-4).
- **Calibration** (the stored maximum): DB applies 0 % on 2,156 of the 2,157 PRIIPs pairs. One divergence: IE00B3Q8M574 (GAM, KID maximum 3 %,
  DB applied 5 %, terms of 2026-11-11). 695 funds have no stored maximum, 87 no DB terms, 3 are not PRIIPs. Materiality `0`: any excess.
- **Smoke.** The pipeline hook ran with the switch forced ON in memory only, on 38 live funds, in one transaction rolled back at the end:
  1 INFO divergence (IE00B3Q8M574) and 27 SOURCE_M1 lines, all parsed by `parse_record`; every fund went through the stored-format fallback.

## Slice 7: Sector_Focus built, ON at 0.9 by the owner's order; Investment_Focus measured (2026-12-06, log 3610)

- **Built.** Switch `FACTSHEET_M1_SECTOR_ENABLED` (OFF), code `SECT_SRC_DIVERGENCE` (INFO). It never writes the focus: M2 stays forbidden.
  - The secondary: the GICS shares of the latest sector edition (`source_m1.sector_shares`); the edition abstains when less than half of its printed
    total has a GICS sector (bond sectors such as Government, abs and mbs carry none). The record holds the shares as one `Sector:share;...` string.
  - The distance (`sector_distance`): the largest share of a GICS sector OUTSIDE the sectors the declared focus covers (`SECTOR_FOCUS_GICS`). A dominant
    foreign sector contradicts the focus; a thematic fund spread over several sectors does not. Renta Variable only; Inflation-Linked and Multi-Theme abstain.
  - The primary state (`sector_state`): EVIDENCED only when the documentary chain gives the final value. That chain is now ONE function in the
    characterizer (`detect_theme_documentary` / `documentary_focus`), which `characterize_fund` itself calls (P#11; behaviour unchanged).
- **Calibration:** 312 judged. Above 0.50 / 0.60 / 0.75 / 0.90: 61 / 42 / 23 / 18. Proposed 0.75 (q95 is 0.955).
- **Primary defect found (logged on FND-0484, log 3609):** `detect_theme_extended` matches name signals as plain substrings, so `tech` fires inside
  `biotech` / `medtech`. 18 biotech and medtech funds (Pictet Biotech, DWS ESG Biotech, BB MedTech...) carry Sector_Focus `Technology & Innovation`
  while their factsheet is 95-100 % Health Care. They are 18 of the 23 rows at 0.75. The fix is a classifier change (R-2), not an M1 one.
- **Investment_Focus: measured, held.** `Broad` is the value given when no theme is detected (the `Core/General` default), so under the norm (section 5)
  it is a DEFAULT, which M1 does not judge. Yet 30 RV `Broad` funds are over 90 % one GICS sector in the factsheet, and they read as real sector funds
  the theme detector misses (Wellington Global Healthcare IE00BF2ZVB54, Janus Pan-European Property LU0088927925, Fidelity Global Financial Services
  LU1273508926). Judging them needs the owner's ruling (a registered exception for the `Broad` sentinel), so no emitter was built.
- **Smoke.** The pipeline hook ran with the switch forced ON in memory only, on 40 live Sector-focus funds, in one transaction rolled back at the end:
  5 INFO divergences (3 biotech / medtech, 2 industrials-heavy DWS classes) and 31 SOURCE_M1 lines, all parsed by `parse_record`.

## Theme fix and refresh (2026-12-06, owner's order, log 3610)

- **Fix (9d2b9ae, receipt PASS 9,339):** `classify_utils.match_theme_signal`: a name signal inside a longer matching signal yields to it (`tech` inside `biotech` /
  `medtech`), and the longer signal takes its place in the map order. `detect_theme` and `detect_theme_extended` both use it; `medtech` maps to Healthcare.
  Measured old vs new over 3,775 names: 20 names move (10 to Biotechnology, 10 to Healthcare), plus 4 ROBOTECH names to Robotics (same Sector_Focus).
- **Refresh (R-2 step 3):** FORCE_REFRESH and P1 nature-first on the 18 universe funds (RC 0, no ERROR). Theme: Healthcare 10, Biotechnology 8; Sector_Focus:
  Healthcare & Life Sciences 18 of 18; KIID_Status back to OK. The Sector_Focus calibration after the refresh: 312 judged, **0** above 0.9 (18 before).

## Slice 8: Investment_Focus built, switch OFF (2026-12-06, owner ruling log 3610)

- **Built.** Switch `FACTSHEET_M1_IFOCUS_ENABLED` (OFF), code `IFOC_SRC_DIVERGENCE` (INFO), materiality 0.9. It never writes the focus: M2 stays forbidden.
  - The secondary: the same GICS shares as Sector_Focus (`sector_shares`, same edition and abstention).
  - The distance (`ifocus_distance`): the largest GICS share of a fund declared `Broad`; Renta Variable only. `Sector` and `Thematic` abstain (the
    Sector_Focus check judges them).
  - The primary state (`ifocus_state`): `Broad` from the no-theme default is a DEFAULT (norm section 5). It is judged only through the registered
    exception **`EXC-IFOC-BROAD`** (registry and norm section 7, dormant with the switch); the record names it as the primary source.
- **Calibration:** 1,187 judged (1,157 converged, 30 diverged); above 0.60 / 0.75 / 0.90 / 0.95: 67 / 42 / 30 / 28. The 30 read as sector funds the theme
  detector misses: Health Care (10, e.g. Wellington Global Healthcare IE00BF2ZVB54), Financials (10, e.g. Fidelity Global Financial Services LU1273508926),
  Real Estate (4, e.g. Janus Pan-European Property LU0088927925), Materials (5), Information Technology (1).
- **Smoke.** The pipeline hook ran with the switch forced ON in memory only, on 40 live funds, in one rolled-back transaction: 3 INFO divergences (the three
  named funds) and 12 SOURCE_M1 lines, all parsed by `parse_record`.

## Slice 9: Class_Access_KID built, switch OFF (2026-12-06, owner's order "build it, shipped OFF", log 3610)

- **Built.** Switch `FACTSHEET_M1_ACCESS_ENABLED` (OFF), code `ACC_SRC_DIVERGENCE` (INFO). It never writes a value: M2 stays forbidden; the KID columns
  stay the factsheet sync's (`p1_factsheet_sync.sync_kid_terms`).
  - The primary: the minimum initial investment this pass's KID text states, read by `kid_access_terms` (the one reader, P#11). EVIDENCED when the text
    states one; otherwise NOT_DISCOVERED (no row).
  - The secondary: DB's latest factsheet minimum (`min_initial` / `min_ccy`), read by `shared.class_access.load_latest_terms` (the one reader).
  - The distance (`access_distance`): relative gap abs(a − b) / max(a, b), same unit only; a different currency or a share count against money
    abstains (a different measure, not a gap).
  - The investor restriction has no DB counterpart, so M1 does not judge it.
  - Two facts (what the manager sets, what the distributor requires), compared, never merged. The hook runs in `run_block` like the other slices.
- **Calibration:** 2,937 universe KIDs; 2,643 state no minimum, 1 has no DB terms, 36 differ in unit (mostly KID 5,000 USD vs DB 5,000 EUR), 257 judged:
  249 equal, 8 apart by 0.8 or more. Nothing lies between 0 and 0.8, so 0.5 emits exactly those 8 (as would 0.01).
  - The 8: IE00BL6KD459 / IE00BD0NCQ93 (KID 100,000 vs DB 1,000,000), four IE classes (100,000 vs 500,000), LU1811365029 (100,000 USD vs 5,000 USD),
    ES0125757015 (KID reads 0: the KID prints "5.000.0000 euros", a typo in the document, vs DB 10,000,000).
- **Smoke.** The pipeline hook ran with the switch forced ON in memory only, on 40 live funds, in one rolled-back transaction: 4 INFO divergences and
  37 SOURCE_M1 lines, all parsed by `parse_record`.

## Slice 10: Geography (development axis) built, switch OFF (2026-12-07, owner ruling log 3648; session 3 of 3)

- **Input** (owner ruling FND-0442 log 3643): the factsheet's Emerging share only. The 2b tier is not viable (no T_region in any group), so M1 does not
  judge the region; it never writes a value.
- **Built.** Switch `FACTSHEET_M1_GEO_ENABLED` (OFF), thresholds `FACTSHEET_M1_GEO_T_EM_BY_GROUP` (equity 0.344, bonds 0.9816, mixed None: the FND-0442
  calibration, log 3642), code `GEO_SRC_DIVERGENCE` (INFO), materiality 1.0.
  - The primary: this pass's effective (Geography, Development_Status) pair, EVIDENCED when `derive_geography_source` credits a primary signal
    (`kiid` / `name` / `mandate` / `index`). `default` (393 funds), `unreproduced`, `wrong_doc` and a factsheet-held value are not judged.
    The derivation of `Geography_Source` moved above the M1 block in `run_block` (same inputs, same output; nothing below it changes Geography).
  - The secondary: the latest geography edition's Emerging share, read as the calibration read it (`_geo_usable`: valid, domicile guard, age
    <= 120 days; mapped share >= 0.70).
  - The distance (`geo_distance`): Emerging share / T_em of the nature group. Judged pairs: Global / Europe / North America / Japan with
    Global/Mixed or Developed, the false-positive candidates the calibration covered. A stored Emerging / Frontier pair, Asia-Pacific and other
    regions abstain: the reverse direction has no calibrated threshold (measured below: it is noisy).
- **Calibration** (`factsheet_m1_calibration.py`, stored pairs, 2,942 universe funds, read-only): 1,595 converged, **27 diverged** (equity 27 of
  1,178; bonds 0 of 444); skipped: 500 distance abstains (mixed, other natures, emerging or other pairs), 412 no usable edition, 393 default,
  15 other.
  - About 16 of the 27 are real `Development_Status` defects: 12 classes of DWS Invest ESG Global Emerging Markets Equities and iShares EM Equity
    Index (LU1811364303), stored Global/Mixed; GS Emerging Europe Equity (LU0113311731, factsheet data of 2022-01) and Fidelity EMEA
    (LU0303816705), stored Europe/Developed; SISF BIC (LU0232931963 / LU0232932698), stored Global/Mixed. All logged on FND-0486.
  - About 11 look like global funds with an emerging tilt (MS Global Opportunity, 7 classes at 0.38; Kopernik Global All-Cap; Robeco Smart
    Mobility; Carmignac Tech Solutions, stored Europe): INFO, a reader's check.
  - Reverse direction (not judged): 202 evidenced Emerging / Frontier pairs have a usable edition; 6 hold 0 % Emerging (bond and mixed funds stored
    Global/Emerging) and Hong Kong counts as developed, so a China fund can read 10 %. No threshold is proposed.
- **Smoke.** The pipeline hooks ran with the switch forced ON in memory only, on the 27 + 20 funds (md5), in one rolled-back transaction: 27 INFO
  `GEO_SRC_DIVERGENCE` rows, 33 SOURCE_M1 lines (27 diverged, 6 converged), all parsed by `parse_record`.

## Contract gap: ruled 2026-12-06

**The gap.** Section 4 of the norm named `control.audit_finding` as part of the divergence history. That table cannot hold it without DDL:
- `domain` has a CHECK (`p2_metrics`, `cost_attributes`);
- `value` / `reference_value` are `double precision`, so a categorical pair does not fit.

**Owner ruling (log 3586).** `ingestion_log` is the standard. There is no DDL, so the closure of FND-0482 and the start of FND-0442 are not delayed. The message must be a structured key=value record.

**Delivered.**
- Norm section 4 is amended (history, record format), and so is NORMAS_IMPLEMENTACION section 4.13.
- `shared/factsheet_evidence/divergence.py` writes the record (RECORD_KEYS, RECORD_VERSION 1) and reads it back with `parse_record`, which refuses an incomplete line.
- Tests: exact round trip, including quotes, brackets, `=`, non-ASCII text and a missing side.

## Switch activation (2026-12-06)

**Scope.** Both switches are ON in one commit: `shared/config.py`; the registry statuses go `dormant` -> `enforced` (`shared/source_policy.py`); norm sections 4 and 7.

**Smoke before the commit.** The pipeline's own hooks (`_fx_m1_context` / `_fx_m1_issues`, `_cq_m1_context` / `_cq_m1_issues`) ran on 42 universe funds of the live store, inside ONE transaction rolled back at the end:
- the sample was the 22 calibrated divergent funds, plus 20 by md5;
- context loads: 2,942 profiles, 2,752 currency editions, 2,680 credit editions;
- DQ: exactly the 22 calibrated divergences (FCY 5, HDG 14, CQ 3), all INFO;
- history: 61 `SOURCE_M1` lines, all INFO, all parsed by `parse_record`;
- ACY: silent.

**Expected on the next P1 pass** (whole universe): 22 INFO DQ rows, and about one history line per compared fund and code. `Data_Quality_Flag` does not move.

## Owner actions

- Geography was ruled 2026-12-07 (log 3659): ON at the calibrated thresholds (about 27 INFO rows, never a value). Rollback = the switch back to False,
  plus its status back to `dormant:` in the registry and the norm, in the same commit.
- Sector_Focus was ruled 2026-12-06 (log 3610): ON at 0.9 (about 18 rows, most of them the biotech / medtech defect, fixed in 9d2b9ae; they converge once refreshed).
- Fund_Nature (ON at 0.75, about 17 rows) and One_Off_Fees (ON, about 1 row) were ruled 2026-12-06 (log 3608; 0.75 corrects the 0.5 of log 3605).
- Investment_Focus (ON at 0.9 under `EXC-IFOC-BROAD`, about 30 rows) and Class_Access_KID (ON at 0.5, 8 rows) were ordered 2026-12-06 (log 3613).
- The `biotech` / `medtech` theme defect was fixed (9d2b9ae) and the 18 funds refreshed (log 3611).
- Ongoing_Charge was ruled 2026-12-06 (log 3604): ON at 0.10 (about 54 INFO rows).
- SRRI was ruled 2026-12-06 (log 3593): ON at 2+ steps. A 1-step gap is time-lag noise between monthly editions, so only structural
  discrepancies are emitted, such as the three LU33 classes. No impact on P3 selection. Rollback of either check = its switch back to False, plus its status back to `dormant:` in the registry and section 7, in the same commit.

## Cost log

| Session | Documents read | Defects found | Notes |
|---|---|---|---|
| 1 (2026-12-06) | handoff, norm, registry, plan rev. 5, FND-0402 tier, FX pipeline paths; 4 profiling queries, 2 calibration runs (22 s each) | 1 primary defect (Asset_Currency name detector, about 213 funds); 14 hedging, 5 class-currency and 3 credit divergences to read | FX trio and Credit_Quality built, switched OFF; ACY uncalibrated. Left for sessions 2-3: Fund_Nature, SRRI, Ongoing_Charge, One_Off_Fees, Investment_Focus, Sector_Focus, Class_Access_KID, then NORM-021 retirement |
| 2 (2026-12-06) | slices 3-9 (SRRI, OGC, NAT, FEE, SECT, IFOC, ACC): one calibration run per slice, one rolled-back smoke each; 18 KIDs refreshed by P1 | 1 primary defect fixed (theme `tech` inside `biotech` / `medtech`, 9d2b9ae, 18 funds); 1 document typo (ES0125757015 KID minimum) | all 10 built checks ON by owner order except ACY (silent); left: Geography (after FND-0442), NORM-021 retirement |
| 3 (2026-12-07) | slice 10 (Geography): one calibration run (stored pairs), one rolled-back smoke | 16 `Development_Status` defects confirmed (FND-0486, opened by owner order) | built OFF; exit metric: 12 of 12 policies have a calibrated M1 once the owner orders the switch (or rules it built-and-calibrated); NORM-021 retired |
