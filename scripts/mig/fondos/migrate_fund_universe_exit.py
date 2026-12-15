#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
migrate_fund_universe_exit.py -- FND-0500: create silver.fund_universe_exit (when and why a fund left the universe, or came back).

    python scripts/mig/fondos/migrate_fund_universe_exit.py            # DRY RUN: read-only, reports whether the table exists, prints the DDL
    python scripts/mig/fondos/migrate_fund_universe_exit.py --apply    # runs the block in one transaction, then verifies table, grants and append-only

The DDL is NOT duplicated here: the block between `-- BEGIN fund_universe_exit` and `-- END fund_universe_exit` of db/pg/20_silver.sql is the single
source (P#11); the hermetic test database is built from the same file. The block is idempotent (IF NOT EXISTS, GRANT).

Additive: a new empty table, no backfill, read by nothing yet (the January DRAFT does not read it). Append-only by its grants: the pipeline role gets
SELECT and INSERT only, and the check after the DDL fails when it holds UPDATE or DELETE. ROLLBACK: the empty table is harmless and may stay; never DROP
it once rows are written (the exit history cannot be rebuilt).

Runs with FONDOS_PG_DSN_OWNER (DDL needs the owner role; fondos_app has DML only, FND-0072) on the database named by FONDOS_PG_DSN. The owner vault gives
this script the owner string by itself at a real console (shared/owner_vault.OWNER_TOOLS): no password is typed. Never prints a DSN.
Exit codes: 0 ok (or dry run / already applied), 1 apply failed (rolled back), 2 usage or connection error, 3 refused (a cycle appears to be running).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TABLE = "silver.fund_universe_exit"
DDL_FILE = ROOT / "db" / "pg" / "20_silver.sql"
BLOCK = "fund_universe_exit"
LOCK_TIMEOUT = "5s"
RC_OK, RC_FAILED, RC_USAGE, RC_REFUSED = 0, 1, 2, 3
GRANTEES = {"fondos_app": ("SELECT", "INSERT"), "superset_ro": ("SELECT",), "fondos_ro": ("SELECT",)}
FORBIDDEN = {"fondos_app": ("UPDATE", "DELETE", "TRUNCATE")}     # append-only: a held one is a failure
REASONS = ("NAV_QUARANTINE", "REMOVED_FROM_MASTER", "WRONG_DOC", "MERGED", "LIQUIDATED", "UNKNOWN")   # owner ruling 2026-12-15 (FND-0438 log 3926)

sys.path.insert(0, str(Path(__file__).resolve().parent))
from migrate_fund_distributor_terms import ddl_block as _ddl_block      # noqa: E402  (one parser of the BEGIN/END blocks)


def ddl_block(text: str) -> str:
    """The statements of this table's block. Pure. Raises when the markers are missing, repeated, or no longer create the table."""
    return _ddl_block(text, BLOCK, f"CREATE TABLE IF NOT EXISTS {TABLE} (")


def table_exists(conn) -> bool:
    return conn.execute("SELECT to_regclass(%s) IS NOT NULL", (TABLE,)).fetchone()[0]


def grant_gaps(conn) -> list:
    """['role:PRIVILEGE missing' | 'role:PRIVILEGE held', ...]: a grant the table lacks, or a write that breaks append-only. A role that does not exist
    on this server is skipped (fondos_ro is optional)."""
    out = []
    for wanted, roles in ((True, GRANTEES), (False, FORBIDDEN)):
        for role, privs in roles.items():
            if conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)).fetchone() is None:
                continue
            for p in privs:
                if bool(conn.execute("SELECT has_table_privilege(%s, %s, %s)", (role, TABLE, p)).fetchone()[0]) is not wanted:
                    out.append(f"{role}:{p} {'missing' if wanted else 'held'}")
    return out


def migrate(conn, statement: str, lock_timeout: str = LOCK_TIMEOUT) -> None:
    """Run the block in the caller's transaction and verify it. Raises on any failure (the caller rolls back)."""
    conn.execute(f"SET LOCAL lock_timeout = '{lock_timeout}'")
    conn.execute(statement)
    if not table_exists(conn):
        raise RuntimeError(f"{TABLE} is absent after the DDL")
    gaps = grant_gaps(conn)
    if gaps:
        raise RuntimeError(f"grants wrong after the DDL: {', '.join(gaps)}")


def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="execute the migration (default: dry run)")
    args = ap.parse_args(argv)
    statement = ddl_block(DDL_FILE.read_text(encoding="utf-8"))
    sys.path.insert(0, str(ROOT))
    from shared.env_guard import require_db_driver     # RC 106 up front, not a traceback mid-run
    require_db_driver()
    import os
    import shared.config  # noqa: F401  (autoloads .env; the owner vault injects FONDOS_PG_DSN_OWNER at a real console)
    import psycopg
    from psycopg.conninfo import conninfo_to_dict, make_conninfo
    from migrate_fund_metric_state_ols_calc_version import LOCK_FILE, lock_file_held

    dsn, app_dsn = os.environ.get("FONDOS_PG_DSN_OWNER"), os.environ.get("FONDOS_PG_DSN")
    target_db = conninfo_to_dict(app_dsn).get("dbname") if app_dsn else None
    if not dsn or not target_db:
        print("FONDOS_PG_DSN_OWNER and FONDOS_PG_DSN must both be set (the owner string comes from the vault at a real console; "
              "check it with: python scripts/gov/backlog/owner_vault.py check).", file=sys.stderr)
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
        present = table_exists(conn)
        gaps = grant_gaps(conn) if present else []
        conn.rollback()
        if present and not gaps:
            print(f"ALREADY APPLIED: {TABLE} exists with its grants (append-only). Nothing to do.")
            return RC_OK
        if not args.apply:
            state = f"exists but {', '.join(gaps)}" if present else "does not exist"
            print(f"DRY RUN: {TABLE} {state}. Nothing changed. DDL that --apply would run:\n\n{statement}")
            return RC_OK
        if lock_file_held():
            print(f"REFUSED: the launcher cycle lock is held ({LOCK_FILE}); a cycle is running.", file=sys.stderr)
            return RC_REFUSED
        try:
            migrate(conn, statement)
            conn.commit()
        except Exception as exc:
            conn.rollback()
            print(f"FAILED, rolled back (nothing committed): {type(exc).__name__}: {exc}", file=sys.stderr)
            return RC_FAILED
        print(f"APPLIED: {TABLE} {'grants corrected' if present else 'created'} (empty, append-only for fondos_app).")
        return RC_OK


if __name__ == "__main__":
    sys.exit(main())
