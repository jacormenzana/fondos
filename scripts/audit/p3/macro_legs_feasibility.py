# scripts/audit/p3/macro_legs_feasibility.py
# -*- coding: utf-8 -*-
"""
FND-0479 A2: return-free feasibility gate of the within-nature macro legs (doc/decisiones/PREREG_FND-0479.md section 4). Read-only.

For each scoring month of an existing PIT run, apply ONE family's legs (proyecto3/src/macro_legs.py) to that month's OFF scores and measure how
much of the top-N of each sub-portfolio changes. A family whose mean change over its own months is below the PREREG threshold is dropped before
Phase 1b. No fund return is read. Inputs are cached PIT panels (the macro betas of the iterative_hy variant, vol_ann) and a scores_long.parquet.

    python scripts/audit/p3/macro_legs_feasibility.py                      # newest scores, iterative_hy betas, newest risk panel
    python scripts/audit/p3/macro_legs_feasibility.py --scores <run>/scores_long.parquet --macro-key <40 hex> --risk-key <40 hex>
"""

import argparse
import json
import re
import sys
from pathlib import Path

import pandas as pd

_ROOT = Path(__file__).resolve().parents[3]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from proyecto3.src import macro_legs as ml

PREREG = _ROOT / "doc" / "decisiones" / "PREREG_FND-0479.md"
CACHE = _ROOT / "proyecto3" / "cache" / "pit"
RUNS = _ROOT / "out" / "reports" / "pit_backtest"
OUT = _ROOT / "out" / "audit" / "fnd0479_macro"
SIGNALS = ("beta_spread_hy", "beta_vix", "beta_oil", "beta_rate_eu")
FAMILY_MONTHS = {"crisis": ("Crisis_Financiera",), "inflation": ("Shock_Energetico", "Estanflacion", "Recalentamiento", "Recalentamiento_Tardio")}
TOP_N = 10                                       # portfolio_engine.PortfolioConstraints.max_funds_per_sub


def prereg_threshold(path: Path = PREREG) -> float:
    """The A2 threshold as written in the PREREG (section 4: 'below X %'), as a fraction. Raises when it is not there: no default."""
    text = path.read_text(encoding="utf-8")
    sec = text.split("## 4.", 1)[1].split("## 5.", 1)[0] if "## 4." in text else ""
    m = re.search(r"below\s+(\d+(?:\.\d+)?)\s*%", sec)
    if not m:
        raise SystemExit(f"[A2] no 'below X %' threshold in section 4 of {path}")
    return float(m.group(1)) / 100.0


def asof_rows(panel: pd.DataFrame, dates) -> pd.DataFrame:
    """The last panel row at or before each date (carry-forward of quarterly evaluation dates); NaN before the first."""
    panel = panel.sort_index()
    idx = panel.index.searchsorted(pd.DatetimeIndex(dates), side="right") - 1
    out = panel.iloc[idx.clip(min=0)].copy()
    out.index = pd.DatetimeIndex(dates)
    out.loc[out.index[idx < 0]] = float("nan")
    return out


def top_change(cell: pd.DataFrame, mult: pd.Series, n: int = TOP_N) -> float:
    """1 - |top-n OFF ∩ top-n ON| / n over the eligible funds of one (as_of, sub-portfolio) cell; ties broken by isin."""
    e = cell[cell["eligible"]]
    if e.empty:
        return float("nan")
    k = min(n, len(e))
    off = e.sort_values(["score_final", "isin"], ascending=[False, True]).head(k)["isin"]
    on_score = e["score_final"] * e["isin"].map(mult).fillna(1.0).to_numpy()
    on = e.assign(_s=on_score).sort_values(["_s", "isin"], ascending=[False, True]).head(k)["isin"]
    return 1.0 - len(set(off) & set(on)) / k


def newest(pattern: str, root: Path) -> Path:
    files = sorted(root.glob(pattern), key=lambda p: p.stat().st_mtime)
    if not files:
        raise SystemExit(f"[A2] nothing matches {root / pattern}")
    return files[-1]


def iterative_key(cache: Path) -> str:
    """The macro cache of the iterative_hy variant: the one whose beta_spread_hy panel has the most values (iterative VIF protects spread_hy)."""
    best, n = None, -1
    for f in cache.glob("macro_*__beta_spread_hy.parquet"):
        c = int(pd.read_parquet(f).notna().sum().sum())
        if c > n:
            best, n = f.name.split("__")[0][len("macro_"):], c
    if best is None:
        raise SystemExit("[A2] no cached PIT macro panel")
    return best


