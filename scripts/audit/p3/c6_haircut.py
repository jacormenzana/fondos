# -*- coding: utf-8 -*-
"""FND-0499: C6 survivorship haircut of D5. Rules: PREREG.md (FND-0499 log 3866, FND-0438 log 3867). READ-ONLY: frozen inputs only, no database.

    python c6_haircut.py --self-test     synthetic funds with a known gap
    python c6_haircut.py --plumbing      at most 40 ISINs; counts, dates and coverage only, prints NO gap
    python c6_haircut.py --materiality   the haircut that would change C2 / C2b on the January baseline (no gap used)
    python c6_haircut.py --full          the measurement; writes results/
Loss = survivors minus retired, as a fraction (positive = the retired funds did worse).

The frozen evidence (inputs/ with manifest.json, results/) lives in --evidence-dir, by default out/audit/fnd0499_c6 (git-ignored); --results-dir
writes the --full output elsewhere, e.g. to re-derive the logged SHA-256 without overwriting them. Neither option changes a figure."""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]                                                  # scripts/audit/p3/<me>.py (scripts/AGENTS.md)
sys.path.insert(0, str(ROOT))
EVIDENCE = ROOT / "out" / "audit" / "fnd0499_c6"                                            # the frozen inputs of FND-0499 (--evidence-dir)
RESULTS = EVIDENCE / "results"                                                              # where --full writes (--results-dir)
from proyecto3.src.backtest_inference import drawdown_probability                          # noqa: E402
from proyecto3.src.pit_backtest import forward_returns, pool_weights, series_stats         # noqa: E402
from scripts.audit.p3.survivorship_scenarios import bisect, charge                         # noqa: E402

RV, MX, FF, AL = "Renta Variable", "Mixtos", "Renta Fija Flexible", "Alternativo"
MM, CP = "Monetario", "Renta Fija Corto Plazo"
THIN = (MX, FF, AL)
WINDOW, MIN_RET, MIN_PASS, MIN_OWN = 36, 12, 12, 5
N_DRAWS, SEED, MAX_STALE = 10_000, 12345, 60
ME = pd.offsets.MonthEnd
RATE_FROM, RATE_TO = pd.Timestamp("2026-03-01"), pd.Timestamp("2026-09-01")
EVENT_YEARS, EVENT_AT_RISK, EVENT_CLOSED = 4.9, 785, 4
# (closed, at risk) as pre-registered; the script recomputes them and refuses to run if they differ
PREREG_LIT = {RV: (5, 815), MX: (3, 208), FF: (2, 265), AL: (1, 38), MM: (0, 51), CP: (0, 184)}
PREREG_BUY = {RV: (3, 392), MX: (3, 164), FF: (2, 199), AL: (0, 16), MM: (0, 40), CP: (0, 104)}


def check(ok: bool, what: str) -> None:
    if not ok:
        raise SystemExit(f"INPUT CHECK FAILED: {what}")


