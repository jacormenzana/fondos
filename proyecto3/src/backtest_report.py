# proyecto3/src/backtest_report.py
# -*- coding: utf-8 -*-
"""
What sheet 3_Backtesting of the monthly report shows, computed from the POINT-IN-TIME backtest table (FND-0469). Pure: no database, no Excel (R-7).

The defect it replaces: the report ran the legacy look-ahead engine, so only the regime that had stored scores was evaluated, the GLOBAL row printed
the length of the table next to means of that one regime, today's IPC+M3 was applied to the whole history and the "benchmark" was the first 100 ISIN
columns. Every one of those now has a gate that RAISES (a report with wrong figures is not written):

  [GATE:BT_PIT_ENGINE]        the table carries the point-in-time columns (the legacy run() does not)
  [GATE:BT_REGIME_COVERAGE]   every month whose window the data covers is evaluated, with a portfolio; only the tail whose window runs past the data is excluded, and counted
  [GATE:BT_SAMPLE_PARITY]     the per-regime counts add up to the GLOBAL count, which is the number of rows behind every mean and hit rate
  [GATE:BT_TARGET]            both objectives are present wherever they can be known and neither is a single repeated value

Two objectives, side by side (owner decision 2026-11-29):
  * REALISED  IPC + M3 over [t, t+12]: the same definition (shared/objective.py), unlagged, read at t+12 by DATE. Did capital keep its value?
  * KNOWN AT t: `target_12m` of the point-in-time table (publication-lagged), what could be aimed at when the window started.
A window's regime is the one at its START; its 12 months may cross other regimes.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from proyecto3.src.backtest_inference import drawdown_probability, effective_sample_size, paired_sharpe_difference
from proyecto3.src.pit_backtest import build_weights, cash_index, forward_returns, pool_weights, portfolio_returns, series_stats
from proyecto3.src.pit_benchmarks import benchmark_series
from shared.objective import OBJECTIVE_INPUTS, last_common_month as _last_common_month

PIT_REPORT_START = "2005-01-31"
PIT_REPORT_TX_COST_BPS = 25.0          # cost per side; the same default as scripts/launch/p3_pit_backtest.py (P#11)
HORIZON_MONTHS = 12
DD_HORIZON_MONTHS = 36
REQUIRED_COLUMNS = ("regime", "n_funds", "cash_ret_1m", "ret_1m", "bench_1m", "net_turnover_1m",
                    "ret_12m", "bench_12m", "cov_12m", "target_12m")


class BacktestGateError(RuntimeError):
    """A point-in-time backtest table that must not be reported."""


def _gate(code: str, ok: bool, message: str) -> None:
    if not ok:
        raise BacktestGateError(f"[GATE:{code}] {message}")


def _month(d) -> int:
    d = pd.Timestamp(d)
    return d.year * 12 + d.month - 1


def non_overlapping_count(dates, months: int = HORIZON_MONTHS) -> int:
    """How many windows of `months` can be picked, greedily from the first, with start dates at least `months` apart. Works on the gapped dates of one regime
    (taking every 12th row of a filtered table would not)."""
    count, last = 0, None
    for m in sorted(_month(d) for d in dates):
        if last is None or m - last >= months:
            count, last = count + 1, m
    return count


def last_common_month(macro: pd.DataFrame, columns=OBJECTIVE_INPUTS) -> pd.Timestamp:
    """The last month for which EVERY input of the objective has a real value (the classifier forward-fills; a filled month is not a realised one).
    One definition (shared.objective.last_common_month, also the cut-off of the cover and 1_Cartera objective); here a missing input raises."""
    end = _last_common_month(macro, columns)
    _gate("BT_TARGET", end is not None,
          f"objective inputs without data: {[c for c in columns if c not in macro.columns or macro[c].last_valid_index() is None]}")
    return end


def realised_objective(unlagged_annual: pd.Series, at: pd.DatetimeIndex, last_real: pd.Timestamp, months: int = HORIZON_MONTHS) -> pd.Series:
    """IPC + M3 actually observed over [t, t+months] for months=12: the unlagged annual objective dated t+12, by exact date. NaN past `last_real`."""
    _gate("BT_TARGET", months == HORIZON_MONTHS, "the realised objective is defined for 12-month windows (year-on-year inputs)")
    ends = pd.DatetimeIndex([t + pd.offsets.MonthEnd(months) for t in at])
    values = unlagged_annual.reindex(ends).to_numpy(dtype=float)
    values = np.where(ends <= pd.Timestamp(last_real), values, np.nan)
    return pd.Series(values, index=at)


def pool_costed(scores: pd.DataFrame, regime_hist: pd.DataFrame, nav: pd.DataFrame, rate, at: pd.DatetimeIndex, max_stale_days: int,
                bps: float = PIT_REPORT_TX_COST_BPS) -> dict:
    """The equal-weighted eligible pool charged like the portfolio: {'ret_12m': entry cost once per window, 'net_1m': chained series net of its own turnover,
    'free_12m': the same pool at no cost}. One pool (pit_backtest.pool_weights) through the engine's return and cost layer, so 'free_12m' IS the table's
    frictionless `bench_12m` (check_pool_parity) and free minus costed is the cost charge alone (Case 1, 2026-11-29)."""
    W = pool_weights(scores, regime_hist, at)
    grid = pd.date_range(at.min(), at.max() + pd.offsets.MonthEnd(HORIZON_MONTHS), freq=pd.offsets.MonthEnd())
    cidx = cash_index(rate, grid)
    out = {}
    for w in (1, HORIZON_MONTHS):
        R = forward_returns(nav, at, w, max_stale_days)
        ends = pd.DatetimeIndex([t + pd.offsets.MonthEnd(w) for t in at])
        cash = pd.Series(cidx.reindex(ends).to_numpy() / cidx.reindex(at).to_numpy() - 1.0, index=at)
        if w == 1:
            out["net_1m"] = benchmark_series(W, R, cash, bps)["net"]
        else:
            out["ret_12m"] = portfolio_returns(W, R, cash, tx_cost=bps / 1e4)[0]
            out["free_12m"] = portfolio_returns(W, R, cash)[0]
    return out


POOL_PARITY_TOLERANCE = 1e-6     # the engine rounds every window return to 6 decimals (portfolio_returns): 0.01 bp


def check_pool_parity(table: pd.DataFrame, pool: dict) -> None:
    """[GATE:BT_SAMPLE_PARITY] 'Pool sin costes' (the table's bench_12m) and 'Pool con costes' are ONE pool: the frictionless pool recomputed beside the costed
    one must equal the table's on every month, to the engine's rounding. Before Case 1 they were two definitions (6.8 bp apart beyond the cost)."""
    free = pool["free_12m"].reindex(table.index)
    bench = table["bench_12m"]
    both = free.notna() & bench.notna()
    _gate("BT_SAMPLE_PARITY", bool((free.notna() == bench.notna()).all()),
          f"the free pool is defined on {int(free.notna().sum())} months, the table's bench_12m on {int(bench.notna().sum())}")
    gap = float((free[both] - bench[both]).abs().max()) if both.any() else 0.0
    _gate("BT_SAMPLE_PARITY", gap <= POOL_PARITY_TOLERANCE, f"the free pool differs from the table's bench_12m by up to {gap * 1e4:.2f} bp")


@dataclass
class Summary:
    rows: list                 # one dict per regime (history order) and a last one with regime 'GLOBAL'
    coverage: dict             # months in the table, evaluated, excluded at the tail, realised-objective months
    n_eff: dict                # GLOBAL only: effective sample size of the overlapping 12-month series


def _stats(sub: pd.DataFrame) -> dict:
    out = {"n": len(sub), "n_nonoverlap": non_overlapping_count(sub.index)}
    if not len(sub):
        return {**out, "n_realised": 0}
    excess = sub["ret_12m"] - sub["pool_costed_12m"]
    out.update(ret=sub["ret_12m"].mean(), pool_free=sub["bench_12m"].mean(), pool_costed=sub["pool_costed_12m"].mean(), excess_pool=excess.mean(),
               hit_pool=float((excess > 0).mean()), coverage=sub["cov_12m"].mean())
    known = sub["ret_12m"] - sub["target_12m"]
    out.update(known_target=sub["target_12m"].mean(), known_excess=known.mean(), known_hit=float((known > 0).mean()))
    r = sub.dropna(subset=["realised_12m"])
    out["n_realised"] = len(r)
    if len(r):
        real = r["ret_12m"] - r["realised_12m"]
        out.update(real_target=r["realised_12m"].mean(), real_excess=real.mean(), real_hit=float((real > 0).mean()))
    return out


def build_summary(table: pd.DataFrame, pool_costed_12m: pd.Series, realised_12m: pd.Series, data_end: pd.Timestamp, realised_end: pd.Timestamp) -> Summary:
    """Per-regime and GLOBAL figures of the point-in-time table. `data_end` = last month-end the NAV covers (windows ending after it are not evaluable);
    `realised_end` = last month with every input of the realised objective."""
    missing = [c for c in REQUIRED_COLUMNS if c not in table.columns]
    _gate("BT_PIT_ENGINE", not missing, f"not a point-in-time backtest table: missing {missing}")
    _gate("BT_REGIME_COVERAGE", len(table) > 0 and table.index.is_unique, "empty table or repeated dates")

    t = table.assign(pool_costed_12m=pool_costed_12m.reindex(table.index), realised_12m=realised_12m.reindex(table.index))
    ends = pd.DatetimeIndex([d + pd.offsets.MonthEnd(HORIZON_MONTHS) for d in t.index])
    evaluable = np.asarray(ends <= pd.Timestamp(data_end))
    base = t[evaluable]
    _gate("BT_REGIME_COVERAGE", len(base) > 0, f"no window ends on or before the data end {pd.Timestamp(data_end).date()}")
    bad = base[base["ret_12m"].isna() | base["regime"].isna() | ~(base["n_funds"] > 0)]
    _gate("BT_REGIME_COVERAGE", bad.empty,
          f"{len(bad)} month(s) with a complete window have no result or no portfolio: " + ", ".join(f"{d.date()}({r})" for d, r in zip(bad.index[:6], bad["regime"][:6])))
    _gate("BT_REGIME_COVERAGE", bool(t[~evaluable]["ret_12m"].isna().all()), "a window running past the data end has a return")
    ends_1m = pd.DatetimeIndex([d + pd.offsets.MonthEnd(1) for d in t.index])
    chain = t[np.asarray(ends_1m <= pd.Timestamp(data_end))]
    holes = chain[["ret_1m", "net_turnover_1m", "bench_1m"]].isna().any(axis=1)
    _gate("BT_REGIME_COVERAGE", not holes.any(), f"{int(holes.sum())} month(s) missing from the chained 1-month series")

    for col in ("bench_12m", "pool_costed_12m", "cov_12m"):
        _gate("BT_SAMPLE_PARITY", int(base[col].notna().sum()) == len(base), f"{col} covers {int(base[col].notna().sum())} of {len(base)} evaluated months")

    needs_realised = base[np.asarray(pd.DatetimeIndex([d + pd.offsets.MonthEnd(HORIZON_MONTHS) for d in base.index]) <= pd.Timestamp(realised_end))]
    _gate("BT_TARGET", int(base["target_12m"].notna().sum()) == len(base), "the objective known at t is missing on evaluated months")
    _gate("BT_TARGET", len(needs_realised) > 0 and bool(needs_realised["realised_12m"].notna().all()), "the realised objective is missing on months its inputs cover")
    for col, frame in (("target_12m", base), ("realised_12m", needs_realised)):
        _gate("BT_TARGET", len(frame) <= HORIZON_MONTHS or frame[col].round(8).nunique() > 1, f"{col} is one value for {len(frame)} months: a snapshot, not a history")

    regimes = list(dict.fromkeys(t["regime"].dropna()))
    rows = [{"regime": r, **_stats(base[base["regime"] == r])} for r in regimes]
    total = {"regime": "GLOBAL", **_stats(base)}
    for key in ("n", "n_realised"):
        _gate("BT_SAMPLE_PARITY", sum(x[key] for x in rows) == total[key], f"per-regime {key} add up to {sum(x[key] for x in rows)}, GLOBAL is {total[key]}")

    n_eff = {name: effective_sample_size(series.dropna(), overlap=HORIZON_MONTHS) for name, series in (
        ("ret", base["ret_12m"]), ("excess_pool", base["ret_12m"] - base["pool_costed_12m"]), ("excess_real", base["ret_12m"] - base["realised_12m"]))}
    coverage = {"months": len(t), "evaluated": len(base), "excluded_tail": int((~evaluable).sum()), "realised_months": total["n_realised"],
                "first": base.index.min(), "last_start": base.index.max(), "data_end": pd.Timestamp(data_end), "realised_end": pd.Timestamp(realised_end),
                "months_no_window_data": int((base["cov_12m"] < 1.0 - 1e-9).sum())}
    return Summary(rows + [total], coverage, n_eff)


def chain_statistics(table: pd.DataFrame, pool_net_1m: pd.Series, dd_cap: float) -> dict:
    """The non-overlapping chained 1-month series: portfolio (net of its turnover) against the costed pool, with a paired bootstrap interval on the Sharpe
    difference and the probability that a 36-month path breaches the drawdown cap (`dd_cap` positive, e.g. 0.15)."""
    port = table["net_turnover_1m"].dropna()
    pool = pool_net_1m.reindex(port.index)
    _gate("BT_SAMPLE_PARITY", bool(pool.notna().all()), f"the costed pool covers {int(pool.notna().sum())} of {len(port)} chained months")
    cash = table["cash_ret_1m"].reindex(port.index)
    stats_port, stats_pool, diff = series_stats(port, cash), series_stats(pool, cash), paired_sharpe_difference(port, pool, cash)
    # Case 1: the verdict line prints diff's Sharpes and the chained table prints series_stats'; one figure, so they must be the same number
    for name, a, b in (("portfolio", stats_port["sharpe"], diff["sharpe_a"]), ("pool", stats_pool["sharpe"], diff["sharpe_b"])):
        _gate("BT_SAMPLE_PARITY", (np.isnan(a) and np.isnan(b)) or abs(a - b) <= 1e-12, f"{name} Sharpe {a} in the table vs {b} in the verdict")
    return {"portfolio": stats_port, "pool": stats_pool,
            "sharpe_diff": diff,
            "dd_cap": dd_cap, "dd_probability": drawdown_probability(port.to_numpy(), horizon=DD_HORIZON_MONTHS, threshold=-dd_cap),
            "n_eff": effective_sample_size((port - cash).to_numpy())}


def verdict(summary: Summary, chain: dict) -> list:
    """The reading in plain words: selection against the costed pool (by the 90 % interval of the Sharpe difference) and the result against both objectives."""
    d = chain["sharpe_diff"]
    if d["ci_low"] > 0:
        pool = "LA SELECCION SUPERA al conjunto de fondos elegibles (con costes)"
    elif d["ci_high"] < 0:
        pool = "LA SELECCION QUEDA POR DEBAJO del conjunto de fondos elegibles (con costes)"
    else:
        pool = "SIN DIFERENCIA DEMOSTRABLE frente al conjunto de fondos elegibles (con costes)"
    g = summary.rows[-1]
    return [
        f"{pool}: Sharpe {d['sharpe_a']:.2f} vs {d['sharpe_b']:.2f}, diferencia {d['diff']:+.2f} (IC 90 %: {d['ci_low']:+.2f} a {d['ci_high']:+.2f}).",
        f"Objetivo IPC+M3 realizado: superado en {g['real_hit']:.0%} de las ventanas de 12 meses, exceso medio {g['real_excess'] * 100:+.1f} pp.",
        f"Objetivo IPC+M3 conocido al inicio: superado en {g['known_hit']:.0%} de las ventanas, exceso medio {g['known_excess'] * 100:+.1f} pp.",
    ]


def survivorship(nav: pd.DataFrame, data_end: pd.Timestamp, max_stale_days: int) -> dict:
    """How many funds of the NAV panel ever STOP reporting. A catalogue that only holds funds alive today shows almost none, and then every past return in
    the backtest, the pool's included, is a survivors' return."""
    last = nav.apply(lambda c: c.last_valid_index())
    limit = pd.Timestamp(data_end) - pd.Timedelta(days=max_stale_days)
    return {"funds": int(last.notna().sum()), "ended": int((last.dropna() < limit).sum())}


def selection_overlap(scores: pd.DataFrame, attrs: pd.DataFrame, regime_hist: pd.DataFrame, fx_exposed, scenario_weights: dict,
                      twins: "dict | None" = None) -> dict:
    """How much of the reported scenario the point-in-time engine would select at its latest date: the check that the backtest speaks about the live model."""
    last = scores["as_of"].max()
    W, _ = build_weights(scores[scores["as_of"] == last], attrs, regime_hist, pd.DatetimeIndex([last]), fx_exposed=fx_exposed, twins=twins)
    pit = W.iloc[0].dropna().to_dict()
    common = set(pit) & set(scenario_weights)
    return {"as_of": pd.Timestamp(last), "pit_funds": len(pit), "scenario_funds": len(scenario_weights), "common": len(common),
            "weight": float(sum(min(float(pit[i]), float(scenario_weights[i])) for i in common))}
