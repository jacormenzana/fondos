#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
migrate_fund_distributor_terms.py -- FND-0475 S2: create silver.fund_distributor_terms (a distributor's access terms per share class).

    python scripts/mig/fondos/migrate_fund_distributor_terms.py            # DRY RUN: read-only, reports whether the table exists, prints the DDL
    python scripts/mig/fondos/migrate_fund_distributor_terms.py --apply    # runs the block in one transaction, then verifies table and grants

The DDL is NOT duplicated here: the block between `-- BEGIN fund_distributor_terms` and `-- END fund_distributor_terms` of db/pg/20_silver.sql
is the single source (P#11); the hermetic test database is built from the same file. The block is idempotent (IF NOT EXISTS, GRANT).

Additive: a new empty table, no backfill. The first `p1_factsheet_sync.py --sync` (or `--reparse-local`) fills it. Apply it BEFORE that step runs.
ROLLBACK: the empty table is harmless and may stay; never DROP it while code that writes it is deployed.

Runs with FONDOS_PG_DSN_OWNER (DDL needs the owner role; fondos_app has DML only, FND-0072) on the database named by FONDOS_PG_DSN. Never prints a DSN.
Exit codes: 0 ok (or dry run / already applied), 1 apply failed (rolled back), 2 usage or connection error, 3 refused (a cycle appears to be running).
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TABLE = "silver.fund_distributor_terms"
DDL_FILE = ROOT / "db" / "pg" / "20_silver.sql"
BLOCK = "fund_distributor_terms"
LOCK_TIMEOUT = "5s"
RC_OK, RC_FAILED, RC_USAGE, RC_REFUSED = 0, 1, 2, 3
GRANTEES = {"fondos_app": ("SELECT", "INSERT", "UPDATE", "DELETE"), "superset_ro": ("SELECT",), "fondos_ro": ("SELECT",)}


def ddl_block(text: str, block: str = BLOCK, must: str = f"CREATE TABLE IF NOT EXISTS {TABLE} (") -> str:
    """The statements between `-- BEGIN <block>` and `-- END <block>`. Pure. Raises when the markers are missing, repeated, or the block
    no longer holds `must` (scripts/mig/fondos/migrate_fund_master_kid_access_terms.py reuses it with its own block)."""
    rx = re.compile(rf"^-- BEGIN {re.escape(block)}\s*$(.*?)^-- END {re.escape(block)}\s*$", re.S | re.M)
    found = rx.findall(text)
    if len(found) != 1:
        raise ValueError(f"expected exactly one '-- BEGIN/END {block}' block in the DDL file, found {len(found)}")
    body = found[0].strip()
    if must not in body:
        raise ValueError(f"the {block} block no longer holds {must!r}")
    return body


def table_exists(conn) -> bool:
    return conn.execute("SELECT to_regclass(%s) IS NOT NULL", (TABLE,)).fetchone()[0]


def missing_grants(conn) -> list:
    """['role:PRIVILEGE', ...] not held on the table; a role that does not exist on this server is skipped (fondos_ro is optional)."""
    out = []
    for role, privs in GRANTEES.items():
        if conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)).fetchone() is None:
            continue
        for p in privs:
            if not conn.execute("SELECT has_table_privilege(%s, %s, %s)", (role, TABLE, p)).fetchone()[0]:
                out.append(f"{role}:{p}")
    return out


def migrate(conn, statement: str, lock_timeout: str = LOCK_TIMEOUT) -> None:
    """Run the block in the caller's transaction and verify it. Raises on any failure (the caller rolls back)."""
    conn.execute(f"SET LOCAL lock_timeout = '{lock_timeout}'")
    conn.execute(statement)
    if not table_exists(conn):
        raise RuntimeError(f"{TABLE} is absent after the DDL")
    gaps = missing_grants(conn)
    if gaps:
        raise RuntimeError(f"grants missing after the DDL: {', '.join(gaps)}")


def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="execute the migration (default: dry run)")
    args = ap.parse_args(argv)
    statement = ddl_block(DDL_FILE.read_text(encoding="utf-8"))
    sys.path.insert(0, str(ROOT))
    sys.path.insert(0, str(ROOT / "scripts" / "mig" / "fondos"))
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
        present = table_exists(conn)
        gaps = missing_grants(conn) if present else []
        conn.rollback()
        if present and not gaps:
            print(f"ALREADY APPLIED: {TABLE} exists with its grants. Nothing to do.")
            return RC_OK
        if not args.apply:
            state = f"exists but lacks {', '.join(gaps)}" if present else "does not exist"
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
        print(f"APPLIED: {TABLE} {'grants completed' if present else 'created'}. Next: p1_factsheet_sync.py (FND-0475 S1).")
        return RC_OK


if __name__ == "__main__":
    sys.exit(main())
