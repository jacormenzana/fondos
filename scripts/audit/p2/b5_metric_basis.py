"""Plan B5 session 1 (FND-0471): independent recomputation and basis checks of the P2 metrics the P3 scorer reads. Read-only.

Four checks, each one cell of the B5 matrix (doc/audit/AUDIT_B5_INTEGRITY_SWEEP.md):
  1. recompute  -- for a sample (the newest DRAFT's funds + 4 in-universe funds per Fund_Nature in md5 order), return_ann (nominal and real), vol_ann, max_dd and
                   sharpe since inception recomputed with numpy from the P2 NAV view (db_readers.load_nav), compared with the stored rows; plus the loader's
                   rows in / rows out against the raw fund_nav_monthly rows.
  2. sharpe     -- universe-level, stored values only: the stored Sharpe is (return_ann - rf at the fund's LAST month) / vol_ann; how far that is from the same
                   ratio with the mean risk-free rate over the fund's own months, and what it does to the selection.
  3. momentum   -- universe-level, stored values only: momentum_rank recomputed from the CURRENT stored since-inception return_ann with P2's own peer rule
                   (same Fund_Nature, every fund in fund_master, real_flag 0), and with in-universe peers only.
  4. selection  -- each variant of 2-3 through the live scorer (score_funds_from_df) and the builder replica of scripts/audit/p3/nature_move_impact.py;
                   nothing is persisted.

Usage: python scripts/audit/p2/b5_metric_basis.py [--out-dir out/audit/b5]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parents[3]
for _p in (_ROOT, _ROOT / "proyecto2", _ROOT / "scripts" / "audit" / "p3"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from shared import config as _cfg                                         # noqa: E402
from shared.db import get_connection                                      # noqa: E402
from src.readers.db_readers import load_ipc, load_nav, load_rf_rate      # noqa: E402  (proyecto2's src)

SAMPLE_PER_NATURE = 4
TOL = 1e-9


# ---------------------------------------------------------------- pure helpers (independent of the P2 calculation modules)

def month_ord(dates) -> np.ndarray:
    d = pd.DatetimeIndex(pd.to_datetime(dates))
    return (d.year * 12 + d.month - 1).to_numpy(dtype=np.int64)


def own_metrics(dates, nav, rf_by_month: dict, ipc_by_month: "pd.Series | None") -> dict:
    """since-inception metrics from first principles: geometric return over calendar months, k-weighted volatility (a k-month return
    has k times the one-month variance), max drawdown on the level path, Sharpe with the rate of the LAST month (P2's stated convention)."""
    nav = np.asarray(nav, dtype=float)
    mo = month_ord(dates)
    out = {"n": int(len(nav))}
    if len(nav) < 2:
        return out
    years = (mo[-1] - mo[0]) / 12.0
    out["return_ann"] = float((nav[-1] / nav[0]) ** (1.0 / years) - 1.0) if years > 0 else np.nan
    r = nav[1:] / nav[:-1] - 1.0
    k = np.maximum(np.diff(mo), 1).astype(float)
    mu = r.sum() / k.sum()
    var_m = float(((r - k * mu) ** 2 / k).sum() / (len(r) - 1)) if len(r) >= 2 else np.nan
    out["vol_ann"] = float(np.sqrt(var_m * 12.0))
    out["max_dd"] = float((nav / np.maximum.accumulate(nav) - 1.0).min())
    rf_end = rf_at(mo[-1], rf_by_month)
    out["rf_end"] = rf_end
    out["sharpe"] = float((out["return_ann"] - rf_end) / out["vol_ann"]) if out["vol_ann"] and np.isfinite(out["vol_ann"]) else np.nan
    if ipc_by_month is not None and len(ipc_by_month):
        idx = ipc_by_month.index.to_numpy()
        pos = np.searchsorted(idx, mo, side="right") - 1          # last CPI month at or before the NAV month
        pos = np.where(pos < 0, 0, pos)                            # before the first CPI: its first value (P2 back-fills the same way)
        cpi = ipc_by_month.to_numpy()[pos]
        real = nav / (cpi / cpi[0])
        out["return_ann_real"] = float((real[-1] / real[0]) ** (1.0 / years) - 1.0) if years > 0 else np.nan
    return out


def rf_at(month: int, rf_by_month: dict) -> float:
    """The rate of `month`, else the latest earlier one, else the earliest (P2's resolve_rf_rate: ffill then bfill)."""
    if month in rf_by_month:
        return rf_by_month[month]
    earlier = [m for m in rf_by_month if m <= month]
    return rf_by_month[max(earlier)] if earlier else rf_by_month[min(rf_by_month)]


def rf_mean(first: int, last: int, rf_by_month: dict) -> float:
    """Mean monthly rate over the months of the fund's returns (first+1 .. last), each month at its own rate (ffill)."""
    months = range(first + 1, last + 1)
    return float(np.mean([rf_at(m, rf_by_month) for m in months])) if last > first else np.nan


def pct_rank_lt(values: pd.Series) -> pd.Series:
    """P2's momentum_rank: share of the peer set (the fund included) strictly below the fund's value."""
    v = values.to_numpy()
    s = np.sort(v)
    return pd.Series(np.searchsorted(s, v, side="left") / len(v), index=values.index)


# ---------------------------------------------------------------- checks

def check_recompute(conn, isins: list, rf_by_month: dict, ipc_by_month) -> dict:
    stored = pd.DataFrame(conn.execute(
        "SELECT isin, metric, real_flag, value FROM fund_metrics WHERE horizon = 'since_inception' AND isin = ANY(%s) "
        "AND metric IN ('return_ann', 'vol_ann', 'max_dd', 'sharpe')", (isins,)).fetchall(), columns=["isin", "metric", "real_flag", "value"])
    stored["key"] = stored["metric"] + np.where(stored["real_flag"] == 1, "_real", "")
    st = stored.pivot_table(index="isin", columns="key", values="value", aggfunc="last")
    raw = dict(conn.execute("SELECT isin, count(*) FROM fund_nav_monthly WHERE isin = ANY(%s) GROUP BY isin", (isins,)).fetchall())
    rows, loader = [], []
    for isin in isins:
        v = load_nav(conn, isin)
        loader.append({"isin": isin, "raw_rows": int(raw.get(isin, 0)), "view_rows": int(len(v)),
                       "dup_months": int(len(v) - len(set(month_ord(v["date"])))) if len(v) else 0})
        if len(v) < 2 or isin not in st.index:
            continue
        v = v.sort_values("date")
        mine = own_metrics(v["date"], v["nav"], rf_by_month, ipc_by_month)
        for key in ("return_ann", "return_ann_real", "vol_ann", "max_dd", "sharpe"):
            s = st.at[isin, key] if key in st.columns else np.nan
            m = mine.get(key, np.nan)
            rows.append({"isin": isin, "metric": key, "stored": None if pd.isna(s) else float(s), "recomputed": None if pd.isna(m) else float(m),
                         "abs_diff": None if (pd.isna(s) or pd.isna(m)) else float(abs(s - m))})
    df = pd.DataFrame(rows)
    summ = {}
    for key, g in df.groupby("metric"):
        both = g.dropna(subset=["abs_diff"])
        summ[key] = {"n": int(len(g)), "n_compared": int(len(both)), "n_stored_missing": int(g["stored"].isna().sum()), "n_recomputed_missing": int(g["recomputed"].isna().sum()),
                     "n_diff_gt_1e-9": int((both["abs_diff"] > TOL).sum()), "n_diff_gt_1e-4": int((both["abs_diff"] > 1e-4).sum()),
                     "max_abs_diff": None if both.empty else float(both["abs_diff"].max())}
    worst = df.dropna(subset=["abs_diff"]).sort_values("abs_diff", ascending=False).head(15).to_dict("records")
    ld = pd.DataFrame(loader)
    return {"summary": summ, "worst": worst, "loader": {"n": int(len(ld)), "rows_dropped_by_view": int((ld["raw_rows"] - ld["view_rows"]).clip(lower=0).sum()),
                                                        "funds_with_dropped_rows": ld[ld["raw_rows"] > ld["view_rows"]].to_dict("records"),
                                                        "funds_with_duplicate_months": ld[ld["dup_months"] > 0].to_dict("records")},
            "rows": df.to_dict("records")}


def universe_frame(conn) -> pd.DataFrame:
    """Stored since-inception nominal return_ann / vol_ann / sharpe / momentum_rank of every fund, with its nature, universe flag and NAV months."""
    m = pd.DataFrame(conn.execute(
        "SELECT isin, metric, value FROM fund_metrics WHERE horizon = 'since_inception' AND real_flag = 0 "
        "AND metric IN ('return_ann', 'vol_ann', 'sharpe', 'momentum_rank', 'capture_ratio', 'upside_capture', 'downside_capture') AND value IS NOT NULL").fetchall(),
        columns=["isin", "metric", "value"])
    w = m.pivot_table(index="isin", columns="metric", values="value", aggfunc="last")
    fm = pd.DataFrame(conn.execute("SELECT isin, fund_nature, in_current_universe FROM fund_master").fetchall(),
                      columns=["isin", "fund_nature", "in_universe"]).set_index("isin")
    span = pd.DataFrame(conn.execute("SELECT isin, min(date), max(date) FROM fund_nav_monthly GROUP BY isin").fetchall(),
                        columns=["isin", "first", "last"]).set_index("isin")
    out = w.join(fm, how="left").join(span, how="left")
    out["first_mo"] = month_ord(out["first"].fillna(pd.Timestamp("1900-01-31")))
    out["last_mo"] = month_ord(out["last"].fillna(pd.Timestamp("1900-01-31")))
    return out


def check_sharpe(u: pd.DataFrame, rf_by_month: dict) -> tuple[dict, pd.Series]:
    g = u.dropna(subset=["return_ann", "vol_ann", "sharpe", "first", "last"]).copy()
    g = g[g["vol_ann"] > 0]
    g["rf_end"] = [rf_at(int(x), rf_by_month) for x in g["last_mo"]]
    g["rf_mean"] = [rf_mean(int(a), int(b), rf_by_month) for a, b in zip(g["first_mo"], g["last_mo"])]
    g["sharpe_check"] = (g["return_ann"] - g["rf_end"]) / g["vol_ann"]
    g["sharpe_mean_rf"] = (g["return_ann"] - g["rf_mean"]) / g["vol_ann"]
    d_check = (g["sharpe"] - g["sharpe_check"]).abs()
    uni = g[g["in_universe"] == 1]
    rho = {}
    for nat, x in uni.groupby("fund_nature"):
        if len(x) >= 5:
            rho[nat] = round(float(x["sharpe"].rank().corr(x["sharpe_mean_rf"].rank())), 4)
    years = (uni["last_mo"] - uni["first_mo"]) / 12.0
    res = {"n_funds": int(len(g)), "n_in_universe": int(len(uni)),
           "stored_vs_formula": {"n_diff_gt_1e-9": int((d_check > TOL).sum()), "max_abs_diff": float(d_check.max()),
                                 "worst": g.assign(d=d_check).sort_values("d", ascending=False).head(5)[["sharpe", "sharpe_check", "d"]].reset_index().to_dict("records")},
           "rf_end_distribution": {str(k): int(v) for k, v in uni["rf_end"].round(4).value_counts().head(6).items()},
           "rf_mean_quantiles": {q: round(float(uni["rf_mean"].quantile(q)), 5) for q in (0.05, 0.25, 0.5, 0.75, 0.95)},
           "history_years_quantiles": {q: round(float(years.quantile(q)), 1) for q in (0.05, 0.25, 0.5, 0.75, 0.95)},
           "abs_sharpe_shift_quantiles": {q: round(float((uni["sharpe_mean_rf"] - uni["sharpe"]).abs().quantile(q)), 4) for q in (0.5, 0.9, 0.99)},
           "rank_corr_within_nature": rho}
    return res, g["sharpe_mean_rf"]


def check_momentum(u: pd.DataFrame) -> tuple[dict, pd.Series, pd.Series]:
    g = u.dropna(subset=["return_ann", "fund_nature"]).copy()
    p2_rule, uni_rule = pd.Series(dtype=float), pd.Series(dtype=float)
    for nat, x in g.groupby("fund_nature"):
        if len(x) >= _cfg.MIN_PEERS:
            p2_rule = pd.concat([p2_rule, pct_rank_lt(x["return_ann"])])
        xu = x[x["in_universe"] == 1]
        if len(xu) >= _cfg.MIN_PEERS:
            uni_rule = pd.concat([uni_rule, pct_rank_lt(xu["return_ann"])])
    uni = g[(g["in_universe"] == 1) & g["momentum_rank"].notna()]
    d1 = (uni["momentum_rank"] - p2_rule.reindex(uni.index)).abs()
    d2 = (uni["momentum_rank"] - uni_rule.reindex(uni.index)).abs()
    peers = g.groupby("fund_nature").agg(n_all=("return_ann", "size"), n_in_universe=("in_universe", lambda s: int((s == 1).sum())))
    res = {"n_in_universe_with_rank": int(len(uni)),
           "stored_vs_current_values": {"n_diff_gt_1e-9": int((d1 > TOL).sum()), "n_diff_gt_0.01": int((d1 > 0.01).sum()), "max_abs_diff": float(d1.max()),
                                        "median_abs_diff": float(d1.median())},
           "stored_vs_in_universe_peers": {"n_diff_gt_0.01": int((d2 > 0.01).sum()), "n_diff_gt_0.05": int((d2 > 0.05).sum()), "max_abs_diff": float(d2.max())},
           "peer_sets": peers.reset_index().to_dict("records")}
    return res, p2_rule, uni_rule


def check_capture(u: pd.DataFrame) -> tuple[dict, pd.Series]:
    """capture_ratio = upside / downside capture (capture_ratios.py, PIT pit_peer_metrics the same). Below a downside capture of 0 (the fund gains when its
    peers lose) the quotient changes sign, so the best defensive behaviour is ranked worst; near 0 it explodes to the +-5 clamp. Variant: a fund with a
    negative downside capture and a non-negative upside capture gets the top of the scale (+5), every other value unchanged (a monotone repair, not a design)."""
    g = u.dropna(subset=["capture_ratio", "downside_capture", "upside_capture"]).copy()
    uni = g[g["in_universe"] == 1]
    neg = uni["downside_capture"] < 0
    by_nat = uni.assign(neg=neg, neg_ratio=neg & (uni["capture_ratio"] < 0), hi=uni["capture_ratio"] >= 5 - 1e-6, lo=uni["capture_ratio"] <= -5 + 1e-6) \
        .groupby("fund_nature")[["neg", "neg_ratio", "hi", "lo"]].sum().astype(int)
    by_nat["n"] = uni.groupby("fund_nature").size()
    alt = g["capture_ratio"].where(~((g["downside_capture"] < 0) & (g["upside_capture"] >= 0)), 5.0)
    res = {"n_in_universe": int(len(uni)), "n_negative_downside": int(neg.sum()), "n_negative_downside_negative_ratio": int((neg & (uni["capture_ratio"] < 0)).sum()),
           "n_at_upper_clamp": int((uni["capture_ratio"] >= 5 - 1e-6).sum()), "n_at_lower_clamp": int((uni["capture_ratio"] <= -5 + 1e-6).sum()),
           "by_nature": by_nat.reset_index().to_dict("records")}
    return res, alt


def selection_impacts(conn, variants: dict) -> dict:
    # proyecto2's `src` (the NAV / rate readers, already bound above) gives way to proyecto3's `src` before the builder replica is imported
    for k in [k for k in list(sys.modules) if k == "src" or k.startswith("src.")]:
        del sys.modules[k]
    sys.path.insert(0, str(_ROOT / "proyecto3"))
    import nature_move_impact as nmi                                       # the builder replica (scripts/audit/p3), same folder rule as owner_deploy
    from src.fund_scorer import load_fund_metrics_for_scoring, score_funds_from_df
    prod = conn.execute("SELECT scenario_id, macro_regime FROM gold.portfolio_scenarios WHERE status = 'PRODUCTION'").fetchone()
    draft = conn.execute("SELECT scenario_id FROM gold.portfolio_scenarios WHERE status = 'DRAFT' ORDER BY created_at DESC, scenario_id DESC LIMIT 1").fetchone()
    wrows = conn.execute("SELECT block, sum(weight), array_agg(isin) FROM gold.portfolio_weights WHERE scenario_id = %s GROUP BY block", (prod[0],)).fetchall()
    rw = {r[0]: round(float(r[1]), 4) for r in wrows}
    rw = {s: rw[s] for s in ("Defensiva", "Equilibrada", "Dinamica") if s in rw}
    inc = {r[0]: list(r[2]) for r in wrows}
    master = pd.DataFrame(conn.execute("SELECT isin, management_company FROM fund_master").fetchall(), columns=["isin", "management_company"]).set_index("isin")
    df = load_fund_metrics_for_scoring(conn, regime=prod[1])
    base_sc = score_funds_from_df(df, prod[1], verbose=False)
    base_sel = nmi.build_selection(conn, base_sc, rw, inc, master)
    dsel = {r[0]: set(r[1]) for r in conn.execute("SELECT block, array_agg(isin) FROM gold.portfolio_weights WHERE scenario_id = %s GROUP BY block", (draft[0],)).fetchall()} if draft else {}
    out = {"regime": prod[1], "production": prod[0], "draft": draft[0] if draft else None,
           "fidelity_baseline_vs_draft": {s: f"{len(set(base_sel[s]['isin']) & dsel.get(s, set()))}/{len(base_sel[s])}" for s in rw}}
    for name, (col, series) in variants.items():
        d2 = df.copy()
        d2[col] = series.reindex(d2.index).where(series.reindex(d2.index).notna(), d2[col])
        sc = score_funds_from_df(d2, prod[1], verbose=False)
        sel = nmi.build_selection(conn, sc, rw, inc, master)
        cmp_ = nmi.compare_selection(base_sel, sel, rw)
        out[name] = {"n_values_changed": int((d2[col] - df[col]).abs().gt(TOL).sum()), "turnover": cmp_["turnover"], "n_funds_changed": cmp_["n_funds_changed"],
                     "per_subportfolio": cmp_["per_subportfolio"]}
    return out


def sample_isins(conn) -> list:
    draft = conn.execute("SELECT scenario_id FROM gold.portfolio_scenarios WHERE status = 'DRAFT' ORDER BY created_at DESC, scenario_id DESC LIMIT 1").fetchone()
    held = [r[0] for r in conn.execute("SELECT DISTINCT isin FROM gold.portfolio_weights WHERE scenario_id = %s ORDER BY isin", (draft[0],)).fetchall()] if draft else []
    rows = conn.execute("""
        SELECT isin FROM (
          SELECT fm.isin, row_number() OVER (PARTITION BY fm.fund_nature ORDER BY md5(fm.isin)) AS k
          FROM fund_master fm
          WHERE fm.in_current_universe = 1 AND fm.fund_nature IS NOT NULL
            AND EXISTS (SELECT 1 FROM fund_metrics x WHERE x.isin = fm.isin AND x.metric = 'sharpe' AND x.horizon = 'since_inception')
        ) s WHERE k <= %s ORDER BY isin""", (SAMPLE_PER_NATURE,)).fetchall()
    return sorted(set(held) | {r[0] for r in rows})


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out-dir", default=str(_ROOT / "out" / "audit" / "b5"))
    args = ap.parse_args(argv)
    conn = get_connection()
    conn.read_only = True
    rf = load_rf_rate(conn)
    rf_by_month = dict(zip(month_ord(rf["date"]).tolist(), rf["rate"].astype(float).tolist()))
    ipc = load_ipc(conn, _cfg.REGION_IPC)
    ipc_by_month = pd.Series(ipc["ipc_index"].to_numpy(dtype=float), index=month_ord(ipc["date"])).groupby(level=0).last().sort_index() if len(ipc) else None
    isins = sample_isins(conn)
    rec = check_recompute(conn, isins, rf_by_month, ipc_by_month)
    u = universe_frame(conn)
    sh, sharpe_alt = check_sharpe(u, rf_by_month)
    mo, rank_p2, rank_uni = check_momentum(u)
    cap, cap_alt = check_capture(u)
    sel = selection_impacts(conn, {"sharpe_mean_rf": ("sharpe", sharpe_alt), "momentum_rank_current_values": ("momentum_rank", rank_p2),
                                   "momentum_rank_in_universe_peers": ("momentum_rank", rank_uni), "capture_ratio_negative_downside_best": ("capture_ratio", cap_alt)})
    report = {"sample": {"n": len(isins), "isins": isins}, "recompute": {k: v for k, v in rec.items() if k != "rows"}, "sharpe": sh, "momentum": mo, "capture": cap,
              "selection": sel}
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "b5_metric_basis.json").write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    pd.DataFrame(rec["rows"]).to_csv(out / "b5_recompute_rows.csv", index=False)
    print(json.dumps(report, indent=1, default=str)[:12000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
