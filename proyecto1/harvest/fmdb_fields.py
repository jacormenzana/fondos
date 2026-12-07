# -*- coding: utf-8 -*-
"""
fmdb_fields.py -- the other fields of DB's monthly factsheet (catalogue codSus FMDB), parsed from the stored text (FND-0476). Pure: no I/O.

Decision record: doc/analisis/P1/ANALISIS_CAMPOS_FICHA_DB.md (Phase A 2026-12-03 on the 2,942 stored texts; owner decisions of the same day).
Input: the two text layers of bronze.fund_factsheet_text (factsheet_text.stored_form):
  - the header (page 0) from pdfplumber's layout text, where each label shares its line with its value;
  - the statistics, the top 10 holdings and the five breakdowns from PyMuPDF's plain text of the statistics page, which keeps them in reading order.
Rules learned in Phase A:
  - the risk scale prints a light "3" in box 3 of every document (a template artefact) and the class's level in the dark box: the level is the
    printed digit that is not 3, else 3 (376 of 376 against the drawing of the dark box);
  - beta is printed with a % sign but is a plain coefficient (median 0.52): stored as printed, without the sign;
  - each breakdown row is a label line followed by a decimal-point percentage; the chart labels repeat every value in decimal-comma form and
    are skipped; at most ten rows are printed, so a section need not sum to 100 and is never normalised;
  - EN numbers use a comma as the thousands separator (AUM: 1,234.56789 (mill.) EUR);
  - the header dates (inception, OGC, AUM) are US order MM/DD/YYYY: the first number is never above 12 in the 2,942 texts, the second is in
    1,769 inception dates, and the AUM dates of copies downloaded on 2026-12-01 read 10/30/2026 and 11/09/2026;
  - an all-digit breakdown label is a code: the observed ISO numeric countries are mapped (classify_utils.normalize_factsheet_label), any
    other code keeps only its raw label.
Owner decisions (2026-12-03): the management fee is new data (P1's Management_Fee_Pct is the KID's ongoing-cost row); beta, alpha, TE and IR
are new data; Sharpe and maximum drawdown are stored, never audited against P2. Nothing here writes fund_master.
Audit pairs (kid_pairs, the rule of scripts/audit/p1/factsheet_fields_audit.py; the sync's NORM-021 line is retired, FND-0484): currency, share type,
horizon, OGC and risk level against the KIID values in fund_master, and the pure fee against the KID's cost row; volatility against P2 is
judged by the audit script only (P1 never reads P2).
"""
from __future__ import annotations

import re
from datetime import date
from typing import Optional

from proyecto1.core.classify_utils import normalize_factsheet_label

PARSER_VERSION = "fmdb_fields 2"   # 2: DB's 01/01/1901 placeholder is NULL
NUM = r"-?\d+(?:\.\d+)?"
_DATE = r"(\d{2}/\d{2}/\d{4})"
_AUM = r"(-?\d{1,3}(?:,\d{3})*(?:\.\d+)?|-?\d+(?:\.\d+)?)"

SECTIONS = {"Asset Allocation": "asset", "Geographic Breakdown": "geography", "Sector Breakdown": "sector",
            "Credit Quality": "credit", "Currency Breakdown": "currency"}
STATS = (("volatility", r"Volatility", 2), ("sharpe", r"Sharpe Ratio", 2), ("max_dd", r"Max\.\s*\n?\s*Drawdown", 2),
         ("correlation", r"Correlation", 1), ("beta", r"Beta", 1), ("alpha", r"Alpha", 1), ("te", r"T\.E\.", 1), ("info_ratio", r"Info Ratio", 1))
PROFILE_KEYS = ("share_type", "inception_date", "currency", "horizon_years", "risk_level", "db_risk_profile", "complexity", "mgmt_fee_pct",
                "ogc_pct", "ogc_date", "perf_fee_pct", "aum_date", "aum_fund_mill", "aum_fund_ccy", "aum_class_mill", "aum_class_ccy")
