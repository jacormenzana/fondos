# -*- coding: utf-8 -*-
"""
kid_exit_terms.py -- how often, and with how much notice, a KID says the units can be redeemed (FND-0462, FND-0495).

    from proyecto1.core.kid_exit_terms import kid_exit_terms
    kid_exit_terms(raw_kiid_text)
    # {'kid_exit_basis': 'ELTIF' | 'No_Redemption' | 'Stated' | 'Not_Stated' | None,
    #  'kid_dealing_interval_bd': int | None, 'kid_redemption_notice_bd': int | None}

Pure: no database, no file, no network (R-7). Generic wording only, no fund or manager name (P#5).
  * Dealing frequency: read from sentences about dealing in the units. A sentence that fixes the dealing calendar ("cada viernes", "cada dos semanas",
    "calculated on each Friday") beats the template's "any business day" of the early-cash-in section: it is the specific statement. Two generic
    frequencies that disagree stay unread (no guess).
  * Interval: the longest wait between two dealing days, in business days (a month-end date offered on top does not lengthen it).
  * Notice: the longest notice the KID asks of a REDEMPTION order, in business days. A deadline on the day itself or on subscriptions is not a notice;
    the days until the money is paid (settlement) are not one either.
  * Basis (P#10): 'ELTIF' = the KID says the vehicle is an ELTIF; 'No_Redemption' = it says units cannot be redeemed, or only after a lock-up;
    'Stated' = an interval or a notice was read; 'Not_Stated' = the text was read and states neither; None = no text (never evaluated).
"""
from __future__ import annotations

import re
from typing import Optional

ELTIF, NO_REDEMPTION, STATED, NOT_STATED = "ELTIF", "No_Redemption", "Stated", "Not_Stated"
BASIS_VALUES = (ELTIF, NO_REDEMPTION, STATED, NOT_STATED)
INTERVAL_BD = {"Daily": 1, "Weekly": 5, "Bi-Weekly": 10, "Monthly": 21}      # the Liquidity_Profile domain (shared.config.DOMAIN_VALUES)
BD_PER_WEEK, BD_PER_MONTH = 5, 21

_I = re.IGNORECASE
_DAY = r"(?:lunes|martes|mi[eé]rcoles|jueves|viernes|monday|tuesday|wednesday|thursday|friday)"

# ---------------------------------------------------------------- dealing frequency (FND-0462)
# a sentence about dealing in the units
_ANCHOR = re.compile(
    r"reembols|rembols|rescat|suscri|\bredeem|redemption|subscri|\bdealing\b|buy\s+(?:and|or)\s+sell|"
    r"(?:comprar|vender|compra|venta)\s+(?:y|o)\s+(?:vender|comprar|venta|compra)|(?:sus|las|los)\s+(?:participaciones|acciones)|"
    r"frecuencia\s+de\s+(?:operaciones|negociaci[oó]n)|se\s+negocian?\b", _I)
# a NAV struck only on given weekdays proves the units deal no more often; a daily NAV proves nothing about dealing (it can be indicative)
_NAV_DAYS = re.compile(r"net\s+asset\s+value[^.]{0,60}?\bcalculated\s+on\b|valor\s+liquidativo[^.]{0,60}?\bse\s+calcula\b", _I)
# the Spanish template: an order after the cut-off is processed with those of the next business day = dealing every business day
_NEXT_DAY_ORDERS = re.compile(r"[oó]rdenes\s+cursadas[^.]{0,160}?se\s+tramitar[aá]n\s+junto\s+con\s+las\s+realizadas\s+(?:al|el)\s+d[ií]a\s+siguiente\s+h[aá]bil|"
                              r"[oó]rdenes\s+cursadas[^.]{0,160}?se\s+tramitar[aá]n\s+junto\s+con\s+las\s+realizadas\s+(?:al|el)\s+siguiente\s+d[ií]a\s+h[aá]bil", _I)
# sentences whose frequency words are about something else: payouts, performance, costs, indices, scenarios, bonds
_OTHER_SUBJECT = re.compile(
    r"dividend|distribu|rentabilidad|performance|comisi[oó]n|\bfee|charge|coste|cost\b|benchmark|[ií]ndice de referencia|escenario|scenario|"
    r"\bbonos?\b|\bbonds?\b|inflaci|cup[oó]n|coupon", _I)