def run(scores: pd.DataFrame, betas: dict, vol: pd.DataFrame, threshold: float) -> dict:
    dates = sorted(scores["as_of"].unique())
    b = {k: asof_rows(v, dates) for k, v in betas.items()}
    va = asof_rows(vol, dates)
    rows = []
    for d, day in scores.groupby("as_of", sort=True):
        regime = str(day["regime"].iloc[0])
        fams = [f for f, regs in FAMILY_MONTHS.items() if regime in regs]
        if not fams:
            continue
        funds = day.drop_duplicates("isin").set_index("isin")
        frame = pd.DataFrame({"Fund_Nature": funds["fund_nature"], "fund_family_id": funds["fund_family_id"]}, index=funds.index)
        for s in SIGNALS:
            frame[s] = b[s].loc[d].reindex(frame.index).to_numpy()
        frame["vol_ann"] = va.loc[d].reindex(frame.index).to_numpy()
        for fam in fams:
            mult = ml.macro_leg_multipliers(frame, regime, families=(fam,))
            active = (mult.drop(columns="macro_mult") != 1.0).any(axis=1).mean()
            for sub, cell in day.groupby("subportfolio"):
                rows.append({"as_of": pd.Timestamp(d).date().isoformat(), "regime": regime, "family": fam, "subportfolio": sub,
                             "change": top_change(cell, mult["macro_mult"]), "share_funds_flagged": float(active)})
    cells = pd.DataFrame(rows)
    verdict = {}
    for fam in FAMILY_MONTHS:
        c = cells[cells["family"] == fam] if not cells.empty else cells
        mean = float(c["change"].mean()) if len(c) else float("nan")
        verdict[fam] = {"cells": int(len(c)), "months": int(c["as_of"].nunique()) if len(c) else 0, "mean_top_n_change": mean,
                        "by_regime": c.groupby("regime")["change"].mean().round(4).to_dict() if len(c) else {},
                        "by_subportfolio": c.groupby("subportfolio")["change"].mean().round(4).to_dict() if len(c) else {},
                        "threshold": threshold, "passes": bool(mean == mean and mean >= threshold)}
    return {"cells": cells, "verdict": verdict}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--scores", help="scores_long.parquet of a PIT run (default: the newest)")
    p.add_argument("--macro-key", help="40-hex key of the cached PIT macro panels (default: the iterative_hy one)")
    p.add_argument("--risk-key", help="40-hex key of the cached PIT risk panels (default: the newest)")
    p.add_argument("--cache-dir", default=str(CACHE))
    p.add_argument("--out-dir", default=str(OUT))
    a = p.parse_args(argv)
    cache = Path(a.cache_dir)
    threshold = prereg_threshold()
    scores_path = Path(a.scores) if a.scores else newest("*/scores_long.parquet", RUNS)
    mkey = a.macro_key or iterative_key(cache)
    rkey = a.risk_key or newest("risk_*__vol_ann.parquet", cache).name.split("__")[0][len("risk_"):]
    scores = pd.read_parquet(scores_path, columns=["as_of", "regime", "isin", "fund_nature", "fund_family_id", "subportfolio", "score_final", "eligible"])
    betas = {s: pd.read_parquet(cache / f"macro_{mkey}__{s}.parquet") for s in SIGNALS}
    vol = pd.read_parquet(cache / f"risk_{rkey}__vol_ann.parquet")
    res = run(scores, betas, vol, threshold)
    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    res["cells"].to_csv(out / "a2_feasibility_cells.csv", index=False)
    meta = {"prereg": str(PREREG.relative_to(_ROOT)), "threshold": threshold, "top_n": TOP_N, "scores": str(scores_path), "macro_key": mkey, "risk_key": rkey,
            "approximation": "betas and vol_ann from cached PIT panels and OFF scores of an earlier run (older code than Phase 1b); return-free",
            "verdict": res["verdict"]}
    (out / "a2_feasibility.json").write_text(json.dumps(meta, indent=2, default=str), encoding="utf-8")
    for fam, v in res["verdict"].items():
        print(f"[A2] {fam:9s} months={v['months']:3d} cells={v['cells']:4d} mean top-{TOP_N} change={v['mean_top_n_change']:.4f} "
              f"threshold={threshold:.3f} -> {'PASS' if v['passes'] else 'DROP'}  by regime {v['by_regime']}")
    print(f"[A2] written {out / 'a2_feasibility.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
