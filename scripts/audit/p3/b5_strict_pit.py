"""Plan B5 session 2, control 1 (FND-0471): strict point-in-time test of the whole PIT chain, from raw inputs to the final weights. Read-only.

Session 1 (`b5_pit_truncation.py`) cut the NAV / CPI / rate inputs and compared the metric frames and the scores, with today's regime history in both
runs. This script cuts EVERY time-dated input at T (monthly NAV and FX rates BEFORE the EUR conversion and the month-end labels, daily NAV, series_macro
rows before the regime classifier and the macro-factor builder derive anything) and compares, for every date <= T:
  (a) the EUR-view, month-end-labelled monthly NAV panel;
  (b) the regime history (every column the builder and the objective read) and the known-at-t objective;
  (c) the group-B macro betas (pit_macro.expanding_macro_metrics, the production regression, publication-lagged) on a sub-sample;
  (d) the metric frames each date is scored on, the scores, and the final master weights, cash and per-sub-portfolio selections
      (pit_backtest.build_weights under the live exposure constraint).
A difference larger than TOL (1e-15) is a look-ahead. Scans (no cut): forward-fill age of every regime input, FX rate series (non-positive, NULL,
holiday-like spikes), positions held after a fund's NAV went stale, and the vintage store of series_macro.

Usage: python scripts/audit/p3/b5_strict_pit.py [--cut 2019-12-31 --cut 2024-06-30] [--macro-funds 12] [--out-dir out/audit/b5]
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
for p in (str(_ROOT), str(Path(__file__).resolve().parent)):
    if p not in sys.path:
        sys.path.insert(0, p)

from b5_pit_truncation import frame_diff, sample_isins, score_diff     # noqa: E402  (session 1 helpers: one sample, one diff rule)
from proyecto2.src.calculations.macro_sensitivity import load_macro_factors   # noqa: E402
from proyecto3.src.pit_backtest import build_weights, drop_unreached_months, last_complete_month_end   # noqa: E402
from proyecto3.src.pit_cache import ParquetCache                       # noqa: E402
from proyecto3.src.pit_candidates import DEFAULT_MAX_STALE_DAYS        # noqa: E402
from proyecto3.src.pit_inputs import load_attributes, load_fx_exposed  # noqa: E402
from proyecto3.src.pit_macro import expanding_macro_metrics, load_macro_fund_attrs   # noqa: E402
from proyecto3.src.pit_run import PitInputs, compute_pit_scores        # noqa: E402
from proyecto3.src.regime_classifier import REGIME_INPUT_INDICATORS, RegimeClassifier   # noqa: E402
from shared import eur_nav                                             # noqa: E402
from shared.config import REGIME_PUBLICATION_LAG_MONTHS, REGION_IPC    # noqa: E402
from shared.db import get_connection                                   # noqa: E402
from shared.nav_month_end import align_nav_long                        # noqa: E402

TOL = 1e-15
SPIKE_LOG = 0.05          # a daily EUR cross move above 5 % (log) is listed as a spike candidate


class CutConn:
    """A read-only connection whose SELECTs return only rows dated <= cut (the first column is the date): the loaders that read series_macro
    (RegimeClassifier, load_macro_factors) then see the database as it was at the cut, before any derivation. Rows are filtered, nothing else."""

    def __init__(self, conn, cut: pd.Timestamp):
        self._conn, self._cut = conn, pd.Timestamp(cut)

    def execute(self, query, params=None):
        rows = self._conn.execute(query, params).fetchall() if params is not None else self._conn.execute(query).fetchall()
        cut = self._cut

        class _R:
            def fetchall(self_inner):
                return [r for r in rows if pd.Timestamp(r[0]) <= cut]
        return _R()


def numeric_max_diff(a: pd.DataFrame, b: pd.DataFrame) -> dict:
    """Cell-by-cell comparison of two frames on the union of their labels: cells that differ (NaN == NaN), max |a - b| over numeric cells."""
    idx, cols = a.index.union(b.index), a.columns.union(b.columns)
    A, B = a.reindex(index=idx, columns=cols), b.reindex(index=idx, columns=cols)
    n_bad, max_abs, example = 0, 0.0, None
    for c in cols:
        x, y = A[c], B[c]
        if pd.api.types.is_numeric_dtype(x) and pd.api.types.is_numeric_dtype(y):
            xv, yv = x.to_numpy(dtype=float), y.to_numpy(dtype=float)
            both_nan = np.isnan(xv) & np.isnan(yv)
            d = np.where(both_nan, 0.0, np.abs(xv - yv))
            d = np.where(np.isnan(d), np.inf, d)        # one side NaN = a difference
            bad = d > TOL
            if d.size:
                max_abs = max(max_abs, float(np.nanmax(d)))
        else:
            bad = ~((x.astype(str) == y.astype(str)).to_numpy())
        if bad.any():
            n_bad += int(bad.sum())
            if example is None:
                i = idx[int(np.argmax(bad))]
                example = {"row": str(i), "col": str(c), "full": str(A.at[i, c]), "cut": str(B.at[i, c])}
    return {"rows": [int(len(a)), int(len(b))], "cells_differing": n_bad, "max_abs": max_abs, "example": example}


def raw_nav_long(conn, isins) -> pd.DataFrame:
    rows = conn.execute("SELECT isin, date, nav FROM fund_nav_monthly WHERE isin = ANY(%s) ORDER BY date", (list(isins),)).fetchall()
    df = pd.DataFrame([tuple(r) for r in rows], columns=["isin", "date", "nav"])
    df["date"] = pd.to_datetime(df["date"])
    df["nav"] = df["nav"].astype(float)
    return df


def raw_daily_long(conn, isins) -> pd.DataFrame:
    rows = conn.execute("SELECT isin, date, nav FROM fund_nav_daily WHERE isin = ANY(%s) ORDER BY isin, date", (list(isins),)).fetchall()
    df = pd.DataFrame([tuple(r) for r in rows], columns=["isin", "date", "nav"])
    df["date"] = pd.to_datetime(df["date"])
    df["nav"] = df["nav"].astype(float)
    return df


def eur_month_end_panel(raw: pd.DataFrame, ccy: dict, rates: dict) -> pd.DataFrame:
    """The PIT monthly panel exactly as pit_inputs.load_nav_panel builds it, from given rows and rates (pure)."""
    df = eur_nav.convert_frame(raw, ccy, rates) if eur_nav.config.EUR_NAV_CONVERSION_ENABLED else raw
    df = align_nav_long(df, key="isin")
    wide = df.pivot_table(index="date", columns="isin", values="nav", aggfunc="last").sort_index()
    wide.columns.name = None
    return drop_unreached_months(wide)


def cut_rates(rates: dict, cut) -> dict:
    return {c: r[r["date"] <= cut].reset_index(drop=True) for c, r in rates.items()}


def ipc_rate_frames(conn) -> tuple:
    """The PIT's CPI and rate frames (pit_inputs.load_ipc / load_rate_deposit), from a connection that may be a CutConn."""
    ipc = pd.DataFrame([tuple(r) for r in conn.execute(
        "SELECT date, ipc_index FROM series_inflation WHERE geography = %s ORDER BY date", (REGION_IPC,)).fetchall()], columns=["date", "ipc_index"])
    ipc["date"] = pd.to_datetime(ipc["date"]) + pd.offsets.MonthEnd(0)
    ipc["ipc_index"] = ipc["ipc_index"].astype(float)
    rate = pd.DataFrame([tuple(r) for r in conn.execute(
        "SELECT date, value FROM series_macro WHERE indicator = 'rate_deposit' AND geography = 'EU' ORDER BY date").fetchall()], columns=["date", "rate"])
    rate["date"] = pd.to_datetime(rate["date"]) + pd.offsets.MonthEnd(0)
    rate["rate"] = rate["rate"].astype(float) / 100.0
    return ipc, rate


