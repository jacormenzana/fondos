# shared/nav_currency_label.py
# -*- coding: utf-8 -*-
"""
FND-0501: keep the `nav_currency` label of the stored NAV rows equal to the class currency (`fund_master.fund_currency`).

Why: the label is not a fact from the source. nav_discovery copies `fund_master.fund_currency` into `nav_currency` AT WRITE TIME and a delta update
rewrites only the newest rows, so when P1 corrects a class currency the older rows keep the old copy (plan B4, doc/audit/AUDIT_B4_FX_SURVIVORSHIP.md, C1;
FND-0501 logs 3994, 3998). Nothing computes from the label: the EUR view (shared/eur_nav.py) converts every row from `fund_master.fund_currency`. So a
relabel changes no NAV value, no metric and no P2 input fingerprint, and it leaves `ingested_at` alone (the freshness checks read it).

Which rows (a generic rule, no ISIN named): every monthly and daily row whose label differs from a KNOWN `fund_master.fund_currency`, of a fund whose
daily series proves it is quoted in one currency throughout:
  - the daily series changes label at least once (the change is the test point), and
  - at every label change the one-step price move is at most MAX_STEP (an FX-sized step means the values themselves may change currency there), and
  - the newest daily row already carries `fund_currency` (written with today's class currency).
A fund that fails a condition is HELD and reported with its reason; a fund with an unknown class currency (NULL) is not touched (owner decision D3: it
is excluded from EUR scoring, and there is nothing to relabel it to). Relabelling twice changes nothing.

Callers: nav_discovery (every load / update / recalculate-monthly run ends with `sync_labels`, switch NAV_CURRENCY_RELABEL_ENABLED) and the one-shot
CLI scripts/mig/fondos/relabel_nav_currency.py (dry run, --check, --apply).
"""
from __future__ import annotations

# Largest one-step price move accepted at a label change. Below every EUR cross a class here is quoted in (USD, GBP, CHF, JPY... move 5 % to >50 % at a
# currency switch); above the one-business-day moves measured at the 32 live label changes (-0.85 % .. +0.85 %, FND-0501 logs 3994, 3996).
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

# Two literal statements (not one template over TABLES), so the SQL EXPLAIN sweep checks both.
_SQL_UPDATE_MONTHLY = """
UPDATE bronze.fund_nav_monthly n SET nav_currency = fm.fund_currency
  FROM silver.fund_master fm
 WHERE fm.isin = n.isin AND n.isin = ANY(%s)
   AND fm.fund_currency IS NOT NULL AND n.nav_currency IS DISTINCT FROM fm.fund_currency"""

_SQL_UPDATE_DAILY = """
UPDATE bronze.fund_nav_daily n SET nav_currency = fm.fund_currency
  FROM silver.fund_master fm
 WHERE fm.isin = n.isin AND n.isin = ANY(%s)
   AND fm.fund_currency IS NOT NULL AND n.nav_currency IS DISTINCT FROM fm.fund_currency"""


def _as_dict(row, names: tuple) -> dict:
    return dict(zip(names, row)) if isinstance(row, tuple) else dict(row)


def plan(conn) -> dict:
    """{'relabel': {isin: info}, 'held': {isin: info}}; info = fund_currency ('to'), universe flag, monthly / daily row counts, max_step, and for a held
    fund its reason. Read-only."""
    rows = [_as_dict(r, ("isin", "fund_currency", "in_current_universe", "monthly", "daily")) for r in conn.execute(_SQL_MISLABELLED).fetchall()]
    isins = [r["isin"] for r in rows]
    steps = {}
    if isins:
        for s in conn.execute(_SQL_STEPS, (isins,)).fetchall():
            s = _as_dict(s, ("isin", "changes", "max_step", "newest_label"))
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
    done = {"bronze.fund_nav_monthly": conn.execute(_SQL_UPDATE_MONTHLY, (isins,)).rowcount if isins else 0}
    done["bronze.fund_nav_daily"] = conn.execute(_SQL_UPDATE_DAILY, (isins,)).rowcount if isins else 0
    for table in TABLES:
        if done[table] != want[table]:
            raise RuntimeError(f"{table}: relabelled {done[table]}, planned {want[table]}: concurrent writer?")
    return done


def report(p: dict) -> str:
    """The plan as text: one summary line per group, then one line per fund (a held fund with its reason)."""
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


def sync_labels(conn, dry_run: bool = False) -> dict:
    """The end-of-run step of nav_discovery: relabel every candidate in ONE transaction of its own and commit; with dry_run only plan. Never raises: the
    label is cosmetic, so a failure is reported and rolled back and the NAV run goes on. Returns {'relabelled': {table: rows}, 'held': {isin: reason},
    'error': text or None}. A no-op returning {} while NAV_CURRENCY_RELABEL_ENABLED is False."""
    from shared import config
    if not getattr(config, "NAV_CURRENCY_RELABEL_ENABLED", False):
        return {}
    try:
        p = plan(conn)
        done = {t: 0 for t in TABLES} if dry_run else apply(conn, p)
        if dry_run:
            conn.rollback()
        else:
            conn.commit()
        return {"relabelled": done, "planned": {isin: i["to"] for isin, i in p["relabel"].items()},
                "held": {isin: i["reason"] for isin, i in p["held"].items()}, "error": None}
    except Exception as exc:                                       # noqa: BLE001 -- cosmetic label: report, never fail the NAV run
        try:
            conn.rollback()
        except Exception:                                          # noqa: BLE001 -- a connection that cannot roll back must not fail the run either
            pass
        return {"relabelled": {}, "planned": {}, "held": {}, "error": f"{type(exc).__name__}: {str(exc)[:200]}"}
