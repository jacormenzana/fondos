# scripts/audit/p3/macro_legs_feasibility.py
# -*- coding: utf-8 -*-
"""
FND-0479 A2: return-free feasibility gate of the within-nature macro legs (doc/decisiones/PREREG_FND-0479.md section 4). Read-only.

For each scoring month of an existing PIT run, apply ONE family's legs (proyecto3/src/macro_legs.py) to that month's OFF scores and measure how
much of the top-N of each sub-portfolio changes. A family whose mean change over its own months is below the PREREG threshold is dropped before
Phase 1b. No fund return is read. Inputs are cached PIT panels (the macro betas of the iterative_hy variant, vol_ann) and a scores_long.parquet.

    python scripts/audit/p3/macro_legs_feasibility.py                      # newest scores, iterative_hy betas, newest risk panel
    python scripts/audit/p3/macro_legs_feasibility.py --scores <run>/scores_long.parquet --macro-key <40 hex> --risk-key <40 hex>
    python scripts/audit/p3/macro_legs_feasibility.py --rule2 --scores <OFF run>/scores_long.parquet     # PREREG section 5 step 3

--rule2 (PREREG section 5 step 3, after the OFF full run and before the tag; return-free too): in every Crisis_Financiera month of 2008-01..2009-06,
the number of fund families with each crisis leg's signal per core nature, against MACRO_LEGS_MIN_FAMILIES. A family counts when the class the run
kept for it has the signal (a lower bound: a sibling class with the signal is not seen). Exit 0 when every count reaches the minimum, 1 otherwise
(then the owner rules whether min_n is lowered, section 5 step 3).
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
RULE2_WINDOW = (pd.Timestamp("2008-01-01"), pd.Timestamp("2009-06-30"))           # PREREG section 5 step 3
CORE_NATURES = ("Renta Fija Corto Plazo", "Renta Fija Flexible", "Mixtos", "Renta Variable")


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


def rule2(scores: pd.DataFrame, betas: dict, vol: pd.DataFrame, min_families: "int | None" = None) -> dict:
    """Families with each crisis leg's signal per core nature in the Crisis_Financiera months of RULE2_WINDOW (a leg neutral in a nature by rule
    is skipped). HY legs: beta_spread_hy; VIX leg: beta_vix and vol_ann both finite. {'table': DataFrame, 'passes': bool, 'short': [...]}."""
    from shared import config as cfg
    min_families = int(cfg.MACRO_LEGS_MIN_FAMILIES if min_families is None else min_families)
    s = scores[(scores["regime"] == "Crisis_Financiera") & (scores["as_of"] >= RULE2_WINDOW[0]) & (scores["as_of"] <= RULE2_WINDOW[1])]
    dates = sorted(s["as_of"].unique())
    b = {k: asof_rows(v, dates) for k, v in betas.items()} if dates else {}
    va = asof_rows(vol, dates) if dates else None
    rows = []
    for d, day in s.groupby("as_of", sort=True):
        funds = day.drop_duplicates("isin").set_index("isin")
        frame = pd.DataFrame({"Fund_Nature": funds["fund_nature"], "fund_family_id": funds["fund_family_id"]}, index=funds.index)
        has = {"beta_spread_hy": b["beta_spread_hy"].loc[d].reindex(frame.index).notna().to_numpy(),
               "beta_vix_resid": (b["beta_vix"].loc[d].reindex(frame.index).notna() & va.loc[d].reindex(frame.index).notna()).to_numpy()}
        fam = ml._family_key(frame)
        for leg, spec in ml.legs_config().items():
            if spec["family"] != "crisis":
                continue
            for nature in CORE_NATURES:
                if nature in spec.get("neutral_natures", ()):
                    continue
                m = (frame["Fund_Nature"] == nature).to_numpy() & has[spec["signal"]]
                rows.append({"as_of": pd.Timestamp(d).date().isoformat(), "nature": nature, "leg": leg, "families": int(fam[m].nunique())})
    table = pd.DataFrame(rows, columns=["as_of", "nature", "leg", "families"])
    short = table[table["families"] < min_families]
    return {"table": table, "min_families": min_families, "months": len(dates),
            "passes": bool(len(dates) and short.empty), "short": short.to_dict("records")}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--scores", help="scores_long.parquet of a PIT run (default: the newest)")
    p.add_argument("--macro-key", help="40-hex key of the cached PIT macro panels (default: the iterative_hy one)")
    p.add_argument("--risk-key", help="40-hex key of the cached PIT risk panels (default: the newest)")
    p.add_argument("--cache-dir", default=str(CACHE))
    p.add_argument("--out-dir", default=str(OUT))
    p.add_argument("--rule2", action="store_true", help="PREREG section 5 step 3: families per core nature in the 2008-01..2009-06 crisis months")
    a = p.parse_args(argv)
    cache = Path(a.cache_dir)
    if a.rule2:
        return main_rule2(a, cache)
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


def run_cache_keys(scores_path: Path) -> dict:
    """The risk / macro cache keys the run recorded in its manifest.json (FND-0479); {} for an older run."""
    m = scores_path.parent / "manifest.json"
    return dict(json.loads(m.read_text(encoding="utf-8")).get("cache_keys") or {}) if m.exists() else {}


def main_rule2(a, cache: Path) -> int:
    """The panels are the run's own (manifest cache_keys) or given explicitly: never a guess (after a sample run the newest panel is the sample's)."""
    scores_path = Path(a.scores) if a.scores else newest("*/scores_long.parquet", RUNS)
    keys = run_cache_keys(scores_path)
    mkey, rkey = a.macro_key or keys.get("macro"), a.risk_key or keys.get("risk")
    if not mkey or not rkey:
        raise SystemExit(f"[RULE2] {scores_path.parent / 'manifest.json'} records no cache keys: give --macro-key and --risk-key")
    scores = pd.read_parquet(scores_path, columns=["as_of", "regime", "isin", "fund_nature", "fund_family_id"])
    betas = {s: pd.read_parquet(cache / f"macro_{mkey}__{s}.parquet") for s in ("beta_spread_hy", "beta_vix")}
    res = rule2(scores, betas, pd.read_parquet(cache / f"risk_{rkey}__vol_ann.parquet"))
    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    res["table"].to_csv(out / "rule2_coverage.csv", index=False)
    meta = {"prereg": "section 5 step 3", "scores": str(scores_path), "macro_key": mkey, "risk_key": rkey, "min_families": res["min_families"],
            "months": res["months"], "passes": res["passes"], "short": res["short"],
            "approximation": "a family counts when the class the run kept for it has the signal (lower bound)"}
    (out / "rule2.json").write_text(json.dumps(meta, indent=2, default=str), encoding="utf-8")
    t = res["table"]
    if len(t):
        print(t.groupby(["nature", "leg"])["families"].min().rename("min families over the months").to_string())
    print(f"[RULE2] {res['months']} Crisis_Financiera months in 2008-01..2009-06; minimum {res['min_families']} -> "
          f"{'PASS' if res['passes'] else 'SHORT: ' + str(len(res['short'])) + ' (month, nature, leg) below it'}  ({out / 'rule2.json'})")
    return 0 if res["passes"] else 1


if __name__ == "__main__":
    sys.exit(main())