def weights_diff(Wa, ca, sa, Wb, cb, sb, cut) -> dict:
    keep_a, keep_b = Wa.index[Wa.index <= cut], Wb.index[Wb.index <= cut]
    cols = Wa.columns.union(Wb.columns)          # a fund first held after the cut is a column of the full run only: weight 0 up to the cut, not NaN
    w = numeric_max_diff(Wa.loc[keep_a].reindex(columns=cols).fillna(0.0), Wb.loc[keep_b].reindex(columns=cols).fillna(0.0))
    c = numeric_max_diff(ca.loc[keep_a].to_frame("cash"), cb.loc[keep_b].to_frame("cash"))
    sel_bad = sum(1 for t in keep_a if sa.get(t) != sb.get(t))
    held = int((Wa.loc[keep_a].fillna(0) > 0).sum().sum())
    return {"dates": int(len(keep_a)), "positions_held": held, "weights": w, "cash": c, "dates_with_a_different_selection": sel_bad}


# ---------------------------------------------------------------- scans (no cut) ----------------------------------------------------------------

def ffill_age_scan(clf: RegimeClassifier) -> dict:
    """For each regime input: months between each classified month and the period of the value classify_historical forward-fills into it."""
    m = clf._macro
    out = {}
    for col in REGIME_INPUT_INDICATORS:
        if col not in m.columns:
            out[col] = None
            continue
        s = m[col]
        first = s.first_valid_index()
        s = s.loc[first:]
        stamp = pd.Series(np.where(s.notna(), np.arange(len(s)), np.nan), index=s.index).ffill()
        age = (np.arange(len(s)) - stamp).astype(int)
        out[col] = {"months": int(len(s)), "max_age_months": int(age.max()), "months_with_age_ge_2": int((age >= 2).sum()),
                    "age_at_end": int(age.iloc[-1]), "worst_date": str(age.idxmax().date()) if age.max() > 0 else None}
    idx = m.index
    full_grid = pd.date_range(idx.min(), idx.max(), freq=pd.offsets.MonthEnd())
    out["_index_missing_months"] = int(len(full_grid.difference(idx)))       # positional diff / pct_change are by date only on a full grid
    return out


