# Share-class access: minimum investment, investor restriction, class designation (FND-0475)

One page, rewritten in place (working method, root `AGENTS.md`). Ticket: `FND-0475`. Evidence: `out/audit/class_access/` (Phase A report and its CSV/JSON files, git-ignored).

## Problem
P1 recorded no minimum investment, no investor restriction and no share-class designation. So P3 can select a class the owner cannot buy at Deutsche Bank Spain (REQ-22, "cheapest **accessible** class"). On 2026-11-30, 10 of the 30 PRODUCTION classes had a DB minimum above 10,000.

## Owner rulings
- Cap 10,000, nominal in the minimum's own currency.
- The DB minimum binds: no omnibus waiver is assumed.
- P3 applies it as a hard filter.
- Clean status alone never excludes, because DB sometimes offers the clean class directly.
- The filter ships OFF. Switch-on is an owner order timed against R6 (`PREREG_P3_7`): after its verdict, or with a declared non-counted month.

## Source: DB's monthly factsheet (catalogue `codSus = FMDB`)
- Every active ISIN has an FMDB entry in `catalogo.xml` (EN and ES copies; Allfunds template). The header gives INITIAL / SUBSEQUENT with a currency or `SHRS`, the subscription fee DB applies, and a "classes registered in Spain" table of name, ISIN, currency, type, minimums and six fee columns.
- DB's DIPC (`AIMA`) repeats the same Allfunds data and the CNMV memorandum (`MECO`) has no class data, so neither is an independent source.
- The manager factsheet (`FGES`) and the prospectus (`LIIC` "Folleto Completo") are validation sources only.

## Phase A result (2026-11-30, read-only): GO
| Criterion | Result |
|---|---|
| Parse coverage ≥ 98% | 2,942 of 2,943 active ISINs (99.97%) |
| ≥ 90% verdict agreement with independent documents | 12 hard classes by document: 11 agree under the KID tie-break rule; iShares D2 (LU1811365029) is a DB data error (prospectus Class D = USD 100,000, DB 5,000). KID cross-check 291/293; manager factsheets 439/440 same-class comparisons |
| Zero false sub-fund links (30-factsheet sample) | 0. The class-table **name stem** (the text before the quoted class code) beats the official-name key, which splits 34 name couples (logged on FND-0444) |
| Every disagreement explained | Yes: header vs row (44, 10 verdict-changing), KID vs DB (2), manager factsheet vs DB (16) |

## Rules adopted from the evidence
- **Values:** a hyphen or blank is unknown, and only a printed zero is 0. 938 classes print 0, mostly retail codes, and every source checked agrees.
- **Duplicate own rows (found 2026-12-01, the root cause of most Phase A "header vs row" disagreements):** DB's class table lists the same ISIN more than once in 59 factsheets. The rows are either dealing-currency variants (HSBC Indian Equity AC: USD/EUR 5,000, SGD/PLN/GBP 50,000) or a second registration ("… ACC FR"). Phase A's parser kept the first row.
  - The rule now looks first at rows in the currency DB's header states.
  - Rows that agree are one row. A `-` duplicate is ignored. For share counts, the highest is kept.
  - Rows that would give **different verdicts** are a `conflict` (unknown). The header was right in 2 of the 3 such cases (Tikehau SF €100, Amundi I 200,000) and wrong in 1 (Ostrum N: header 0, manager 500,000), so it does not settle them.
  - Replay over the 2,942 cached texts: header vs row disagreements fall from 44 to 2; 4 conflicts remain (Tikehau SF, Amundi I FR0010830844, Ostrum N FR0014002LE9, one share-count case); no other verdict changes.
