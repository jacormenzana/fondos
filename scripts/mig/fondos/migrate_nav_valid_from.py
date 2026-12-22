#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
migrate_nav_valid_from.py -- FND-0517 S2: create silver.fund_nav_valid_from, its append-only history silver.fund_nav_valid_from_history, and the
views silver.v_fund_nav_monthly_valid / v_fund_nav_daily_valid.

    python scripts/mig/fondos/migrate_nav_valid_from.py            # DRY RUN: read-only, reports what exists, prints the DDL
    python scripts/mig/fondos/migrate_nav_valid_from.py --apply    # runs the block in one transaction, then verifies tables, views and grants

The DDL is NOT duplicated here: the block between `-- BEGIN fund_nav_valid_from` and `-- END fund_nav_valid_from` of db/pg/20_silver.sql is the single
source (P#11); the hermetic test database is built from the same file. The block is idempotent (IF NOT EXISTS, CREATE OR REPLACE VIEW, GRANT, REVOKE).
The expected columns and basis lists checked below are read from that same block (expected_definition), never typed here.

Additive: two empty tables and two views over bronze; no NAV row is read, written or deleted. With the current table empty the views return every
bronze row. Nothing reads the views until NAV_VALID_FROM_ENABLED is set (S4/S5). ROLLBACK: harmless to keep; to remove, DROP VIEW both views, then
DROP TABLE both tables (no NAV is lost).

The views are `SELECT n.*`: PostgreSQL freezes their column list when they are created, so a column added to bronze.fund_nav_monthly / _daily later
is not in the view until the views are recreated (re-run the block with the view statements, or DROP and CREATE them).

Privileges (the schema's default privileges, 00_roles_schemas.sql, would give fondos_app INSERT / UPDATE / DELETE on every new relation):
- current table: fondos_app SELECT, INSERT, UPDATE, DELETE (the writer removes a decision the rule no longer makes; each removal leaves a history row);
- history table: fondos_app SELECT, INSERT only (append-only; UPDATE, DELETE, TRUNCATE revoked). Its identity column needs no sequence grant;
- views: fondos_app SELECT only (INSERT, UPDATE, DELETE revoked).
A held forbidden privilege (forbidden_grants) fails both the gate before "ALREADY APPLIED" and the check before commit.

Existing objects: on the live DB all four relations were absent on 2026-12-22 (read-only check), so --apply is a clean creation. Because the block uses
IF NOT EXISTS, a table left by an earlier draft would be KEPT as it is; definition_gaps() therefore compares each existing table's columns and its basis
CHECK list with the block: any difference is reported by the dry run, never reported as "ALREADY APPLIED", refused by --apply before any DDL (RC 3:
the old table has to be dropped or altered by its owner first), and checked again inside the transaction before commit.

The first connection is read-only (conn.read_only before any statement); only --apply, after the rollback and the cycle-lock check, turns it writable.

Delivery: the S2 landing commit carries ONE consolidated `delivery_attest.py --scope full` receipt covering S1 (730648f) and S2. S3 (not this script)
implements the atomic write (the current-table change and its history row in one transaction) and the KIID_FACTSHEET_CONFLICT -> REVIEW rule in
shared/nav_valid.decide(), with a test that the basis lists of this block equal shared/nav_valid.BASES.

Runs with FONDOS_PG_DSN_OWNER (DDL needs the owner role) on the database named by FONDOS_PG_DSN. Never prints a DSN.
Exit codes: 0 ok (or dry run / already applied), 1 apply failed (rolled back), 2 usage or connection error, 3 refused (a cycle appears to be running,
or an existing table differs from the block).
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TABLE = "silver.fund_nav_valid_from"
HISTORY = "silver.fund_nav_valid_from_history"
TABLES = (TABLE, HISTORY)
VIEWS = ("silver.v_fund_nav_monthly_valid", "silver.v_fund_nav_daily_valid")
DDL_FILE = ROOT / "db" / "pg" / "20_silver.sql"
BLOCK = "fund_nav_valid_from"
LOCK_TIMEOUT = "5s"
RC_OK, RC_FAILED, RC_USAGE, RC_REFUSED = 0, 1, 2, 3
_READERS = {"superset_ro": ("SELECT",), "fondos_ro": ("SELECT",)}
GRANTEES = {
    TABLE: {"fondos_app": ("SELECT", "INSERT", "UPDATE", "DELETE"), **_READERS},
    HISTORY: {"fondos_app": ("SELECT", "INSERT"), **_READERS},
    VIEWS[0]: {"fondos_app": ("SELECT",), **_READERS},
    VIEWS[1]: {"fondos_app": ("SELECT",), **_READERS},
}
FORBIDDEN = {   # privileges that must NOT be held
    HISTORY: {"fondos_app": ("UPDATE", "DELETE", "TRUNCATE")},
    VIEWS[0]: {"fondos_app": ("INSERT", "UPDATE", "DELETE")},
    VIEWS[1]: {"fondos_app": ("INSERT", "UPDATE", "DELETE")},
}
_COL = re.compile(r"^\s{4}([a-z_]+)\s+(?:varchar|text|date|numeric|jsonb|timestamptz|bigint|boolean)\b", re.M)


def expected_definition(statement: str) -> dict:
    """{table: (columns in order, set of basis literals)} read from the DDL block. Pure."""
    out = {}
    for table in TABLES:
        m = re.search(rf"CREATE TABLE IF NOT EXISTS {re.escape(table)} \((.*?)\n\);", statement, re.S)
        if not m:
            raise ValueError(f"the block holds no CREATE TABLE for {table}")
        body = m.group(1)
        b = re.search(r"^\s{4}basis\s+text\s+NOT NULL CHECK \(basis IN \((.*?)\)\)", body, re.S | re.M)
        if not b:
            raise ValueError(f"no basis CHECK list for {table} in the block")
        out[table] = (tuple(_COL.findall(body)), set(re.findall(r"'([A-Z_]+)'", b.group(1))))
    return out


def present(conn) -> dict:
    return {rel: conn.execute("SELECT to_regclass(%s) IS NOT NULL", (rel,)).fetchone()[0] for rel in TABLES + VIEWS}


def _privilege_rows(conn, spec: dict, held: bool) -> list:
    """['relation role:PRIVILEGE', ...] whose has_table_privilege differs from `held`; an absent relation or role is skipped (fondos_ro is optional)."""
    out = []
    for rel, roles in spec.items():
        if not conn.execute("SELECT to_regclass(%s) IS NOT NULL", (rel,)).fetchone()[0]:
            continue
        for role, privs in roles.items():
            if conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)).fetchone() is None:
                continue
            for p in privs:
                if conn.execute("SELECT has_table_privilege(%s, %s, %s)", (role, rel, p)).fetchone()[0] is not held:
                    out.append(f"{rel} {role}:{p}")
    return out


