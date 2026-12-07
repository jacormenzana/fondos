# PREREG — FND-0442 part (3): false `Global` from the KIID extractor, and the DB factsheet as evidence and as the lowest Geography tier

Pre-registration, written 2026-12-06 BEFORE any sample of this study is drawn and before any document or factsheet PDF of it is read. Plan rev. 5, approved by the owner
on 2026-12-06 after four review rounds. This page is the single specification. An edit after this commit is listed in section 10 with its reason; results go to the
decision record `doc/audit/GEO_KIID_GLOBAL_FND-0442.md`, never here.

## 1. Questions (each judged on its own)

| Id | Question | Switch (ships OFF) |
|---|---|---|
| Q0 | Does the DB factsheet parser read the geography breakdown exactly as the PDF prints it? | none (read-only check) |
| Q2a | Does removing benchmark names (and only the dev-justified worldwide phrases) from the KIID Global signals leave every changed fund correctly sourced? | `GEO_KIID_BENCHMARK_GUARD_ENABLED` |
| Q2b | Can the factsheet breakdown, as the LOWEST tier (only where the result would otherwise be the no-evidence `default`), label a fund without a wrong region? | `GEO_FACTSHEET_TIER_ENABLED` |

Value: data quality and lineage. No selection rule reads Geography (log 3491; FND-0479 REJECTED); Phase 0 re-checks every consumer before anything is built.

## 2. Prior exposure (disclosed)

- FND-0441 samples were read and labelled by the assistant: `doc/audit/geo_ground_truth/` dev 100, holdout 150, kiid-only 80, plus 15 `ALREADY_SEEN`. They are EXCLUDED from every
  sample of this study and are the calibration set of Q2b (section 6). Their labels are single-rater (section 5 adds an inter-rater check).
- Aggregates measured 2026-12-06 (no document read):
  - 1,030 in-universe `Global` funds sourced `kiid`, by the first Global signal: G1 benchmark name 438, G2 bare "de todo el mundo" 243, G3 other worldwide phrase 175, G4 a non-Global route 174;
  - for G1, the mandate fallback says Global 230, nothing 196, Emerging 12;
  - factsheet geography: one edition per fund (2,751); latest no older than 120 d on 968 of the kiid-Global funds and 351 of 393 `default`;
  - 2,080 editions print exactly 10 rows; total weight above 100.01 % on 129, exactly 100 % on 676, 75-99.99 % on 1,816, below 75 % on 130; a single row above 100 % on 39; 113 distinct labels, mostly countries (`Other` 520 funds, `Not available` 381, `European Union` 115, `Global` 9).

## 3. Q0: parser accuracy (Phase 0)

- Tool: `scripts/audit/p1/factsheet_parser_check.py`. Sample: 30 in-universe editions, drawn by the tool and committed BEFORE any PDF is opened; strata = rows printed (10 / fewer) x total weight (<75, 75-100, >100), md5 order.
- Protocol: open the PDF (`C:\data\fondos\ficha_db\<ISIN>.pdf`), read its Geographic Breakdown table, record EVERY printed row (rank, label as printed, weight) in
  `doc/audit/factsheet_parser_check/geography_read.csv`; `--stage score` compares with the parsed rows. A row agrees when label text (case and spacing ignored) and weight (±0.01 pp) are equal; a printed row not parsed, or a parsed row not printed, is a disagreement.
- A PDF on disk whose SHA-256 differs from the stored version is reported and not compared; at least 27 of the 30 must be comparable.
- **Gate:** row-level agreement at least 98 %. **Branch:** below 98 %, Q2b is FROZEN and deferred to a P1 parser ticket; the package continues with Q2a alone (2a never reads the factsheet).

## 4. Samples of Q2a / Q2b (drawn at the start of Phase 2, after this page)

| Set | Population | Size |
|---|---|---|
| dev | G1, G2, G3 (G4 is measured in dev only, never fixed here) | 15 per group (45), plus 15 of G4 for measurement |
| holdout A | G1-G3 kiid-Global | about 125, at least 20 per group |
| holdout B | `default` funds with a usable factsheet edition, not Monetario / Alternativo | about 80 |

