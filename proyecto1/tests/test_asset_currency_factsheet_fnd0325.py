"""FND-0325 S4 (option A, owner 2026-12-08): the DB factsheet fallback of Asset_Currency -- the tier (classify_utils.resolve_asset_currency_factsheet), the class
it reads (pick_acy_edition_class), the switch and its wiring. Pure (R-7): no pipeline or core.io import; the wiring is checked on the source text."""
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

PARAMS = {"single_share": 0.70, "min_known_share": 0.50, "min_editions": 1}


def _ed(shares, valid=True, as_of=date(2026, 11, 30)):
    return {"valid": valid, "shares": shares, "as_of": as_of, "data_as_of": date(2026, 10, 31)}


def _run(value=None, editions=(), stored=(None, None), status="OK"):
    return cu.resolve_asset_currency_factsheet(value, None, editions=list(editions), edition_isin="LU0000000001", stored_value=stored[0],
                                               stored_source=stored[1], kiid_status=status, params=PARAMS)


# ── switch and parameters ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_on_with_the_owner_parameters():
    assert cfg.ASSET_CURRENCY_FACTSHEET_ENABLED is True               # owner order 2026-12-12
    assert cfg.ASSET_CURRENCY_FACTSHEET_SINGLE_SHARE == 0.70            # D of the S3 pre-registration
    assert cfg.ASSET_CURRENCY_FACTSHEET_MIN_EDITIONS == 1               # owner decision 4
    assert {k: v for k, v in m1.acy_factsheet_params().items() if k in PARAMS} == PARAMS
    assert m1.acy_factsheet_params()["coherence"] is True and m1.acy_factsheet_params()["null_policy"] is True     # FND-0325 fixes (a), (b): ON 2026-12-16


def test_registry_declares_the_live_fallback():
    p = sp.policy("Asset_Currency")
    assert p.m2_status == "enforced:ASSET_CURRENCY_FACTSHEET_ENABLED"
    assert set(p.allowed_states) == {sp.NOT_DISCOVERED, sp.SECONDARY_HELD}
    assert sp.SOURCE_VALUE_STATE["asset_currency_source"]["factsheet"] == sp.SECONDARY_HELD


# ── the tier ───────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_single_currency_at_or_above_the_threshold():
    v, s, dq = _run(editions=[_ed({"USD": 0.70, "EUR": 0.25, "UNKNOWN": 0.05})])
    assert (v, s) == ("USD", "factsheet")
    assert dq[0] == cu.ACY_DQ_APPLIED and dq[1:3] == ("INFERRED", "INFO") and "LU0000000001" in dq[3]


def test_below_the_threshold_is_mcy():
    assert _run(editions=[_ed({"USD": 0.62, "JPY": 0.12, "GBP": 0.10, "EUR": 0.16})])[:2] == ("MCY", "factsheet")


def test_unknown_share_counts_against_the_top_share():
    assert _run(editions=[_ed({"USD": 0.65, "UNKNOWN": 0.35})])[:2] == ("MCY", "factsheet")


def test_any_iso_code_the_factsheet_maps_is_written():
    assert _run(editions=[_ed({"HKD": 0.80, "CNY": 0.20})])[:2] == ("HKD", "factsheet")


@pytest.mark.parametrize("case", [
    dict(value="EUR"),                                       # the primary gave a value this pass
    dict(stored=("USD", "kiid")),                            # a stored value the tier did not write
    dict(stored=("USD", None)),                              # a stored value whose source is not derived yet
    dict(stored=("USD", "unreproduced")),
    dict(status="WRONG_DOC"),
])
def test_never_overrides_the_primary_or_a_value_it_did_not_write(case):
    value = case.get("value")
    stored = case.get("stored", (None, None))
    out = _run(value=value, editions=[_ed({"GBP": 1.0})], stored=stored, status=case.get("status", "OK"))
    assert out == (value, None, None)


def test_unusable_edition_writes_nothing():
    assert _run(editions=[_ed({"USD": 0.40, "UNKNOWN": 0.60})]) == (None, None, None)      # mapped share below ACY_MIN_KNOWN_SHARE
    assert _run(editions=[_ed({"USD": 1.0}, valid=False)]) == (None, None, None)
    assert _run(editions=[]) == (None, None, None)


