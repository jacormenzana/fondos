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

## Open decision for the owner (before planning the build)
- Does `Credit_Quality` mean the **stated mandate** (KIID) or the **realized rating exposure** (factsheet)? It feeds a risk filter, so the answer sets the truth definition and which source may override.
- Does the Mixtos exclusion from Credit_Quality auto-correction still apply?

## Not this package
Geography (FND-0442: data quality only), the SRRI pair (the Defensiva filter uses `srri_nav`, not the KIID SRRI), RHP / Accumulation, and the P3 factsheet attributes (deferred).
