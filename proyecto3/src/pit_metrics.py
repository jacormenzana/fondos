# proyecto3/src/pit_metrics.py
# -*- coding: utf-8 -*-
"""
Point-in-time (PIT) fund metrics for the P3 backtester -- FND-0159, Wave B step d1a.

For every month-end t the scorer's inputs are recomputed from the NAV observed up to t ONLY (an
expanding window), instead of reading today's `since_inception` values from fund_metrics (which use
the whole history -> look-ahead). Pure: no DB, no pipeline imports; the caller supplies a wide NAV
panel (month-end dates x ISINs, NaN where a fund has no observation) and the IPC / risk-free series.

Definitions are P2's, vectorized over time (one numpy pass per fund) instead of re-running P2 per
date, and are pinned to P2's own pure functions by proyecto3/tests/test_pit_metrics.py on every
truncation point (P#11: same maths, no divergent copy -- the test, not this file, is the guarantee):
  * return_ann = (NAV_t / NAV_0) ** (1 / years) - 1, years = shared.annualization.years_spanned(n) (n/12 legacy, (n-1)/12 with
    FND-0240) -- returns.annualized_return
  * vol_ann    = std(simple monthly returns, ddof=1) * sqrt(12), needs >= 2 returns
  * sharpe     = (return_ann - rf_t) / vol_ann, rf_t = deposit rate as of the month of t
    (rolling_stats.resolve_rf_rate semantics: month-end align, ffill, bfill before the series); with
    SHARPE_RF_PERIOD_MEAN_ENABLED (FND-0489 D1) rf_t = the mean monthly rate over the window's return months up to t
    (shared.risk_free, the definition P2 uses; it reads only rates of months <= t)
  * max_dd     = min over the expanding drawdown vs running max
  * *_real     = same on NAV deflated by IPC as of t (deflation.deflate_nav: backward as-of on
    shared.deflation_alignment.cpi_lookup_dates, i.e. the NAV's own month-end with FND-0241)
  * srri_nav   = ESMA bucket of vol_ann (srri.compute_srri: needs 13 NAV; NaN = not computable, also if vol > 5.0)

Dates: P2 works on the RAW NAV dates (most funds report mid/late month, not month-end) and aligns IPC
by backward as-of on that raw date and rf on the month-end of it; this module does the same with
whatever DatetimeIndex it is given, and is bit-identical to P2 on raw dates (verified on a live sample:
stored since_inception max_dd/return_ann/vol_ann/sharpe/srri_nav/return_ann_real all equal). Feeding a
month-end-normalized panel (as Backtester._load_nav_matrix does) shifts the IPC as-of by up to one month
-> return_ann_real differs by ~1e-4 for non-month-end funds; nominal metrics are date-agnostic.

PIT specifics that P2's live path does not need:
  * ipc_lag_months: IPC for month m is only published ~m+2 -> the real series at t deflates with the
    IPC of t - lag (0 = P2-identical, used by the regression pin; the backtester passes
    shared.config.REGIME_PUBLICATION_LAG_MONTHS['ipc_index']).
  * a fund has values only at dates where it has a NAV observation (NaN elsewhere): the PIT universe
    at t is "funds with a value at t".

Not here (later steps): persistence / capture / momentum over the PIT peer set (d1b), short-horizon
gates from daily NAV (d1c).
"""

import importlib.util
import sys
import types
from pathlib import Path

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from shared.config import RISK_FREE_RATE_ANN
from shared.ratio_floor import degenerate_vol_mask   # FND-0405: the same floor as P2 (parity: the backtest evaluates the production model)
from shared.annualization import by_dates_enabled, month_ordinals, years_spanned   # FND-0240 / FND-0253: the producers' conventions, read at call time
from shared.closed_month import closed_window_bounds, closed_windows_enabled   # FND-0438 2b: the same closed-month window as P2
from shared.deflation_alignment import cpi_lookup_dates   # FND-0241: which CPI month a NAV date belongs to
from shared import risk_free as _risk_free               # FND-0489 D1: the window's mean rate, one definition for P2 and the PIT

_P2_SRC = _ROOT / "proyecto2" / "src"
_P2_MODULES: dict = {}

PERIODS_PER_YEAR = 12


