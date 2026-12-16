"""FND-0325 fixes of 2026-12-15 (owner order: built OFF): (a) the geography coherence check of a factsheet Asset_Currency value, (b) a NULL-policy class reads
its own currency edition. Pure (R-7): no pipeline or core.io import; the wiring is checked on the source text. The cases are the measured ones
(out/audit/fnd0325_fx_fixes/: Fundsmith LU0690374029, Helium LU1112771503, the hedge abbreviations of the 2026-12-15 FX audit)."""
import sys
from datetime import date
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
for _p in (_ROOT, _ROOT / "proyecto1"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import pytest  # noqa: E402

from shared import config as cfg  # noqa: E402
from shared import source_policy as sp  # noqa: E402
from core import classify_utils as cu  # noqa: E402
from core import source_m1 as m1  # noqa: E402

T = {"eur_min_europe": 0.40, "foreign_max_europe": 0.60}
EQ, ALT, FI = "Renta Variable", "Alternativo", "Renta Fija Flexible"


def _ed(shares):
    return {"valid": True, "shares": shares, "as_of": date(2026, 11, 30), "data_as_of": date(2026, 10, 31)}


# ── switches ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_both_fixes_are_on_with_the_measured_thresholds():
    # built OFF 2026-12-15 (71d5e46); ON by owner order 2026-12-16 with the FND-0438 freeze exception
    assert cfg.ASSET_CURRENCY_FACTSHEET_COHERENCE_ENABLED is True
    assert cfg.ASSET_CURRENCY_FACTSHEET_NULL_POLICY_ENABLED is True
    assert cfg.ASSET_CURRENCY_FACTSHEET_EUR_MIN_EUROPE == 0.40 and cfg.ASSET_CURRENCY_FACTSHEET_FOREIGN_MAX_EUROPE == 0.60
    for flag in ("ASSET_CURRENCY_FACTSHEET_COHERENCE_ENABLED", "ASSET_CURRENCY_FACTSHEET_NULL_POLICY_ENABLED"):
        assert flag in cfg.P2_BUNDLE_FLAGS                                  # ON stales the fx family (P3's fx_view_canary)
    controls = sp.policy("Asset_Currency").controls
    assert "config:ASSET_CURRENCY_FACTSHEET_COHERENCE_ENABLED" in controls and "config:ASSET_CURRENCY_FACTSHEET_NULL_POLICY_ENABLED" in controls


# ── (a) coherence ───────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("value, nature, europe, ok", [
    ("EUR", EQ, 0.14, False),      # Fundsmith: Euro 100 % printed, North America 78 %
    ("EUR", EQ, 0.40, True),       # at the threshold: kept
    ("EUR", EQ, 0.90, True),       # a euro-area equity fund
    ("EUR", FI, 0.05, True),       # euro bonds of foreign issuers are EUR: never rejected outside equity
    ("USD", ALT, 0.69, False),     # Helium: USD 99.6 % printed, Europe 69 %, hedged inside
    ("USD", FI, 0.60, False),
    ("USD", FI, 0.59, True),
    ("USD", EQ, 1.00, True),       # equity is never rejected for a foreign currency (real-estate / index classes)
    ("GBP", ALT, 0.95, True),      # a European currency for a European portfolio is legitimately non-EUR
    ("MCY", ALT, 0.95, True),
    ("USD", ALT, None, True),      # no geography: nothing to compare
])
def test_coherence_rule(value, nature, europe, ok):
    got, why = cu.acy_factsheet_coherent(value, nature, europe, **T)
    assert got is ok and (bool(why) is (not ok))


def _ctx(coherence=False, null_policy=False, europe=None, own=None):
    params = {"single_share": 0.70, "min_known_share": 0.50, "min_editions": 1, "coherence": coherence, "null_policy": null_policy, **T}
    return {"params": params, "europe": europe, "own": own or {}, "family_of": {}, "families": {}, "usable": set(), "editions": {}}


def test_the_guard_is_a_no_op_while_both_switches_are_off():
    assert m1.acy_factsheet_guard("LU0690374029", "EUR", EQ, "LU0690374029", _ctx(europe={"LU0690374029": 0.14})) == (True, "")


def test_the_guard_reads_the_funds_geography_else_the_class_it_read():
    ctx = _ctx(coherence=True, europe={"LU0000000002": 0.10})
    assert m1.acy_factsheet_guard("LU0000000001", "EUR", EQ, "LU0000000002", ctx)[0] is False          # the sibling's geography
    ctx["europe"]["LU0000000001"] = 0.90
    assert m1.acy_factsheet_guard("LU0000000001", "EUR", EQ, "LU0000000002", ctx)[0] is True           # the fund's own first


