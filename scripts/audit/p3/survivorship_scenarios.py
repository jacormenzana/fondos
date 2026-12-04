# -*- coding: utf-8 -*-
"""Plan B4 / FND-0436: how far survivorship bias could move the backtest verdict, for the PORTFOLIO and for the costed ELIGIBLE POOL it is judged against.

    python scripts/audit/p3/survivorship_scenarios.py --backtest-csv <..._backtest.csv> [--out-dir DIR]

READ-ONLY (a read-only session; the backtest CSV is the one the monthly report writes next to its workbook). The NAV panel holds almost no fund that
died (FND-0436), so every PIT return is conditional on survival. Deaths are not in the data, so this script does not measure the bias: it bounds it.

1. Scenarios (assumptions, as in FND-0436 log 3234): an annual mortality m times a terminal loss L, charged as m*L/12 a month on BOTH series, spread
   evenly or three times as frequent inside 2007-09..2008-09; worst drawdown and Sharpe of each series under each.
2. Break-evens: the evenly spread annual loss that takes each series' worst drawdown to the cap (-15 %), and the EXTRA annual loss on one series only
   that erases the Sharpe gap between them (a portfolio that holds more of the funds that later die is overstated more than the pool, and vice versa).
3. What the panel does show (a lower bound, not a measurement of the dead): funds whose NAV stops before the newest months, per year of the last NAV,
   against the funds alive at that year's start; and their return over the 12 months before the last NAV against the panel median of the same months.
Sharpe and drawdown come from pit_backtest.series_stats (the report's own definitions).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parents[3]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from proyecto3.src.pit_backtest import series_stats                                       # noqa: E402

DD_CAP = -0.15
SCENARIOS = (("conservative 1.5% x -5%", 0.015, 0.05), ("moderate 3% x -12%", 0.03, 0.12), ("severe 5% x -20%", 0.05, 0.20))
CRISIS = ("2007-09-30", "2008-09-30")
CRISIS_MULT = 3.0
STOPPED_BEFORE_MONTHS = 3          # a fund whose last NAV is more than this many months before the panel's newest month has stopped reporting


# ----------------------------------------------------------------------------------------------------------------
# Pure parts (tested in proyecto3/tests/test_survivorship_scenarios_b4.py)
# ----------------------------------------------------------------------------------------------------------------

def max_drawdown(r: pd.Series) -> float:
    """Worst fall from the running peak, the starting wealth 1.0 included (a loss in the first month counts)."""
    c = np.concatenate([[1.0], (1 + r.dropna()).cumprod().to_numpy()])
    return float((c / np.maximum.accumulate(c) - 1).min())


def charge(r: pd.Series, annual_loss: float, crisis_mult: float = 1.0) -> pd.Series:
    """r minus annual_loss/12 a month; inside CRISIS the charge is crisis_mult times larger."""
    out = r - annual_loss / 12.0
    if crisis_mult != 1.0:
        w = (r.index >= pd.Timestamp(CRISIS[0])) & (r.index <= pd.Timestamp(CRISIS[1]))
        out[w] -= (crisis_mult - 1.0) * annual_loss / 12.0
    return out


def bisect(f, lo: float, hi: float, iters: int = 50) -> float | None:
    """Root of a monotone f on [lo, hi]; None when f does not change sign."""
    flo, fhi = f(lo), f(hi)
    if np.sign(flo) == np.sign(fhi):
        return None
    for _ in range(iters):
        mid = (lo + hi) / 2
        if np.sign(f(mid)) == np.sign(flo):
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def dd_break_even(r: pd.Series, cap: float = DD_CAP) -> float | None:
    """Evenly spread annual loss that takes the worst drawdown to cap (0 when it is already beyond)."""
    if max_drawdown(r) <= cap:
        return 0.0
    return bisect(lambda x: max_drawdown(charge(r, x)) - cap, 0.0, 0.20)


def sharpe(r: pd.Series, cash: pd.Series) -> float:
    return float(series_stats(r, cash)["sharpe"])


def sharpe_gap_break_even(port: pd.Series, pool: pd.Series, cash: pd.Series) -> dict:
    """The extra annual loss on the series with the higher Sharpe that brings it down to the other's."""
    sp, sb = sharpe(port, cash), sharpe(pool, cash)
    lead, lag, name = (port, sb, "portfolio") if sp >= sb else (pool, sp, "pool")
    x = bisect(lambda a: sharpe(charge(lead, a), cash) - lag, 0.0, 0.10)
    return {"leader": name, "sharpe_portfolio": round(sp, 4), "sharpe_pool": round(sb, 4), "extra_annual_loss_to_erase": None if x is None else round(x, 5)}