def test_a_stored_factsheet_value_is_retained_with_a_warn_when_the_edition_goes():
    v, s, dq = _run(editions=[], stored=("USD", "factsheet"))
    assert (v, s) == ("USD", "factsheet") and dq[0] == cu.ACY_DQ_RETAINED and dq[1] == "WARN"


def test_a_stored_factsheet_value_follows_its_edition_and_is_quiet_when_unchanged():
    assert _run(editions=[_ed({"USD": 0.9, "EUR": 0.1})], stored=("USD", "factsheet")) == ("USD", "factsheet", None)
    v, s, dq = _run(editions=[_ed({"USD": 0.5, "EUR": 0.5})], stored=("USD", "factsheet"))
    assert (v, s) == ("MCY", "factsheet") and dq[0] == cu.ACY_DQ_APPLIED


def test_a_primary_value_replaces_a_stored_factsheet_value():
    assert _run(value="GBP", editions=[_ed({"USD": 1.0})], stored=("USD", "factsheet")) == ("GBP", None, None)


# ── the class it reads ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
FAMILY = [("LU0000000003", "Unhedged", "ACME GLOBAL EQ A USD ACC"),
          ("LU0000000002", "Unhedged", "ACME GLOBAL EQ A EUR ACC"),
          ("LU0000000004", "Hedged", "ACME GLOBAL EQ A EURHDG ACC"),
          ("LU0000000005", None, "ACME GLOBAL EQ B ACC"),
          ("LU0000000006", "Unhedged", "ACME GLOBAL EQ A EURHDG INC")]   # stored Unhedged but a hedge token: excluded
ALL = {i for i, _, _ in FAMILY}


def test_pick_reads_an_unhedged_class_the_fund_itself_first():
    assert cu.pick_acy_edition_class("LU0000000003", FAMILY, ALL) == "LU0000000003"
    assert cu.pick_acy_edition_class("LU0000000004", FAMILY, ALL) == "LU0000000002"       # a hedged class reads its unhedged sibling (lowest ISIN)
    assert cu.pick_acy_edition_class("LU0000000005", FAMILY, ALL) == "LU0000000002"       # NULL hedging is not "unhedged"
    assert cu.pick_acy_edition_class("LU0000000006", FAMILY, ALL) == "LU0000000002"


def test_pick_needs_a_usable_edition_and_an_unhedged_class():
    assert cu.pick_acy_edition_class("LU0000000004", FAMILY, {"LU0000000004", "LU0000000005"}) is None
    assert cu.pick_acy_edition_class("LU0000000004", FAMILY, {"LU0000000003"}) == "LU0000000003"


def test_inputs_follow_the_family():
    ctx = {"family_of": {i: "F1" for i in ALL}, "families": {"F1": FAMILY}, "usable": {"LU0000000002"},
           "editions": {"LU0000000002": [_ed({"USD": 1.0})], "LU0000000004": [_ed({"EUR": 1.0})]}}
    pick, eds = m1.acy_factsheet_inputs("LU0000000004", ctx)
    assert pick == "LU0000000002" and eds[0]["shares"] == {"USD": 1.0}
    assert m1.acy_factsheet_inputs("LU9999999999", ctx) == (None, [])


# ── wiring (text: R-7) ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_pipeline_wiring():
    text = (_ROOT / "proyecto1" / "core" / "pipeline.py").read_text(encoding="utf-8")
    i = text.index("def _acy_factsheet_context(conn):")
    loader = text[i:i + 1600]
    assert 'getattr(_cfg_acy, "ASSET_CURRENCY_FACTSHEET_ENABLED", False)' in loader and "return None" in loader
    assert 'optional_column_present(conn, "asset_currency_source"' in loader
    assert "_acy_fs = _acy_factsheet_context(conn)" in text
    j = text.index("resolve_asset_currency_factsheet(\n")
    call = text[j - 2000:j + 2000]
    assert "_asset_currency_cleared" in call and 'fund_master_record.pop("_asset_currency_cleared", None)' in call
    assert call.index("decide_asset_currency_retraction(") < call.index("resolve_asset_currency_factsheet(")    # after the S2 retraction
    assert 'fund_master_record["Asset_Currency_Source"] = "factsheet"' in call
