# Handoff: share-class access package (FND-0475)

Start the next session from this file. Run the pre-flight first (`python scripts/gov/repo/preflight_check.py --mine <your files>`). **Develop on Opus** (owner condition): check `/model`; `.claude/settings.local.json` pins `opusplan`, which develops on Sonnet.

## State (2026-12-01, after S2 part 2 `f78d673` and S1)
- **Ticket FND-0475** is open: REQ / MEDIUM, close condition `tests_pass` (id 237), session `FND_20261201_DEV_CLASS_ACCESS`. Side-finding log lines are on FND-0444 (name-key splits) and FND-0438 (R6 timing).
- **Plan:** owner-approved revision 3 with amendments M-1..M-4 and S-1..S-3. It lives in the session plan file. Its decision record is `doc/analisis/P1/ANALISIS_CLASE_ACCESO_MINIMO.md`; keep it rewritten in place.
- **Done:**
  - S0 records: ticket, analysis doc, catalogue document-types block in `proyecto1/AGENTS.md`;
  - S2 part 1: `proyecto1/harvest/fmdb_parser.py` (pure) and `proyecto1/tests/test_fmdb_parser.py` (11 tests pass). Policy scanners: 210 pass.
  - S2 part 2 (2026-12-01): `silver.fund_distributor_terms` is one marked block (`-- BEGIN/END fund_distributor_terms`) in `db/pg/20_silver.sql`. There is no copy in `db/migrations/`: the hermetic runner builds from `db/pg/`, and `scripts/mig/fondos/migrate_fund_distributor_terms.py` runs that same block (P#11). The migration is registered in `shared/owner_vault.OWNER_TOOLS`. The table adds `doc_lang` (EN/ES, needed to re-parse a disk copy). `shared/class_access.py` holds `load_latest_terms`, `terms_table_present` and the canary (`canary_check`). Tests: `tests/test_class_access.py` and `tests/test_class_access_pg.py`.
  - **Canary frozen:** all 12 values below were confirmed with the committed parser on the Phase A texts.
    - Coverage counts a document as covered when the parser found its minimum statement (`min_source` set, conflicts included): 2,942 of 2,942.
    - It is gated only from 50 documents up. A run of the 12 canary documents alone (Tikehau is `min_unknown` by design) would otherwise always withhold.
  - S1 (2026-12-01): `proyecto1/harvest/p1_factsheet_sync.py` and step 7 of `P1_harvestFunds.bat` (warning only, after the gate, `--retire-orphans` passed through).
    - Switch and constants: `FACTSHEET_SYNC_ENABLED`, `FACTSHEET_REFRESH_DAYS_PRIORITY` / `FACTSHEET_REFRESH_DAYS`, `CLASS_ACCESS_MIN_CAP` in `shared/config.py` (registry regenerated).
    - Tests: `proyecto1/tests/test_factsheet_sync.py`, `test_factsheet_sync_pg.py`, the launcher e2e.
    - Live dry run: 2,942 targets, 941 in the priority pool, all to download.
    - One live GET confirmed that FMDB is served as `application/pdf`, so the KIID download helpers apply.
  - **S1 decisions for the S5 docs:**
    - (a) The priority pool reads P3's latest `gold.fund_scores` from P1. The read is fail-soft and only orders the refresh, so it is a third bounded backward read. Document it beside the two in root `AGENTS.md`, or drop it for one 30-day cadence if the owner prefers; the difference is about 3 min of downloads a month.
    - (b) An unreadable document (`empty_text`) never replaces a stored row (P#1). A re-parse of the same document date replaces the row, because the row is a per-document parse, like `SRRI_Visual`. Record this in `PRINCIPIOS_DISENO.md` P#1 or `MODELO_SEMANTICO.md`.
    - (c) Log codes `NORM-010..013` and `ERROR-004..007` (`p1_factsheet_sync.py`) need a §4.12 table in `NORMAS_IMPLEMENTACION.md`.
    - (d) The report goes to `proyecto1/log/factsheet_sync_report_*.json`; check its retention entry.
  - **Owner action pending (blocks the first live sync):** `python scripts\mig\fondos\migrate_fund_distributor_terms.py` (dry run), then `--apply`, at a real console. Until then step 7 of the harvest warns with RC 2 and writes nothing.
  - **First live fill after the migration:** `python proyecto1\harvest\p1_factsheet_sync.py --sync`, about 6 min of downloads plus the parse. It is an agent-runnable harvest run (standing OK) or the next `P1_harvestFunds.bat`.
- **Parser root cause found and fixed:** duplicate own rows in DB's class table (59 factsheets: dealing-currency variants or "... ACC FR" registrations).
  - Rows in the header's currency are read first.
  - Rows that would give different verdicts are a `conflict`.
  - Replay over 2,942 texts: header vs row disagreements fall from 44 to 2, with 4 conflicts left: Tikehau SF LU2098119287, Amundi I FR0010830844, Ostrum N FR0014002LE9, and FR0011088657 (share-count case).
- **Evidence:** `out/audit/class_access/` (Phase A report and CSVs, git-ignored). The Phase A scratch scripts and the text cache were in a session scratchpad and may be gone. After S1, `--reparse-local` rebuilds from `C:\data\fondos\ficha_db\`.
- **December DRAFT:** `cartera_shock_energetico_202612_b20261201200453`, built at 20:05 and verified. Nothing in this package touches P3 selection while `P3_CLASS_ACCESS_ENABLED` is OFF.

## Standing orders
- **Owner rulings:**
  - cap 10,000 nominal;
  - the DB minimum binds;
  - hard filter;
  - clean status alone never excludes;
  - `FACTSHEET_SYNC_ENABLED` ON (automatic refresh in the default harvest);
  - the P3 filter stays OFF until the R6 verdict, after a full PIT ON-vs-OFF re-baseline.
- **Investor restriction is recorded and reported, never filtered on** (`CLASS_ACCESS_RESTRICTION_FILTER_ENABLED` OFF). 1 of the 5 KID hits (LU2471066774) is a clean-class condition.
- **Do not touch** `proyecto1/core/pipeline.py`, `proyecto1/harvest/p1_kiid_sync.py` (import its helpers only) or `fund_characterizer.py`.
- **Controls:**
  - AST check after every Python edit, targeted tests, policy scanners after the last edit (`shared.delivery_receipt.POLICY_TESTS`);
  - commit with explicit paths (`git commit -F <file> -- <paths>`), `Refs: FND-0475` in the last paragraph with `Co-Authored-By`;
  - **one full receipt** at the package's last commit (`delivery_attest.py --scope full`, in the background, with a WSL keepalive), then `Closes: FND-0475`.
- **Backlog writes:** `FONDOS_ACTOR=agent:claude-opus-5-5` on every one.
- **Never** read the R6 forward-shadow comparison fields. Never print DSN passwords. Never touch `SKILL.md` (another session's file).
- **The owner applies DDL:** the two `scripts/mig/fondos/migrate_*.py --apply` runs. The agent ships them with a dry-run default.

## Next slices (in order)
1. ~~S2 part 2, storage~~: done (see State).
2. ~~S1, download~~: done (see State).
3. **S3, KID terms** (`proyecto1/core/kid_access_terms.py`, pure).
   - Write the three `fund_master` columns from the stored KID text of all active ISINs, in the factsheet step.
   - Upsert `COALESCE(NULLIF(new,'Not_Stated'), old, new)`; empty text stays NULL.
   - OLD-vs-NEW replay must reproduce Phase A's 5 restriction hits (labelled) and its 293 KID minimums.
4. **S4, predicate and its two uses** (`shared/class_access.py`).
   - `access_verdicts(conn, run_date)` returns the effective verdict after the sibling rule. Order: restriction (switch OFF), minimum vs cap, KID tie-break. Stale keeps its verdict.
   - `best_accessible_sibling`.
   - The read-only access view in `monthly_report.py` (`1_Cartera`) and in the `p3_promote_scenario.py` printout.
   - The P3 filter behind `P3_CLASS_ACCESS_ENABLED`, at `fund_scorer.py` (frame around line 418, `check_hard_filters` around line 817) and `pit_inputs.load_attributes` (around line 74).
   - The `class_access_health` line; `scripts/audit/p3/class_access_switch_diff.py`.
5. **S5, close:** docs (`SCHEMA_REFERENCE.md`, `MODELO_SEMANTICO.md`, root and `proyecto3/AGENTS.md` pointers), the switch registry (`sync_agents_md.py --write`), the full receipt, then `Closes:`.

## Canary: what DB prints for the 12 documentarily checked classes (parse fidelity, not truth)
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

Confirmed on 2026-12-01 against the committed parser (Phase A texts) and frozen in `shared/class_access.CANARY`. S1 must parse these 12 documents on every run, `--limit` runs included, so the canary is never `not_checked`.
