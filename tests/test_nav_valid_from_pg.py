# -*- coding: utf-8 -*-
"""FND-0517 S2: silver.fund_nav_valid_from, its append-only history and the two NAV views on a real Postgres. The block `fund_nav_valid_from` of
db/pg/20_silver.sql is loaded by the hermetic container with the rest of the file; the migration tests drop the objects to rehearse the live server's
shape. pg_conn is a rolled-back SAVEPOINT connection: nothing persists. The precedent is tests/test_fund_universe_exit_pg.py (FND-0500).
Run: python scripts/gov/delivery/run_pg_tests.py -- tests/test_nav_valid_from_pg.py
"""
import importlib.util
import sys
from pathlib import Path

import psycopg
import pytest

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))
if str(_ROOT / "scripts" / "mig" / "fondos") not in sys.path:
    sys.path.insert(0, str(_ROOT / "scripts" / "mig" / "fondos"))

_spec = importlib.util.spec_from_file_location("migrate_nav_valid_from", _ROOT / "scripts" / "mig" / "fondos" / "migrate_nav_valid_from.py")
mig = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mig)
from migrate_fund_distributor_terms import ddl_block  # noqa: E402  (the shared block reader, as the script's main() uses it)

STATEMENT = ddl_block(mig.DDL_FILE.read_text(encoding="utf-8"), mig.BLOCK, f"CREATE TABLE IF NOT EXISTS {mig.TABLE} (")
EXPECTED = mig.expected_definition(STATEMENT)
A = "LU0000000517"
CURRENT = ("INSERT INTO silver.fund_nav_valid_from (isin, state, basis, valid_from, first_nav, rule_version, decided_by) "
           "VALUES (%s, %s, %s, %s, %s, 'test', 'test')")
HISTORY = ("INSERT INTO silver.fund_nav_valid_from_history (isin, action, state, basis, valid_from, first_nav, rule_version, decided_at, decided_by, "
           "prior_state, prior_basis, prior_valid_from, prior_rule_version, recorded_by) "
           "VALUES (%s, %s, %s, %s, %s, '2004-05-28', 'test', now(), 'test', %s, %s, %s, %s, 'test')")
WRITES = ("INSERT", "UPDATE", "DELETE")


def _refused(conn, sql, params, error):
    conn.execute("SAVEPOINT t")
    with pytest.raises(error):
        conn.execute(sql, params)
    conn.execute("ROLLBACK TO SAVEPOINT t")


def _role(conn, name):
    return conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (name,)).fetchone() is not None


def _priv(conn, role, rel, p):
    return conn.execute("SELECT has_table_privilege(%s, %s, %s)", (role, rel, p)).fetchone()[0]


def _fund(conn, isin=A):
    conn.execute("INSERT INTO silver.fund_master (isin, fund_name, fund_nature, heuristic_block, heuristic_core, in_current_universe)"
                 " VALUES (%s, %s, 'Renta Variable', 'renta_variable', 0, 1)", (isin, f"fund {isin}"))


def _drop_all(conn):
    for view in mig.VIEWS:
        conn.execute(f"DROP VIEW {view}")
    conn.execute(f"DROP TABLE {mig.HISTORY}, {mig.TABLE}")


# --- (f) the migration and its helper checks -------------------------------------------------------------------------------

def test_the_block_matches_the_live_definition_and_holds_every_grant(pg_conn):
    assert all(mig.present(pg_conn).values())
    assert mig.definition_gaps(pg_conn, EXPECTED) == []
    assert mig.missing_grants(pg_conn) == []
    assert mig.forbidden_grants(pg_conn) == []


