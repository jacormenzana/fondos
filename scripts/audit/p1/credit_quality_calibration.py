"""
scripts/audit/p1/credit_quality_calibration.py -- FND-0402 plan v3.2 S2: parse validity and calibration tables for the factsheet tier of Credit_Quality. READ-ONLY.

It FIXES NO VALUE. It lays out, over the whole in-universe Renta Fija Corto Plazo and Renta Fija Flexible population, what each candidate value would do,
so the owner can fix: T_hy per nature and the exit band B (they change selection); T_ig, CQ_IG_MIN_RATED_SHARE and the IG freshness window (labels only).

Inputs: the latest DB factsheet credit edition per ISIN (shared/credit_breakdown.py, the same measures the S0b watch and the S3 tier use), the S1 pair
(value, source) replayed from the stored name / nature / family / KIID text (classify_utils.derive_credit_quality_sourced + resolve_credit_quality; the S1
replay proved it identical to the pipeline), the latest P3 scoring (gold.fund_scores, block Defensiva) and the PRODUCTION / newest DRAFT weights.

Classes (the 'mandate' of plan v3.2 rule 1 is a name or KIID High Yield / Mixed):
  no_mandate   source 'default' (the nature fallback: RF Corto -> IG, RF Flexible -> Mixed)
  name_ig      a name IG token (not a HY / Mixed mandate: rule 3 may confirm it)
  mandate_mixed, mandate_hy   reference classes, shown apart
Usable edition = valid (CQ_EDITION_* band) AND rated share R / S >= 50 %. Rules 2 and 3 act only on a usable edition.

Tables: T0 coverage and validity (exclusions by reason); T1 cumulative distribution of HY_rated and HY_upper by class (15-50 % zone marked); T2 the T_hy
sensitivity grid per nature (funds that would become High Yield, of them Defensiva-eligible, top-10, held; funds within +-5 pp: the churn the band B
absorbs); T3 the Defensiva-eligible HY-majority funds not stored High Yield, named; T4 label-only: freshness coverage and IG confirmations by T_ig x rated
cap x window; T5 the legend-less code 850 against sovereign name tokens (evidence only, never a meaning).

    python scripts/audit/p1/credit_quality_calibration.py [--out-dir out/audit/fnd0402_credit/calibration] [--today YYYY-MM-DD]

Output: calibration.json and calibration.md. Exit 0.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
for _p in (ROOT, ROOT / "proyecto1"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from core import classify_utils as cu  # noqa: E402

NATURES = ("Renta Fija Corto Plazo", "Renta Fija Flexible")
SHORT = {"Renta Fija Corto Plazo": "RFC", "Renta Fija Flexible": "RFF"}
CLASSES = ("no_mandate", "name_ig", "mandate_mixed", "mandate_hy")
T_GRID = [round(0.05 * k, 2) for k in range(1, 17)]            # 5 % .. 80 %
T_HY_GRID = [0.30, 0.35, 0.40, 0.45, 0.50, 0.55, 0.60, 0.65, 0.70]
T_IG_GRID = [0.05, 0.10, 0.15, 0.20, 0.25]
CAP_GRID = [0.60, 0.70, 0.80, 0.90]
WINDOWS = [4, 5, 6, 7]
USABLE_MIN_RATED_SHARE = 0.50                                   # plan v3.2 S3 (approved): the edition floor, not a value under calibration
SOVEREIGN_TOKENS = ("government", "sovereign", "govt", " gov ", "govies", "treasury", "staats", "gilt", "bund", "tesoro", "gobierno", "soberan", "state bond")

Q_FUNDS = """
    SELECT fm.isin, fm.fund_name, fm.fund_nature, fm.family, fm.credit_quality, k.raw_kiid_text
    FROM fund_master fm
    LEFT JOIN fund_kiid_metadata k ON k.isin = fm.isin AND k.kiid_class = 1
    WHERE fm.in_current_universe = 1 AND fm.fund_nature = ANY(%s)
    ORDER BY fm.isin
"""
Q_CODE_850 = """
    SELECT isin, sum(weight_pct) FROM silver.fund_factsheet_breakdown
    WHERE section = 'credit' AND label_raw = '850' GROUP BY isin
"""
Q_DEFENSIVA = """
    SELECT isin, eligible, score_total FROM fund_scores
    WHERE block = 'Defensiva' AND as_of_date = (SELECT max(as_of_date) FROM fund_scores)
