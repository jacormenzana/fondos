# scripts/audit/p3/macro_legs_gate.py
# -*- coding: utf-8 -*-
"""
FND-0479: the PIT gate of the within-nature macro legs, exactly as pre-registered (doc/decisiones/PREREG_FND-0479.md section 6). Read-only:
it reads two PIT run folders (an OFF run and an ON run of ONE family) and git, never the database.

    python scripts/audit/p3/macro_legs_gate.py --self-test
    python scripts/audit/p3/macro_legs_gate.py --off <OFF run dir> --on <ON run dir> --family crisis --peer inflation=<ON run dir of inflation>
    python scripts/audit/p3/macro_legs_gate.py --off <OFF run dir> --on <ON combined run dir> --family combined

Verdict per family: PASS (every criterion), FAIL, or INCOMPLETE (never PASS) when the self-test is not green, the runs are not comparable
(different arguments or dates, the ON run without its scores_detail.parquet), parity fails (git diff OFF..ON outside doc/, or a manifest
records uncommitted code), the placebo of a tested family is missing (Holm needs every tested family), or, for crisis / combined, a core nature
has a crisis leg inactive in a Crisis_Financiera month of 2008-2009 (the VIX leg in Mixtos is neutral by rule).
Criteria (PREREG section 6; the implementation choices the PREREG leaves open are fixed in its section 10 before any ON run):
  1 dSharpe >= 0 over the whole period and > 0 in the family's months; the 90 % paired stationary-bootstrap CI (mean block 6, 2000 resamples)
    is not entirely below 0, in both;  2 no month whose 12-month forward max drawdown breaches 15 % ON that did not OFF;
  3 net return at 25 bp per side: d(annual) >= -5 bp over the whole period and >= 0 in the family's months;  4 leave-2008-2009-out dSharpe >= 0;
  5 annualised turnover increase <= +5 pp in aggregate and in each sub-portfolio;
  P (crisis, inflation) the selection-effect gain (top-10 vs pool, 1-month forward returns of the OFF run's NAV) beats the placebo p95: one random
    fund-to-fund mapping within each Fund_Nature fixed across dates, 1,000 permutations, p = (1 + #placebo >= observed) / 1,001, Holm across the
    tested families at alpha 0.05.
Reported, not gating: DSR (trial count from pit_trial_ledger), flag churn per leg, worst 2008-2009 drawdown ON vs OFF, active-cell coverage per
leg and nature, the baseline config hash. Output: out/audit/fnd0479_macro/gate/<family>_<ON stamp>.json. Exit 0 PASS, 1 FAIL, 3 INCOMPLETE.
"""

