# GEO_KIID_GLOBAL — FND-0442 part (3): decision record

One page, rewritten in place (working method, outcome packages). Specification: `doc/decisiones/PREREG_FND-0442.md` (never edited for results).

## State (2026-12-07: CLOSED, part (3) REJECTED)

| Phase | State |
|---|---|
| 0 — Q0 parser accuracy | **PASS** (below) |
| 0 — vocabulary / country map, consumer re-test, exit-metric baseline | **done** (below) |
| 1 — `shared/factsheet_evidence/` + Credit port | **done** (FND-0482 CLOSED 2026-12-06) |
| 2 — Geography pilot (2a guard, 2b tier) | **in progress**: samples sealed, dev labelled, 2a amended by owner ruling and re-measured on dev (3 of 3 changed sources right); 2b built OFF; inter-rater passed (run 3); calibrated: no T_region in any group; **2b not viable (owner, log 3643), OFF for good; 2a frozen; holdout A: gate 1 PASS, gate 2 FAIL (33 of 44, Wilson lower 0.630) → 2a stays OFF (PREREG section 7)**; no switch ships |
| Closure (owner, logs 3647 and 3660) | **part (3) REJECTED**; parts (1) and (2) moved to a deferred LOW successor ticket (below) |

## Q0 — DB factsheet geography parser vs the PDF

- Sample: 30 sealed editions (`doc/audit/factsheet_parser_check/geography_sample.csv`, commit 0d59051), drawn before any PDF was opened.
- Read blind (parsed rows not displayed), every printed row recorded in `geography_read.csv`; all 30 PDFs on disk are the stored version (SHA-256).
- **Result: 261 of 261 rows agree (100 %, one-sided 95 % Wilson lower 99.0 %); 30 of 30 editions fully right. Gate (≥ 98 %, ≥ 27 comparable): PASS.** Branch 2b stays open.

Findings for the tier design (the parser is faithful; these are properties of what DB prints):

1. **ISO-3166 numeric codes as labels:** `036` Australia, `040` Austria, `056` Belgium, `060` Bermuda, `076` Brazil (seen in 15 of 30 editions). The country map must translate them, or their weight counts as unmapped.
2. **Domicile, not exposure, on funds of funds:** LU2132880910 (Ireland 84.0 + Luxembourg 16.0), LU2132883187 (Ireland 69.5 + Luxembourg 26.0), LU0119196938 (Luxembourg 92.8), LU1191877965 (Luxembourg 99.8); LU0148742835 partly (Luxembourg 28.2). The tier needs a domicile guard: an edition dominated by fund domiciles (IE / LU) is unusable as exposure evidence.
3. **Top-10 cap:** 23 of 30 editions print 10 rows; printed totals are below 100 %. Shares are taken on the total printed weight (PREREG §6).
4. **Zero and negative weights** (`0.00`, `-0.00`, `-0.07`): valid rows; the tier ignores weights ≤ 0.
5. **Non-country labels:** `Other`, `Not available`, `European Union` — unmapped weight except `European Union` (Europe).

## Vocabulary and country map (latest in-universe editions, 2,748 funds, 118 labels)

- No country-to-region map exists in the code: Phase 2 adds it to `classify_utils.py` (R-1), on top of `_GEO_ES_TO_EN`.
- **ISO-3166 numeric codes** carry 2.8 % of the printed weight: `036` (560 funds), `076` (368), `056` (335), `040` (157), `060` (108), `032` (54), `092` (16), `024`, `068`, `044`, `531`. The same country also prints by name on other funds (`Australia` 23, `Brazil` 19): the map takes both.
- **`Namibia` is DB's "NA" (not available), not the country:** 167 funds (110 equity; the Nordic fund LU0278528822 prints it at 2.5 %), median weight 2.6 %, 26 at 10 % or more, one at 100 %; it never appears on an edition that prints `Not available` (0 of 167). The map treats it as unmapped.
- Unmapped weight (`Other`, `Not available`, `Namibia`, `Supranational`, `Global`): about 2.8 % of the total. `European Union` maps to Europe.
- **Domicile-dominated editions:** Ireland + Luxembourg at least 50 % of the printed total on 94 editions (70 %: 90; 90 %: 76). These are the domicile guard's population.