STAT_KEYS = ("volatility", "volatility_bench", "sharpe", "sharpe_bench", "max_dd", "max_dd_bench", "correlation", "beta", "alpha", "te", "info_ratio")

_VAL = re.compile(rf"^({NUM})%?$")
_COMMA_LINE = re.compile(r"^(?:-?\d+,\d+%\s*)+$")
_DOT_PCT = re.compile(rf"^({NUM})%$")


def _f(x) -> Optional[float]:
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


NO_DATE = "01/01/1901"   # DB prints it where the date is unknown (48 inception dates of 2,942 on 2026-12-03): NULL, never a date (P#10)


def _mdy(s: Optional[str]) -> Optional[str]:
    """MM/DD/YYYY (the EN template's US order) -> ISO date, None when not a real date or DB's NO_DATE placeholder. Pure."""
    if not s or s == NO_DATE:
        return None
    try:
        m, d, y = (int(p) for p in s.split("/"))
        return date(y, m, d).isoformat()
    except ValueError:
        return None


def _my(s: Optional[str]) -> Optional[str]:
    """MM/YYYY -> the first day of that month, ISO. Pure."""
    if not s:
        return None
    try:
        m, y = (int(p) for p in s.split("/"))
        return date(y, m, 1).isoformat()
    except ValueError:
        return None


def risk_level(digits: list) -> Optional[int]:
    """The class's level from the digits printed on the 1-7 scale: the one that is not 3, else 3; None when none or ambiguous. Pure."""
    if not digits:
        return None
    other = {d for d in digits if d != 3}
    if not other:
        return 3
    return other.pop() if len(other) == 1 else None


def parse_header(t: str) -> dict:
    """Page 0 (layout text) -> the PROFILE_KEYS that were found. Pure."""
    out: dict = {}
    m = re.search(r"ISIN\s+[A-Z]{2}[A-Z0-9]{9}\d\s+(.+?)\s+" + _DATE + r"\s+([A-Z]{3})\b", t)
    if m:
        out["share_type"], out["inception_date"], out["currency"] = m.group(1).strip(), _mdy(m.group(2)), m.group(3)
    m = re.search(r"THE INVESTMENT.*?\n(?:.*\n){0,2}?\s*(\d+(?:[.,]\d+)?)\s+(years?|months?)\b", t, re.I)
    if m:
        n = _f(m.group(1).replace(",", "."))
        out["horizon_years"] = n if m.group(2).lower().startswith("year") else (round(n / 12, 4) if n is not None else None)
    m = re.search(r"Low\s*([1-7](?:\s*[1-7]){0,6})\s*High", t) or \
        re.search(r"RISK LEVEL 1-7[^\n]*\n(?:[^\n]*\n){0,3}?\s*([1-7](?:\s+[1-7]){0,6})\s*$", t, re.M)
    if m:
        out["risk_level"] = risk_level([int(d) for d in re.findall(r"[1-7]", m.group(1))])
    m = re.search(r"AUM DATE\s+" + _DATE, t)
    if m:
        out["aum_date"] = _mdy(m.group(1))
    for key, label in (("fund", r"\bFUND"), ("class", r"\bCLASS")):
        m = re.search(label + r"\s+" + _AUM + r"\s+\(mill\.\)\s+([A-Z]{3})", t)
        if m:
            out[f"aum_{key}_mill"], out[f"aum_{key}_ccy"] = _f(m.group(1).replace(",", "")), m.group(2)
    m = re.search(rf"MANAGEMENT\s+(?:({NUM})%|-)", t)
    if m and m.group(1):
        out["mgmt_fee_pct"] = _f(m.group(1))
    m = re.search(rf"OGC\*\*\s+(?:\({_DATE[1:-1]}\)\s+)?(?:({NUM})%|-)", t)
    if m:
        dm = re.search(r"OGC\*\*\s+\(" + _DATE + r"\)", t)
        out["ogc_date"] = _mdy(dm.group(1)) if dm else None
        if m.group(1):
            out["ogc_pct"] = _f(m.group(1))
    m = re.search(rf"PERFORMANCE\*\*\*\s+({NUM})%", t)
    if m:
        out["perf_fee_pct"] = _f(m.group(1))
    m = re.search(r"RISK PROFILE\s+([A-Z][A-Z ]+?)\s*$", t, re.M)
    if m:
        out["db_risk_profile"] = m.group(1).strip()
    m = re.search(r"COMPLEXITY INDICATOR\s+(YES|NO)\b", t)
    if m:
        out["complexity"] = m.group(1)
    return out