_EVERY_WEEKDAY = re.compile(r"(?:de|from)\s+(?:lunes|monday)\s+(?:a|to|through)\s+(?:viernes|friday)", _I)
_CALENDAR = {
    "Bi-Weekly": re.compile(r"cada\s+(?:dos|2)\s+semanas|every\s+(?:two|2|other)\s+weeks?\b", _I),
    "Weekly": re.compile(rf"(?:cada|todos\s+los|each|every)\s+{_DAY}\b(?!\s*(?:,|y|and|o|or)\s+{_DAY})", _I),
}
_GENERIC = {
    "Daily": re.compile(
        r"a\s+diario|diariamente|con\s+periodicidad\s+diaria|de\s+forma\s+diaria|(?:cada|todos\s+los|cualquier)\s+d[ií]as?\b(?!\s+(?:de\s+la\s+semana|del\s+mes))|"
        r"\bdaily\b|(?:each|every|any)\s+(?:\w+\s+){0,2}?(?:business|dealing|valuation|working|bank(?:ing)?)\s+day|"
        r"(?:on\s+)?any\s+day\s+(?:which|that|on\s+which)|(?:frecuencia|periodicidad|negociaci[oó]n)\s+diaria|"
        r"frecuencia\s+de\s+(?:operaciones|negociaci[oó]n)\s*:?\s*diari|cualquier\s+fecha\s+de\s+valoraci[oó]n", _I),
    "Weekly": re.compile(
        r"semanalmente|con\s+periodicidad\s+semanal|cada\s+semana|una\s+vez\s+(?:a\s+la|por)\s+semana|\bweekly\b|once\s+a\s+week|(?:each|every)\s+week\b|"
        r"frecuencia\s+de\s+(?:operaciones|negociaci[oó]n)\s*:?\s*semanal", _I),
    "Bi-Weekly": re.compile(r"quincenal|dos\s+veces\s+(?:al|por)\s+mes|fortnight|bi-?weekly|twice\s+a\s+month", _I),
    "Monthly": re.compile(
        r"mensualmente|con\s+periodicidad\s+mensual|cada\s+mes\b|una\s+vez\s+(?:al|por)\s+mes|\bmonthly\b|once\s+a\s+month|(?:each|every)\s+month\b|"
        r"frecuencia\s+de\s+(?:operaciones|negociaci[oó]n)\s*:?\s*mensual", _I),
}
_SENTENCE_SPLIT = re.compile(r"(?<=[.;•])\s+(?=[A-ZÁÉÍÓÚ¿•])")
_SENTENCE_MAX = 600
# "N business days" after a request is a settlement delay; a month-end date offered on top of the regular frequency is not a second frequency
_SETTLEMENT = re.compile(r"\d+\s*(?:business|working|bank)\s+days?|\d+\s*d[ií]as?\s+h[aá]biles", _I)
_EXTRA_DATE = re.compile(
    r"[uú]ltimo\s+d[ií]a\s+(?:\w+\s+)?(?:de\s+cada|del)\s+mes|last\s+(?:\w+\s+){0,2}?day\s+of\s+(?:each|every|the)\s+month", _I)


def detect_dealing_frequency(text: Optional[str]) -> Optional[str]:
    """'Daily' | 'Weekly' | 'Bi-Weekly' | 'Monthly' (the value of Liquidity_Profile), or None when the dealing sentences state none or disagree. Pure."""
    if not text:
        return None
    calendar, generic = set(), set()
    flat = " ".join(text.split())
    if _NEXT_DAY_ORDERS.search(flat):
        generic.add("Daily")
    for sentence in _SENTENCE_SPLIT.split(flat):
        if len(sentence) > _SENTENCE_MAX or _OTHER_SUBJECT.search(sentence):
            continue
        if not _ANCHOR.search(sentence):
            if _NAV_DAYS.search(sentence):
                calendar |= {k for k, rx in _CALENDAR.items() if rx.search(sentence)}
            continue
        cleaned = _EXTRA_DATE.sub(" ", _SETTLEMENT.sub(" ", sentence))
        if _EVERY_WEEKDAY.search(cleaned):
            generic.add("Daily")
            continue
        calendar |= {k for k, rx in _CALENDAR.items() if rx.search(cleaned)}
        generic |= {k for k, rx in _GENERIC.items() if rx.search(cleaned)}
    found = calendar or generic
    return next(iter(found)) if len(found) == 1 else None


# ---------------------------------------------------------------- redemption notice
_WORDS = {w: n for n, ws in {
    1: "un una uno one", 2: "dos two", 3: "tres three", 4: "cuatro four", 5: "cinco five", 6: "seis six", 7: "siete seven", 8: "ocho eight", 9: "nueve nine",
    10: "diez ten", 12: "doce twelve", 15: "quince fifteen", 20: "veinte twenty", 30: "treinta thirty", 60: "sesenta sixty", 90: "noventa ninety"}.items()
    for w in ws.split()}
_N = rf"(?P<n>\d{{1,3}}|{'|'.join(sorted(_WORDS, key=len, reverse=True))})\s*(?:\(\s*(?:\d+|\w+)\s*\)\s*)?"
_UNIT = (r"(?P<u>d[ií]as?\s+(?:h[aá]bil(?:es)?|laborables?|de\s+negociaci[oó]n|de\s+valoraci[oó]n)|(?:business|working|dealing|valuation|banking)\s+days?|"
         r"d[ií]as?(?:\s+naturales)?|(?:calendar\s+)?days?|semanas?|weeks?|meses|mes|months?)")
