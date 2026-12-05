# -*- coding: utf-8 -*-
"""
fmdb_parser.py -- pure reader of Deutsche Bank's monthly factsheet (catalogue codSus FMDB, Allfunds template). FND-0475.

    from proyecto1.harvest.fmdb_parser import parse_factsheet
    terms = parse_factsheet(text, isin, lang="EN", cap=10_000)

No database, no network, no file access: the caller extracts the PDF text and persists the result (R-7).

Rules (Phase A, 2026-11-30, `doc/analisis/P1/ANALISIS_CLASE_ACCESO_MINIMO.md`):
  * a hyphen, a blank or an unreadable cell is None ("unknown"); only a printed zero is 0.0;
  * the date printed next to the ISIN on the title line is the document date; EN copies print MM/DD/YYYY, ES copies DD/MM/YYYY;
  * the header gives INITIAL / SUBSEQUENT with a currency or a share unit (SHR / SHRS / participaciones ...); the class table
    ("CLASSES REGISTERED IN SPAIN") gives one row per class: name, ISIN, currency, type, initial, subsequent, six fee columns;
  * the table has no currency for the minimum: the header's currency is used when given, else the class currency;
  * DB's table can list the SAME ISIN more than once (two registrations, e.g. "... ACC FR" and "... ACC"; 62 ISINs on 2026-11-30). Rows that
    agree are one row; rows on the same side of `cap` keep the header-matching one (no verdict depends on it); rows that would give different
    verdicts -> conflict (the header was right in 2 of the 3 such cases, so it does not settle them);
  * own row vs header: equal -> own_row; different on the same side of `cap` -> own_row (reason header_row_disagree);
    different across `cap`, in share units, or with no `cap` given -> conflict (min_initial None: the predicate treats it as unknown).
"""
from __future__ import annotations

import re
import unicodedata
from typing import Optional

ISIN_RX = r"[A-Z]{2}[A-Z0-9]{9}\d"
UNIT_WORDS = r"SHRS?|SHARES?|UNITS?|ACCI[OÓ]N(?:ES)?|PARTICIPACI[OÓ]N(?:ES)?"
CCY_RX = r"[A-Z]{3}"
SHARE_UNIT = "SHR"

_HDR_MIN = re.compile(r"\b(?:INITIAL|INICIAL)\s+([\d.,]+|-)\s*(" + UNIT_WORDS + r"|" + CCY_RX + r")?\b")
_HDR_SUB = re.compile(r"\b(?:SUBSEQUENT|ADICIONAL|POSTERIOR|SUCESIVA)\s+([\d.,]+|-)\s*(" + UNIT_WORDS + r"|" + CCY_RX + r")?\b")
_SUBS_FEE = re.compile(r"\b(?:SUSCRIPTION|SUBSCRIPTION|SUSCRIPCION)\s+(?:APPLIED|APLICADA)\s+(?:IN|EN)\s+DB\*?\s+([\d.,]+%|-)")
_REDM_FEE = re.compile(r"\b(?:REDEMPTION|REEMBOLSO)\s+(?:APPLIED|APLICADA|APLICADO)\s+(?:IN|EN)\s+DB\*?\s+([\d.,]+%|-)")
_MGMT = re.compile(r"\b(?:MANAGEMENT|GESTION)\s+([\d.,]+%|-)")
_OGC = re.compile(r"\b(?:OGC|OCF|GASTOS CORRIENTES)\*{0,3}\s*(?:\([\d/]+\))?\s*([\d.,]+%|-)")
_TABLE = re.compile(r"CLASSES REGISTERED IN SPAIN|CLASES REGISTRADAS EN ESPANA")
_ROW = re.compile(r"^(?P<name>.*?)\b(?P<isin>" + ISIN_RX + r")\s+(?P<ccy>" + CCY_RX + r")\s+(?P<type>[A-Za-z]+)\s+"
                  r"(?P<min>[\d.,]+|-)\s+(?P<sub>[\d.,]+|-)(?P<fees>(?:\s+(?:[\d.,]+%|-))*)\s*$", re.M)
