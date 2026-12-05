# Handoff: factsheet evidence for Credit_Quality (FND-0402)

One page, rewritten in place. State on 2026-12-05. Start with the preflight check, then read the FND-0402 logs 3492 and 3494.

## Why this package
- The Geography package stopped at its value gate (FND-0442 log 3491): no live scoring, eligibility or build rule reads Geography. The macro betas were retired from the scorer on 2026-10-04 (FND-0225).
- Credit_Quality does reach selection. `fund_scorer.check_hard_filters` excludes `High Yield` from Defensiva.
- `classify_utils.derive_credit_quality(nature, name)` reads no KIID text (root cause, FND-0402).

## Verified facts (2026-12-05, read-only)
- **Ratings available:** DB factsheet credit breakdown (`silver.fund_factsheet_breakdown`, section `credit`), S&P-style labels. HY = BB+ and below. The codes `850`, `995`, `997` and `Other` have no legend and must be treated as unknown weight.
- **Disagreement**, among Renta Fija Flexible / Renta Fija Corto Plazo / Monetario funds with rated weight ≥ 50%:

| Stored Credit_Quality | HY-majority by factsheet | IG-majority |
|---|---|---|
| Investment Grade | 23 of 234 | 160 |
| Mixed | 64 of 339 | 222 |
| High Yield | 67 of 79 | 3 |

- **Held fund:** IE00008TZ2E8 (Defensiva, PRODUCTION and latest DRAFT) is stored `Investment Grade` and shows HY 81.4%. It is under a **data hold** from 2026-12-05 to 2027-03-05 (commit 624cf77, `shared/config.py` `P3_DATA_HOLDS`). Release = delete the entry when FND-0402 has its verdict.
- **Gate:** FND-0402 is BLOCKED on FND-0438 (R6). Building and measuring are allowed now; the live switch-on waits for FND-0438.
- **Related:** FND-0397 (Fund_Nature review of the same fund family, BLOCKED).

## Standing method (owner-approved for the Geography package; reuse)
- Seal the sample and commit the adjudication matrix before reading anything (`scripts/audit/p1/geo_ground_truth.py` is the pattern).
- Read the KIID labels first; fetch prospectuses only for the residual cases.
- **Symmetric matrix:** silent truth = UNDECIDABLE whatever the rule returns; an abstention is UNDECIDABLE. UNDECIDABLE cases are replaced from a sealed per-stratum reserve until n_eff = 100 decided. State the power of the test.
- **Acceptance:** Wilson 95% lower bound ≥ 90%.
- Calibrate per nature on the funds with evidence; never carry thresholds over between natures. Unknown codes count as unknown weight.
- The factsheet is the lowest evidence tier: KIID text always wins. Retention on stale data, never a revert. Higher layers always win (unit tests).
- Old-vs-new replay over the whole universe, plus the named Defensiva eligibility diff (before / after) for PRODUCTION and DRAFT.
- One full receipt for the package.

## Owner design decision (2026-12-05, FND-0402 log 3496)
`Credit_Quality` = **effective credit-risk exposure** (prudential), because it feeds the Defensiva High Yield filter. The precedence is asymmetric:
1. An explicit **High Yield or Mixed mandate** in the KIID/prospectus always prevails. A temporary fall of HY exposure in a monthly factsheet never reclassifies the fund to Investment Grade.
2. **Factsheet HY exposure above a calibrated threshold** prevails over a KIID that is silent, flexible or says Investment Grade (case IE00008TZ2E8). The fund becomes ineligible for Defensiva.
3. **Investment Grade needs both sources to agree:** no HY mandate in the KIID/prospectus AND an IG breakdown in the factsheet.

Production stays gated exclusively by FND-0438.

**For the plan to settle** (not decided):
- the value when IG cannot be confirmed (no factsheet and a silent KIID: today's nature-derived default no longer qualifies);
- KIID `Mixed` + factsheet HY above the threshold (read as High Yield under rule 2);
- the HY threshold per nature and its persistence (one edition stored so far);
- unknown codes as unknown weight;
- whether the Mixtos exclusion from Credit_Quality auto-correction still applies.

## Next package after this one: the macro layer (**FND-0479**, DEPENDS_ON FND-0402)
The macro-layer recovery has its own ticket, **FND-0479** (`[P3-ROADMAP]`, CHG/MEDIUM, opened 2026-12-05; FND-0442 log 3500). It starts when FND-0402 closes. The owner does not consider the macro layer worthless: the 2026-10-04 retirement (plain-text reference only: FND-0225, closed) rested on a coverage artifact and a unit mismatch, not on a test of the design.
- **Phase 1, scale and intra-nature calibration:** cross-sectional quantiles or z-scores computed strictly within each `Fund_Nature`, replacing the static thresholds. The constants and code were removed from `fund_scorer.py` / `shared/config.py`, so they are re-added, not re-tuned. Also checks whether Geography accuracy (FND-0442) changes beta magnitude within each nature.
- **Phase 2, PIT gate:** focus on `Crisis_Financiera` and the inflation regimes: ranking, net return, 15% maximum drawdown. It needs the PIT macro path (PIT v1 does not recompute the macro metrics). The switch ships OFF; production needs your approval.

Prior evidence: `proyecto3/AGENTS.md` Layer 3 (PIT: no robust benefit beyond 2008-09, with the mis-scaled thresholds) and `proyecto3/src/pit_crisis_variants.py`.

Facts measured 2026-12-05 (`gold.fund_metrics`, since_inception, real_flag 0):
- `beta_spread_hy` is non-null for 2,660 of 2,942 funds. The ~10% of FND-0225 was the single-pass VIF dropping `spread_hy`, since fixed by the iterative VIF.
- What remains is **magnitude**: |beta_spread_hy| > 0.01 for ~10% of funds, and the median |beta_vix| is ~1e-4 (the unit mismatch).
- Default-Global funds have smaller betas (4% above 0.01, against 10.7%). This is probably a nature-mix effect; test it within nature.
- Only Geography and Development_Status enter the P2 regression; Credit_Quality does not.

## Not this package
Geography (FND-0442: data quality only), the SRRI pair (the Defensiva filter uses `srri_nav`, not the KIID SRRI), RHP / Accumulation, and the P3 factsheet attributes (deferred).
