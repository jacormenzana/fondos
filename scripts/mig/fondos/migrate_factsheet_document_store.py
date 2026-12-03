#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
migrate_factsheet_document_store.py -- FND-0475 S1b: create bronze.fund_factsheet_text and control.factsheet_sources (the factsheet document store).

    python scripts/mig/fondos/migrate_factsheet_document_store.py            # DRY RUN: read-only, reports which table exists, prints the DDL
    python scripts/mig/fondos/migrate_factsheet_document_store.py --apply    # runs both blocks in ONE transaction, then verifies tables and grants

The DDL is NOT duplicated here: the blocks between `-- BEGIN fund_factsheet_text` / `-- END fund_factsheet_text` of db/pg/10_bronze.sql and
`-- BEGIN factsheet_sources` / `-- END factsheet_sources` of db/pg/35_control.sql are the single source (P#11); the hermetic test database is built
from the same files. Both blocks are idempotent (IF NOT EXISTS, GRANT).

Additive: two new empty tables, no backfill here. Until they exist, p1_factsheet_sync.py keeps its Slice A behaviour (it says so in its log); the
first `p1_factsheet_sync.py --reparse-local` after --apply fills both from the disk copies (about 18 min, no HTTP).
ROLLBACK: the tables are harmless and may stay; never DROP them while code that writes them is deployed.
Grants: fondos_app DML, fondos_ro SELECT; never superset_ro (BI stays off bronze and control, db/pg/00_roles_schemas.sql).

Runs with FONDOS_PG_DSN_OWNER (DDL needs the owner role) on the database named by FONDOS_PG_DSN. Never prints a DSN.
Exit codes: 0 ok (or dry run / already applied), 1 apply failed (rolled back), 2 usage or connection error, 3 refused (a cycle appears to be running).
run_blocks() is the same runner for any set of marked table blocks: migrate_factsheet_fields.py (FND-0476) calls it with its own tables and grants.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts" / "mig" / "fondos"))
from migrate_fund_distributor_terms import LOCK_TIMEOUT, ddl_block  # noqa: E402

TABLES = (  # (table, DDL file, block)
    ("bronze.fund_factsheet_text", ROOT / "db" / "pg" / "10_bronze.sql", "fund_factsheet_text"),
    ("control.factsheet_sources", ROOT / "db" / "pg" / "35_control.sql", "factsheet_sources"),
)
GRANTEES = {"fondos_app": ("SELECT", "INSERT", "UPDATE", "DELETE"), "fondos_ro": ("SELECT",)}
NEVER = ("superset_ro",)
RC_OK, RC_FAILED, RC_USAGE, RC_REFUSED = 0, 1, 2, 3


def statements(tables: tuple = TABLES) -> list:
    """[(table, DDL)] read from the marked blocks. Raises when a block is missing, repeated or no longer creates its table."""
    return [(t, ddl_block(f.read_text(encoding="utf-8"), b, must=f"CREATE TABLE IF NOT EXISTS {t} (")) for t, f, b in tables]


def table_exists(conn, table: str) -> bool:
    return conn.execute("SELECT to_regclass(%s) IS NOT NULL", (table,)).fetchone()[0]


def grant_problems(conn, table: str, grantees: dict = GRANTEES, never: tuple = NEVER) -> list:
    """['role:PRIVILEGE missing' | 'role:SELECT must not be granted', ...]; a role absent on this server is skipped."""
    out = []
    for role, privs in grantees.items():
        if conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)).fetchone() is None:
            continue
        out += [f"{role}:{p} missing" for p in privs
                if not conn.execute("SELECT has_table_privilege(%s, %s, %s)", (role, table, p)).fetchone()[0]]
    for role in never:
        if conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)).fetchone() is not None and \
                conn.execute("SELECT has_table_privilege(%s, %s, 'SELECT')", (role, table)).fetchone()[0]:
            out.append(f"{role}:SELECT must not be granted")
    return out