class Panel:
    """Monthly returns by month-end, the fund map and the filter history."""

    def __init__(self, nav: pd.DataFrame, fmap: pd.DataFrame, scores: pd.DataFrame, as_of=None):
        self.map = fmap
        at = pd.date_range(nav.index.min() + ME(0), nav.index.max() + ME(0), freq=ME())
        r = forward_returns(nav, at, 1, MAX_STALE, as_of=as_of)
        r.index = r.index + ME(1)
        self.R = r
        is_me = nav.index == (nav.index + ME(0))
        self.last_full = nav[is_me].apply(pd.Series.last_valid_index)                       # last complete month of each fund
        m = fmap.reindex(nav.columns)
        surv = (m["in_universe"] == 1) & (m["last_nav"] >= pd.Timestamp("2026-11-01")) & ~m["wd"].astype(bool)
        self.surv = m[surv & m["sf"].notna()]
        e = scores[scores["eligible"]].drop_duplicates(["as_of", "isin"])
        e = e.assign(sf=e["isin"].map(fmap["sf"]), nat=e["isin"].map(fmap["nat"]), wd=e["isin"].map(fmap["wd"]))
        self.passed_isin = e[e["wd"] == False][["as_of", "isin", "nat", "sf"]]   # noqa: E712
        self.passed = e[e["wd"] == False].drop_duplicates(["as_of", "nat", "sf"])[["as_of", "nat", "sf"]]   # noqa: E712
        self._surv_cache, self._pass_cache = {}, {}

    def pass_counts(self, last: pd.Timestamp) -> pd.Series:
        if last not in self._pass_cache:
            p = self.passed
            w = p[(p["as_of"] <= last) & (p["as_of"] > last - pd.DateOffset(months=WINDOW))]
            self._pass_cache[last] = w.groupby(["nat", "sf"])["as_of"].nunique()
        return self._pass_cache[last]

    def returns(self, isin: str) -> pd.Series:
        """The last 36 monthly returns up to the last complete month, contiguous."""
        end = self.last_full.get(isin)
        if end is None or pd.isna(end):
            return pd.Series(dtype=float)
        r = self.R[isin].loc[:end].iloc[-WINDOW:]
        bad = np.flatnonzero(r.isna().to_numpy())
        return r.iloc[bad[-1] + 1:] if len(bad) else r

    def survivors(self, nat: str, months: pd.DatetimeIndex, pass_last=None) -> "tuple[float, float, int]":
        """(mean annual return, mean max drawdown, sub-funds) of the survivors of `nat` with every month; one vote per sub-fund."""
        key = (nat, months[0], months[-1], pass_last)
        if key not in self._surv_cache:
            m = self.surv[self.surv["nat"] == nat]
            if pass_last is not None:
                c = self.pass_counts(pass_last)
                c = c[nat] if nat in c.index.get_level_values(0) else pd.Series(dtype=float)
                m = m[m["sf"].isin(c[c >= MIN_PASS].index)]
            x = self.R.loc[months, m.index]
            x = x.loc[:, x.notna().all()]
            st = pd.DataFrame({i: series_stats(x[i]) for i in x.columns}).T
            if st.empty:
                self._surv_cache[key] = (np.nan, np.nan, 0)
            else:
                g = st[["ann_return", "max_drawdown"]].astype(float).groupby(m.loc[st.index, "sf"]).mean()
                self._surv_cache[key] = (float(g["ann_return"].mean()), float(g["max_drawdown"].mean()), len(g))
        return self._surv_cache[key]


def class_rows(p: Panel, isins, writedown: "dict | None" = None, buyable: bool = False) -> pd.DataFrame:
    """One row per retired share class: its figures and those of the survivors over the same months."""
    out = []
    for i in isins:
        r = p.returns(i)
        m = p.map.loc[i]
        if len(r) < MIN_RET:
            continue
        months = r.index
        if writedown and i in writedown:
            r = r.copy()
            r.iloc[-1] = (1 + r.iloc[-1]) * (1 - writedown[i]) - 1
        s = series_stats(r)
        a, d, n = p.survivors(m["nat"], months, m["last_nav"] if buyable else None)
        out.append({"isin": i, "fund": m["fund_name"], "nat": m["nat"], "sf": m["sf"], "start": months[0].date(), "end": months[-1].date(), "months": len(r),
                    "ret": s["ann_return"], "dd": s["max_drawdown"], "surv_ret": a, "surv_dd": d, "n_surv": n})
    return pd.DataFrame(out)


def unit_rows(c: pd.DataFrame, by_nature: bool) -> pd.DataFrame:
    """Sub-fund rows. by_nature=True: one per (nature, sub-fund). False: one per sub-fund; a sub-fund with classes in two natures gets the simple
    average of the two nature rows (own figures and survivors alike), as pre-registered for FvS II Rentas."""
    num = ["months", "ret", "dd", "surv_ret", "surv_dd", "n_surv"]
    u = c.groupby(["nat", "sf"]).agg({**{k: "mean" for k in num}, "fund": "first", "end": "max"}).reset_index()
    if not by_nature:
        u = u.groupby("sf").agg({**{k: "mean" for k in num}, "fund": "first", "end": "max", "nat": lambda s: "+".join(sorted(set(s)))}).reset_index()
    u["loss_ret"], u["loss_dd"] = u["surv_ret"] - u["ret"], u["surv_dd"] - u["dd"]
    return u


