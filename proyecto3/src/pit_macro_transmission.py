# proyecto3/src/pit_macro_transmission.py
# -*- coding: utf-8 -*-
"""FND-0479 macro transmission study (doc/decisiones/PREREG_FND-0479.md section 10, entry 2026-12-06, T1-T9). PURE: pandas / numpy / scipy,
no database, no pipeline import (R-7). The drivers are scripts/audit/p3/macro_transmission_fetch.py and macro_transmission_s1.py.

Pieces, in the PREREG's words:
  * T3 Stage F: six market factors in EUR (`build_factors`), the PIT exposures of every fund on the 60 months up to t (`exposures_at`: one
    batched OLS, the BKW condition index of `shared.dq_guards.scaled_condition_number`, plausibility bounds) and their empirical-Bayes shrinkage
    toward the Fund_Nature mean at t (`eb_shrink`);
  * T4 the market states (`build_states`) and the Stage M directions of sign source (ii) (`stage_m_fit`, `stage_m_directions`);
  * T7 the tilt of the OFF score (`fund_signal`, `tilt`, `channel_signal`, `apply_multiplier`, `reweight_subportfolios`), the PIT return
    clusters (`pit_clusters`, `adjusted_rand`), the risk constraint (`scenario_losses`, `penalty_multiplier`, `cap_breaches`);
  * T2 the mandate metrics (`real_series`, `cdar_over`, `forward_max_drawdown`, `mandate_metrics`, `meets_floor`) and T8 the power
    (`episodes`, `episode_bootstrap_se`, `mde`, `classify_cell`).

Nothing dated after t enters anything computed at t: exposures, clusters, shrinkage and tilts at t read rows <= t only (tests pin it).
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.cluster.hierarchy import fcluster, linkage
from scipy.spatial.distance import squareform
from scipy.stats import norm

# ------------------------------------------------------------------------------------------------------------------ frozen parameters
FACTORS = ("eq_europe", "eq_namerica", "duration", "credit", "oil", "usd")
STATE_OF = {"eq_europe": "s_risk", "eq_namerica": "s_risk", "duration": "s_dur", "credit": "s_cred", "oil": "s_oil", "usd": "s_usd"}
WINDOW, WINDOW_SENS, MIN_OBS = 60, 36, 36
MAX_CONDITION_INDEX = 30.0                                  # = shared.config.MACRO_OLS_MAX_CONDITION_INDEX (the driver asserts it)
BETA_BOUNDS = {"eq_europe": (-1.0, 2.0), "eq_namerica": (-1.0, 2.0), "duration": (-5.0, 25.0), "credit": (-2.0, 10.0),
               "oil": (-1.0, 2.0), "usd": (-1.0, 1.5)}
TILT_STRENGTH, TILT_LO, TILT_HI = 0.15, 0.70, 1.25
_EQ = ("eq_europe", "eq_namerica")
REGIME_SIGNS = {                                            # T7 (i): fixed signs per regime label; absent factor = 0
    "Crisis_Financiera": {**dict.fromkeys(_EQ, -1), "credit": -1, "duration": 1, "usd": 1, "oil": -1},
    "Shock_Energetico": {"oil": 1, "duration": -1, **dict.fromkeys(_EQ, -1)},
    "Estanflacion": {"duration": -1, **dict.fromkeys(_EQ, -1), "oil": 1},
    "Contraccion": {"duration": 1, "credit": -1, **dict.fromkeys(_EQ, -1)},
    "Recalentamiento": {"duration": -1, "oil": 1},
    "Recalentamiento_Tardio": {"duration": -1, "oil": 1},
    "Expansion": {**dict.fromkeys(_EQ, 1), "credit": 1},
}
ADVERSE_REGIMES = ("Crisis_Financiera", "Shock_Energetico", "Estanflacion", "Contraccion")
SCENARIOS = {"hy_300bp": ("credit", (-0.03,)), "rates_100bp": ("duration", (-0.01,)), "oil_30pct": ("oil", (np.log(1.3), np.log(0.7)))}
CAP_LEVELS = (0.05, 0.10, 0.15)
CAP_LEVELS_RECAL = (0.010, 0.015, 0.020)                    # owner's Option B (PREREG section 10, 2026-12-06): the d1 re-run
PENALTY_GAMMAS = (0.05, 0.10, 0.20)
N_CLUSTERS, CLUSTER_MIN_OVERLAP = 8, 36
STATE_SCALE_WINDOW = 120                                    # states enter Stage M divided by their trailing 120-month sd
FLOOR_DD, FLOOR_COST, FLOOR_RETURN = 0.02, 0.0025, 0.01     # T2
EPISODE_GAP, N_BOOT, BOOT_SEED = 6, 2000, 20261206          # T8
COST_BPS = 25.0


# ------------------------------------------------------------------------------------------------------------------ T3 / T4 inputs
def month_end(s: "pd.Series | pd.DataFrame"):
    """The same object re-indexed on month-ends (a monthly series dated on the 1st becomes the last day of that month); last value wins."""
    out = s.copy()
    out.index = pd.DatetimeIndex(out.index) + pd.offsets.MonthEnd(0)
    return out[~out.index.duplicated(keep="last")].sort_index()


def build_factors(eq_usd: pd.DataFrame, usd_per_eur: pd.Series, yield_de: pd.Series, hy: pd.Series, wti_usd: pd.Series) -> pd.DataFrame:
    """T3: monthly factor returns in EUR (log). eq_usd: simple USD total returns (decimal) with columns eq_europe, eq_namerica; usd_per_eur:
    USD per EUR level; yield_de and hy in percent; wti_usd in USD. Duration = -d(yield) / 100, credit = -d(HY OAS) / 100 (decimal, so a beta
    reads as a duration in years and the bounds of T3 apply as written); oil = d log(WTI in EUR); usd = d log(EUR per USD). Month-ends."""
    eur_per_usd = 1.0 / usd_per_eur
    fxr = np.log(eur_per_usd).diff()
    out = pd.DataFrame(index=eq_usd.index.union(usd_per_eur.index).union(yield_de.index).union(hy.index).union(wti_usd.index))
    for k in _EQ:
        out[k] = np.log1p(eq_usd[k]).reindex(out.index) + fxr.reindex(out.index)
    out["duration"] = -yield_de.reindex(out.index).diff() / 100.0
    out["credit"] = -hy.reindex(out.index).diff() / 100.0
    out["oil"] = np.log(wti_usd.reindex(out.index) * eur_per_usd.reindex(out.index)).diff()
    out["usd"] = fxr.reindex(out.index)
    return out[list(FACTORS)]


def build_states(yield_de: pd.Series, hy: pd.Series, risk_level: pd.Series, wti_usd: pd.Series, usd_per_eur: pd.Series, months: int = 3) -> pd.DataFrame:
    """T4: market states at t (never revised): `months`-month changes of the DE 10-year yield and HY OAS (pp), of log VIX (or log realised
    volatility before 1990), of log WTI in EUR and of log EUR per USD."""
    eur_per_usd = 1.0 / usd_per_eur
    idx = yield_de.index.union(hy.index).union(risk_level.index).union(wti_usd.index).union(usd_per_eur.index)
    r = lambda s: s.reindex(idx)
    return pd.DataFrame({"s_dur": r(yield_de).diff(months), "s_cred": r(hy).diff(months), "s_risk": np.log(r(risk_level)).diff(months),
                         "s_oil": np.log(r(wti_usd) * r(eur_per_usd)).diff(months), "s_usd": np.log(r(eur_per_usd)).diff(months)}, index=idx)


def fund_log_returns(nav: pd.DataFrame) -> pd.DataFrame:
    """Monthly log returns of a month-end NAV panel (dates x isin); a month after a missing month is NaN (consecutive months only)."""
    nav = nav.sort_index()
    return np.log(nav.where(nav > 0)).diff()


# ------------------------------------------------------------------------------------------------------------------ T3 Stage F
def exposures_at(R: pd.DataFrame, F: pd.DataFrame, t, window: int = WINDOW, min_obs: int = MIN_OBS,
                 max_cond: float = MAX_CONDITION_INDEX, bounds: "dict | None" = None) -> pd.DataFrame:
    """Batched OLS, per fund, of its monthly log return on an intercept and the factors over the `window` months up to and including t
    (rows <= t only). Months where a factor is missing are dropped for every fund; a fund needs `min_obs` months. Returns isin x
    [beta_<k>, se_<k>, n_obs, cond, ok]: cond = BKW condition index of the fund's own masked design (= dq_guards.scaled_condition_number),
    ok = fitted, cond <= max_cond and every beta inside its bound."""
    bounds = BETA_BOUNDS if bounds is None else bounds
    t = pd.Timestamp(t)
    Fw = F.loc[F.index <= t].dropna().iloc[-window:]
    Fw = Fw.loc[Fw.index > t - pd.offsets.MonthEnd(window)]
    k = len(FACTORS)
    cols = [f"beta_{f}" for f in FACTORS] + [f"se_{f}" for f in FACTORS] + ["n_obs", "cond", "ok"]
    if len(Fw) < min_obs:
        return pd.DataFrame(columns=cols, index=pd.Index([], name="isin"))
    Y = R.reindex(Fw.index)
    Y = Y.loc[:, Y.notna().sum() >= min_obs]
    if Y.shape[1] == 0:
        return pd.DataFrame(columns=cols, index=pd.Index([], name="isin"))
    X = np.column_stack([np.ones(len(Fw)), Fw[list(FACTORS)].to_numpy(float)])              # m x p
    M = Y.notna().to_numpy(float)                                                              # m x n
    Y0 = np.nan_to_num(Y.to_numpy(float))
    XtX = np.einsum("mn,mi,mj->nij", M, X, X)
    Xty = np.einsum("mn,mi,mn->ni", M, X, Y0)
    n_obs = M.sum(axis=0)
    p = X.shape[1]
    # BKW condition index of each fund's masked design: sqrt(eig max / eig min) of the unit-scaled X'X
    d = np.sqrt(np.einsum("nii->ni", XtX))
    safe = np.where(d > 0, d, 1.0)
    A = XtX / safe[:, :, None] / safe[:, None, :]
    ev = np.linalg.eigvalsh(A)
    with np.errstate(divide="ignore", invalid="ignore"):
        cond = np.where(ev[:, 0] > 0, np.sqrt(ev[:, -1] / ev[:, 0]), np.inf)
    good = np.isfinite(cond) & (n_obs >= max(min_obs, p + 1))
    beta = np.full((Y.shape[1], p), np.nan)
    se = np.full((Y.shape[1], p), np.nan)
    if good.any():
        inv = np.linalg.inv(XtX[good])
        b = np.einsum("nij,nj->ni", inv, Xty[good])
        resid = (Y0[:, good] - X @ b.T) * M[:, good]
        s2 = (resid ** 2).sum(axis=0) / (n_obs[good] - p)
        beta[good] = b
        se[good] = np.sqrt(s2[:, None] * np.einsum("nii->ni", inv))
    out = pd.DataFrame(np.column_stack([beta[:, 1:], se[:, 1:]]), index=Y.columns, columns=cols[:2 * k])
    out.index.name = "isin"
    out["n_obs"], out["cond"] = n_obs, cond
    inside = np.ones(len(out), dtype=bool)
    for f in FACTORS:
        lo, hi = bounds[f]
        v = out[f"beta_{f}"].to_numpy()
        inside &= (v >= lo) & (v <= hi)
    out["ok"] = good & (cond <= max_cond) & inside
    return out


def eb_shrink(expo: pd.DataFrame, groups: pd.Series, stat_rows: "pd.Index | None" = None) -> pd.DataFrame:
    """T3 empirical-Bayes shrinkage of each beta toward the mean of its group (Fund_Nature) at t: w = tau2 / (tau2 + se2), tau2 = cross-sectional
    variance of the betas minus the mean se2, floored at 0. The group statistics use `stat_rows` (one class per family) among the ok rows;
    a group with fewer than 2 such rows is left unshrunk. Returns isin x [z_<k>-ready shrunk betas `b_<k>`] for the ok rows only."""
    ok = expo[expo["ok"].astype(bool)]
    g = groups.reindex(ok.index)
    base = ok if stat_rows is None else ok.loc[ok.index.intersection(stat_rows)]
    out = pd.DataFrame(index=ok.index)
    for f in FACTORS:
        b, s = ok[f"beta_{f}"], ok[f"se_{f}"]
        res = b.copy()
        for name, idx in g.groupby(g).groups.items():
            src = base.loc[base.index.intersection(idx)]
            if len(src) < 2:
                continue
            mean = float(src[f"beta_{f}"].mean())
            tau2 = max(float(src[f"beta_{f}"].var(ddof=1)) - float((src[f"se_{f}"] ** 2).mean()), 0.0)
            se2 = s.loc[idx] ** 2
            w = tau2 / (tau2 + se2) if tau2 > 0 else 0.0 * se2
            res.loc[idx] = w * b.loc[idx] + (1.0 - w) * mean
        out[f"b_{f}"] = res
    return out


# ------------------------------------------------------------------------------------------------------------------ T7 tilts
def rank_z(x: pd.Series) -> pd.Series:
    """Rank -> normal score across the pool ((rank - 0.5) / n); NaN stays NaN."""
    v = x.dropna()
    if v.empty:
        return x * np.nan
    z = pd.Series(norm.ppf((v.rank(method="average") - 0.5) / len(v)), index=v.index)
    return z.reindex(x.index)


def fund_signal(B: pd.DataFrame, direction: dict) -> pd.Series:
    """s = sum_k d(k) z(b_k) / sqrt(K), K = factors with d != 0; z across the rows of B (the eligible pool). A fund without exposure gets 0."""
    active = {f: float(d) for f, d in direction.items() if d and f in FACTORS}
    if not active or B.empty:
        return pd.Series(0.0, index=B.index)
    s = sum(d * rank_z(B[f"b_{f}"]) for f, d in active.items()) / np.sqrt(len(active))
    return s.fillna(0.0)


def tilt(s: pd.Series, strength: float = TILT_STRENGTH) -> pd.Series:
    return (1.0 + strength * s).clip(TILT_LO, TILT_HI)


def channel_signal(s: pd.Series, channel: str, nature: pd.Series, cluster: "pd.Series | None" = None) -> pd.Series:
    """T7 channels: 'a' = the Fund_Nature mean signal for every fund of the nature; 'b' = the signal demeaned within Fund_Nature; 'c' = the
    signal demeaned within the PIT return cluster (a fund outside any cluster keeps 0)."""
    if channel == "a":
        return s.groupby(nature.reindex(s.index)).transform("mean").fillna(0.0)
    if channel == "b":
        return (s - s.groupby(nature.reindex(s.index)).transform("mean")).fillna(0.0)
    if channel == "c":
        c = cluster.reindex(s.index) if cluster is not None else pd.Series(np.nan, index=s.index)
        return (s - s.groupby(c).transform("mean")).where(c.notna(), 0.0).fillna(0.0)
    raise ValueError(f"unknown channel {channel!r}")


def apply_multiplier(scores: pd.DataFrame, mult: pd.Series) -> pd.DataFrame:
    """The OFF scores with score_final x m on eligible rows; mult is indexed by (as_of, isin); a missing pair is 1.0. Nothing else changes."""
    out = scores.copy()
    key = pd.MultiIndex.from_arrays([out["as_of"], out["isin"]])
    m = mult.reindex(key).fillna(1.0).to_numpy()
    elig = out["eligible"].to_numpy(bool)
    out.loc[elig, "score_final"] = out.loc[elig, "score_final"].to_numpy() * m[elig]
    return out


WEIGHT_COLS = ("weight_defensive", "weight_balanced", "weight_dynamic")


def hist_on_dates(hist: pd.DataFrame, at: pd.DatetimeIndex) -> pd.DataFrame:
    """The regime row build_weights uses at each date of `at` (latest row <= t), indexed by `at` (dates with no row are dropped)."""
    h = hist.sort_index()
    pos = h.index.searchsorted(at, side="right") - 1
    keep = pos >= 0
    out = h.iloc[pos[keep]].copy()
    out.index = at[keep]
    return out


def reweight_subportfolios(hist_at: pd.DataFrame, s_sub: pd.DataFrame, strength: float = TILT_STRENGTH) -> pd.DataFrame:
    """T7 (a'): sub-portfolio weights x clip(1 + strength * mean signal of the sub-portfolio's pool), renormalised to the original total.
    s_sub: dates x [Defensiva, Equilibrada, Dinamica]."""
    out = hist_at.copy()
    W = out[list(WEIGHT_COLS)].to_numpy(float)
    S = s_sub.reindex(out.index)[["Defensiva", "Equilibrada", "Dinamica"]].fillna(0.0).to_numpy(float)
    W2 = W * np.clip(1.0 + strength * S, TILT_LO, TILT_HI)
    tot, tot2 = W.sum(axis=1, keepdims=True), W2.sum(axis=1, keepdims=True)
    out[list(WEIGHT_COLS)] = np.where(tot2 > 0, W2 / np.where(tot2 > 0, tot2, 1.0) * tot, W)
    return out


# ------------------------------------------------------------------------------------------------------------------ T7 (ii) Stage M
def scale_states(S: pd.DataFrame, window: int = STATE_SCALE_WINDOW, min_periods: int = 36) -> pd.DataFrame:
    """Each state divided by its trailing `window`-month standard deviation (rows <= t only), so spliced series of different scale share one unit."""
    return S / S.rolling(window, min_periods=min_periods).std()


def stage_m_fit(Fl: pd.DataFrame, Sz: pd.DataFrame, start, end) -> dict:
    """Per factor k: OLS of the next month's factor return f_k(t+1) on the scaled state of its pair s(t), with BOTH t and t+1 in [start, end]
    (the last pair ends inside the window: no return dated after `end` enters). Returns
    {k: {a, b, n, mean_f, sd_fit}} where sd_fit is the in-sample sd of the fitted values (the unit of the direction)."""
    out = {}
    for f in FACTORS:
        y = Fl[f].shift(-1)
        x = Sz[STATE_OF[f]]
        last_t = pd.Timestamp(end) + pd.offsets.MonthEnd(0) - pd.offsets.MonthEnd(1)
        d = pd.concat([x.rename("x"), y.rename("y")], axis=1).loc[pd.Timestamp(start):last_t].dropna()
        if len(d) < 36:
            out[f] = None
            continue
        b, a = np.polyfit(d["x"].to_numpy(), d["y"].to_numpy(), 1)
        fit = a + b * d["x"]
        out[f] = {"a": float(a), "b": float(b), "n": int(len(d)), "mean_f": float(d["y"].mean()), "sd_fit": float(fit.std(ddof=1)),
                  "first": str(d.index[0].date()), "last": str(d.index[-1].date())}
    return out


def stage_m_directions(coef: dict, sz_row: pd.Series) -> dict:
    """T7 (ii): d(k) = clip((a + b s(t) - mean_f) / sd_fit, -1, 1) from the frozen coefficients; 0 where a coefficient or state is missing."""
    out = {}
    for f in FACTORS:
        c = coef.get(f)
        x = sz_row.get(STATE_OF[f], np.nan) if sz_row is not None else np.nan
        if not c or not np.isfinite(x) or not c["sd_fit"] > 0:
            out[f] = 0.0
            continue
        out[f] = float(np.clip((c["a"] + c["b"] * x - c["mean_f"]) / c["sd_fit"], -1.0, 1.0))
    return out


# ------------------------------------------------------------------------------------------------------------------ T7 (c) PIT clusters
def pit_clusters(R: pd.DataFrame, t, isins, k: int = N_CLUSTERS, min_overlap: int = CLUSTER_MIN_OVERLAP) -> pd.Series:
    """Average-linkage clusters of `isins` on the correlation distance (1 - rho) of their monthly returns up to and including t (expanding
    window); pairwise-complete correlations need `min_overlap` common months, otherwise the distance is 1. Funds with fewer than
    `min_overlap` months are left out (NaN). Returns a label (1..k) per isin."""
    t = pd.Timestamp(t)
    Y = R.loc[R.index <= t, R.columns.intersection(pd.Index(isins))]
    Y = Y.loc[:, Y.notna().sum() >= min_overlap]
    out = pd.Series(np.nan, index=pd.Index(isins, name="isin"))
    if Y.shape[1] < 2:
        return out
    M = Y.notna().to_numpy(float)
    Y0 = np.nan_to_num(Y.to_numpy(float))
    n = M.T @ M
    sx = Y0.T @ M                                   # sx[i, j] = sum over common months of y_i
    sxx = (Y0 ** 2).T @ M
    sxy = Y0.T @ Y0
    with np.errstate(divide="ignore", invalid="ignore"):
        num = n * sxy - sx * sx.T
        den = np.sqrt((n * sxx - sx ** 2) * (n * sxx.T - sx.T ** 2))
        rho = num / den
    rho = np.where((n >= min_overlap) & np.isfinite(rho), np.clip(rho, -1.0, 1.0), 0.0)
    D = 1.0 - rho
    np.fill_diagonal(D, 0.0)
    D = (D + D.T) / 2.0
    Z = linkage(squareform(D, checks=False), method="average")
    labels = fcluster(Z, t=min(k, Y.shape[1]), criterion="maxclust")
    out.loc[Y.columns] = labels
    return out


def adjusted_rand(a: pd.Series, b: pd.Series) -> float:
    """Adjusted Rand index of two labelings over their common non-missing members (NaN if fewer than 2)."""
    common = a.dropna().index.intersection(b.dropna().index)
    if len(common) < 2:
        return float("nan")
    ct = pd.crosstab(a.loc[common], b.loc[common]).to_numpy()
    comb = lambda x: x * (x - 1) / 2.0
    s_ij = comb(ct).sum()
    s_a, s_b = comb(ct.sum(axis=1)).sum(), comb(ct.sum(axis=0)).sum()
    total = comb(len(common))
    exp = s_a * s_b / total
    mx = (s_a + s_b) / 2.0
    return float((s_ij - exp) / (mx - exp)) if mx != exp else 1.0


# ------------------------------------------------------------------------------------------------------------------ T7 (d) risk constraint
def scenario_losses(B: pd.DataFrame) -> pd.DataFrame:
    """Per fund, its return (decimal) under each fixed shock from its shrunk exposure; the oil shock is two-sided (the worse of +30 % and -30 %).
    Columns: the scenario names plus `worst` (the most negative of them). A fund without the exposure loses 0 in that scenario."""
    out = pd.DataFrame(index=B.index)
    for name, (f, shocks) in SCENARIOS.items():
        b = B[f"b_{f}"].fillna(0.0)
        out[name] = np.minimum.reduce([b * s for s in shocks]) if len(shocks) > 1 else b * shocks[0]
    out["worst"] = out[list(SCENARIOS)].min(axis=1)
    return out


def penalty_multiplier(worst_loss: pd.Series, gamma: float) -> pd.Series:
    """T7 (d2): m = clip(1 - gamma * z+(loss magnitude), 0.70, 1.0); z across the pool, no binary cut."""
    mag = (-worst_loss).clip(lower=0.0)
    sd = mag.std(ddof=0)
    z = (mag - mag.mean()) / sd if sd > 0 else mag * 0.0
    return (1.0 - gamma * z.clip(lower=0.0)).clip(TILT_LO, 1.0)


def cap_breaches(W_t: pd.Series, L: pd.DataFrame, cap: float) -> "tuple[str | None, str | None]":
    """For one date's master weights: (scenario, isin of the largest contributor) of the worst breaching scenario, or (None, None) when the
    portfolio's loss is within `cap` in every scenario. Cash and funds without a loss row contribute 0."""
    w = W_t.dropna()
    w = w[w > 0]
    if w.empty:
        return None, None
    Lw = L.reindex(w.index).fillna(0.0)
    port = {sc: float((w * Lw[sc]).sum()) for sc in SCENARIOS}
    worst = min(port, key=port.get)
    if port[worst] >= -cap:
        return None, None
    contrib = w * Lw[worst]
    return worst, str(contrib.idxmin())


