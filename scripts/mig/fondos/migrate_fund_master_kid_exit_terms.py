#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
migrate_fund_master_kid_exit_terms.py -- FND-0495: add fund_master.kid_exit_basis, kid_dealing_interval_bd, kid_redemption_notice_bd (additive, nullable, CHECKed).

    python scripts/mig/fondos/migrate_fund_master_kid_exit_terms.py            # DRY RUN: read-only, reports which columns exist, prints the DDL
    python scripts/mig/fondos/migrate_fund_master_kid_exit_terms.py --apply    # runs the block in one transaction, then verifies the three columns

The DDL is NOT duplicated here: the block between `-- BEGIN fund_master_kid_exit_terms` and `-- END fund_master_kid_exit_terms` of db/pg/20_silver.sql is
the single source (P#11); the hermetic test database is built from the same file. Idempotent (ADD COLUMN IF NOT EXISTS). No backfill: the next
`p1_factsheet_sync.py --sync` (or the harvest's step 7) fills the columns from the stored KID texts of the active ISINs.
ROLLBACK: the NULL columns are harmless and may stay; never DROP them while code that writes them is deployed.

Runs with FONDOS_PG_DSN_OWNER (DDL needs the owner role) on the database named by FONDOS_PG_DSN. Never prints a DSN.
Exit codes: 0 ok (or dry run / already applied), 1 apply failed (rolled back), 2 usage or connection error, 3 refused (a cycle appears to be running).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts" / "mig" / "fondos"))
from migrate_fund_distributor_terms import DDL_FILE, LOCK_TIMEOUT, ddl_block  # noqa: E402

BLOCK = "fund_master_kid_exit_terms"
COLUMNS = ("kid_exit_basis", "kid_dealing_interval_bd", "kid_redemption_notice_bd")
RC_OK, RC_FAILED, RC_USAGE, RC_REFUSED = 0, 1, 2, 3


def statement(text: str) -> str:
    return ddl_block(text, BLOCK, must="ALTER TABLE silver.fund_master")


def missing_columns(conn) -> list:
    have = {r[0] for r in conn.execute(
        "SELECT attname FROM pg_attribute WHERE attrelid = 'silver.fund_master'::regclass AND NOT attisdropped AND attname = ANY(%s)",
        (list(COLUMNS),)).fetchall()}
    return [c for c in COLUMNS if c not in have]


def migrate(conn, ddl: str, lock_timeout: str = LOCK_TIMEOUT) -> None:
    """Run the block in the caller's transaction and verify it. Raises on any failure (the caller rolls back)."""
    conn.execute(f"SET LOCAL lock_timeout = '{lock_timeout}'")
    conn.execute(ddl)
    gone = missing_columns(conn)
    if gone:
        raise RuntimeError(f"columns absent after the DDL: {', '.join(gone)}")


def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="execute the migration (default: dry run)")
    args = ap.parse_args(argv)
    ddl = statement(DDL_FILE.read_text(encoding="utf-8"))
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
        print("FONDOS_PG_DSN_OWNER and FONDOS_PG_DSN must both be set (FONDOS_PG_DSN_OWNER comes from the owner vault at a real console).", file=sys.stderr)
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
        gone = missing_columns(conn)
        conn.rollback()
        if not gone:
            print("ALREADY APPLIED: silver.fund_master has the three KID exit-terms columns. Nothing to do.")
            return RC_OK
        if not args.apply:
            print(f"DRY RUN: missing {', '.join(gone)}. Nothing changed. DDL that --apply would run:\n\n{ddl}")
            return RC_OK
        if lock_file_held():
            print(f"REFUSED: the launcher cycle lock is held ({LOCK_FILE}); a cycle is running.", file=sys.stderr)
            return RC_REFUSED
        try:
            migrate(conn, ddl)
            conn.commit()
        except Exception as exc:
            conn.rollback()
            print(f"FAILED, rolled back (nothing committed): {type(exc).__name__}: {exc}", file=sys.stderr)
            return RC_FAILED
        print("APPLIED: silver.fund_master.kid_exit_basis, kid_dealing_interval_bd, kid_redemption_notice_bd added. Next: p1_factsheet_sync.py --sync.")
        return RC_OK


if __name__ == "__main__":
    sys.exit(main())