def rates(p: Panel, buyable: bool, frozen=("ORDINARY",), to=RATE_TO, by_class=False) -> dict:
    """{nature: (closed, at risk)}; a closure dated in [RATE_FROM, to)."""
    m = p.map[~p.map["wd"].astype(bool) & p.map["last_nav"].notna()]
    out_kinds = ("EXCLUDED planned end date", "EXCLUDED run-off vehicle")
    risk = m[(m["first_nav"] < RATE_FROM) & (m["last_nav"] >= RATE_FROM)]
    if "EXCLUDED planned end date" not in frozen:
        risk = risk[~risk["frozen_set"].isin(out_kinds) & ~risk.index.isin(["LU1564330717"])]
    unit = "isin_" if by_class else "sf"
    risk = risk.assign(isin_=risk.index)
    if "EXCLUDED planned end date" in frozen:                                               # annex: a planned-end fund is its own unit, not its living sibling's
        k = risk["frozen_set"].isin(out_kinds)
        risk.loc[k, "sf"] = "X:" + risk.loc[k, "fund_name"].str[:12]
    if buyable:
        t = pd.Timestamp("2026-02-28")                                                      # only the classes at risk count here, as in the logged denominators
        e = p.passed_isin[(p.passed_isin["as_of"] <= t) & (p.passed_isin["as_of"] > t - pd.DateOffset(months=WINDOW)) & p.passed_isin["isin"].isin(risk.index)]
        c = e.groupby(["nat", "sf"])["as_of"].nunique()
        ok = set(c[c >= MIN_PASS].index)
        risk = risk[[(a, b) in ok for a, b in zip(risk["nat"], risk["sf"])]]
    gone = risk[risk["frozen_set"].isin(frozen) & (risk["last_nav"] < to)]
    n, k = risk.groupby("nat")[unit].nunique(), gone.groupby("nat")[unit].nunique()
    return {a: (int(k.get(a, 0)), int(n.get(a, 0))) for a in (RV, MX, FF, AL, MM, CP)}


def share(lam: float) -> float:
    return min(1.0, 3.0 * lam)


def haircut_literal(w: dict, lam: dict, lam_evt: float, g_ord: float, g_evt: float, g_thin: float, thin=THIN, floor=True) -> float:
    eq = w[RV] * (share(lam[RV]) * g_ord + share(lam_evt) * g_evt)
    rest = sum(w[n] * share(lam[n]) for n in thin) * g_thin
    raw = max(eq, eq + rest)                                                                # the shared gap never lowers it
    return max(0.0, raw) if floor else raw


def haircut_buyable(w: dict, lam: dict, g: float, floor=True) -> float:
    raw = sum(w[n] * share(lam[n]) for n in (RV,) + THIN if lam[n] > 0) * g
    return max(0.0, raw) if floor else raw


# ---------------------------------------------------------------------------------------------------------------- inputs
def load_inputs() -> "tuple[Panel, pd.DataFrame, pd.DataFrame]":
    man = json.loads((EVIDENCE / "inputs/manifest.json").read_text())
    for f, h in man.items():
        check(hashlib.sha256((EVIDENCE / "inputs" / f).read_bytes()).hexdigest() == h, f"hash of {f}")
    fmap = pd.read_csv(EVIDENCE / "inputs/fund_map.csv", index_col="isin", parse_dates=["first_nav", "last_nav"])
    nav = pd.read_parquet(EVIDENCE / "inputs/nav.parquet")
    scores = pd.read_parquet(EVIDENCE / "inputs/scores_long.parquet")
    scores["as_of"] = pd.to_datetime(scores["as_of"])
    return Panel(nav, fmap, scores, as_of="2026-12-13"), scores, nav


def nature_weights(p: Panel, scores: pd.DataFrame) -> dict:
    w = pd.read_parquet(EVIDENCE / "inputs/manager_rule_weights.parquet")
    w["date"] = pd.to_datetime(w["date"])
    w = w[w["date"].between("2022-01-01", "2026-11-30")].assign(nat=lambda x: x["isin"].map(p.map["nat"]))
    m = w.groupby(["date", "nat"])["weight"].sum().unstack().fillna(0.0)
    hist = pd.read_parquet(EVIDENCE / "inputs/regime_hist.parquet").sort_index()
    W = pool_weights(scores, hist, pd.DatetimeIndex(sorted(m.index)))
    q = W.T.groupby(p.map["nat"].reindex(W.columns)).sum().T
    check(len(m) == 59 and len(q) == 59, f"59 months of weights, got {len(m)} / {len(q)}")
    f = lambda t, how: {n: float(getattr(t[n], how)()) if n in t else 0.0 for n in (RV, MX, FF, AL, MM, CP)}   # noqa: E731
    return {"model": f(m, "mean"), "pool": f(q, "mean"), "model_max": f(m, "max"), "pool_max": f(q, "max")}