# ------------------------------------------------------------------------------------------------------------------ T2 mandate metrics
def real_series(net: pd.Series, ipc_yoy: pd.Series) -> pd.Series:
    """Monthly net return deflated by the annual CPI known at t (decimal): (1 + r) / (1 + ipc) ** (1/12) - 1."""
    i = ipc_yoy.reindex(net.index)
    return (1.0 + net) / (1.0 + i) ** (1.0 / 12.0) - 1.0


def drawdown_path(r: pd.Series) -> pd.Series:
    """d_t = V_t / max V - 1 of the chained path, the convention of pit_cdar.cdar (V starts at the first return); NaN months skipped."""
    x = r.dropna()
    cum = np.cumprod(1.0 + x.to_numpy(float))
    return pd.Series(cum / np.maximum.accumulate(cum) - 1.0, index=x.index)


def cdar_over(r: pd.Series, months: "pd.Index | None" = None, alpha: float = 0.90) -> float:
    """pit_cdar.cdar restricted to the drawdown observations of `months` (None = all, identical to pit_cdar.cdar)."""
    d = drawdown_path(r)
    if months is not None:
        d = d.reindex(d.index.intersection(months))
    if d.empty:
        return float("nan")
    v = np.sort(d.to_numpy())
    k = max(int(round((1.0 - alpha) * len(v))), 1)
    return float(v[:k].mean())