def stats_page(fast: list) -> Optional[str]:
    """The PyMuPDF text of the page that carries the statistics (the first page naming STATISTICS), else None. Pure."""
    for p in fast or []:
        if "STATISTICS" in p:
            return p
    return None


def parse_stats(p: str) -> dict:
    """The 3-year statistics of the fund (and of its benchmark where printed) -> the STAT_KEYS that were found. Pure."""
    out: dict = {}
    text = "\n".join(ln.strip() for ln in p.split("\n"))
    for key, label, n in STATS:
        m = re.search(r"(?:^|\n)" + label + r"[ \n]", text)
        if not m:
            continue
        vals = []
        for ln in text[m.end():].split("\n")[: n + 1]:
            v = _VAL.match(ln.strip())
            if not v:
                break
            vals.append(_f(v.group(1)))
        if vals:
            out[key] = vals[0]
            if n == 2 and len(vals) > 1:
                out[key + "_bench"] = vals[1]
    return out


def parse_holdings(p: str) -> list:
    """The top 10 holdings [{rank, name, weight_pct}], only when their weights reconcile with the printed total (within 0.05). Pure."""
    m = re.search(r"TOP 10 HOLDINGS\n(.*?)\nTotal\s*\n(" + NUM + r")", p, re.S)
    if not m:
        return []
    body = [ln.strip() for ln in m.group(1).split("\n") if ln.strip()]
    rows, i = [], 0
    while i < len(body):
        mm = re.match(r"^(\d{1,2})\.(.+)$", body[i])
        if mm and i + 1 < len(body) and re.match(rf"^{NUM}$", body[i + 1]):
            rows.append({"rank": int(mm.group(1)), "name": mm.group(2).strip(), "weight_pct": _f(body[i + 1])})
            i += 2
        else:
            i += 1
    total = _f(m.group(2))
    if total is None or abs(sum(r["weight_pct"] for r in rows) - total) > 0.05:
        return []
    return rows


def parse_breakdowns(p: str) -> list:
    """The five breakdowns as long rows [{section, rank, label_raw, label, weight_pct, data_as_of}]. Pure."""
    found = sorted(((s, p.find("\n" + s + "\n")) for s in SECTIONS), key=lambda t: t[1])
    found = [(s, i) for s, i in found if i >= 0]
    rows = []
    for k, (s, i) in enumerate(found):
        end = found[k + 1][1] if k + 1 < len(found) else len(p)
        block = [ln.strip() for ln in p[i + len(s) + 2: end].split("\n")]
        m = re.match(r"Data to (\d{2}/\d{4})", block[0]) if block else None
        as_of, section, pend, rank = _my(m.group(1)) if m else None, SECTIONS[s], None, 0
        for ln in block:
            if not ln or ln.startswith("Data to") or ln.startswith("Source") or _COMMA_LINE.match(ln):
                continue
            v = _DOT_PCT.match(ln)
            if v and pend is not None:
                rank += 1
                rows.append({"section": section, "rank": rank, "label_raw": pend, "label": normalize_factsheet_label(section, pend),
                             "weight_pct": _f(v.group(1)), "data_as_of": as_of})
                pend = None
            elif not v:
                pend = ln if pend is None else pend + " " + ln
    return rows


