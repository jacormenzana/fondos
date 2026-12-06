# scripts/audit/p3/macro_transmission_s1.py
# -*- coding: utf-8 -*-
"""
FND-0479 transmission study, stage S1 (doc/decisiones/PREREG_FND-0479.md section 10, T2/T3/T7/T8): oracles O1/O2 per channel, the risk
constraint S1(d), the variance decomposition and the power cells, on the OFF run 20261205_221332. Read-only on the database (macro series);
reads the OFF run folder and the long-history table of macro_transmission_fetch.py. Writes only to
out/audit/fnd0479_macro/transmission/<stamp>/ (transmission_trials.csv is counted by pit_trial_ledger).

    python scripts/audit/p3/macro_transmission_s1.py --sample-per-nature 4      # smoke test (40-ISIN scale), not evidence
    python scripts/audit/p3/macro_transmission_s1.py                            # S1 on the whole OFF run

Every configuration's tilt multiplies the OFF score_final of eligible funds and the portfolio is rebuilt with the run's engine
(pit_backtest.build_weights, the run's attrs / regime history / fx flags), so each pays its own turnover at 25 bp per side. A zero tilt must
reproduce the OFF run's monthly turnover and gross return exactly, else the stage is INCOMPLETE (exit 3).
"""
import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parents[3]
for _p in (str(_ROOT), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from proyecto3.src import pit_macro_transmission as T  # noqa: E402
from proyecto3.src.pit_backtest import (build_weights, cash_index, forward_returns, monthly_turnover,  # noqa: E402
                                        portfolio_returns, series_stats)
from shared import config as _config  # noqa: E402

OFF_RUN = _ROOT / "out" / "reports" / "pit_backtest" / "20261205_221332"
STUDY = _ROOT / "out" / "audit" / "fnd0479_macro" / "transmission"
SUBS = ("Defensiva", "Equilibrada", "Dinamica")
CHANNELS = ("a", "a_prime", "b", "c")
STAGE_M_WINDOW = ("1970-01-31", "2004-12-31")
SPLICE_HY, SPLICE_VIX, SPLICE_EQ = pd.Timestamp("2000-01-31"), pd.Timestamp("1990-01-31"), pd.Timestamp("1990-07-31")
EXIT_OK, EXIT_INCOMPLETE = 0, 3


def log(msg: str) -> None:
    print(f"[S1 {datetime.now():%H:%M:%S}] {msg}", flush=True)


# ------------------------------------------------------------------------------------------------------------------ inputs
def db_series() -> dict:
    """The 2000-2026 market series of Stage F from bronze.series_macro (read-only), on month-ends."""
    from shared.db import get_connection
    q = "select date, value from bronze.series_macro where indicator = %s and geography = %s order by date"
    out = {}
    conn = get_connection()
    try:
        cur = conn.cursor()
        for key, ind, geo in (("usd_per_eur", "fx_eom_eur", "USD"), ("yield_de", "yield_10y_gov", "DE"), ("hy", "spread_hy", "GLOBAL"),
                              ("wti", "oil_wti", "GLOBAL"), ("vix", "vix", "GLOBAL")):
            cur.execute(q, (ind, geo))
            rows = cur.fetchall()
            s = pd.Series([float(r["value"]) for r in rows], index=pd.to_datetime([r["date"] for r in rows]))
            out[key] = T.month_end(s)
    finally:
        conn.close()
    return out


def stage_f_factors(L: pd.DataFrame, db: dict) -> pd.DataFrame:
    eq = pd.DataFrame({"eq_europe": L["eq_europe_usd"], "eq_namerica": L["eq_namerica_usd"]}).dropna(how="all")
    return T.build_factors(eq, db["usd_per_eur"], db["yield_de"], db["hy"], db["wti"]).loc["2000-01-31":]


def long_factors_and_states(L: pd.DataFrame, db: dict) -> "tuple[pd.DataFrame, pd.DataFrame]":
    """T4 long history: North America = US market before 1990-07; credit = BAA-AAA before 2000, HY OAS (database) from 2000; risk = log
    realised volatility before 1990, log VIX from 1990. A change across a splice month is set missing."""
    na = L["eq_namerica_usd"].where(L.index >= SPLICE_EQ, L["us_mkt_usd"])
    eq = pd.DataFrame({"eq_europe": L["eq_europe_usd"], "eq_namerica": na})
    credit_level = pd.concat([L["baa_aaa"].loc[:SPLICE_HY - pd.offsets.MonthEnd(1)], db["hy"].loc[SPLICE_HY:]])
    risk_level = pd.concat([L["rv_us"].loc[:SPLICE_VIX - pd.offsets.MonthEnd(1)], L["vix"].loc[SPLICE_VIX:]])
    Fl = T.build_factors(eq, L["usd_per_eur"], L["de10y"], credit_level, L["wti_usd"])
    Fl.loc[Fl.index == SPLICE_HY, "credit"] = np.nan
    S = T.build_states(L["de10y"], credit_level, risk_level, L["wti_usd"], L["usd_per_eur"])
    for col, at in (("s_cred", SPLICE_HY), ("s_risk", SPLICE_VIX)):
        S.loc[(S.index >= at) & (S.index < at + pd.offsets.MonthEnd(3)), col] = np.nan
    return Fl, S


# ------------------------------------------------------------------------------------------------------------------ per-date state
def per_date(scores: pd.DataFrame, R: pd.DataFrame, F: pd.DataFrame, at) -> dict:
    """For each date: the eligible pool's shrunk exposures, natures, PIT clusters, sub-portfolio membership."""
    out = {}
    isins_all = pd.Index(scores["isin"].unique())
    Ruse = R.reindex(columns=R.columns.intersection(isins_all))
    for i, t in enumerate(at):
        st = scores[scores["as_of"] == t]
        el = st[st["eligible"]]
        if el.empty:
            continue
        nature = st.drop_duplicates("isin").set_index("isin")["fund_nature"]
        E = T.exposures_at(Ruse[Ruse.columns.intersection(st["isin"].unique())], F, t)
        top = el.sort_values("score_final", ascending=False).drop_duplicates("fund_family_id")
        stat_rows = pd.Index(top["isin"]).intersection(E.index[E["ok"].astype(bool)])
        B = T.eb_shrink(E, nature, stat_rows)
        pool = pd.Index(el["isin"].unique())
        Bp = B.reindex(pool)
        fam = el.drop_duplicates("isin").set_index("isin")["fund_family_id"]
        reps = pd.Index(top["isin"])
        cl_rep = T.pit_clusters(Ruse, t, reps)
        cluster = fam.map(pd.Series(cl_rep.to_numpy(), index=fam.reindex(cl_rep.index).to_numpy()).groupby(level=0).first())
        subs = {sub: pd.Index(el.loc[el["subportfolio"] == sub, "isin"].unique()) for sub in SUBS}
        out[t] = {"B": Bp, "nature": nature.reindex(pool), "cluster": cluster.reindex(pool), "subs": subs,
                  "n_fit": int(E["ok"].sum()) if len(E) else 0, "n_pool": len(pool), "reps": reps, "cl_rep": cl_rep}
        if i % 24 == 0:
            log(f"  per-date {t.date()}: pool {len(pool)}, fitted ok {out[t]['n_fit']}")
    return out


def directions(at, hist_at: pd.DataFrame, coef: dict, Sz: pd.DataFrame) -> dict:
    """{(oracle, sign): {t: direction dict}}: O2 = what is known at t, O1 = the holding month (the next evaluation date)."""
    nxt = dict(zip(at[:-1], at[1:]))
    out = {}
    for sign in ("i", "ii"):
        for oracle in ("O1", "O2"):
            d = {}
            for t in at:
                when = t if oracle == "O2" else nxt.get(t)
                if when is None:
                    d[t] = {}
                elif sign == "i":
                    lab = hist_at["regime"].get(when)
                    d[t] = T.REGIME_SIGNS.get(lab, {}) if isinstance(lab, str) else {}
                else:
                    row = Sz.loc[when] if when in Sz.index else None
                    d[t] = T.stage_m_directions(coef, row)
            out[(oracle, sign)] = d
    return out


# ------------------------------------------------------------------------------------------------------------------ evaluation
class Engine:
    def __init__(self, run_dir: Path, sample_per_nature: "int | None"):
        from macro_legs_gate import load_run
        self.run = load_run(run_dir)
        sc = self.run["scores"]
        if sample_per_nature:
            first = sc[sc["as_of"] == sc["as_of"].max()].drop_duplicates("isin")
            keep = first.groupby("fund_nature")["isin"].apply(lambda s: s.sample(min(sample_per_nature, len(s)), random_state=7)).explode()
            sc = sc[sc["isin"].isin(set(keep))]
        self.scores = sc.reset_index(drop=True)
        self.inputs, self.hist = self.run["inputs"], self.run["hist"]
        self.table = self.run["table"]
        self.at = pd.DatetimeIndex(self.table.index)
        max_stale = int(self.run["manifest"]["args"]["max_stale_days"])
        grid = pd.date_range(self.at.min(), self.at.max() + pd.offsets.MonthEnd(1), freq=pd.offsets.MonthEnd())
        cidx = cash_index(self.inputs.rate, grid)
        ends = pd.DatetimeIndex([t + pd.offsets.MonthEnd(1) for t in self.at])
        self.cash1 = pd.Series(cidx.reindex(ends).to_numpy() / cidx.reindex(self.at).to_numpy() - 1.0, index=self.at)
        self.R1 = forward_returns(self.inputs.nav, self.at, 1, max_stale)
        self.hist_at = T.hist_on_dates(self.hist, self.at)
        self.ipc = self.hist_at["ipc_yoy_avg"].reindex(self.at)
        self.regime = self.hist_at["regime"].reindex(self.at)

    def weights(self, scores: pd.DataFrame, hist: "pd.DataFrame | None" = None, at=None) -> pd.DataFrame:
        W, _ = build_weights(scores, self.inputs.attrs, self.hist if hist is None else hist, self.at if at is None else at,
                             fx_exposed=self.inputs.fx_exposed)
        return W

    def series(self, W: pd.DataFrame) -> dict:
        gross, _ = portfolio_returns(W, self.R1.reindex(columns=W.columns), self.cash1)
        turnover = monthly_turnover(W)
        net = gross - T.COST_BPS / 1e4 * turnover
        real = T.real_series(net, self.ipc)
        return {"gross": gross, "turnover": turnover, "net": net, "real": real}

    def evaluate(self, W: pd.DataFrame) -> dict:
        s = self.series(W)
        m = T.mandate_metrics(s["real"], self.regime)
        st = series_stats(s["net"].dropna(), self.cash1.reindex(s["net"].dropna().index))
        m.update({"sharpe": st.get("sharpe"), "max_drawdown": st.get("max_drawdown"), "turnover_annual": float(s["turnover"].mean() * 12)})
        return {"metrics": m, "series": s}


def mult_series(store: dict) -> pd.Series:
    parts = [pd.Series(m.to_numpy(), index=pd.MultiIndex.from_arrays([[t] * len(m), m.index])) for t, m in store.items() if len(m)]
    return pd.concat(parts) if parts else pd.Series(dtype=float)


def run_oracles(eng: Engine, pdx: dict, dirs: dict) -> dict:
    out = {}
    for (oracle, sign), dd in dirs.items():
        for ch in CHANNELS:
            name = f"{oracle}_{sign}_{ch}"
            t0 = time.time()
            if ch == "a_prime":
                s_sub = {}
                for t, x in pdx.items():
                    s = T.fund_signal(x["B"], dd.get(t, {}))
                    s_sub[t] = {sub: float(s.reindex(x["subs"][sub]).mean()) if len(x["subs"][sub]) else 0.0 for sub in SUBS}
                hist_mod = T.reweight_subportfolios(eng.hist_at, pd.DataFrame.from_dict(s_sub, orient="index").fillna(0.0))
                W = eng.weights(eng.scores, hist_mod)
            else:
                store = {}
                for t, x in pdx.items():
                    s = T.fund_signal(x["B"], dd.get(t, {}))
                    store[t] = T.tilt(T.channel_signal(s, ch, x["nature"], x["cluster"]))
                W = eng.weights(T.apply_multiplier(eng.scores, mult_series(store)))
            out[name] = {"oracle": oracle, "sign": sign, "channel": ch, **eng.evaluate(W)}
            log(f"  {name}: real {out[name]['metrics']['real_ann']:.4f}, cdar90 adverse {out[name]['metrics']['cdar90_adverse']:.4f}, "
                f"turnover {out[name]['metrics']['turnover_annual']:.2f}/yr ({time.time() - t0:.0f}s)")
    return out


def run_risk(eng: Engine, pdx: dict, W_off: pd.DataFrame, caps=T.CAP_LEVELS, gammas=T.PENALTY_GAMMAS) -> dict:
    out = {}
    losses = {t: T.scenario_losses(x["B"].dropna(how="all")) for t, x in pdx.items()}
    for g in gammas:
        store = {t: T.penalty_multiplier(L["worst"], g) for t, L in losses.items() if len(L)}
        W = eng.weights(T.apply_multiplier(eng.scores, mult_series(store)))
        out[f"d2_gamma{g:.2f}"] = {"oracle": "-", "sign": "-", "channel": "d2", "param": g, **eng.evaluate(W)}
        log(f"  d2 gamma {g}: real {out[f'd2_gamma{g:.2f}']['metrics']['real_ann']:.4f}")
    for cap in caps:
        sc = eng.scores.copy()
        W = W_off.copy()

        def breaches(W_):
            hits_ = {}
            for t_ in eng.at:
                if t_ in losses and t_ in W_.index:
                    _, isin_ = T.cap_breaches(W_.loc[t_], losses[t_], cap)
                    if isin_ is not None:
                        hits_[t_] = isin_
            return hits_

        passes, hits = 0, breaches(W)
        while hits and passes < 20:
            passes += 1
            for t, isin in hits.items():
                sc.loc[(sc["as_of"] == t) & (sc["isin"] == isin), "score_final"] = 0.0
            dates = pd.DatetimeIndex(sorted(hits))
            Wd = eng.weights(sc[sc["as_of"].isin(dates)], at=dates)
            W = W.reindex(columns=W.columns.union(Wd.columns))
            W.loc[dates] = Wd.reindex(columns=W.columns).to_numpy()
            hits = breaches(W)
        out[f"d1_cap{cap:.2f}"] = {"oracle": "-", "sign": "-", "channel": "d1", "param": cap, "passes": passes,
                                   "residual_breach_dates": sorted(str(t.date()) for t in hits), **eng.evaluate(W)}
        log(f"  d1 cap {cap}: passes {passes}, real {out[f'd1_cap{cap:.2f}']['metrics']['real_ann']:.4f}")
    return out


def variance_decomposition(eng: Engine, pdx: dict) -> pd.DataFrame:
    """Dispersion statistic (reported only): share of the cross-sectional variance of next-month returns of the family-deduplicated eligible
    pool that lies between Fund_Nature means and between PIT-cluster means, per month."""
    rows = []
    for t, x in pdx.items():
        r = eng.R1.loc[t].reindex(x["reps"]).dropna()
        if len(r) < 10:
            continue
        tot = float(((r - r.mean()) ** 2).sum())
        if tot <= 0:
            continue
        row = {"date": t, "regime": eng.regime.get(t), "n": len(r)}
        for name, lab in (("nature", x["nature"].reindex(r.index)), ("cluster", x["cl_rep"].reindex(r.index))):
            g = r.groupby(lab)
            row[f"between_{name}_share"] = float((g.size() * (g.mean() - r.mean()) ** 2).sum() / tot)
        rows.append(row)
    return pd.DataFrame(rows)


def cells(off: dict, configs: dict, regime: pd.Series) -> pd.DataFrame:
    """T8 cells for every O1 configuration and every S1(d) configuration: per adverse regime the CDaR90 effect vs the 2 pp floor, and the
    whole period's real return effect vs the 1 pp floor, each with its MDE from the episode-block bootstrap."""
    rows = []
    real_off = off["series"]["real"]
    year_blocks = [list(real_off.index[i:i + 12]) for i in range(0, len(real_off), 12)]
    for name, c in configs.items():
        if c["oracle"] == "O2":
            continue
        real = c["series"]["real"]
        for g in T.ADVERSE_REGIMES:
            eps = T.episodes(regime == g)
            months = regime.index[regime == g]
            eff = T.cdar_over(real, months) - T.cdar_over(real_off, months)
            se = T.episode_bootstrap_se(lambda a, b: T.cdar_over(a) - T.cdar_over(b), real, real_off, eps)
            mde = T.mde(se)
            rows.append({"config": name, "channel": c["channel"], "cell": g, "measure": "d_cdar90", "effect": eff, "n_episodes": len(eps),
                         "n_months": len(months), "se": se, "mde": mde, "floor": T.FLOOR_DD, "class": T.classify_cell(eff, mde, T.FLOOR_DD)})
        eff = T.ann_return(real) - T.ann_return(real_off)
        se = T.episode_bootstrap_se(lambda a, b: T.ann_return(a) - T.ann_return(b), real, real_off, year_blocks)
        mde = T.mde(se)
        rows.append({"config": name, "channel": c["channel"], "cell": "whole", "measure": "d_real_ann", "effect": eff, "n_episodes": len(year_blocks),
                     "n_months": int(real.notna().sum()), "se": se, "mde": mde, "floor": T.FLOOR_RETURN, "class": T.classify_cell(eff, mde, T.FLOOR_RETURN)})
    return pd.DataFrame(rows)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--off", default=str(OFF_RUN))
    p.add_argument("--sample-per-nature", type=int, default=None, help="smoke test on a sample (not evidence)")
    p.add_argument("--d1-recal", action="store_true",
                   help="only the owner's Option B re-run of S1(d1) with CAP_LEVELS_RECAL (PREREG section 10, 2026-12-06)")
    a = p.parse_args(argv)
    assert T.MAX_CONDITION_INDEX == _config.MACRO_OLS_MAX_CONDITION_INDEX
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out = STUDY / stamp
    out.mkdir(parents=True, exist_ok=True)
    log(f"output {out}{' (SAMPLE: smoke test, not evidence)' if a.sample_per_nature else ''}")
    L = pd.read_parquet(STUDY / "long_history.parquet")
    db = db_series()
    F = stage_f_factors(L, db)
    Fl, S = long_factors_and_states(L, db)
    Sz = T.scale_states(S)
    coef = T.stage_m_fit(Fl, Sz, *STAGE_M_WINDOW)
    log(f"Stage F factors {F.index.min().date()}..{F.index.max().date()}; Stage M coefficients on {STAGE_M_WINDOW}: "
        + ", ".join(f"{k} n={v['n']}" if v else f"{k} none" for k, v in coef.items()))

    eng = Engine(Path(a.off), a.sample_per_nature)
    log(f"OFF run {a.off}: {len(eng.at)} dates, {eng.scores['isin'].nunique()} funds")
    W_off = eng.weights(eng.scores)
    off = eng.evaluate(W_off)
    identity = {}
    if not a.sample_per_nature:
        identity = {"turnover_max_abs_diff": float((off["series"]["turnover"] - eng.table["turnover"]).abs().max()),
                    "gross_max_abs_diff": float((off["series"]["gross"] - eng.table["gross_1m"]).abs().max())}
        log(f"zero-tilt identity: {identity}")
        if not (identity["turnover_max_abs_diff"] <= 1e-9 and identity["gross_max_abs_diff"] <= 1e-9):
            (out / "s1_summary.json").write_text(json.dumps({"verdict": "INCOMPLETE", "identity": identity}, indent=2), encoding="utf-8")
            log("INCOMPLETE: the zero tilt does not reproduce the OFF run")
            return EXIT_INCOMPLETE

    R = T.fund_log_returns(eng.inputs.nav)
    t0 = time.time()
    pdx = per_date(eng.scores, R, F, eng.at)
    log(f"per-date exposures and clusters: {len(pdx)} dates ({time.time() - t0:.0f}s)")
    if a.d1_recal:
        configs = run_risk(eng, pdx, W_off, caps=T.CAP_LEVELS_RECAL, gammas=())
    else:
        dirs = directions(eng.at, eng.hist_at, coef, Sz)
        configs = run_oracles(eng, pdx, dirs)
        configs.update(run_risk(eng, pdx, W_off))

    floor_rows = []
    for name, c in configs.items():
        f = T.meets_floor(off["metrics"], c["metrics"])
        floor_rows.append({"config": name, "oracle": c["oracle"], "sign": c["sign"], "channel": c["channel"], "param": c.get("param"),
                           **{k: v for k, v in c["metrics"].items()}, **f})
    cfg = pd.DataFrame(floor_rows)
    cfg.to_csv(out / "s1_configs.csv", index=False)
    trials = pd.DataFrame({"stage": "S1_d1_recal" if a.d1_recal else "S1", "config": cfg["config"], "sharpe": cfg["sharpe"], "max_drawdown": cfg["max_drawdown"],
                           "period": f"{eng.at.min().date()}..{eng.at.max().date()}"})
    if not a.sample_per_nature:
        trials.to_csv(out / "transmission_trials.csv", index=False)
    cl = cells(off, configs, eng.regime)
    cl.to_csv(out / "s1_cells.csv", index=False)
    vd = variance_decomposition(eng, pdx)
    vd.to_csv(out / "s1_variance.csv", index=False)
    dates = sorted(pdx)
    ari = pd.DataFrame({"date": dates[1:], "ari": [T.adjusted_rand(pdx[a_]["cl_rep"], pdx[b_]["cl_rep"]) for a_, b_ in zip(dates[:-1], dates[1:])]})
    ari.to_csv(out / "s1_cluster_ari.csv", index=False)

    kept = {}
    for ch in ("a", "a_prime", "b", "c"):
        kept[ch] = bool(cfg[(cfg["oracle"] == "O1") & (cfg["channel"] == ch)]["meets"].any())
    kept["d"] = bool(cfg[cfg["channel"].isin(["d1", "d2"])]["meets"].any())
    if a.d1_recal:
        kept = {"d1_recal": kept["d"]}
    summary = {"verdict": "DONE", "sample": a.sample_per_nature, "off_run": str(a.off), "identity": identity, "off_metrics": off["metrics"],
               "kept_at_cp1": kept, "stage_m_coef": coef, "n_trials": int(len(cfg)),
               "variance_share_mean": vd[["between_nature_share", "between_cluster_share"]].mean().to_dict() if len(vd) else {},
               "cluster_ari_median": float(ari["ari"].median()) if len(ari) else None,
               "cells_by_class": {f"{k[0]}|{k[1]}": int(v) for k, v in cl.groupby(["channel", "class"]).size().items()} if len(cl) else {}}
    (out / "s1_summary.json").write_text(json.dumps(summary, indent=2, default=str), encoding="utf-8")
    log(f"kept at CP1: {kept}")
    log(f"done: {out}")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
