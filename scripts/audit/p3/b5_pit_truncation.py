"""Plan B5 session 1 (FND-0471): end-to-end truncation test of the point-in-time scoring chain. Read-only.

The contract of every PIT calculation: a value dated t uses only data dated <= t. Test: run pit_run.compute_pit_scores (no cache) on a sample panel
twice, once with every input (monthly NAV, daily NAV, CPI, deposit rate) and once with the same inputs cut at T, then compare, for every evaluation
date <= T, (a) the metric frame each date is scored on (frames_out: every risk, peer, momentum and short-gate metric the scorer reads) and (b) the
final scores. Any difference is a look-ahead. The regime history and today's attributes (fund_master, fx exposure) are the same in both runs: their
point-in-time status is a separate cell (publication lags, session 2; attributes are a documented look-ahead).

Usage: python scripts/audit/p3/b5_pit_truncation.py [--cut 2019-12-31 --cut 2024-06-30] [--out-dir out/audit/b5]
Sample: the newest DRAFT's funds + 4 in-universe funds per Fund_Nature in md5 order (the sample of scripts/audit/p2/b5_metric_basis.py).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parents[3]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from shared.config import REGIME_PUBLICATION_LAG_MONTHS                    # noqa: E402
from shared.db import get_connection                                         # noqa: E402
from proyecto3.src.pit_backtest import drop_unreached_months, last_complete_month_end   # noqa: E402
from proyecto3.src.pit_cache import ParquetCache                             # noqa: E402
from proyecto3.src.pit_inputs import (iter_daily_chunks, load_attributes, load_fx_exposed, load_ipc,   # noqa: E402
                                      load_nav_panel, load_rate_deposit)
from proyecto3.src.pit_run import PitInputs, compute_pit_scores              # noqa: E402
from proyecto3.src.regime_classifier import RegimeClassifier                 # noqa: E402

SAMPLE_PER_NATURE = 4
KEYS = ["as_of", "isin", "subportfolio"]


def sample_isins(conn) -> list:
    draft = conn.execute("SELECT scenario_id FROM gold.portfolio_scenarios WHERE status = 'DRAFT' ORDER BY created_at DESC, scenario_id DESC LIMIT 1").fetchone()
    held = [r[0] for r in conn.execute("SELECT DISTINCT isin FROM gold.portfolio_weights WHERE scenario_id = %s", (draft[0],)).fetchall()] if draft else []
    rows = conn.execute("""
        SELECT isin FROM (
          SELECT fm.isin, row_number() OVER (PARTITION BY fm.fund_nature ORDER BY md5(fm.isin)) AS k
          FROM fund_master fm
          WHERE fm.in_current_universe = 1 AND fm.fund_nature IS NOT NULL
            AND EXISTS (SELECT 1 FROM fund_metrics x WHERE x.isin = fm.isin AND x.metric = 'sharpe' AND x.horizon = 'since_inception')
        ) s WHERE k <= %s""", (SAMPLE_PER_NATURE,)).fetchall()
    return sorted(set(held) | {r[0] for r in rows})


def cut_frame(df, cut, col="date"):
    return None if df is None else df[pd.to_datetime(df[col]) <= cut].reset_index(drop=True)


def frame_diff(a: dict, b: dict, cut) -> dict:
    """a, b: {date: metric frame}. For each shared date <= cut, the columns whose values differ (NaN == NaN)."""
    bad, n_dates = {}, 0
    for d in sorted(set(a) & set(b)):
        if pd.Timestamp(d) > cut:
            continue
        n_dates += 1
        fa, fb = a[d], b[d]
        if not isinstance(fa, pd.DataFrame):
            continue
        idx = fa.index.union(fb.index)
        cols = fa.columns.union(fb.columns)
        A, B = fa.reindex(index=idx, columns=cols), fb.reindex(index=idx, columns=cols)
        for c in cols:
            x, y = A[c], B[c]
            if pd.api.types.is_numeric_dtype(x) and pd.api.types.is_numeric_dtype(y):
                xv, yv = x.to_numpy(dtype=float), y.to_numpy(dtype=float)
                diff = ~((xv == yv) | (np.isnan(xv) & np.isnan(yv)))
            else:
                diff = ~((x.astype(str) == y.astype(str)).to_numpy())
            if diff.any():
                e = bad.setdefault(str(c), {"n_cells": 0, "n_dates": 0, "first_date": str(pd.Timestamp(d).date()), "example": None})
                e["n_cells"] += int(diff.sum())
                e["n_dates"] += 1
                if e["example"] is None:
                    i = idx[np.argmax(diff)]
                    e["example"] = {"date": str(pd.Timestamp(d).date()), "isin": str(i), "full": str(A.at[i, c]), "cut": str(B.at[i, c])}
    return {"n_dates_compared": n_dates, "columns_differing": bad}


def score_diff(sa: pd.DataFrame, sb: pd.DataFrame, cut) -> dict:
    sa = sa[pd.to_datetime(sa["as_of"]) <= cut]
    sb = sb[pd.to_datetime(sb["as_of"]) <= cut]
    keys = [k for k in KEYS if k in sa.columns]
    m = sa.merge(sb, on=keys, how="outer", suffixes=("_full", "_cut"), indicator=True)
    out = {"rows_full": int(len(sa)), "rows_cut": int(len(sb)), "rows_only_one_side": int((m["_merge"] != "both").sum()), "columns_differing": {}}
    both = m[m["_merge"] == "both"]
    for c in [c for c in sa.columns if c not in keys]:
        x, y = both[f"{c}_full"], both[f"{c}_cut"]
        if pd.api.types.is_numeric_dtype(x) and pd.api.types.is_numeric_dtype(y):
            xv, yv = x.to_numpy(dtype=float), y.to_numpy(dtype=float)
            diff = ~((xv == yv) | (np.isnan(xv) & np.isnan(yv)))
        else:
            diff = ~((x.astype(str) == y.astype(str)).to_numpy())
        if diff.any():
            out["columns_differing"][c] = int(diff.sum())
    return out


def run_once(inputs: PitInputs, at, regime, frames: dict):
    cache = ParquetCache(_ROOT / "proyecto3" / "cache" / "pit_b5_unused", enabled=False)
    return compute_pit_scores(inputs, at, regime, cache, frames_out=frames)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--cut", action="append", default=None)
    ap.add_argument("--start", default="2005-01-31")
    ap.add_argument("--out-dir", default=str(_ROOT / "out" / "audit" / "b5"))
    args = ap.parse_args(argv)
    cuts = [pd.Timestamp(c) for c in (args.cut or ["2019-12-31", "2024-06-30"])]
    conn = get_connection()
    conn.read_only = True
    isins = sample_isins(conn)
    nav = drop_unreached_months(load_nav_panel(conn, isins))
    attrs = load_attributes(conn, isins)
    ipc, rate = load_ipc(conn), load_rate_deposit(conn)
    fx = load_fx_exposed(conn, list(attrs.index))
    daily = pd.concat(list(iter_daily_chunks(conn, list(nav.columns))), ignore_index=True)
    hist = RegimeClassifier(conn, publication_lags=REGIME_PUBLICATION_LAG_MONTHS).classify_historical()
    last = min(hist.index.max(), last_complete_month_end(nav.index.max()))
    at = pd.date_range(pd.Timestamp(args.start) + pd.offsets.MonthEnd(0), last, freq=pd.offsets.MonthEnd())

    t0 = time.perf_counter()
    full_frames: dict = {}
    full = run_once(PitInputs(nav=nav, attrs=attrs, ipc=ipc, rate=rate, daily_chunks=lambda: [daily], fx_exposed=fx), at, hist["regime"], full_frames)
    report = {"sample": {"n": len(isins), "isins": isins}, "dates": [str(at[0].date()), str(at[-1].date())], "full_run_s": round(time.perf_counter() - t0, 1),
              "rows_full": int(len(full.scores)), "cuts": {}}
    for cut in cuts:
        t0 = time.perf_counter()
        frames: dict = {}
        inp = PitInputs(nav=nav[nav.index <= cut], attrs=attrs, ipc=cut_frame(ipc, cut), rate=cut_frame(rate, cut),
                        daily_chunks=(lambda c=cut: [daily[daily["date"] <= c]]), fx_exposed=fx)
        run = run_once(inp, at[at <= cut], hist["regime"], frames)
        report["cuts"][str(cut.date())] = {"run_s": round(time.perf_counter() - t0, 1), "frames": frame_diff(full_frames, frames, cut),
                                           "scores": score_diff(full.scores, run.scores, cut)}
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "b5_pit_truncation.json").write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "sample"}, indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
