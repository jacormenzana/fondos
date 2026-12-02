# Handoff: share-class access package (FND-0475)

Start the next session from this file.
- Run the pre-flight first: `python scripts/gov/repo/preflight_check.py --mine <your files>`.
- **Develop on Opus** (owner condition). Check `/model`: `.claude/settings.local.json` pins `opusplan`, which develops on Sonnet.
- The decision record is `doc/analisis/P1/ANALISIS_CLASE_ACCESO_MINIMO.md`. Rewrite it in place; never add amendment trails.
- The approved plan (2026-12-02, consolidated after two assessment rounds) is the session plan file `start-from-handoff-class-acces-stateful-stardust-*.md` under `~/.claude/plans/`; its S1b section is the spec for the next slice.

## First action: S1b part 2b, wire the document store into the sync
- **The owner's order (2026-12-02):** Slice A → S4 → S1b → S5 → the "factsheet fields" package. Slice A, S4 and S1b parts 1 and 2a are done.
- **Built and committed, not wired:**
  - the DDL: `bronze.fund_factsheet_text` (key `isin, distributor, pdf_sha256`; `as_of` nullable) and `control.factsheet_sources` (states `OK`, `FORCE_REFRESH`, `EMPTY_TEXT`, `NOT_FOUND`, `RETIRED`);
  - the owner migration `scripts/mig/fondos/migrate_factsheet_document_store.py` (dry run by default; **not applied yet**);
  - the pure decisions in `proyecto1/harvest/factsheet_text.py`: `plan_from_state`, `mass_download_refused`, `is_unreadable`, `pdf_sha256`, `extractor_version`.