def frozen(p: Panel, *kinds) -> list:
    return list(p.map.index[p.map["frozen_set"].isin(kinds)])


def buyable_isins(p: Panel, isins) -> list:
    ok = []
    for (nat, sf), g in p.map.loc[isins].groupby(["nat", "sf"]):
        c = p.pass_counts(g["last_nav"].max())
        if c.get((nat, sf), 0) >= MIN_PASS:
            ok += list(g.index)
    return ok


def baseline() -> pd.DataFrame:
    t = pd.read_csv(EVIDENCE / "inputs/pit_backtest_table.csv", parse_dates=["date"]).set_index("date")
    return t[t["net_turnover_1m"].notna()]


def materiality() -> dict:
    t = baseline()
    r, cash = t["net_turnover_1m"], t["cash_ret_1m"]
    s = series_stats(r, cash)
    dd = lambda x: series_stats(charge(r, x))["max_drawdown"]                               # noqa: E731
    pr = lambda x: drawdown_probability(charge(r, x), 36, -0.15)                            # noqa: E731
    pd_ = lambda x: drawdown_probability(r, 36, -(0.15 - x))                                # noqa: E731
    return {"baseline": s, "c2b_now": drawdown_probability(r, 36, -0.15),
            "return_haircut_to_dd_15": bisect(lambda x: dd(x) + 0.15, 0.0, 0.10), "dd_haircut_to_15": 0.15 + s["max_drawdown"],
            "return_haircut_to_c2b_5pct": bisect(lambda x: pr(x) - 0.05, 0.0, 0.10), "dd_haircut_to_c2b_5pct": bisect(lambda x: pd_(x) - 0.05, 0.0, 0.149)}


# ---------------------------------------------------------------------------------------------------------------- modes
def self_test() -> None:
    idx = pd.date_range("2019-12-31", "2026-11-30", freq=ME())
    rng = np.random.default_rng(1)
    base = rng.normal(0.004, 0.01, len(idx) - 1)
    mk = lambda r: np.concatenate([[100.0], 100 * np.cumprod(1 + r)])                       # noqa: E731
    cols, rows, TAG = {}, [], {RV: "rv", MX: "mx", FF: "ff"}
    end = pd.Timestamp("2026-05-31")
    for nat in (RV, MX, FF):
        for k in range(6):
            cols[f"S{TAG[nat]}{k}"] = mk(base)
            rows.append((f"S{TAG[nat]}{k}", nat, 1, f"s{nat}{min(k, 4)}", pd.Timestamp("2026-11-30"), None))   # k=5 is a second class of s4
    for nat, sfs in ((RV, range(3)), (MX, [10, 11]), (FF, [11, 12])):                       # sub-fund 11 has a class in two natures
        for k in sfs:
            i = f"D{TAG[nat]}{k}"
            r = base - 0.002 * (1 + (k % 3))
            c = pd.Series(mk(r), index=idx)
            c[c.index > end] = np.nan
            cols[i] = c.to_numpy()
            rows.append((i, nat, 0, f"d{k}", end, "ORDINARY"))
    nav = pd.DataFrame(cols, index=idx)
    f = pd.DataFrame(rows, columns=["isin", "nat", "in_universe", "sf", "last_nav", "frozen_set"]).set_index("isin")
    f["wd"], f["fund_name"], f["first_nav"] = False, f.index, idx[0]
    p = Panel(nav, f, pd.DataFrame({"as_of": idx[:1], "isin": ["S"], "eligible": [True]}), as_of="2026-12-13")
    c = class_rows(p, list(f.index[f["in_universe"] == 0]))
    u = unit_rows(c, False)
    sl = slice(len(idx) - 1 - 6 - 36, len(idx) - 1 - 6)                                     # the 36 returns that end in 2026-05
    b = base[sl]

    def expect(x):                                                                          # independent of series_stats
        cum = np.cumprod(1 + x)
        return cum[-1] ** (12 / 36) - 1, (cum / np.maximum.accumulate(cum) - 1).min()
    for _, r in u.iterrows():
        k = int(r["sf"][1:])
        a0, d0 = expect(b)
        a1, d1 = expect(b - 0.002 * (1 + (k % 3)))
        assert abs(r["loss_ret"] - (a0 - a1)) < 1e-12 and abs(r["loss_dd"] - (d0 - d1)) < 1e-12, r["sf"]
        assert r["months"] == 36 and r["n_surv"] == 5
    assert len(u) == 6 and u.loc[u["sf"] == "d11", "nat"].item() == f"{MX}+{FF}"
    w = {RV: .5, MX: .3, FF: .1, AL: .1}
    lam = {RV: .01, MX: .02, FF: .03, AL: .5}
    assert abs(haircut_literal(w, lam, .001, .05, .2, .04) - (.5 * (.03 * .05 + .003 * .2) + (.3 * .06 + .1 * .09 + .1 * 1) * .04)) < 1e-15
    assert haircut_literal(w, lam, .001, .05, .2, -.04) == .5 * (.03 * .05 + .003 * .2)     # a favourable shared gap never lowers it
    assert haircut_literal(w, lam, .001, -.05, 0, -.04) == 0.0 and haircut_buyable(w, lam, -.01) == 0.0
    print("SELF-TEST OK: known return and drawdown gaps recovered; two-nature sub-fund, one vote per sub-fund, cap, floor and backup rule checked")


