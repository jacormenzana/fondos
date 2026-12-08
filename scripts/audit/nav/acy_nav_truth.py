# -*- coding: utf-8 -*-
"""FND-0325 S3: the sealed NAV-vs-FX ground truth of Asset_Currency (EFFECTIVE: the portfolio's currency before the class hedge). READ-ONLY (a read-only
session). Pre-registration: doc/backlog/HANDOFF_FND0325.md section 2 (owner OK 2026-12-08, "Approve as written"); every number below is fixed there.

    python scripts/audit/nav/acy_nav_truth.py seal                      # population.csv from NAV dates only (no value read); prints its sha256
    python scripts/audit/nav/acy_nav_truth.py run --expect-sha256 HEX   # refuses unless population.csv still hashes to HEX; writes truth.csv + summary

Method (B4, scripts/audit/nav/fx_hedge_audit.py): monthly log returns of the last NAV of each month, x_X = dlog(X per EUR, ECB), X in USD/GBP/JPY/CHF, OLS with
intercept, 90 % = 1.645 se.
  Tier P (pair, same fund_family_id): d = EURview(U) - EURview(H), U unhedged, H hedged to its class currency h; w_X = 1[X = h] - beta_X.
  Tier S (single unhedged class U):   EURview(U) on the four x;                                                 w_X = -beta_X.
  Shares s_X = w_X, s_EUR = 1 - sum w_X. Label: single `top` if s_top - 1.645 se >= 0.70 (and, Tier P, residual sd of d <= 0.006); MCY if
  s_top + 1.645 se < 0.70; UNDECIDABLE otherwise; NOT TESTABLE under 36 months.
  Tier S is admitted per nature group only if, on the Tier-P CALIBRATION families, its label on U agrees with the Tier-P label in >= 90 % of the >= 15
  families both decide.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parents[3]
_HERE = Path(__file__).resolve().parent
for _p in (_ROOT, _HERE, _ROOT / "proyecto1"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import fx_label_audit as fla                                                                 # noqa: E402

# ---- pre-registered constants (HANDOFF_FND0325.md section 2; do not tune) ----
SEED = "20261208"
WINDOW_FIRST = "2021-12"            # the last 60 complete months on 2026-12-08
WINDOW_LAST = "2026-11"
MIN_MONTHS = 36
D = 0.70
Z90 = 1.645
RESID_MAX = 0.006                   # Tier P: residual sd of d a month (1.5 x B4's worst same-exposure sibling tracking, 0.004)
GATE_AGREE = 0.90
GATE_MIN_N = 15
FACTORS = fla.NON_EUR               # USD, GBP, JPY, CHF
FX_CCY = frozenset(("EUR",) + tuple(FACTORS))
HOLDOUT_EVERY = 3
NOT_TESTABLE, UNDECIDABLE, MCY = "NOT TESTABLE", "UNDECIDABLE", "MCY"
DECIDED = lambda lab: lab not in (NOT_TESTABLE, UNDECIDABLE, None)                           # noqa: E731

OUT_DIR = _ROOT / "doc" / "audit" / "fnd0325_s3"
POP_COLS = ["family_id", "tier", "nature_group", "stratum", "split", "u_isin", "u_ccy", "h_isin", "h_ccy"]


# ---------------------------------------------------------------------------------------------------------------------
# Pure parts (tested in proyecto2/tests/utils/test_acy_nav_truth_fnd0325.py)
# ---------------------------------------------------------------------------------------------------------------------

def nature_group(nature) -> str:
    if nature == "Renta Variable":
        return "equity"
    if nature in ("Renta Fija Flexible", "Renta Fija Corto Plazo", "Monetario"):
        return "fixed_income"
    return "mixed_alt"


def split_families(rows: list[dict], seed: str = SEED) -> list[dict]:
    """rows: {family_id, tier, nature_group, ...}. Within each stratum (tier x nature group), sorted by sha256(seed:family_id), positions 3, 6, ... are
    HOLDOUT, the rest CALIBRATION. Returns the rows, each with `stratum` and `split`, ordered by stratum and position."""
    out = []
    by = {}
    for r in rows:
        by.setdefault(f"{r['tier']}|{r['nature_group']}", []).append(r)
    for stratum in sorted(by):
        ranked = sorted(by[stratum], key=lambda r: hashlib.sha256(f"{seed}:{r['family_id']}".encode("utf-8")).hexdigest())
        for pos, r in enumerate(ranked, start=1):
            out.append({**r, "stratum": stratum, "split": "HOLDOUT" if pos % HOLDOUT_EVERY == 0 else "CALIBRATION"})
    return out


def population_csv(rows: list[dict]) -> bytes:
    buf = io.StringIO(newline="")
    w = csv.DictWriter(buf, fieldnames=POP_COLS, lineterminator="\n")
    w.writeheader()
    for r in rows:
        w.writerow({c: ("" if r.get(c) is None else r[c]) for c in POP_COLS})
    return buf.getvalue().encode("utf-8")


def ols_shares(y: np.ndarray, X: np.ndarray, h: str | None = None) -> dict:
    """y on [1, x_USD, x_GBP, x_JPY, x_CHF]. w_X = 1[X = h] - beta_X; s_EUR = 1 - sum w; se from the coefficient covariance; residual sd."""
    n, k = len(y), X.shape[1] + 1
    if n < MIN_MONTHS:
        return {"n": int(n)}
    A = np.column_stack([np.ones(n), X])
    coef, *_ = np.linalg.lstsq(A, y, rcond=None)
    resid = y - A @ coef
    cov = (resid @ resid / (n - k)) * np.linalg.pinv(A.T @ A)
    b, cb = coef[1:], cov[1:, 1:]
    shares, ses = {}, {}
    for i, c in enumerate(FACTORS):
        shares[c] = float((1.0 if c == h else 0.0) - b[i])
        ses[c] = float(np.sqrt(cb[i, i]))
    one = np.ones(len(FACTORS))
    shares["EUR"] = float(1.0 - sum(shares[c] for c in FACTORS))
    ses["EUR"] = float(np.sqrt(one @ cb @ one))
    return {"n": int(n), "shares": shares, "se": ses, "resid_sd": float(resid.std(ddof=k))}


def label(fit: dict, tier: str) -> tuple[str, str | None]:
    """(label, top) by the pre-registered rule."""
    if "shares" not in fit:
        return NOT_TESTABLE, None
    s, se = fit["shares"], fit["se"]
    top = max(s, key=lambda c: (s[c], c))
    lo, hi = s[top] - Z90 * se[top], s[top] + Z90 * se[top]
    resid_ok = tier != "P" or fit["resid_sd"] <= RESID_MAX
    if lo >= D and resid_ok:
        return top, top
    if hi < D:
        return MCY, top
    return UNDECIDABLE, top


def tier_s_gate(pairs: list[tuple[str, str, str]]) -> dict:
    """pairs: (nature_group, tier-P label, tier-S label on U) for the Tier-P CALIBRATION families. {group: {n, agree, rate, admitted}}."""
    res = {}
    for g in ("equity", "fixed_income", "mixed_alt"):
        both = [(p, s) for gg, p, s in pairs if gg == g and DECIDED(p) and DECIDED(s)]
        agree = sum(p == s for p, s in both)
        rate = agree / len(both) if both else None
        res[g] = {"n": len(both), "agree": agree, "rate": None if rate is None else round(rate, 4),
                  "admitted": bool(len(both) >= GATE_MIN_N and rate is not None and rate >= GATE_AGREE)}
    return res


def frame_xy(u: pd.DataFrame, u_ccy: str, h: pd.DataFrame | None = None, h_ccy: str | None = None) -> tuple[np.ndarray, np.ndarray]:
    """y (d for a pair, EURview(U) alone) and X (the four x) on the months both have, inside the window."""
    y = fla.eur_view(u, u_ccy)
    if h is not None:
        y = y - fla.eur_view(h, h_ccy)
    x = u.set_index("period")[["x_" + c for c in FACTORS]]
    j = pd.concat([y.rename("y"), x], axis=1).dropna()
    j = j[(j.index >= pd.Period(WINDOW_FIRST, "M")) & (j.index <= pd.Period(WINDOW_LAST, "M"))]
    return j["y"].to_numpy(dtype=float), j[["x_" + c for c in FACTORS]].to_numpy(dtype=float)


# ---------------------------------------------------------------------------------------------------------------------
# DB part (read-only)
# ---------------------------------------------------------------------------------------------------------------------

_SQL_CLASSES = """
SELECT m.isin, m.fund_name, m.fund_currency, m.hedging_policy, m.fund_family_id, m.fund_nature
FROM fund_master m
WHERE m.fund_family_id IS NOT NULL
  AND NOT EXISTS (SELECT 1 FROM fund_kiid_metadata k WHERE k.isin = m.isin AND k.kiid_status = 'WRONG_DOC')"""
_SQL_MONTHS = """SELECT isin, date_trunc('month', date)::date AS m FROM fund_nav_monthly
                 WHERE nav > 0 AND date >= %s AND date < %s GROUP BY isin, date_trunc('month', date)"""
_SQL_NAV = "SELECT isin, date, nav FROM fund_nav_monthly WHERE isin = ANY(%s) AND nav > 0 AND date >= %s AND date < %s ORDER BY isin, date"


def _window_bounds(lookback: int = 0):
    first = pd.Period(WINDOW_FIRST, "M") - lookback
    return first.start_time.date(), (pd.Period(WINDOW_LAST, "M") + 1).start_time.date()


def _ro_conn():
    from shared.db import get_connection
    conn = get_connection()
    conn.execute("SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY")
    conn.commit()
    return conn


def build_population(conn) -> list[dict]:
    """NAV dates only: no value is read."""
    from core.classify_utils import detect_hedged_class_currency_from_name as hedge_token
    cls = pd.DataFrame(conn.execute(_SQL_CLASSES).fetchall(), columns=["isin", "name", "ccy", "hp", "family", "nature"])
    months = {}
    for isin, m in conn.execute(_SQL_MONTHS, _window_bounds()).fetchall():
        months.setdefault(isin, set()).add(m)
    cls["months"] = cls["isin"].map(lambda i: len(months.get(i, ())))
    cls = cls[(cls["months"] >= MIN_MONTHS) & cls["ccy"].isin(FX_CCY)]
    cls["token"] = cls["name"].map(hedge_token)
    rows = []
    for fam, g in cls.groupby("family"):
        U = g[(g["hp"] == "Unhedged") & g["token"].isna()].sort_values(["months", "isin"], ascending=[False, True])
        if U.empty:
            continue
        u = U.iloc[0]
        H = g[(g["hp"] == "Hedged") & (g["token"] == g["ccy"])].copy()
        row = {"family_id": fam, "nature_group": nature_group(u["nature"]), "u_isin": u["isin"], "u_ccy": u["ccy"], "h_isin": None, "h_ccy": None}
        if not H.empty:
            H["overlap"] = H["isin"].map(lambda i: len(months.get(i, set()) & months.get(u["isin"], set())))
            h = H.sort_values(["overlap", "isin"], ascending=[False, True]).iloc[0]
            row.update(tier="P", h_isin=h["isin"], h_ccy=h["ccy"])
        else:
            row["tier"] = "S"
        rows.append(row)
    return split_families(rows)


def _rates(conn):
    from shared import config as _cfg
    daily = fla._load_series(conn, _cfg.EUR_FX_DAILY_INDICATOR)
    eom = fla._load_series(conn, _cfg.EUR_FX_MONTHLY_INDICATOR)
    return {c: daily.get(c, eom.get(c)) for c in FACTORS}


def compute_truth(pop: list[dict], rets: dict) -> tuple[list[dict], dict]:
    recs = []
    for r in pop:
        u = rets.get(r["u_isin"])
        rec = {k: r[k] for k in POP_COLS}
        fit_s = ols_shares(*frame_xy(u, r["u_ccy"])) if u is not None else {"n": 0}
        lab_s, top_s = label(fit_s, "S")
        rec.update(s_label=lab_s, s_n=fit_s["n"], s_fit=fit_s)
        if r["tier"] == "P":
            h = rets.get(r["h_isin"])
            fit_p = ols_shares(*frame_xy(u, r["u_ccy"], h, r["h_ccy"]), h=r["h_ccy"]) if (u is not None and h is not None) else {"n": 0}
            lab_p, _ = label(fit_p, "P")
            rec.update(p_label=lab_p, p_n=fit_p["n"], p_fit=fit_p)
        recs.append(rec)
    gate = tier_s_gate([(x["nature_group"], x["p_label"], x["s_label"]) for x in recs if x["tier"] == "P" and x["split"] == "CALIBRATION"])
    for x in recs:
        if x["tier"] == "P":
            x["truth"] = x["p_label"]
        else:
            x["truth"] = x["s_label"] if gate[x["nature_group"]]["admitted"] else "EXCLUDED (gate)"
    return recs, gate


def _truth_csv(recs: list[dict]) -> bytes:
    cols = POP_COLS + ["truth", "p_label", "p_n", "p_resid_sd"] + [f"p_s_{c}" for c in ("EUR",) + tuple(FACTORS)] + [f"p_se_{c}" for c in ("EUR",) + tuple(FACTORS)] + \
           ["s_label", "s_n", "s_resid_sd"] + [f"s_s_{c}" for c in ("EUR",) + tuple(FACTORS)] + [f"s_se_{c}" for c in ("EUR",) + tuple(FACTORS)]
    buf = io.StringIO(newline="")
    w = csv.DictWriter(buf, fieldnames=cols, lineterminator="\n")
    w.writeheader()
    for x in recs:
        row = {c: x.get(c) for c in POP_COLS + ["truth", "p_label", "p_n", "s_label", "s_n"]}
        for t in ("p", "s"):
            f = x.get(f"{t}_fit") or {}
            row[f"{t}_resid_sd"] = None if "resid_sd" not in f else round(f["resid_sd"], 5)
            for c in ("EUR",) + tuple(FACTORS):
                row[f"{t}_s_{c}"] = None if "shares" not in f else round(f["shares"][c], 4)
                row[f"{t}_se_{c}"] = None if "se" not in f else round(f["se"][c], 4)
        w.writerow({k: ("" if v is None else v) for k, v in row.items()})
    return buf.getvalue().encode("utf-8")


EDITION_DIFF_TV = 0.20              # option A check: two breakdowns "differ" when their total-variation distance is >= 0.20


def edition_shares(m: dict | None) -> dict | None:
    """A measured currency edition (source_m1.CURRENCY_SPEC) -> {ISO or UNKNOWN: share}, or None when unusable (the M1 validity + known-share rule)."""
    from core import source_m1 as m1
    if not m or not m.get("valid"):
        return None
    sh = dict(m.get("shares") or {})
    if sum(v for k, v in sh.items() if k != "UNKNOWN") < m1.ACY_MIN_KNOWN_SHARE:
        return None
    return sh


def total_variation(a: dict, b: dict) -> float:
    keys = set(a) | set(b)
    return 0.5 * sum(abs(a.get(k, 0.0) - b.get(k, 0.0)) for k in keys)


def edition_label(sh: dict) -> tuple[str, str, float]:
    """The truth's own rule on a breakdown (option A): single currency if the top known share >= D, else MCY. (label, top, top share)."""
    known = {k: v for k, v in sh.items() if k != "UNKNOWN"}
    top = max(known, key=lambda k: (known[k], k))
    return (top if known[top] >= D else MCY), top, float(known[top])


