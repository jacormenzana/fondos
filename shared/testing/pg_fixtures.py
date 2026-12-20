"""
pg_fixtures.py — Postgres test harness (plan §5a "Test harness stand-up").

**Read this before rewriting any `:memory:` SQLite test onto this fixture.** The plan's own
description of that work as "additive, not a redesign" is only true for tests that never exercise
dialect-specific SQL. In practice, EVERY `:memory:` test file audited so far (see the grep in the
migration plan and memory/project_pg_fixture_5a_20260918.md) calls a real production function from
`fund_writer.py` / `metrics_writer.py` / etc. that itself issues `?`-placeholder, SQLite-flavored
SQL (`INSERT OR IGNORE`, `INSERT OR REPLACE`). **Rewriting such a test onto this fixture without
first porting the function it calls will not pass** — it isn't a fixture problem, the SQL under
test is the wrong dialect. Port function and test together, in the same change, per the plan's
§5c discipline ("written before the site is touched, so the rewrite is red→green per site") — that
discipline generalizes to essentially the whole existing suite, not just the 3 named upsert
invariants the plan called out by name.

What THIS module provides, independent of any of that porting work:
    - `pg_conn` (function-scoped): a real Postgres connection wrapped in a SAVEPOINT that always
      rolls back on teardown. Fast (microseconds, not a schema create/drop), and this is the
      DEFAULT fixture — use it for any test whose setup is "create some tables, write some rows,
      assert, forget it happened."
    - `pg_conn_module_schema` (function-scoped, despite the name — see 2026-09-20 note below): a
      real, isolated `CREATE SCHEMA` per test, dropped at teardown. Use this ONLY for the small
      subset of tests that need commit-visible or autocommit-required behavior that cannot run
      inside a savepoint that always rolls back — `ON CONFLICT` interaction ACROSS separate
      transactions, `CREATE INDEX CONCURRENTLY`, `REFRESH MATERIALIZED VIEW CONCURRENTLY`, or (the
      common case in this codebase) a production function that calls `conn.commit()` internally.
      Identify this subset explicitly; expect single-digit modules, not a large fraction of the
      suite (plan §5a).

Connection target:
    - CI (GitHub Actions): a `services: postgres:` container — see
      `.github/workflows/pg-tests.yml`. One shared instance per job, not one per test or worker.
    - Local dev: point `FONDOS_TEST_PG_DSN` at any local Postgres 15+ instance (a throwaway Docker
      container is fine: `docker run -d -p 5432:5432 -e POSTGRES_PASSWORD=test postgres:17`).
    - Neither exists inside this Windows dev session as of 2026-09-18 — this module is written and
      import-checked, but has NOT been run against a live server. Treat as reviewed-but-unproven
      until it runs once in CI or on a real local Postgres.

If `FONDOS_TEST_PG_DSN` is unset, every fixture here `pytest.skip()`s rather than failing — so the
existing SQLite-only suite keeps running untouched until a real Postgres target is configured.
"""

from __future__ import annotations

import os
import uuid
from pathlib import Path
from typing import Iterator

import pytest

try:
    import psycopg
except ImportError:  # pragma: no cover — psycopg3 not installed; every fixture skips cleanly
    psycopg = None  # type: ignore[assignment]

ENV_VAR = "FONDOS_TEST_PG_DSN"


def _dsn() -> str | None:
    return os.environ.get(ENV_VAR)


def _require_pg() -> str:
    dsn = _dsn()
    if psycopg is None:
        pytest.skip("psycopg3 not installed — pip install 'psycopg[binary]'")
    if not dsn:
        pytest.skip(f"{ENV_VAR} not set — point it at a Postgres 15+ instance to run PG-backed tests")
    return dsn


# FND-0400 (the cascade): every shared session connection, so the per-test hygiene below can heal it after ANY test that used it
# (48 test files take `pg_session_conn` directly, not only through `pg_conn`).
_SESSION_CONNS: list = []


@pytest.fixture(scope="session")
def pg_session_conn() -> Iterator["psycopg.Connection"]:
    """One connection per test session — never used directly by test functions (see `pg_conn`
    below); this is what the per-test savepoint fixture nests inside."""
    dsn = _require_pg()
    conn = psycopg.connect(dsn, autocommit=False)
    _SESSION_CONNS.append(conn)
    try:
        yield conn
    finally:
        if conn in _SESSION_CONNS:
            _SESSION_CONNS.remove(conn)
        conn.close()


