# FND-0484: M1 cross-checks of the selection attributes against the DB factsheet (decision record)

One page, rewritten in place. Contract: `doc/reglas/NORMAS_FUENTES_EVIDENCIA.md` (sections 4 and 8); registry: `shared/source_policy.py`; framework: `shared/factsheet_evidence/` (FND-0482).

## Exit metric, time box, state

- **Exit metric** (owner, 2026-12-06, log 3576): every one of the 12 selection policies has a factsheet M1 cross-check with an empirically calibrated threshold, and NORM-021 is retired.
- **Time box:** 3 sessions, tracked apart from FND-0482. Session 1 started 2026-12-06.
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
| `Fund_Nature`, `SRRI`, `Ongoing_Charge`, `One_Off_Fees`, `Investment_Focus`, `Sector_Focus`, `Class_Access_KID` | planned:FND-0484 | none yet | planned | sessions 2 and 3 |
| `Geography` | planned:FND-0484 (moved from FND-0482 when that ticket closed, 2026-12-06) | `GEO_SRC_DIVERGENCE` | planned | sessions 2 and 3, after the FND-0442 calibration of its tier |

NORM-021 (`p1_factsheet_sync.kid_audit`): still live. It is retired when every pair it counts has a per-fund M1 emitter. `currency` is done; `risk_level`, `ogc`, `mgmt_fee_le_kid_cost`, `share_type` and `horizon` are not.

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

- **None.** Rollback of either check = its switch back to False, plus its status back to `dormant:` in the registry and section 7, in the same commit.

## Cost log

| Session | Documents read | Defects found | Notes |
|---|---|---|---|
| 1 (2026-12-06) | handoff, norm, registry, plan rev. 5, FND-0402 tier, FX pipeline paths; 4 profiling queries, 2 calibration runs (22 s each) | 1 primary defect (Asset_Currency name detector, about 213 funds); 14 hedging, 5 class-currency and 3 credit divergences to read | FX trio and Credit_Quality built, switched OFF; ACY uncalibrated. Left for sessions 2-3: Fund_Nature, SRRI, Ongoing_Charge, One_Off_Fees, Investment_Focus, Sector_Focus, Class_Access_KID, then NORM-021 retirement |