"""
Q_HELD = """
    SELECT s.status, w.isin FROM portfolio_weights w JOIN portfolio_scenarios s ON s.scenario_id = w.scenario_id
    WHERE w.block = 'Defensiva' AND s.scenario_id IN (
        (SELECT scenario_id FROM portfolio_scenarios WHERE status = 'PRODUCTION' LIMIT 1),
        (SELECT scenario_id FROM portfolio_scenarios WHERE status = 'DRAFT' ORDER BY created_at DESC LIMIT 1))
"""


def klass(value, source) -> str:
    if source in ("name", "kiid") and value == "High Yield":
        return "mandate_hy"
    if source in ("name", "kiid") and value == "Mixed":
        return "mandate_mixed"
    if source == "name" and value == "Investment Grade":
        return "name_ig"
    return "no_mandate"


def months_old(d, today: date):
    return None if d is None else (today.year * 12 + today.month) - (d.year * 12 + d.month)


def build(funds, measures, c850, scores, held, today: date) -> dict:
    rows = []
    for isin, name, nature, family, stored, text in funds:
        v, s = cu.resolve_credit_quality(*cu.derive_credit_quality_sourced(nature, (name or "").lower()), nature=nature, family=family,
                                         fund_name=name, kiid_text=text)
        m = measures.get(isin)
        usable = bool(m and m["valid"] and (m["rated_share"] or 0) >= USABLE_MIN_RATED_SHARE)
        sc = scores.get(isin)
        rows.append({"isin": isin, "name": name, "nature": nature, "stored": stored, "value": v, "source": s, "class": klass(v, s), "m": m, "usable": usable,
                     "age_m": months_old(m["data_as_of"], today) if m else None, "code850": c850.get(isin, 0.0),
                     "def_eligible": bool(sc and sc[0] == 1), "def_score": sc[1] if sc else None, "held": sorted(held.get(isin, ()))})
    # Defensiva rank among ALL eligible funds of the latest scoring (Monetario included), not only the RF population of this study
    rank = {isin: k for k, isin in enumerate(sorted((i for i, sc in scores.items() if sc[0] == 1), key=lambda i: -(scores[i][1] or 0)), 1)}
    for r in rows:
        if r["isin"] in rank:
            r["def_rank"] = rank[r["isin"]]
    out: dict = {"today": str(today), "funds": len(rows)}

    # T0 coverage and validity
    t0 = {}
    for nat in NATURES:
        rs = [r for r in rows if r["nature"] == nat]
        reasons = Counter(r["m"]["invalid_reason"] for r in rs if r["m"] and not r["m"]["valid"])
        t0[SHORT[nat]] = {"funds": len(rs), "with_edition": sum(1 for r in rs if r["m"]), "valid": sum(1 for r in rs if r["m"] and r["m"]["valid"]),
                          "invalid_by_reason": dict(reasons), "usable": sum(1 for r in rs if r["usable"]),
                          "valid_but_rated_share_below_50": sum(1 for r in rs if r["m"] and r["m"]["valid"] and not r["usable"]),
                          "truncated_valid": sum(1 for r in rs if r["m"] and r["m"]["valid"] and r["m"]["M"] > 0.5)}
    out["T0"] = t0

    # T1 cumulative distribution (share of usable funds with measure >= t), by class (no_mandate split by nature)
    cols = [("no_mandate", "Renta Fija Corto Plazo"), ("no_mandate", "Renta Fija Flexible"), ("name_ig", None), ("mandate_mixed", None), ("mandate_hy", None)]
    t1 = {}
    for meas in ("HY_rated", "HY_upper"):
        tab = {}
        for cl, nat in cols:
            pop = [r for r in rows if r["usable"] and r["class"] == cl and (nat is None or r["nature"] == nat)]
            key = cl + (f"_{SHORT[nat]}" if nat else "")
            tab[key] = {"n": len(pop), "ge": {f"{t:.2f}": sum(1 for r in pop if r["m"][meas] >= t) for t in T_GRID}}
        t1[meas] = tab
    out["T1"] = t1

    # T2 T_hy grid per nature
    t2 = {}
    for nat in NATURES:
        grid = []
        for t in T_HY_GRID:
            hit = [r for r in rows if r["nature"] == nat and r["usable"] and r["value"] != "High Yield" and r["m"]["HY_rated"] >= t]
            near = [r for r in rows if r["nature"] == nat and r["usable"] and abs(r["m"]["HY_rated"] - t) < 0.05]
            grid.append({"T_hy": t, "to_hy": len(hit), "by_class": dict(Counter(r["class"] for r in hit)),
                         "defensiva_eligible": sum(1 for r in hit if r["def_eligible"]),
                         "defensiva_top10": sum(1 for r in hit if r.get("def_rank", 999) <= 10),
                         "held": sorted(r["isin"] for r in hit if r["held"]), "within_5pp": len(near)})
        t2[SHORT[nat]] = grid
    out["T2"] = t2

    # T3 named: Defensiva-eligible, HY-majority on a usable edition, not High Yield today
    t3 = [r for r in rows if r["def_eligible"] and r["usable"] and r["m"]["HY_rated"] >= 0.5 and r["value"] != "High Yield"]
    out["T3"] = [{"isin": r["isin"], "nature": SHORT[r["nature"]], "value": r["value"], "source": r["source"], "HY_rated": round(r["m"]["HY_rated"], 3),
                  "HY_upper": round(r["m"]["HY_upper"], 3), "rated_share": round(r["m"]["rated_share"], 3), "data_as_of": str(r["m"]["data_as_of"]),
                  "def_rank": r.get("def_rank"), "held": r["held"]} for r in sorted(t3, key=lambda r: r.get("def_rank", 999))]
    out["T3_note"] = {"eligible_hy_majority_any_edition": sum(1 for r in rows if r["def_eligible"] and r["m"] and r["m"]["HY_rated"] is not None
                                                             and r["m"]["HY_rated"] >= 0.5 and r["value"] != "High Yield"),
                      "defensiva_eligible_total": len(rank), "defensiva_eligible_rf": sum(1 for r in rows if r["def_eligible"])}

    # T4 label-only: freshness and IG confirmations (no HY / Mixed mandate, usable, HY_upper < T_ig, rated share >= cap, age <= window)
    ages = Counter(r["age_m"] for r in rows if r["m"])
    out["T4_freshness"] = {"age_months": {str(k): v for k, v in sorted(ages.items(), key=lambda kv: (kv[0] is None, kv[0]))},
                           "within_window": {str(w): sum(v for k, v in ages.items() if k is not None and k <= w) for w in WINDOWS},
                           "with_edition": sum(ages.values())}
    cand = [r for r in rows if r["usable"] and r["class"] in ("no_mandate", "name_ig")]
    t4 = {}
    for w in WINDOWS:
        t4[str(w)] = {f"{ti:.2f}": {f"{cap:.2f}": sum(1 for r in cand if r["m"]["HY_upper"] < ti and r["m"]["rated_share"] >= cap and r["age_m"] is not None
                                                     and r["age_m"] <= w) for cap in CAP_GRID} for ti in T_IG_GRID}
    out["T4_ig"] = {"candidates": len(cand), "candidates_by_value": dict(Counter(r["value"] for r in cand)), "grid": t4}

    # T5 code 850 vs sovereign name tokens
    t5 = {}
    for tok in (True, False):
        pop = [r for r in rows if r["m"] and any(k in (r["name"] or "").lower() for k in SOVEREIGN_TOKENS) == tok]
        w = sorted(r["code850"] for r in pop)
        t5["sovereign_token" if tok else "no_token"] = {"n": len(pop), "with_850": sum(1 for x in w if x > 0), "ge_20pct": sum(1 for x in w if x >= 20),
                                                        "mean_850": round(sum(w) / len(w), 1) if w else None,
                                                        "median_850": w[len(w) // 2] if w else None}
    out["T5"] = t5
    return out


def render_md(r: dict) -> str:
    L = [f"# Credit_Quality S2 calibration tables (FND-0402), {r['generated']}", "",
         f"Read-only. In-universe RF Corto + RF Flexible: {r['funds']} funds. Today = {r['today']}. Usable edition = valid AND rated share >= 50 %. No value is fixed here.", "",
         "## T0 coverage and validity", "", "| nature | funds | with edition | valid | invalid by reason | usable | valid, rated < 50 % | truncated (valid) |", "|---|---|---|---|---|---|---|---|"]
    for k, v in r["T0"].items():
        L.append(f"| {k} | {v['funds']} | {v['with_edition']} | {v['valid']} | {v['invalid_by_reason'] or '-'} | {v['usable']} | {v['valid_but_rated_share_below_50']} | {v['truncated_valid']} |")
    for meas in ("HY_rated", "HY_upper"):
        tab = r["T1"][meas]
        keys = list(tab)
        L += ["", f"## T1 {meas}: usable funds with {meas} >= t (zone 15-50 % marked *)", "",
              "| t | " + " | ".join(f"{k} (n={tab[k]['n']})" for k in keys) + " |", "|---|" + "---|" * len(keys)]
        for t in tab[keys[0]]["ge"]:
            mark = "*" if 0.15 <= float(t) <= 0.50 else ""
            L.append(f"| {float(t):.0%}{mark} | " + " | ".join(str(tab[k]["ge"][t]) for k in keys) + " |")
    for nat, grid in r["T2"].items():
        L += ["", f"## T2 T_hy sensitivity, {nat} (funds not High Yield today that rule 2 would make High Yield)", "",
              "| T_hy | to HY | by class | Defensiva-eligible | Defensiva top 10 | held (PROD/DRAFT) | within +-5 pp |", "|---|---|---|---|---|---|---|"]
        for g in grid:
            L.append(f"| {g['T_hy']:.0%} | {g['to_hy']} | {g['by_class']} | {g['defensiva_eligible']} | {g['defensiva_top10']} | {', '.join(g['held']) or '-'} | {g['within_5pp']} |")
    L += ["", f"## T3 Defensiva-eligible, HY_rated >= 50 % on a usable edition, not High Yield today: {len(r['T3'])}", "",
          f"({r['T3_note']})", "", "| rank | ISIN | nature | value | source | HY_rated | HY_upper | rated share | data to | held |", "|---|---|---|---|---|---|---|---|---|---|"]
    for x in r["T3"]:
        L.append(f"| {x['def_rank']} | {x['isin']} | {x['nature']} | {x['value']} | {x['source']} | {x['HY_rated']:.1%} | {x['HY_upper']:.1%} | {x['rated_share']:.0%} | {x['data_as_of']} | {', '.join(x['held']) or '-'} |")
    f = r["T4_freshness"]
    L += ["", "## T4 label-only values", "", f"Edition age (months before {r['today'][:7]}): {f['age_months']}; within window: {f['within_window']} of {f['with_edition']}.", "",
          f"IG candidates (usable, no HY / Mixed mandate): {r['T4_ig']['candidates']} {r['T4_ig']['candidates_by_value']}. Cells = funds confirmed IG; the rest stay at their S1 value (source default / name).", ""]
    for w, grid in r["T4_ig"]["grid"].items():
        caps = list(next(iter(grid.values())))
        L += [f"Window {w} months:", "", "| T_ig \\ rated cap | " + " | ".join(f"{float(c):.0%}" for c in caps) + " |", "|---|" + "---|" * len(caps)]
        L += [f"| HY_upper < {float(t):.0%} | " + " | ".join(str(grid[t][c]) for c in caps) + " |" for t in grid]
        L.append("")
    L += ["## T5 code 850 (no legend) vs sovereign name tokens (evidence only)", "", "| group | funds | with 850 | 850 >= 20 % | mean | median |", "|---|---|---|---|---|---|"]
    L += [f"| {k} | {v['n']} | {v['with_850']} | {v['ge_20pct']} | {v['mean_850']} | {v['median_850']} |" for k, v in r["T5"].items()]
    return "\n".join(L) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out-dir", default=str(ROOT / "out" / "audit" / "fnd0402_credit" / "calibration"))
    ap.add_argument("--today", default=None)
    args = ap.parse_args(argv)
    import shared.config as cfg
    from shared import credit_breakdown as cb
    from shared.db import get_connection
    today = date.fromisoformat(args.today) if args.today else date.today()
    conn = get_connection()
    try:
        funds = [tuple(x) for x in conn.execute(Q_FUNDS, (list(NATURES),)).fetchall()]
        measures = cb.load_latest(conn, [f[0] for f in funds], min_weight=cfg.CQ_EDITION_MIN_WEIGHT_PCT,
                                  sum_min=cfg.CQ_EDITION_SUM_MIN_PCT, sum_max=cfg.CQ_EDITION_SUM_MAX_PCT)
        c850 = {r[0]: float(r[1] or 0) for r in conn.execute(Q_CODE_850).fetchall()}
        scores = {r[0]: (int(r[1] or 0), float(r[2]) if r[2] is not None else None) for r in conn.execute(Q_DEFENSIVA).fetchall()}
        held: dict = defaultdict(set)
        for status, isin in conn.execute(Q_HELD).fetchall():
            held[isin].add(status)
    finally:
        conn.rollback()
        conn.close()
    r = build(funds, measures, c850, scores, held, today)
    r["generated"] = datetime.now().isoformat(timespec="seconds")
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "calibration.json").write_text(json.dumps(r, indent=2, default=str), encoding="utf-8")
    (out / "calibration.md").write_text(render_md(r), encoding="utf-8")
    print(render_md(r))
    print(f"written: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
