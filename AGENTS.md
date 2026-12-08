# AGENTS.md — Single Source of Truth (índice + orientación)

> **GITHUB OUT OF THE LOOP (since 2026-11-02; local plan `out/audit/plan_friccion_20261102/ACTION_PLAN_BACKLOG_REFACTORING.md`, Revision 2):** product first. Work on `master`; no pull requests, no CI, no branches; Actions are disabled and the `master` protection is lifted until the checkpoint. Tests run locally by whoever delivers (rule R2) and leave a receipt: after committing run `python scripts/gov/delivery/delivery_attest.py` (`--scope full` when `shared/` or `proyecto*/` changed, unless the impact selector, FND-0385, has earned a narrower `impact` receipt by itself: `NORMAS_BACKLOG.md` section 2; `--verify <sha>` checks one); a commit with `Closes:` closes its ticket by itself once its receipt passes (`BACKLOG_GITHUB_EVIDENCE_ENABLED = False`, `NORMAS_BACKLOG.md` section 2). Master publishes itself: the owner's deploy watcher runs `scripts/gov/delivery/auto_publish.py` on every pass (a commit with `Closes:` waits for its receipt, every other commit goes within minutes), and the optional post-commit hook (`bash scripts/gov/repo/hooks/post-commit.sh`, once) makes it instant; it never forces, retries a failed push and alerts; a hotfix: `python scripts/gov/delivery/auto_publish.py --now`. One writing session at a time in the shared tree. Backlog work only on the Phase 2 items of that plan; findings are opened as tickets (session id ending `_ANL_FREEZE`) and not worked. `BACKLOG_AUTO_DEPLOY_MODE` is `AUTO` again behind the local DDL gate (FND-0377: the backlog's hermetic migration, rollback and acceptance tests on a clean clone of the commit, `NORMAS_BACKLOG.md` §9.3). Rules below that mention pull requests, branches, CI, `auto-pr.yml` or the `master` protection are suspended until the checkpoint.

**This is the authoritative entry point for any agent (human or LLM) working in this repository.**
Read this file first. It carries the full project orientation, and it is the **index** to the
canonical specification documents in `doc/reglas/` (see table below). Those documents are canonical
for their respective domains; this file must not duplicate their content — it points to them.