def plumbing() -> None:
    p, scores, _ = load_inputs()
    ret = frozen(p, "ORDINARY", "EVENT_2022_02")
    sample = ret + list(p.surv.index[:40 - len(ret)])
    print(f"{len(sample)} ISINs ({len(ret)} retired, {len(sample) - len(ret)} survivors)")
    for i in sample:
        r = p.returns(i)
        m = p.map.loc[i]
        print(f"  {i} {m['nat'][:20]:20} last NAV {m['last_nav'].date()} | window {r.index[0].date()}..{r.index[-1].date()} | {len(r)} returns | {m['frozen_set']}")
    b = buyable_isins(p, ret)
    print("buyable sub-funds:", p.map.loc[b].groupby("nat")["sf"].nunique().to_dict(), "distinct", p.map.loc[b, "sf"].nunique())
    lit, buy = rates(p, False), rates(p, True)
    print("rates literal", lit, "\nrates buyable", buy)
    check(lit == PREREG_LIT and buy == PREREG_BUY, "closure counts differ from the pre-registration")
    print("weights", json.dumps({k: {n: round(x, 4) for n, x in v.items()} for k, v in nature_weights(p, scores).items()}, ensure_ascii=False))
    print("PLUMBING OK (no gap computed)")


def summarise(u: pd.DataFrame) -> dict:
    o = {"subfunds": len(u), "months": round(float(u["months"].mean()), 1), "surv_subfunds": round(float(u["n_surv"].mean()))}
    for k in ("ret", "dd"):
        x = u[f"loss_{k}"].to_numpy()
        loo = [(x.sum() - v) / (len(x) - 1) for v in x] if len(x) > 1 else [np.nan]
        o.update({f"loss_{k}_mean": float(x.mean()), f"loss_{k}_median": float(np.median(x)), f"loss_{k}_loo_min": float(min(loo)), f"loss_{k}_loo_max": float(max(loo))})
    return o