def load_p2_calc(name: str, subdir: str = "calculations"):
    """Load a PURE P2 module (calculations: returns, drawdown, deflation, srri, short_horizon, ...;
    utils: validators) by file path.

    P2 modules import each other as `src.calculations.*`, which collides with P3's own `src` package, so
    they are loaded by path as members of a private package (`_p2_<subdir>`; this also resolves their
    relative imports such as `from .deflation import ...`). Modules that import `src.*` absolutely
    (risk_metrics, run_pipeline, ...) cannot be loaded this way."""
    key = (subdir, name)
    if key not in _P2_MODULES:
        pkg = f"_p2_{subdir}"
        if pkg not in sys.modules:
            package = types.ModuleType(pkg)
            package.__path__ = [str(_P2_SRC / subdir)]
            sys.modules[pkg] = package
        full = f"{pkg}.{name}"
        spec = importlib.util.spec_from_file_location(full, _P2_SRC / subdir / f"{name}.py")
        mod = importlib.util.module_from_spec(spec)
        sys.modules[full] = mod
        spec.loader.exec_module(mod)
        _P2_MODULES[key] = mod
    return _P2_MODULES[key]


def _srri_tables():
    srri = load_p2_calc("srri")
    edges = np.array([t for t, _ in srri._SRRI_THRESHOLDS], dtype=float)
    buckets = np.array([b for _, b in srri._SRRI_THRESHOLDS], dtype=float)
    return edges, buckets, srri._VOL_SANITY_CAP


METRICS = ("max_dd", "return_ann", "vol_ann", "sharpe", "return_ann_real", "max_dd_real", "srri_nav", "n_obs")
# FND-0303 V2: what a common trailing window replaces (PREREG_FND-0303 section 2: return_ann, sharpe, max_dd, and the real / vol versions
# computed in the same pass). srri_nav and the momentum input (the expanding return_ann) are NOT replaced.
TRAILING_KEYS = ("return_ann", "return_ann_real", "vol_ann", "sharpe", "max_dd", "max_dd_real")


def _month_end(index) -> pd.DatetimeIndex:
    return pd.DatetimeIndex(pd.to_datetime(index)) + pd.offsets.MonthEnd(0)


def _period_mean_inputs(dates: pd.DatetimeIndex, rf: "pd.DataFrame | None", fallback: float):
    """FND-0489 D1: (monthly rate table, calendar month ordinal of each date) while SHARPE_RF_PERIOD_MEAN_ENABLED, else (None, None)."""
    if not _risk_free.period_mean_enabled():
        return None, None
    return _risk_free.MonthlyRates(rf, fallback), np.asarray(month_ordinals(dates), dtype="int64")


def aligned_rf(dates: pd.DatetimeIndex, rf: "pd.DataFrame | None", fallback: float = RISK_FREE_RATE_ANN) -> np.ndarray:
    """Risk-free rate (decimal) as of each date: month-end align, ffill, bfill before the series start
    (resolve_rf_rate semantics). `rf` has columns date, rate. Constant `fallback` when rf is None/empty."""
    if rf is None or len(rf) == 0:
        return np.full(len(dates), fallback, dtype=float)
    s = rf.copy()
    s["date"] = _month_end(s["date"])
    s = s.sort_values("date").drop_duplicates("date", keep="last").set_index("date")["rate"].astype(float)
    targets = _month_end(dates)                         # resolve_rf_rate aligns the target date to month-end
    return _asof_filled(s, targets)


def _asof_filled(s: pd.Series, targets: pd.DatetimeIndex) -> np.ndarray:
    """`s` (unique date index) forward-filled, then back-filled, looked up at `targets`. `targets` may repeat a date: the NAV panel
    holds raw dates, and two funds that report on different days of the same month (a weekday and the calendar month-end) put
    the same month-end twice in the lookup index. The fill is computed on the UNIQUE dates, so a repeated target only repeats its value
    (bit-identical to the plain lookup when the dates are unique)."""
    unique = pd.DatetimeIndex(targets).unique()
    filled = s.reindex(s.index.union(unique)).sort_index().ffill().bfill()
    return filled.reindex(pd.DatetimeIndex(targets)).to_numpy()