def test_migration_creates_everything_idempotently_and_revokes_inherited_writes(pg_conn):
    _drop_all(pg_conn)                                                     # the live server's shape before the owner applies it
    assert not any(mig.present(pg_conn).values())
    mig.migrate(pg_conn, STATEMENT, EXPECTED)
    if _role(pg_conn, "fondos_app"):                                       # what the schema's default privileges (or a re-run of 00_roles) would give
        pg_conn.execute(f"GRANT UPDATE, DELETE, TRUNCATE ON {mig.HISTORY} TO fondos_app")
        pg_conn.execute(f"GRANT INSERT, UPDATE, DELETE ON {', '.join(mig.VIEWS)} TO fondos_app")
        assert mig.forbidden_grants(pg_conn)
    mig.migrate(pg_conn, STATEMENT, EXPECTED)                              # idempotent, and its REVOKEs clear them
    assert all(mig.present(pg_conn).values())
    assert mig.definition_gaps(pg_conn, EXPECTED) == [] and mig.missing_grants(pg_conn) == [] and mig.forbidden_grants(pg_conn) == []


def test_forbidden_grants_names_each_write_privilege_held(pg_conn):
    if not _role(pg_conn, "fondos_app"):
        pytest.skip("no fondos_app role on this server")
    pg_conn.execute(f"GRANT UPDATE ON {mig.HISTORY} TO fondos_app")
    pg_conn.execute(f"GRANT INSERT ON {mig.VIEWS[0]} TO fondos_app")
    assert sorted(mig.forbidden_grants(pg_conn)) == sorted([f"{mig.HISTORY} fondos_app:UPDATE", f"{mig.VIEWS[0]} fondos_app:INSERT"])


def test_definition_gaps_reports_an_older_table_and_migrate_refuses_it(pg_conn):
    pg_conn.execute(f"ALTER TABLE {mig.TABLE} DROP CONSTRAINT fund_nav_valid_from_basis_check, "
                    "ADD CONSTRAINT old_basis CHECK (basis IN ('KIID_CLASS_LAUNCH', 'DATE_DISAGREES'))")
    pg_conn.execute(f"ALTER TABLE {mig.HISTORY} ADD COLUMN stray text")
    gaps = mig.definition_gaps(pg_conn, EXPECTED)
    assert any(g.startswith(f"{mig.TABLE} basis CHECK") for g in gaps)
    assert any(g.startswith(f"{mig.HISTORY} columns") for g in gaps)
    assert len(gaps) == 2
    with pytest.raises(RuntimeError, match="definition differs"):
        mig.migrate(pg_conn, STATEMENT, EXPECTED)                          # IF NOT EXISTS keeps the old table: never reported as applied


def test_expected_definition_reads_both_tables_from_the_block():
    cols, bases = EXPECTED[mig.TABLE]
    hcols, hbases = EXPECTED[mig.HISTORY]
    assert cols[0] == "isin" and len(cols) == 12 and hcols[0] == "history_id" and len(hcols) == 20
    assert bases == hbases and "KIID_FACTSHEET_CONFLICT" in bases and len(bases) == 6


# --- (a) to (c) privileges ------------------------------------------------------------------------------------------------

def test_the_pipeline_role_appends_history_but_never_rewrites_it(pg_conn):
    if not _role(pg_conn, "fondos_app"):
        pytest.skip("no fondos_app role on this server")
    pg_conn.execute("SAVEPOINT r")
    pg_conn.execute("SET LOCAL ROLE fondos_app")
    pg_conn.execute(HISTORY, (A, "INSERT", "FLAG", "ISIN_VINTAGE_ONLY", None, None, None, None, None))   # the identity needs no sequence grant
    assert pg_conn.execute(f"SELECT count(*) FROM {mig.HISTORY} WHERE isin = %s", (A,)).fetchone()[0] == 1
    _refused(pg_conn, f"UPDATE {mig.HISTORY} SET state = 'REVIEW' WHERE isin = %s", (A,), psycopg.errors.InsufficientPrivilege)
    _refused(pg_conn, f"DELETE FROM {mig.HISTORY} WHERE isin = %s", (A,), psycopg.errors.InsufficientPrivilege)
    _refused(pg_conn, f"TRUNCATE {mig.HISTORY}", None, psycopg.errors.InsufficientPrivilege)
    pg_conn.execute("ROLLBACK TO SAVEPOINT r")