def forward_max_drawdown(net: pd.Series, horizon: int = 12) -> pd.Series:
    """Per month t: the max drawdown (<= 0) of the chained series over the `horizon` months from t (start = 1); NaN when a month is missing.
    `< -0.15` reproduces macro_legs_gate.forward_dd_breach."""
    r = net.to_numpy(dtype=float)
    out = np.full(len(r), np.nan)
    for i in range(len(r) - horizon + 1):
        w = r[i:i + horizon]
        if not np.isfinite(w).all():
            continue
        path = np.concatenate([[1.0], np.cumprod(1.0 + w)])
        out[i] = float((path / np.maximum.accumulate(path) - 1.0).min())
    return pd.Series(out, index=net.index)


def ann_return(r: pd.Series) -> float:
    x = r.dropna()
    return float(np.prod(1.0 + x.to_numpy()) ** (12.0 / len(x)) - 1.0) if len(x) else float("nan")


def mandate_metrics(real: pd.Series, regime: pd.Series, adverse=ADVERSE_REGIMES) -> dict:
    """T2 metrics of one real net series: annual real return (whole), CDaR90 and the worst forward 12-month max drawdown over the adverse
    months, months breaching -15 %, and the same per adverse regime."""
    fmd = forward_max_drawdown(real)
    adv = regime.index[regime.isin(adverse)]
    out = {"real_ann": ann_return(real), "cdar90_adverse": cdar_over(real, adv), "worst12_adverse": float(fmd.reindex(adv).min()),
           "cdar90_whole": cdar_over(real), "breach_months": int((fmd < -0.15).sum())}
    for g in adverse:
        m = regime.index[regime == g]
        out[f"cdar90_{g}"] = cdar_over(real, m)
        out[f"worst12_{g}"] = float(fmd.reindex(m).min()) if len(m) else float("nan")
        out[f"real_ann_{g}"] = ann_return(real.reindex(m))
    return out


