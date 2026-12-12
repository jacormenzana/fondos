"""Plan B5 session 2, control 2 (FND-0471): the live engine (stored P2 metrics -> fund_scorer) against the PIT engine (pit_metrics / pit_peer_metrics ->
pit_scores) over ONE universe. Read-only on the database; it reads (and on a miss adds content-addressed entries to) the PIT parquet cache.

  latest   the last PIT evaluation date: the live scoring frame (`fund_scorer.load_fund_metrics_for_scoring`, the stored P2 values the DRAFT was scored on)
           vs the PIT frame of that date (full universe, `compute_pit_scores(frames_out=...)`), restricted to the funds present in both; per column: cells
           compared, cells within 1e-12, max |d|. Then BOTH frames are scored with `score_funds_from_df` on that common set and the same regime, and the
           eligible sets, exclusion reasons and composite scores are compared; each live column is swapped into the PIT frame alone to attribute the score
           differences to one input.
  history  2019-12-31 and 2024-06-30: the per-fund metrics recomputed with the session-1 independent kernel (`b5_metric_basis.own_metrics`, equal to the
           stored P2 values to 1.3e-15) on the NAV up to the date, the Sharpe on the period-mean rate (D1 ON) and the real return with and without the PIT's
           CPI lag, vs the PIT frame of the date. Peer metrics at past dates need a P2 run on truncated inputs: NOT TESTABLE here (plan B6).
Usage: python scripts/audit/p3/b5_engine_parity.py [--out-dir out/audit/b5]
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parents[3]
for _p in (str(_ROOT), str(Path(__file__).resolve().parent), str(_ROOT / "scripts" / "audit" / "p2"), str(_ROOT / "proyecto2")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from b5_metric_basis import month_ord, own_metrics, rf_mean                       # noqa: E402  (session-1 independent kernel)
from proyecto3.src import fund_scorer                                             # noqa: E402
from proyecto3.src.pit_backtest import drop_unreached_months, last_complete_month_end   # noqa: E402
from proyecto3.src.pit_cache import ParquetCache                                  # noqa: E402
from proyecto3.src.pit_inputs import (iter_daily_chunks, load_attributes, load_fx_exposed, load_ipc,   # noqa: E402
                                      load_nav_panel, load_rate_deposit)
from proyecto3.src.pit_run import PitInputs, compute_pit_scores                   # noqa: E402
from proyecto3.src.regime_classifier import RegimeClassifier                      # noqa: E402
from shared.config import REGIME_PUBLICATION_LAG_MONTHS                           # noqa: E402
from shared.db import get_connection                                              # noqa: E402

TOL = 1e-12
HIST = ("2019-12-31", "2024-06-30")


def column_diff(a: pd.DataFrame, b: pd.DataFrame, cols) -> dict:
    out = {}
    for c in cols:
        x = pd.to_numeric(a[c], errors="coerce") if c in a.columns else None
        y = pd.to_numeric(b[c], errors="coerce") if c in b.columns else None
        if x is None or y is None:
            out[c] = {"missing_in": "live" if x is None else "pit"}
            continue
        both = x.notna() & y.notna()
        d = (x[both] - y[both]).abs()
        one = int((x.notna() ^ y.notna()).sum())
        out[c] = {"compared": int(both.sum()), "within_tol": int((d <= TOL).sum()), "max_abs": float(d.max()) if len(d) else None,
                  "median_abs": float(d.median()) if len(d) else None, "null_on_one_side": one,
                  "example": (str(d.idxmax()), float(x[d.idxmax()]), float(y[d.idxmax()])) if len(d) and d.max() > TOL else None}
    return out


def score_compare(sa: pd.DataFrame, sb: pd.DataFrame) -> dict:
    k = ["isin", "subportfolio"]
    m = sa[k + ["eligible", "score_final", "exclusion_reason"]].merge(sb[k + ["eligible", "score_final", "exclusion_reason"]], on=k, suffixes=("_live", "_pit"))
    el = m["eligible_live"].astype(bool) != m["eligible_pit"].astype(bool)
    both = m[m["eligible_live"].astype(bool) & m["eligible_pit"].astype(bool)]
    d = (both["score_final_live"].astype(float) - both["score_final_pit"].astype(float)).abs()
    reasons = (m.loc[el, "exclusion_reason_live"].fillna("").str.split(":").str[0] + " | " + m.loc[el, "exclusion_reason_pit"].fillna("").str.split(":").str[0])
    out = {"rows": int(len(m)), "eligibility_differs": int(el.sum()), "eligibility_reason_pairs": reasons.value_counts().head(10).to_dict(),
           "both_eligible": int(len(both)), "score_within_tol": int((d <= TOL).sum()), "score_max_abs": float(d.max()) if len(d) else None}
    for sub in ("Defensiva", "Equilibrada", "Dinamica"):
        a = sa[(sa["subportfolio"] == sub) & sa["eligible"].astype(bool)].sort_values("score_final", ascending=False)["isin"].head(10)
        b = sb[(sb["subportfolio"] == sub) & sb["eligible"].astype(bool)].sort_values("score_final", ascending=False)["isin"].head(10)
        out[f"top10_overlap_{sub}"] = int(len(set(a) & set(b)))
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out-dir", default=str(_ROOT / "out" / "audit" / "b5"))
    args = ap.parse_args(argv)
    conn = get_connection()
    conn.read_only = True
    t0 = time.perf_counter()
    clf = RegimeClassifier(conn, publication_lags=REGIME_PUBLICATION_LAG_MONTHS)
    hist = clf.classify_historical()
    nav = drop_unreached_months(load_nav_panel(conn, None))
    last = min(hist.index.max(), last_complete_month_end(nav.index.max()))
    at = pd.DatetimeIndex([pd.Timestamp(d) for d in HIST] + [last])
    attrs = load_attributes(conn, None)
    ipc, rate = load_ipc(conn), load_rate_deposit(conn)
    inputs = PitInputs(nav=nav, attrs=attrs, ipc=ipc, rate=rate, daily_chunks=lambda: iter_daily_chunks(conn, list(nav.columns)),
                       fx_exposed=load_fx_exposed(conn, list(attrs.index)))
    frames: dict = {}
    run = compute_pit_scores(inputs, at, hist["regime"], ParquetCache(_ROOT / "proyecto3" / "cache" / "pit", enabled=True), frames_out=frames)
    rep = {"dates": [str(d.date()) for d in at], "pit_cache_hits": run.cache_hits, "pit_s": round(time.perf_counter() - t0, 1)}

    # ---------------- latest date: live frame vs PIT frame, then scores on one universe ----------------
    reg_live = RegimeClassifier(conn).classify_current().regime
    reg_pit = str(hist["regime"].loc[:last].iloc[-1])
    with contextlib.redirect_stdout(io.StringIO()):
        live = fund_scorer.load_fund_metrics_for_scoring(conn, regime=reg_live)
    pit = frames[last]
    common = live.index.intersection(pit.index)
    metric_cols = [c for c in ("return_ann_real", "sharpe", "max_dd", "srri_nav", "alpha_persistence", "capture_ratio", "momentum_rank") if c in pit.columns]
    short_cols = [c for c in pit.columns if c not in metric_cols and pd.api.types.is_numeric_dtype(pit[c]) and c in live.columns]
    rep["latest"] = {"date": str(last.date()), "regime_live": reg_live, "regime_pit_label": reg_pit, "funds_live": int(len(live)), "funds_pit": int(len(pit)),
                     "common": int(len(common)), "live_only": int(len(live.index.difference(pit.index))), "pit_only": int(len(pit.index.difference(live.index))),
                     "pit_only_retired": int((attrs["In_Current_Universe"].reindex(pit.index.difference(live.index)) != 1).sum()),
                     "columns": column_diff(live.loc[common], pit.loc[common], metric_cols + short_cols),
                     "object_columns": {c: int((live.loc[common, c].astype(str) != pit.loc[common, c].astype(str)).sum())
                                        for c in pit.columns if c in live.columns and not pd.api.types.is_numeric_dtype(pit[c])},
                     "live_only_columns": sorted(set(live.columns) - set(pit.columns))[:40]}
    with contextlib.redirect_stdout(io.StringIO()):
        cols_pit = list(pit.columns)
        live_frame = live.loc[common].copy()
        s_live = fund_scorer.score_funds_from_df(live_frame, reg_live, verbose=False)
        s_pit = fund_scorer.score_funds_from_df(pit.loc[common].copy(), reg_live, verbose=False)
        rep["latest"]["scores_same_regime"] = score_compare(s_live, s_pit)
        att = {}
        for c in metric_cols:
            swapped = pit.loc[common].copy()
            swapped[c] = live_frame[c]
            s_sw = fund_scorer.score_funds_from_df(swapped, reg_live, verbose=False)
            att[c] = score_compare(s_live, s_sw)["score_within_tol"]
        rep["latest"]["score_agreement_after_swapping_one_live_column_into_pit"] = att
        all_live = live_frame.copy()
        for c in cols_pit:
            if c not in all_live.columns:
                all_live[c] = pit.loc[common, c]
        rep["latest"]["pit_columns_missing_in_live"] = sorted(set(cols_pit) - set(live.columns))

    # ---------------- history: independent kernel vs PIT frames ----------------
    rf_by_month = dict(zip(month_ord(rate["date"]), rate["rate"]))
    ipc_m = pd.Series(ipc["ipc_index"].to_numpy(), index=month_ord(ipc["date"]))
    lag = REGIME_PUBLICATION_LAG_MONTHS.get("ipc_index", 0)
    ipc_lag = pd.Series(ipc_m.to_numpy(), index=ipc_m.index + lag)
    # ---------------- live engine = the kernel on the live NAV view (open month included, no CPI lag): attributes the latest-date gap ----------------
    nav_live = load_nav_panel(conn, None)                         # P2's view: the newest intra-month NAV is kept (owner ruling 11-29 r1)
    kl = {}
    for isin in common:
        s = nav_live[isin].dropna() if isin in nav_live.columns else pd.Series(dtype=float)
        if len(s) < 2:
            continue
        m = own_metrics(s.index, s.to_numpy(), rf_by_month, ipc_m)
        mo = month_ord(s.index)
        rfm = rf_mean(int(mo[0]), int(mo[-1]), rf_by_month)
        kl[isin] = {"max_dd": m.get("max_dd"), "sharpe": (m["return_ann"] - rfm) / m["vol_ann"] if m.get("vol_ann") else np.nan,
                    "return_ann_real": m.get("return_ann_real")}
    kl = pd.DataFrame.from_dict(kl, orient="index")
    after = int((nav_live.loc[nav_live.index > last, list(common)].notna().any()).sum())
    rep["latest"]["live_vs_kernel_on_live_nav"] = {"funds_with_a_nav_after_" + str(last.date()): after,
                                                   "columns": column_diff(live.loc[kl.index], kl, ["max_dd", "sharpe", "return_ann_real"])}
    rep["latest"]["examples"] = {"data_suspect_reason": [(i, repr(live.at[i, "data_suspect_reason"]) if "data_suspect_reason" in live.columns else None,
                                                          repr(pit.at[i, "data_suspect_reason"])) for i in list(common[:3])],
                                 "srri_nav_IE000TIEV753": [live["srri_nav"].get("IE000TIEV753"), pit["srri_nav"].get("IE000TIEV753")]}
    rep["history"] = {}
    for d in list(HIST) + [str(last.date())]:
        t = pd.Timestamp(d)
        fr = frames[t]
        rows = {}
        for isin in fr.index:
            s = nav[isin].loc[:t].dropna()
            if len(s) < 2:
                continue
            m = own_metrics(s.index, s.to_numpy(), rf_by_month, ipc_m)
            ml = own_metrics(s.index, s.to_numpy(), rf_by_month, ipc_lag)
            mo = month_ord(s.index)
            rfm = rf_mean(int(mo[0]), int(mo[-1]), rf_by_month)
            rows[isin] = {"max_dd": m.get("max_dd"), "sharpe": (m["return_ann"] - rfm) / m["vol_ann"] if m.get("vol_ann") else np.nan,
                          "return_ann_real": ml.get("return_ann_real"), "return_ann_real_no_cpi_lag": m.get("return_ann_real")}
        k = pd.DataFrame.from_dict(rows, orient="index")
        cmp_ = column_diff(k, fr.loc[k.index], ["max_dd", "sharpe", "return_ann_real"])
        nolag = k[["return_ann_real_no_cpi_lag"]].rename(columns={"return_ann_real_no_cpi_lag": "return_ann_real"})
        cmp_["return_ann_real (kernel WITHOUT the CPI lag, as live P2)"] = column_diff(nolag, fr.loc[k.index], ["return_ann_real"])["return_ann_real"]
        rep["history"][d] = {"funds": int(len(k)), "columns": cmp_}
        if "sharpe" in cmp_ and cmp_["sharpe"].get("example"):
            i = cmp_["sharpe"]["example"][0]
            s = nav[i].loc[:t].dropna()
            rep["history"][d]["sharpe_worst_case"] = {"isin": i, "rows": int(len(s)), "first": str(s.index[0].date()), "last": str(s.index[-1].date()),
                                                      "month_gaps": int((np.diff(month_ord(s.index)) > 1).sum())}
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "b5_engine_parity.json").write_text(json.dumps(rep, indent=1, default=str), encoding="utf-8")
    print(json.dumps(rep, indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