def missing_grants(conn) -> list:
    return _privilege_rows(conn, GRANTEES, held=True)


def forbidden_grants(conn) -> list:
    """Privileges held although FORBIDDEN: a write privilege of fondos_app on a view, or UPDATE / DELETE / TRUNCATE on the history table."""
    return _privilege_rows(conn, FORBIDDEN, held=False)


def definition_gaps(conn, expected: dict) -> list:
    """Differences between an EXISTING table and the block (columns in order, the basis CHECK literals); an absent table has none."""
    out = []
    for table, (cols, bases) in expected.items():
        if not conn.execute("SELECT to_regclass(%s) IS NOT NULL", (table,)).fetchone()[0]:
            continue
        live = tuple(r[0] for r in conn.execute(
            "SELECT attname FROM pg_attribute WHERE attrelid = %s::regclass AND attnum > 0 AND NOT attisdropped ORDER BY attnum", (table,)).fetchall())
        if live != cols:
            out.append(f"{table} columns {list(live)} != block {list(cols)}")
        defs = [r[0] for r in conn.execute(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conrelid = %s::regclass AND contype = 'c'", (table,)).fetchall()]
        # the list CHECK only (PostgreSQL renders `basis IN (...)` as `basis = ANY (ARRAY[...])`); the conflict-is-review CHECK also names basis
        live_bases = {lit for d in defs if re.search(r"\(basis = ANY \(ARRAY\[", d) for lit in re.findall(r"'([A-Z_]+)'", d)}
        if live_bases != bases:
            out.append(f"{table} basis CHECK {sorted(live_bases)} != block {sorted(bases)}")
    return out


def migrate(conn, statement: str, expected: dict, lock_timeout: str = LOCK_TIMEOUT) -> None:
    """Run the block in the caller's transaction and verify it; raises on any failure (the caller rolls back)."""
    conn.execute(f"SET LOCAL lock_timeout = '{lock_timeout}'")
    conn.execute(statement)
    absent = [rel for rel, ok in present(conn).items() if not ok]
    if absent:
        raise RuntimeError(f"absent after the DDL: {', '.join(absent)}")
    diffs = definition_gaps(conn, expected)
    if diffs:
        raise RuntimeError(f"definition differs from the block after the DDL: {'; '.join(diffs)}")
    gaps = missing_grants(conn)
    if gaps:
        raise RuntimeError(f"grants missing after the DDL: {', '.join(gaps)}")
    excess = forbidden_grants(conn)
    if excess:
        raise RuntimeError(f"forbidden privileges held after the DDL: {', '.join(excess)}")
    # the views must return every bronze row while the current table holds no CUT row (a probe on counts, no data printed)
    n_raw = conn.execute("SELECT count(*) FROM bronze.fund_nav_monthly").fetchone()[0]
    n_view = conn.execute(f"SELECT count(*) FROM {VIEWS[0]}").fetchone()[0]
    n_cut = conn.execute(f"SELECT count(*) FROM {TABLE} WHERE state = 'CUT'").fetchone()[0]
    if n_cut == 0 and n_raw != n_view:
        raise RuntimeError(f"{VIEWS[0]} returns {n_view} rows, bronze {n_raw}, with no CUT row")


def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="execute the migration (default: dry run)")
    args = ap.parse_args(argv)
    sys.path.insert(0, str(ROOT))
    sys.path.insert(0, str(ROOT / "scripts" / "mig" / "fondos"))
    from migrate_fund_distributor_terms import ddl_block
    statement = ddl_block(DDL_FILE.read_text(encoding="utf-8"), BLOCK, f"CREATE TABLE IF NOT EXISTS {TABLE} (")
    expected = expected_definition(statement)
    from shared.env_guard import require_db_driver     # RC 106 up front, not a traceback mid-run
    require_db_driver()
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
    conn.read_only = True               # before any statement: the checks (and the whole dry run) run in a READ ONLY transaction
    with conn:
        have = present(conn)
        diffs = definition_gaps(conn, expected)
        gaps = missing_grants(conn)
        excess = forbidden_grants(conn)
        conn.rollback()
        if all(have.values()) and not diffs and not gaps and not excess:
            print(f"ALREADY APPLIED: {', '.join(TABLES + VIEWS)} exist as in the block, with their grants and no forbidden privilege. Nothing to do.")
            return RC_OK
        if not args.apply:
            assert conn.read_only is True
            state = ", ".join(f"{rel} {'exists' if ok else 'absent'}" for rel, ok in have.items())
            print(f"DRY RUN: {state}{'; definition differs: ' + '; '.join(diffs) if diffs else ''}"
                  f"{'; missing grants: ' + ', '.join(gaps) if gaps else ''}"
                  f"{'; forbidden privileges held: ' + ', '.join(excess) if excess else ''}. Nothing changed. DDL that --apply would run:\n\n{statement}")
            return RC_OK
        if diffs:
            print(f"REFUSED: an existing table differs from the block (IF NOT EXISTS would keep it): {'; '.join(diffs)}", file=sys.stderr)
            return RC_REFUSED
        if lock_file_held():
            print(f"REFUSED: the launcher cycle lock is held ({LOCK_FILE}); a cycle is running.", file=sys.stderr)
            return RC_REFUSED
        conn.read_only = False          # idle after the rollback; the next statement opens the writable migration transaction
        try:
            migrate(conn, statement, expected)
            conn.commit()
        except Exception as exc:
            conn.rollback()
            print(f"FAILED, rolled back (nothing committed): {type(exc).__name__}: {exc}", file=sys.stderr)
            return RC_FAILED
        print(f"APPLIED: {', '.join(TABLES + VIEWS)} created; empty, nothing reads them while NAV_VALID_FROM_ENABLED is False.")
        return RC_OK


if __name__ == "__main__":
    sys.exit(main())