## Consumers re-tested (2026-12-06)

- Live P3 scorer, builder and gates: no read of `Geography`, `Development_Status` or `Investment_Universe` (log 3491 still holds).
- P2 macro OLS: both columns choose the VIF-protected regional factors (`macro_sensitivity._GEO_FORCE_KEEP` / `_DEV_STATUS_FORCE_KEEP`), so a changed value moves that fund's betas. The betas reach P3 only through `MACRO_LEGS_*`, permanently OFF (FND-0479). The plan's P2 refit of changed ISINs covers this.
- Monthly report: displays `Geography`, masking `default` / `wrong_doc` as "not determined". PIT studies (`pit_macro`, `pit_p35a_prep` D6, `pit_p37_snapshot`) read today's value: research only.

## Exit metric baseline

In-universe `Global`: 1,832 of 2,942 funds; by source kiid 1,030 (438 benchmark-only, G1), default 393, mandate 269, name 136, wrong_doc 4. **Backed by evidence (not `default`, not benchmark-only): 997 of 1,832 = 54.4 %.** The precision side is measured on holdout A in Phase 2 (before and after).

## Phase 2 (started 2026-12-06)

- **2a guard built, OFF.** `classify_utils.geography_kiid_trace` returns (value, signal, route); `detect_geography_from_kiid` is its first field. With
  `GEO_KIID_BENCHMARK_GUARD_ENABLED` ON, a benchmark entry of the Global list returns None (route `benchmark_guarded`), with no fall-through. OFF: 0 diffs
  against the previous extractor over 3,775 KIID texts.
- **Groups re-measured at the draw** (PREREG section 10): G1 430, G2 231, G3 187, G4 182 of 1,030 in-universe kiid-Global funds.
- **Samples drawn and sealed** (`doc/audit/geo_kiid_global/SAMPLES.md`, sha256 per list): holdout A 125 (G1 64, G2 33, G3 28), reserve A 100, holdout B 80
  (bonds 49, mixed 17, equity 14), reserve B **72** (the usable `default` population is 152, so the reserve is short of 100), dev 60 (15 per group).
  Populations after the exclusions (358 ISINs): A 773, B 152, G1 393, G2 208, G3 172, G4 172.
- **Dev labelled** (`labels_dev.csv`, document first, blind to the factsheet; the FND-0441 rules): G1 15 global; G2 13 global + 2 emerging; G3 15 global;
  G4 7 global + 5 emerging + 3 not stated. Every emerging row is already stored as Global + Emerging / Frontier (the standard representation), so dev shows
  **no wrong value in G1-G3**, and no G2 / G3 guard is justified (PREREG section 6 allows one only where a dev row shows an error).
  Two rows to confirm with the owner: IE000FZ5BIF1 (passive, replicates a developed-countries index: index universe read as the mandate) and LU0618658370
  (North America + Europe: two regions, Global by the derivation).
- **Guard semantics corrected before the freeze:** a benchmark entry is SKIPPED and the other Global phrases still count; only when none matches does the
  extractor return None (never a later group or the product name). The first version returned at the benchmark and hid real phrases that follow it.
  Identity with the switch OFF: still 0 diffs over 3,775 texts.
- **2a on dev (switch ON, simulated): it fails the precision gate.** Of the 15 G1 funds, 8 stay `kiid` (a real Global phrase), 4 move to `name`, 1 to
  `mandate`, **2 fall to `default`** although the document states a global mandate (IE00BRJG6X20 "in any country"; LU1502282632 "actividad predominante en
  todo el mundo"). Changed sources right: 5 of 7. No wrong region (the values stay Global): only the lineage is wrong.
  The design cannot be frozen as pre-registered: the ruling below is the owner's.
- **Owner rulings (log 3617):** 2a amended (option a, PREREG section 10, commit e7f8f89 before any code): "in any country", "de cualquier país", "en todo el
  mundo" join the KIID Global list with the switch ON only, each inside an investment-mandate sentence (a verb of investing or a holding noun; no investor /
  distribution wording; no negation or manager scope before it). Labels of IE000FZ5BIF1 and LU0618658370 confirmed (Global). The blind inter-rater file is
  with the owner.