_BEFORE = r"['’]?\s*(?:,\s*)?(?:de\s+)?(?:antes|anteriores|de\s+antelaci[oó]n|de\s+preaviso|antelaci[oó]n|preaviso|preceding|prior|before|in\s+advance|(?:prior\s+)?(?:written\s+)?notice)\b"
_REDEEM = r"(?:reembols\w*|rescat\w*|redemptions?|redeem\w*)"
_NOTICE = (
    re.compile(rf"\b{_REDEEM}[^.]{{0,200}}?\b{_N}{_UNIT}{_BEFORE}", _I),
    re.compile(rf"(?:plazo|per[ií]odo)\s+de\s+(?:notificaci[oó]n|preaviso)\s+de\s+{_N}{_UNIT}", _I),
    re.compile(rf"notice\s+period\s+of\s+{_N}{_UNIT}", _I),
)
# the notice the fund gives its holders before it redeems THEM is not the notice an investor must give
_COMPULSORY = re.compile(r"discreci[oó]n|discretion|consejeros|directors|productor|manufacturer|reembolso\s+(?:obligatorio|forzoso)|compulsory|liquidaci[oó]n\s+del\s+fondo", _I)
_DOTTED = re.compile(r"\b([ap])\.\s?m\.", _I)          # "4:00 p.m." is not the end of a sentence


def _business_days(n: int, unit: str) -> int:
    u = unit.lower()
    if u.startswith(("semana", "week")):
        return n * BD_PER_WEEK
    if u.startswith(("mes", "month")):
        return n * BD_PER_MONTH
    if re.fullmatch(r"d[ií]as?(?:\s+naturales)?|(?:calendar\s+)?days?", u):
        return -(-n * 5 // 7)                            # calendar days, rounded up
    return n


def redemption_notice(text: Optional[str]) -> Optional[tuple]:
    """(business days, snippet) of the longest redemption notice the text states, else None. Pure."""
    if not text:
        return None
    t = _DOTTED.sub(r"\1m", " ".join(text.split()))
    found = []
    for rx in _NOTICE:
        for m in rx.finditer(t):
            if _COMPULSORY.search(t[max(0, m.start() - 120): m.end()].rsplit(". ", 1)[-1]):
                continue
            raw = m.group("n").lower()
            bd = _business_days(int(raw) if raw.isdigit() else _WORDS[raw], m.group("u"))
            found.append((bd, t[max(0, m.start() - 40): m.end() + 60]))
    return max(found, key=lambda f: f[0]) if found else None


# ---------------------------------------------------------------- vehicle
_ELTIF = re.compile(r"\bELTIF\b|\bFILPE\b|european\s+long[- ]term\s+investment\s+funds?|fondos?\s+de\s+inversi[oó]n\s+a\s+largo\s+plazo\s+europeos?", _I)
_INVESTS_IN = re.compile(r"\b(?:invert\w*|inviert\w*|invest(?:s|ing|ment|ments)?)\b[^.]{0,60}$", _I)      # "may invest up to 10 % in ELTIFs" is an asset, not the vehicle
_NO_REDEMPTION = re.compile(
    r"(?:cannot|may\s+not|not\s+entitled\s+to)\s+request\s+(?:the\s+)?redemption|not\s+(?:being\s+)?redeemable\s+before|"
    r"reembolso\s+s[oó]lo\s+es\s+posible\s+transcurridos|no\s+(?:podr[aá]n?|pueden?)\s+(?:solicitar\s+el\s+reembolso|reembolsarse)\s+(?:antes|hasta)", _I)


def is_eltif(text: Optional[str]) -> bool:
    """True when the KID names the product itself an ELTIF (a mention as an eligible investment does not count). Pure."""
    return any(not _INVESTS_IN.search(text[max(0, m.start() - 80): m.start()]) for m in _ELTIF.finditer(text or ""))


def kid_exit_terms(text: Optional[str]) -> dict:
    """The three fund_master values for one KID text (see the module docstring), always written as one unit. Pure."""
    if not text or not text.strip():
        return {"kid_exit_basis": None, "kid_dealing_interval_bd": None, "kid_redemption_notice_bd": None}
    t = " ".join(text.split())
    frequency, notice = detect_dealing_frequency(t), redemption_notice(t)
    interval = INTERVAL_BD[frequency] if frequency else None
    notice_bd = notice[0] if notice else None
    basis = (ELTIF if is_eltif(t) else NO_REDEMPTION if _NO_REDEMPTION.search(t)
             else STATED if interval is not None or notice_bd is not None else NOT_STATED)
    return {"kid_exit_basis": basis, "kid_dealing_interval_bd": interval, "kid_redemption_notice_bd": notice_bd}