- **To build in `proyecto1/harvest/p1_factsheet_sync.py`:**
  - **Graceful degradation:** while the two tables are absent, `--sync` and `--reparse-local` keep today's behaviour and log one `NORM` line. `--reparse-stored` exits `RC_USAGE` (2) with a message naming the migration.
  - **Automatic backfill (no manual step, D-0):** when the tables exist but the state table is empty, the run first does the `--reparse-local` path. It seeds the state from the disk copies (their SHA) and `doc_href` from the stored terms rows, and stores the text (about 18 min, no HTTP).
  - **Download:**
    - compute the SHA; the same SHA moves `last_checked_at` and `last_downloaded_at` only;
    - a new SHA is extracted (PyMuPDF on every page plus pdfplumber on the chosen pages; `extract_text` must also return both layers) and becomes a new text row;
    - every PDF stays in `C:\data\fondos\ficha_db\`.
  - **Write order:**
    - text and state are written in their own transaction, never withheld;
    - the terms upsert stays behind the canary;
    - a withheld run is re-parsed from the database next time (the `reparse` list).
  - **Transitions:**
    - a failed download → `NOT_FOUND`, `fail_count` + 1; 3 or more failures warn in the report and in `class_access_health`;
    - `is_unreadable` → `EMPTY_TEXT`, and the stored terms row is kept;
    - `--retire-orphans` → `RETIRED`;
    - an ISIN back in the targets → downloaded (`download_new`);
    - a success → `OK`.
  - **Download guard:** `mass_download_refused` → RC 4 unless `--allow-mass-download` (log the count).
  - **Canary:**
    - every run parses the 12 canary texts from bronze;
    - every run compares the 12 stored silver rows with `CANARY`, even when nothing is written;
    - a change of `extractor_version` re-extracts the canary PDFs, but only those whose disk SHA equals the stored SHA, and compares them with the stored text (a difference warns).
  - **New mode `--reparse-stored`:** parses the latest stored text of every target. No PDF read; target under 1 min.
  - **Log codes:** the next free `NORM`/`ERROR` numbers in `NORMAS_IMPLEMENTACION.md` §4.12. The sync uses `NORM-010/011/013/014` and `ERROR-004..007` today.
- **Tests:**
  - pure tests exist;
  - **PG tests** (`proyecto1/tests/test_factsheet_sync_pg.py`, through `run_pg_tests.py --suite-files`; seed, then `c.commit()` before `run()`): store, then `--reparse-stored`; a withheld canary keeps the text, writes no terms, and the next run re-parses from the database; `RETIRED` → back → downloaded; `--reparse-stored` with the tables absent → RC 2; the download guard with and without the flag.
  - **The sync's PG tests stub `extract_text(path, isin)`.** Update that stub if the signature changes (it broke once, fixed in `22ef42e`).
- **Then, live:**
  1. **[OWNER]** `python scripts/mig/fondos/migrate_factsheet_document_store.py --apply`.
  2. **[AGENT]** The first sync run does the backfill. Acceptance:
     - 2,942 `OK` state rows and 2,942 text rows;
     - terms unchanged against the baseline (regenerate the baseline CSV first: the stored names changed on 12-02);
     - canary 12 of 12;
     - `--reparse-stored` under 1 min with identical terms;
     - a dry-run plan with `download_new` = 0;
     - measure the text table's size and add it to `artifact_retention.py`'s report.

## State (2026-12-02 22:20, HEAD `73e2288`)
- **Ticket FND-0475:** IN_PROGRESS (REQ / MEDIUM, close condition `tests_pass` id 237).
  - The collision pair with FND-0239 was decided NONE (adjudication 81): only a shared test file.
- **Commits this session:**

  | Commit | Content |
  |---|---|
  | `3caee31` | Slice A: pdfplumber reads only the chosen pages (`factsheet_text.pages_to_read`); 0 differences on 2,942; full refresh 47 → 18 min |
  | `22ef42e` | the sync PG tests' stub of `extract_text` |
  | `0b4a1a5` | S4: the predicate, the report column, the promotion printout, the `class_access_health` line, the P3 filter (OFF) live and PIT, and `class_access_switch_diff.py` (7 of 7 PASS) |
  | `a6ffd61` | parser: a class name wrapped over three lines keeps its tail and class code (449 classes gain their code; 0 access-field differences) |
  | `77a8991` | S1b part 1: the DDL and the owner migration |
  | `73e2288` | S1b part 2a: the pure decisions |

- **Live (2026-12-02):** `--reparse-local` with the fixed parser.
  - 2,942 rows written; canary ok, coverage 2,942 of 2,942.
  - 0 access-field differences against the frozen baseline `out/audit/class_access/baseline_20261202.csv`; 2,784 classes coded.
  - **PRODUCTION:** 10 of 30 classes cannot be bought at DB; 7 of them have an accessible class of the same sub-fund (as Phase A).
  - **Active universe:** 2,261 accessible, 674 inaccessible, 8 unknown.
- **Sub-fund identity (revised 2026-12-02, in the decision record):**
  - the class-table name stem of a row that carries a quoted class code; the manager is not part of the key;
  - P1's `management_company` splits the same sub-fund in 42 of 533 coded groups, and `fund_family_id` bridges none of them;
  - an uncoded stem never links.
- **Not done in S4:** the report column was tested by its unit tests and the contract tests, not by generating a live report. The next `P3_generateReport.bat` shows it.

## Standing orders
- **Owner rulings:**
  - cap 10,000, nominal;
  - the DB minimum binds;
  - hard filter;
  - clean status alone never excludes;
  - `FACTSHEET_SYNC_ENABLED` ON;
  - one 30-day refresh for every document, no P1 read of P2 or P3;
  - restrictions read in both word orders, recorded and never filtered on (`CLASS_ACCESS_RESTRICTION_FILTER_ENABLED` OFF);
  - **`P3_CLASS_ACCESS_ENABLED` OFF until the R6 verdict, after a full PIT ON-vs-OFF re-baseline.**
  - The factsheet fields that the KIID or P2 already give are audit only; the breakdowns and AUM are stored; no `fund_master` write.
- **Never:**
  - grant `superset_ro` on bronze or control;
  - read the R6 forward-shadow comparison fields;
  - print DSN passwords;
  - touch `SKILL.md`, `pipeline.py`, `p1_kiid_sync.py` (import its helpers only) or `fund_characterizer.py`.
- **Controls:**
  - AST check after every edit;
  - the targeted tests **and the related `*_pg` tests before every commit** (`run_pg_tests.py --suite-files plan.json`; pytest arguments cannot be combined with `--suite-files`);
  - the policy scanners after the last edit;
  - `sync_agents_md.py --write` when a switch is added;
  - commits with explicit paths, `Refs: FND-0475` and `Co-Authored-By` in the last paragraph;
  - `FONDOS_ACTOR=agent:claude-opus-5-5` on backlog writes;
  - one full receipt at the package's last commit, then `Closes: FND-0475`.

## Next slices
1. **S1b part 2b** (above), then the owner's DDL and the backfill acceptance.
2. **S5, close:**
   - **Docs:**
     - `SCHEMA_REFERENCE.md`: `fund_distributor_terms`, the 3 `fund_master` columns, the two store tables;
     - `MODELO_SEMANTICO.md`: `Not_Stated` vs NULL; the per-document row; `empty_text` never replaces;
     - `NORMAS_IMPLEMENTACION.md` §4.12: every log code;
     - the retention entries (`factsheet_sync_report_*.json`, the text table);
     - `proyecto1/AGENTS.md`: the factsheet state machine next to `KIID_Status`;
     - pointers in the root `AGENTS.md` and `proyecto3/AGENTS.md`: the access filter (OFF) next to WRONG_DOC.
   - Then `sync_agents_md.py --write`, **one full receipt** (`delivery_attest.py --scope full`, in the background, with a WSL keepalive), and `Closes: FND-0475`.
3. **The factsheet-fields package:**
   - run `backlog_links.py --new` first, then open one REQ ticket;
   - Phase A, read-only, on the stored text;
   - the scope is in the plan file and in the decision record's "Next package".

## Canary: what DB prints for the 12 hand-checked classes (parse fidelity, not truth)
Frozen in `shared/class_access.CANARY`; confirmed again on 2026-12-02 against the stored rows (12 of 12).