_QUOTED_CODE = re.compile(r"[\"“”]([^\"“”]{1,12})[\"“”]")
_NAME_TAIL = re.compile(r"(\s+(\([A-Z]{3}(HDG|H)?\)|ACC|INC|DIST|DIS|CAP|HDG|HEDGED|FR|[A-Z]{3}))+\s*$")
MALFORMED = "MALFORMED"


def fold(s: Optional[str]) -> str:
    """Upper-case ASCII fold (accents dropped). Pure."""
    return unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().upper()


def parse_number(tok: Optional[str], lang: str):
    """'1,000,000' (EN) / '1.000.000' (ES) / '0' / '0.00' / '0,00' -> float; '-' / '' / None -> None; anything else -> MALFORMED."""
    if tok is None:
        return None
    t = tok.strip().rstrip("%")
    if t in ("", "-", "--", "n/a", "N/A"):
        return None
    if not re.fullmatch(r"[\d.,]+", t):
        return MALFORMED
    if lang == "ES":
        if re.fullmatch(r"\d{1,3}(\.\d{3})+", t):
            return float(t.replace(".", ""))
        if "," in t:
            return float(t.replace(".", "").replace(",", ".")) if re.fullmatch(r"[\d.]*\d,\d+", t) else MALFORMED
        return float(t) if t.count(".") <= 1 else MALFORMED
    if re.fullmatch(r"\d{1,3}(,\d{3})+(\.\d+)?", t):
        return float(t.replace(",", ""))
    if re.fullmatch(r"\d+(\.\d+)?", t):
        return float(t)
    if re.fullmatch(r"\d+,\d{1,2}", t):          # a decimal comma in an EN document
        return float(t.replace(",", "."))
    return MALFORMED


def name_stem(row_name: Optional[str]) -> Optional[str]:
    """The sub-fund part of a class-table row name (the Phase A identity rule): the text before the quoted class code; without one, the name
    minus its trailing currency / policy tokens ("VANGUARD EUROPEAN STOCK INDEX (USD) ACC" -> "VANGUARD EUROPEAN STOCK INDEX"); a trailing
    domicile tag "(IE)" / "(LU)" is dropped. Empty -> None."""
    s = fold(row_name).strip()
    if not s:
        return None
    if re.search(r"[\"“”]", s):
        s = re.split(r"[\"“”]", s, maxsplit=1)[0]
    else:
        s = _NAME_TAIL.sub("", s)
    s = re.sub(r"\s*\([A-Z]{2}\)\s*$", "", s)
    return re.sub(r"[^A-Z0-9]+", " ", s).strip() or None


def class_code(row_name: Optional[str]) -> Optional[str]:
    """The quoted class code of a class-table row name ('FUNDSMITH EQUITY FUND "T" (EUR) ACC' -> 'T'), else None."""
    m = _QUOTED_CODE.search(fold(row_name))
    return m.group(1).strip() if m else None


def _unit(u: Optional[str]) -> Optional[str]:
    if not u:
        return None
    return SHARE_UNIT if re.fullmatch(UNIT_WORDS, u) else u


def _known(v) -> bool:
    return v is not None and v != MALFORMED


def _crosses(a: float, b: float, cap: Optional[float], unit: Optional[str]) -> bool:
    """Would the two values give different access verdicts? Unknowable (True) without a cap or in share units."""
    if cap is None or unit == SHARE_UNIT:
        return True
    return (a > cap) != (b > cap)


_ROW_LINE = re.compile(r"^.*?\b" + ISIN_RX + r"\s+" + CCY_RX + r"\s+[A-Za-z]+\s")


def _wrapped_tail(body: str, end: int) -> Optional[str]:
    """The line after an ISIN row when it is the TAIL of that row's wrapped class name (2026-12-02: long names print as head / ISIN line / tail,
    e.g. 'MORGAN STANLEY INVESTMENT FUNDS GLOBAL' / 'LU0360612351 USD Income ...' / 'BRANDS "ZX" (USD) INC'). A tail carries the quoted class code,
    names no ISIN, and is NOT followed by an ISIN row (then it would be the next row's head, the two-line layout). None otherwise. Pure."""
    rest = body[end:].lstrip("\n").split("\n", 2)
    cand = rest[0].strip() if rest else ""
    after = rest[1] if len(rest) > 1 else ""
    if not cand or re.search(ISIN_RX, cand) or not _QUOTED_CODE.search(cand) or _ROW_LINE.match(after):
        return None
    return cand