def parse_fields(fast: list, layout: dict) -> dict:
    """One stored text -> {profile: PROFILE_KEYS + STAT_KEYS (None when not found), breakdowns, holdings}. Pure."""
    header = parse_header((layout or {}).get(0) or (layout or {}).get("0") or "")
    p = stats_page(fast)
    stats = parse_stats(p) if p else {}
    profile = {k: header.get(k) for k in PROFILE_KEYS}
    profile.update({k: stats.get(k) for k in STAT_KEYS})
    return {"profile": profile, "breakdowns": parse_breakdowns(p) if p else [], "holdings": parse_holdings(p) if p else []}


# --------------------------------------------------------------------------- audit pairs (P#9: a disagreement is reported, never an overwrite)

KID_PAIR_COLUMNS = ("fund_currency", "accumulation_policy", "recommended_holding_period", "ongoing_charge_recurrent", "srri", "management_fee_pct")
SHARE_TYPE_POLICY = {"ACCUMULATION": "Accumulation", "INCOME": "Distribution"}
OGC_TOL_PP, FEE_TOL_PP, HORIZON_TOL_Y = 0.20, 0.01, 0.01   # Phase A: OGC 98.3% agree within 0.20 pp; the rest are exact up to rounding
VOL_TOL_PP = 2.0                                            # Phase A: 73.4% of 3-year volatilities within 2 pp of P2 (different end dates and method)


def kid_pairs(p: dict, m: dict) -> dict:
    """One profile row against the fund_master row of its ISIN (KID_PAIR_COLUMNS) -> {pair: True agree | False disagree}; a pair with a
    side missing is left out. mgmt_fee: the factsheet's pure fee must not exceed fund_master.Management_Fee_Pct (the KID's ongoing-cost
    row, owner decision 1 of 2026-12-03). Pure."""
    out = {}
    if p.get("currency") and m.get("fund_currency"):
        out["currency"] = p["currency"] == str(m["fund_currency"]).strip()
    pol = SHARE_TYPE_POLICY.get(p.get("share_type") or "")
    if pol and m.get("accumulation_policy") in SHARE_TYPE_POLICY.values():
        out["share_type"] = pol == m["accumulation_policy"]
    if p.get("horizon_years") is not None and m.get("recommended_holding_period") is not None:
        out["horizon"] = abs(p["horizon_years"] - m["recommended_holding_period"]) < HORIZON_TOL_Y
    if p.get("ogc_pct") is not None and m.get("ongoing_charge_recurrent") is not None:
        out["ogc"] = abs(p["ogc_pct"] - 100 * m["ongoing_charge_recurrent"]) <= OGC_TOL_PP
    if p.get("risk_level") is not None and m.get("srri") is not None:
        out["risk_level"] = p["risk_level"] == m["srri"]
    if p.get("mgmt_fee_pct") is not None and m.get("management_fee_pct") is not None:
        out["mgmt_fee_le_kid_cost"] = p["mgmt_fee_pct"] <= m["management_fee_pct"] + FEE_TOL_PP
    return out


def summarise_pairs(judged: dict, sample: int = 20) -> dict:
    """{isin: kid_pairs result} -> {pair: {compared, disagree, sample: first ISINs that disagree}}. Pure."""
    out: dict = {}
    for isin in sorted(judged):
        for pair, ok in judged[isin].items():
            s = out.setdefault(pair, {"compared": 0, "disagree": 0, "sample": []})
            s["compared"] += 1
            if not ok:
                s["disagree"] += 1
                if len(s["sample"]) < sample:
                    s["sample"].append(isin)
    return out


def is_empty(fields: dict) -> bool:
    """True when nothing was read (an unreadable or foreign document): such a parse never replaces stored rows (P#1). Pure."""
    return not any(v is not None for v in fields["profile"].values()) and not fields["breakdowns"] and not fields["holdings"]
