# Handoff: share-class access package (FND-0475)

Start the next session from this file.
- Run the pre-flight first: `python scripts/gov/repo/preflight_check.py --mine <your files>`.
- **Develop on Opus** (owner condition). Check `/model`: `.claude/settings.local.json` pins `opusplan`, which develops on Sonnet.
- The decision record is `doc/analisis/P1/ANALISIS_CLASE_ACCESO_MINIMO.md`. Rewrite it in place; never add amendment trails.
- The approved plan (2026-12-02, consolidated after two assessment rounds) is the session plan file `start-from-handoff-class-acces-stateful-stardust-*.md` under `~/.claude/plans/`; its S1b section is the spec for the next slice.

## First action: the live backfill of the document store (S1b acceptance)
- **The owner's order (2026-12-02):** Slice A → S4 → S1b → S5 → the "factsheet fields" package. Slice A, S4 and S1b parts 1, 2a and 2b are done.
- **The store migration is applied** (checked 2026-12-02 with the app role: both tables exist, the grants are right, `superset_ro` has none, 0 rows).
  The agent cannot run the migration's own dry run: `FONDOS_PG_DSN_OWNER` is in the owner vault, not in `.env`.
- **S1b part 2b, wired in `proyecto1/harvest/p1_factsheet_sync.py`:**
  - the refresh comes from `control.factsheet_sources` (`factsheet_text.plan_from_state`). While the store is absent, the old rule runs with `NORM-015`;
  - the first `--sync` or `--reparse-local` with an empty state and disk copies runs the **backfill** first: it extracts every copy, stores the text, seeds the state, then parses;
  - a download with the SHA of the latest stored text only moves the state dates (`NORM-016`). A new SHA is extracted and stored as a new text row;
  - text and state are written in their own transaction; the terms upsert stays behind the canary, and a withheld run is re-parsed from the database;
  - a failed download → `NOT_FOUND` with `fail_count` + 1. From 3 failures: `NORM-017`, the report's `repeated_failures`, and the `class_access_health` line (`class_access.factsheet_failing`);
  - `--retire-orphans` → `RETIRED`. A returning ISIN is downloaded as new;
  - **download guard:** more than 10% of the targets not due by age → `ERROR-009`, RC 4, unless `--allow-mass-download` (`NORM-019`). It does not apply to a first fill with an empty state and no copies;
  - **canary:** the canary texts are parsed on every run; the 12 stored terms rows are compared on every run, dry run included (`NORM-013`). An `extractor_version` change re-checks the canary copies whose disk SHA is the stored one (`NORM-018`);
  - `--reparse-stored`: parses the stored texts, no PDF read. With the store absent: `ERROR-008`, RC 2;
  - `extract_text(path, isin)` now returns both layers (`factsheet_text.stored_form`, NUL removed); the sync PG tests' stub returns that form.
- **Live dry run (2026-12-02, read-only):** 2,942 targets, 2,942 on disk, 0 states, so the first `--sync` will backfill 2,942 documents. Stored canary rows: 12 of 12.
- **Next, live:**
  1. **[AGENT, owner's go]** Regenerate the baseline CSV (the stored names changed on 12-02), then `python proyecto1/harvest/p1_factsheet_sync.py --reparse-local`.
     This is the backfill: about 18 min, no HTTP, only the store and the terms are written. Acceptance:
     - 2,942 `OK` state rows and 2,942 text rows;
     - terms unchanged against the new baseline;
     - canary 12 of 12.
  2. `--reparse-stored`: under 1 min, with identical terms.
  3. The dry run plans `download_new` = 0.
  4. Measure the text table's size and add it to `artifact_retention.py`'s report.
  5. Then S5.
- **Log codes for S5's `NORMAS_IMPLEMENTACION.md` §4.12:**
  - `NORM-015` store absent;
  - `NORM-016` same SHA;
  - `NORM-017` state written / 3+ failures;
  - `NORM-018` extractor drift;
  - `NORM-019` mass download authorised;
  - `ERROR-008` `--reparse-stored` without the store;
  - `ERROR-009` download guard.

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