| Domain doc (`doc/reglas/`) | Answers | Canonical for |
|---|---|---|
| `PRINCIPIOS_DISENO.md` | *why* | Directive D-0 (maximum automation, highest rank) and the 11 non-negotiable design principles (P#1–P#11) |
| `RESTRICCIONES_ARQUITECTURA.md` | *what not to do* | Code restrictions R-1..R-8 + pre-commit checklist |
| `NORMAS_IMPLEMENTACION.md` | *how to build/test/log* | Runtime standards, DQ `check_code`, logging v2, regressions |
| `MODELO_SEMANTICO.md` | *what values mean* | Attribute semantics + SC-A1..SC-F4 consistency rules |
| `SCHEMA_REFERENCE.md` | *where data lives* | Full DB table/column reference (P1/P2/P3) |
| `PROVENANCE_DATOS_MACRO.md` | *where macro data comes from* | Macro-series sourcing, data-source provenance, API keys, refresh cadence |
| `NORMAS_SQL_TOKENS.md` | *how to limit db outputs* | Token-efficiency constraints, mandatory limits for SQL outputs, and exploratory queries |
| `P4_BI_CHARTER.md` | *how BI sync works* | P4 Postgres/Superset charter (ETL, ports, DDL, datasets) |
| `AUDITORIA_ESTADISTICA.md` | *how statistical distribution audits work* | 7-block model evaluation, indicator catalog, generic function/config catalog for the cost-attribute and P2-metrics statistical audits |
| `NORMAS_BATCH.md` | *how to write a `.bat` launcher* | The single criterion for every `.bat`: skeleton, no hard-coded paths/versions, own exit codes 100-199, single instance, standby/codepage restore, `cmd.exe` pitfalls; reference implementation `scripts/launch/lib/common.bat` + `P1P2_runCycle.bat`, template `_template.bat` |
| `NORMAS_BACKLOG.md` | *how action points are recorded and related* | `gestion.backlog` domains and state machine, the relationship vocabulary (DEPENDS_ON / OVERLAPS / ...), the create/start/close procedure, the Scope Absorption Protocol, link discovery and review (`scripts/gov/backlog/backlog_links.py`), the automatic-incident overlap policy and its calibration gate |
| `GOBIERNO_CONTROLES.md` | *which controls gate a deployment or a promotion* | The two-pillar control catalogue (`T-*` technical, `D-*` data, `G-*` orchestration: owner, criterion, consequence), the PASS / PASS_WITH_WARNINGS / FAIL / INCOMPLETE states, the CODE_DEPLOY vs PORTFOLIO_PROMOTION decision matrix and the precision policy; machine mirror `shared/governance/controls.py` |
| `NORMAS_FUENTES_EVIDENCIA.md` | *which source may set a fund attribute* | The source hierarchy (KIID/KID primary, DB factsheet / Morningstar / P2 realised secondary), the formal evidence states ("lack of evidence"), M1 cross-validation vs M2 secondary classification, the divergence policy (level `INFO`, closed code catalogue), traceability, the per-attribute policies and the registered exceptions (`EXC-*`); machine mirror `shared/source_policy.py`, guarded by `tests/test_source_policy.py` (a scanner claims every non-KIID read) |

| Backlog registers | Answers | Canonical for |
|---|---|---|
| **Postgres `gestion.backlog`** (§ below) | *consolidated master view* | All-domain action-points backlog — live system of record since 2026-09-21, superseding the HTML artifact below |
| ~~Live HTML artifact~~ (superseded 2026-09-21) | *historical snapshot only* | Frozen at v26 (2026-09-19); its 54 items were migrated to `gestion.backlog` (`FND-0001`..`FND-0054`) — do not add new items here: `https://claude.ai/code/artifact/24eb50ad-1274-4149-bae6-6cda184f1a0e` |

**Workflow before touching code:** read this file → read the relevant domain doc(s) above →
verify your change against `RESTRICCIONES_ARQUITECTURA.md` (R-1..R-8) and the pre-commit checklist.
Creating or editing a `.bat`: read `NORMAS_BATCH.md` first and start from `scripts/launch/_template.bat`.
Opening, starting or closing a backlog ticket: read `NORMAS_BACKLOG.md` (check related tickets first).
Document extraction, attribute classification, source reconciliation, DQ controls or statistical audits: read `NORMAS_FUENTES_EVIDENCIA.md` first (a new use of a non-KIID source is declared in `shared/source_policy.py`).
Continuing from a summary, a stored plan or a long idle -- and before any commit, push, live write, launcher or ticket -- run the
read-only pre-flight first (`python scripts/gov/repo/preflight_check.py --mine <your files>`, skill `preflightCheck`): several sessions share
this repo, and another one's uncommitted files or long jobs are never yours to touch.
If a request conflicts with a principle or restriction, stop and report.
Every design, analysis, proposal and reply obeys **Directive D-0 — maximum automation** (highest rank, summary below).

**Publishing (since 2026-11-02, GitHub is out of the loop):** work on `master` and commit; nobody pushes by hand. Master publishes itself: `scripts/gov/delivery/auto_publish.py`, run by the owner's deploy watcher on every pass and, if installed, by the post-commit hook, never forces; a commit with `Closes:` goes out only when its local test receipt passes (`scripts/gov/delivery/delivery_attest.py`), a failed push is retried and alerted, and `python scripts/gov/delivery/auto_publish.py --now` publishes a hotfix at once. There are no pull requests, no CI and no `master` protection until the checkpoint of the plan `out/audit/plan_friccion_20261102/ACTION_PLAN_BACKLOG_REFACTORING.md`; the tools of the old flow stay in the repository (`.github/workflows/`, `scripts/gov/delivery/github_protect_master.py`, `doc/especificacion/PROPUESTA_BACKLOG_V2.md` §6.4.7) so GitHub can come back one layer at a time.

---

## Gestión de Puntos de Acción (Action Points Backlog en PostgreSQL)

**System of record since 2026-09-21:** database `gestion` (schema `backlog`) on the live server; DSN `FONDOS_BACKLOG_PG_DSN` (deliberately distinct from `FONDOS_PG_DSN`). **Canonical rules: `doc/reglas/NORMAS_BACKLOG.md` — read it before opening, starting or closing a ticket.**

Every finding, error, or improvement identified during a session must be registered in `BACKLOG`.

- **Never invent a domain value** (`nature`, `object_type`, `priority`, `status`, `solution_type`: `CHECK`-enforced, lists in §2); ids come from `backlog.seq_backlog_fnd`, never by hand.
- **Never overwrite progress:** every advance is an `INSERT` into `BACKLOG_LOGS`; closing needs `closure_ts` + `solution_type`, a production deploy also `deployment_ts` + `release_version`.
- **Single door (Backlog v2 Phase A, FND-0331):** open and move tickets with `shared.backlog_client.open_ticket()` / `transition()` and close releases with `scripts/gov/backlog/close_release.py` (dry run first), always as ONE identity per process, from the environment: `FONDOS_ACTOR` (`agent:<model>` / `human:<login>`) is REQUIRED, the client refuses to write when it is unset or malformed, an explicit `actor` must equal it, and it is never guessed from the OS user; no hand-written `INSERT`/`UPDATE` on `backlog.backlog` (`tests/test_backlog_single_door.py`). The owner applies the DDL in steps (A-1 additive, A-2 revoke); A-1 is live and the legacy raw-SQL forms were removed from the code (2026-10-28): the routines are the only door.
- **Identity (FND-0337, FND-0338):** an agent writes with its model (`agent:claude-opus-5-5`, never the generic `agent:claude`); a `human:*` actor writes only through the owner-only role `backlog_human` (DSN `FONDOS_BACKLOG_PG_DSN_HUMAN`, kept out of `.env` and out of any shell that launches agents: it lives in the owner vault (`scripts/gov/backlog/owner_vault.py set`, once; `NORMAS_BACKLOG.md` §9.2), which owner tools read by themselves at a real console, never a session). Descriptive attributes are changed with `shared.backlog_client.update_attributes()` so the append-only history records the actor. Rules and exceptions: `NORMAS_BACKLOG.md` §2.
- **Check relationships before acting:** `python scripts/gov/backlog/backlog_links.py --new "<text>"` before opening a ticket, `--for FND-nnnn` before starting one (exit 1 while a confirmed `DEPENDS_ON` prerequisite is open). Links are events decided by a person, never edited (§3, §6).
- **Automatic writers need a proof (FND-0370, owner requirement 2026-11-03):** every `system:<name>` identity is listed in `shared/backlog_writers.py`; the ones live on 2026-11-03 are grandfathered, **any new one ships OFF and writes nothing until `python scripts/gov/backlog/writer_proof.py --writer <name>` PASSES for its current code**: a dry run on real data that measures duplications, write volume and concentration per ticket against its caps, then a run on a throwaway database loaded from a real snapshot that checks its protections (kill switch, caps, idempotency, declared kinds). The client refuses an unregistered or unproven writer (`NORMAS_BACKLOG.md` §4.9).
- **Automatic capture** (`shared/backlog_client.report_incident()` / `capture_exceptions()` / `install_excepthook()`) is a no-op while `FONDOS_BACKLOG_PG_DSN` is unset and never masks the original exception; overlap policy and calibration gate: §7.
- **Automation by default, a person only as an event (Backlog v3 / v3.1, 2026-11-01):** every transition has an automatic trigger and nobody approves one (the table of edges: `NORMAS_BACKLOG.md` §2, kept equal to the code by `tests/test_backlog_edges.py`).
  **Reopening is a normal event**, not a forced exception: `backlog_client.reopen(ap, cause, reason, session_id=...)` for any actor, with a cause from `REOPEN_CAUSES`; the reopening of a delivered ticket is the rejection of its delivery.
  **The autopilot** (`scripts/gov/backlog/backlog_autopilot.py`, started by the `reference-transaction` hook when `origin/master` moves, from a clean clone of it, so the state of the working tree never matters: FND-0379) moves tickets on recorded evidence: put **`Closes: FND-nnnn`** (and `Solution:` when it is not a `CODE_FIX`) in the last paragraph of a delivering commit,
  `Refs:` for work in progress; a later merge that cites a closed ticket and changes code reopens it. Its mode (`OFF`/`SHADOW`/`ON`) is a database event: it promotes itself on its own record, a person sets it with `scripts/gov/backlog/autopilot_mode.py`.
  **Agents** write through their scoped login (`FONDOS_BACKLOG_PG_DSN_AGENT`) and decide collision pairs with written evidence (`agent_adjudicate_overlap`); an agent never sets the autopilot mode, uses a vault string or applies DDL.
  **DDL** reaches the live backlog by itself: `scripts/gov/backlog/owner_deploy.py` (the owner's watcher, `BACKLOG_AUTO_DEPLOY_MODE` = `AUTO` | `ASK`) applies each pending phase behind a restore point, the drift check and an automatic rollback (`NORMAS_BACKLOG.md` §9.3). Owner strings live in the vault
  (`scripts/gov/backlog/owner_vault.py set NAME --password-only [--window]`, `check --connect`), never in `.env`.
  **Which module a ticket is about is derived, not typed** (phase `modules`, `NORMAS_BACKLOG.md` §2): the autopilot records `TOUCHED` from the files of the commits that cite the ticket and `CITED` proposals from its text; an agent may declare
  `TARGET` (`backlog_client.record_modules`, source `DECLARED`) and may retract a wrong proposal. Registries and documents never count as modules.
  Tickets that change the same module are clustered into `MOD.<path>` groups kept by the autopilot, only while the clusters prove their precision against the recorded decisions (`BACKLOG_MODULE_CLUSTERS_MODE`, `AUTO` by default;
  `python scripts/gov/backlog/backlog_modules.py --clusters` / `--measure` are read-only; `NORMAS_BACKLOG.md` §2). A merge that cites tickets puts the open tickets it may affect on notice with ONE `[impact]` note each, as the
  autopilot (`BACKLOG_IMPACT_NOTES_ENABLED`) and invalidates the probe status of those in progress.
  **A delivery closes only against a probe:** define the ticket's closing condition when you open or start it (`backlog_client.add_close_condition(ap, kind, args, reason)`); a ticket with none cannot reach `CLOSED` as `CODE_FIX` /
  `DATA_FIX` / `WORKAROUND` (gate blocker `NO_PROBES`), and one whose conditions an impact note invalidated waits until the autopilot re-runs them and they pass (`STALE_PROBES`, `NORMAS_BACKLOG.md` §2).
  The in-flight work got the default `tests_pass` (CI green on the change that delivers the ticket, read from GitHub with no secret) when the gate was deployed; the autopilot closes a ticket whose probes pass with nobody's help.

---

## Working method — outcome packages (owner directive 2026-11-10; precedence below D-0 and the principles, above any habit)

**Why.** A previous backlog system had to be refactored for its own complexity. Here the same risk showed (2026-11-10: 75 active tickets, ~35 created and ~30 closed a week, ~80% by agents, 11 tickets about the tooling itself, 12 full receipts and 14 plan amendments for one epic). Quality is never traded
for speed, and quality must not be a source of inefficiency: the target is the SAME coverage at lower cost. The lever is FEWER, CONSOLIDATED controls (each run once per batch of work, at the point where it can still catch the defect) and FASTER ones (parallel tests, impact-based test selection:
FND-0386, FND-0385), never weaker ones. Efficiency, reliability, productivity, control and quality are pursued together; none is ranked above another.

- **Work in packages, not in tickets.** The active backlog is grouped in root-cause clusters (A..G, `doc/backlog/PKG_*.md`); one cluster is worked at a time, in the owner's order, until its exit metric is met, then the next. A package has ONE exit metric, a time box (a few sessions), and one decision record: ONE page, rewritten in place,
  never amended (no `PLAN_*` amendment trails). A package is closed when its exit metric is measured, not when its tickets are tidy.
- **Tickets only for what outlives the package** (a defect, a decision the owner must take, work deferred with a review date). Analysis notes, follow-ups and intermediate results go in the package's decision record and the cluster ticket's log. Before opening one: `backlog_links.py --new`; prefer widening an existing ticket.
- **Close on recorded evidence.** A ticket whose log says "closing criterion met" is closed in the same session (`close_release.py`, dry run first). LOW items without recorded impact are DEFERRED with a review date, not carried. Do not build governance for a single-owner reality (per-operator logins, multi-actor validation).
- **Consolidate controls: ONE full receipt per package delivery** (owner order 2026-11-10), started in the background on the last commit of the slice and waited for while working on the next slice. A receipt per individual commit is PROHIBITED unless it is needed to isolate an error
  (a failing receipt is bisected by re-running the failing file, not by receipting every commit). Between commits: AST check, the targeted tests, the policy scanners. Commits are published by the owner's watcher within minutes: a commit never carries behaviour that is not safe to run without its receipt.
  A control is never skipped for a change it can break; it is run once per batch instead of once per micro-change. A control whose cost exceeds the defects it caught is MEASURED (time spent against defects found) and consolidated or sped up, with the owner's agreement.
- **Lead every report with the decision needed** (what runs, ETA, what the owner must do), then the evidence. Ultra-short; English.
- **Run the next package from a clean handoff**, not from a long session: a session that has grown heavy ends with a handoff prompt (`doc/backlog/HANDOFF_*.md`) that carries state, standing orders and the next package, so the next session starts from verified facts (preflight first).

---

## Context

~3,200 European investment funds. Goal: capital preservation relative to IPC+M3 (~6–7% annual, max drawdown 15%, 3–5 year horizon).  
Stack: Python 3.13, PostgreSQL 17 (live operational store), Windows 10, Conda env `des`.  
<!-- AUTO:BEGIN schema-version -->
DB: PostgreSQL 17 (schema v27; legacy SQLite retired 2026-09-26). Master list: `c:\data\fondos\in\GestoresDeFondosv1.xlsx`.
<!-- AUTO:END schema-version -->

**Live store = PostgreSQL 17 (cutover executed 2026-09-23); SQLite is retired (2026-09-26, FND-0102).**
There is no dual-backend code any more: `shared/db.py::get_connection()` returns a psycopg3 connection
and nothing in production may import `sqlite3` (enforced by `tests/test_dialect_coverage.py`). The sealed
`db/fondos.sqlite` (read-only since the cutover) is only awaiting archive on/after 2026-10-03
(`scripts/mig/cutover/archive_sqlite.py`, FND-0103) — never write to it and never read it as current data. The
repo `.env` (git-ignored) sets `FONDOS_PG_DSN`; every process prints `[DB] backend=postgres ...`.

| Item | Where |
|------|-------|
| Live server | Docker container `fondos_postgres` (PG17) in WSL2 Ubuntu, `127.0.0.1:5436`, data under `/opt/docker/db/postgresql17/` — compose: `docker/docker-compose.yml` + `docker/docker-compose.wsl.override.yml` |
| Schemas | `bronze` / `silver` / `gold` / `control` (DDL: `db/pg/`, column renames: `db/pg/rename_map.yaml`) |
| Pipeline role | `FONDOS_PG_DSN` → `fondos_app` (DML only). Runtime code must **never** issue DDL |
| Owner role | `FONDOS_PG_DSN_OWNER` → `fondos_owner` (seeds, migrations, DDL; swap dbname to `gestion` for the backlog) |
| Read-only roles | `fondos_ro` (analyst), `superset_ro` (BI: silver+gold) |
| Dev/test server | `pg-server` (PG15, `:5432`) — disposable; never share a server between tests and live data |
| Ops scripts | `scripts/mnt/backup/` (`backup_live_pg.sh`, `setup_wal_archive.sh`), `scripts/mnt/db/` (`create_readonly_roles.sh`), `scripts/mig/fondos/` (`apply_benchmark_ms_checks.py`), `scripts/gov/delivery/` (`run_pg_tests.py`); placement model: `scripts/AGENTS.md` |

Postgres tests: `python scripts/gov/delivery/run_pg_tests.py` (hermetic throwaway container, no credentials).
Dialect rules learned in the migration (psycopg3 `with conn:` closes the connection, lowercase
column folding, `date` objects) are enforced by `tests/test_dialect_coverage.py` and
`tests/test_sql_explain_sweep_pg.py`; see `doc/reglas/NORMAS_IMPLEMENTACION.md` §7 before adding SQL.
Recovery state (WAL archiving / PITR, off-box copy) is tracked in `gestion.backlog` (FND-0070,
FND-0071) — check it before any operation that assumes a restore point exists.
See `doc/reglas/P4_BI_CHARTER.md` §0 for the migration design.

---

## Architecture

```
P1  Ingestion + classification     → ACTIVE
P2  Quantitative metrics           → ACTIVE
P3  Regime-aware scoring + portfolio → ACTIVE (modules exist, production use evolving)
P4  Analytics/BI (read-only roles on the live Postgres; legacy SQLite mirror retired) → ACTIVE

Flow: P1 → P2 → P3 → P4  (unidirectional)
```

**Bounded exception — P1 ← P2 feedback (2026-07-17, accepted):** P1's evidence classifier
(`resolve_nature_evidence`) reads `fund_metrics.srri_nav` (a P2 realized-volatility output) to **veto/
arbitrate** `Fund_Nature` — never to derive it (see `PRINCIPIOS_DISENO.md` §P#6 scope). This is a
deliberate, bounded feedback, not a cycle to "fix": it **degrades gracefully** (no NAV → `srri_nav`
NULL → ex-ante-only classification, no error) and **converges** (classification moves toward realized
behaviour as P2 coverage grows). Ordering: run P2 before the P1 nature-first pass for freshest data.

**Second bounded P1 ← P2 read — NAV quarantine (2026-11-04, owner directive):** `reconcile_universe_membership` (P1, every nature-first pass) reads `control.nav_sources` and sets
`In_Current_Universe=0` for a fund whose NAV source is dead: `data_status='STALE_FROZEN'`, or last NAV older than `UNIVERSE_NAV_QUARANTINE_DAYS` (180) while the source was checked in the last
`UNIVERSE_NAV_QUARANTINE_RECENT_CHECK_DAYS` (30). Generic (no ISIN named), reversible by itself (a resumed NAV re-opens the fund on the next pass), data kept, kill switch
`UNIVERSE_NAV_QUARANTINE_ENABLED`. It never derives a classification; it only decides membership, so the P#6 scope is untouched.

**Share-class access at DB (FND-0475):** P1 stores what DB prints about each class (`silver.fund_distributor_terms`, from the monthly factsheet: `proyecto1/AGENTS.md`); P3 can make a class
that cannot be bought there ineligible, next to WRONG_DOC, behind `P3_CLASS_ACCESS_ENABLED` (**OFF** until the owner's order after the R6 verdict: `proyecto3/AGENTS.md`). P1 never reads P2 or P3 for it.

---
## Area guides

Before changing code in a folder below, read its guide. Claude Code loads it automatically (the folder's `CLAUDE.md` imports it) the first time you read a file there.

| Working in | Guide | Holds |
|------------|-------|-------|
| `proyecto1/` | `proyecto1/AGENTS.md` | P1 execution order, blocks, KIID_Status, harvest and KIID lifecycle, key modules, P1 module map, P1 commands |
| `proyecto2/` | `proyecto2/AGENTS.md` | P2 tables, horizons, annualisation, momentum, caching, macro factors and sources, module map, P2 commands |
| `proyecto3/` | `proyecto3/AGENTS.md` | regimes, weights, scoring, constraints, report, scenario lifecycle and promotion gates, freshness gate, module map, P3 commands |
| `scripts/` | `scripts/AGENTS.md` | the classification model (effect x object), the placement rule, the old-to-new path map, the owner command cheat sheet |
| `scripts/launch/` | `scripts/launch/AGENTS.md` | cycle launchers, resume, audit ownership, exit codes, canonical launcher list |
| `scripts/gov/repo/` | `scripts/gov/repo/AGENTS.md` | sentinel sync of the governed documents, its enforcement, the split check |

Kill-switch registry (every `*_ENABLED`): `doc/reglas/NORMAS_IMPLEMENTACION.md` §8. **P2 recompute:** bump `CALC_VERSION` (`proyecto2/src/pipeline/run_pipeline.py`, currently `"20261208"`) to force a full recompute of all ISINs; details in `proyecto2/AGENTS.md`.

---

## P4 — Analytics / BI Sync

**Two things live under "P4".** See `doc/reglas/P4_BI_CHARTER.md`
§0 for the full picture; summary here:

1. **BI on the live store** — Metabase/Superset read the live Postgres through the read-only roles
   (`fondos_ro`, `superset_ro`) and the `gold.mv_*` matviews, refreshed at the end of each P2 run. The
   old SQLite→Postgres BI mirror (`P4_syncToPostgres.bat`, `shared/load_fondos_to_postgres.py`) was
   deleted with the SQLite retirement.
2. **The operational migration (DEPLOYED 2026-09-23)** — the complete P1+P2+P3 database now lives
   in PostgreSQL 17 (live server: see the Context table above). Artifacts: `docker/docker-compose.yml`,
   `docker/postgresql.conf`, `db/pg/00_roles_schemas.sql` … `40_matviews.sql`,
   `db/pg/rename_map.yaml`, `scripts/mig/cutover/pg_seed.py` (one-shot on an EMPTY database),
   `scripts/mig/cutover/pg_reconcile.py`.

Local-only alternative: `proyecto2/src/reports/rolling_dashboard.py` emits a self-contained HTML dashboard.

---

## Commands

All commands: activate Conda env `des` first.

- Cycle launchers (`P1P2_`, `P2P3_`, `P1P2P3_runCycle`), resume, audit ownership, exit codes and the canonical launcher list: `scripts/launch/AGENTS.md`.
- Single-area commands: P1 `proyecto1/AGENTS.md`, P2 `proyecto2/AGENTS.md`, P3 `proyecto3/AGENTS.md`.

**Tests:**
```batch
# P1 tests (from repo root)
python -m pytest proyecto1/tests/

# P2 tests (from proyecto2/)
cd C:\desarrollo\fondos\proyecto2
python -m pytest tests/
python -m pytest tests/calculations/test_drawdown.py
```

**AST validation (mandatory after any Python edit):**
```bash
python -c "import ast; ast.parse(open('archivo.py').read()); print('AST OK')"
```


---

## Operational Tooling — Audit Skills (`.claude/skills/`)

Repo-scoped skills used for diagnostics and backlog maintenance. Invoke by name.

<!-- AUTO:BEGIN skills-table -->
| Skill | Purpose |
|-------|---------|
| `auditStatisticalDataDistributionCostAttributes` | Statistical distribution audit of every cost attribute in `fund_master` and `fund_cost_schedule` — distributions, cross-component equality, shape mome |
| `auditStatisticalDataDistributionP2Metrics` | Statistical distribution audit of every quantitative metric and indicator in `fund_metrics` and `fund_metric_timeseries` — distributions, cross-series |
| `costP1AuditPipelineAndDiagCost` | Diagnostic and auditing workflow for troubleshooting pipeline cost extraction failures and generating code-level fixes. |
| `crossValidateFundAttribute` | Add or audit a dual-signal (fund name + KIID text) cross-validated fund_master attribute, following the discipline established for Asset_Currency/Fund |
| `debugErrorCode` | Four-phase debugging methodology with root cause analysis. Use when investigating bugs, fixing test failures, or troubleshooting unexpected behavior.  |
| `pipelineP1Audit` | Full diagnostic audit of a P1 classification pipeline run — log triage, DQ issue analysis, process-efficiency pass, benchmark-consistency audit (B1–B7 |
| `pipelineP1P2Audit` | Full-cycle diagnostic audit of a P1→P2 pipeline run — classification log triage, DQ analysis, benchmark-consistency (B1–B7), quantitative-metrics reli |
| `pipelineP2Audit` | Deep-dive audit of a P2 quantitative-metrics run (`P2_calculateIndicators.bat`) — log triage, process-efficiency & redundancy analysis, data-reliabili |
| `preflightCheck` | Read-only pre-flight before acting on a stored plan, summary or handoff, or after a long idle — git dirty files, running jobs and cycle lock, DB state |
<!-- AUTO:END skills-table -->

---

## Maintenance — Dynamic Sync

Mechanical sections of the governed documents are regenerated by `scripts/gov/repo/sync_agents_md.py` (sentinels, modes, enforcement and the split check: `scripts/gov/repo/AGENTS.md`). Hand-written prose stays outside the sentinel markers and is never touched by the generator.

**Prose consistency rules (enforced by advisory checks — not blocking but reported at every run):**
- **No hardcoded counts** — never write "five documents" or "24 betas" in prose; counts go stale
  silently. Let the table or the sentinel be the count; prose just says "see table below".
- **No version labels in hand-written tables** — never write "new v24" or "added in v22"; schema
  versions increment and the label becomes misleading. Version history belongs in `git log`.
- Domain-doc table row count is checked against `doc/reglas/*.md` (non-legacy) at every `--check`
  and `--write` run; a mismatch emits an advisory.

---

## Non-Negotiable Design Principles (governance summary)

This is a **summary index**. The canonical, full-text statement of every principle lives in
`doc/reglas/PRINCIPIOS_DISENO.md`; the restrictions in `doc/reglas/RESTRICCIONES_ARQUITECTURA.md`;
the logging normative in `doc/reglas/NORMAS_IMPLEMENTACION.md` §4. **Violation → fix rejected.**

### Directive D-0 — Maximum automation (highest rank; canonical: `PRINCIPIOS_DISENO.md` §D-0)

Order of precedence: **D-0 → P#1–P#11 → R-***. D-0 governs every design, analysis, proposal and reply; the principles bound *how* things are automated (an automation that breaks a principle is invalid).

- **Minimize administrative and manual work:** every workflow reaches the highest technically possible level of automation.
- **Zero-Touch first:** integrations, scripts, APIs, git hooks, event triggers and watchers before any human step in a repetitive task.
- **Manual-load alert:** a solution that needs ongoing manual work is flagged explicitly (`[CARGA MANUAL]`: which step, who, how often) and the automated alternative is proposed **in the same reply**; if it is not built in the same change, it is registered as a `gestion.backlog` ticket.
- **Long-term efficiency over ease of first implementation.** A person acts only as a one-off or authority/security event (credentials, workflow veto, emergency path, business decisions), never as a recurring step.

### The 11 principles (canonical: `PRINCIPIOS_DISENO.md`)

1. **COALESCE mandatory** — All upserts on extracted fields: `COALESCE(excluded.col, col)`. Exception: `SRRI_Visual` (regenerated each cycle).
2. **Root cause only** — No symptomatic patches. No ad-hoc SQL to fix classification data (use the Python module).
3. **Read before modifying** — Always read the production file. Never assume content.
4. **Regime-aware scoring** — Metrics conditioned on macro regime, not global history.
5. **Generic signals only** — KIID text patterns for classification. No hardcoded fund names.
6. **SRRI ≠ classification** — SRRI informs `Profile` only. Never used to derive `Fund_Nature`.
7. **Fix in the correct module** — Classification fix → Python classifier. SQL only for: FORCE_REFRESH triggers, diagnostic SELECTs, one-shot schema migrations.
8. **Linguistic homogeneity** — Each categorical column uses one language only (see `MODELO_SEMANTICO.md` §8). No ES/EN mix in a column.
9. **Semantic consistency** — Cross-attribute INTER rules (`validate_all_semantic_consistency`); inconsistencies are auto-corrected, DQ-flagged, or WARN'd — never silenced (catalog SC-A1..SC-F4 in `MODELO_SEMANTICO.md` §10).
10. **Sentinel vs NULL** — "Indeterminate by nature" uses a categorical sentinel (`MCY` / `Global` / `Broad`), not NULL; NULL means "not discovered".
11. **Scalability & DRY** — No duplicated business logic across modules; when the same need appears in several places, centralize it in a generic module. Pairs with P#2 as the two founding principles; R-1 is its enforced instance.

### Architecture restrictions R-1..R-8 (canonical: `RESTRICCIONES_ARQUITECTURA.md`)

- **R-1** — Normalization maps live only in `classify_utils.py`. No duplicates elsewhere (except `fund_writer._normalize_record` as intentional defense-in-depth). *(This is the enforced instance of P#11.)*
- **R-2** — Changing a persisted attribute requires: (1) fix the classifier, (2) fix INTER rules in pipeline, (3) SQL migration or FORCE_REFRESH on affected funds.
- **R-3** — Adding an attribute to `characterize_fund()` → add its column to `_v3_row` SELECT in `pipeline.py` (~line 643) that controls `_needs_char`.
- **R-4** — INTER rules use effective values: `_X_eff = record.get("X") or _X_bd`. Never `record.get("X")` alone (CACHED funds may have None in record).
- **R-5** — `\b` fails between two letters (e.g., `EURHDG`). Use lookaheads for suffix patterns on fund names.
- **R-6** — Text inference: bounded window (~1500 chars) around keyword, not full KIID text.
- **R-7** — Every BL must have tests runnable without `pipeline.py` or `core.io` imports.
- **R-8** — AST validation after every Python edit.

### Logging format (canonical: `NORMAS_IMPLEMENTACION.md` §4)

`[BL-XX] ISIN message` for backlog rules · `[NORM-XXX]` for normalizations · `[ERROR-XXX]` for structural errors.  
Levels: `ERROR` = fund not persisted · `WARNING` = inconsistency corrected · `INFO` = fallback inference · `DEBUG` = internal.

---

## DB Schema Quick Reference

Full reference: `doc/reglas/SCHEMA_REFERENCE.md` · DDL: `db/schema_fondos.sql`

Key `Fund_Nature` values: `Renta Variable` · `Mixtos` · `Renta Fija Flexible` · `Renta Fija Corto Plazo` · `Monetario` · `Alternativo` · `Restantes` · `Estructurado`

Full table roster (generated): `doc/reglas/SCHEMA_REFERENCE.md`.

### Known bugs

| ID | Column | Issue |
|----|--------|-------|
| P13 | `Processing_Time_Ms` | Stores seconds, not milliseconds |
| — | `KIID_Downloaded_At` | 478 funds with NULL (legacy bug, self-healing) |
| — | `ACI_RHP` | Residual NULL on funds whose KID over-time table exposes no bindable RHP horizon (collapsed grid / legacy UCITS "Impact on return (RIY)" layout). Values-path recovery covers the majority; see backlog ACT-06. |