import argparse
import json
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parents[3]
for _p in (str(_ROOT), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from proyecto3.src.backtest_inference import holm_stepdown, ledger_deflated_sharpe, paired_sharpe_difference
from proyecto3.src.pit_backtest import build_weights, forward_returns, monthly_turnover, net_of_turnover, series_stats
from shared import config as _config

OUT = _ROOT / "out" / "audit" / "fnd0479_macro" / "gate"
FAMILY_MONTHS = {"crisis": ("Crisis_Financiera",), "inflation": ("Shock_Energetico", "Estanflacion"),
                 "combined": ("Crisis_Financiera", "Shock_Energetico", "Estanflacion")}
FAMILY_LEGS = {"crisis": ("crisis",), "inflation": ("inflation",), "combined": ("crisis", "inflation")}
TESTED_FAMILIES = ("crisis", "inflation")          # both passed A2 (log 3527): Holm runs across both
CORE_NATURES = ("Renta Fija Corto Plazo", "Renta Fija Flexible", "Mixtos", "Renta Variable")
LEAVE_OUT = (pd.Timestamp("2008-01-01"), pd.Timestamp("2009-12-31"))
COST_BPS = 25.0
DD_LIMIT, DD_HORIZON = -0.15, 12
NET_FLOOR_WHOLE, NET_FLOOR_FAMILY = -0.0005, 0.0
TURNOVER_CEILING = 0.05
TOP_N, N_PERM, ALPHA = 10, 1000, 0.05
CI, N_BOOT, MEAN_BLOCK, SEED = 0.90, 2000, 6.0, 12345
SUBS = ("Defensiva", "Equilibrada", "Dinamica")
# Arguments that may differ between the OFF and the ON run (where they write, how fast, what they keep); every other one must be equal.
FREE_ARGS = {"macro_legs", "macro_families", "out_dir", "cache_dir", "no_cache", "dry_run", "keep_detail", "macro_workers", "no_scores"}
EXIT_PASS, EXIT_FAIL, EXIT_INCOMPLETE = 0, 1, 3


# ============================================================
# Run folders
# ============================================================

def load_run(run_dir) -> dict:
    """The artifacts of one PIT run the gate reads; missing optional pieces are None."""
    from proyecto3.src.pit_inputs import has_inputs_snapshot, load_inputs_snapshot
    d = Path(run_dir)
    run = {"dir": d, "manifest": json.loads((d / "manifest.json").read_text(encoding="utf-8")),
           "table": pd.read_parquet(d / "pit_backtest_table.parquet"),
           "scores": pd.read_parquet(d / "scores_long.parquet") if (d / "scores_long.parquet").exists() else None,
           "detail": pd.read_parquet(d / "scores_detail.parquet") if (d / "scores_detail.parquet").exists() else None,
           "inputs": None, "hist": None}
    if has_inputs_snapshot(d):
        run["inputs"], run["hist"], _ = load_inputs_snapshot(d)
    return run


def net_series(table: pd.DataFrame, bps: float = COST_BPS) -> pd.Series:
    """The chained monthly series net of the trading it really does, at `bps` per side (pit_backtest.net_of_turnover, the run's own formula)."""
    return net_of_turnover(table["gross_1m"], table["turnover"], bps)


def family_months(table: pd.DataFrame, family: str) -> pd.Index:
    return table.index[table["regime"].isin(FAMILY_MONTHS[family])]


# ============================================================
# Criteria 1-5
# ============================================================

def _psd(a: pd.Series, b: pd.Series, cash, idx=None) -> dict:
    if idx is not None:
        a, b = a.reindex(idx), b.reindex(idx)
    return paired_sharpe_difference(a, b, cash, n_boot=N_BOOT, mean_block=MEAN_BLOCK, ci=CI, seed=SEED)


def forward_dd_breach(net: pd.Series, horizon: int = DD_HORIZON, limit: float = DD_LIMIT) -> pd.Series:
    """Per month t: True when the chained series over the `horizon` months from t falls more than |limit| from its running peak (start = 1);
    NaN when a month of the window has no return."""
    r = net.to_numpy(dtype=float)
    out = np.full(len(r), np.nan)
    for i in range(len(r) - horizon + 1):
        w = r[i:i + horizon]
        if not np.isfinite(w).all():
            continue
        path = np.concatenate([[1.0], np.cumprod(1.0 + w)])
        out[i] = float((path / np.maximum.accumulate(path) - 1.0).min() < limit)
    return pd.Series(out, index=net.index)


def _ann(net: pd.Series, idx=None) -> float:
    s = net if idx is None else net.reindex(idx)
    return series_stats(s)["ann_return"]


def sub_turnover(scores, inputs, hist, at, sub_out=None) -> "tuple[pd.Series, dict]":
    """(aggregate monthly turnover, {sub: annualised turnover}) of the run's selection rebuilt with the run's engine (build_weights)."""
    sub_out = {} if sub_out is None else sub_out
    W, _ = build_weights(scores, inputs.attrs, hist, at, fx_exposed=inputs.fx_exposed, sub_out=sub_out)
    per_sub = {}
    for sub in SUBS:
        Ws = pd.DataFrame.from_dict({t: sub_out.get(t, {}).get(sub, {}) for t in at}, orient="index").reindex(at)
        per_sub[sub] = float(monthly_turnover(Ws).mean() * 12) if Ws.shape[1] else 0.0
    return monthly_turnover(W), per_sub


def criteria(off: dict, on: dict, family: str) -> dict:
    t_off, t_on = off["table"], on["table"]
    n_off, n_on = net_series(t_off), net_series(t_on)
    cash = t_off["cash_ret_1m"] if "cash_ret_1m" in t_off.columns else None
    fam = family_months(t_off, family)
    keep = t_off.index[~((t_off.index >= LEAVE_OUT[0]) & (t_off.index <= LEAVE_OUT[1]))]
    out = {}

    whole, inside = _psd(n_on, n_off, cash), _psd(n_on, n_off, cash, fam)
    ok1 = (whole["diff"] >= 0 and inside["diff"] > 0 and whole["ci_high"] >= 0 and inside["ci_high"] >= 0)
    out["1_sharpe"] = {"pass": bool(ok1), "whole": whole, "family_months": inside, "n_family_months": int(len(fam))}

    b_off, b_on = forward_dd_breach(n_off), forward_dd_breach(n_on)
    extra = b_on.index[(b_on == 1.0) & ~(b_off == 1.0)]
    out["2_drawdown"] = {"pass": bool(len(extra) == 0), "breach_months_off": int((b_off == 1.0).sum()), "breach_months_on": int((b_on == 1.0).sum()),
                         "extra_months_on": [str(t.date()) for t in extra]}

    d_whole = _ann(n_on) - _ann(n_off)
    d_fam = _ann(n_on, fam) - _ann(n_off, fam)
    out["3_net_return"] = {"pass": bool(d_whole >= NET_FLOOR_WHOLE and d_fam >= NET_FLOOR_FAMILY), "d_annual_whole": d_whole,
                           "d_annual_family_months": d_fam, "bps_per_side": COST_BPS}

    lo = _psd(n_on, n_off, cash, keep)
    out["4_leave_2008_2009_out"] = {"pass": bool(lo["diff"] >= 0), **lo}

    agg_off, agg_on = float(t_off["turnover"].mean() * 12), float(t_on["turnover"].mean() * 12)
    sub_d = {}
    rebuild = {}
    for name, run in (("off", off), ("on", on)):
        agg, run["_sub_turnover"] = sub_turnover(run["scores"], run["inputs"], run["hist"], run["table"].index)
        rebuild[name] = float((agg - run["table"]["turnover"]).abs().max(skipna=True) or 0.0)
    for sub in SUBS:
        sub_d[sub] = on["_sub_turnover"][sub] - off["_sub_turnover"][sub]
    ok5 = (agg_on - agg_off) <= TURNOVER_CEILING and all(v <= TURNOVER_CEILING for v in sub_d.values())
    out["5_turnover"] = {"pass": bool(ok5), "annual_off": agg_off, "annual_on": agg_on, "d_annual": agg_on - agg_off,
                         "d_annual_by_sub": sub_d, "ceiling": TURNOVER_CEILING, "rebuild_max_abs_diff": rebuild}
    return out


# ============================================================
# Placebo of the selection effect
# ============================================================

@dataclass
class Panel:
    """The (date, sub-portfolio) cells of the family's months: per cell the eligible funds' nature code, position in their nature's list,
    OFF score and forward return (columns sorted by isin: ties break by isin); per date and nature, each fund's multiplier."""
    natures: dict                                  # nature -> sorted list of isins
    cells: list = field(default_factory=list)      # dicts: date, nat (int), pos (int), s, r
    mult: dict = field(default_factory=dict)       # date -> {nature code: array aligned to that nature's list}


def build_panel(scores: pd.DataFrame, mult: pd.DataFrame, fwd: pd.DataFrame, dates) -> Panel:
    """scores: OFF scores_long (as_of, isin, fund_nature, subportfolio, score_final, eligible); mult: (as_of, isin, macro_mult) of the ON run;
    fwd: forward returns (dates x isin); dates: the family's months. The nature lists span every fund of `scores` (one mapping for all dates)."""
    nat_of = scores.drop_duplicates("isin").set_index("isin")["fund_nature"].astype(str)
    names = sorted(nat_of.unique())
    natures = {n: sorted(nat_of.index[nat_of == n]) for n in names}
    code = {n: k for k, n in enumerate(names)}
    pos = {i: p for n in names for p, i in enumerate(natures[n])}
    panel = Panel(natures=natures)
    m = mult.set_index(["as_of", "isin"])["macro_mult"] if len(mult) else pd.Series(dtype=float)
    dates = set(pd.DatetimeIndex(dates))
    elig = scores[scores["eligible"] & scores["as_of"].isin(dates)]
    for d in sorted(elig["as_of"].unique()):
        d = pd.Timestamp(d)
        md = m.xs(d, level="as_of") if d in m.index.get_level_values(0) else pd.Series(dtype=float)
        panel.mult[d] = [md.reindex(natures[n]).fillna(1.0).to_numpy(dtype=float) for n in names]
    for (d, _sub), cell in elig.groupby(["as_of", "subportfolio"], sort=True):
        d = pd.Timestamp(d)
        if d not in fwd.index:
            continue
        c = cell.drop_duplicates("isin").sort_values("isin")
        r = fwd.loc[d].reindex(c["isin"]).to_numpy(dtype=float)
        s = c["score_final"].to_numpy(dtype=float)
        ok = np.isfinite(r) & np.isfinite(s)
        if ok.sum() <= TOP_N:
            continue
        isins = c["isin"].to_numpy()[ok]
        panel.cells.append({"date": d, "nat": np.array([code[nat_of[i]] for i in isins]), "pos": np.array([pos[i] for i in isins]),
                            "s": s[ok], "r": r[ok]})
    return panel


def _top_mean(S: np.ndarray, r: np.ndarray, n: int) -> np.ndarray:
    """Mean forward return of the top-n columns of each row of S (stable: ties keep the column order, i.e. isin)."""
    order = np.argsort(-S, axis=1, kind="stable")[:, :n]
    return r[order].mean(axis=1)


def selection_gains(panel: Panel, maps: "list | None", top_n: int = TOP_N) -> np.ndarray:
    """Mean over cells of [top-n mean return ranked by score x multiplier] - [ranked by score]: the change of the top-n-vs-pool selection effect
    (the pool mean cancels; pit_crisis_variants.top_vs_pool is the statistic). maps None = the observed multipliers (1 row); otherwise one
    row per mapping: maps[k][nature code] = permuted positions (fund j takes the multiplier of fund maps[k][c][pos_j] of its nature)."""
    rows = 1 if maps is None else len(maps)
    total, n_cells = np.zeros(rows), 0
    for cell in panel.cells:
        mvec = panel.mult[cell["date"]]
        M = np.empty((rows, len(cell["s"])))
        for c in np.unique(cell["nat"]):
            cols = cell["nat"] == c
            if maps is None:
                M[:, cols] = mvec[c][cell["pos"][cols]]
            else:
                P = np.stack([mp[c] for mp in maps])                 # (rows, n_nature)
                M[:, cols] = mvec[c][P[:, cell["pos"][cols]]]
        base = _top_mean(cell["s"][None, :], cell["r"], top_n)[0]
        total += _top_mean(cell["s"][None, :] * M, cell["r"], top_n) - base
        n_cells += 1
    return total / n_cells if n_cells else np.full(rows, np.nan)


def placebo_test(panel: Panel, n_perm: int = N_PERM, seed: int = SEED, top_n: int = TOP_N) -> dict:
    """Observed gain vs n_perm placebo gains (one fund-to-fund mapping within each nature per permutation, fixed across dates)."""
    rng = np.random.default_rng(seed)
    sizes = [len(panel.natures[n]) for n in sorted(panel.natures)]
    observed = float(selection_gains(panel, None, top_n)[0])
    plac = np.empty(n_perm)
    chunk = 100
    for i in range(0, n_perm, chunk):
        maps = [[rng.permutation(sz) for sz in sizes] for _ in range(min(chunk, n_perm - i))]
        plac[i:i + len(maps)] = selection_gains(panel, maps, top_n)
    p = (1.0 + float((plac >= observed).sum())) / (1.0 + n_perm) if np.isfinite(observed) else float("nan")
    return {"observed": observed, "placebo_p95": float(np.quantile(plac, 0.95)), "placebo_mean": float(plac.mean()), "p": p,
            "n_perm": n_perm, "n_cells": len(panel.cells), "top_n": top_n}


def on_multipliers(detail: pd.DataFrame) -> pd.DataFrame:
    """(as_of, isin, macro_mult) from an ON run's scores_detail.parquet: the product of its m_macro_* factors (the scorer records exactly the
    legs that applied and the cap correction, so the product is the multiplier the run applied)."""
    cols = [c for c in detail.columns if c.startswith("m_macro_")]
    d = detail.drop_duplicates(["as_of", "isin"])
    mm = d[cols].fillna(1.0).prod(axis=1) if cols else pd.Series(1.0, index=d.index)
    return pd.DataFrame({"as_of": pd.to_datetime(d["as_of"]), "isin": d["isin"], "macro_mult": mm.to_numpy(dtype=float)})


def run_placebo(off: dict, on: dict, family: str, n_perm: int = N_PERM) -> dict:
    max_stale = int(off["manifest"]["args"].get("max_stale_days", _config.P3_FUND_NAV_MAX_AGE_DAYS))
    at = off["table"].index
    fwd = forward_returns(off["inputs"].nav, at, 1, max_stale)
    panel = build_panel(off["scores"], on_multipliers(on["detail"]), fwd, family_months(off["table"], family))
    return placebo_test(panel, n_perm=n_perm)


# ============================================================
# Self-test (PREREG section 6: a planted effect passes; the false-pass rate under the null <= alpha)
# ============================================================

def synthetic_panel(rng, planted: bool, n_nat: int = 2, per_nat: int = 40, n_dates: int = 18, effect: float = 0.012) -> Panel:
    """One sub-portfolio, persistent flags (each fund keeps its multiplier class across dates, as the real legs largely do); planted: the
    flagged funds' forward returns move with their multiplier; null: returns independent of the flags."""
    names = [f"N{k}" for k in range(n_nat)]
    natures = {n: [f"{n}F{j:03d}" for j in range(per_nat)] for n in names}
    klass = {n: rng.choice([0.80, 1.0, 1.15], size=per_nat, p=[0.2, 0.6, 0.2]) for n in names}
    panel = Panel(natures=natures)
    for t in range(n_dates):
        d = pd.Timestamp("2008-01-31") + pd.offsets.MonthEnd(t)
        panel.mult[d] = [klass[n] for n in names]
        nat = np.repeat(np.arange(n_nat), per_nat)
        pos = np.tile(np.arange(per_nat), n_nat)
        k = np.concatenate([klass[n] for n in names])
        r = rng.normal(0.0, 0.02, n_nat * per_nat) + (effect * (k - 1.0) / 0.15 if planted else 0.0)
        panel.cells.append({"date": d, "nat": nat, "pos": pos, "s": rng.uniform(0.3, 0.7, n_nat * per_nat), "r": r})
    return panel


def self_test(n_null: int = 300, n_planted: int = 20, n_perm: int = 199, seed: int = 20261205) -> dict:
    """The gate's placebo + Holm decision on synthetic families: power with a planted effect (two planted families) and the per-family
    false-pass rate under the null (two null families). Green when the planted power >= 0.8 and the null rate <= alpha."""
    rng = np.random.default_rng(seed)

    def decide(planted: bool) -> list:
        ps = {f: placebo_test(synthetic_panel(rng, planted), n_perm=n_perm, seed=int(rng.integers(1 << 31)))["p"] for f in TESTED_FAMILIES}
        h = holm_stepdown(ps, ALPHA)
        return [h[f]["reject"] for f in TESTED_FAMILIES]

    null = np.array([decide(False) for _ in range(n_null)])
    planted = np.array([decide(True) for _ in range(n_planted)])
    rate, fwer, power = float(null.mean()), float(null.any(axis=1).mean()), float(planted.mean())
    return {"green": bool(power >= 0.8 and rate <= ALPHA), "planted_power": power, "null_false_pass_rate_per_family": rate,
            "null_familywise_rate": fwer, "alpha": ALPHA, "n_null": n_null, "n_planted": n_planted, "n_perm": n_perm, "seed": seed}


# ============================================================
# Comparability, parity, coverage, reported metrics
# ============================================================

def _sha(manifest: dict) -> "str | None":
    return manifest.get("git_sha_full") or (str(manifest.get("git_commit", "")).split(" ")[0] or None)


def parity(off: dict, on: dict, git=None) -> list:
    """INCOMPLETE reasons of PREREG section 6 parity: code changed between the runs outside doc/, or a run recorded uncommitted code."""
    git = git or (lambda *a: subprocess.run(["git", *a], cwd=_ROOT, capture_output=True, text=True, timeout=60, check=True).stdout)
    reasons = []
    for name, run in (("OFF", off), ("ON", on)):
        ct = run["manifest"].get("clean_tree")
        if not ct or ct.get("clean") is not True:
            reasons.append(f"{name} run: the manifest does not record a clean code tree ({(ct or {}).get('dirty', 'no clean_tree record')})")
    a, b = _sha(off["manifest"]), _sha(on["manifest"])
    if not a or not b:
        reasons.append("a manifest has no git sha")
    elif a != b:
        try:
            changed = [p for p in git("diff", "--name-only", a, b).splitlines() if p.strip()]
        except Exception as exc:
            return reasons + [f"git diff {a}..{b} failed: {exc}"]
        outside = [p for p in changed if not p.startswith("doc/")]
        if outside:
            reasons.append(f"git diff {a[:10]}..{b[:10]} touches code outside doc/: {outside[:10]}")
    return reasons


def comparability(off: dict, on: dict, family: str) -> list:
    reasons = []
    ma, mb = off["manifest"], on["manifest"]
    diff = sorted(k for k in set(ma.get("args", {})) | set(mb.get("args", {})) if k not in FREE_ARGS and ma["args"].get(k) != mb["args"].get(k))
    if diff:
        reasons.append(f"the runs differ in arguments {diff}")
    for name, m in (("OFF", ma), ("ON", mb)):
        if m.get("args", {}).get("macro_variant") != "iterative_hy":
            reasons.append(f"{name} run: macro_variant is not iterative_hy (PREREG section 3)")
        if float(m.get("args", {}).get("hysteresis_band", 0.0) or 0.0) != 0.0:
            reasons.append(f"{name} run: hysteresis_band is not 0 (the gate rebuilds the selection without incumbents)")
    legs_off, legs_on = ma.get("macro_legs") or {}, mb.get("macro_legs") or {}
    if legs_off.get("enabled") is not False:
        reasons.append("OFF run: the manifest does not record the macro legs OFF")
    if legs_on.get("enabled") is not True or sorted(legs_on.get("families") or []) != sorted(FAMILY_LEGS[family]):
        reasons.append(f"ON run: the manifest does not record the macro legs ON for {list(FAMILY_LEGS[family])}")
    if not off["table"].index.equals(on["table"].index):
        reasons.append("the runs do not evaluate the same months")
    for name, run in (("OFF", off), ("ON", on)):
        if run["scores"] is None or run["inputs"] is None:
            reasons.append(f"{name} run: scores_long.parquet or the inputs snapshot is missing")
    if on["detail"] is None:
        reasons.append("ON run: scores_detail.parquet is missing (run it with --keep-detail)")
    return reasons


def _flags(on: dict) -> pd.DataFrame:
    """Long frame (as_of, isin, fund_nature, leg) of every applied leg of the ON run."""
    d = on["detail"].drop_duplicates(["as_of", "isin"])
    legs = [c for c in d.columns if c.startswith("m_macro_") and c != "m_macro_cap"]
    nat = on["scores"].drop_duplicates(["as_of", "isin"]).set_index(["as_of", "isin"])["fund_nature"]
    rows = []
    for c in legs:
        hit = d[d[c].notna()]
        rows.append(pd.DataFrame({"as_of": pd.to_datetime(hit["as_of"]), "isin": hit["isin"], "leg": c[len("m_macro_"):]}))
    f = pd.concat(rows, ignore_index=True) if rows else pd.DataFrame(columns=["as_of", "isin", "leg"])
    f["fund_nature"] = nat.reindex(pd.MultiIndex.from_arrays([f["as_of"], f["isin"]])).to_numpy() if len(f) else []
    return f


def crisis_coverage(on: dict) -> list:
    """INCOMPLETE reasons: a core nature with a crisis leg that applied to no fund in a Crisis_Financiera month of 2008-2009."""
    t = on["table"]
    months = t.index[(t["regime"] == "Crisis_Financiera") & (t.index >= LEAVE_OUT[0]) & (t.index <= LEAVE_OUT[1])]
    if not len(months):
        return ["no Crisis_Financiera month in 2008-2009: the crisis family cannot be judged"]
    f = _flags(on)
    reasons = []
    for leg, spec in _config.MACRO_LEGS.items():
        if spec["family"] != "crisis":
            continue
        for nature in CORE_NATURES:
            if nature in spec.get("neutral_natures", ()):
                continue
            hit = set(f.loc[(f["leg"] == leg) & (f["fund_nature"] == nature), "as_of"])
            miss = [str(m.date()) for m in months if m not in hit]
            if miss:
                reasons.append(f"{leg} inactive in {nature} in {len(miss)} Crisis_Financiera month(s) of 2008-2009 ({miss[:3]}...)")
    return reasons


def reported(off: dict, on: dict, family: str, dsr: bool = True) -> dict:
    fam = family_months(on["table"], family)
    f = _flags(on)
    f = f[f["as_of"].isin(fam)]
    churn, coverage = {}, {}
    present = on["scores"].drop_duplicates(["as_of", "isin"])
    present = present[present["as_of"].isin(fam)]
    for leg in sorted(f["leg"].unique()):
        g = f[f["leg"] == leg]
        sets = {d: set(x["isin"]) for d, x in g.groupby("as_of")}
        alive = {d: set(x["isin"]) for d, x in present.groupby("as_of")}
        js = []
        for a, b in zip(list(fam[:-1]), list(fam[1:])):
            both = alive.get(a, set()) & alive.get(b, set())
            fa, fb = sets.get(a, set()) & both, sets.get(b, set()) & both
            if fa | fb:
                js.append(len(fa ^ fb) / len(fa | fb))
        churn[leg] = float(np.mean(js)) if js else float("nan")
        coverage[leg] = {n: float(g[g["fund_nature"] == n]["as_of"].nunique() / max(len(fam), 1)) for n in sorted(present["fund_nature"].unique())}

    def worst(run):
        s = net_series(run["table"])
        s = s[(s.index >= LEAVE_OUT[0]) & (s.index <= LEAVE_OUT[1])].dropna()
        c = (1.0 + s).cumprod()
        return float((c / c.cummax() - 1.0).min()) if len(c) else float("nan")

    out = {"flag_churn_by_leg": churn, "active_month_share_by_leg_and_nature": coverage,
           "worst_2008_2009_drawdown": {"off": worst(off), "on": worst(on)},
           "baseline": {k: off["manifest"].get(k) for k in ("git_sha_full", "git_commit", "code_hash", "scorer_config_hash", "cache_code_version")}}
    if not dsr:
        return out
    try:
        import pit_trial_ledger as L
        rows, info = L.scan(_ROOT, list(L.DEFAULT_ROOTS), _ROOT / L.DEFAULT_LOG_DIR)
        summ = L.summarise(rows, info)
        n_on = net_series(on["table"])
        ex = (n_on - on["table"]["cash_ret_1m"].reindex(n_on.index).fillna(0.0)).dropna()
        out["dsr"] = {"value": ledger_deflated_sharpe(ex.to_numpy(), int(summ["N_scan_upper"]), float(summ["var_annualised_sharpe_across_trials"] or 0.0)),
                      "n_trials": int(summ["N_scan_upper"]), "var_annual_sharpes": summ["var_annualised_sharpe_across_trials"]}
    except Exception as exc:                                   # reported only: never a reason to stop the gate
        out["dsr"] = {"error": str(exc)}
    return out


# ============================================================
# Verdict
# ============================================================

def judge(off: dict, on: dict, family: str, peers: "dict | None" = None, self_check: "dict | None" = None, git=None,
          n_perm: int = N_PERM, dsr: bool = True) -> dict:
    peers = peers or {}
    st = self_check if self_check is not None else self_test()
    incomplete = [] if st["green"] else [f"the gate self-test is not green: {st}"]
    incomplete += comparability(off, on, family)
    incomplete += parity(off, on, git)
    if family in ("crisis", "combined") and on["detail"] is not None and on["scores"] is not None:
        incomplete += crisis_coverage(on)
    result = {"family": family, "off": str(off["dir"]), "on": str(on["dir"]), "self_test": st, "incomplete": incomplete}
    if any(r.startswith("ON run: scores_detail") or "is missing" in r or "same months" in r for r in incomplete):
        result["verdict"] = "INCOMPLETE"
        return result
    crit = criteria(off, on, family)
    bad = {k: v for k, v in crit["5_turnover"]["rebuild_max_abs_diff"].items() if not v <= 1e-9}
    if bad:
        incomplete.append(f"the gate does not reproduce the run's own monthly turnover (max abs diff {bad}): the per-sub-portfolio figures are not the run's")
    if family != "combined":
        pl = {family: run_placebo(off, on, family, n_perm)}
        for f, run in peers.items():
            pl[f] = run_placebo(off, run, f, n_perm)
        missing = [f for f in TESTED_FAMILIES if f not in pl]
        if missing:
            incomplete.append(f"Holm needs the placebo of every tested family: missing {missing} (--peer FAMILY=DIR)")
        h = holm_stepdown({f: v["p"] for f, v in pl.items()}, ALPHA)
        crit["P_placebo"] = {"pass": bool(h[family]["reject"]), "holm": h, "by_family": pl}
    result["criteria"] = crit
    result["reported"] = reported(off, on, family, dsr=dsr)
    all_pass = all(v["pass"] for v in crit.values())
    result["verdict"] = "INCOMPLETE" if incomplete else ("PASS" if all_pass else "FAIL")
    return result


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--off", help="the OFF run folder (--macro-legs off)")
    p.add_argument("--on", help="the ON run folder of the judged family (--macro-legs on --keep-detail)")
    p.add_argument("--family", choices=tuple(FAMILY_MONTHS), help="default: the ON run's families (both = combined)")
    p.add_argument("--peer", action="append", default=[], metavar="FAMILY=DIR", help="ON run of another tested family (Holm)")
    p.add_argument("--n-perm", type=int, default=N_PERM)
    p.add_argument("--self-test", action="store_true", help="run only the self-test and exit (0 green, 3 not green)")
    p.add_argument("--out-dir", default=str(OUT))
    a = p.parse_args(argv)
    st = self_test()
    print(f"[GATE] self-test: {'GREEN' if st['green'] else 'NOT GREEN'} planted power {st['planted_power']:.2f}, null false-pass rate per family "
          f"{st['null_false_pass_rate_per_family']:.3f} (alpha {ALPHA}), family-wise {st['null_familywise_rate']:.3f}")
    if a.self_test:
        return EXIT_PASS if st["green"] else EXIT_INCOMPLETE
    if not a.off or not a.on:
        p.error("--off and --on are required (or --self-test)")
    off, on = load_run(a.off), load_run(a.on)
    fams = (on["manifest"].get("macro_legs") or {}).get("families") or []
    family = a.family or ("combined" if sorted(fams) == ["crisis", "inflation"] else (fams[0] if fams else None))
    if family is None:
        p.error("--family is required: the ON manifest records no macro-leg family")
    peers = {}
    for spec in a.peer:
        f, _, d = spec.partition("=")
        if f not in TESTED_FAMILIES or not d:
            p.error(f"--peer {spec!r}: expected crisis=DIR or inflation=DIR")
        peers[f] = load_run(d)
    res = judge(off, on, family, peers, st, n_perm=a.n_perm)
    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{family}_{Path(a.on).name}.json"
    path.write_text(json.dumps(res, indent=2, default=str), encoding="utf-8")
    for k, v in (res.get("criteria") or {}).items():
        print(f"[GATE] {family} {k:22s} {'PASS' if v['pass'] else 'FAIL'}")
    for r in res["incomplete"]:
        print(f"[GATE] INCOMPLETE: {r}")
    print(f"[GATE] {family}: {res['verdict']}  ({path})")
    return {"PASS": EXIT_PASS, "FAIL": EXIT_FAIL}.get(res["verdict"], EXIT_INCOMPLETE)


if __name__ == "__main__":
    sys.exit(main())
