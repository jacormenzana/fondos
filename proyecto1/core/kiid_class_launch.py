# -*- coding: utf-8 -*-
"""The launch date of THIS share class, read from its KIID / KID text (FND-0517 S1). Pure: no database, no pipeline import (R-7).

The KIID is the primary source of a class's launch date (owner ruling 2026-12-21). Only CLASS-level statements count: a fund, sub-fund or umbrella
launch date is not the class's (an older class of the same fund carries it), and product-horizon phrases ("since the product's launch") are no date
at all. Each pattern is a bounded window (R-6): the class noun, the launch verb and the date sit within a few words of each other, in one sentence.

Measured on the stored texts (S0a, 2026-12-21): 58 ISINs carry a class-level dated phrase; where the factsheet also dates the class, the years agree
in 45 of 54. Languages: English and Spanish (the languages of the stored texts with a class-level phrase).

A date known only to the month or the year is returned at its FIRST day with its precision, so a cut at it never drops a row the class may own.
Two class-level statements with different years: no date (the text contradicts itself).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Optional

_MONTHS = {
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6, "july": 7, "august": 8, "september": 9, "october": 10,
    "november": 11, "december": 12,
    "enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6, "julio": 7, "agosto": 8, "septiembre": 9, "setiembre": 9,
    "octubre": 10, "noviembre": 11, "diciembre": 12,
}
_MON = "|".join(sorted(_MONTHS, key=len, reverse=True))
_YEAR = r"(?:19[5-9]\d|20\d\d)"
# day-first numeric, "5 September 2003" / "5 de septiembre de 2003", "January 2015" / "enero de 2015", a bare year
_DATE = (rf"(?P<date>\d{{1,2}}[./-]\d{{1,2}}[./-]{_YEAR}"
         rf"|\d{{1,2}}(?:st|nd|rd|th)?\s+(?:de\s+)?(?:{_MON})\s+(?:de\s+)?{_YEAR}"
         rf"|(?:{_MON})\s+(?:de\s+)?{_YEAR}"
         rf"|{_YEAR})")
_CLASS = r"(?:(?:share|unit)\s+class|class|clase(?:\s+de\s+(?:acciones|participaciones))?|categor[ií]a\s+de\s+acciones)"
_VERB_EN = r"(?:was\s+)?(?:launched|created|established|commenced(?:\s+trading)?|incepted)"
_VERB_ES = r"(?:se\s+lanz[oó]|fue\s+lanzad[oa]|se\s+cre[oó]|fue\s+cread[oa]|se\s+constituy[oó])"
_GAP = r"[^.;:]{0,20}?"          # same sentence, a few words ("on", "in", "el", "en", "the")

PATTERNS = (
    # "this share class was launched on 11 June 2001", "The Unit Class was launched on 02/12/2003", "Esta clase se lanzó el 19/08/1996"
    re.compile(rf"\b{_CLASS}\s+(?:{_VERB_EN}|{_VERB_ES})\b{_GAP}{_DATE}", re.I),
    # "desde que se lanzó esta clase de acciones el 04/11/2019"
    re.compile(rf"(?:{_VERB_ES})\s+(?:esta|la)\s+{_CLASS}\b{_GAP}{_DATE}", re.I),
    # "Share class launch date - 5 September 2003", "class inception date: 2010"
    re.compile(rf"\b{_CLASS}\s+(?:launch|inception)\s+date\s*[-:\u2013]?\s*{_DATE}", re.I),
    # "fecha de lanzamiento de la clase: 04/11/2019"
    re.compile(rf"fecha\s+de\s+(?:lanzamiento|creaci[oó]n)\s+de\s+(?:esta|la)\s+{_CLASS}\s*[-:\u2013]?{_GAP}{_DATE}", re.I),
)


@dataclass(frozen=True)
class ClassLaunch:
    launch: date              # the first day of the stated period
    precision: str            # 'day' | 'month' | 'year'
    phrase: str               # the matched window, whitespace collapsed


def parse_date(s: str) -> Optional[tuple]:
    """(date, precision) of one date expression; an impossible day / month falls back to its year."""
    s = re.sub(r"\s+", " ", s.strip().lower())
    m = re.fullmatch(rf"(\d{{1,2}})[./-](\d{{1,2}})[./-]({_YEAR})", s)
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        try:
            return date(y, mo, d), "day"
        except ValueError:
            return date(y, 1, 1), "year"
    m = re.fullmatch(rf"(\d{{1,2}})(?:st|nd|rd|th)? (?:de )?({_MON}) (?:de )?({_YEAR})", s)
    if m:
        d, mo, y = int(m.group(1)), _MONTHS[m.group(2)], int(m.group(3))
        try:
            return date(y, mo, d), "day"
        except ValueError:
            return date(y, mo, 1), "month"
    m = re.fullmatch(rf"({_MON}) (?:de )?({_YEAR})", s)
    if m:
        return date(int(m.group(2)), _MONTHS[m.group(1)], 1), "month"
    m = re.fullmatch(_YEAR, s)
    if m:
        return date(int(s), 1, 1), "year"
    return None


_RANK = {"day": 0, "month": 1, "year": 2}


def class_launch(text: Optional[str], today: Optional[date] = None) -> Optional[ClassLaunch]:
    """The class-level launch date a KIID text states, or None (no class-level statement, a future date, or statements that disagree on the year).
    Several statements of one year: the most precise wins (a day over a month over a year)."""
    if not text:
        return None
    flat = re.sub(r"\s+", " ", text)
    limit = today or date.today()
    hits = []
    for pat in PATTERNS:
        for m in pat.finditer(flat):
            got = parse_date(m.group("date"))
            if got and got[0] <= limit:
                hits.append(ClassLaunch(got[0], got[1], m.group(0)))
    if not hits:
        return None
    if len({h.launch.year for h in hits}) > 1:
        return None
    best = min(hits, key=lambda h: (_RANK[h.precision], h.launch))
    finer = [h for h in hits if _RANK[h.precision] == _RANK[best.precision] and h.launch != best.launch]
    return None if finer else best
