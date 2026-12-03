# Handoff: share-class access package (FND-0475)

Start the next session from this file.
- Run the pre-flight first: `python scripts/gov/repo/preflight_check.py --mine <your files>`.
- **Develop on Opus** (owner condition). Check `/model`: `.claude/settings.local.json` pins `opusplan`, which develops on Sonnet (it did after a restart on 2026-12-03).
- The decision record is `doc/analisis/P1/ANALISIS_CLASE_ACCESO_MINIMO.md`. Rewrite it in place; never add amendment trails.
- The approved plan (2026-12-02) is the session plan file `start-from-handoff-class-acces-stateful-stardust-*.md` under `~/.claude/plans/`.

## First action: close FND-0475, then the factsheet-fields package
- **Every slice is delivered** (S0–S4, Slice A, S1b, S5). The S5 commit carries `Closes: FND-0475` and its full receipt.
- The autopilot is in **SHADOW** (2026-12-03), so it does not close the ticket by itself:
  1. check the receipt: `python scripts/gov/delivery/delivery_attest.py --verify <S5 sha>`;
  2. **[OWNER]** the collision pair FND-0438/0475 is PROPOSED (undecided): `python scripts/gov/backlog/gate_adjudicate.py`;
  3. **[OWNER]** close with `close_release.py` (dry run first; `set FONDOS_ACTOR=human:<login>` in the owner's cmd).
- **Then the factsheet-fields package:** run `backlog_links.py --new` first, then open one REQ ticket; Phase A is read-only, on the stored text. The scope is in the plan file and in the decision record's "Next package".

## State (2026-12-03 20:30)
- **Ticket FND-0475:** IN_PROGRESS (REQ / MEDIUM, close condition `tests_pass` id 237).
  - The pair with FND-0239 was decided NONE (adjudication 81). The pair with FND-0438 is PROPOSED.
- **S1b live acceptance (2026-12-03), all passed:**
  - **Backfill:** the owner had applied the DDL. The first `--reparse-local` stored 2,942 texts and 2,942 states from the disk copies in 995 s, with no HTTP.
    - States: 2,942 `OK`. Texts: 2,942 rows, 2,942 distinct SHAs.
  - **Terms:** identical to the frozen baseline `out/audit/class_access/baseline_20261203.csv`, taken just before (0 differences on every column but `last_seen_at`).
  - **Canary:** 12 of 12; coverage 2,942 of 2,942.
  - **`--reparse-stored`:** 2.7 s, identical terms.
  - **Dry run:** `download_due` = `download_new` = 0, 12 canary checks.
  - **Text table:** 35 MB. `artifact_retention.py` reports it (review at 1 GB) and the factsheet reports (the harvest rule).
- **S5 docs:**
  - `SCHEMA_REFERENCE.md` TABLA 7 and the 3 KID columns;
  - `MODELO_SEMANTICO.md` §9;
  - `NORMAS_IMPLEMENTACION.md` §4.10 and §4.12;
  - `proyecto1/AGENTS.md` (the factsheet state machine);
  - `proyecto3/AGENTS.md` and the root `AGENTS.md` (the filter, OFF).
- **Still not seen live:** the report's access column. The next `P3_generateReport.bat` shows it.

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
  - the targeted tests and the related `*_pg` tests before every commit;
  - the policy scanners after the last edit;
  - `sync_agents_md.py --write` when a switch is added;
  - commits with explicit paths, `Refs:` / `Closes:` and `Co-Authored-By` in the last paragraph;
  - `FONDOS_ACTOR=agent:claude-opus-5-5` on backlog writes.

## Canary: what DB prints for the 12 hand-checked classes (parse fidelity, not truth)
Frozen in `shared/class_access.CANARY`; confirmed again on 2026-12-03 against the stored rows (12 of 12).
