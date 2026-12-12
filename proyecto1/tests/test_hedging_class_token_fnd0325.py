# proyecto1/tests/test_hedging_class_token_fnd0325.py
# -*- coding: utf-8 -*-
"""FND-0325 S7 - the share class's own hedge token in its name ("A EURHDG ACC", "EURH AC") sets Hedging_Policy 'Hedged' before the KIID text.
R-7: pure, no DB, no pipeline import.

Root cause (measured 2026-12-12): the name patterns need a word boundary before HDG / HEDGED, which "EURHDG" has not (R-5), and the KIID text that decides
first describes the portfolio against its base currency ("hedging approach: typically unhedged"), so 88 active EUR classes with the token were stored NULL
or 'Unhedged'. Behind HEDGING_CLASS_TOKEN_ENABLED (ships False): switch OFF = the old behaviour, bit for bit.
"""
import os
import sys

_ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
for _p in (_ROOT, os.path.join(_ROOT, "proyecto1")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import pytest  # noqa: E402

from core import kiid_parser as kp  # noqa: E402

PORTFOLIO_UNHEDGED_EN = ("The sub-fund invests in Japanese equities. Currencies sub-fund base currency: JPY. Currencies of asset denomination: any. "
                         "Hedging approach: typically unhedged. Shares of the sub-fund may be redeemed on demand. ") * 25
PORTFOLIO_UNHEDGED_ES = ("El subfondo invierte en renta variable japonesa. Divisas moneda base del subfondo: JPY. Enfoque de cobertura: normalmente "
                         "sin cobertura. Las acciones del subfondo se pueden reembolsar previa solicitud. ") * 25
PLAIN_EN = "The fund invests in equities of European companies and aims at long-term growth of capital. " * 40


@pytest.fixture
def switch(monkeypatch):
    from shared import config

    def _set(on: bool):
        monkeypatch.setattr(config, "HEDGING_CLASS_TOKEN_ENABLED", on, raising=False)
    return _set


def test_switch_is_on_by_owner_order_20261212():
    from shared import config
    assert config.HEDGING_CLASS_TOKEN_ENABLED is True


# ---------------------------------------------------------------- the token
@pytest.mark.parametrize("name, expected", [
    ("MAN DYNAMIC INC D EURHDG ACC", "HEDGED"),
    ("EVLI SHO CORP BOND IB EURH ACC", "HEDGED"),
    ("BGF US FLEXIBL EQ A2 EURHD AC", "HEDGED"),
    ("ALGEBRIS IG FINCRED I EUR H AC", "HEDGED"),
    ("JPM EMERGING EQ A EUR HDG ACC", "HEDGED"),
    ("SEILERN AMERICA HR (EURHDG)", "HEDGED"),
    ("ALLIANZ BEST AT EURHEDGED ACC", "HEDGED"),
    ("ALGEBRIS FINNCL INC I USDH ACC", "HEDGED"),
    ("ACME EUR HIGH YIELD A EUR ACC", None),          # H followed by letters: not a token
    ("ACME GLOBAL EQUITY A EUR ACC", None),
    ("ACME FUND EURHDG USDH ACC", None),              # two different tokens: ambiguous
    (None, None),
])
def test_class_token(name, expected):
    assert kp.hedging_from_class_token(name, enabled=True)[0] == expected


def test_switch_off_gives_nothing(switch):
    switch(False)
    assert kp.hedging_from_class_token("MAN DYNAMIC INC D EURHDG ACC") == (None, None)


# ---------------------------------------------------------------- the derivation
@pytest.mark.parametrize("text, lang, name", [
    (PORTFOLIO_UNHEDGED_EN, "EN", "JPM JAPAN STRATEG A EURHDG ACC"),
    (PORTFOLIO_UNHEDGED_ES, "ES", "JPM EMERGING EQ A EUR HDG ACC"),
    (PLAIN_EN, "EN", "MAN DYNAMIC INC D EURHDG ACC"),
    ("", None, "ACME FUND HEDGED EUR"),
    (PLAIN_EN, "EN", "ACME GLOBAL EQUITY A EUR ACC"),
])
def test_switch_off_derivation_equals_the_forced_off_derivation(switch, text, lang, name):
    switch(False)
    assert kp.derive_hedging_policy(text, lang, name) == kp.derive_hedging_policy(text, lang, name, class_token=False)


def test_off_keeps_the_old_values():
    assert kp.derive_hedging_policy(PORTFOLIO_UNHEDGED_EN, "EN", "JPM JAPAN STRATEG A EURHDG ACC", class_token=False)[0] == "UNHEDGED"
    assert kp.derive_hedging_policy(PLAIN_EN, "EN", "MAN DYNAMIC INC D EURHDG ACC", class_token=False) == (None, None)


def test_on_the_token_decides_before_the_portfolio_text():
    tag = "HEDGING_FROM_NAME_CLASS_TOKEN"
    assert kp.derive_hedging_policy(PORTFOLIO_UNHEDGED_EN, "EN", "JPM JAPAN STRATEG A EURHDG ACC", class_token=True) == ("HEDGED", tag)
    assert kp.derive_hedging_policy(PORTFOLIO_UNHEDGED_ES, "ES", "JPM EMERGING EQ A EUR HDG ACC", class_token=True) == ("HEDGED", tag)
    assert kp.derive_hedging_policy(PLAIN_EN, "EN", "MAN DYNAMIC INC D EURHDG ACC", class_token=True) == ("HEDGED", tag)


def test_on_without_a_token_nothing_changes():
    for text, lang, name in ((PORTFOLIO_UNHEDGED_EN, "EN", "JPM JAPAN STRATEG A JPY ACC"), (PLAIN_EN, "EN", "ACME GLOBAL EQUITY A EUR ACC"),
                             ("", None, "ACME FUND HEDGED EUR")):
        assert (kp.derive_hedging_policy(text, lang, name, class_token=True)
                == kp.derive_hedging_policy(text, lang, name, class_token=False))


@pytest.mark.parametrize("on", [False, True])
@pytest.mark.parametrize("text, name", [
    (PORTFOLIO_UNHEDGED_EN, "JPM JAPAN STRATEG A EURHDG ACC"),
    (PORTFOLIO_UNHEDGED_ES, "JPM EMERGING EQ A EUR HDG ACC"),
    (PLAIN_EN, "MAN DYNAMIC INC D EURHDG ACC"),
    (PLAIN_EN, "ACME GLOBAL EQUITY A EUR ACC"),
])
def test_parse_kiid_generic_and_the_derivation_agree(switch, on, text, name):
    """What a P1 pass persists (parse_kiid_generic) equals the one derivation the drift check, M1 and the retraction read."""
    switch(on)
    parsed = kp.parse_kiid_generic(text, fund_name=name)
    assert (parsed.get("Hedging_Policy") or None) == kp.derive_hedging_policy(text, parsed.get("Language"), name)[0]
    if on and kp.hedging_from_class_token(name)[0]:
        assert "HEDGING_FROM_NAME_CLASS_TOKEN" in (parsed.get("Inference_Trace") or "")


def test_retraction_keeps_a_stored_hedged_with_the_token_when_on(switch):
    switch(True)
    keep, why = kp.hedging_retraction("Hedged", PLAIN_EN, "OK", "EN", "MAN DYNAMIC INC D EURHDG ACC", None, None, enabled=True)
    assert keep is False and why == "derivation:HEDGING_FROM_NAME_CLASS_TOKEN"