def fx_scan(rates: dict) -> dict:
    out = {}
    for c, r in rates.items():
        s = r.set_index("date")["rate"]
        lr = np.log(s).diff().dropna()
        gaps = s.index.to_series().diff().dt.days.dropna()
        big = lr[lr.abs() > SPIKE_LOG]
        # a spike is a move reversed the next observation (holiday / bad print); a level shift is not
        rev = [str(d.date()) for d in big.index if d in lr.index and lr.index.get_loc(d) + 1 < len(lr)
               and np.sign(lr.iloc[lr.index.get_loc(d) + 1]) == -np.sign(lr.loc[d]) and abs(lr.iloc[lr.index.get_loc(d) + 1]) > SPIKE_LOG / 2]
        out[c] = {"rows": int(len(s)), "first": str(s.index.min().date()), "last": str(s.index.max().date()), "null": int(s.isna().sum()),
                  "non_positive": int((s <= 0).sum()), "max_abs_log_move": float(lr.abs().max()), "moves_gt_5pct": int(len(big)),
                  "reversed_spikes": rev, "max_gap_days": int(gaps.max()) if len(gaps) else None}
    return out


def stale_holdings_scan(W: pd.DataFrame, raw_dates: pd.DataFrame, max_stale_days: int) -> dict:
    """Positions held at t whose newest NAV observable at t is older than max_stale_days (a dead or retired fund must not be held)."""
    bad, n = [], 0
    for t, row in W.fillna(0.0).iterrows():
        for isin in row.index[row > 0]:
            n += 1
            d = raw_dates.get(isin)
            seen = d[d <= t] if d is not None else d
            last = seen.max() if seen is not None and len(seen) else None
            if last is None or (t - last).days > max_stale_days:
                bad.append({"date": str(t.date()), "isin": isin, "last_nav": None if last is None else str(last.date())})
    return {"positions": n, "stale_positions": len(bad), "examples": bad[:5]}


