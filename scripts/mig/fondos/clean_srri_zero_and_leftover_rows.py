# -*- coding: utf-8 -*-
"""One-shot cleanup of fund_metrics after the 0-vs-NULL audit of P2 / P3 (FND-0438, 2026-12-13).

    python scripts/mig/fondos/clean_srri_zero_and_leftover_rows.py                # DRY RUN (default, read-only transaction): counts per step
    python scripts/mig/fondos/clean_srri_zero_and_leftover_rows.py --print-sql    # DRY RUN + the exact statements, parameters filled in
    python scripts/mig/fondos/clean_srri_zero_and_leftover_rows.py --apply        # CSV copy of every affected row first, then the two steps in ONE transaction, then the matviews

Why it exists: the code now writes NULL where the SRRI cannot be computed and deletes what an evaluated family no longer produces, but only for the funds P2 RECOMPUTES; a cache hit keeps its old rows. This brings
the stored rows to what a recompute would leave, without recomputing the universe (R-2 step 3: a data migration after the code fix). The steps, in order:

  1 srri_zero          UPDATE value = NULL where srri_nav = 0. The synthetic scale is 1-7: 0 was P2's "not computable".
  2 leftover_rows      DELETE the rows older than the version their fund and family were last EVALUATED on (control.fund_metric_family_state): P2 evaluated the family and did not write the row again. The same rule
                       as the readers' filter (`shared/metric_run_version.py`; a test keeps the SQL and that function equal). A fund or family without a state row is not judged, so a fund P2 no longer recomputes
                       keeps its last evaluation. The returns of -100 % or less, which no NAV series can produce, are all among them and the plan counts them apart.

Idempotent: after --apply every count is 0. Refuses to run while P2 is writing. Deletes derived, recomputable rows only, with the pipeline's own DML role; no DDL. Not part of any automatic flow: the owner runs
--apply. A DRAFT built before it no longer matches the stored metrics for the funds it touches (the lineage digest counts rows): rebuild the DRAFT afterwards.
"""
from __future__ import annotations

import argparse
import csv
import sys
from datetime import datetime
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[3]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from shared import config as _cfg                                                     # noqa: E402
from shared.db import get_connection                                                  # noqa: E402
from shared.p2_dq_gate import REGISTRY, family_of                                     # noqa: E402

RC_OK, RC_FAILED, RC_REFUSED = 0, 1, 3
ACTIVITY_WINDOW_MIN = 15
_VERSION_SQL = r"'^[0-9]{8}(\.[0-9]{8})?$'"                                           # metric_run_version._VERSION_RE
COLUMNS = ("isin", "metric", "horizon", "real_flag", "metric_version", "value", "source_rows", "calculation_date", "algorithm_version", "batch_id")

# Each step: (name, verb, FROM/WHERE). `m` = the affected rows. The SELECT, the UPDATE and the DELETE below share the predicate, so the dry run counts exactly what --apply changes.
_SRRI = "m.metric = 'srri_nav' AND m.value = 0"
_LEFTOVER = ("EXISTS (SELECT 1 FROM unnest(%(metrics)s::text[], %(families)s::text[]) AS k(metric, family) JOIN fund_metric_family_state s ON s.family = k.family "
             "WHERE k.metric = m.metric AND s.isin = m.isin AND s.metric_version = %(state_version)s "
             f"AND (m.algorithm_version IS NULL OR m.algorithm_version !~ {_VERSION_SQL} OR m.algorithm_version COLLATE \"C\" < s.family_token COLLATE \"C\"))")
_IMPOSSIBLE = "m.metric = ANY(%(returns)s) AND m.value <= -1"
STEPS = (("srri_zero", "UPDATE fund_metrics m SET value = NULL", _SRRI),
         ("leftover_rows", "DELETE FROM fund_metrics m", _LEFTOVER))
COUNTS = tuple((name, where) for name, _, where in STEPS) + (("  impossible returns", f"{_LEFTOVER} AND {_IMPOSSIBLE}"), ("impossible, NOT taken", f"NOT {_LEFTOVER} AND {_IMPOSSIBLE}"))


def parameters(conn) -> dict:
    """The metric -> family mapping of the metrics actually stored (the registry decides; a metric it does not know is left out, so never deleted) and the return metrics."""
    stored = [r[0] for r in conn.execute("SELECT DISTINCT metric FROM fund_metrics ORDER BY metric").fetchall()]
    known = [(m, family_of(m)) for m in stored if family_of(m)]
    if not _cfg.FAMILY_VERSIONING_ENABLED:
        known = []                                               # without per-family versioning P2 does not keep the state table: step 2 has nothing to compare with
    return {"metrics": [m for m, _ in known], "families": [f for _, f in known], "state_version": _cfg.METRIC_VERSION,
            "returns": sorted(m for m, d in REGISTRY.items() if d.lo == -1.0 and d.lo_open)}