def meets_floor(off: dict, on: dict) -> dict:
    """T2: F1 = CDaR90 or worst 12-month max drawdown over the adverse months better by >= 2 pp with real return <= 0.25 pp/yr lower;
    F2 = real return >= +1.0 pp/yr with no deterioration of either drawdown measure."""
    d_ret = on["real_ann"] - off["real_ann"]
    d_cdar = on["cdar90_adverse"] - off["cdar90_adverse"]
    d_w12 = on["worst12_adverse"] - off["worst12_adverse"]
    f1 = (d_cdar >= FLOOR_DD or d_w12 >= FLOOR_DD) and d_ret >= -FLOOR_COST
    f2 = d_ret >= FLOOR_RETURN and d_cdar >= 0 and d_w12 >= 0
    return {"d_real_ann": d_ret, "d_cdar90_adverse": d_cdar, "d_worst12_adverse": d_w12, "F1": bool(f1), "F2": bool(f2), "meets": bool(f1 or f2)}


# ------------------------------------------------------------------------------------------------------------------ T8 power
def episodes(mask: pd.Series, gap: int = EPISODE_GAP) -> list:
    """Maximal runs of True months, merged when separated by fewer than `gap` months. Returns a list of index lists (the episodes)."""
    idx = list(np.flatnonzero(mask.to_numpy(bool)))
    eps, cur = [], []
    for i in idx:
        if cur and i - cur[-1] - 1 >= gap:
            eps.append(cur)
            cur = []
        cur.append(i)
    if cur:
        eps.append(cur)
    return [list(mask.index[e]) for e in eps]