def test_the_pipeline_role_reads_the_views_only_and_writes_the_current_table(pg_conn):
    if not _role(pg_conn, "fondos_app"):
        pytest.skip("no fondos_app role on this server")
    for view in mig.VIEWS:
        assert _priv(pg_conn, "fondos_app", view, "SELECT")
        assert not any(_priv(pg_conn, "fondos_app", view, p) for p in WRITES), view
    assert all(_priv(pg_conn, "fondos_app", mig.TABLE, p) for p in ("SELECT",) + WRITES)
    assert _priv(pg_conn, "fondos_app", mig.HISTORY, "SELECT") and _priv(pg_conn, "fondos_app", mig.HISTORY, "INSERT")
    assert not any(_priv(pg_conn, "fondos_app", mig.HISTORY, p) for p in ("UPDATE", "DELETE", "TRUNCATE"))


@pytest.mark.parametrize("reader", ["superset_ro", "fondos_ro"])
def test_the_readers_hold_select_only(pg_conn, reader):
    if not _role(pg_conn, reader):
        pytest.skip(f"no {reader} role on this server")
    for rel in mig.TABLES + mig.VIEWS:
        assert _priv(pg_conn, reader, rel, "SELECT"), rel
        assert not any(_priv(pg_conn, reader, rel, p) for p in WRITES + ("TRUNCATE",)), rel


# --- (d) the fund_master link and (e) the CHECKs ----------------------------------------------------------------------------

def test_a_fund_with_a_decision_cannot_be_deleted(pg_conn):
    (deltype,) = pg_conn.execute("SELECT confdeltype FROM pg_constraint WHERE conrelid = %s::regclass AND contype = 'f'", (mig.TABLE,)).fetchone()
    assert deltype == "r"                                                  # ON DELETE RESTRICT
    _fund(pg_conn)
    pg_conn.execute(CURRENT, (A, "FLAG", "ISIN_VINTAGE_ONLY", None, "2004-05-28"))
    _refused(pg_conn, "DELETE FROM silver.fund_master WHERE isin = %s", (A,), psycopg.errors.IntegrityError)
    _refused(pg_conn, CURRENT, ("LU0000000999", "FLAG", "ISIN_VINTAGE_ONLY", None, "2004-05-28"), psycopg.errors.ForeignKeyViolation)


def test_a_factsheet_conflict_is_review_only_in_both_tables(pg_conn):
    _fund(pg_conn)
    _refused(pg_conn, CURRENT, (A, "CUT", "KIID_FACTSHEET_CONFLICT", "2006-03-24", "2004-05-28"), psycopg.errors.CheckViolation)
    _refused(pg_conn, CURRENT, (A, "FLAG", "KIID_FACTSHEET_CONFLICT", None, "2004-05-28"), psycopg.errors.CheckViolation)
    pg_conn.execute(CURRENT, (A, "REVIEW", "KIID_FACTSHEET_CONFLICT", None, "2004-05-28"))
    _refused(pg_conn, HISTORY, (A, "INSERT", "CUT", "KIID_FACTSHEET_CONFLICT", "2006-03-24", None, None, None, None), psycopg.errors.CheckViolation)
    _refused(pg_conn, HISTORY, (A, "UPDATE", "REVIEW", "DATE_DISAGREES", None, "CUT", "KIID_FACTSHEET_CONFLICT", "2006-03-24", "old"),
             psycopg.errors.CheckViolation)                               # the replaced decision obeys the same rule
    pg_conn.execute(HISTORY, (A, "INSERT", "REVIEW", "KIID_FACTSHEET_CONFLICT", None, None, None, None, None))


