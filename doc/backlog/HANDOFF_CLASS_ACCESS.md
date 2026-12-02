# Handoff: share-class access package (FND-0475)

Start the next session from this file.
- Run the pre-flight first: `python scripts/gov/repo/preflight_check.py --mine <your files>`.
- **Develop on Opus** (owner condition). Check `/model`: `.claude/settings.local.json` pins `opusplan`, which develops on Sonnet.
- The decision record is `doc/analisis/P1/ANALISIS_CLASE_ACCESO_MINIMO.md`. Rewrite it in place; never add amendment trails.

## First action: the owner's decision on the parse speed-up
- **The problem:** a full refresh takes about 47 min, of which 6.4 min are downloads and 41 min are the pdfplumber parse (about 4.3 s per document). All 2,942 documents come due on the same day every 30 days, so every monthly harvest carries this step.
- **Measured fix (read-only, 300 documents, 0 field differences, 2.1 s per document, about 18 min for a full refresh):** in `p1_factsheet_sync.extract_text`, PyMuPDF (`fitz`, already used in P1) reads every page's plain text and is used only to choose the pages. pdfplumber then reads only:
  - page 0 (the header);
  - the first page matching `CLASSES REGISTERED IN SPAIN|CLASES REGISTRADAS EN ESPA`;
  - any later page that names an ISIN (`\b[A-Z]{2}[A-Z0-9]{9}\d\b`) other than the document's own (page 3 names only the own ISIN, in a footer).
  - No table page found means all pages are read.
  - Every factsheet sampled has 4 pages, with the header on page 0 and the table on page 2.
- **Not an option:** plain PyMuPDF text, alone or position-sorted. It breaks the parser: header minimums are lost, and class rows are lost in about 1,394 documents.
- **If the owner says yes:**
  1. Validate on all 2,942 copies against the stored rows (read-only, about 18 min with 6 processes). Compare `min_initial`, `min_ccy`, `min_source`, `hdr_min`, `row_min`, `entry_applied_pct`, `class_code`, `name_stem`, `parse_status` and `as_of`; 0 differences is required.
  2. Then implement it with a pure `pages_to_read(fast_texts, own_isin)` and tests, and commit.
  3. The validation script lived in a session scratchpad (`hybrid_check.py`); rebuild it from this description.
- **If the owner says no:** go straight to S4.

## State (2026-12-02, HEAD `c1c035c`, everything published by the watcher)
- **Ticket FND-0475** is open: REQ / MEDIUM, close condition `tests_pass` (id 237), session `FND_20261201_DEV_CLASS_ACCESS`. Side-finding log lines are on FND-0444 (name-key splits) and FND-0438 (R6 timing).
- **Commits:**

  | Commit | Content |
  |---|---|
  | `693f120` | parser |
  | `f78d673` | storage and canary |
  | `bd79962` | sync and harvest step 7 |
  | `53986e2` | one 30-day cadence, no P3 read |
  | `c2338e6` | KID terms |
  | `5c89eea` | English word order for restrictions |
  | `c1c035c` | handoff |

- **Live data (2026-12-01):** both migrations are applied. The first fill wrote 2,942 rows to `silver.fund_distributor_terms`.
  - Rows: 2,938 `ok` and 4 conflicts (FR0010830844, FR0011088657, FR0014002LE9, LU2098119287).
  - 671 rows are above the 10,000 cap.
  - The canary matches 12 of 12 on the stored rows.
- **KID terms in `fund_master`:**
  - 6 restrictions: FR0013439478 and FR001400I0X7 Professional Only; LU1650589762, LU1750111533, LU2471066774 and LU0573573127 Institutional Only.
  - 294 KID minimums.
  - The steady-state re-run downloads nothing and parses only the 12 canary documents.
- **Code map:**
  - `proyecto1/harvest/fmdb_parser.py`: pure parser.
  - `proyecto1/harvest/p1_factsheet_sync.py`: sync; modes `--dry-run` (default), `--sync [--limit N]`, `--retire-orphans`, `--reparse-local`; exit codes 0 / 1 / 2 / 3 (withheld by the canary) / 4.
  - `proyecto1/core/kid_access_terms.py`: pure KID terms.
  - `shared/class_access.py`: `load_latest_terms`, `terms_table_present`, `CANARY`, `canary_check`, `is_covered`.
  - Migrations: `scripts/mig/fondos/migrate_fund_distributor_terms.py` and `migrate_fund_master_kid_access_terms.py`. Both DDL blocks live once, as marked blocks, in `db/pg/20_silver.sql`.
  - Switches: `FACTSHEET_SYNC_ENABLED` ON, `FACTSHEET_REFRESH_DAYS = 30`, `CLASS_ACCESS_MIN_CAP = 10_000.0`.
  - `P1_harvestFunds.bat` step 7: always runs after the gate; a warning only; `--retire-orphans` is passed through.
- **Canary rule:** one mismatch warns. Two mismatches, or coverage below 98% on 50 or more documents, withhold the whole upsert. Coverage counts a document whose minimum statement was found, conflicts included.
- **KID merge rule:**
  - `Not_Stated` fills only a NULL and never erases a value.
  - No text changes nothing.
  - WRONG_DOC texts are never evaluated.
  - The minimum and its unit move as a pair.
  - The KID step runs in its own transaction, independent of the canary.