- Each holdout is drawn with an ordered RESERVE of 100, sealed in the same commit (marker for the freeze: `GEO-KIID-GLOBAL-FROZEN`; the FND-0441 marker `GEO-PATTERNS-FROZEN` does not unlock this study).
- Before a holdout is opened, the tool runs the frozen code on its ISINs and prints ONLY `n_changed` (funds whose `Geography`, `Development_Status` or `Geography_Source` would change), never a per-fund outcome. It refuses to open while `n_changed < 55` and extends from the reserve, in order, until the floor is met.
- Exclusions: section 2 sets, the parser sample of Q0, and any fund displayed during this study before the seal.

## 5. Labels

- The approved FND-0441 rules (`GEO_GROUND_TRUTH_FND-0441.md`, "Labelling rules") apply: a currency is not a region; a benchmark or performance objective is not a mandate; developed plus emerging, OECD plus emerging, "domestic and foreign" count as global; "may invest in emerging markets" is not a mandate.
- **Document first, blind to the factsheet.** The factsheet columns are added afterwards; a disagreement is re-read once and resolved on the document. The factsheet never overrides a stated mandate in a label.
- "Not stated" forbids a region: a region assigned to a fund whose document states none is a wrong region.
- **Inter-rater:** before calibration the owner labels 20 sealed dev rows blind; Cohen's kappa against the assistant's labels at least 0.8, else calibration stops and the rules are revisited.
- **Disputes:** a contested label is ruled by the owner before the next set is opened; the ruling is logged on FND-0442.

## 6. The fixes (frozen at the `GEO-KIID-GLOBAL-FROZEN` commit)

- **2a:** with the switch ON, the benchmark entries of the Global list in `detect_geography_from_kiid` no longer return Global, and the function returns None instead of falling through to later groups; G2/G3 guards only where a dev row shows an error, each cited.
- **2b:** the factsheet tier on the generic framework (`shared/factsheet_evidence/`, its own ticket; FND-0442 DEPENDS_ON it):
  - order: structural (Monetario / Alternativo, and every source other than `default`, unchanged) -> retention (a stored `factsheet` value without a usable edition kept with `GEO_FACTSHEET_RETAINED`; past 12 months `GEO_FACTSHEET_RETAINED_STALE` + alert; never a revert to `default`) -> evidence -> fallthrough;
  - every share is on the TOTAL printed weight; no label at all, Global included, unless the mapped share is at least 0.70; an edition with a weight above 100 or a total outside tolerance is unusable;
  - `min_consecutive_editions = 2`, read statelessly from the last two valid editions in `silver.fund_factsheet_breakdown`; with one edition the tier is shadow evidence and writes nothing;
  - thresholds T_region and T_em per nature group (equity / mixed / bonds), calibrated on the section-2 labelled funds plus the new dev: the lowest threshold with ZERO false positives, raised to the highest regional share among non-regional funds + 3 pp; a group with fewer than 15 regional cases uses the larger of +3 pp and the Wilson upper bound, or keeps the tier off for that group;
  - a hysteresis band around each threshold, as the Credit_Quality tier.
- **Representation (both):** the internal ES tokens and the standard derivation (`_derive_geography_en`, `derive_development_status`, INTER-20 / INTER-10). "Emerging" is `Geography='Global'` + `Development_Status='Emerging'`; no new combination.

## 7. Gates (per switch; each holdout, and the G1 subset of A, separately)

1. Zero wrong named regions or Emerging.
2. Precision on the funds whose source changes: one-sided 95 % Wilson LOWER bound at least 90 % (the exact binomial bound is reported too). Right means: `default` = no stated mandate; `mandate` = the value is right; `factsheet` = agrees with the document, or the document states nothing and the value is `Global`.
3. Reported, not gating: precision of the values that stay `kiid`, before and after, per group; full-scale agreement of the final values with the factsheet (disagreements listed, never auto-corrected).

A failure keeps that switch OFF; the other can still ship.