def first_observable_date(rf: "pd.DataFrame | None", ipc: "pd.DataFrame | None", lag_months: int = 0) -> "pd.Timestamp | None":
    """First month-end at which BOTH the risk-free series and the (publication-lagged) IPC are observable; None when
    neither exists. Before it, aligned_rf / aligned_ipc fall back to bfill (the earliest value, P2's documented
    contract), which for an EVALUATION date earlier than this would use data that did not exist yet."""
    firsts = []
    if rf is not None and len(rf):
        firsts.append(_month_end(rf["date"]).min())
    if ipc is not None and len(ipc):
        firsts.append(_month_end(ipc["date"]).min() + pd.offsets.MonthEnd(int(lag_months)))
    return max(firsts) if firsts else None


def assert_series_cover(at: pd.DatetimeIndex, rf: "pd.DataFrame | None", ipc: "pd.DataFrame | None", lag_months: int = 0) -> None:
    """FND-0228: refuse to evaluate a date before the rf / IPC series are observable (the bfill would leak the first value
    backwards). Dates after it are safe: the bfill then only reaches NAV history older than the series."""
    first = first_observable_date(rf, ipc, lag_months)
    if first is not None and len(at) and pd.DatetimeIndex(at).min() < first:
        raise ValueError(f"PIT evaluation date {pd.DatetimeIndex(at).min().date()} precedes the first month at which the "
                         f"risk-free rate and the lagged IPC are both observable ({first.date()}): the backward fill of "
                         f"aligned_rf / aligned_ipc would use a later value. Start the backtest on or after {first.date()}.")


def aligned_ipc(dates: pd.DatetimeIndex, ipc: "pd.DataFrame | None", lag_months: int = 0) -> "np.ndarray | None":
    """IPC index observable at each date: backward as-of (deflate_nav semantics, bfill before the series),
    after delaying the IPC by `lag_months` (publication lag). None when there is no IPC."""
    if ipc is None or len(ipc) == 0:
        return None
    s = ipc[["date", "ipc_index"]].copy()
    s["date"] = _month_end(s["date"])
    if lag_months:
        s["date"] = s["date"] + pd.offsets.MonthEnd(int(lag_months))
    s = s.sort_values("date").drop_duplicates("date", keep="last").set_index("date")["ipc_index"].astype(float)
    return _asof_filled(s, pd.DatetimeIndex(dates))


def _fund_expanding(x: np.ndarray, rf_t: np.ndarray, ipc_t: "np.ndarray | None", months: "np.ndarray | None" = None) -> dict:
    """Expanding metrics of ONE fund over its consecutive observations x (all finite, > 0).

    `months` (FND-0253, only with ANNUALIZATION_BY_DATES_ENABLED): calendar-month ordinal of each observation. The horizon of the
    expanding window ending at observation i is then the dense-equivalent number of points of the first..i-th month (identical to the row
    count for a fund without gaps) and a return spanning k months enters the expanding vol as a k-month return. None = the row convention."""
    m = len(x)
    n = np.arange(1, m + 1, dtype=float)
    n_eff = n if months is None else (months - months[0] + 1).astype(float)      # == n when the observations are consecutive months
    kg = None if months is None else np.maximum(np.diff(months), 1).astype(float)
    if kg is not None and (kg == 1.0).all():
        kg = None                                                              # dense: the legacy expressions below, bit-for-bit
    nan = np.full(m, np.nan)
    out = {k: nan.copy() for k in METRICS}
    out["n_obs"] = n

    cm = np.maximum.accumulate(x)
    out["max_dd"] = np.minimum.accumulate(x / cm - 1.0)

    with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
        if m >= 2:
            # FND-0240: same exponent as returns.annualized_return (N points span N-1 intervals when the switch is on)
            inv_years = 1.0 / years_spanned(n_eff[1:], PERIODS_PER_YEAR)
            out["return_ann"][1:] = (x[1:] / x[0]) ** inv_years - 1.0

            r = x[1:] / x[:-1] - 1.0                           # simple monthly returns (pct_change)
            k = np.arange(1, m, dtype=float)                   # returns available at obs index 1..m-1
            var = np.full(m - 1, np.nan)
            ok = k >= 2
            if kg is None:
                # variance is shift-invariant; centring avoids cancellation. The centre is the FIRST return, known at every t: the mean of
                # the whole series (2026-11-29) made each value at t depend on later returns in its last bits (|d| up to 5e-10; a fund flat
                # up to t got vol 4.9e-10 instead of 0), enough to flip ties between share classes and move 12-month windows by up to 7 bp.
                rc = r - r[0]
                cs1, cs2 = np.cumsum(rc), np.cumsum(rc * rc)
                var[ok] = np.maximum((cs2[ok] - cs1[ok] ** 2 / k[ok]) / (k[ok] - 1.0), 0.0)
            else:
                # FND-0253: expanding k-weighted variance, sum((r - k mu)^2 / k) / (t - 1) with mu = sum(r) / sum(k)
                #   = (sum(r^2 / k) - (sum r)^2 / sum k) / (t - 1)
                csr, csk, csq = np.cumsum(r), np.cumsum(kg), np.cumsum(r * r / kg)
                var[ok] = np.maximum((csq[ok] - csr[ok] ** 2 / csk[ok]) / (k[ok] - 1.0), 0.0)
            vol = np.sqrt(var) * np.sqrt(PERIODS_PER_YEAR)
            out["vol_ann"][1:] = vol

            sharpe = (out["return_ann"] - rf_t) / out["vol_ann"]
            sharpe[~np.isfinite(sharpe) | (out["vol_ann"] == 0) | degenerate_vol_mask(out["vol_ann"])] = np.nan     # FND-0405: the production floor, same constants
            out["sharpe"] = sharpe

            edges, buckets, cap = _srri_tables()
            vol_full = out["vol_ann"]
            srri = np.full(m, np.nan)                          # unknown until 13 NAV, as P2 stores it (NULL)
            valid = (n >= 13) & np.isfinite(vol_full) & (vol_full <= cap)
            idx = np.searchsorted(edges, vol_full[valid], side="right") - 1
            srri[valid] = buckets[np.clip(idx, 0, len(buckets) - 1)]
            out["srri_nav"] = srri
        else:
            out["srri_nav"] = np.full(m, np.nan)

        if ipc_t is not None:
            y = x / ipc_t                                      # deflated NAV up to a constant (base cancels)
            out["max_dd_real"] = np.minimum.accumulate(y / np.maximum.accumulate(y) - 1.0)
            if m >= 2:
                out["return_ann_real"][1:] = (y[1:] / y[0]) ** (1.0 / years_spanned(n_eff[1:], PERIODS_PER_YEAR)) - 1.0
    return out


