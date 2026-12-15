# -*- coding: utf-8 -*-
"""FND-0500: silver.fund_universe_exit on a real Postgres. The block `fund_universe_exit` of db/pg/20_silver.sql is loaded by the hermetic container with the
rest of the file; the migration test drops the table to rehearse the live server's shape. pg_conn is a rolled-back SAVEPOINT connection: nothing persists.
Run: python scripts/gov/delivery/run_pg_tests.py -- tests/test_fund_universe_exit.py tests/test_fund_universe_exit_pg.py
"""
import importlib.util
import sys
from pathlib import Path

import psycopg
import pytest

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

_spec = importlib.util.spec_from_file_location("migrate_fund_universe_exit", _ROOT / "scripts" / "mig" / "fondos" / "migrate_fund_universe_exit.py")
mig = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mig)

A = "LU0000000001"
INSERT = ("INSERT INTO silver.fund_universe_exit (isin, event, event_date, last_nav_date, reason, evidence_source, backfilled) "
          "VALUES (%s, %s, %s, %s, %s, %s, %s)")


def _refused(conn, sql, params, error):
    conn.execute("SAVEPOINT t")
    with pytest.raises(error):
        conn.execute(sql, params)
    conn.execute("ROLLBACK TO SAVEPOINT t")


def test_migration_block_creates_the_table_and_its_grants_idempotently(pg_conn):
    pg_conn.execute("DROP TABLE silver.fund_universe_exit CASCADE")       # the live server's shape before the owner applies it
    assert not mig.table_exists(pg_conn)
    block = mig.ddl_block(mig.DDL_FILE.read_text(encoding="utf-8"))
    mig.migrate(pg_conn, block)
    mig.migrate(pg_conn, block)                                            # idempotent
    assert mig.table_exists(pg_conn) and mig.grant_gaps(pg_conn) == []


def test_an_exit_and_a_return_keep_the_history(pg_conn):
    pg_conn.execute(INSERT, (A, "EXIT", "2026-07-01", "2026-06-30", "NAV_QUARANTINE", "control.nav_sources", False))
    pg_conn.execute(INSERT, (A, "RETURN", "2026-09-01", "2026-08-31", None, "control.nav_sources", False))
    rows = pg_conn.execute("SELECT event, reason FROM silver.fund_universe_exit WHERE isin = %s ORDER BY event_date", (A,)).fetchall()
    assert [tuple(r) for r in rows] == [("EXIT", "NAV_QUARANTINE"), ("RETURN", None)]


def test_the_domain_is_enforced(pg_conn):
    _refused(pg_conn, INSERT, (A, "EXIT", "2026-07-01", None, "SUSPENDED", "x", False), psycopg.errors.CheckViolation)   # not in the owner's list
    _refused(pg_conn, INSERT, (A, "EXIT", "2026-07-01", None, None, "x", False), psycopg.errors.CheckViolation)          # an exit needs a reason
    _refused(pg_conn, INSERT, (A, "RETURN", "2026-07-01", None, "UNKNOWN", "x", False), psycopg.errors.CheckViolation)   # a return has none
    _refused(pg_conn, INSERT, (A, "LEFT", "2026-07-01", None, "UNKNOWN", "x", False), psycopg.errors.CheckViolation)
    pg_conn.execute(INSERT, (A, "EXIT", "2026-07-01", None, "UNKNOWN", "backfill", True))                               # UNKNOWN is valid
    _refused(pg_conn, INSERT, (A, "EXIT", "2026-07-01", None, "UNKNOWN", "backfill", True), psycopg.errors.UniqueViolation)


def test_the_pipeline_role_can_insert_but_never_rewrite(pg_conn):
    if pg_conn.execute("SELECT 1 FROM pg_roles WHERE rolname = 'fondos_app'").fetchone() is None:
        pytest.skip("no fondos_app role on this server")
    pg_conn.execute("SAVEPOINT r")
    pg_conn.execute("SET LOCAL ROLE fondos_app")
    pg_conn.execute(INSERT, (A, "EXIT", "2026-07-01", None, "UNKNOWN", "x", False))                                     # the identity needs no sequence grant
    _refused(pg_conn, "UPDATE silver.fund_universe_exit SET reason = 'MERGED' WHERE isin = %s", (A,), psycopg.errors.InsufficientPrivilege)
    _refused(pg_conn, "DELETE FROM silver.fund_universe_exit WHERE isin = %s", (A,), psycopg.errors.InsufficientPrivilege)
    pg_conn.execute("ROLLBACK TO SAVEPOINT r")