## 8. Exit metric, time box, cost

- Exit metric: the share of in-universe `Global` values backed by evidence (source not `default`, not benchmark-only) at a precision whose Wilson lower bound is at least 90 %, with zero wrong regions. Baseline measured in Phase 0.
- Time box: 4 sessions for the package (framework included). Overrun: stop and report.
- Cost log in the decision record: documents read, sessions, defects found, per phase.

## 9. Going live (owner's order only)

- Read-only replay with the writer's COALESCE semantics; one CSV per switch combination (`out/audit/fnd0442_geo/diff_step2a_only.csv`, `diff_step2a_2b.csv`), each with the ISINs whose `Geography` or `Development_Status` changes and the count of remaining no-evidence `default` per nature.
- The live P1 pass covers exactly the approved combination's ISINs; the live diff must equal its CSV field by field.
- The changed ISINs get a P2 macro refit (the pending FND-0481 refit, or `run_pipeline --isin <list> --metrics macro --force`).
- `[CARGA MANUAL]`, one-off: the owner applies the `Geography_Source` CHECK DDL (`factsheet` value) and orders the live pass. Nothing recurs.
- P#10 (NULL for a no-evidence `default`) stays a separate owner decision: it cannot come through the COALESCE upsert.

## 10. Amendments after this commit

