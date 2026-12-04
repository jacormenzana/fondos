# -*- coding: utf-8 -*-
"""FND-0325 (owner order 2026-12-04): which in-universe EUR share classes stored `Hedging_Policy = Hedged` really carry unhedged non-EUR exposure, and whether
any is held in a DRAFT or PRODUCTION scenario. READ-ONLY (a read-only session); writes a Markdown + JSON report and nothing else.

    python scripts/audit/nav/fx_hedge_audit.py [--out-dir DIR] [--months 60]

Why it matters: shared/fx_exposure.fund_exposure_currency returns None for a EUR class stored Hedged, so the 30 % non-EUR budget (a hard promotion gate),
the builder's exposure constraint and the report cover do not count it. A EUR class that is in fact unhedged on non-EUR assets is invisible to all three.

Two tests on the class's monthly EUR returns r (a EUR class: the stored NAV is the EUR view) over the last --months months, x_X = dlog(X per EUR, ECB):
  sibling    the decisive one, where the family has a non-EUR class (a currency nobody disputes, fx_label_audit's `disputed` set excluded): an UNHEDGED EUR class
             tracks the sibling's EUR view (r_sib - x_sib); a class HEDGED to EUR tracks the sibling's raw local return (r_sib). The smaller monthly tracking
             deviation wins when it is at most half the other (fx_label_audit.SIBLING_MAX_RATIO).
  signature  for every class: E = -(sum of the OLS betas of r on x_USD, x_GBP, x_JPY, x_CHF), the share of the class's value that moves against the euro.
             A hedged class shows only its assets' own correlation with the euro; an unhedged one on foreign assets adds about its foreign weight. The
             CEILING is measured: the 90th percentile of E over the in-universe EUR classes the sibling test shows HEDGED (what a hedged class can show).
The sibling test says whether a class is hedged, not whether its portfolio is foreign (an unhedged EUR class of a EUR portfolio has no exposure), so:
  NOT EXPOSED  sibling HEDGED, or E + 1.645 se < ceiling (consistent with a hedged class or a EUR portfolio);
  EXPOSED      E - 1.645 se > ceiling, or sibling UNHEDGED and E > ceiling (the class is unhedged and its portfolio moves against the euro);
  UNCERTAIN    otherwise (equity returns make E noisy: about +/- 0.5 over 60 months).
The cut that best separates the sibling-decided classes (balanced accuracy) is reported too, for reference.
WRONG_DOC classes are out of scope (owner rule) and only counted.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parents[3]
_HERE = Path(__file__).resolve().parent
for _p in (_ROOT, _HERE):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import fx_label_audit as fla                                                                 # noqa: E402

FACTORS = fla.NON_EUR
MIN_MONTHS = 36
Z90 = 1.645


# ----------------------------------------------------------------------------------------------------------------
# Pure parts (tested in proyecto2/tests/utils/test_fx_hedge_audit_fnd0325.py)
# ----------------------------------------------------------------------------------------------------------------

def exposure(ret: pd.DataFrame, factors=FACTORS) -> dict:
    """E = -(sum of betas of r_raw on the x_X columns) and its standard error (the sum's variance from the coefficient covariance)."""
    cols = ["x_" + f for f in factors]
    X = np.column_stack([np.ones(len(ret))] + [ret[c].to_numpy(dtype=float) for c in cols])
    y = ret["r_raw"].to_numpy(dtype=float)
    k = X.shape[1]
    if len(y) < max(MIN_MONTHS, k + 3):
        return {"n": int(len(y)), "E": None, "se": None}
    coef, *_ = np.linalg.lstsq(X, y, rcond=None)
    resid = y - X @ coef
    cov = (resid @ resid / (len(y) - k)) * np.linalg.pinv(X.T @ X)
    w = np.r_[0.0, np.ones(k - 1)]
    return {"n": int(len(y)), "E": float(-(w @ coef)), "se": float(np.sqrt(w @ cov @ w))}


def sibling_hedge(ret: pd.DataFrame, siblings: list) -> dict:
    """siblings: [(isin, ccy, ret_frame)] non-EUR classes. Per sibling: sd of r - (r_sib - x_sib) (unhedged reading) and of r - r_sib (hedged reading);
    the reading of the sibling with the smallest deviation decides when it is at most SIBLING_MAX_RATIO of the other reading's."""
    a = ret.set_index("period")["r_raw"]
    best = None
    for isin, ccy, sret in siblings:
        s = sret.set_index("period")
        j = pd.concat([a.rename("a"), s["r_raw"].rename("b"), s["x_" + ccy].rename("x")], axis=1).dropna()
        if len(j) < fla.SIBLING_MIN_MONTHS:
            continue
        unh = float((j["a"] - (j["b"] - j["x"])).std(ddof=1))
        hed = float((j["a"] - j["b"]).std(ddof=1))
        m = min(unh, hed)
        if best is None or m < best["min"]:
            best = {"sibling": isin, "ccy": ccy, "months": int(len(j)), "sd_unhedged": round(unh, 5), "sd_hedged": round(hed, 5), "min": m}
    if best is None:
        return {"verdict": None}
    lo, hi = sorted((best["sd_unhedged"], best["sd_hedged"]))
    clear = lo <= fla.SIBLING_MAX_RATIO * hi
    verdict = None if not clear else ("UNHEDGED" if best["sd_unhedged"] < best["sd_hedged"] else "HEDGED")
    best.pop("min")
    return {"verdict": verdict, **best}


def best_cut(e_hedged, e_unhedged) -> dict:
    """The E threshold that maximises balanced accuracy between the two labelled groups (a class above it reads as exposed)."""
    h, u = np.asarray(e_hedged, dtype=float), np.asarray(e_unhedged, dtype=float)
    if not len(h) or not len(u):
        return {"cut": None}
    cands = np.unique(np.r_[h, u])
    mids = (cands[:-1] + cands[1:]) / 2 if len(cands) > 1 else cands
    acc = [((h <= c).mean() + (u > c).mean()) / 2 for c in mids]
    i = int(np.argmax(acc))
    c = float(mids[i])
    return {"cut": round(c, 4), "balanced_accuracy": round(float(acc[i]), 4), "hedged_above": int((h > c).sum()), "unhedged_below": int((u <= c).sum()),
            "n_hedged": int(len(h)), "n_unhedged": int(len(u)), "median_hedged": round(float(np.median(h)), 3), "median_unhedged": round(float(np.median(u)), 3)}


def hedged_ceiling(e_hedged, q: float = 0.90) -> float | None:
    """The q-quantile of E over the classes the sibling test shows hedged."""
    e = np.asarray([x for x in e_hedged if x is not None], dtype=float)
    return float(np.quantile(e, q)) if len(e) else None


def verdict(sib: dict, exp: dict, ceiling: float | None) -> tuple[str, str]:
    """(EXPOSED | NOT EXPOSED | UNCERTAIN | NOT TESTABLE, how)."""
    if sib.get("verdict") == "HEDGED":
        return "NOT EXPOSED", "sibling hedged"
    if exp.get("E") is None or ceiling is None:
        return "NOT TESTABLE", f"fewer than {MIN_MONTHS} months" if exp.get("E") is None else "no ceiling"
    lo, hi = exp["E"] - Z90 * exp["se"], exp["E"] + Z90 * exp["se"]
    unhedged = sib.get("verdict") == "UNHEDGED"
    if lo > ceiling or (unhedged and exp["E"] > ceiling):
        return "EXPOSED", "sibling unhedged + signature" if unhedged else "signature"
    if hi < ceiling:
        return "NOT EXPOSED", "signature" + (" (sibling unhedged: EUR portfolio)" if unhedged else "")
    return "UNCERTAIN", "signature" + (" (sibling unhedged)" if unhedged else "")


# ----------------------------------------------------------------------------------------------------------------
# DB part (read-only)
# ----------------------------------------------------------------------------------------------------------------

_SQL_EUR = """SELECT f.isin, f.fund_name, f.hedging_policy, f.asset_currency, f.fund_family_id, f.fund_nature,
                     EXISTS (SELECT 1 FROM fund_kiid_metadata k WHERE k.isin = f.isin AND k.kiid_status = 'WRONG_DOC') AS wrong_doc
              FROM fund_master f WHERE f.in_current_universe = 1 AND f.fund_currency = 'EUR'"""
_SQL_SIBS = """SELECT isin, fund_currency, fund_family_id FROM fund_master WHERE fund_family_id = ANY(%s) AND fund_currency = ANY(%s)"""
_SQL_NAV = "SELECT isin, date, nav FROM fund_nav_monthly WHERE isin = ANY(%s) AND nav > 0 AND date >= %s ORDER BY isin, date"
_SQL_HELD = """SELECT w.isin, ps.scenario_id, ps.status, w.weight FROM portfolio_weights w JOIN portfolio_scenarios ps ON ps.scenario_id = w.scenario_id
               WHERE w.isin = ANY(%s) AND ps.status IN ('PRODUCTION', 'DRAFT')"""
_SQL_LATEST_DRAFT = "SELECT scenario_id FROM portfolio_scenarios WHERE status = 'DRAFT' ORDER BY created_at DESC LIMIT 1"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out-dir", default=str(_ROOT / "out" / "audit" / "fnd0325_hedge"))
    ap.add_argument("--months", type=int, default=60, help="months of history per class (the exposure today, not the fund's whole life)")
    args = ap.parse_args(argv)

    from shared import config as _cfg
    from shared.db import get_connection
    conn = get_connection()
    conn.execute("SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY")
    conn.commit()
    try:
        daily = fla._load_series(conn, _cfg.EUR_FX_DAILY_INDICATOR)
        eom = fla._load_series(conn, _cfg.EUR_FX_MONTHLY_INDICATOR)
        rates = {c: daily.get(c, eom.get(c)) for c in fla.NON_EUR}
        eur = pd.DataFrame(conn.execute(_SQL_EUR).fetchall(), columns=["isin", "name", "hedging_policy", "asset_currency", "family", "nature", "wrong_doc"])
        disputed = set(fla.mismatched_isins(conn))
        fams = eur["family"].dropna().unique().tolist()
        sibs = pd.DataFrame(conn.execute(_SQL_SIBS, (fams, list(fla.NON_EUR))).fetchall(), columns=["isin", "ccy", "family"])
        sibs = sibs[~sibs["isin"].isin(disputed)]
        since = (pd.Timestamp.today() - pd.DateOffset(months=args.months + 2)).date()
        nav = pd.DataFrame(conn.execute(_SQL_NAV, (eur["isin"].tolist() + sibs["isin"].tolist(), since)).fetchall(), columns=["isin", "date", "nav"])
        nav["date"] = pd.to_datetime(nav["date"])
        rets = fla._ret_frames(nav, rates, set(nav["isin"]))
        latest_draft = (conn.execute(_SQL_LATEST_DRAFT).fetchone() or [None])[0]
        held_rows = conn.execute(_SQL_HELD, (eur["isin"].tolist(),)).fetchall()
    finally:
        conn.close()

    by_fam = {f: [(r.isin, r.ccy, rets[r.isin]) for r in g.itertuples() if r.isin in rets] for f, g in sibs.groupby("family")}
    recs = []
    for r in eur.itertuples():
        ret = rets.get(r.isin)
        exp = exposure(ret) if ret is not None else {"n": 0, "E": None, "se": None}
        sib = sibling_hedge(ret, by_fam.get(r.family, [])) if ret is not None else {"verdict": None}
        recs.append({"isin": r.isin, "name": r.name, "hedging_policy": r.hedging_policy, "asset_currency": r.asset_currency, "nature": r.nature,
                     "wrong_doc": bool(r.wrong_doc), "exposure": exp, "sibling": sib})
    labelled = [x for x in recs if x["sibling"].get("verdict") and x["exposure"]["E"] is not None and not x["wrong_doc"]]
    cut = best_cut([x["exposure"]["E"] for x in labelled if x["sibling"]["verdict"] == "HEDGED"],
                   [x["exposure"]["E"] for x in labelled if x["sibling"]["verdict"] == "UNHEDGED"])
    ceiling = hedged_ceiling([x["exposure"]["E"] for x in labelled if x["sibling"]["verdict"] == "HEDGED"])
    held = {}
    for isin, sid, status, w in held_rows:
        held.setdefault(isin, []).append({"scenario": sid, "status": status, "weight": float(w), "latest_draft": sid == latest_draft})
    for x in recs:
        x["verdict"], x["how"] = verdict(x["sibling"], x["exposure"], ceiling)
        x["held"] = held.get(x["isin"], [])

    target = [x for x in recs if x["hedging_policy"] == "Hedged"]
    scope = [x for x in target if not x["wrong_doc"]]
    counts = pd.Series([x["verdict"] for x in scope]).value_counts().to_dict()
    exposed = sorted((x for x in scope if x["verdict"] == "EXPOSED"), key=lambda x: -(x["exposure"]["E"] or 0))
    unsure = [x for x in scope if x["verdict"] == "UNCERTAIN"]
    res = {"months": args.months, "latest_draft": latest_draft, "ceiling_p90_hedged": ceiling, "cut": cut, "hedged_eur_classes": len(target), "wrong_doc": len(target) - len(scope),
           "counts": counts, "by_how": pd.Series([f"{x['verdict']}|{x['how']}" for x in scope]).value_counts().to_dict(),
           "exposed_held": [x for x in exposed if x["held"]], "uncertain_held": [x for x in unsure if x["held"]], "records": recs}

    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "fx_hedge_audit.json").write_text(json.dumps(res, indent=1, default=str), encoding="utf-8")

    def row(x):
        e, s = x["exposure"], x["sibling"]
        hs = "; ".join(f"{h['status']}{' (newest)' if h['latest_draft'] else ''} {h['scenario']} {h['weight']:.1%}" for h in x["held"]) or "-"
        return (f"| {x['isin']} | {x['name']} | {x['nature']} | {x['asset_currency']} | {e['E']:.2f} +/- {e['se']:.2f} | "
                f"{s.get('sibling') or '-'} {s.get('sd_unhedged', '')}/{s.get('sd_hedged', '')} | {x['how']} | {hs} |") if e["E"] is not None else \
               (f"| {x['isin']} | {x['name']} | {x['nature']} | {x['asset_currency']} | - | {s.get('sibling') or '-'} | {x['how']} | {hs} |")
    head = ["| ISIN | name | nature | asset ccy | E (exposure) | sibling sd unhedged/hedged | how | held |", "|---|---|---|---|---|---|---|---|"]
    L = ["# FND-0325: in-universe EUR classes stored Hedged, real non-EUR exposure (read-only)", "",
         f"Classes stored Hedged: {len(target)} (WRONG_DOC, out of scope: {res['wrong_doc']}). Window: last {args.months} months, at least {MIN_MONTHS}.",
         f"Ceiling (p90 of E over the sibling-hedged EUR classes): {ceiling:.3f}. Reference cut (best balanced accuracy, sibling-decided classes): {cut}", "", f"Verdicts: {counts}", f"By evidence: {res['by_how']}", "",
         f"## EXPOSED ({len(exposed)})", ""] + head + [row(x) for x in exposed] + ["", f"## UNCERTAIN ({len(unsure)})", ""] + head + [row(x) for x in unsure]
    (out / "fx_hedge_audit.md").write_text("\n".join(L), encoding="utf-8")
    print("\n".join(L[:8]))
    print(f"EXPOSED held: {[(x['isin'], [h['status'] + ':' + h['scenario'] for h in x['held']]) for x in res['exposed_held']]}")
    print(f"UNCERTAIN held: {[(x['isin'], [h['status'] + ':' + h['scenario'] for h in x['held']]) for x in res['uncertain_held']]}")
    print(f"report: {out / 'fx_hedge_audit.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
