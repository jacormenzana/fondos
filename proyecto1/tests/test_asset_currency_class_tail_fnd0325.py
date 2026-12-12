"""FND-0325 S2: the Asset_Currency class-tail guard (an ISO code that only the share-class tail follows is the class currency, not the portfolio's) and the
retraction of a stored value that only the unguarded detector reproduces, both behind ASSET_CURRENCY_CLASS_TAIL_ENABLED (ships OFF). Pure (R-7): no pipeline or
io import; the pipeline and the writer are read as text. Cases are real names of the 2026-12-08 profile (log 3696) and replay."""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[2]
for _p in (_ROOT, _ROOT / "proyecto1"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import shared.config as cfg  # noqa: E402
from core import classify_utils as cu  # noqa: E402

_PAD = "x" * 250 + " "
NO_SIGNAL_KIID = _PAD + ("El fondo invierte en acciones de empresas de todo el mundo. " * 60)
USD_KIID = _PAD + "estos activos siempre estarán denominados en dólares estadounidenses." + " relleno" * 400


def name(n, guard):
    return cu.detect_asset_currency_from_name(n, class_tail_guard=guard)


# ── the guard ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("fund_name", [
    "DPAM B EQ US DIV SUST B EUR AC",        # truncated ACC
    "JPM US SELECT EQ PLUS A GBP IN",        # truncated INC
    "DWS EMERGING MARKETS EQ ND EUR",        # bare code at the end
    "DWS GLOBAL GROWTH LD (EUR) INC",        # parenthesised
    "CARMIGNAC INVESTISSE.EUR A ACC",        # code, class letter, distribution
    "PIMCO TOT RET BOND USD INV ACC",        # code, class word, distribution
    "PIMCO GLOBAL BOND E ACC USD",           # code after the distribution
    "CAPITAL GRP MS INC LUX BDH-GBP",        # hyphenated
    "THREADNEED UK EQ INC 1 RNA GBP",
])
def test_a_class_tail_code_is_masked_only_with_the_guard(fund_name):
    assert name(fund_name, False) is not None          # the leak: the behaviour before FND-0325
    assert name(fund_name, True) is None


@pytest.mark.parametrize("fund_name, ccy", [
    ("AMUNDI CORE EUR GOV BND AE ACC", "EUR"),          # the fund's name follows the code
    ("UBS(LUX)BOND EUR HIGH YIELD P", "EUR"),
    ("JPM USD LIQUID LVNAV A USD ACC", "USD"),          # the first code is the strategy, the last the class
    ("JPM GBP LIQ LVNAV C GBP ACC A", "GBP"),
    ("SISF EURO GOV BOND A ACC", "EUR"),                # a word is never a class label
    ("AMUNDI CASH EURO A2", "EUR"),
    ("GVC GAESC COLUMB EURO A EUR AC", "EUR"),
    ("PICTET USD GOV BDS I EUR ACC", "USD"),            # the pre-existing suffix rule still holds
    ("UBS CHINA OPP (USD) Q EUR ACC", "USD"),           # another code follows: base currency, not the class label
    ("UBS LEQSV  YLD USD P EURHDG AC", "USD"),
    ("BGF EURO BOND D2 (USD HDG) ACC", "EUR"),          # FIX-ASSET-CCY-1 unchanged
])
def test_a_signal_survives_the_guard(fund_name, ccy):
    assert name(fund_name, True) == ccy


def test_multicurrency_name_is_unchanged():
    assert name("XYZ MULTICURRENCY BOND EUR ACC", True) == cu.ASSET_CURRENCY_MULTI


def test_class_tail_vocabulary():
    assert cu._acy_class_tail("") and cu._acy_class_tail(" AC") and cu._acy_class_tail(") ACC") and cu._acy_class_tail(" A2 ACC")
    assert not cu._acy_class_tail(" GOV BND AE ACC")            # two class-code-shaped tokens: the fund's name
    assert not cu._acy_class_tail(" HIGH YIELD P")              # a word
    assert not cu._acy_class_tail(" Q EUR ACC")                 # another currency follows
    assert not cu._acy_class_tail(" P EURHDG AC")


def test_guard_follows_the_switch(monkeypatch):
    assert cfg.ASSET_CURRENCY_CLASS_TAIL_ENABLED is True            # ON by owner order 2026-12-12
    monkeypatch.setattr(cfg, "ASSET_CURRENCY_CLASS_TAIL_ENABLED", False)
    assert cu.detect_asset_currency_from_name("DPAM B EQ US DIV SUST B EUR AC") == "EUR"
    monkeypatch.setattr(cfg, "ASSET_CURRENCY_CLASS_TAIL_ENABLED", True)
    assert cu.detect_asset_currency_from_name("DPAM B EQ US DIV SUST B EUR AC") is None
    assert cu.derive_asset_currency_source("EUR", NO_SIGNAL_KIID, "DPAM B EQ US DIV SUST B EUR AC") == "unreproduced"