def scenario_table(port: pd.Series, pool: pd.Series, cash: pd.Series) -> list[dict]:
    rows = [{"scenario": "as reported", "annual_loss": 0.0, "dd_portfolio": max_drawdown(port), "dd_pool": max_drawdown(pool),
             "sharpe_portfolio": sharpe(port, cash), "sharpe_pool": sharpe(pool, cash)}]
    for name, m, loss in SCENARIOS:
        for how, mult in (("even", 1.0), ("crisis x3", CRISIS_MULT)):
            p, b = charge(port, m * loss, mult), charge(pool, m * loss, mult)
            rows.append({"scenario": f"{name} {how}", "annual_loss": m * loss, "dd_portfolio": max_drawdown(p), "dd_pool": max_drawdown(b),
                         "sharpe_portfolio": sharpe(p, cash), "sharpe_pool": sharpe(b, cash)})
    return [{k: (round(v, 4) if isinstance(v, float) else v) for k, v in r.items()} for r in rows]


def attrition(last_nav: pd.DataFrame, panel_end: pd.Timestamp) -> pd.DataFrame:
    """last_nav[isin, first, last] -> per year: funds alive at the start, funds whose NAV stops in that year (before panel_end - STOPPED_BEFORE_MONTHS),
    and the rate. A lower bound: the source drops a dead fund's history, so most deaths never enter the panel."""
    cutoff = panel_end - pd.DateOffset(months=STOPPED_BEFORE_MONTHS)
    stopped = last_nav[last_nav["last"] < cutoff]
    years = range(int(last_nav["first"].dt.year.min()), int(panel_end.year) + 1)
    rows = []
    for y in years:
        start = pd.Timestamp(y, 1, 1)
        alive = int(((last_nav["first"] < start) & (last_nav["last"] >= start)).sum())
        died = int((stopped["last"].dt.year == y).sum())
        if alive or died:
            rows.append({"year": y, "alive_at_start": alive, "stopped": died, "rate": round(died / alive, 5) if alive else None})
    return pd.DataFrame(rows)


# ----------------------------------------------------------------------------------------------------------------
# DB part (read-only)
# ----------------------------------------------------------------------------------------------------------------

_SQL_SPAN = "SELECT isin, MIN(date), MAX(date) FROM fund_nav_monthly WHERE nav > 0 GROUP BY isin"
_SQL_NAV = "SELECT isin, date, nav FROM fund_nav_monthly WHERE nav > 0 AND date >= %s"