def full() -> None:
    p, scores, nav = load_inputs()
    out = RESULTS
    out.mkdir(parents=True, exist_ok=True)
    lit, buy = rates(p, False), rates(p, True)
    check(lit == PREREG_LIT and buy == PREREG_BUY, "closure counts differ from the pre-registration")
    W = nature_weights(p, scores)
    ordi, evt = frozen(p, "ORDINARY"), frozen(p, "EVENT_2022_02")
    c_lit, c_buy = class_rows(p, ordi + evt), class_rows(p, buyable_isins(p, ordi + evt), buyable=True)
    check(len(c_lit) == 30, f"30 classes, got {len(c_lit)}")
    isevt = lambda c: c["isin"].isin(evt)                                                   # noqa: E731

    def groups(c):
        rv = c["nat"] == RV
        return {"ord": unit_rows(c[rv & ~isevt(c)], True), "evt": unit_rows(c[rv & isevt(c)], True), "thin": unit_rows(c[~rv], False)}
    G, B = groups(c_lit), unit_rows(c_buy, False)
    check((len(G["ord"]), len(G["evt"]), len(G["thin"]), len(B)) == (8, 4, 8, 10), "sub-fund counts 8/4/8/10")
    check(not pd.concat([c_lit, c_buy])[["ret", "surv_ret", "dd", "surv_dd"]].isna().any().any(), "missing figures")
    l_lit = {n: k / N * 2 for n, (k, N) in lit.items()}
    l_buy = {n: k / N * 2 for n, (k, N) in buy.items()}
    l_evt = EVENT_CLOSED / EVENT_AT_RISK / EVENT_YEARS
    mean = lambda u, k: float(u[f"loss_{k}"].mean())                                        # noqa: E731

    def both(w, k, g=G, b=B, ll=l_lit, lb=l_buy, le=l_evt, thin=THIN, floor=True):
        e = mean(g["evt"], k) if len(g["evt"]) else 0.0
        return haircut_literal(w, ll, le, mean(g["ord"], k), e, mean(g["thin"], k), thin, floor), haircut_buyable(w, lb, mean(b, k), floor)
    res = {"rates": {"literal": lit, "buyable": buy, "event": [EVENT_CLOSED, EVENT_AT_RISK, EVENT_YEARS]}, "weights": W, "haircut": {}}
    # joint simulation
    rng = np.random.default_rng(SEED)
    ix = {k: rng.integers(0, n, (N_DRAWS, n)) for k, n in (("ord", 8), ("thin", 8), ("buy", 10))}
    ld = {n: rng.gamma(k + .5, 1, N_DRAWS) / N * 2 for n, (k, N) in lit.items() if k}
    bd = {n: rng.gamma(k + .5, 1, N_DRAWS) / N * 2 for n, (k, N) in buy.items() if k}
    ed = rng.gamma(1.5, 1, N_DRAWS) * l_evt
    s3 = lambda x: np.minimum(1, 3 * x)                                                     # noqa: E731
    for k in ("ret", "dd"):
        go, gt, gb = (u[f"loss_{k}"].to_numpy()[ix[n]].mean(axis=1) for u, n in ((G["ord"], "ord"), (G["thin"], "thin"), (B, "buy")))
        pick = None
        for who in ("model", "pool"):
            w = W[who]
            a, b = both(w, k)
            ra, rb = both(w, k, floor=False)
            eq = w[RV] * (s3(ld[RV]) * go + s3(ed) * mean(G["evt"], k))
            da = np.maximum(0, np.maximum(eq, eq + sum(w[n] * s3(ld[n]) for n in THIN) * gt))
            db = np.maximum(0, sum(w[n] * s3(bd[n]) for n in bd) * gb)
            pick = pick or ("literal" if a >= b else "buyable")
            q = lambda x: [float(v) for v in np.quantile(x, [.05, .95])]                    # noqa: E731
            res["haircut"][f"{k}_{who}"] = {"literal": a, "buyable": b, "literal_raw": ra, "buyable_raw": rb, "binding_variant": pick, "binding": a if pick == "literal" else b,
                                            "ci90_literal": q(da), "ci90_buyable": q(db), "ci90_binding": q(np.maximum(da, db) if who == "model" else (da if pick == "literal" else db))}
    # tables
    tab = []
    for n in (RV, MX, FF, AL):
        u = unit_rows(c_lit[c_lit["nat"] == n], True)
        tab.append({"set": "D5 literal", "nature": n, "own_gap": len(u) >= MIN_OWN, **summarise(u)})
    for name, u in (("equity ordinary", G["ord"]), ("equity Feb 2022", G["evt"]), ("shared (Mixtos, RF Flexible, Alternativo)", G["thin"])):
        tab.append({"set": "D5 literal, term", "nature": name, "own_gap": None, **summarise(u)})
    tab.append({"set": "buyable, shared", "nature": "all", "own_gap": None, **summarise(B)})
    for name, u in (("equity part", unit_rows(c_buy[c_buy["nat"] == RV], True)), ("rest", unit_rows(c_buy[c_buy["nat"] != RV], False))):
        tab.append({"set": "buyable, part", "nature": name, "own_gap": None, **summarise(u)})
    gone = p.map[(p.map["in_universe"] == 0) & ~p.map["wd"].astype(bool) & p.map["last_nav"].notna()].index.intersection(nav.columns)
    c_b = class_rows(p, gone)
    c_b["sf"] = c_b["sf"].fillna(c_b["isin"])
    for n, g in c_b.groupby("nat"):
        if n != "Restantes":
            tab.append({"set": "B: left the catalogue", "nature": n, "own_gap": None, "classes": len(g), **summarise(unit_rows(g, True))})
    tab = pd.DataFrame(tab)
    # annex (never binding), model only
    w, ann = W["model"], {}

    def add(name, fr, fd):
        ann[name] = {"ret": list(fr), "dd": list(fd)}
    add("binding rules", both(w, "ret"), both(w, "dd"))
    cov = lambda k: (w[RV] * mean(unit_rows(c_lit[c_lit["nat"] == RV], True), k) + sum(w[n] for n in THIN) * mean(G["thin"], k),   # noqa: E731
                     (w[RV] + w[MX] + w[FF]) * mean(B, k))
    add("A whole gap", cov("ret"), cov("dd"))
    ly = {n: k / N * 2 for n, (k, N) in rates(p, False, by_class=True).items()}
    lz = {n: (k / N * 2 if N else 0) for n, (k, N) in rates(p, True, by_class=True).items()}
    add("rate by share class", *(both(w, k, ll=ly, lb=lz) for k in ("ret", "dd")))
    ext = ("ORDINARY", "EXCLUDED planned end date", "EXCLUDED run-off vehicle")
    px = frozen(p, *ext[1:])
    cx = class_rows(p, px)
    cx["sf"] = "X:" + cx["fund"].str[:12]
    gx = groups(pd.concat([c_lit, cx]))
    lx = {n: k / N * 2 for n, (k, N) in rates(p, False, ext).items()}
    thin_x = THIN + (CP,)
    add("with planned ends and run-off (literal only)", *(((both(w, k, g=gx, ll=lx, thin=thin_x)[0]), None) for k in ("ret", "dd")))
    early = lambda c: c[c["isin"].map(p.map["last_nav"]) < pd.Timestamp("2026-06-01")]      # noqa: E731
    l5 = {n: k / N * 4 for n, (k, N) in rates(p, False, to=pd.Timestamp("2026-06-01")).items()}
    b5 = {n: k / N * 4 for n, (k, N) in rates(p, True, to=pd.Timestamp("2026-06-01")).items()}
    add("cut-off 2026-06-01", *(both(w, k, g=groups(early(c_lit)), b=unit_rows(early(c_buy), False), ll=l5, lb=b5) for k in ("ret", "dd")))
    add("without February 2022", *(both(w, k, le=0.0) for k in ("ret", "dd")))
    for x in (.25, .50):
        g2 = groups(class_rows(p, ordi + evt, writedown={i: x for i in evt}))
        add(f"write-down {x:.0%} on February 2022", *(both(w, k, g=g2) for k in ("ret", "dd")))
    add("maximum weights", *(both(W["model_max"], k) for k in ("ret", "dd")))
    noal = groups(c_lit[c_lit["nat"] != AL])
    add("without Alternativo", *(both(w, k, g=noal, thin=(MX, FF)) for k in ("ret", "dd")))
    lo = {**l_lit, AL: float(np.quantile(ld[AL], .05))}
    add("Alternativo rate at its lower 90 % limit", *(both(w, k, ll=lo) for k in ("ret", "dd")))
    res["annex_model"] = ann
    # effect on the January baseline (in-sample, not an R6 figure); C1 as SHIFTS of the Sharpe difference only
    from proyecto3.src.backtest_report import pool_costed
    t, mat = baseline(), materiality()
    r, cash = t["net_turnover_1m"], t["cash_ret_1m"]
    hist = pd.read_parquet(EVIDENCE / "inputs/regime_hist.parquet").sort_index()
    pool = pool_costed(scores, hist, nav, pd.read_parquet(EVIDENCE / "inputs/rate.parquet"), pd.DatetimeIndex(t.index), MAX_STALE)["net_1m"].reindex(r.index)
    sh = lambda x: series_stats(x, cash)["sharpe"]                                          # noqa: E731
    H = res["haircut"]
    hr, hd = H["ret_model"]["binding"], H["dd_model"]["binding"]
    hp = H["ret_pool"]["binding"]
    d0 = sh(r) - sh(pool)
    res["materiality"] = mat
    res["effect_january_baseline"] = {
        "ann_return_after": series_stats(charge(r, hr))["ann_return"], "sharpe_after": sh(charge(r, hr)),
        "c2": {"charged": series_stats(charge(r, hr))["max_drawdown"], "reported_plus_dd": mat["baseline"]["max_drawdown"] - hd},
        "c2b": {"charged": drawdown_probability(charge(r, hr), 36, -.15), "tighter": drawdown_probability(r, 36, -(.15 - hd))},
        "c1_shift": {"both, binding variant": sh(charge(r, hr)) - sh(charge(pool, hp)) - d0, "model only": sh(charge(r, hr)) - sh(pool) - d0,
                     "model buyable vs pool literal": sh(charge(r, H["ret_model"]["buyable"])) - sh(charge(pool, H["ret_pool"]["literal"])) - d0}}
    c_lit.assign(variant="literal")._append(c_buy.assign(variant="buyable")).to_csv(out / "classes.csv", index=False, float_format="%.8f")
    pd.concat([G["ord"].assign(group="equity ordinary"), G["evt"].assign(group="equity Feb 2022"), G["thin"].assign(group="shared"), B.assign(group="buyable")]).to_csv(out / "subfunds.csv", index=False, float_format="%.8f")
    tab.to_csv(out / "table_by_nature.csv", index=False, float_format="%.8f")
    (out / "result.json").write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
    pc = lambda x: "n/a" if x is None or x != x else f"{100 * x:+.2f}"                      # noqa: E731
    L = ["C6 (FND-0499). Percentage points; positive = the retired funds did worse. PARTIAL COVERAGE.",
         "Gap: sub-funds closed 2022-01 to 2026-08. Rate: sub-funds closed 2026-03 to 2026-08 / at risk.", ""]
    for _, x in tab.iterrows():
        L.append(f"{x['set']:24} {x['nature'][:42]:42} sf {x['subfunds']:>4} mo {x['months']:>5} surv {x['surv_subfunds']:>4} | ret {pc(x['loss_ret_mean'])} med {pc(x['loss_ret_median'])} "
                 f"loo {pc(x['loss_ret_loo_min'])}..{pc(x['loss_ret_loo_max'])} | dd {pc(x['loss_dd_mean'])} med {pc(x['loss_dd_median'])} loo {pc(x['loss_dd_loo_min'])}..{pc(x['loss_dd_loo_max'])}")
    L += ["", "haircuts, % a year (ret) and points (dd):"] + [f"  {k}: " + ", ".join(f"{a}={[round(100 * v, 3) for v in b] if isinstance(b, list) else (b if isinstance(b, str) else round(100 * b, 3))}" for a, b in v.items()) for k, v in H.items()]
    L += ["", "annex, model [literal, buyable]:"] + [f"  {k:45} ret {[pc(v) for v in x['ret']]} dd {[pc(v) for v in x['dd']]}" for k, x in ann.items()]
    L += ["", "materiality " + json.dumps(mat), "effect " + json.dumps(res["effect_january_baseline"])]
    (out / "summary.txt").write_text("\n".join(L), encoding="utf-8")
    print("\n".join(L))


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    g = a.add_mutually_exclusive_group(required=True)
    for f in ("self-test", "plumbing", "materiality", "full"):
        g.add_argument(f"--{f}", action="store_true")
    a.add_argument("--evidence-dir", type=Path, default=EVIDENCE, help=f"folder with inputs/ (manifest.json) and results/ (default {EVIDENCE})")
    a.add_argument("--results-dir", type=Path, default=None, help="where --full writes (default <evidence-dir>/results)")
    a = a.parse_args()
    EVIDENCE = a.evidence_dir.resolve()
    RESULTS = (a.results_dir or EVIDENCE / "results").resolve()
    if a.self_test:
        self_test()
    elif a.plumbing:
        plumbing()
    elif a.materiality:
        print(json.dumps(materiality(), indent=1))
    else:
        full()