def heal_session_conn(conn) -> "str | None":
    """FND-0400: put a shared connection back in a usable state after a test. A test whose code under test committed or rolled back the
    shared connection (so its savepoint is gone) and then failed leaves it in an ABORTED transaction; every later test on the same session
    then failed at its first statement ('current transaction is aborted'), so one real failure was reported as many (mutation evidence of
    FND-0385: 10 and 6 victims that pass alone). Rolling the aborted transaction back ends the cascade. A clean open transaction (INTRANS,
    the normal state between `pg_conn` tests) and a closed connection are left as they are. Returns what it did, or None."""
    if conn is None or conn.closed:
        return None
    if conn.info.transaction_status == psycopg.pq.TransactionStatus.INERROR:
        conn.rollback()
        return "rolled back an aborted transaction left by the previous test"
    return None


@pytest.fixture(autouse=True)
def _pg_session_conn_hygiene() -> Iterator[None]:
    """FND-0400: after every test (autouse: it is set up first, so it is torn down LAST, after the test's own fixtures), heal each shared
    session connection. A no-op when no Postgres connection was opened (the SQLite-era and pure tests)."""
    yield
    for conn in list(_SESSION_CONNS):
        heal_session_conn(conn)


def close_savepoint(conn, savepoint: str) -> None:
    """The `pg_conn` teardown: discard everything the test did. FND-0400: when the savepoint no longer exists (the code under test committed or
    rolled back the shared connection) or the transaction is aborted outside it, the whole transaction is rolled back so the NEXT test starts clean,
    and the error is raised so THIS test is reported (its isolation really was broken: such a test belongs on `pg_conn_module_schema`)."""
    try:
        conn.execute(f"ROLLBACK TO SAVEPOINT {savepoint}")
        conn.execute(f"RELEASE SAVEPOINT {savepoint}")
    except psycopg.Error as exc:
        if not conn.closed:
            conn.rollback()
        raise RuntimeError(f"pg_conn teardown: savepoint {savepoint} could not be rolled back ({type(exc).__name__}: {str(exc).splitlines()[0][:160]}); "
                           "the code under test probably committed or rolled back the shared connection -- use pg_conn_module_schema for it. "
                           "The shared connection was rolled back, so the following tests are not affected.") from exc


def _private_schema_first(conn: "psycopg.Connection") -> str:
    """FND-0400 (the deadlock of the receipt of 2026-11-15): tests that use the shared `pg_conn` create tables with UNQUALIFIED names (`CREATE TABLE fund_master ...`), and the concurrent shards of a sharded
    run (`run_pg_tests.py --shards`) share ONE database, so every shard created the same names in the same default schema. The catalog's unique index on (type name, schema) then makes one shard wait for the
    other's uncommitted CREATE and, with the creates in a different order, deadlock (`DeadlockDetected` in `pg_type_typname_nsp_index`, a test that passes alone). Each TEST now creates its own uniquely named
    schema and puts it FIRST in its `search_path`: an unqualified CREATE lands in the private schema and cannot collide with another process, while everything that already exists keeps resolving through the
    previous path (it stays behind the private schema). It runs INSIDE the test's savepoint, so the schema and the SET are undone by the same ROLLBACK TO SAVEPOINT that discards the test's tables: nothing is
    left behind, and the sibling fixture `pg_conn_module_schema`, which rolls the shared connection back and resets its search_path, cannot erase it for a later test. Returns the schema name."""
    schema = f"pgtest_s_{os.getpid()}_{uuid.uuid4().hex[:8]}"
    previous = conn.execute("SHOW search_path").fetchone()[0]
    conn.execute(f'CREATE SCHEMA "{schema}"')
    conn.execute(f'SET search_path = "{schema}", {previous}')
    return schema