def terminal_returns(conn, spans: pd.DataFrame, panel_end: pd.Timestamp) -> dict:
    """The stopped funds' return over the 12 months before their last NAV, raw and against the panel median of the same months (class currency,
    no EUR view: a level comparison of a lower bound, not a metric)."""
    cutoff = panel_end - pd.DateOffset(months=STOPPED_BEFORE_MONTHS)
    stopped = spans[spans["last"] < cutoff]
    if stopped.empty:
        return {"funds": 0}
    since = (stopped["last"].min() - pd.DateOffset(months=13)).date()
    nav = pd.DataFrame(conn.execute(_SQL_NAV, (since,)).fetchall(), columns=["isin", "date", "nav"])
    nav["date"] = pd.to_datetime(nav["date"])
    nav["nav"] = nav["nav"].astype(float)
    nav["ym"] = nav["date"].dt.year * 12 + nav["date"].dt.month
    wide = nav.sort_values("date").groupby(["isin", "ym"])["nav"].last().unstack()
    out = []
    for r in stopped.itertuples():
        e = r.last.year * 12 + r.last.month
        if r.isin not in wide.index or e - 12 not in wide.columns or e not in wide.columns:
            continue
        a, b = wide.at[r.isin, e - 12], wide.at[r.isin, e]
        if not (np.isfinite(a) and np.isfinite(b)):
            continue
        panel = (wide[e] / wide[e - 12] - 1).dropna()
        out.append({"isin": r.isin, "last": str(r.last.date()), "ret_12m": float(b / a - 1), "panel_median_12m": float(panel.median())})
    df = pd.DataFrame(out)
    if df.empty:
        return {"funds": int(len(stopped)), "with_12m": 0}
    ex = df["ret_12m"] - df["panel_median_12m"]
    return {"funds": int(len(stopped)), "with_12m": int(len(df)), "median_ret_12m": round(float(df["ret_12m"].median()), 4),
            "median_excess_vs_panel": round(float(ex.median()), 4), "p10_excess": round(float(ex.quantile(0.10)), 4),
            "share_below_panel": round(float((ex < 0).mean()), 3), "worst": df.assign(ex=ex).nsmallest(5, "ex").round(4).to_dict("records")}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--backtest-csv", required=True)
    ap.add_argument("--out-dir", default=str(_ROOT / "out" / "audit" / "b4_survivorship"))
    args = ap.parse_args(argv)

    t = pd.read_csv(args.backtest_csv, parse_dates=["date"]).set_index("date")
    port = t["net_turnover_1m"].dropna()
    pool = t["pool_net_1m"].reindex(port.index)
    cash = t["cash_ret_1m"].reindex(port.index)
    res = {"backtest_csv": str(args.backtest_csv), "months": int(len(port)), "first": str(port.index.min().date()), "last": str(port.index.max().date()),
           "scenarios": scenario_table(port, pool, cash),
           "dd_break_even": {"portfolio": dd_break_even(port), "pool": dd_break_even(pool)},
           "sharpe_gap": sharpe_gap_break_even(port, pool, cash)}

    from shared.db import get_connection
    conn = get_connection()
    conn.execute("SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY")
    conn.commit()
    try:
        spans = pd.DataFrame(conn.execute(_SQL_SPAN).fetchall(), columns=["isin", "first", "last"])
        spans["first"], spans["last"] = pd.to_datetime(spans["first"]), pd.to_datetime(spans["last"])
        panel_end = spans["last"].max()
        att = attrition(spans, panel_end)
        res["panel_end"] = str(panel_end.date())
        res["attrition"] = att.to_dict("records")
        res["terminal"] = terminal_returns(conn, spans, panel_end)
    finally:
        conn.close()

    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "survivorship_scenarios.json").write_text(json.dumps(res, indent=1, default=str), encoding="utf-8")
    L = ["# Survivorship scenarios: portfolio vs costed eligible pool (read-only)", "", f"Input: `{args.backtest_csv}` ({res['months']} months, {res['first']}..{res['last']})", "",
         "| scenario | annual loss | DD portfolio | DD pool | Sharpe portfolio | Sharpe pool |", "|---|---|---|---|---|---|"]
    L += [f"| {r['scenario']} | {r['annual_loss']:.2%} | {r['dd_portfolio']:.2%} | {r['dd_pool']:.2%} | {r['sharpe_portfolio']:.3f} | {r['sharpe_pool']:.3f} |"
          for r in res["scenarios"]]
    L += ["", f"Drawdown break-even (even annual loss to reach {DD_CAP:.0%}): {res['dd_break_even']}", f"Sharpe gap: {res['sharpe_gap']}", "",
          f"Attrition seen in the panel (lower bound; every other year from {int(att['year'].min())} shows none):", "", "```",
          att[att["stopped"] > 0].to_string(index=False), "```", "", f"Stopped funds, last 12 months: {json.dumps(res['terminal'], default=str)}"]
    (out / "survivorship_scenarios.md").write_text("\n".join(L), encoding="utf-8")
    print("\n".join(L))
    return 0


if __name__ == "__main__":
    sys.exit(main())