def episode_bootstrap_se(stat, a: pd.Series, b: pd.Series, eps: list, n: int = N_BOOT, seed: int = BOOT_SEED) -> float:
    """SE of stat(a_sample, b_sample) - stat-free: the paired statistic is recomputed on `n` resamples of whole episodes (with replacement),
    each resample the concatenation of the drawn episodes' months in draw order. NaN with fewer than 2 episodes."""
    if len(eps) < 2:
        return float("nan")
    rng = np.random.default_rng(seed)
    vals = []
    for _ in range(n):
        pick = rng.integers(0, len(eps), len(eps))
        months = [m for j in pick for m in eps[j]]
        ra = pd.Series(a.reindex(months).to_numpy(), index=pd.RangeIndex(len(months)))
        rb = pd.Series(b.reindex(months).to_numpy(), index=pd.RangeIndex(len(months)))
        vals.append(stat(ra, rb))
    v = np.asarray(vals, float)
    v = v[np.isfinite(v)]
    return float(v.std(ddof=1)) if len(v) > 1 else float("nan")


def mde(se: float, alpha: float = 0.05, power: float = 0.80) -> float:
    return float((norm.ppf(1 - alpha) + norm.ppf(power)) * se) if np.isfinite(se) else float("nan")


def classify_cell(effect: float, mde_value: float, floor: float) -> str:
    """T8 / A1.6: 'candidate' when the effect reaches the floor; 'not testable' when it does not and the MDE exceeds the floor (or is
    unknown); 'irrelevant' otherwise (the design could have seen an effect of the floor's size)."""
    if np.isfinite(effect) and effect >= floor:
        return "candidate"
    if not np.isfinite(mde_value) or mde_value > floor:
        return "not testable"
    return "irrelevant"