@pytest.fixture()
def pg_conn(pg_session_conn: "psycopg.Connection") -> Iterator["psycopg.Connection"]:
    """DEFAULT fixture for PG-backed tests. Wraps the test in an explicit SAVEPOINT that is always
    rolled back at teardown — costs microseconds, not a schema create/drop, and keeps a large
    suite fast against one shared session connection (plan §5a "CI execution times"). The test is
    free to CREATE TABLE / INSERT / etc. as if it owned a fresh database; none of it survives
    teardown, whether the test passes, fails, or raises.

    Implementation note: this uses plain `SAVEPOINT`/`ROLLBACK TO SAVEPOINT` SQL rather than
    psycopg3's `conn.transaction()` context manager, because that context manager COMMITS
    (releases) the savepoint on a clean exit and only rolls back on an exception — the opposite of
    what a test fixture needs (always discard, regardless of outcome). `pg_session_conn` is opened
    with `autocommit=False`, so psycopg3 implicitly begins the enclosing transaction on the first
    statement below; no explicit `BEGIN` is needed.

    Known limitation, stated plainly rather than hidden: if the code under test itself calls
    `conn.commit()` or `conn.rollback()` (plausible for code ported from SQLite, where each test
    previously owned a full private connection), that commits/rolls back the OUTER session
    transaction too, not just this savepoint — breaking isolation between tests sharing
    `pg_session_conn`. If a ported test needs to exercise commit/rollback behavior itself, it
    belongs on `pg_conn_module_schema` instead, not here.
    """
    conn = pg_session_conn
    heal_session_conn(conn)                          # FND-0400: never start inside an aborted transaction
    savepoint = f"pytest_sp_{uuid.uuid4().hex[:8]}"
    conn.execute(f"SAVEPOINT {savepoint}")
    try:
        _private_schema_first(conn)                  # FND-0400: unqualified CREATE TABLE of a test cannot collide with another shard
        yield conn
    finally:
        close_savepoint(conn, savepoint)             # FND-0400: a lost savepoint rolls the connection back and reports THIS test


@pytest.fixture()
def pg_conn_module_schema(pg_session_conn: "psycopg.Connection", request: pytest.FixtureRequest) -> Iterator[str]:
    """For the small subset of tests needing commit-visible/autocommit-required behavior that
    cannot run inside a savepoint-that-always-rolls-back (§module docstring). Creates one fresh,
    uniquely-named schema per TEST (named after the module for readability, but the fixture is
    `@pytest.fixture()` with no `scope=` — function-scoped, i.e. per test, not per file), so
    parallel test runs (pytest-xdist) never collide, and drops it again at that test's teardown.

    **Corrected 2026-09-20** — an earlier version of this docstring claimed "one schema per test
    MODULE (not per test — the cost is paid once per file)", implying `scope="module"`. That was
    never true of the code (no `scope=` kwarg was ever set) and, checked directly against the 17
    test files that use this fixture before "fixing" it to match: making it genuinely module-scoped
    would break every multi-test file among them (`test_fund_family_builder_pg.py`,
    `test_normalize_db_casing_v20_pg.py`, `test_p1_db_harvest_pg.py`, `test_p1_kiid_sync_pg.py`) —
    each test calls `CREATE TABLE` unconditionally, expecting an empty schema, which a shared
    module-scoped schema would not provide past the first test. Per-test `CREATE SCHEMA`/
    `DROP SCHEMA` costs low milliseconds at this suite's size (confirmed: the full smoke suite,
    including this fixture, runs in well under a second) — not worth the correctness risk of
    changing it to match a docstring that was wrong, so the docstring was fixed instead.

    Returns the schema name (a string) — the test is responsible for `CREATE TABLE <schema>.foo`
    or issuing `SET search_path` itself; this fixture only owns the schema's lifecycle.

    Found live 2026-09-20 (first real use of this fixture — previously "reviewed but unproven"):
    psycopg3 refuses to toggle `autocommit` while the connection is mid-transaction
    (ProgrammingError: "can't change 'autocommit' now: connection in transaction status INTRANS").
    A `pg_conn`-based test that ran earlier in the same session leaves `pg_session_conn` in exactly
    that state — `ROLLBACK TO SAVEPOINT` + `RELEASE SAVEPOINT` clears the savepoint but does not
    end the outer transaction psycopg3 opened implicitly on that connection's first statement. The
    `conn.rollback()` below closes that (by then necessarily empty) outer transaction cleanly
    before flipping to autocommit — safe regardless of whether a prior test ran, and root-causing
    the actual state-precondition this fixture needs rather than relying on test execution order."""
    conn = pg_session_conn
    schema = f"test_{request.module.__name__.rsplit('.', 1)[-1]}_{uuid.uuid4().hex[:8]}"
    conn.rollback()
    conn.autocommit = True
    try:
        conn.execute(f"CREATE SCHEMA {schema}")
        yield schema
    finally:
        # Found live 2026-09-20 (fund_family_builder.py's PG tests, first module to run
        # alongside other PG-backed test files in one session): a test typically does
        # `conn.execute(f"SET search_path = {schema}")` to use this schema unqualified — that
        # SETs it on `pg_session_conn` itself, which is SESSION-scoped and shared across every
        # test module. Left unreset, the next module's tests (even ones using the unrelated
        # `pg_conn` SAVEPOINT fixture) inherit a search_path pointing at a schema this fixture
        # just dropped, failing with "no schema has been selected to create in". Resetting here
        # closes the leak at its owning fixture rather than requiring every module-schema test
        # to remember to reset it.
        conn.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE")
        conn.execute("SET search_path = DEFAULT")
        conn.autocommit = False