def check_editions(conn) -> dict:
    """Option A check (owner 2026-12-08): on the sealed Tier-P families, does a hedged class print a different breakdown from its unhedged sibling, and
    does the unhedged class's breakdown agree with the pair-measured mix of the look-through (spread) pairs."""
    from core import source_m1 as m1
    pop = [dict(r) for r in csv.DictReader(io.StringIO((OUT_DIR / "population.csv").read_text(encoding="utf-8")))]
    truth = {r["family_id"]: r for r in csv.DictReader(io.StringIO((OUT_DIR / "truth.csv").read_text(encoding="utf-8")))}
    P = [r for r in pop if r["tier"] == "P"]
    ctx = m1.load_fx_context(conn, [r["u_isin"] for r in P] + [r["h_isin"] for r in P])["currency"]
    recs = []
    for r in P:
        su, sh = edition_shares(ctx.get(r["u_isin"])), edition_shares(ctx.get(r["h_isin"]))
        t = truth[r["family_id"]]
        pair = {c: float(t[f"p_s_{c}"]) for c in ("EUR",) + tuple(FACTORS) if t.get(f"p_s_{c}") not in (None, "")}
        rec = {"family_id": r["family_id"], "u": r["u_isin"], "h": r["h_isin"], "h_ccy": r["h_ccy"], "pair_truth": t["truth"],
               "spread": bool(pair) and t["truth"] in ("EUR", "MCY", "UNDECIDABLE") + tuple(FACTORS) and max(pair.values()) < 0.95,
               "u_edition": su is not None, "h_edition": sh is not None}
        if su:
            rec["u_label"], rec["u_top"], rec["u_top_share"] = edition_label(su)
            if pair:
                rec["u_vs_pair_tv"] = round(total_variation({k: v for k, v in su.items() if k in pair}, pair), 4)
        if sh:
            rec["h_label"], rec["h_top"], rec["h_top_share"] = edition_label(sh)
            rec["h_top_is_class_ccy"] = rec["h_top"] == r["h_ccy"]
        if su and sh:
            rec["tv"] = round(total_variation(su, sh), 4)
            rec["differ"] = rec["tv"] >= EDITION_DIFF_TV
        recs.append(rec)
    both = [x for x in recs if "tv" in x]
    spread = [x for x in recs if x["spread"]]
    return {"pair_families": len(recs), "with_both_editions": len(both),
            "differ": sum(x["differ"] for x in both), "same_label": sum(x["u_label"] == x["h_label"] for x in both),
            "h_top_is_class_ccy": sum(x["h_top_is_class_ccy"] for x in both),
            "tv_quantiles": {q: round(float(np.quantile([x["tv"] for x in both], q)), 4) for q in (0.1, 0.25, 0.5, 0.75, 0.9)} if both else None,
            "spread_pairs": [{k: x.get(k) for k in ("family_id", "u", "pair_truth", "u_label", "u_top", "u_top_share", "u_vs_pair_tv", "h_label", "tv")} for x in spread],
            "records": recs}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("seal")
    sub.add_parser("editions", help="option A check on the Tier-P families (read-only; writes editions_check.json)")
    rp = sub.add_parser("run")
    rp.add_argument("--expect-sha256", required=True)
    args = ap.parse_args(argv)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    pop_path = OUT_DIR / "population.csv"

    if args.cmd == "seal":
        if pop_path.exists():
            print(f"refused: {pop_path} exists (sealed once; never redrawn)")
            return 2
        conn = _ro_conn()
        try:
            pop = build_population(conn)
        finally:
            conn.close()
        data = population_csv(pop)
        pop_path.write_bytes(data)
        c = Counter((r["stratum"], r["split"]) for r in pop)
        print(json.dumps({"families": len(pop), "by_stratum_split": {f"{k[0]}|{k[1]}": v for k, v in sorted(c.items())}}, indent=1))
        print(f"sha256 {hashlib.sha256(data).hexdigest()}  {pop_path}")
        return 0

    if args.cmd == "editions":
        conn = _ro_conn()
        try:
            res = check_editions(conn)
        finally:
            conn.close()
        (OUT_DIR / "editions_check.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
        print(json.dumps({k: v for k, v in res.items() if k != "records"}, indent=1))
        return 0

    data = pop_path.read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    if sha != args.expect_sha256.lower():
        print(f"refused: population.csv hashes to {sha}, not the sealed {args.expect_sha256}")
        return 2
    pop = [dict(r) for r in csv.DictReader(io.StringIO(data.decode("utf-8")))]
    for r in pop:
        r["h_isin"] = r["h_isin"] or None
        r["h_ccy"] = r["h_ccy"] or None
    isins = sorted({r["u_isin"] for r in pop} | {r["h_isin"] for r in pop if r["h_isin"]})
    conn = _ro_conn()
    try:
        rates = _rates(conn)
        nav = pd.DataFrame(conn.execute(_SQL_NAV, (isins, *_window_bounds(lookback=1))).fetchall(), columns=["isin", "date", "nav"])
    finally:
        conn.close()
    nav["date"] = pd.to_datetime(nav["date"])
    rets = fla._ret_frames(nav, rates, set(isins))
    recs, gate = compute_truth(pop, rets)
    (OUT_DIR / "truth.csv").write_bytes(_truth_csv(recs))
    summ = {"population_sha256": sha, "families": len(recs), "gate": gate,
            "truth_by_tier_split": {f"{t}|{s}": dict(Counter(x["truth"] for x in recs if x["tier"] == t and x["split"] == s).most_common())
                                    for t in ("P", "S") for s in ("CALIBRATION", "HOLDOUT")},
            "tier_p_by_group": {g: dict(Counter(x["p_label"] for x in recs if x["tier"] == "P" and x["nature_group"] == g).most_common())
                                for g in ("equity", "fixed_income", "mixed_alt")}}
    (OUT_DIR / "truth_summary.json").write_text(json.dumps(summ, indent=1), encoding="utf-8")
    print(json.dumps(summ, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