def vintage_scan(conn) -> dict:
    rows = conn.execute("""SELECT indicator, count(*) AS n, count(DISTINCT load_ts::date) AS load_days, min(load_ts)::date, max(load_ts)::date
                           FROM series_macro GROUP BY indicator ORDER BY indicator""").fetchall()
    return {"has_vintage_column": False, "per_indicator": {r[0]: {"rows": r[1], "distinct_load_days": r[2], "first_load": str(r[3]),
                                                                  "last_load": str(r[4])} for r in rows}}


# ---------------------------------------------------------------- main ----------------------------------------------------------------

def run_chain(conn_like, nav, daily, attrs, fx, at):
    ipc, rate = ipc_rate_frames(conn_like)
    clf = RegimeClassifier(conn_like, publication_lags=REGIME_PUBLICATION_LAG_MONTHS)
    hist = clf.classify_historical()
    inputs = PitInputs(nav=nav, attrs=attrs, ipc=ipc, rate=rate, daily_chunks=lambda: [daily], fx_exposed=fx)
    frames: dict = {}
    run = compute_pit_scores(inputs, at, hist["regime"], ParquetCache(_ROOT / "proyecto3" / "cache" / "pit_b5_unused", enabled=False),
                             frames_out=frames)
    sub: dict = {}
    W, cash = build_weights(run.scores, attrs, hist, at, fx_exposed=fx, sub_out=sub)
    return {"hist": hist, "target": clf.absolute_target_annual(), "frames": frames, "scores": run.scores, "W": W, "cash": cash, "sub": sub, "clf": clf}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--cut", action="append", default=None)
    ap.add_argument("--start", default="2005-01-31")
    ap.add_argument("--macro-funds", type=int, default=12)
    ap.add_argument("--out-dir", default=str(_ROOT / "out" / "audit" / "b5"))
    args = ap.parse_args(argv)
    cuts = [pd.Timestamp(c) for c in (args.cut or ["2019-12-31", "2024-06-30"])]
    conn = get_connection()
    conn.read_only = True
    isins = sample_isins(conn)
    raw = raw_nav_long(conn, isins)
    raw_d = raw_daily_long(conn, isins)
    ccy, rates = eur_nav.load_fund_currencies(conn), eur_nav.load_rates(conn)
    nav = eur_month_end_panel(raw, ccy, rates)
    daily = eur_nav.convert_frame(raw_d, ccy, rates) if eur_nav.config.EUR_NAV_CONVERSION_ENABLED else raw_d
    attrs = load_attributes(conn, isins)
    fx = load_fx_exposed(conn, list(attrs.index))
    macro_isins = sorted(isins, key=lambda i: __import__("hashlib").md5(i.encode()).hexdigest())[:args.macro_funds]
    geo = load_macro_fund_attrs(conn, macro_isins)

    t0 = time.perf_counter()
    full_hist = RegimeClassifier(conn, publication_lags=REGIME_PUBLICATION_LAG_MONTHS).classify_historical()
    last = min(full_hist.index.max(), last_complete_month_end(nav.index.max()))
    at = pd.date_range(pd.Timestamp(args.start) + pd.offsets.MonthEnd(0), last, freq=pd.offsets.MonthEnd())
    full = run_chain(conn, nav, daily, attrs, fx, at)
    macro_full = load_macro_factors(conn)
    betas_full = expanding_macro_metrics(nav[macro_isins], macro_full, at, geo, variant="iterative_hy")
    from proyecto3.src.pit_inputs import load_nav_panel
    fidelity = numeric_max_diff(drop_unreached_months(load_nav_panel(conn, isins)), nav)     # the rebuilt panel is the production one
    report = {"panel_fidelity_vs_load_nav_panel": fidelity, "sample": {"n": len(isins), "macro_funds": macro_isins, "currencies": {c: sum(1 for i in isins if (ccy.get(i) or "").upper() == c)
                                                                                    for c in ("EUR", "USD", "GBP", "CHF", "JPY")}},
              "dates": [str(at[0].date()), str(at[-1].date())], "tolerance": TOL, "full_run_s": round(time.perf_counter() - t0, 1), "cuts": {}}

    for cut in cuts:
        t0 = time.perf_counter()
        cconn = CutConn(conn, cut)
        nav_c = eur_month_end_panel(raw[raw["date"] <= cut], ccy, cut_rates(rates, cut))
        rd = raw_d[raw_d["date"] <= cut]
        daily_c = eur_nav.convert_frame(rd, ccy, cut_rates(rates, cut)) if eur_nav.config.EUR_NAV_CONVERSION_ENABLED else rd
        at_c = at[at <= cut]
        run = run_chain(cconn, nav_c, daily_c, attrs, fx, at_c)
        betas_c = expanding_macro_metrics(nav_c[[i for i in macro_isins if i in nav_c.columns]], load_macro_factors(cconn), at_c, geo, variant="iterative_hy")
        fh, ch = full["hist"], run["hist"]
        rep = {
            "a_nav_panel": numeric_max_diff(nav[nav.index <= cut], nav_c),
            "b_regime_history": numeric_max_diff(fh[fh.index <= cut], ch),
            "b_regime_labels_differing": int((fh["regime"].reindex(ch.index) != ch["regime"]).sum()),
            "b_objective": numeric_max_diff(full["target"][full["target"].index <= cut].to_frame(), run["target"].to_frame()),
            "c_macro_betas": {m: numeric_max_diff(betas_full[m][betas_full[m].index <= cut], betas_c[m]) for m in betas_full},
            "d_frames": frame_diff(full["frames"], run["frames"], cut),
            "d_scores": score_diff(full["scores"], run["scores"], cut),
            "d_weights": weights_diff(full["W"], full["cash"], full["sub"], run["W"], run["cash"], run["sub"], cut),
            "run_s": round(time.perf_counter() - t0, 1),
        }
        report["cuts"][str(cut.date())] = rep

    raw_dates = {i: g["date"] for i, g in raw.groupby("isin")}
    report["scans"] = {"regime_ffill_age": ffill_age_scan(full["clf"]), "fx_rates": fx_scan(rates),
                       "stale_holdings": stale_holdings_scan(full["W"], raw_dates, DEFAULT_MAX_STALE_DAYS), "vintages": vintage_scan(conn),
                       "publication_lags": REGIME_PUBLICATION_LAG_MONTHS}
    fails = []
    for c, rep in report["cuts"].items():
        for k in ("a_nav_panel", "b_regime_history", "b_objective"):
            if rep[k]["cells_differing"]:
                fails.append(f"{c}:{k}")
        fails += [f"{c}:c_macro_betas:{m}" for m, v in rep["c_macro_betas"].items() if v["cells_differing"]]
        if rep["d_frames"]["columns_differing"]:
            fails.append(f"{c}:d_frames")
        if rep["d_scores"]["columns_differing"] or rep["d_scores"]["rows_only_one_side"]:
            fails.append(f"{c}:d_scores")
        w = rep["d_weights"]
        if w["weights"]["cells_differing"] or w["cash"]["cells_differing"] or w["dates_with_a_different_selection"]:
            fails.append(f"{c}:d_weights")
    report["verdict"] = {"gate": "PASS" if not fails else "FAIL", "failures": fails}
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "b5_strict_pit.json").write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "sample"}, indent=1, default=str))
    return 0 if not fails else 1


if __name__ == "__main__":
    raise SystemExit(main())
