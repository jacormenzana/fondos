#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
relabel_nav_currency.py -- FND-0501: bring the stale `nav_currency` label of the stored NAV rows back in line with the class currency.

    python scripts/mig/fondos/relabel_nav_currency.py            # DRY RUN: lists what would be relabelled and what is held, changes nothing
    python scripts/mig/fondos/relabel_nav_currency.py --check    # read-only DQ check: exit 3 while any row is mislabelled (relabel candidates or held)
    python scripts/mig/fondos/relabel_nav_currency.py --apply    # relabels the candidates in one transaction (owner)

The rule and its guardrails live in shared/nav_currency_label.py (one definition, P#11): nav_discovery applies the same rule by itself at the end of
every NAV run (NAV_CURRENCY_RELABEL_ENABLED), so this CLI is the manual door and the read-only check. Applied once on 2026-12-16 (FND-0501 log 3998:
2,789 monthly + 58,539 daily rows, 32 funds, 0 held).
Runs with FONDOS_PG_DSN (fondos_app, DML). Exit codes: 0 ok (or dry run, or --check clean), 1 failed (rolled back), 2 a table is absent, 3 --check found rows.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from shared.nav_currency_label import MAX_STEP, TABLES, apply, plan, report  # noqa: E402,F401  (MAX_STEP re-exported for the tests)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--apply", action="store_true", help="relabel the candidates (default: dry run)")
    g.add_argument("--check", action="store_true", help="read-only: exit 3 while any row is mislabelled")
    args = ap.parse_args(argv)
    from shared.env_guard import require_db_driver
    require_db_driver()
    from shared.db import get_connection
    conn = get_connection()
    try:
        for table in TABLES + ("silver.fund_master",):
            if not conn.execute("SELECT to_regclass(%s) IS NOT NULL", (table,)).fetchone()[0]:
                print(f"{table} is absent: nothing to relabel", file=sys.stderr)
                return 2
        p = plan(conn)
        print(report(p))
        if not args.apply:
            conn.rollback()
            if args.check:
                return 3 if (p["relabel"] or p["held"]) else 0
            print("DRY RUN: nothing changed. --apply relabels the RELABEL funds; HELD funds are never touched.")
            return 0
        try:
            done = apply(conn, p)
            conn.commit()
        except Exception as exc:                                   # noqa: BLE001 -- reported, rolled back
            conn.rollback()
            print(f"FAILED, rolled back: {type(exc).__name__}: {exc}", file=sys.stderr)
            return 1
        print(f"APPLIED: {done}. Check: python scripts/mig/fondos/relabel_nav_currency.py --check")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