- 2026-12-06, before the Q0 sample was committed and before any PDF was read: section 2 figures corrected. The first version read a `width_bucket` boundary as "above 100" and wrote "total above 100 % on 629"; the exact counts are 129 above 100.01 % and 676 at exactly 100 %. The plan's "94 editions with a weight above 100" had the same error (it counted single-country rows of exactly 100 %): 39. No rule changes; the drawn Q0 sample is unaffected (its strata use the exact boundary).
- 2026-12-06, at the start of Phase 2, before any Phase 2 sample was drawn and before any document of it was read (no rule changes):
  - **Groups defined by the signal the extractor returns.** `classify_utils.geography_kiid_trace` (the KIID extractor, now traced: value, signal, route; identical
    output with the switch OFF, 0 diffs over 3,775 texts) gives each kiid-Global fund its group: G1 = a benchmark entry of the Global list
    (`GEO_KIID_BENCHMARK_SIGNALS`: jp morgan global government bond, global government bond index, world government bond, bloomberg global aggregate, msci world,
    msci acwi, ftse world), G2 = bare "de todo el mundo", G3 = any other phrase of the Global list, G4 = any other route (product-name fallback 101, an
    Emerging value 64, the multi-value US guard 17). Re-measured at the draw: G1 430, G2 231, G3 187, G4 182 (total 1,030 as in section 2; section 2's split
    438 / 243 / 175 / 174 came from a first-signal scan that did not follow the extractor's own order).
  - **Holdout B usability at draw time** (the tier's own usability is frozen later): latest geography edition no older than 120 days, no row above 100,
    total printed weight above 0 and at most 100.01, and Ireland + Luxembourg below half of the total (the domicile guard of the Phase 0 findings).
  - **Strata:** holdout A and its reserve by (group, nature group); holdout B and its reserve by nature group (equity / mixed / bonds); dev by group. Excluded,
    beyond section 4: every ISIN named in this page or in the decision record.
  - Tool: `scripts/audit/p1/geo_kiid_global.py` (sealed sets: holdout_a, reserve_a, holdout_b, reserve_b; marker `GEO-KIID-GLOBAL-FROZEN`).
- 2026-12-06, owner ruling (FND-0442 log 3617), after dev was labelled and before any holdout or reserve was opened. **The 2a rule changes:** on dev, 2a moved
  2 of 15 G1 funds to `default` although their document states a global mandate in generic words (5 of 7 changed sources right). Section 6's 2a now reads:
  - the benchmark entries are skipped as before (cae6110), and three generic worldwide phrases join the KIID Global list, **with the switch ON only** (OFF keeps
    the extractor identical): "in any country", "de cualquier país", "en todo el mundo" (`classify_utils.GEO_KIID_MANDATE_WORLDWIDE_SIGNALS`), after the existing
    Global entries and before the Emergentes group;
  - each counts only inside an **investment-mandate sentence**: the sentence that holds it (bounded by a `.` or `;` followed by a space or a line end, at most 400 characters each side) names what the fund invests in or holds (a verb of investing, or a holding noun: shares, equities, bonds, securities, assets and their Spanish forms), does
    not speak of investors or distribution (a sales restriction is not a mandate), and the 60 characters before the phrase hold no negation or manager-scope marker
    (`_geo_worldwide_guard`);
  - re-measured on dev before the freeze: G1 changed-source precision, G2 / G3 unchanged; the effect on funds outside G1-G3 (any route) is counted over the whole
    corpus and reported as aggregates only (no fund of a sealed set is displayed); it is judged on the holdouts with the gates of section 7, unchanged.
- 2026-12-07, owner rulings (FND-0442 logs 3625-3626), before calibration and before any holdout or reserve was opened. Measured first: every fund holds
  exactly ONE geography edition (2,751; all downloaded 2026-12-01, next refresh about 2026-12-31), so with `min_consecutive_editions = 2` the tier writes
  nothing before then.
  - **Q2b is judged on the SHADOW result** (section 7 unchanged otherwise): on holdout B, a fund "changes" when the tier's shadow result (what it writes once
    a second agreeing edition exists) differs from the stored pair; the opening floor (n_changed >= 55) counts those. A later write needs the next edition
    to reach the same result as today's, so every value the tier can write from today's editions is judged now.
  - **Groups with fewer than 15 regional (or emerging) cases** are calibrated, not switched off: threshold = the highest share among the false-positive
    candidates + max(3 pp, the one-sided 95 % Wilson upper bound of the observed false-positive rate, 0 of n candidates). Groups with at least 15 cases
    keep + 3 pp. A threshold above 100 % still means no threshold (tier off for that group).
  - Confirmed without change: the country map choices and the hysteresis band 0.05 (`GEO_FACTSHEET_BAND`); the inter-rater check stays (the owner labels).
- 2026-12-07, owner ruling (FND-0442 log 3634), before calibration and before any holdout or reserve was opened. **The second rater of section 5 is a
  blind fresh agent**, not the owner: a separate agent with a clean context labels the same 20 dev rows, given ONLY each row's ISIN and the investing
  sentences `--stage read` prints (no group, no label) and the labelling rules of section 5 / FND-0441 with the label vocabulary. It never sees
  `labels_dev.csv`, the decision record or any label. Its labels are stored unedited in `doc/audit/geo_kiid_global/interrater.csv` (replacing the
  unfilled `interrater_owner.csv`); `--stage kappa` and its gate (>= 0.8, else stop and revisit the rules) are unchanged. Caveat: same model family as
  the first rater, so errors may correlate; this is weaker evidence than a human second rater and is reported as such.
- 2026-12-07, inter-rater run 1 FAILED (kappa 0.519, n 20, gate 0.8; FND-0442 log 3636; `interrater.csv` kept on record) and calibration stopped;
  owner rulings (log 3637), before any re-run, calibration or holdout:
  - **Section 5 rule added:** a word of global scope that says WHERE the fund invests ("invierte a escala mundial", "empresas de todo el mundo", a
    globally / internationally diversified portfolio, world markets) is a global mandate; one attached to a sector, segment, theme or trend
    ("segmento de las infraestructuras globales", "gasto de consumo mundial") is not (as rule 2): `not_stated` unless another sentence states where.
  - **First-rater corrections** under that rule and rule 1, made in one commit before run 2 and listed in the decision record: LU2632499682,
    LU1277647431, LU0554840073 (sector / theme) and IE00B9CCRM71 (a currency quote) -> `not_stated`. Every other dev label re-checked against both rules.
  - **Run 2:** a NEW blind fresh agent labels 20 OTHER dev rows: the 40 dev rows not in run 1, in md5 order of the ISIN, the first 20. It gets the same
    text the first rater read (every investing sentence of `geo_ground_truth.investment_sentences`, no sentence or character cut; the objective
    excerpt when there is none) and the full rules: section 5, the rule above, and the passive-index ruling of log 3617 (a passive fund's replicated
    index universe is its mandate). Stored unedited in `doc/audit/geo_kiid_global/interrater_run2.csv`; `--stage kappa` judges it; gate 0.8 unchanged.
- 2026-12-07, inter-rater run 2 FAILED the gate by the prevalence paradox (observed 0.950, 19 of 20; kappa 0.000 because the md5 draw held 20 rows the
  first rater labelled global, chance agreement 0.95; FND-0442 log 3638; the one disagreement was a packet miss of the investing-sentence filter).
  Run 1 re-scored against the corrected labels (0.772) is post hoc and is not evidence. Owner ruling (log 3639), before any calibration or holdout:
  - **Run 3, stratified:** a new blind fresh agent labels 20 rows drawn from the WHOLE calibration label set (FND-0441 `labels_dev`, `labels_holdout`,
    `labels_kiidonly` and this study's `labels_dev`; an ISIN in several files keeps its first label in that order), 5 per category (global,
    not_stated, emerging, region), md5 order of the ISIN inside each category, none of the rows of runs 1-2; listed in md5 order overall.
  - It gets each document's objective section (`objective_excerpt`, 2,500 characters) plus every investing sentence, and the rules of run 2.
    Stored unedited in `doc/audit/geo_kiid_global/interrater_run3.csv`; `--stage kappa --run 3`; gate kappa >= 0.8 unchanged; Gwet's AC1 reported,
    not gating. A run-3 failure stops calibration and goes back to the owner.
- 2026-12-07, inter-rater run 3 PASSED (kappa 0.810, AC1 0.814; log 3640; disclosed: the agent's rule 5 also said "a single country inside a region
  counts as that region"). Owner rulings (log 3641), before calibration:
  - Disputes: LU2842969151 and IE0005300136 -> `global`; LU2132880910 -> `region` North America.
  - The first rater re-reads the 59 FND-0441 holdout `not_stated` labels quoted "no mandate sentence found" (objective section plus every investing
    sentence) under the settled rules.
  - Corrections live in `doc/audit/geo_kiid_global/label_corrections.csv` (isin, label, region, quote, basis), applied on top of the label files by
    `--stage kappa` and `--stage calibrate`; the FND-0441 files stay as that study measured them. Every change is listed in the decision record.
- 2026-12-07, after calibration (FND-0442 log 3642: no T_region in any nature group, so under section 6 the 2b tier is off in every group) and before
  the freeze and any holdout or reserve was opened. Owner ruling (log 3643): **Q2b is not viable.**
  - `GEO_FACTSHEET_TIER_ENABLED` stays OFF for good; no threshold is written to `shared.config`.
  - Holdout B and reserve B are never opened: they stay sealed and unread after the `GEO-KIID-GLOBAL-FROZEN` commit (the tool refuses them), so a
    later study can still use them as unseen data.
  - The freeze covers 2a alone. Sections 7 and 9 apply to 2a only: holdout A and its G1 subset are judged; the replay writes
    `diff_step2a_only.csv` only; the `Geography_Source` CHECK DDL (`factsheet` value) is no longer needed.
  - The Emerging-share signal (equity T_em 0.344) is not written. It remains an input to FND-0484's Geography M1, as an INFO divergence only.
- 2026-12-07, after the freeze (3b8eac5), before holdout A was opened: `--stage open --set holdout_a` printed n_changed 44 over holdout 125 + reserve
  100 (floor 55) and refused (log 3644; no per-fund outcome shown). Owner ruling (log 3645): **2a is judged at n 44.** For holdout A the section 4
  floor becomes every changed fund of the holdout plus its whole reserve: 44 at the frozen code, pinned in the tool, so a different count still
  refuses. No new draw. Section 7 is unchanged: gate 2 tolerates one wrong source at n 44 (Wilson lower bound 0.904); the G1 subset is still
  judged on its own.