@pytest.mark.parametrize("row", [
    ("INSERT", "FLAG", "ISIN_VINTAGE_ONLY", None, "REVIEW", "DATE_DISAGREES", None, "old"),     # an INSERT names no replaced decision
    ("INSERT", "FLAG", "ISIN_VINTAGE_ONLY", None, None, None, "2006-03-24", None),             # not even a stray prior date
    ("DELETE", "FLAG", "ISIN_VINTAGE_ONLY", None, None, "DATE_DISAGREES", None, None),         # nor a DELETE
    ("DELETE", "FLAG", "ISIN_VINTAGE_ONLY", None, None, None, None, "old"),
    ("UPDATE", "FLAG", "ISIN_VINTAGE_ONLY", None, None, None, None, None),                     # an UPDATE names it
    ("UPDATE", "FLAG", "ISIN_VINTAGE_ONLY", None, "CUT", "FACTSHEET_CORROBORATED", None, "old"),            # a replaced CUT keeps its date
    ("UPDATE", "FLAG", "ISIN_VINTAGE_ONLY", None, "REVIEW", "DATE_DISAGREES", "2006-03-24", "old"),         # only a CUT has one
    ("UPDATE", "FLAG", "ISIN_VINTAGE_ONLY", None, "REVIEW", None, None, "old"),
    ("UPDATE", "FLAG", "ISIN_VINTAGE_ONLY", None, "REVIEW", "DATE_DISAGREES", None, None),
    ("UPDATE", "CUT", "FACTSHEET_CORROBORATED", None, "FLAG", "ISIN_VINTAGE_ONLY", None, "old"),            # a CUT snapshot needs its date
])
def test_prior_on_update_refuses_an_inconsistent_history_row(pg_conn, row):
    _refused(pg_conn, HISTORY, (A,) + row, psycopg.errors.CheckViolation)


def test_consistent_history_rows_are_accepted(pg_conn):
    pg_conn.execute(HISTORY, (A, "INSERT", "FLAG", "ISIN_VINTAGE_ONLY", None, None, None, None, None))
    pg_conn.execute(HISTORY, (A, "UPDATE", "CUT", "FACTSHEET_CORROBORATED", "2006-03-24", "FLAG", "ISIN_VINTAGE_ONLY", None, "old"))
    pg_conn.execute(HISTORY, (A, "UPDATE", "REVIEW", "DATE_DISAGREES", None, "CUT", "FACTSHEET_CORROBORATED", "2006-03-24", "old"))
    pg_conn.execute(HISTORY, (A, "DELETE", "REVIEW", "DATE_DISAGREES", None, None, None, None, None))
    rows = pg_conn.execute(f"SELECT action FROM {mig.HISTORY} WHERE isin = %s ORDER BY history_id", (A,)).fetchall()
    assert [r[0] for r in rows] == ["INSERT", "UPDATE", "UPDATE", "DELETE"]


# --- the views apply CUT rows only ------------------------------------------------------------------------------------------

def test_the_monthly_view_cuts_only_on_a_cut_row(pg_conn):
    _fund(pg_conn)
    for d in ("2004-05-31", "2006-02-28", "2006-03-31"):
        pg_conn.execute("INSERT INTO bronze.fund_nav_monthly (isin, date, nav) VALUES (%s, %s, 10.0)", (A, d))
    count = f"SELECT count(*) FROM {mig.VIEWS[0]} WHERE isin = %s"
    assert pg_conn.execute(count, (A,)).fetchone()[0] == 3                 # no decision: the raw series stands
    pg_conn.execute(CURRENT, (A, "REVIEW", "KIID_FACTSHEET_CONFLICT", None, "2004-05-31"))
    assert pg_conn.execute(count, (A,)).fetchone()[0] == 3                 # REVIEW cuts nothing
    pg_conn.execute("UPDATE silver.fund_nav_valid_from SET state = 'CUT', basis = 'KIID_CLASS_LAUNCH', valid_from = '2006-03-24' WHERE isin = %s", (A,))
    assert pg_conn.execute(count, (A,)).fetchone()[0] == 1
    assert pg_conn.execute("SELECT count(*) FROM bronze.fund_nav_monthly WHERE isin = %s", (A,)).fetchone()[0] == 3   # bronze untouched