def _table_rows(body: str, lang: str) -> list:
    rows = []
    for r in _ROW.finditer(body):
        fees = r.group("fees").split()
        fv = [parse_number(f, lang) for f in fees]
        name, name_src = r.group("name").strip(), "same_line"
        if not name:                                   # the class name wrapped onto the line above the ISIN line
            prev = body[: r.start()].rstrip("\n").rsplit("\n", 1)[-1].strip()
            if prev and not re.search(ISIN_RX, prev):
                name, name_src = prev, "previous_line"
            else:
                name_src = "missing"
        if name and not _QUOTED_CODE.search(name):     # ... and its tail (with the class code) onto the line below
            tail = _wrapped_tail(body, r.end())
            if tail:
                name, name_src = f"{name} {tail}", name_src + "+next_line"
        six = len(fv) == 6
        rows.append({"isin": r.group("isin"), "name": name, "name_src": name_src, "ccy": r.group("ccy"), "type": r.group("type"),
                     "min": parse_number(r.group("min"), lang), "sub": parse_number(r.group("sub"), lang), "n_fee_cols": len(fees),
                     "mgmt": fv[0] if six else None, "distr": fv[1] if six else None, "perf": fv[2] if six else None,
                     "ocf": fv[3] if six else None, "entry_max": fv[4] if six else None, "exit_max": fv[5] if six else None})
    return rows


def _own_row(rows: list, isin: str, hdr_min, cap: Optional[float], unit: Optional[str]) -> tuple:
    """(row, n_rows, rows_disagree) for the factsheet's own ISIN. Agreeing duplicates are one row. Disagreeing duplicates (62 ISINs on 2026-11-30)
    that would give DIFFERENT verdicts are a conflict (row None): the header settled 2 of the 3 such cases right and 1 wrong (Ostrum N, header 0 vs
    the manager's 500,000), so it is not evidence enough. Duplicates on the same side of the cap change no verdict: the header-matching row is kept
    (else the highest minimum, deterministic)."""
    own = [r for r in rows if r["isin"] == isin]
    if not own:
        return None, 0, False
    n_rows = len(own)
    same_ccy = [r for r in own if unit and r["ccy"] == unit]   # duplicates are often dealing-currency variants (HSBC: USD 5,000 / SGD 50,000):
    if same_ccy:                                               # the row in the currency DB's header states is the one that applies
        own = same_ccy
    distinct = {r["min"] for r in own}
    if len(distinct) == 1:
        return own[0], n_rows, False
    known = [r for r in own if _known(r["min"])]             # a "-" duplicate is unknown, not a contradiction
    if not known:
        return own[0], n_rows, True
    if len({r["min"] for r in known}) == 1:
        return known[0], n_rows, True
    if unit == SHARE_UNIT:                                     # share counts: the highest is the conservative one (the predicate values it at NAV)
        return max(known, key=lambda r: r["min"]), n_rows, True
    lo, hi = min(r["min"] for r in known), max(r["min"] for r in known)
    if _crosses(lo, hi, cap, unit):
        return None, n_rows, True
    match = next((r for r in known if _known(hdr_min) and r["min"] == hdr_min), None)
    return (match or max(known, key=lambda r: r["min"])), n_rows, True