def expanding_risk_metrics(
    nav_wide: pd.DataFrame,
    ipc: "pd.DataFrame | None" = None,
    rf: "pd.DataFrame | None" = None,
    ipc_lag_months: int = 0,
    rf_fallback: float = RISK_FREE_RATE_ANN,
) -> dict:
    """Expanding-window risk metrics for every fund and month-end.

    nav_wide: DatetimeIndex (month-end, ascending) x ISIN, NaN where the fund has no observation.
    ipc: DataFrame[date, ipc_index] (load_ipc); rf: DataFrame[date, rate] decimal (load_rf_rate).
    Returns {metric: DataFrame shaped like nav_wide}, values only at dates where the fund has a NAV.
    A fund's series starts at its first valid NAV; internal gaps are skipped exactly as P2 does (it
    works on the fund's own dropna'd observations)."""
    dates = pd.DatetimeIndex(nav_wide.index)
    rf_t = aligned_rf(dates, rf, rf_fallback)
    # FND-0241: look the CPI up on each NAV date's own month-end when the switch is on (deflate_nav does the same)
    ipc_t = aligned_ipc(pd.DatetimeIndex(cpi_lookup_dates(dates)), ipc, ipc_lag_months)
    arrays = {k: np.full(nav_wide.shape, np.nan) for k in METRICS}

    values = nav_wide.to_numpy(dtype=float)
    month_ords = month_ordinals(dates) if by_dates_enabled() else None      # FND-0253
    rf_table, rf_months = _period_mean_inputs(dates, rf, rf_fallback)        # FND-0489 D1 (None, None while the switch is OFF)
    for j in range(values.shape[1]):
        col_vals = values[:, j]
        mask = np.isfinite(col_vals) & (col_vals > 0)
        if not mask.any():
            continue
        pos = np.flatnonzero(mask)
        fund_rf = rf_t[pos] if rf_table is None else _risk_free.expanding_mean_rates(rf_table, int(rf_months[pos[0]]), rf_months[pos])
        fund = _fund_expanding(col_vals[pos], fund_rf, None if ipc_t is None else ipc_t[pos],
                               None if month_ords is None else month_ords[pos])
        for k in METRICS:
            arrays[k][pos, j] = fund[k]
    return {k: pd.DataFrame(a, index=nav_wide.index, columns=nav_wide.columns) for k, a in arrays.items()}


