#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
clean_factsheet_no_date.py -- FND-0476 one-shot: remove the profile rows that stored DB's 01/01/1901 "no date" placeholder as an inception date.

    python scripts/mig/fondos/clean_factsheet_no_date.py            # DRY RUN: counts the rows, changes nothing
    python scripts/mig/fondos/clean_factsheet_no_date.py --apply    # deletes them in one transaction, then: p1_factsheet_sync.py --reparse-stored

Why a delete: parser fmdb_fields 1 read 01/01/1901 as a date; fmdb_fields 2 reads it as NULL (P#10), but the profile upsert keeps a stored
value when a new parse reads nothing (COALESCE, P#1), so a re-parse alone cannot clear it. The rows are rebuilt whole by the next
`p1_factsheet_sync.py --reparse-stored` (seconds, from the stored texts); their breakdowns and holdings are other tables and stay.
Only rows of parser_version 'fmdb_fields 1' are touched, so a second --apply after the re-parse deletes nothing.
Runs with FONDOS_PG_DSN (fondos_app, DML). Exit codes: 0 ok (or dry run), 1 failed (rolled back), 2 the table is absent.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

PLACEHOLDER = "1901-01-01"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="delete the rows (default: dry run)")
    args = ap.parse_args(argv)
    from shared.env_guard import require_db_driver
    require_db_driver()
    from shared.db import get_connection
    conn = get_connection()
    try:
        if not conn.execute("SELECT to_regclass('silver.fund_factsheet_profile') IS NOT NULL").fetchone()[0]:
            print("silver.fund_factsheet_profile is absent: nothing to clean", file=sys.stderr)
            return 2
        n = conn.execute("SELECT count(*) FROM silver.fund_factsheet_profile WHERE inception_date = %s AND parser_version = 'fmdb_fields 1'",
                         (PLACEHOLDER,)).fetchone()[0]
        if not args.apply:
            conn.rollback()
            print(f"DRY RUN: {n} profile rows hold the {PLACEHOLDER} placeholder (parser fmdb_fields 1). --apply deletes them.")
            return 0
        try:
            cur = conn.execute("DELETE FROM silver.fund_factsheet_profile WHERE inception_date = %s AND parser_version = 'fmdb_fields 1'",
                               (PLACEHOLDER,))
            deleted = cur.rowcount
            if deleted != n:
                raise RuntimeError(f"deleted {deleted}, counted {n}: concurrent writer?")
            conn.commit()
        except Exception as exc:
            conn.rollback()
            print(f"FAILED, rolled back: {type(exc).__name__}: {exc}", file=sys.stderr)
            return 1
        print(f"APPLIED: {deleted} rows deleted. Next: python proyecto1/harvest/p1_factsheet_sync.py --reparse-stored")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
