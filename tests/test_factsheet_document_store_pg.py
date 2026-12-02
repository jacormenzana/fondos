# -*- coding: utf-8 -*-
"""PG tests of the factsheet document store DDL (FND-0475 S1b): scripts/mig/fondos/migrate_factsheet_document_store.py and the two marked blocks in
db/pg/10_bronze.sql and db/pg/35_control.sql. Hermetic (run_pg_tests.py); each test runs in the rolled-back pg_conn transaction."""
import importlib.util
import sys
from pathlib import Path

import psycopg
import pytest

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

_spec = importlib.util.spec_from_file_location("migrate_factsheet_document_store",
                                               _ROOT / "scripts" / "mig" / "fondos" / "migrate_factsheet_document_store.py")
mig = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mig)

SHA = "a" * 64


def test_both_blocks_create_their_tables_and_grants_idempotently(pg_conn):
    pg_conn.execute("DROP TABLE IF EXISTS bronze.fund_factsheet_text")     # the live server's shape before the owner applies it
    pg_conn.execute("DROP TABLE IF EXISTS control.factsheet_sources")
    ddls = mig.statements()
    mig.migrate(pg_conn, ddls)
    mig.migrate(pg_conn, ddls)                                              # idempotent
    for table, _ in ddls:
        assert mig.table_exists(pg_conn, table) and mig.grant_problems(pg_conn, table) == []


def test_text_rows_are_content_addressed_and_as_of_may_be_null(pg_conn):
    ins = ("INSERT INTO bronze.fund_factsheet_text (isin, distributor, pdf_sha256, as_of, downloaded_at, page_count, text_fast, text_layout, extractor_version)"
           " VALUES (%s, 'DB', %s, %s, now(), 4, '[\"p0\"]', '{\"0\": \"p0\"}', 'v1')")
    pg_conn.execute(ins, ("LU0000000001", SHA, None))                     # an unreadable date never blocks the raw text
    pg_conn.execute(ins, ("LU0000000001", "b" * 64, "2026-11-11"))       # a republished PDF of the same date is a new row
    assert pg_conn.execute("SELECT count(*) FROM bronze.fund_factsheet_text").fetchone()[0] == 2
    with pytest.raises(psycopg.errors.CheckViolation):
        with pg_conn.transaction():
            pg_conn.execute(ins, ("LU0000000001", "NOT-A-SHA", None))


def test_the_state_vocabulary_is_closed(pg_conn):
    ins = "INSERT INTO control.factsheet_sources (isin, distributor, status) VALUES ('LU0000000001', 'DB', %s)"
    pg_conn.execute(ins, ("OK",))
    with pytest.raises(psycopg.errors.CheckViolation):
        with pg_conn.transaction():
            pg_conn.execute("INSERT INTO control.factsheet_sources (isin, distributor, status) VALUES ('LU0000000002', 'DB', 'CACHED')")
