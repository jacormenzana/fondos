#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
factsheet_fields_audit.py -- FND-0476: the stored DB factsheet fields against their audit pairs. Read-only; a report for a person.

    python scripts/audit/p1/factsheet_fields_audit.py              # summary + the largest disagreements (20 per pair)
    python scripts/audit/p1/factsheet_fields_audit.py --sample 50

Pairs (owner decisions 2026-12-03; decision record doc/analisis/P1/ANALISIS_CAMPOS_FICHA_DB.md):
  - against the KIID values of silver.fund_master: currency, share type, horizon, OGC, risk level, and the pure management fee against the KID's
    ongoing-cost row (proyecto1/harvest/fmdb_fields.kid_pairs). The sync's aggregate NORM-021 line is retired (FND-0484, owner 2026-12-07): currency,
    risk level and OGC are judged per fund by the P1 pass's M1 checks (FCY / SRRI / OGC_SRC_DIVERGENCE); share type, horizon and the pure fee are not
    selection attributes and are measured here, on demand;
  - against P2: the 3-year volatility only (gold.fund_metrics vol_ann, horizon rolling_3y, latest calculation_date), within VOL_TOL_PP. The
    end dates and the method differ (Phase A: 73.4% within 2 pp, median gap 1.1 pp): a gap is a lead to read, never a defect by itself.
    Sharpe and drawdown are never compared (decision 3).
A disagreement is reported, never corrected here (P#9); a fix goes to the module that produced the wrong side.
Reads the latest profile per ISIN (silver.fund_factsheet_profile, as_of DESC) of the funds in the current universe.
Exit codes: 0 report printed, 2 the profile table is absent (the owner applies scripts/mig/fondos/migrate_factsheet_fields.py --apply).
"""
from __future__ import annotations

import argparse
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from proyecto1.harvest import fmdb_fields as ff  # noqa: E402

RC_OK, RC_ABSENT = 0, 2


def vol_gaps(profiles: dict, p2: dict) -> dict:
    """{isin: (factsheet %, P2 %, |gap| pp)} for the ISINs with both volatilities; P2 stores a fraction. Pure."""
    return {i: (p["volatility"], 100 * p2[i], abs(p["volatility"] - 100 * p2[i])) for i, p in profiles.items()
            if p.get("volatility") is not None and p2.get(i) is not None}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sample", type=int, default=20, help="ISINs listed per pair (default 20)")
    args = ap.parse_args(argv)
    from shared.env_guard import require_db_driver
    require_db_driver()
    from shared.db import get_connection
    conn = get_connection()
    try:
        if not conn.execute("SELECT to_regclass('silver.fund_factsheet_profile') IS NOT NULL").fetchone()[0]:
            print("silver.fund_factsheet_profile is absent: the owner applies scripts/mig/fondos/migrate_factsheet_fields.py --apply", file=sys.stderr)
            return RC_ABSENT
        rows = conn.execute(
            "SELECT DISTINCT ON (p.isin) p.isin, p.as_of, p.currency, p.share_type, p.horizon_years, p.ogc_pct, p.risk_level, p.mgmt_fee_pct,"
            " p.volatility, m.fund_currency, m.accumulation_policy, m.recommended_holding_period, m.ongoing_charge_recurrent, m.srri,"
            " m.management_fee_pct FROM silver.fund_factsheet_profile p JOIN silver.fund_master m ON m.isin = p.isin AND m.in_current_universe = 1"
            " WHERE p.distributor = 'DB' ORDER BY p.isin, p.as_of DESC").fetchall()
        p2 = {r[0]: r[1] for r in conn.execute(
            "SELECT DISTINCT ON (isin) isin, value FROM gold.fund_metrics WHERE metric = 'vol_ann' AND horizon = 'rolling_3y'"
            " AND value IS NOT NULL ORDER BY isin, calculation_date DESC").fetchall()}
    finally:
        conn.close()
    profiles, master, as_of = {}, {}, set()
    for r in rows:
        r = tuple(r)
        as_of.add(r[1])
        profiles[r[0]] = dict(zip(("currency", "share_type", "horizon_years", "ogc_pct", "risk_level", "mgmt_fee_pct", "volatility"), r[2:9]))
        master[r[0]] = dict(zip(ff.KID_PAIR_COLUMNS, r[9:]))
    print(f"profiles {len(profiles)} (as_of {min(as_of) if as_of else '-'} .. {max(as_of) if as_of else '-'}) | P2 rolling_3y volatilities {len(p2)}")
    print("KIID pairs (disagree / compared):")
    pairs = ff.summarise_pairs({i: ff.kid_pairs(p, master[i]) for i, p in profiles.items()}, sample=args.sample)
    for k, v in sorted(pairs.items()):
        print(f"  {k:22s} {v['disagree']:5d} / {v['compared']:5d} ({100 * v['disagree'] / v['compared']:4.1f}%)  {', '.join(v['sample'])}")
    gaps = vol_gaps(profiles, p2)
    if gaps:
        far = sorted(gaps.items(), key=lambda t: -t[1][2])
        n_far = sum(1 for _, g in far if g[2] > ff.VOL_TOL_PP)
        print(f"P2 volatility (3 years): {n_far} / {len(gaps)} beyond {ff.VOL_TOL_PP} pp ({100 * n_far / len(gaps):4.1f}%), median gap "
              f"{statistics.median(g[2] for g in gaps.values()):.2f} pp; largest:")
        for i, (a, b, g) in far[: args.sample]:
            print(f"  {i}  factsheet {a:7.2f}%  P2 {b:7.2f}%  gap {g:6.2f} pp")
    else:
        print("P2 volatility: nothing to compare")
    return RC_OK


if __name__ == "__main__":
    sys.exit(main())
