# proyecto1/tests/test_hedging_retraction_fnd0325.py
# -*- coding: utf-8 -*-
"""FND-0325 - a stored Hedging_Policy 'Hedged' that no current signal supports. R-7: pure, no DB, no pipeline import.

Root cause (2026-12-05): COALESCE never writes NULL, so the labels left by patterns later fixed for precision (FIX-HEDGCCY-1, FIX-HEDGE-5) stayed;
two live defects added more (the CGR "H INC" name read as hedged, the Janus cash-position sentence). Everything below is behind
HEDGING_RETRACTION_ENABLED (ships False): switch OFF = the old behaviour, bit for bit.
"""
import os
import sys

_ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
for _p in (_ROOT, os.path.join(_ROOT, "proyecto1")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import pytest  # noqa: E402

from core import kiid_parser as kp  # noqa: E402
from core.classify_utils import factsheet_hedge_marker, natural_currency_hedging_default  # noqa: E402

LONG_EN = "The fund invests in equities of European companies and aims at long-term growth of capital. " * 40   # > 2,000 chars, no hedge wording
CASH_ES = ("El fondo invierte en renta variable global. Las posiciones en efectivo pueden resultar de beneficios por la cobertura de la clase "
           "de acciones frente a la divisa base. ")
GENUINE_ES = "El fondo invierte en renta variable global. Se aplica la cobertura de la clase de acciones frente al euro. "


@pytest.fixture
def switch(monkeypatch):
    from shared import config

    def _set(on: bool):
        monkeypatch.setattr(config, "HEDGING_RETRACTION_ENABLED", on, raising=False)
    return _set


# ---------------------------------------------------------------- the name patterns
@pytest.mark.parametrize("name, expected", [
    ("CGR GLOB H INC OP Z EUR ACC", None),             # H = High: the pair is not the class tail
    ("FUND X H ACC", "HEDGED"),
    ("FUND X H INC", "HEDGED"),
    ("FUND X H DIST EUR", "HEDGED"),                  # one currency suffix after the tail
    ("FUND X H ACC M", "HEDGED"),                     # one frequency suffix
    ("FUND X H ACC 2", "HEDGED"),
    ("FUND X H EUR", "HEDGED"),
    ("JANUS H BALANCED A2 HEDGE ACC", "HEDGED"),      # HEDGE marker
    ("FUND X HGD ACC", "HEDGED"),
    ("FUND X (H) ACC", "HEDGED"),
    ("FUND X EUR ACC", None),
])
def test_name_patterns_with_the_switch_on(name, expected):
    assert kp.hedging_from_name(name, fnd0325=True)[0] == expected


def test_switch_off_keeps_the_old_name_patterns(switch):
    switch(False)
    assert kp.hedging_from_name("CGR GLOB H INC OP Z EUR ACC")[0] == "HEDGED"      # the old reading, unchanged with the switch OFF
    assert kp.hedging_from_name("JANUS H BALANCED A2 HEDGE ACC")[0] is None        # the old rule has no HEDGE marker
    switch(True)
    assert kp.hedging_from_name("CGR GLOB H INC OP Z EUR ACC")[0] is None
    assert kp.hedging_from_name("JANUS H BALANCED A2 HEDGE ACC")[0] == "HEDGED"


# ---------------------------------------------------------------- the Spanish cash-position guard
def test_the_cash_position_sentence_is_not_a_hedge_with_the_guard():
    assert kp._detect_hedging_policy(CASH_ES, "ES", fnd0325=True) is None
    assert kp._detect_hedging_policy(CASH_ES, "ES", fnd0325=False) == "HEDGED"      # the old reading


def test_a_genuine_class_cover_statement_still_counts():
    assert kp._detect_hedging_policy(GENUINE_ES, "ES", fnd0325=True) == "HEDGED"
    assert kp._detect_hedging_policy(CASH_ES + GENUINE_ES, "ES", fnd0325=True) == "HEDGED"   # any genuine match keeps it


def test_the_guard_window_is_bounded_to_the_sentence():
    far = "Las posiciones en efectivo se gestionan a diario. " + "x " * 10 + "Se aplica la cobertura de la clase de acciones frente al euro."
    assert kp._detect_hedging_policy(far, "ES", fnd0325=True) == "HEDGED"           # 'efectivo' is in another sentence


# ---------------------------------------------------------------- the factsheet marker
@pytest.mark.parametrize("names, expected", [
    (["Fund A (EURHDG) Acc"], "HEDGED"),
    (["Fund A (EUR HDG) Acc"], "HEDGED"),
    (["Fund A (EURHEDGED) Acc"], "HEDGED"),
    (["Fund A (EURO HDG) Acc"], "HEDGED"),
    (["Fund A (USD HEDGED) Acc"], "HEDGED"),
    (["Fund A ( EURHDG) Acc"], "HEDGED"),
    (["Fund A (EUR-HDG) Acc"], "HEDGED"),
    (["Fund A (EURO HGD) Acc"], "HEDGED"),
    (["fund a (eurhdg) acc"], "HEDGED"),               # case normalised
    (["Fund A (CASH) Acc"], None),                      # a 4-letter word, not a currency + hedge
    (["Fund A Acc EUR"], None),
    (["Fund A (EURHDG) Acc", "Fund A Acc EUR"], "AMBIGUOUS"),   # own rows disagree
    ([], None),                                          # a valid document without the ISIN's row
    (None, None),
])
def test_factsheet_hedge_marker(names, expected):
    assert factsheet_hedge_marker(names) == expected


# ---------------------------------------------------------------- the retraction decision
def _r(stored="Hedged", text=LONG_EN, status="OK", lang="EN", name="FUND X EUR ACC", ch=None, fs=None, enabled=True):
    return kp.hedging_retraction(stored, text, status, lang, name, ch, fs, enabled=enabled)


def test_retraction_matrix():
    assert _r() == (True, "no_signal")
    assert _r(enabled=False) == (False, "off")
    assert _r(stored="Unhedged") == (False, "not_stored_hedged")
    assert _r(stored=None) == (False, "not_stored_hedged")
    assert _r(stored="HEDGED") == (True, "no_signal")                       # case-insensitive
    assert _r(status="WRONG_DOC") == (False, "wrong_doc")
    assert _r(text=None) == (False, "short_kiid_text")
    assert _r(name="FUND X EUR HEDGED ACC")[1].startswith("derivation:")
    assert _r(text=LONG_EN + " The share class is not hedged.")[1].startswith("derivation:")   # an UNHEDGED reading is written anyway
    assert _r(ch="Hedged") == (False, "characterizer")
    assert _r(ch="Unhedged") == (True, "no_signal")


@pytest.mark.parametrize("name", [
    "SISF GL CRED INC C EUH INC Q", "SCHRODER GLB CRDT INC EH A ACC", "THREADNEEDLE ENH CMDTY AEH", "M&G (LU) OPTIMAL INCOME CH ACC",
    "BGF FIX.INCO.GLO.OPPO.FU.E2 HE", "AB GLOBAL HIGH YIEL.PORTF.C2 H", "BGF FIXED INC GL OPP A2 EUH AC",
])
def test_a_truncated_hedged_class_code_keeps_the_label(name):
    assert _r(name=name) == (False, "name_hint")


@pytest.mark.parametrize("name", [
    "JANUS H BALANCED A EUR ACC", "CGR GLOB H INC OP Z EUR ACC", "M&G (LU) GLOBAL DIVIDEND A ACC", "BGF DYNAMIC HI D EUR ACC",
    "AB GB HY PF A2 EUR ACC", "INVESCO ENV CLIMT OPP BND E AC", "FIDELITY CHINA HY A EUR ACC",
])
def test_the_keep_hint_does_not_fire_on_the_exposed_classes(name):
    assert _r(name=name) == (True, "no_signal")


def test_the_keep_hint_never_creates_a_value():
    assert kp.derive_hedging_policy(LONG_EN, "EN", "SISF GL CRED INC C EUH INC Q", fnd0325=True) == (None, None)


def test_the_minimum_text_length_is_inclusive_at_2000():
    assert _r(text="a" * 1999) == (False, "short_kiid_text")
    assert _r(text="a" * 2000) == (True, "no_signal")


def test_the_factsheet_keeps_or_lets_go():
    assert _r(fs={"error": None, "parse_status": "ok", "own_names": ["Fund (EURHDG) Acc"]}) == (False, "factsheet_marker")
    assert _r(fs={"error": None, "parse_status": "ok", "own_names": ["Fund (EURHDG) Acc", "Fund Acc"]}) == (False, "factsheet_ambiguous")
    assert _r(fs={"error": "OperationalError: x"}) == (False, "factsheet_error")
    assert _r(fs={"error": None, "parse_status": "empty_text", "own_names": []}) == (False, "factsheet_empty_text")
    assert _r(fs={"error": None, "parse_status": "ok", "own_names": []}) == (True, "no_signal")   # no own row: KIID + name decide
    assert _r(fs={"error": None, "parse_status": "ok", "own_names": ["Fund (CASH) Acc"]}) == (True, "no_signal")


def test_the_decision_evaluates_the_switch_on_derivation_whatever_the_live_switch(switch):
    switch(False)
    # the old name rule reads "H INC" as hedged; the switch-ON derivation does not, so the label has no support
    assert _r(name="CGR GLOB H INC OP Z EUR ACC") == (True, "no_signal")


def test_decide_reads_the_factsheet_only_when_it_can_change_the_answer():
    calls = []

    def load():
        calls.append(1)
        return {"error": None, "parse_status": "ok", "own_names": ["Fund (EURHDG) Acc"]}
    assert kp.decide_hedging_retraction("Hedged", LONG_EN, "OK", "EN", "FUND X HEDGED", None, load, enabled=True)[:2] == (False, "derivation:HEDGING_FROM_NAME")
    assert calls == []
    assert kp.decide_hedging_retraction("Hedged", LONG_EN, "OK", "EN", "FUND X EUR", None, load, enabled=True)[:2] == (False, "factsheet_marker")
    assert calls == [1]


def test_decide_turns_a_read_exception_into_a_kept_label():
    def boom():
        raise RuntimeError("db down")
    retract, why, fs = kp.decide_hedging_retraction("Hedged", LONG_EN, "OK", "EN", "FUND X EUR", None, boom, enabled=True)
    assert (retract, why) == (False, "factsheet_error") and fs["error"].startswith("RuntimeError")


def test_decide_with_the_switch_off_never_reads_anything(switch):
    switch(False)
    called = []
    assert kp.decide_hedging_retraction("Hedged", LONG_EN, "OK", "EN", "FUND X EUR", None, lambda: called.append(1))[:2] == (False, "off")
    assert called == []


# ---------------------------------------------------------------- switch OFF = the old derivation
@pytest.mark.parametrize("text, lang, name", [
    (CASH_ES, "ES", "FUND X EUR ACC"),
    (LONG_EN, "EN", "CGR GLOB H INC OP Z EUR ACC"),
    (LONG_EN, "EN", "JANUS H BALANCED A2 HEDGE ACC"),
    ("", None, "FUND X H ACC"),
])
def test_switch_off_derivation_equals_the_forced_off_derivation(switch, text, lang, name):
    switch(False)
    assert kp.derive_hedging_policy(text, lang, name) == kp.derive_hedging_policy(text, lang, name, fnd0325=False)


# ---------------------------------------------------------------- the natural-currency default (moved from pipeline.py, behaviour unchanged)
@pytest.mark.parametrize("fc, geo, name, expected", [
    ("EUR", "Europa", "FUND X EUR ACC", "UNHEDGED"),
    ("EUR", "Global", "FUND X", "UNHEDGED"),
    ("USD", "EEUU", "FUND X USD", "UNHEDGED"),
    ("GBP", "Reino Unido", "FUND X", "UNHEDGED"),
    ("JPY", "Japón", "FUND X", "UNHEDGED"),
    ("CHF", "Suiza", "FUND X", "UNHEDGED"),
    ("USD", "Europa", "FUND X", None),                  # not a natural pair
    ("EUR", "EEUU", "FUND X", None),
    ("EUR", "Europa", "FUND X EURH ACC", None),         # hedge signal in the name
    ("EUR", "Europa", "FUND X EURHDG", None),           # no internal \b (R-5)
    ("EUR", "Europa", "FUND X Hedged", None),
    ("EUR", "Europa", "FONDO X CUBIERTO", None),
    ("EUR", None, "FUND X", None),
    (None, "Europa", "FUND X", None),
])
def test_natural_currency_hedging_default(fc, geo, name, expected):
    assert natural_currency_hedging_default(fc, geo, name) == expected
