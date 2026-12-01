# -*- coding: utf-8 -*-
"""
kid_access_terms.py -- the access terms a KID states in its own text: investor restriction and minimum initial investment (FND-0475 S3).

    from proyecto1.core.kid_access_terms import kid_access_terms
    terms = kid_access_terms(raw_kiid_text)
    # {'investor_restriction': 'Institutional Only' | 'Professional Only' | 'Not_Stated' | None,
    #  'kid_min_initial': float | None, 'kid_min_ccy': 'EUR' | 'USD' | ... | 'SHR' | 'Not_Stated' | None}

Pure: no database, no file, no network (R-7). Rules are the Phase A ones (2026-11-30, `doc/analisis/P1/ANALISIS_CLASE_ACCESO_MINIMO.md`) plus one owner-ruled
widening (2026-12-01): the English word order "institutional / professional investors|clients" is read too. Replay over the live KID texts: Phase A's 5
restrictions plus LU0573573127 (6), and the 294 explicit KID minimums cross-checked against DB unchanged (291 of 294 verdicts agree).
  * Minimum: the first amount with a currency or a share unit within 140 characters after a minimum-investment anchor (ES / EN / DE / FR wording; R-6
    bounded window). "1 millon" multiplies; a share unit is 'SHR'.
  * Restriction: an exclusivity word, then within 60 characters institutional or professional investors / clients, in either word order
    (bounded window, never across a full stop).
    It is RECORDED and REPORTED, never filtered on (CLASS_ACCESS_RESTRICTION_FILTER_ENABLED OFF): LU2471066774 states "institutional investors and
    retail investors advised by intermediaries", a clean-class condition, and still reads Institutional Only.
  * Sentinels (P#10): 'Not_Stated' = the text was read and states nothing; None = no text (never evaluated). kid_min_initial is None whenever
    kid_min_ccy is not a real unit, so the pair is written as a unit.
"""
from __future__ import annotations

import re
from typing import Optional

NOT_STATED = "Not_Stated"
INSTITUTIONAL, PROFESSIONAL = "Institutional Only", "Professional Only"
RESTRICTION_VALUES = (INSTITUTIONAL, PROFESSIONAL, NOT_STATED)
SHARE_UNIT = "SHR"
WINDOW_AFTER_ANCHOR = 140

ANCHOR = re.compile(r"(?i)(inversi[oó]n|suscripci[oó]n|aportaci[oó]n|importe)\s+(?:inicial\s+)?m[ií]nim[ao](?:\s+(?:inicial|para una inversi[oó]n inicial|a mantener))?|"
                    r"minimum\s+(?:initial\s+)?(?:investment|subscription)(?:\s+amount)?|mindest(?:anlage|zeichnung|erstanlage)\w*|(?:investissement|souscription)\s+(?:initial\s+)?minim\w*")
NUM = re.compile(r"(?i)(\d{1,3}(?:[.\s,]\d{3})+|\d+(?:[.,]\d+)?)\s*(mill(?:ón|ones|on|ions?)|mio\.?|mn)?\s*(€|eur(?:os?)?\b|usd|\$|gbp|£|chf|participaci[oó]n\w*|acci[oó]n\w*|shares?|units?)")
RESTRICT = re.compile(r"(?i)(reservad[ao]s?|exclusivamente|únicamente|solo|sólo|only|exclusively|solely|restricted to|reserved for|r[ée]serv[ée]e?s?|exclusivement|uniquement|ausschlie(?:ß|ss)lich|nur)"
                      r"\s[^.\n]{0,60}?(?:(?P<inst>(?:inversores|inversionistas|investors|investisseurs|anleger)\s+(?:institucionales|institutional|institutionnels|institutionelle)|"
                      r"institutional\s+(?:investors|clients))|"
                      r"(?P<prof>(?:clientes|clients|inversores|investors|investisseurs)\s+(?:profesionales|professional|professionnels)|"
                      r"professional\s+(?:investors|clients)))")
_UNIT = {"€": "EUR", "$": "USD", "£": "GBP"}


def kid_minimum(text: Optional[str]) -> Optional[tuple]:
    """(value, unit) of the first stated minimum initial investment, else None. Pure."""
    if not text:
        return None
    m = ANCHOR.search(text)
    if not m:
        return None
    for n in NUM.finditer(text[m.end(): m.end() + WINDOW_AFTER_ANCHOR]):
        raw, mult, unit = n.group(1), n.group(2), n.group(3).lower()
        s = re.sub(r"\s", "", raw)
        v = float(re.sub(r"[.,]", "", s)) if re.fullmatch(r"\d{1,3}([.,]\d{3})+", s) else float(s.replace(",", "."))
        if mult:
            v *= 1e6
        if unit.startswith(("particip", "acci", "share", "unit")):
            return v, SHARE_UNIT
        return v, _UNIT.get(unit, unit[:3].upper())
    return None


def investor_restriction(text: Optional[str]) -> Optional[tuple]:
    """(label, snippet) of the first explicit restriction to institutional or professional investors, else None. Pure."""
    if not text:
        return None
    m = RESTRICT.search(text)
    if not m:
        return None
    label = PROFESSIONAL if m.group("prof") else INSTITUTIONAL
    return label, text[max(0, m.start() - 40): m.end() + 60].replace("\n", " ")


def kid_access_terms(text: Optional[str]) -> dict:
    """The three fund_master values for one KID text (see the module docstring). Pure."""
    if not text or not text.strip():
        return {"investor_restriction": None, "kid_min_initial": None, "kid_min_ccy": None}
    r, mn = investor_restriction(text), kid_minimum(text)
    return {"investor_restriction": r[0] if r else NOT_STATED,
            "kid_min_initial": mn[0] if mn else None,
            "kid_min_ccy": mn[1] if mn else NOT_STATED}
