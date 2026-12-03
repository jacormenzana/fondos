#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
migrate_factsheet_fields.py -- FND-0476: create silver.fund_factsheet_profile, silver.fund_factsheet_breakdown and silver.fund_factsheet_holding.

    python scripts/mig/fondos/migrate_factsheet_fields.py            # DRY RUN: read-only, reports which table exists, prints the DDL
    python scripts/mig/fondos/migrate_factsheet_fields.py --apply    # runs the three blocks in ONE transaction, then verifies tables and grants

The DDL is NOT duplicated here: the blocks `fund_factsheet_profile`, `fund_factsheet_breakdown` and `fund_factsheet_holding` of db/pg/20_silver.sql
are the single source (P#11); the hermetic test database is built from the same file. The runner is migrate_factsheet_document_store.run_blocks.
Every block is idempotent (IF NOT EXISTS, GRANT). Each table references silver.fund_distributor_terms (FND-0475, applied 2026-12-01).

Additive: three new empty tables. Until they exist, p1_factsheet_sync.py writes the terms only and logs NORM-020; the first
`p1_factsheet_sync.py --reparse-stored` after --apply fills them from the stored texts (seconds, no HTTP, no PDF read).
ROLLBACK: the tables are harmless and may stay; never DROP them while code that writes them is deployed.
Grants: fondos_app DML, fondos_ro and superset_ro SELECT (silver is the BI layer, as for fund_distributor_terms).

Runs with FONDOS_PG_DSN_OWNER (DDL needs the owner role) on the database named by FONDOS_PG_DSN. Never prints a DSN.
Exit codes: 0 ok (or dry run / already applied), 1 apply failed (rolled back), 2 usage or connection error, 3 refused (a cycle appears to be running).
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts" / "mig" / "fondos"))
from migrate_factsheet_document_store import run_blocks  # noqa: E402

DDL_FILE = ROOT / "db" / "pg" / "20_silver.sql"
TABLES = tuple((f"silver.{b}", DDL_FILE, b) for b in ("fund_factsheet_profile", "fund_factsheet_breakdown", "fund_factsheet_holding"))
GRANTEES = {"fondos_app": ("SELECT", "INSERT", "UPDATE", "DELETE"), "fondos_ro": ("SELECT",), "superset_ro": ("SELECT",)}
NEVER: tuple = ()


def main(argv: list | None = None) -> int:
    return run_blocks(argv, __doc__, TABLES, GRANTEES, NEVER,
                      "Next: python proyecto1/harvest/p1_factsheet_sync.py --reparse-stored (fills the three tables from the stored texts, seconds).")


if __name__ == "__main__":
    sys.exit(main())