def test_a_null_policy_read_always_passes_the_guard_even_with_coherence_off():
    ctx = _ctx(null_policy=True, europe={"LU1112771503": 0.69}, own={"LU1112771503": (None, "HELIUM SELECTION B EUR ACC")})
    assert m1.acy_factsheet_guard("LU1112771503", "USD", ALT, "LU1112771503", ctx)[0] is False
    ctx["own"]["LU1112771503"] = ("Unhedged", "HELIUM SELECTION B EUR ACC")                           # an Unhedged read: (a) is OFF, no check
    assert m1.acy_factsheet_guard("LU1112771503", "USD", ALT, "LU1112771503", ctx)[0] is True


# ── (b) NULL policy ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("name", ["BGF US FLEX EQUITY FUND HED.E2", "SISF STRATEGIC BO.EUR HE.B ACC", "AB AMERICAN INC PORT I2 EUH AC",
                                  "TROWE PX US SMA CO ANH EUR AC", "NEUBERGER S D E M D IEURHDG AC", "MFS MERIDIAN US VALUE AH1 ACC",
                                  "ALGER AM ASSET GROWTH A EH", "EVLI SHORT CORP BOND B HDG ACC"])
def test_a_hedge_abbreviation_keeps_a_null_policy_class_off_its_own_edition(name):
    assert cu.acy_null_policy_class_ok(None, name) is False


@pytest.mark.parametrize("name", ["PICTET USA INDEX P EUR", "ISHARES US INDEX D EUR", "AF US SH TERM BOND A2 EUR ACC", "POLAR CAPITAL GBL TCH R EUR AC",
                                  "JANUS HH G TECH LEAD H2 EUR AC", "WELLINGTON GL QTY GTH D EUR AC", "ALLIANZ CHINA A-SHAR AT EUR AC"])
def test_names_the_sibling_test_shows_unhedged_are_not_hedge_abbreviations(name):
    assert cu.acy_null_policy_class_ok(None, name) is True
    assert cu.acy_null_policy_class_ok("Unhedged", name) is False          # (b) is only for a NULL policy


FAMILY = [("LU0000000002", "Unhedged", "ACME US EQ A USD"), ("LU0000000005", None, "ACME US EQ B EUR")]


def test_pick_reads_the_null_policy_fund_itself_only_when_asked():
    usable = {"LU0000000002", "LU0000000005"}
    assert cu.pick_acy_edition_class("LU0000000005", FAMILY, usable) == "LU0000000002"                                   # today: the unhedged sibling
    assert cu.pick_acy_edition_class("LU0000000005", FAMILY, usable, own=(None, "ACME US EQ B EUR")) == "LU0000000005"
    assert cu.pick_acy_edition_class("LU0000000005", FAMILY, usable, own=(None, "ACME US EQ B EUR HDG")) == "LU0000000002"
    assert cu.pick_acy_edition_class("LU0000000009", (), {"LU0000000009"}, own=(None, "SOLO US EQ EUR")) == "LU0000000009"   # no family needed
    assert cu.pick_acy_edition_class("LU0000000009", (), set(), own=(None, "SOLO US EQ EUR")) is None                      # its edition must be usable


def test_inputs_offer_the_own_edition_only_with_the_switch_and_a_geography():
    ctx = _ctx(null_policy=False, europe={"LU0474966164": 0.01}, own={"LU0474966164": (None, "PICTET USA INDEX P EUR")})
    ctx["usable"], ctx["editions"] = {"LU0474966164"}, {"LU0474966164": [_ed({"USD": 0.9999})]}
    assert m1.acy_factsheet_inputs("LU0474966164", ctx) == (None, [])
    ctx["params"]["null_policy"] = True
    pick, eds = m1.acy_factsheet_inputs("LU0474966164", ctx)
    assert pick == "LU0474966164" and eds[0]["shares"] == {"USD": 0.9999}
    ctx["europe"] = {}                                                                                  # no geography: no own read
    assert m1.acy_factsheet_inputs("LU0474966164", ctx) == (None, [])


# ── wiring (text: R-7) ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_pipeline_wiring():
    text = (_ROOT / "proyecto1" / "core" / "pipeline.py").read_text(encoding="utf-8")
    assert 'ctx["guard"] = _m1.acy_factsheet_guard' in text
    j = text.index('_acy_ok, _acy_why = _acy_fs["guard"](')
    block = text[j - 400:j + 900]
    assert 'eff.get("Fund_Nature", fund_master_record)' in block                      # R-4: the effective nature
    assert 'if _acy_st[1] == "factsheet":' in block and 'fund_master_record["_asset_currency_cleared"] = True' in block
    assert block.index('_acy_fs["guard"](') < block.index('fund_master_record["Asset_Currency"] = _acy_from_factsheet = _acy_v')