- **Own row vs header:** a verdict-changing disagreement is a `conflict`, which makes the minimum unknown.
- **KID tie-break:** an explicit KID minimum that gives a different verdict makes DB's minimum unknown. Universe-wide this catches exactly the 2 real DB errors found, Tikehau SF row and iShares D2.
- **Unknown:** excluded only when the same sub-fund has an accessible class in today's universe. Otherwise eligible and flagged.
- **Sub-fund identity (revised 2026-12-02, measured on the 2,942 active classes):** the class-table name stem, **only when the row carries a quoted class code**. The manager is no longer part of the key.
  - P1's `management_company` names the same sub-fund with different legal entities in 42 of 533 coded groups (JPM EUR Standard Money Market VNAV: "JPMORGAN FUNDS" / "JPMORGAN LIQUIDITY FUNDS"), so manager plus stem missed a real sibling of a PRODUCTION class. P1's `fund_family_id` bridges none of those splits.
  - A stem without a code can be a wrapped fragment: "MORGAN STANLEY INVESTMENT FUNDS GLOBAL" grouped Global Brands, Opportunity, Insight and Quality. Such a stem never links, which is the conservative direction.
  - The root cause is in the parser: long names print over three lines (head, the ISIN line, a tail with the quoted code), and the tail was dropped. The parser now joins the tail. The 30-factsheet Phase A sample had not shown it. Replay over the 2,942 texts: 0 access-field differences; 449 classes gain their class code (2,784 coded in all); the Morgan Stanley sub-funds separate; the 14 new manager-split groups are again one sub-fund each.
- **Expiry:** a factsheet older than 120 days keeps its last verdict (flagged stale), so expiry never re-admits an excluded class.
- **FX:** nominal. The trailing-3-month rule differs on 2 classes only.
- **Shares (`SHR`):** 234 classes, 209 of them at 1 share. DB's factsheet prints no price per share, so the value uses today's stored NAV as a flagged proxy; no NAV means unknown.
- **Investor restriction:** recorded and reported, **not** filtered on. Of the 5 explicit KID hits found in Phase A (6 since the English-order ruling of 2026-12-01), LU2471066774 is a clean-class condition ("institutional and retail advised by intermediaries"), and the other 4 are already excluded by their minimum or not eligible.
- **Applied entry fee:** report only, 2 cases.

## Impact (filter ON, 2026-11-30)
- **Eligible pool:** 238 of 939 funds inaccessible. 81 families are lost with no accessible substitute.
- **PRODUCTION:** 10 of 30 inaccessible.
  - 7 have an accessible sibling; 3 of those are eligible today: Fundsmith T, DWS TFC, JPM VNAV D.
  - The filter also removes the DWS FC + TFC double holding. The DWS prospectus independently reserves "F" classes for professional investors in Spain.
- **Return cost:** not measured. It needs the full PIT ON vs OFF run, which is the owner's re-baseline before switch-on. The PIT run applies today's terms at every past date and reports its unknown share (classes retired in the past have no factsheet).