# ── the retraction ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
MIN = cfg.HEDGING_RETRACT_MIN_KIID_CHARS


def test_retracts_a_value_only_the_class_tail_gives():
    assert cu.decide_asset_currency_retraction("EUR", NO_SIGNAL_KIID, "OK", "DPAM B EQ US DIV SUST B EUR AC", MIN) == (True, "class_tail")


@pytest.mark.parametrize("stored, text, status, fund_name, why", [
    (None, NO_SIGNAL_KIID, "OK", "DPAM B EQ US DIV SUST B EUR AC", "no_value"),
    ("EUR", NO_SIGNAL_KIID, "WRONG_DOC", "DPAM B EQ US DIV SUST B EUR AC", "wrong_doc"),
    ("EUR", "too short", "OK", "DPAM B EQ US DIV SUST B EUR AC", "short_kiid_text"),
    ("EUR", None, "OK", "DPAM B EQ US DIV SUST B EUR AC", "short_kiid_text"),
    ("USD", USD_KIID, "OK", "ACME FUND B USD AC", "kiid_signal"),
    ("EUR", NO_SIGNAL_KIID, "OK", "SISF EURO GOV BOND A ACC", "name_signal"),
    ("JPY", NO_SIGNAL_KIID, "OK", "DPAM B EQ US DIV SUST B EUR AC", "not_the_class_tail"),   # an older extractor's value: not this rule's
    ("MCY", NO_SIGNAL_KIID, "OK", "ACME GLOBAL EQUITY A ACC", "not_the_class_tail"),
])
def test_every_other_case_keeps_the_value(stored, text, status, fund_name, why):
    assert cu.decide_asset_currency_retraction(stored, text, status, fund_name, MIN) == (False, why)


def test_retraction_floor_is_the_measured_kiid_floor():
    assert MIN == 2000 and len(NO_SIGNAL_KIID) >= MIN


# ── wiring (text: R-7) ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_pipeline_retracts_behind_the_switch_and_clears_the_source():
    text = (_ROOT / "proyecto1" / "core" / "pipeline.py").read_text(encoding="utf-8")
    i = text.index("decide_asset_currency_retraction(\n")
    block = text[i - 600:i + 2800]                                    # S4 put the factsheet fallback between retraction and source
    assert 'not fund_master_record.get("Asset_Currency") and _asset_currency_class_tail_enabled()' in block
    assert 'eff.get_bd_only("Asset_Currency")' in block
    assert 'fund_master_record["_asset_currency_cleared"] = True' in block and '"ACY_RETRACT"' in block
    assert re.search(r'"Asset_Currency_Source"\] = None if fund_master_record\.get\("_asset_currency_cleared"\)', block)


def test_writer_overwrites_value_and_source_only_on_a_retraction():
    text = (_ROOT / "proyecto1" / "core" / "fund_writer.py").read_text(encoding="utf-8")
    assert "force_acy_retract = record.pop('_asset_currency_cleared', False)" in text
    assert "acy_pol     = 'ow' if force_acy_retract else 'co'" in text
    assert '("Asset_Currency",              record.get("Asset_Currency"),            acy_pol)' in text
    assert 'spec.append(("Asset_Currency_Source", record.get("Asset_Currency_Source"), acy_pol))' in text


# ── the replay uses the same functions ─────────────────────────────────────────────────────────────────────────────────────────────────────
def test_replay_models_one_pass_with_both_guard_states():
    sys.path.insert(0, str(_ROOT / "scripts" / "audit" / "p1"))
    import asset_currency_replay as rp
    leak = "DPAM B EQ US DIV SUST B EUR AC"
    assert rp.replay_fund(leak, "EUR", NO_SIGNAL_KIID, "OK", MIN, guard=False) == {"final": "EUR", "source": "name", "how": "derived"}
    assert rp.replay_fund(leak, "EUR", NO_SIGNAL_KIID, "OK", MIN, guard=True) == {"final": None, "source": None, "how": "retracted:class_tail"}
    assert rp.replay_fund(leak, None, NO_SIGNAL_KIID, "OK", MIN, guard=True)["final"] is None
    assert rp.replay_fund("SISF EURO GOV BOND A ACC", None, NO_SIGNAL_KIID, "OK", MIN, guard=True)["final"] == "EUR"
    assert cfg.ASSET_CURRENCY_CLASS_TAIL_ENABLED is True           # the replay restores the switch it forces
