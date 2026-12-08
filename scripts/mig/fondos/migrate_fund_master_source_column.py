#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
migrate_fund_master_source_column.py -- FND-0483: add ONE fund_master *_source column (additive, nullable, closed vocabulary), from its registered migration file.

    python scripts/mig/fondos/migrate_fund_master_source_column.py --column asset_currency_source            # DRY RUN: read-only, reports whether the column exists
    python scripts/mig/fondos/migrate_fund_master_source_column.py --column asset_currency_source --apply    # runs the column's migration file in one transaction, then verifies

One script for every *_source column of FND-0483 (asset_currency_source now; hedging_policy_source / fund_nature_source when they are built): a new column
is one entry in MIGRATIONS and one migration file holding exactly its one ALTER TABLE.
Runs with FONDOS_PG_DSN_OWNER (DDL needs the owner role) on the database named by FONDOS_PG_DSN. Never prints a DSN. Idempotent.
Exit codes: 0 ok (or dry run / already applied), 1 apply failed (rolled back), 2 usage or connection error, 3 refused (a cycle appears to be running).
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
MIGRATIONS: dict = {
    "asset_currency_source": ROOT / "db" / "migrations" / "20261208_fund_master_asset_currency_source.sql",     # FND-0483 / FND-0325 S1
}
LOCK_TIMEOUT = "5s"
RC_OK, RC_FAILED, RC_USAGE, RC_REFUSED = 0, 1, 2, 3


def ddl_statement(text: str, column: str) -> str:
    """The one ALTER TABLE statement of the migration file that adds `column`, without comments. Pure."""
    statement = "\n".join(line for line in text.splitlines() if not line.strip().startswith("--")).strip()
    if not re.match(rf"ALTER TABLE silver\.fund_master ADD COLUMN IF NOT EXISTS {re.escape(column)} ", statement) or statement.count(";") != 1:
        raise ValueError(f"the migration file no longer holds exactly the one ALTER TABLE that adds {column}")
    return statement


def has_column(conn, column: str) -> bool:
    return conn.execute("SELECT 1 FROM pg_attribute WHERE attrelid = 'silver.fund_master'::regclass AND attname = %s AND NOT attisdropped",
                        (column,)).fetchone() is not None


def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--column", required=True, choices=sorted(MIGRATIONS), help="the *_source column to add")
    ap.add_argument("--apply", action="store_true", help="execute the migration (default: dry run)")
    args = ap.parse_args(argv)
    column = args.column
    statement = ddl_statement(MIGRATIONS[column].read_text(encoding="utf-8"), column)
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
    print(f"target: host={d.get('host')} port={d.get('port')} dbname={d.get('dbname')} user={d.get('user')}  column={column}")
    try:
        conn = psycopg.connect(dsn, connect_timeout=10)
    except Exception as exc:            # never echo the DSN
        print(f"connection failed: {type(exc).__name__}", file=sys.stderr)
        return RC_USAGE
    with conn:
        present = has_column(conn, column)
        conn.rollback()
        if present:
            print(f"ALREADY APPLIED: silver.fund_master.{column} exists. Nothing to do.")
            return RC_OK
        if not args.apply:
            print("DRY RUN: the column does not exist; --apply adds it (nullable, closed vocabulary). Nothing changed.")
            return RC_OK
        if lock_file_held():
            print(f"REFUSED: the launcher cycle lock is held ({LOCK_FILE}); a cycle is running.", file=sys.stderr)
            return RC_REFUSED
        try:
            conn.execute(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT}'")
            conn.execute(statement)
            if not has_column(conn, column):
                raise RuntimeError("the column is absent after the ALTER TABLE")
            conn.commit()
        except Exception as exc:
            conn.rollback()
            print(f"FAILED, rolled back (nothing committed): {type(exc).__name__}: {exc}", file=sys.stderr)
            return RC_FAILED
        print(f"APPLIED: silver.fund_master.{column} added. The next P1 pass writes the source of every fund it processes.")
        return RC_OK


if __name__ == "__main__":
    sys.exit(main())