@pytest.fixture()
def pg_app_conn(pg_conn: "psycopg.Connection") -> "psycopg.Connection":
    """`pg_conn` with the application's search_path (gold, silver, bronze, control, public), so
    unqualified production SQL resolves against the REAL DDL the hermetic runner loads (db/pg/*.sql)
    — the same tables, constraints and defaults the live database has. The SET is transactional, so
    it is undone with the test's SAVEPOINT. Use this to port the old `:memory:` SQLite tests that
    built their own toy schema (SQLite retirement, FND-0102)."""
    pg_conn.execute("SET search_path = gold, silver, bronze, control, public")
    return pg_conn


_DDL_DIR = Path(__file__).resolve().parents[2] / "db" / "pg"
_DDL_FILES = ("00_roles_schemas", "10_bronze", "20_silver", "30_gold", "35_control", "40_matviews")
_FRESH_DB_DDL_LOCK = 4980434                     # pg_advisory_lock key of the fresh-database DDL load (a constant no other code uses)


@pytest.fixture()
def pg_fresh_db(monkeypatch) -> Iterator["psycopg.Connection"]:
    """A whole database of its own, built from the real db/pg DDL and dropped at teardown, for a test that runs a pipeline end to end: the pipeline opens its own connections and commits, so neither a savepoint nor
    a private schema isolates it. FONDOS_PG_DSN points at it for the test and the backlog and owner DSNs are removed, so nothing the code opens can reach another database. Yields an autocommit connection with the
    application's search_path, for the seeds and the checks."""
    from psycopg.conninfo import conninfo_to_dict, make_conninfo
    dsn = _require_pg()
    name = f"fondos_e2e_{uuid.uuid4().hex[:10]}"
    with psycopg.connect(dsn, autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{name}"')
    own_dsn = make_conninfo(**{**conninfo_to_dict(dsn), "dbname": name})
    conn = None
    try:
        # The DDL creates and grants ROLES, which are cluster-wide: two shards loading it at once fail with "tuple concurrently updated" (receipts of 2026-12-20,
        # a test that passes alone). A session advisory lock on the shared admin database (advisory locks are per database) serialises the loads only.
        with psycopg.connect(dsn, autocommit=True) as gate, psycopg.connect(own_dsn, autocommit=True) as ddl:
            gate.execute("SELECT pg_advisory_lock(%s)", (_FRESH_DB_DDL_LOCK,))
            try:
                for stem in _DDL_FILES:
                    ddl.execute((_DDL_DIR / f"{stem}.sql").read_text(encoding="utf-8"))
            finally:
                gate.execute("SELECT pg_advisory_unlock(%s)", (_FRESH_DB_DDL_LOCK,))
        monkeypatch.setenv("FONDOS_PG_DSN", own_dsn)
        monkeypatch.setenv("FONDOS_DB_BACKEND", "postgres")
        for var in ("FONDOS_BACKLOG_PG_DSN", "FONDOS_BACKLOG_PG_DSN_AGENT", "FONDOS_BACKLOG_PG_DSN_HUMAN", "FONDOS_PG_DSN_OWNER"):
            monkeypatch.delenv(var, raising=False)
        conn = psycopg.connect(own_dsn, autocommit=True)
        conn.execute("SET search_path = gold, silver, bronze, control, public")
        yield conn
    finally:
        if conn is not None and not conn.closed:
            conn.close()
        with psycopg.connect(dsn, autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