def plan(conn, params: dict) -> dict:
    """{step: {rows, funds, rows_in_universe, funds_in_universe}}. Read-only. A row of step 1 that step 2 deletes is counted in both. The impossible returns are counted
    inside step 2 and outside it: a row outside would be one a current run wrote, a calculation defect to investigate, never to purge."""
    out = {}
    for name, where in COUNTS:
        r = conn.execute("SELECT count(*), count(DISTINCT m.isin), count(*) FILTER (WHERE f.in_current_universe = 1), count(DISTINCT m.isin) FILTER (WHERE f.in_current_universe = 1) "
                         f"FROM fund_metrics m LEFT JOIN fund_master f ON f.isin = m.isin WHERE {where}", params).fetchone()
        out[name] = dict(zip(("rows", "funds", "rows_in_universe", "funds_in_universe"), (int(x) for x in r)))
    return out


def export(conn, params: dict, path: Path) -> int:
    """Every affected row as stored now, with the step that takes it: the way back if a step turns out to be wrong."""
    path.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(("step",) + COLUMNS)
        for name, _, where in STEPS:
            for r in conn.execute(f"SELECT {', '.join('m.' + c for c in COLUMNS)} FROM fund_metrics m WHERE {where} ORDER BY m.isin, m.metric, m.horizon, m.real_flag", params).fetchall():
                w.writerow((name,) + tuple(r))
                n += 1
    return n


def apply(conn, params: dict) -> dict:
    """The steps in the caller's transaction (the caller commits). Returns the rows changed per step."""
    return {name: int(conn.execute(f"{verb} WHERE {where}", params).rowcount) for name, verb, where in STEPS}


def statements(conn, params: dict) -> str:
    """The exact SQL, parameters filled in, as psql would take it."""
    import psycopg
    cur = psycopg.ClientCursor(conn)
    return "BEGIN;\n" + "\n".join(f"-- {name}\n{cur.mogrify(f'{verb} WHERE {where}', params)};" for name, verb, where in STEPS) + "\nCOMMIT;\nSELECT control.refresh_gold_matviews();"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--apply", action="store_true", help="change the rows (default: dry run, counts only)")
    ap.add_argument("--print-sql", action="store_true", help="also print the exact statements")
    ap.add_argument("--export", default=None, help="CSV copy of the affected rows written before --apply (default: out/mig/clean_srri_zero_and_leftover_rows_<timestamp>.csv)")
    args = ap.parse_args(argv)
    conn = get_connection()
    if not args.apply:
        conn.read_only = True                                    # the server refuses any write on a dry run
    params = parameters(conn)
    for name, c in plan(conn, params).items():
        print(f"{name:22s} rows={c['rows']:>6} funds={c['funds']:>5}   in universe: rows={c['rows_in_universe']:>6} funds={c['funds_in_universe']:>5}")
    if args.print_sql:
        print("\n" + statements(conn, params))
    if not args.apply:
        print("\nDRY RUN: nothing written. Add --apply (owner) to make these changes.")
        return RC_OK
    recent = conn.execute("SELECT count(*) FROM p2_pipeline_log WHERE created_at > now() - make_interval(mins => %s)", (ACTIVITY_WINDOW_MIN,)).fetchone()[0]
    if recent:
        conn.rollback()
        print(f"REFUSED: {recent} p2_pipeline_log rows in the last {ACTIVITY_WINDOW_MIN} min; P2 appears to be running. Nothing written.", file=sys.stderr)
        return RC_REFUSED
    path = Path(args.export) if args.export else _ROOT / "out" / "mig" / f"clean_srri_zero_and_leftover_rows_{datetime.now():%Y%m%d%H%M%S}.csv"
    try:
        print(f"\ncopy of the affected rows: {path} ({export(conn, params, path)} rows)")
        done = apply(conn, params)
        conn.commit()
    except Exception as exc:
        conn.rollback()
        print(f"FAILED, rolled back (nothing changed): {type(exc).__name__}: {exc}", file=sys.stderr)
        return RC_FAILED
    print("CHANGED:", ", ".join(f"{k}={v}" for k, v in done.items()))
    try:
        conn.execute("SELECT control.refresh_gold_matviews()")
        conn.commit()
        print("gold.mv_* refreshed")
    except Exception as exc:                                     # the rows are right; the BI views catch up at the next P2 run
        conn.rollback()
        print(f"WARNING: the matviews were not refreshed ({type(exc).__name__}); the next P2 run does it", file=sys.stderr)
    return RC_OK


if __name__ == "__main__":
    raise SystemExit(main())
