#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
fnd0460_derivatives_usage_replay.py -- FND-0460: rewrite fund_master.Derivatives_Usage with the purpose the stored KIID text states.

    python scripts/mig/fondos/fnd0460_derivatives_usage_replay.py            # DRY RUN: read-only, prints the (old, new) transitions it would write
    python scripts/mig/fondos/fnd0460_derivatives_usage_replay.py --apply    # writes them in one transaction and saves the prior values first

Why a replay and not a P1 pass: the writer upserts with COALESCE (P#1), so a pass can replace a stored value but never clear one; the values
the old code IMPUTED (a purpose chosen from Fund_Nature, 'None' stored when nothing was detected) stay until this replay sets them to what the
text says, NULL included ("not discovered", P#10). The value is kiid_parser._detect_derivatives_purpose, the function the P1 parser uses while
DERIVATIVES_USAGE_PURPOSE_TEXT_ENABLED is True (R-2 step 3; P#2/P#7: the classifier decides, this script only persists its answer). Every stored
row with a KIID text is replayed, retired funds included (out of the classifier's reach, see proyecto1/AGENTS.md). Rows without text are left.
Writes ONLY that column. Idempotent (a second run changes nothing). Prior values: out/audit/P1/fnd0460_derivatives_usage_before_<ts>.json.
Runs with the pipeline role (FONDOS_PG_DSN, DML only). Never prints a DSN.
Exit codes: 0 ok, 1 failed (rolled back), 3 refused (a cycle appears to be running, or the switch is OFF).
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
RC_OK, RC_FAILED, RC_REFUSED = 0, 1, 3

ROWS_SQL = """
    SELECT fm.isin, fm.derivatives_usage, km.language, km.raw_kiid_text
    FROM silver.fund_master fm
    JOIN bronze.fund_kiid_metadata km ON km.isin = fm.isin AND km.kiid_class = 1
    WHERE km.raw_kiid_text IS NOT NULL AND km.raw_kiid_text <> ''
    ORDER BY fm.isin
"""


def plan(rows, detect) -> list:
    """[(isin, old, new)] for the rows whose stored value differs from what the text states; `detect` is _detect_derivatives_purpose. Pure."""
    out = []
    for isin, old, language, text in rows:
        new = detect(text, language)
        if new != old:
            out.append((isin, old, new))
    return out


def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="write the column (default: dry run)")
    args = ap.parse_args(argv)
    sys.path.insert(0, str(ROOT))
    sys.path.insert(0, str(ROOT / "proyecto1"))
    sys.path.insert(0, str(ROOT / "scripts" / "mig" / "fondos"))
    from shared.env_guard import require_db_driver
    require_db_driver()
    from shared import config as cfg
    from shared.db import get_connection
    from shared.out_dir import out_root
    from core.kiid_parser import _detect_derivatives_purpose
    from migrate_fund_metric_state_ols_calc_version import LOCK_FILE, lock_file_held

    if not getattr(cfg, "DERIVATIVES_USAGE_PURPOSE_TEXT_ENABLED", False):
        print("REFUSED: DERIVATIVES_USAGE_PURPOSE_TEXT_ENABLED is OFF; the P1 parser would not write these values.", file=sys.stderr)
        return RC_REFUSED
    conn = get_connection()
    try:
        rows = [tuple(r) for r in conn.execute(ROWS_SQL).fetchall()]
        changes = plan(rows, _detect_derivatives_purpose)
        print(f"{len(rows)} funds with a stored KIID text; rows to change: {len(changes)}")
        for (old, new), n in sorted(Counter((o, n) for _i, o, n in changes).items(), key=lambda x: -x[1]):
            print(f"  {'NULL' if old is None else repr(old):>14} -> {'NULL' if new is None else repr(new):<14} {n}")
        if not args.apply:
            conn.rollback()
            print("DRY RUN: nothing written.")
            return RC_OK
        if lock_file_held():
            conn.rollback()
            print(f"REFUSED: the launcher cycle lock is held ({LOCK_FILE}); a cycle is running.", file=sys.stderr)
            return RC_REFUSED
        before = out_root(ROOT) / "audit" / "P1" / f"fnd0460_derivatives_usage_before_{datetime.now():%Y%m%d_%H%M%S}.json"
        before.parent.mkdir(parents=True, exist_ok=True)
        before.write_text(json.dumps([{"isin": i, "derivatives_usage": o, "new": n} for i, o, n in changes], indent=1), encoding="utf-8")
        conn.cursor().executemany("UPDATE silver.fund_master SET derivatives_usage = %s WHERE isin = %s", [(n, i) for i, _o, n in changes])
        left = plan([tuple(r) for r in conn.execute(ROWS_SQL).fetchall()], _detect_derivatives_purpose)
        if left:
            conn.rollback()
            print(f"FAILED, rolled back: {len(left)} rows still differ from the text after the update.", file=sys.stderr)
            return RC_FAILED
        conn.commit()
        print(f"APPLIED: {len(changes)} rows written; prior values in {before}.")
        return RC_OK
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