- **Minor finding:** pdfplumber misses the printed date on 3 documents (IE00BLP5S460, LU0397155978, LU1046545411), so they carry `as_of_source='download'`. Not fixed.
- **Evidence:** `out/audit/class_access/` (Phase A report and CSVs, git-ignored). The factsheet copies are in `C:\data\fondos\ficha_db\`; `--reparse-local` rebuilds the terms from them with no HTTP.
- **Nothing touches P3 selection** while `P3_CLASS_ACCESS_ENABLED` is OFF.

## Standing orders
- **Owner rulings:**
  - cap 10,000, nominal;
  - the DB minimum binds;
  - hard filter;
  - clean status alone never excludes;
  - `FACTSHEET_SYNC_ENABLED` ON;
  - one 30-day refresh for every document, with no P1 read of P2 or P3 (2026-12-01);
  - restrictions read in both word orders, 6 hits (2026-12-01);
  - the P3 filter stays OFF until the R6 verdict, after a full PIT ON-vs-OFF re-baseline.
- **Investor restriction is recorded and reported, never filtered on** (`CLASS_ACCESS_RESTRICTION_FILTER_ENABLED` OFF). LU2471066774 is a clean-class condition.
- **Do not touch** `proyecto1/core/pipeline.py`, `proyecto1/harvest/p1_kiid_sync.py` (import its helpers only) or `fund_characterizer.py`.
- **Controls:**
  - AST check after every Python edit; targeted tests; for PG changes, the related `*_pg` tests through `run_pg_tests.py`; policy scanners (`shared.delivery_receipt.POLICY_TESTS`) after the last edit.
  - Commit with explicit paths (`git commit -F <file> -- <paths>`), with `Refs: FND-0475` and `Co-Authored-By` in the last paragraph.
  - **One full receipt** at the package's last commit (`delivery_attest.py --scope full`, in the background, with a WSL keepalive), then `Closes: FND-0475`.
- **Test trap (sync PG tests):** `run()` commits and rolls back, and the test proxy maps both onto an inner savepoint. Any seed or DDL a test makes after the fixture needs `c.commit()` before `run()`, or the sync's rollback silently undoes it.
- **Bash heredocs halve backslashes:** write patch scripts with the Write tool.
- **Backlog writes:** `FONDOS_ACTOR=agent:claude-opus-5-5` on every one.
- **Never:**
  - read the R6 forward-shadow comparison fields;
  - print DSN passwords;
  - touch `SKILL.md` (another session's file).
- **The owner applies DDL.** The agent ships each migration with a dry-run default and registers it in `shared/owner_vault.OWNER_TOOLS`.

## Next slices
1. **S4, the predicate and its two uses** (`shared/class_access.py`). Read `ANALISIS_CLASE_ACCESO_MINIMO.md` "Rules adopted from the evidence" first.
   - `access_verdicts(conn, run_date)` returns the effective verdict after the sibling rule.
     - Order: restriction (switch OFF), then minimum vs cap, then the KID tie-break.
     - **Sibling rule:** an unknown is excluded only when the same sub-fund (same manager plus name stem) has an accessible class.
     - **Shares:** `SHR` is valued at today's stored NAV, as a flagged proxy.
     - **Stale:** a factsheet older than 120 days keeps its last verdict (flagged).
     - **FX:** nominal.
   - `best_accessible_sibling`.
   - The read-only access view in `monthly_report.py` (`1_Cartera`) and in the `p3_promote_scenario.py` printout.
   - The P3 filter behind `P3_CLASS_ACCESS_ENABLED` (OFF), at three places, live and PIT:
     - `fund_scorer.py`: the frame around line 418;
     - `fund_scorer.py`: `check_hard_filters`, around line 817;
     - `pit_inputs.load_attributes`, around line 74.
   - The `class_access_health` line, and `scripts/audit/p3/class_access_switch_diff.py`.
2. **S5, close:**
   - Docs:
     - `SCHEMA_REFERENCE.md` (the table and the 3 `fund_master` columns);
     - `MODELO_SEMANTICO.md` (the `Not_Stated` vs NULL semantics; the per-document row replacing itself while `empty_text` never replaces);
     - `NORMAS_IMPLEMENTACION.md` §4.12, the log codes of `p1_factsheet_sync.py`: `NORM-010`, `NORM-011`, `NORM-013`, `NORM-014` and `ERROR-004..007`;
     - the retention entry for `proyecto1/log/factsheet_sync_report_*.json`;
     - pointers in the root and `proyecto3/AGENTS.md`.
   - `sync_agents_md.py --write`, the full receipt, then `Closes: FND-0475`.

## Canary: what DB prints for the 12 hand-checked classes (parse fidelity, not truth)
| ISIN | Expected `min_initial` / `min_ccy` / `min_source` |
|---|---|
| LU0690374029 Fundsmith I | 5,000,000 EUR own_row |
| LU0690375182 Fundsmith T | 2,000 EUR own_row |
| IE00B8JDQ960 PIMCO Income I | 5,000,000 USD own_row |
| IE00B8N0MW85 PIMCO Income E | 1,000 USD own_row |
| LU0474963815 Pictet ST MM EUR J | 50,000,000 EUR own_row |
| LU1663960265 DWS TFC | 0 EUR own_row |
| FR0000989626 Groupama Trésorerie IC | 0 EUR own_row |
| LU0572586674 Alken AR Europe I | 0 EUR own_row |
| LU1761538575 MFS Prudent Capital W1 | 0 EUR own_row |
| LU1331971769 Eleva AR Europe A1 | 1 SHR own_row |
| LU2098119287 Tikehau SF | None, conflict |
| LU1811365029 iShares EM Gov Bond D2 | 5,000 USD own_row (a DB data error; the KID tie-break makes it unknown) |

Frozen in `shared/class_access.CANARY`. The sync parses these 12 documents on every run, so the canary is never `not_checked` in normal operation.
