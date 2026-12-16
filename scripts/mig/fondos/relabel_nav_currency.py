#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
relabel_nav_currency.py -- FND-0501 one-shot: bring the stale `nav_currency` label of the stored NAV rows back in line with the class currency.

    python scripts/mig/fondos/relabel_nav_currency.py            # DRY RUN: lists what would be relabelled and what is held, changes nothing
    python scripts/mig/fondos/relabel_nav_currency.py --check    # read-only DQ check: exit 3 while any row is mislabelled (relabel candidates or held)
    python scripts/mig/fondos/relabel_nav_currency.py --apply    # relabels the candidates in one transaction (owner)

Why: the label is not a fact from the source. nav_discovery copies `fund_master.fund_currency` into `nav_currency` AT WRITE TIME and a delta update
rewrites only the newest rows, so when P1 corrects a class currency the older rows keep the old copy (plan B4, doc/audit/AUDIT_B4_FX_SURVIVORSHIP.md, C1;
FND-0501 log 3994). Nothing computes from the label: the EUR view (shared/eur_nav.py) converts every row from `fund_master.fund_currency`. So the relabel
changes no NAV value, no metric and no P2 input fingerprint, and it leaves `ingested_at` alone (the freshness checks read it).

Which rows (a generic rule, no ISIN named): every monthly and daily row whose label differs from a KNOWN `fund_master.fund_currency`, of a fund whose
daily series proves it is quoted in one currency throughout:
  - the daily series changes label at least once (the change is the test point), and
  - at every label change the one-step price move is at most MAX_STEP (an FX-sized step means the values themselves may change currency there), and
  - the newest daily row already carries `fund_currency` (written with today's class currency).
A fund that fails a condition is HELD and reported with its reason; a fund with an unknown class currency (NULL) is not touched (owner decision D3: it
is excluded from EUR scoring, and there is nothing to relabel it to). A second --apply relabels nothing.
Runs with FONDOS_PG_DSN (fondos_app, DML). Exit codes: 0 ok (or dry run, or --check clean), 1 failed (rolled back), 2 a table is absent, 3 --check found rows.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

# Largest one-step price move accepted at a label change. Below every EUR cross a class here is quoted in (USD, GBP, CHF, JPY... move 5 % to >50 % at a
# currency switch); above the one-business-day moves measured at the 19 live label changes (-0.85 % .. +0.23 %, FND-0501 log 3994).
MAX_STEP = 0.03

TABLES = ("bronze.fund_nav_monthly", "bronze.fund_nav_daily")

_SQL_MISLABELLED = """
SELECT x.isin, fm.fund_currency, fm.in_current_universe,
       count(*) FILTER (WHERE x.t = 'm') AS monthly, count(*) FILTER (WHERE x.t = 'd') AS daily
  FROM (SELECT isin, nav_currency, 'm' AS t FROM bronze.fund_nav_monthly
        UNION ALL
        SELECT isin, nav_currency, 'd' AS t FROM bronze.fund_nav_daily) x
  JOIN silver.fund_master fm ON fm.isin = x.isin
 WHERE fm.fund_currency IS NOT NULL AND x.nav_currency IS DISTINCT FROM fm.fund_currency
 GROUP BY x.isin, fm.fund_currency, fm.in_current_universe
 ORDER BY x.isin"""

_SQL_STEPS = """
WITH d AS (
  SELECT isin, nav, nav_currency AS c,
         lag(nav) OVER w AS pn, lag(nav_currency) OVER w AS pc, row_number() OVER w AS rn,
         row_number() OVER (PARTITION BY isin ORDER BY date DESC) AS newest
    FROM bronze.fund_nav_daily
   WHERE isin = ANY(%s)
  WINDOW w AS (PARTITION BY isin ORDER BY date))
SELECT isin,
       count(*) FILTER (WHERE rn > 1 AND c IS DISTINCT FROM pc) AS changes,
       max(abs(nav / NULLIF(pn, 0) - 1)) FILTER (WHERE rn > 1 AND c IS DISTINCT FROM pc) AS max_step,
       max(c) FILTER (WHERE newest = 1) AS newest_label
  FROM d GROUP BY isin"""

_SQL_UPDATE = """
UPDATE {table} n SET nav_currency = fm.fund_currency
  FROM silver.fund_master fm
 WHERE fm.isin = n.isin AND n.isin = ANY(%s)
   AND fm.fund_currency IS NOT NULL AND n.nav_currency IS DISTINCT FROM fm.fund_currency"""


def plan(conn) -> dict:
    """{'relabel': {isin: info}, 'held': {isin: info}}; info = fund_currency, universe flag, monthly / daily row counts, max_step, reason. Read-only."""
    rows = [dict(r) if not isinstance(r, tuple) else dict(zip(("isin", "fund_currency", "in_current_universe", "monthly", "daily"), r))
            for r in conn.execute(_SQL_MISLABELLED).fetchall()]
    isins = [r["isin"] for r in rows]
    steps = {}
    if isins:
        for s in conn.execute(_SQL_STEPS, (isins,)).fetchall():
            s = dict(s) if not isinstance(s, tuple) else dict(zip(("isin", "changes", "max_step", "newest_label"), s))
            steps[s["isin"]] = s
    out: dict = {"relabel": {}, "held": {}}
    for r in rows:
        s = steps.get(r["isin"], {"changes": 0, "max_step": None, "newest_label": None})
        step = None if s["max_step"] is None else float(s["max_step"])
        info = {"to": r["fund_currency"], "universe": int(r["in_current_universe"] or 0), "monthly": int(r["monthly"]), "daily": int(r["daily"]),
                "max_step": step}
        if not s["changes"]:
            info["reason"] = "no label change in the daily series to test"
        elif step is None:
            info["reason"] = "no price on one side of a label change"
        elif step > MAX_STEP:
            info["reason"] = f"a {step:.1%} step at a label change: the values may change currency there"
        elif s["newest_label"] != r["fund_currency"]:
            info["reason"] = f"newest daily row labelled {s['newest_label']}, class currency {r['fund_currency']}"
        out["held" if "reason" in info else "relabel"][r["isin"]] = info
    return out


def apply(conn, p: dict) -> dict:
    """Relabels the plan's candidates in the caller's transaction (the caller commits, or rolls back on an exception). Raises when a count differs from
    the plan (a concurrent writer). Returns the rows relabelled per table."""
    isins = sorted(p["relabel"])
    want = {"bronze.fund_nav_monthly": sum(i["monthly"] for i in p["relabel"].values()),
            "bronze.fund_nav_daily": sum(i["daily"] for i in p["relabel"].values())}
    done = {}
    for table in TABLES:
        done[table] = conn.execute(_SQL_UPDATE.format(table=table), (isins,)).rowcount if isins else 0
        if done[table] != want[table]:
            raise RuntimeError(f"{table}: relabelled {done[table]}, planned {want[table]}: concurrent writer?")
    return done


def _report(p: dict) -> str:
    lines = []
    for kind in ("relabel", "held"):
        items = p[kind]
        lines.append(f"{kind.upper()}: {len(items)} fund(s), {sum(i['monthly'] for i in items.values())} monthly + "
                     f"{sum(i['daily'] for i in items.values())} daily row(s), {sum(i['universe'] for i in items.values())} in the universe")
        for isin, i in items.items():
            step = "-" if i["max_step"] is None else f"{i['max_step']:.2%}"
            lines.append(f"  {isin} -> {i['to']}  monthly {i['monthly']}  daily {i['daily']}  universe {i['universe']}  max step {step}"
                         + (f"  HELD: {i['reason']}" if "reason" in i else ""))
    return "\n".join(lines)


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
        print(_report(p))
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