def parse_factsheet(text: Optional[str], isin: str, lang: str = "EN", cap: Optional[float] = None) -> dict:
    """Parse one factsheet text. Returns a dict (never raises on content): see the module docstring for the rules.
    Keys: isin, lang, parse_status ('ok' | 'min_unknown' | 'empty_text'), reasons, as_of (ISO or None), hdr_min, hdr_min_ccy, hdr_sub, row_min,
    own_rows, min_initial, min_ccy, min_ccy_source, min_source ('own_row' | 'header' | 'conflict' | None), entry_applied_pct, exit_applied_pct,
    mgmt_fee_pct, ocf_pct, class_name, class_code, name_stem, class_table, own_names (every own row's name, FND-0325)."""
    out = {"isin": isin, "lang": lang, "parse_status": None, "reasons": [], "as_of": None, "hdr_min": None, "hdr_min_ccy": None, "hdr_sub": None,
           "row_min": None, "own_rows": 0, "min_initial": None, "min_ccy": None, "min_ccy_source": None, "min_source": None,
           "entry_applied_pct": None, "exit_applied_pct": None, "mgmt_fee_pct": None, "ocf_pct": None,
           "class_name": None, "class_code": None, "name_stem": None, "class_table": [], "own_names": []}
    if not text or len(text) < 200:
        out["parse_status"] = "empty_text"
        return out
    up = fold(text)
    m = re.search(re.escape(isin) + r"\s+(\d{2})/(\d{2})/(\d{4})", up)
    if m:
        a, b, yy = m.groups()
        mm, dd = (a, b) if lang == "EN" else (b, a)
        if 1 <= int(mm) <= 12 and 1 <= int(dd) <= 31:
            out["as_of"] = f"{yy}-{mm}-{dd}"
    if out["as_of"] is None:
        out["reasons"].append("no_date")

    tab = _TABLE.search(up)
    head = up[: tab.start()] if tab else up
    hm, hs = _HDR_MIN.search(head), _HDR_SUB.search(head)
    if hm:
        out["hdr_min"], out["hdr_min_ccy"] = parse_number(hm.group(1), lang), _unit(hm.group(2))
    else:
        out["reasons"].append("no_header_min")
    if hs:
        out["hdr_sub"] = parse_number(hs.group(1), lang)
    for key, rx in (("entry_applied_pct", _SUBS_FEE), ("exit_applied_pct", _REDM_FEE), ("mgmt_fee_pct", _MGMT), ("ocf_pct", _OGC)):
        mm_ = rx.search(head)
        v = parse_number(mm_.group(1), lang) if mm_ else None
        out[key] = v if _known(v) else None

    rows = _table_rows(up[tab.end():], lang) if tab else []
    if not tab:
        out["reasons"].append("no_class_table")
    seen, uniq = set(), []
    for r in rows:
        if r["isin"] not in seen:
            seen.add(r["isin"])
            uniq.append(r)
    out["class_table"] = uniq
    out["own_names"] = [r["name"] for r in rows if r["isin"] == isin]   # FND-0325: every own row's name (the hedge marker needs them all, not the first)
    own_ccy = next((r["ccy"] for r in rows if r["isin"] == isin), None)
    own, n_own, rows_disagree = _own_row(rows, isin, out["hdr_min"], cap, out["hdr_min_ccy"] or own_ccy)
    out["own_rows"] = n_own
    if rows_disagree:
        out["reasons"].append("own_rows_disagree")
    if own is not None:
        out["class_name"], out["class_code"], out["name_stem"] = own["name"], class_code(own["name"]), name_stem(own["name"])
        out["row_min"] = own["min"]
    elif n_own:
        first = next(r for r in rows if r["isin"] == isin)
        out["class_name"], out["class_code"], out["name_stem"] = first["name"], class_code(first["name"]), name_stem(first["name"])

    hdr, hdr_ccy = out["hdr_min"], out["hdr_min_ccy"]
    unit = hdr_ccy or (own["ccy"] if own else None)
    if n_own and own is None:                                   # own rows disagree and the header settles nothing
        out["min_source"] = "conflict"
    elif own is not None and _known(own["min"]):
        if _known(hdr) and hdr != own["min"]:
            out["reasons"].append("header_row_disagree")
            if _crosses(hdr, own["min"], cap, unit):
                out["min_source"] = "conflict"
        if out["min_source"] != "conflict":
            out["min_initial"], out["min_source"] = own["min"], "own_row"
    elif _known(hdr):
        out["min_initial"], out["min_source"] = hdr, "header"
    elif MALFORMED in (hdr, own["min"] if own else None):
        out["reasons"].append("malformed_min")

    if out["min_source"] in ("own_row", "header", "conflict"):
        if hdr_ccy:
            out["min_ccy"], out["min_ccy_source"] = hdr_ccy, "header"
            if own is not None and hdr_ccy not in (SHARE_UNIT, own["ccy"]):
                out["reasons"].append("min_ccy_differs_from_class_ccy")
        elif own is not None:
            out["min_ccy"], out["min_ccy_source"] = own["ccy"], "class_ccy"
    out["parse_status"] = "ok" if out["min_initial"] is not None else "min_unknown"
    return out