## Build (Phase B, owner-approved 2026-12-01; order revised 2026-12-02: S1–S3, Slice A, S4, S1b, S5)
- **S1:** factsheet sync in the harvest. Active copies in `C:\data\fondos\ficha_db\`, retired ones in `C:\data\fondos\ficha_db_retired\YYYYMMDD\`; `FACTSHEET_SYNC_ENABLED`; refresh decided from the stored row, never from the file date.
- **S2:** pure parser, `silver.fund_distributor_terms`, and a semantic canary on the 12 checked classes. One mismatch warns; two, or coverage below 98%, withhold the run's upsert.
  - The table keeps one row per document date. Its DDL is a single block in `db/pg/20_silver.sql`.
  - Coverage is the share of attempted documents whose minimum statement the parser found; a conflict counts as found. It is gated from 50 documents up, so a small refresh is judged by the canary alone.
  - The canary values were confirmed against the parser on 2026-12-01: 12 of 12 match, and coverage is 2,942 of 2,942.
- **S3:** KID terms (`investor_restriction`, `kid_min_initial`, `kid_min_ccy`) written in the factsheet step, not in `pipeline.py`. `Not_Stated` means evaluated and none found; NULL means never evaluated; an informative value is never erased by `Not_Stated`.
  - Built 2026-12-01 with the Phase A rules verbatim: the replay reproduces the 5 restrictions and 294 of 294 KID minimums.
  - Owner ruling 2026-12-01: the English word order ("institutional investors") is read too. That adds exactly LU0573573127, so there are 6 restriction hits, still report-only.
- **Slice A, page selection (2026-12-02):** a full refresh spent 41 of its 47 min in pdfplumber (about 4.3 s per document). PyMuPDF now reads every page's plain text (0.09 s) only to choose the pages, and pdfplumber reads only those: page 0, the class-table page, and any later page naming another ISIN (`proyecto1/harvest/factsheet_text.py`).
  - PyMuPDF's plain text alone is not an option: header minimums are lost, and class rows are lost in about 1,394 documents.
  - Gate (2026-12-02, read-only, against a frozen baseline of the 2,942 stored rows): **0 differences** on every access field. All 2,942 documents read pages 0 and 2 only; 2.1 s per document, so a full refresh drops from about 47 to about 18 min.
- **S4:** `shared/class_access.py`, one predicate (the effective verdict after the sibling rule) and one sibling search.
  - Used read-only now: the report's access view and the promotion printout.
  - Used as the P3 filter behind `P3_CLASS_ACCESS_ENABLED` (OFF), live and PIT.
- **S1b, the factsheet document store (after S4, the owner's approach of 2026-12-02: factsheets managed like KIIDs):**
  - `bronze.fund_factsheet_text`: append-only, one row per PDF version, key `(isin, distributor, pdf_sha256)`. It keeps PyMuPDF's text of every page and pdfplumber's text of the chosen pages, with the library versions. `as_of` may be NULL.
  - `control.factsheet_sources`: one state row per document (`OK`, `FORCE_REFRESH`, `EMPTY_TEXT`, `NOT_FOUND`, `RETIRED`), the pattern of `KIID_Status` and `control.nav_sources`. The refresh is decided from it; the file date no longer counts.
  - What only the store gives: the state machine, the exact text behind each terms row, and no re-extraction of an unchanged PDF (same SHA). The speed gain comes from Slice A, not from the store.
  - Guards: downloads not due by age above 10% of targets are refused (`--allow-mass-download` overrides); a change of library versions re-checks the 12 canary texts (only where the disk copy is the stored version); `EMPTY_TEXT` judges page 0 and the class-table page, not the glossary page.
  - Every PDF stays on disk (`ficha_db\`); the code degrades to Slice A behaviour until the owner applies the DDL.
  - Grants: `fondos_app` and `fondos_ro`; not `superset_ro`, which stays off bronze and control by design.
  - **Live 2026-12-03 (accepted):** the owner applied the DDL; the first `--reparse-local` backfilled the store from the disk copies in 995 s with no HTTP: 2,942 `OK` states and 2,942 text rows (2,942 distinct SHAs). The terms were **identical** to a frozen baseline taken just before (0 differences on every column but `last_seen_at`), and the canary was 12 of 12 with coverage 2,942 of 2,942.
    `--reparse-stored` parsed the 2,942 stored texts in 2.7 s with identical terms. The next dry run planned 0 downloads (`download_due` = `download_new` = 0, 12 canary checks). The text table is 35 MB; it is kept until 1 GB (`artifact_retention.py` reports it).
- **S5:** the rules in the reference docs: `SCHEMA_REFERENCE.md` (TABLA 7 and the 3 KID columns), `MODELO_SEMANTICO.md` §9, `NORMAS_IMPLEMENTACION.md` §4.10 (retention) and §4.12 (log codes), `proyecto1/AGENTS.md` (the factsheet state machine), `proyecto3/AGENTS.md` and the root `AGENTS.md` (the filter, OFF).

## Next package: the other factsheet fields (owner ruling 2026-12-02)
- The factsheet also prints the share type, inception, currency, holding horizon, risk level, complexity, AUM, management and OGC fees, 3-year statistics (volatility, Sharpe, drawdown, correlation, beta, alpha, TE, IR), the top 10 holdings, and five breakdowns (asset, geography, sector, credit quality, currency). Coverage on 2026-12-02: header and statistics 100%, breakdowns 91–94%, top 10 90%.
- Fields the KIID or P2 already provide are **audit only**: a disagreement is a DQ flag, never an overwrite. The breakdowns and AUM are stored as new data. Any use in classification needs an old-vs-new measurement first.
- Phase A (read-only, on the stored text) measures coverage and agreement per field before anything is built.

## Out of scope
- An entry-fee rule.
- Clean-class labelling.
- A fee tie-break inside a family.
- Prospectus or manager-factsheet parsing in production.
- Repairing the official-name key (FND-0444).
