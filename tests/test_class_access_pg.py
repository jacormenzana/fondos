# -*- coding: utf-8 -*-
"""FND-0475 S2: silver.fund_distributor_terms and shared/class_access.load_latest_terms on a real Postgres.

The block `fund_distributor_terms` of db/pg/20_silver.sql is loaded by the hermetic container with the rest of the file; the migration test drops the
table to rehearse the live server's shape. pg_conn is a rolled-back SAVEPOINT connection: nothing persists.
Run: python scripts/gov/delivery/run_pg_tests.py -- tests/test_class_access_pg.py
"""
import importlib.util
import sys
from pathlib import Path

import psycopg
import pytest

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from shared import class_access as ca  # noqa: E402

_spec = importlib.util.spec_from_file_location("migrate_fund_distributor_terms", _ROOT / "scripts" / "mig" / "fondos" / "migrate_fund_distributor_terms.py")
mig = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mig)

A, B, C = "LU0000000001", "LU0000000002", "LU0000000003"


def _put(conn, isin, as_of, min_initial, *, distributor="DB", seen="2026-12-01 10:00+00", src="own_row", status="ok"):
    conn.execute(
        "INSERT INTO silver.fund_distributor_terms (isin, distributor, as_of, as_of_source, min_initial, min_ccy, min_source, parse_status, doc_lang, last_seen_at)"
        " VALUES (%s, %s, %s, 'printed', %s, 'EUR', %s, %s, 'EN', %s)", (isin, distributor, as_of, min_initial, src, status, seen))


def test_latest_terms_gives_one_row_per_isin(pg_conn):
    _put(pg_conn, A, "2026-10-31", 100_000.0)
    _put(pg_conn, A, "2026-11-30", 1_000.0)                       # the newer document wins
    _put(pg_conn, B, "2026-11-30", None, src="conflict", status="min_unknown")
    got = ca.load_latest_terms(pg_conn)
    assert set(got) == {A, B}
    assert got[A]["min_initial"] == 1_000.0 and str(got[A]["as_of"]) == "2026-11-30"
    assert got[B]["min_initial"] is None and got[B]["min_source"] == "conflict"
    assert ca.load_latest_terms(pg_conn, distributor="DB") == got


def test_unknown_distributor_and_bad_vocabulary_are_refused(pg_conn):
    for kwargs in ({"distributor": "XX"}, {"src": "guess"}, {"status": "fine"}):
        pg_conn.execute("SAVEPOINT bad")
        with pytest.raises(psycopg.errors.CheckViolation):
            _put(pg_conn, C, "2026-11-30", 0.0, **kwargs)
        pg_conn.execute("ROLLBACK TO SAVEPOINT bad")
    pg_conn.execute("SAVEPOINT neg")
    with pytest.raises(psycopg.errors.CheckViolation):
        _put(pg_conn, C, "2026-11-30", -1.0)
    pg_conn.execute("ROLLBACK TO SAVEPOINT neg")
    assert ca.load_latest_terms(pg_conn) == {}


def test_same_document_date_is_one_row(pg_conn):
    _put(pg_conn, A, "2026-11-30", 1_000.0)
    pg_conn.execute("SAVEPOINT dup")
    with pytest.raises(psycopg.errors.UniqueViolation):
        _put(pg_conn, A, "2026-11-30", 2_000.0)
    pg_conn.execute("ROLLBACK TO SAVEPOINT dup")


def test_migration_block_creates_the_table_and_grants_idempotently(pg_conn):
    pg_conn.execute("DROP TABLE silver.fund_distributor_terms CASCADE")    # the live server's shape before the owner applies it
    assert not ca.terms_table_present(pg_conn)
    block = mig.ddl_block(mig.DDL_FILE.read_text(encoding="utf-8"))
    mig.migrate(pg_conn, block)
    mig.migrate(pg_conn, block)                                    # idempotent
    assert ca.terms_table_present(pg_conn) and mig.missing_grants(pg_conn) == []
    _put(pg_conn, A, "2026-11-30", 0.0)
    assert list(ca.load_latest_terms(pg_conn)) == [A]