def trailing_risk_metrics(
    nav_wide: pd.DataFrame,
    ipc: "pd.DataFrame | None" = None,
    rf: "pd.DataFrame | None" = None,
    ipc_lag_months: int = 0,
    rf_fallback: float = RISK_FREE_RATE_ANN,
    window_months: int = 60,
) -> dict:
    """FND-0303 V2: the same risk metrics over a COMMON trailing window instead of the whole history.

    For every fund and every date at which it has a NAV, the window is the fund's observations with date > date - DateOffset(window_months)
    (the definition of P2 `returns.trailing_window`, so it is the window of the stored `rolling_5y` for 60 months). The metrics of the window
    are the LAST value of `_fund_expanding` run on the window's own observations: the formulas are the expanding ones by construction (and
    pinned against P2 by tests/test_pit_trailing_window_fnd0303.py).

    A fund whose window holds fewer than `window_months` observations is not evaluable: its TRAILING_KEYS are NaN (a partial window must never
    be scored beside full ones -- defect D2) and `n_obs` still reports the count, so the candidate filter can exclude it (min_obs).

    With TRAILING_WINDOW_CLOSED_MONTH_ENABLED (FND-0438 2b) the window at a date is the closed-month window known at that date (shared/closed_month.py): from the close
    `window_months` before the newest closed month to that close, both included, so a full window holds `window_months` + 1 observations. At an open-month
    date it is the window of the last close.
    Returns {metric: DataFrame shaped like nav_wide} for TRAILING_KEYS + n_obs."""
    dates = pd.DatetimeIndex(nav_wide.index)
    rf_t = aligned_rf(dates, rf, rf_fallback)
    ipc_t = aligned_ipc(pd.DatetimeIndex(cpi_lookup_dates(dates)), ipc, ipc_lag_months)
    keys = TRAILING_KEYS + ("n_obs",)
    arrays = {k: np.full(nav_wide.shape, np.nan) for k in keys}
    values = nav_wide.to_numpy(dtype=float)
    month_ords = month_ordinals(dates) if by_dates_enabled() else None
    rf_table, rf_months = _period_mean_inputs(dates, rf, rf_fallback)        # FND-0489 D1 (None, None while the switch is OFF)
    offset = pd.DateOffset(months=int(window_months))
    closed = closed_windows_enabled()
    full = int(window_months) + (1 if closed else 0)                         # observations of a complete window
    for j in range(values.shape[1]):
        col_vals = values[:, j]
        mask = np.isfinite(col_vals) & (col_vals > 0)
        if not mask.any():
            continue
        pos = np.flatnonzero(mask)
        fd = dates[pos]
        if closed:
            starts, ends = closed_window_bounds(fd, window_months)
            f_ords = month_ordinals(fd)
        else:
            starts = np.searchsorted(fd.to_numpy(), (fd - offset).to_numpy(), side="right")      # first row with date > t - window
            ends = np.arange(len(pos))
        x, r_t = col_vals[pos], rf_t[pos]
        i_t = None if ipc_t is None else ipc_t[pos]
        m_t = None if month_ords is None else month_ords[pos]
        for i in range(len(pos)):
            lo, hi = int(starts[i]), int(ends[i])
            if lo < 0:                                                        # closed window without its base close: report the partial count, below a full window
                n = 0 if hi < 0 else min(hi - int(np.searchsorted(f_ords, f_ords[hi] - int(window_months), side="left")) + 1, full - 1)
            else:
                n = hi - lo + 1
            arrays["n_obs"][pos[i], j] = n
            if n < full:
                continue
            w_rf = (r_t[lo:hi + 1] if rf_table is None                        # FND-0489 D1: the window's own mean rate, from its first month
                    else _risk_free.expanding_mean_rates(rf_table, int(rf_months[pos[lo]]), rf_months[pos[lo:hi + 1]]))
            w = _fund_expanding(x[lo:hi + 1], w_rf, None if i_t is None else i_t[lo:hi + 1],
                                None if m_t is None else m_t[lo:hi + 1])
            for k in TRAILING_KEYS:
                arrays[k][pos[i], j] = w[k][-1]
    return {k: pd.DataFrame(a, index=nav_wide.index, columns=nav_wide.columns) for k, a in arrays.items()}
