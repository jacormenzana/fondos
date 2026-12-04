# -*- coding: utf-8 -*-
"""Plan B4 (FND-0471 log 3233): which currency a fund's stored NAV values are really in, how old the FX rate the EUR view applies is, and whether the
ECB rate series carry outliers. READ-ONLY (a read-only session); writes a Markdown + JSON report and nothing else.

    python scripts/audit/nav/fx_label_audit.py [--out-dir DIR] [--isin ISIN ...] [--probe-source]

Why: `fund_nav_monthly.nav_currency` is not a fact from the source. The chart endpoint is asked for no currency (it returns the class's base currency) and the
loader copies `fund_master.fund_currency` AT WRITE TIME into the label; a delta update rewrites only the newest months. So when P1 changes `fund_currency`
(FND-0243 step 2, 2026-10-09), the old rows keep the old label. The label cannot say which currency the values are in; the values can:

C1  Currency of the values, for each fund whose rows carry a currency other than `fund_currency` (or the funds named with --isin). Evidence, each
    independent of the stale label:
      name     the class currency in the name (classify_utils.detect_share_class_currency_from_name: suffix, else hedged-class token);
      kid      `fund_master.kid_currency` (the KID's own statement);
      returns  UNHEDGED classes only: under hypothesis C the fund's EUR-view monthly return is dlog(nav) - dlog(C per EUR); an unhedged sibling of the
               same family with an undisputed currency has (almost) the same EUR view, so the hypothesis with the smaller tracking deviation wins when
               it is at most half the runner-up's. A HEDGED class is not identifiable from returns: an EUR-hedged class quoted in EUR and a USD class
               quoted in USD have the same raw series by construction (both earn the asset's local return), so for it the script only reports the
               closest raw-vs-raw sibling deviation (consistent with a hedged class or not);
      source   with --probe-source, for the funds still NOT TESTABLE: the source's own class currency (security_details <Currency>), counted only when
               the security id it returns is the `nav_sources.source_id` the stored series was downloaded from (read-only HTTP, owner authorisation
               2026-12-04, nothing written).
    The values' currency is DETERMINED when at least two pieces of evidence agree and none disagrees; otherwise NOT TESTABLE (a disagreement is named).
    Then the EUR view is CORRECT (values currency = fund_currency: the stale label is cosmetic), WRONG (it converts from another currency: a CONFIRMED
    defect) or EXCLUDED (fund_currency NULL: the fund leaves EUR scoring by owner decision D3; no conversion error, a coverage gap).
C2  Rate age. For every non-EUR NAV date (monthly and daily panels) the age of the ECB rate the EUR view applies (shared.eur_nav: latest rate on or before
    the date, dropped beyond FX_MAX_GAP_DAYS), by currency; month-end rows priced off an earlier day; funds excluded because the currency has no rates.
C3  Rate outliers. Per currency on the ECB daily series: one-day moves beyond max(4 %, 10 x MAD), moves that revert the next day, gaps in the calendar,
    the end-of-period monthly series against the last daily rate of the month, and the ECB monthly average against FRED's (an independent source:
    USD, GBP via USD, JPY via USD; none for CHF).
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

from shared import config as _cfg                                                          # noqa: E402

NON_EUR = tuple(_cfg.EUR_FX_CURRENCIES)
ALL_CCY = ("EUR",) + NON_EUR
SIBLING_MIN_MONTHS = 24
SIBLING_MAX_RATIO = 0.5        # winner's tracking deviation <= half the runner-up's
SPIKE_MIN_ABS = 0.04
SPIKE_MAD_K = 10.0
REVERT_MIN_ABS = 0.02
GAP_MAX_DAYS = 5               # TARGET closures (Good Friday .. Easter Monday) are 4 days
EOM_REL_TOL = 1e-6
PROBE_ATTEMPTS = 3
PROBE_PAUSE_S = 3.0
FRED_REL_TOL = 0.01           # FRED (noon buying rates, NY) vs ECB (14:15 CET) monthly averages differ by a few bp


# ----------------------------------------------------------------------------------------------------------------
# Pure parts (tested in proyecto2/tests/utils/test_fx_label_audit_b4.py)
# ----------------------------------------------------------------------------------------------------------------

def monthly_last(df: pd.DataFrame) -> pd.DataFrame:
    """frame[date, nav] -> the last row of each calendar month, with its own date kept (the rate is read at that date)."""
    d = df.assign(date=pd.to_datetime(df["date"])).sort_values("date")
    return d.groupby(d["date"].dt.to_period("M"), sort=True).tail(1).reset_index(drop=True)


def rate_at(dates: pd.Series, fx: pd.DataFrame, max_gap_days: int | None = None) -> pd.DataFrame:
    """For each date: the latest rate on or before it (shared.eur_nav's rule) and its age in days. NaN rate beyond max_gap_days."""
    left = pd.DataFrame({"_d": pd.to_datetime(dates)}).reset_index().sort_values("_d")
    r = fx.rename(columns={"date": "_rd"}).sort_values("_rd")
    m = pd.merge_asof(left, r, left_on="_d", right_on="_rd", direction="backward")
    m["age"] = (m["_d"] - m["_rd"]).dt.days
    if max_gap_days is not None:
        m.loc[m["age"] > max_gap_days, "rate"] = np.nan
    return m.sort_values("index").set_index("index")[["rate", "age"]]


def log_returns(nav: pd.DataFrame, rates: dict, ccys) -> pd.DataFrame:
    """Monthly frame: r_raw = dlog(nav) and x_X = dlog(rate X per EUR) at the same dates, consecutive calendar months only."""
    m = monthly_last(nav)
    out = pd.DataFrame({"period": m["date"].dt.to_period("M"), "lnav": np.log(m["nav"].astype(float))})
    for c in ccys:
        if c == "EUR":
            continue
        out["l_" + c] = np.log(rate_at(m["date"], rates[c])["rate"].to_numpy(dtype=float))
    ordinal = m["date"].dt.year * 12 + m["date"].dt.month              # calendar-month ordinal (no Period arithmetic)
    consecutive = ordinal.diff() == 1
    res = pd.DataFrame({"period": out["period"], "r_raw": out["lnav"].diff()})
    for c in ccys:
        if c != "EUR":
            res["x_" + c] = out["l_" + c].diff()
    return res[consecutive.to_numpy()].dropna().reset_index(drop=True)


def eur_view(ret: pd.DataFrame, c: str) -> pd.Series:
    """Monthly EUR-view log return of a series quoted in c."""
    return ret.set_index("period")["r_raw"] - (0.0 if c == "EUR" else ret.set_index("period")["x_" + c])


def sibling_verdict(fund_ret: pd.DataFrame, candidates, siblings: list) -> dict:
    """siblings: [(isin, ccy, ret_frame)] of the same hedge status and an undisputed currency. Per hypothesis, the smallest tracking deviation (monthly sd
    of the EUR-view difference) over the siblings with >= SIBLING_MIN_MONTHS common months; a winner when it is <= SIBLING_MAX_RATIO of the runner-up."""
    best = {}
    for c in candidates:
        fe = eur_view(fund_ret, c)
        for isin, sc, sret in siblings:
            se = eur_view(sret, sc)
            d = (fe - se).dropna()
            if len(d) < SIBLING_MIN_MONTHS:
                continue
            te = float(d.std(ddof=1))
            if c not in best or te < best[c][0]:
                best[c] = (te, isin, len(d))
    if not best:
        return {"winner": None, "best": {}}
    ranked = sorted(best, key=lambda k: best[k][0])
    clear = len(ranked) == 1 or best[ranked[0]][0] <= SIBLING_MAX_RATIO * best[ranked[1]][0]
    return {"winner": ranked[0] if (clear and len(ranked) > 1) else None,
            "best": {c: {"te_monthly": round(v[0], 5), "sibling": v[1], "months": v[2]} for c, v in best.items()}}


def decide(evidence: dict) -> tuple[str | None, str]:
    """evidence {source name: currency or None} -> (the values' currency, how). Two agreeing pieces and no disagreement, else None.
    The 'source' piece (present only when the probed security IS the one the stored series was downloaded from) states the series' own currency: it
    decides alone, or against at most one dissenting piece that its side outnumbers; the dissent is named."""
    got = {k: v for k, v in evidence.items() if v}
    distinct = set(got.values())
    if "source" in got:
        agree = sorted(k for k, v in got.items() if v == got["source"])
        dissent = sorted(f"{k}={v}" for k, v in got.items() if v != got["source"])
        if len(dissent) <= 1 and len(agree) > len(dissent):
            how = "+".join(agree) + (" (source only, id match)" if len(agree) == 1 else "")
            return got["source"], how + (f"; dissent {dissent[0]}" if dissent else "")
    if len(distinct) > 1:
        return None, "CONFLICT " + ", ".join(f"{k}={v}" for k, v in sorted(got.items()))
    if len(got) >= 2:
        return distinct.pop(), "+".join(sorted(got))
    return None, ("only " + ", ".join(f"{k}={v}" for k, v in got.items())) if got else "no evidence"


def conversion_verdict(values_ccy: str | None, fund_ccy: str | None) -> str:
    if fund_ccy is None:
        return "EXCLUDED"
    if values_ccy is None:
        return "NOT TESTABLE"
    return "CORRECT" if values_ccy == fund_ccy else "WRONG"


def ann_return(r: pd.Series) -> float:
    """Annualised return of monthly log returns (calendar months: consecutive rows only reach here)."""
    return float(np.expm1(r.sum() * 12.0 / len(r))) if len(r) else float("nan")


def rate_outliers(fx: pd.DataFrame) -> dict:
    """One currency's daily series: spikes, one-day reversals, calendar gaps."""
    d = fx.sort_values("date").reset_index(drop=True)
    lr = np.log(d["rate"].astype(float)).diff()
    mad = float((lr - lr.median()).abs().median())
    thr = max(SPIKE_MIN_ABS, SPIKE_MAD_K * 1.4826 * mad)
    spikes = d.loc[lr.abs() > thr, "date"]
    nxt = lr.shift(-1)
    revert = d.loc[(lr.abs() > REVERT_MIN_ABS) & (nxt.abs() > REVERT_MIN_ABS) & (np.sign(lr) != np.sign(nxt)), "date"]
    gaps = d["date"].diff().dt.days
    gap_rows = d.loc[gaps > GAP_MAX_DAYS, "date"]
    return {"rows": int(len(d)), "first": str(d["date"].min().date()), "last": str(d["date"].max().date()), "threshold": round(thr, 4),
            "max_abs_move": round(float(lr.abs().max()), 4), "spikes": [str(x.date()) for x in spikes],
            "reversals": [str(x.date()) for x in revert],
            "gaps": [(str(d["date"][i - 1].date()), str(d["date"][i].date()), int(gaps[i])) for i in gap_rows.index]}


def eom_vs_daily(daily: pd.DataFrame, eom: pd.DataFrame) -> list:
    """Months where the end-of-period monthly rate differs from the last daily rate of the month (relative > EOM_REL_TOL)."""
    last = daily.assign(p=daily["date"].dt.to_period("M")).sort_values("date").groupby("p").tail(1).set_index("p")["rate"]
    e = eom.assign(p=eom["date"].dt.to_period("M")).set_index("p")["rate"]
    j = pd.concat([last.rename("d"), e.rename("e")], axis=1).dropna()
    rel = (j["e"] / j["d"] - 1).abs()
    return [(str(p), float(j.at[p, "d"]), float(j.at[p, "e"])) for p in rel[rel > EOM_REL_TOL].index]


def vs_fred(daily: pd.DataFrame, fred: pd.Series) -> dict:
    """ECB monthly average (from the daily series) against FRED's monthly average in the same units; months beyond FRED_REL_TOL."""
    avg = daily.assign(p=daily["date"].dt.to_period("M")).groupby("p")["rate"].mean()
    f = fred.copy()
    f.index = pd.to_datetime(f.index).to_period("M")
    j = pd.concat([avg.rename("ecb"), f.rename("fred")], axis=1).dropna()
    rel = (j["fred"] / j["ecb"] - 1)
    bad = rel[rel.abs() > FRED_REL_TOL]
    return {"months": int(len(j)), "median_abs_rel": round(float(rel.abs().median()), 5) if len(j) else None,
            "max_abs_rel": round(float(rel.abs().max()), 5) if len(j) else None, "beyond_tol": [(str(p), round(float(v), 4)) for p, v in bad.items()]}


# ----------------------------------------------------------------------------------------------------------------
# DB part (read-only)
# ----------------------------------------------------------------------------------------------------------------

_SQL_MISMATCH = """SELECT DISTINCT n.isin FROM fund_nav_monthly n JOIN fund_master fm ON fm.isin = n.isin
                   WHERE n.nav_currency IS NOT NULL AND n.nav_currency IS DISTINCT FROM fm.fund_currency"""


def mismatched_isins(conn):
    """The funds whose NAV rows carry another currency label than fund_master.fund_currency (shared with fx_hedge_audit)."""
    return sorted(r[0] for r in conn.execute(_SQL_MISMATCH).fetchall())


_SQL_FUNDS = """SELECT isin, fund_name, fund_currency, kid_currency, asset_currency, hedging_policy, fund_family_id, in_current_universe
                FROM fund_master"""
_SQL_LABELS = """SELECT isin, COALESCE(nav_currency, 'NULL') AS c, COUNT(*) AS n, MIN(date) AS first, MAX(date) AS last
                 FROM fund_nav_monthly WHERE isin = ANY(%s) GROUP BY 1, 2 ORDER BY 1, 4"""
_SQL_NAV = "SELECT isin, date, nav FROM fund_nav_monthly WHERE isin = ANY(%s) AND nav > 0 ORDER BY isin, date"
_SQL_HELD = """SELECT w.isin, ps.scenario_id, ps.status FROM portfolio_weights w JOIN portfolio_scenarios ps ON ps.scenario_id = w.scenario_id
               WHERE w.isin = ANY(%s) AND (ps.status = 'PRODUCTION' OR ps.scenario_id = %s)"""
_SQL_LATEST_DRAFT = "SELECT scenario_id FROM portfolio_scenarios WHERE status = 'DRAFT' ORDER BY created_at DESC LIMIT 1"
_SQL_NAV_DATES_MONTHLY = """SELECT fm.fund_currency AS ccy, n.date, COUNT(*) AS rows FROM fund_nav_monthly n JOIN fund_master fm ON fm.isin = n.isin
                            WHERE fm.fund_currency <> 'EUR' GROUP BY 1, 2"""
_SQL_NAV_DATES_DAILY = """SELECT fm.fund_currency AS ccy, n.date, COUNT(*) AS rows FROM fund_nav_daily n JOIN fund_master fm ON fm.isin = n.isin
                          WHERE fm.fund_currency <> 'EUR' GROUP BY 1, 2"""
_SQL_NO_FX = """SELECT COALESCE(fund_currency, 'NULL') AS ccy, COUNT(*) FROM fund_master WHERE in_current_universe = 1
                AND (fund_currency IS NULL OR fund_currency <> ALL(%s)) GROUP BY 1 ORDER BY 2 DESC"""
_SQL_SOURCE_ID = "SELECT isin, source_id FROM nav_sources WHERE isin = ANY(%s)"
_SQL_FRED = "SELECT indicator, date, value FROM series_macro WHERE indicator IN ('fx_usd_eur', 'fx_usd_gbp', 'fx_jpy_usd') AND value > 0 ORDER BY date"


def name_ccy(name) -> str | None:
    from proyecto1.core.classify_utils import detect_share_class_currency_from_name
    return detect_share_class_currency_from_name(name)


def is_hedged(row) -> bool:
    from proyecto1.core.classify_utils import detect_hedged_class_currency_from_name
    return bool(detect_hedged_class_currency_from_name(row["fund_name"])) or row["hedging_policy"] == "Hedged"


def raw_consistency(fund_ret: pd.DataFrame, siblings: list) -> dict | None:
    """The closest raw-vs-raw sibling (monthly sd of dlog(nav) differences): small for a hedged class quoted in the currency it is hedged to
    against a sibling quoted in the asset currency. Reported, never a currency decision."""
    best = None
    a = fund_ret.set_index("period")["r_raw"]
    for isin, sc, sret in siblings:
        d = (a - sret.set_index("period")["r_raw"]).dropna()
        if len(d) >= SIBLING_MIN_MONTHS and (best is None or d.std(ddof=1) < best["sd"]):
            best = {"sd": round(float(d.std(ddof=1)), 5), "sibling": isin, "sibling_ccy": sc, "months": int(len(d))}
    return best


def _ret_frames(nav: pd.DataFrame, rates: dict, isins) -> dict:
    out = {}
    for isin, g in nav[nav["isin"].isin(list(isins))].groupby("isin"):
        r = log_returns(g[["date", "nav"]], rates, ALL_CCY)
        if len(r):
            out[isin] = r
    return out


def audit_c1(conn, rates: dict, isins: list[str]) -> list[dict]:
    funds = pd.DataFrame(conn.execute(_SQL_FUNDS).fetchall(), columns=["isin", "fund_name", "fund_currency", "kid_currency", "asset_currency",
                                                                       "hedging_policy", "fund_family_id", "in_current_universe"]).set_index("isin")
    labels = pd.DataFrame(conn.execute(_SQL_LABELS, (isins,)).fetchall(), columns=["isin", "c", "n", "first", "last"])
    disputed = set(isins) | set(r[0] for r in conn.execute(_SQL_MISMATCH).fetchall())
    fams = funds.loc[isins, "fund_family_id"].dropna().unique().tolist()
    sib_isins = funds.index[funds["fund_family_id"].isin(fams) & ~funds.index.isin(list(disputed)) & funds["fund_currency"].isin(ALL_CCY)].tolist()
    nav = pd.DataFrame(conn.execute(_SQL_NAV, (list(set(isins) | set(sib_isins)),)).fetchall(), columns=["isin", "date", "nav"])
    nav["date"] = pd.to_datetime(nav["date"])
    rets = _ret_frames(nav, rates, set(isins) | set(sib_isins))
    draft = (conn.execute(_SQL_LATEST_DRAFT).fetchone() or [None])[0]
    held = {}
    for isin, sid, status in conn.execute(_SQL_HELD, (isins, draft)).fetchall():
        held.setdefault(isin, []).append(f"{status}:{sid}")
    source_ids = dict(conn.execute(_SQL_SOURCE_ID, (isins,)).fetchall())
    out = []
    for isin in isins:
        f = funds.loc[isin]
        lab = labels[labels["isin"] == isin]
        candidates = list(ALL_CCY) if f["fund_currency"] is None else \
            sorted((set(lab["c"]) - {"NULL"}) | {f["fund_currency"]}, key=lambda c: ALL_CCY.index(c) if c in ALL_CCY else 99)
        candidates = [c for c in candidates if c in ALL_CCY]
        hedged = is_hedged(f)
        ret = rets.get(isin)
        fam_sibs = [(s, funds.at[s, "fund_currency"], rets[s]) for s in sib_isins if funds.at[s, "fund_family_id"] == f["fund_family_id"] and s in rets]
        returns_ccy, sib, raw = None, {"winner": None, "best": {}}, None
        if ret is not None:
            if not hedged:
                sib = sibling_verdict(ret, candidates, [x for x in fam_sibs if not is_hedged(funds.loc[x[0]])])
                returns_ccy = sib["winner"]
            raw = raw_consistency(ret, fam_sibs)
        out.append({
            "isin": isin, "name": f["fund_name"], "fund_currency": f["fund_currency"], "hedged": hedged, "in_universe": int(f["in_current_universe"] or 0),
            "held": held.get(isin, []), "source_id": source_ids.get(isin),
            "labels": [(r.c, int(r.n), str(r.first), str(r.last)) for r in lab.itertuples()], "candidates": candidates,
            "n_months": 0 if ret is None else int(len(ret)), "siblings": sib, "raw_consistency": raw,
            "evidence": {"name": name_ccy(f["fund_name"]), "kid": f["kid_currency"] if f["kid_currency"] in ALL_CCY else None, "returns": returns_ccy},
            "ann_eur_by_hypothesis": {} if ret is None else {c: round(ann_return(eur_view(ret, c)), 4) for c in candidates}})
    return [finalize(r) for r in out]


def finalize(rec: dict) -> dict:
    """Apply decide() and conversion_verdict() to a C1 record (again after the source probe adds its evidence). Pure."""
    values_ccy, how = decide(rec["evidence"])
    return {**rec, "values_ccy": values_ccy, "how": how, "verdict": conversion_verdict(values_ccy, rec["fund_currency"])}


def audit_c2(conn, rates: dict) -> dict:
    from shared.eur_nav import FX_MAX_GAP_DAYS
    res = {}
    panels = (("fund_nav_monthly", conn.execute(_SQL_NAV_DATES_MONTHLY).fetchall()),
              ("fund_nav_daily", conn.execute(_SQL_NAV_DATES_DAILY).fetchall()))
    for table, rows in panels:
        d = pd.DataFrame(rows, columns=["ccy", "date", "rows"])
        d["date"] = pd.to_datetime(d["date"])
        per = {}
        for ccy, g in d.groupby("ccy"):
            if ccy not in rates:
                continue
            a = rate_at(g["date"].reset_index(drop=True), rates[ccy])
            g = g.reset_index(drop=True).assign(age=a["age"].to_numpy())
            w = g["rows"]
            month_end = g["date"].dt.is_month_end
            per[ccy] = {"rows": int(w.sum()), "age_p50": float(np.nanmedian(np.repeat(g["age"], w))) if w.sum() else None,
                        "age_max": float(g["age"].max()), "rows_age_gt3": int(w[g["age"] > 3].sum()),
                        "rows_dropped_gt_gap": int(w[(g["age"] > FX_MAX_GAP_DAYS) | g["age"].isna()].sum()),
                        "month_end_rows_age_gt3": int(w[month_end & (g["age"] > 3)].sum()),
                        "worst": [(str(r.date.date()), int(r.age), int(r.rows)) for r in g.nlargest(3, "age").itertuples()]}
        res[table] = per
    res["no_fx_in_universe"] = [tuple(r) for r in conn.execute(_SQL_NO_FX, (list(ALL_CCY),)).fetchall()]
    res["last_rate"] = {c: str(r["date"].max().date()) for c, r in rates.items()}
    return res


def audit_c3(conn, rates_daily: dict, rates_eom: dict) -> dict:
    res = {c: rate_outliers(rates_daily[c]) for c in rates_daily}
    for c in rates_eom:
        res[c]["eom_vs_last_daily"] = eom_vs_daily(rates_daily[c], rates_eom[c])
    fred = pd.DataFrame(conn.execute(_SQL_FRED).fetchall(), columns=["indicator", "date", "value"])
    fred["value"] = fred["value"].astype(float)
    usd_eur = fred[fred["indicator"] == "fx_usd_eur"].set_index("date")["value"]           # USD per EUR
    usd_gbp = fred[fred["indicator"] == "fx_usd_gbp"].set_index("date")["value"]           # USD per GBP
    if "USD" in rates_daily:
        res["USD"]["vs_fred"] = vs_fred(rates_daily["USD"], usd_eur)
    if "GBP" in rates_daily:
        res["GBP"]["vs_fred"] = vs_fred(rates_daily["GBP"], (usd_eur / usd_gbp).dropna())  # GBP per EUR
    jpy_usd = fred[fred["indicator"] == "fx_jpy_usd"].set_index("date")["value"]           # JPY per USD
    if "JPY" in rates_daily:
        res["JPY"]["vs_fred"] = vs_fred(rates_daily["JPY"], (jpy_usd * usd_eur).dropna())  # JPY per EUR
    if "CHF" in rates_daily:
        res["CHF"]["vs_fred"] = "no independent series loaded"
    return res


def _load_series(conn, indicator: str) -> dict:
    rows = conn.execute("SELECT geography, date, value FROM series_macro WHERE indicator = %s AND geography = ANY(%s) AND value > 0 ORDER BY 1, 2",
                        (indicator, list(NON_EUR))).fetchall()
    df = pd.DataFrame(rows, columns=["ccy", "date", "rate"])
    df["date"] = pd.to_datetime(df["date"])
    df["rate"] = df["rate"].astype(float)
    return {c: g[["date", "rate"]].reset_index(drop=True) for c, g in df.groupby("ccy")}


def probe_source(records: list[dict]) -> dict:
    """Read-only HTTP, one request per fund whose values' currency is still undetermined (owner authorisation 2026-12-04): the source's class
    currency and the security id it resolves the ISIN to. Writes nothing; a failure is reported, never raised."""
    import re
    import time
    import requests
    from proyecto2.src.discovery import nav_discovery as nd
    out = {}
    for rec in records:
        isin = rec["isin"]
        try:
            for attempt in range(PROBE_ATTEMPTS):              # the endpoint answers an occasional 500: one more try, then report it
                r = requests.get(nd._LT_RESOLVE_URL.format(isin=isin), params=nd._LT_RESOLVE_PARAMS, headers={"user-agent": nd._random_ua()}, timeout=15)
                if r.status_code == 200:
                    break
                time.sleep(PROBE_PAUSE_S)
            t = r.content.decode("utf-8", errors="replace")
            sid = re.search(r'<Security\s+id="([^"]+)"', t)
            ccy = re.search(r"<Currency>([A-Z]{3})</Currency>", t)
            nm = re.search(r"<Name>([^<]+)</Name>", t)
            out[isin] = {"status": r.status_code, "id": sid.group(1) if sid else None, "ccy": ccy.group(1) if ccy else None,
                         "name": nm.group(1) if nm else None, "id_match": bool(sid) and sid.group(1) == rec["source_id"]}
        except Exception as exc:
            out[isin] = {"error": str(exc)[:200]}
    return out


def apply_probe(records: list[dict], probe: dict) -> list[dict]:
    """Add the source's currency as evidence where the probed security is the one the series came from. Pure."""
    res = []
    for r in records:
        p = probe.get(r["isin"])
        if p and p.get("id_match") and p.get("ccy") in ALL_CCY:
            r = finalize({**r, "evidence": {**r["evidence"], "source": p["ccy"]}})
        res.append(r)
    return res


def _md(c1, c2, c3, probe) -> str:
    L = ["# Plan B4: FX label, rate age and rate outliers (read-only)", ""]
    L += ["## C1 Currency of the stored values", "",
          "| ISIN | name | fund_currency | labels | hedged | evidence | unhedged-sibling TE by hypothesis | closest raw sibling sd | values in | verdict | univ | held |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in c1:
        te = {c: v["te_monthly"] for c, v in r["siblings"].get("best", {}).items()}
        raw = r["raw_consistency"]
        L.append(f"| {r['isin']} | {r['name']} | {r['fund_currency']} | {'; '.join(f'{c}:{n}' for c, n, *_ in r['labels'])} | {'Y' if r['hedged'] else 'N'} | "
                 f"{ {k: v for k, v in r['evidence'].items() if v} } | {te or '-'} | {raw['sd'] if raw else '-'} | {r['values_ccy']} ({r['how']}) | "
                 f"**{r['verdict']}** | {r['in_universe']} | {', '.join(r['held']) or '-'} |")
    counts = pd.Series([r["verdict"] for r in c1]).value_counts().to_dict()
    L += ["", f"Verdicts: {counts}", ""]
    L += ["## C2 Rate age", "", "```", json.dumps(c2, indent=1, default=str), "```", ""]
    L += ["## C3 Rate outliers", "", "```", json.dumps(c3, indent=1, default=str), "```", ""]
    if probe:
        L += ["## Source probe (NOT TESTABLE funds)", "", "```", json.dumps(probe, indent=1), "```", ""]
    return "\n".join(L)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out-dir", default=str(_ROOT / "out" / "audit" / "b4_fx"))
    ap.add_argument("--isin", nargs="*", default=None, help="funds for C1 (default: every fund whose NAV rows carry another currency than fund_currency)")
    ap.add_argument("--probe-source", action="store_true", help="ask the source for the base currency of the funds C1 leaves NOT TESTABLE (read-only HTTP)")
    args = ap.parse_args(argv)

    from shared.db import get_connection
    conn = get_connection()
    conn.execute("SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY")
    conn.commit()
    try:
        daily = _load_series(conn, _cfg.EUR_FX_DAILY_INDICATOR)
        eom = _load_series(conn, _cfg.EUR_FX_MONTHLY_INDICATOR)
        rates = {c: daily.get(c, eom.get(c)) for c in NON_EUR}
        isins = args.isin or mismatched_isins(conn)
        c1 = audit_c1(conn, rates, isins)
        c2 = audit_c2(conn, rates)
        c3 = audit_c3(conn, daily, eom)
    finally:
        conn.close()
    probe = probe_source([r for r in c1 if r["verdict"] == "NOT TESTABLE"]) if args.probe_source else {}
    c1 = apply_probe(c1, probe)
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "fx_label_audit.json").write_text(json.dumps({"c1": c1, "c2": c2, "c3": c3, "probe": probe}, indent=1, default=str), encoding="utf-8")
    (out / "fx_label_audit.md").write_text(_md(c1, c2, c3, probe), encoding="utf-8")
    print(pd.Series([r["verdict"] for r in c1]).value_counts().to_string())
    print(f"report: {out / 'fx_label_audit.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
