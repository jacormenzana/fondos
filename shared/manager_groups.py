"""
shared/manager_groups.py -- one key per investment house for the per-manager cap (FND-0492 plan item 0.10; the cap's change is FND-0490, post-R6).

Why: the builder's cap (`portfolio_engine`, max funds per manager) and the duplicate-fund twin rule key on the RAW `management_company`
string, which is the LEGAL management company printed by DB. One house appears under several legal names (AMUNDI LUXEMBOURG S.A. /
AMUNDI S.A. (FR) / AMUNDI ASSET MANAGEMENT; DWS INVESTMENT S.A. / DEUTSCHE ASSET MANAGEMENT S.A.), so the cap is evaded: the 12-08 17:18
DRAFT holds three Amundi funds under a cap of two. No local field identifies the group (DB's `gestora_value` is per legal ManCo; no LEI,
no investment-manager column), so the key is this small reviewed map. The automated alternative (GLEIF parent ingestion) is a ticket.

    group_key(name, isin)   the house: the longest matching GROUPS prefix, else the normalised string itself (a singleton house).
                            A HOSTING ManCo (a third-party management company that hosts other managers' funds) never groups: the
                            key is the manager named after " - " in the string, else the fund itself (HOSTED <isin>).
    drift(names)            unmapped strings whose first word another string shares: a probable missing GROUPS entry
                            ([CARGA MANUAL]: map a name when the drift list shows one, event-driven, about monthly at most).

Brand level, not parent level: PIMCO (Allianz), DNCA (Natixis) and the like stay separate houses (a parent-level cap is an owner decision).
Pure; no DB. Matching is on normalise(): upper case, every character but A-Z, 0-9 and & becomes a space, spaces collapsed.
"""
from __future__ import annotations

import re
from functools import lru_cache
from typing import Iterable, Optional

# house -> normalised name prefixes (a prefix matches a whole word sequence at the start of the normalised name)
GROUPS: dict = {
    "ABN AMRO": ("ABN AMRO",),
    "ALLIANZ GLOBAL INVESTORS": ("ALLIANZ GLOBAL INVESTORS",),
    "AMUNDI": ("AMUNDI", "CPR ASSET MANAGEMENT"),
    "ANDBANK": ("ANDBANK",),
    "BLACKROCK": ("BLACKROCK",),
    "BNP PARIBAS AM": ("BNP PARIBAS",),
    "CARMIGNAC": ("CARMIGNAC",),
    "CREDIT MUTUEL AM": ("CREDIT MUTUEL",),
    "CREDIT SUISSE": ("CREDIT SUISSE",),
    "DEUTSCHE BANK / DWS": ("DWS", "DEUTSCHE ASSET MANAGEMENT", "DEUTSCHE WEALTH MANAGEMENT", "DB PRIVATMANDAT"),
    "FIDELITY": ("FIDELITY",),
    "FRANKLIN TEMPLETON": ("FRANKLIN TEMPLETON",),
    "GOLDMAN SACHS": ("GOLDMAN SACHS",),
    "JANUS HENDERSON": ("JANUS HENDERSON",),
    "JPMORGAN": ("JPMORGAN",),
    "JUPITER": ("JUPITER",),
    "LAZARD": ("LAZARD",),
    "M&G": ("M&G",),
    "MAN GROUP": ("MAN FUNDS", "GLG PARTNERS"),
    "MORGAN STANLEY": ("MORGAN STANLEY", "MSIM"),
    "MUZINICH": ("MUZINICH",),
    "NATIXIS": ("NATIXIS",),
    "ODDO BHF": ("ODDO BHF",),
    "PICTET": ("PICTET",),
    "PIMCO": ("PIMCO",),
    "THREADNEEDLE": ("THREADNEEDLE",),
    "THREE ROCK": ("THREE ROCK",),
    "UBS": ("UBS",),
    "VONTOBEL": ("VONTOBEL",),
}
# third-party management companies (ManCo platforms): their funds belong to many unrelated managers
HOSTING_PREFIXES: tuple = (
    "ADEPA", "BRIDGE FUND MANAGEMENT", "BROWN BROTHERS HARRIMAN FUND", "CA INDOSUEZ FUND SOLUTIONS", "CARNE", "FUNDPARTNER", "FUNDROCK",
    "H&A FUND SERVICES", "KBA CONSULTING", "LUXCELLENCE", "MDO MANAGEMENT", "MUFG LUX MANAGEMENT", "UNIVERSAL INVESTMENT", "WAYSTONE",
)
UNKNOWN = "DESCONOCIDA"
HOSTED = "HOSTED"
_NON_ALNUM = re.compile(r"[^A-Z0-9&]+")


def normalise(name: Optional[str]) -> str:
    return _NON_ALNUM.sub(" ", (name or "").upper()).strip()


def _starts(norm: str, prefix: str) -> bool:
    p = normalise(prefix)
    return norm == p or norm.startswith(p + " ")


def is_hosting(name: Optional[str]) -> bool:
    n = normalise(name)
    return any(_starts(n, p) for p in HOSTING_PREFIXES)


def mapped_group(name: Optional[str]) -> Optional[str]:
    """The GROUPS house of `name`, or None (longest prefix wins). Hosting ManCos are never a house."""
    n = normalise(name)
    if not n or is_hosting(name):
        return None
    best, best_len = None, -1
    for house, prefixes in GROUPS.items():
        for p in prefixes:
            if _starts(n, p) and len(p) > best_len:
                best, best_len = house, len(p)
    return best


@lru_cache(maxsize=None)                                         # pure; the PIT asks for the same funds on every date
def group_key(name: Optional[str], isin: Optional[str] = None) -> str:
    n = normalise(name)
    if not n:
        return UNKNOWN
    if is_hosting(name):
        raw = name or ""
        if " - " in raw:                                         # "WAYSTONE MANAGEMENT COMPANY (LUX) S.A. - GAMCO": the hosted manager is named
            named = normalise(raw.split(" - ", 1)[1])
            if named:
                return mapped_group(named) or named
        return f"{HOSTED} {isin or n}"
    return mapped_group(name) or n


@lru_cache(maxsize=None)
def twin_key(name: Optional[str]) -> Optional[str]:
    """The manager key of the duplicate-fund rule (FND-0444): the mapped house, else the normalised string; None without a name. Unlike group_key, a
    hosting ManCo keeps one key for all its funds: two classes of one hosted sub-fund must still be compared, and the returns test does the rest."""
    return mapped_group(name) or normalise(name) or None


def drift(names: Iterable[Optional[str]]) -> list:
    """Unmapped, non-hosting names whose first word is shared with another name (mapped or not): probable missing GROUPS entries. Sorted."""
    norms = {normalise(x): x for x in names if normalise(x)}
    first = {}
    for n in norms:
        first.setdefault(n.split(" ")[0], set()).add(n)
    out = []
    for n, raw in norms.items():
        if is_hosting(raw) or mapped_group(raw):
            continue
        if len(first[n.split(" ")[0]]) > 1:
            out.append(raw)
    return sorted(out)


def breaches(holdings: Iterable[tuple], cap: int) -> dict:
    """{house: [isin, ...]} for every house holding more than `cap` funds. `holdings` = (isin, management_company) pairs."""
    by_house: dict = {}
    for isin, mc in holdings:
        by_house.setdefault(group_key(mc, isin), []).append(isin)
    return {h: sorted(v) for h, v in by_house.items() if len(v) > cap}