- **2a amended, re-measured on dev** (`geo_kiid_global.py --stage measure --set dev`): G1 12 stay `kiid` (4 recovered by the new phrases, all labelled
  global: IE00BRJG6X20, LU1502282632, LU1983261782, IE00B00LSD17), 2 move to `name`, 1 to `mandate`: **changed sources 3, right 3** (one-sided 95 % Wilson
  lower 0.53, exact 0.37 on n = 3; the gate is judged on the holdouts). G2, G3, G4: no source changes. Stored values right: G1-G3 45 of 45, G4 12 of 15.
- **Whole corpus, guard OFF:** 0 diffs over 3,775 texts (identity kept). **Guard ON, before vs after the amendment:** 139 traces change (116 in the universe;
  12 in sealed sets, counted only). 39 G1 funds keep a Global phrase instead of None; the other 100 change lineage only: `mandate` -> `kiid` 68,
  `default` -> `kiid` 10, `product_name` -> `objective` 13 (same source), and 8 `Europe` / `name` funds unchanged (a specific name beats a KIID Global,
  FIX-GEO-7). Simulated with the pipeline's order (KIID, FIX-GEO-7/8/11, mandate): **no `Geography` or `Development_Status` value changes** against the
  stored values; no Emergentes result is pre-empted. Unsealed changed sentences read: global mandates ("invests ... in shares ... in any country", "podrá
  invertir en todo el mundo, incluidos los mercados emergentes", "emisores de cualquier país, principalmente OCDE").
- **2b built, OFF, uncalibrated (2026-12-07):** 8fe0b45 country map (113 labels; offshore domiciles, `Namibia`, `Other`, `Supranational`, `Global`
  unmapped; MSCI developed list, euro-area members and Greece developed; Hong Kong / Macao in the China region, Hong Kong developed), measures
  (`shared/geo_breakdown.py`), `resolve_geography_factsheet` (TierSpec: default only; Monetario / Alternativo structural; 2 agreeing usable editions;
  usable = valid, Ireland + Luxembourg < 50 %, edition <= 120 days; mapped >= 0.70; top region >= T_region -> that region if writable (Europe, North
  America, Japan), any other dominant region -> no label; EM >= T_em -> Global + Emerging; else Global; hysteresis band 0.05 (provisional); retention
  WARN, never a silent revert). 34520ad `--stage calibrate` (refused until kappa passes). 8a6fc44 wired into the P1 pass (tier only where no signal
  gave a value, before the INTER rules; `Geography_Source` 'factsheet'; off for the run with `[NORM-023]` until the CHECK DDL).
- **Finding: one geography edition per fund.** All 2,751 funds hold exactly one edition (all downloaded 2026-12-01; next refresh due about 2026-12-31).
  With N = 2 the tier writes nothing before then: holdout B cannot reach the opening floor (n_changed >= 55) on written values until second editions exist.
- **Owner rulings (logs 3625-3626, PREREG section 10 amended first, d6b14e3):** Q2b is judged on holdout B NOW on the tier's SHADOW result (what it writes
  once a second agreeing edition exists; a fund changes when that differs from the stored pair); groups with fewer than 15 regional / emerging cases are
  calibrated with threshold = highest false-positive share + max(3 pp, one-sided 95 % Wilson upper bound of 0 of n candidates), not switched off; the map
  choices and the band 0.05 confirmed; the owner labels the 20 inter-rater rows himself; FND-0442 / FND-0484 stay RELATED.