def migrate(conn, ddls: list, lock_timeout: str = LOCK_TIMEOUT, grantees: dict = GRANTEES, never: tuple = NEVER) -> None:
    """Run every block in the caller's transaction and verify them. Raises on any failure (the caller rolls back)."""
    conn.execute(f"SET LOCAL lock_timeout = '{lock_timeout}'")
    for table, ddl in ddls:
        conn.execute(ddl)
        if not table_exists(conn, table):
            raise RuntimeError(f"{table} is absent after the DDL")
        problems = grant_problems(conn, table, grantees, never)
        if problems:
            raise RuntimeError(f"{table}: {', '.join(problems)}")


def main(argv: list | None = None) -> int:
    return run_blocks(argv, __doc__, TABLES, GRANTEES, NEVER,
                      "Next: python proyecto1/harvest/p1_factsheet_sync.py --reparse-local (the backfill, about 18 min).")


def run_blocks(argv, doc: str, tables: tuple, grantees: dict, never: tuple, next_step: str) -> int:
    """The owner's dry run / --apply over the marked `tables` blocks, in ONE transaction, verified against `grantees` and `never`."""
    ap = argparse.ArgumentParser(description=doc, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="execute the migration (default: dry run)")
    args = ap.parse_args(argv)
    ddls = statements(tables)
    sys.path.insert(0, str(ROOT))
    from shared.env_guard import require_db_driver     # RC 106 up front, not a traceback mid-run
    require_db_driver()
    import os
    import shared.config  # noqa: F401  (autoloads .env)
    import psycopg
    from psycopg.conninfo import conninfo_to_dict, make_conninfo
    from migrate_fund_metric_state_ols_calc_version import LOCK_FILE, lock_file_held

    dsn, app_dsn = os.environ.get("FONDOS_PG_DSN_OWNER"), os.environ.get("FONDOS_PG_DSN")
    target_db = conninfo_to_dict(app_dsn).get("dbname") if app_dsn else None
    if not dsn or not target_db:
        print("FONDOS_PG_DSN_OWNER and FONDOS_PG_DSN must both be set (they are in .env).", file=sys.stderr)
        return RC_USAGE
    dsn = make_conninfo(dsn, dbname=target_db)
    d = conninfo_to_dict(dsn)
    print(f"target: host={d.get('host')} port={d.get('port')} dbname={d.get('dbname')} user={d.get('user')}")
    try:
        conn = psycopg.connect(dsn, connect_timeout=10)
    except Exception as exc:            # never echo the DSN
        print(f"connection failed: {type(exc).__name__}", file=sys.stderr)
        return RC_USAGE
    with conn:
        state = {t: (table_exists(conn, t), None) for t, _ in ddls}
        state = {t: (ex, grant_problems(conn, t, grantees, never) if ex else []) for t, (ex, _) in state.items()}
        conn.rollback()
        if all(ex and not probs for ex, probs in state.values()):
            print(f"ALREADY APPLIED: {', '.join(state)} exist with their grants. Nothing to do.")
            return RC_OK
        if not args.apply:
            for t, (ex, probs) in state.items():
                print(f"DRY RUN: {t} " + (f"exists; {', '.join(probs)}" if ex and probs else "exists" if ex else "does not exist"))
            print("Nothing changed. DDL that --apply would run:\n\n" + "\n\n".join(ddl for _, ddl in ddls))
            return RC_OK
        if lock_file_held():
            print(f"REFUSED: the launcher cycle lock is held ({LOCK_FILE}); a cycle is running.", file=sys.stderr)
            return RC_REFUSED
        try:
            migrate(conn, ddls, grantees=grantees, never=never)
            conn.commit()
        except Exception as exc:
            conn.rollback()
            print(f"FAILED, rolled back (nothing committed): {type(exc).__name__}: {exc}", file=sys.stderr)
            return RC_FAILED
        print(f"APPLIED: {', '.join(state)}. {next_step}")
        return RC_OK


if __name__ == "__main__":
    sys.exit(main())