- **Built on the rulings:** 38f4563 `--stage calibrate` applies the Wilson margin; b43ba9f `--stage open` (after the freeze only): prints ONLY n_changed
  per holdout (A: the 2a guard; B: the 2b tier's written or shadow result), tops up from the reserve in order below 55, writes `opened_<holdout>.csv` once;
  holdout B refused while no threshold is calibrated; `--stage measure` judges holdout B on the tier's outcome and reports gate 1.
- **Inter-rater (PREREG sections 5 and 10; second rater = blind fresh agent by owner ruling, log 3634):**
  - run 1 (`interrater.csv`, 20 dev rows, 620-character excerpts): kappa 0.519 FAIL. 7 disagreements, all first rater global vs not_stated: 3
    excerpt too narrow, 1 owner rule not given, 2 rule ambiguity (a global sector word), 1 first-rater error (a currency quote). Rulings (log 3637):
    a global word on a sector / theme is not a mandate; 4 dev labels corrected (ef290d2).
  - run 2 (`interrater_run2.csv`, 20 other dev rows, full investing sentences): observed 0.95, kappa 0.000 FAIL by the prevalence paradox (all 20
    first-rater global); the one disagreement was a filter miss of the packet.
  - run 3 (`interrater_run3.csv`, 5 per category over the whole calibration set, objective section + investing sentences): **kappa 0.810 PASS**,
    AC1 0.814. Disclosed deviation: the agent's rule 5 also said "a single country inside a region counts as that region". 3 disputes ruled (log 3641).
- **Label re-read (owner ruling, log 3641):** the 59 FND-0441 holdout `not_stated` labels quoted "no mandate sentence found" were re-read from the
  objective section: **28 of 59 were wrong** (3 ruled + 25 re-read: 14 global, 8 North America, 4 Europe, 2 emerging), kept in
  `geo_kiid_global/label_corrections.csv` (e542617; FND-0441's files untouched). Calibration set after: global 233, not_stated 92, emerging 31,
  Europe 19, North America 14, Japan 1.
- **Calibration (`--stage calibrate`, 2026-12-07; 390 labelled, 299 judged; skipped 23 no group, 61 no usable edition, 7 mapped share < 0.70):**

  | Group | n | T_region | T_em |
  |---|---|---|---|
  | equity | 146 | **none**: a global-labelled fund at 100 % Europe (8 regional cases) | **0.344** (max FP 31.4 % + 3 pp; emerging 16, recall 16) |
  | bonds | 99 | **none**: global-labelled funds at 100 % North America / China (8 regional) | **0.9816** (95.2 % + Wilson 2.9 %; emerging 9, recall 3) |
  | mixed | 54 | **none**: 98.1 % + Wilson 5.0 % > 100 % (3 regional) | none (no emerging case) |

  **Result: under the pre-registered rule (a group without both thresholds keeps the tier off) the 2b tier is OFF in every group.** Cause, read on the
  cases: funds whose KIID states a GLOBAL mandate routinely hold 92-100 % in one region (LU1679113404 "invierte a escala global": 100 % North
  America; LU1041599405 "mercados desarrollados y emergentes": 96 % North America), so a factsheet breakdown cannot separate a regional mandate from
  a concentrated global one at zero false positives. Only the Emerging share separates (equity: every emerging fund recalled at 0.344).
- **Owner ruling (log 3643): Q2b is not viable** (PREREG section 10, fc84682). `GEO_FACTSHEET_TIER_ENABLED` stays OFF for good, no threshold is
  written; holdout B and reserve B stay sealed and unread for good (3bbd011: the tool refuses them after the freeze too); the `Geography_Source`
  CHECK DDL is no longer needed. The Emerging-share signal is not written; it remains an input to FND-0484's Geography M1 (INFO only).
- **2a frozen (`GEO-KIID-GLOBAL-FROZEN`, 2026-12-07)** on the code of 3bbd011; blobs: `proyecto1/core/classify_utils.py` 223df41a,
  `scripts/audit/p1/geo_kiid_global.py` d128d4c6, `shared/config.py` 589f6da2 (`GEO_KIID_BENCHMARK_GUARD_ENABLED = False`). Last full receipt on
  that classifier code: 146d050 PASS (9,398 passed).
- **Holdout A opened** at the floor ruled by the owner (log 3645, PREREG section 10, 8599588 / 366bceb): n_changed 44 over holdout 125 + reserve 77;
  `opened_holdout_a.csv` 202 funds (386e507). **Labelled blind before measuring** (`labels_holdout_a.csv`, 049c3d6, sha256 2ee2b40a…): objective
  section + every investing sentence, blind to the factsheet and to which funds changed; 189 global, 7 emerging, 6 not_stated, 0 named region.
- **Gates on holdout A (`--stage measure --set holdout_a`, 2026-12-07; changed sources all in G1):**

  | Gate | Result |
  |---|---|
  | 1 — wrong named regions / Emerging | 0 → **PASS** |
  | 2 — changed-source precision (G1 = all) | 33 of 44 right; one-sided Wilson lower **0.630**, exact lower 0.620 (gate 0.90) → **FAIL** |
  | 3 — values that stay `kiid` (reported) | 157 of 158 right (G1 68/68, G2 51/51, G3 38/39); unchanged by the switch |

  Transitions: kiid→name 34, kiid→default 7, kiid→mandate 3. The 11 wrong, by cause (aggregate; the ISINs are not printed for this set):
  - 5 kiid→default on a KIID that states a worldwide mandate: the guard discards real evidence (value stays Global, source falls to "no evidence");
  - 3 kiid→name on a KIID that states no geography: the name is not evidence the document gives;
  - 3 on Emerging-mandate funds stored `Global/Mixed` (2 →name, 1 →mandate): the value is wrong before and after the switch (a pre-existing
    `Development_Status` defect, not caused by 2a). Without them: 33 of 41, still far below the gate.

  **Verdict: 2a stays OFF (PREREG section 7: a failure keeps that switch OFF).** With 2b not viable, Phase 2 ships no switch; the replay
  (`diff_step2a_only.csv`) and the live pass have no approved combination to cover. The exit metric is not met.

## Closure (owner rulings 2026-12-07, FND-0442 logs 3647 and 3660)

- **Part (3) REJECTED.** Both pre-registered switches failed their gates: 2a failed gate 2 on holdout A (33 of 44, Wilson lower 0.630, gate
  0.90); 2b was ruled not viable after calibration (no T_region in any group). `GEO_KIID_BENCHMARK_GUARD_ENABLED` and
  `GEO_FACTSHEET_TIER_ENABLED` stay OFF; the replay and the live pass of PREREG section 9 are not run.
- **A later study** of the guard logic starts from a NEW pre-registration. Holdout B and reserve B stay sealed and unread for it (the tool refuses
  them, 3bbd011); holdout A, its reserve, dev and the calibration set are seen data and cannot judge it.
- **Parts (1) and (2)** (467 `default` Globals and the P#10 NULL question; 59 `unreproduced` values) are not part of the rejection: they move to a
  LOW successor ticket, DEFERRED with review date 2027-03-01. No scoring or selection reads Geography.
- **Side findings, ticketed:** the Emerging-mandate funds stored `Global/Mixed` (3 on holdout A; 16 confirmed by the FND-0484 Geography M1) are
  FND-0486. The Emerging-share signal survives only as that INFO cross-check (FND-0484 slice 10, `GEO_SRC_DIVERGENCE`).
- **Exit metric** (PREREG section 8): not met; the package ends by rejection, not by its metric.

## Cost log

| Phase | Documents read | Sessions | Defects found |
|---|---|---|---|
| 0 | 30 factsheet PDFs | 1 (shared with FND-0481) | 0 parser defects; 3 design inputs (ISO codes, `Namibia` = NA, domicile guard) |
| 2 (holdout A) | 202 KIIDs (objective + investing sentences) | — | 2a: 11 of 44 changed sources wrong; 3 Emerging-mandate funds stored `Global/Mixed`; 28 of 59 FND-0441 `not_stated` labels wrong |
