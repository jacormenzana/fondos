# proyecto1/tests/test_source_m1_fnd0484.py
# -*- coding: utf-8 -*-
"""FND-0484 slice 1: the M1 cross-checks of the FX trio against the DB factsheet (proyecto1/core/source_m1.py). Pure (R-7: no pipeline.py, no DB).
Covers: the evidence state from the pass's own derivation; the three distances (exact class currency, a PRESENT own-class hedge marker only, the
currency breakdown share); the currency label map (R-1, classify_utils); the registry wiring (switch OFF, INFO codes, Asset_Currency uncalibrated)."""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[2]
for _p in (_ROOT, _ROOT / "proyecto1"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import shared.config as cfg  # noqa: E402
from shared import source_policy as sp  # noqa: E402
from shared.factsheet_evidence import divergence as dv  # noqa: E402
from shared.factsheet_evidence import measures as ms  # noqa: E402
from core import source_m1 as m1  # noqa: E402
from core.classify_utils import factsheet_currency_iso  # noqa: E402

AS_OF = date(2026, 11, 11)
PROFILE = {"as_of": AS_OF, "currency": "EUR", "parser_version": "fmdb_fields 2"}


def cur(rows):
    e = ms.measure_edition(rows, m1.CURRENCY_SPEC)
    e["as_of"] = AS_OF
    return e


def judge(final, derived, *, profile=PROFILE, own=None, edition=None):
    return {j.attribute: j for j in m1.fx_judgements("LU0000000001", final=final, derived=derived, profile=profile, own_names=own,
                                                     currency_edition=edition)}


# ── switch, registry ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_ships_off_and_is_registered_as_dormant_info():
    assert cfg.FACTSHEET_M1_FX_ENABLED is False
    for a, code in (("Fund_Currency", "FCY_SRC_DIVERGENCE"), ("Hedging_Policy", "HDG_SRC_DIVERGENCE"), ("Asset_Currency", "ACY_SRC_DIVERGENCE")):
        p = sp.policy(a)
        assert p.m1_status == f"dormant:{m1.FX_SWITCH}" and p.divergence_code == code and p.divergence_level == "INFO"
        assert not sp.m1_may_emit(a)                                         # switch omitted = OFF
        assert not sp.m1_may_emit(a, {m1.FX_SWITCH: False})
    assert sp.m1_may_emit("Fund_Currency", {m1.FX_SWITCH: True}) and sp.m1_may_emit("Hedging_Policy", {m1.FX_SWITCH: True})
    assert sp.materiality_threshold("Asset_Currency") is None and not sp.m1_may_emit("Asset_Currency", {m1.FX_SWITCH: True})


# ── evidence state ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("final, derived, state", [
    ("Hedged", "HEDGED", sp.EVIDENCED), ("USD", "usd", sp.EVIDENCED), (None, "USD", sp.NOT_DISCOVERED),
    ("Unhedged", None, sp.UNREPRODUCED),                 # the natural-currency default: no primary signal of this pass
    ("EUR", "USD", sp.UNREPRODUCED),
])
def test_primary_state(final, derived, state):
    assert m1.primary_state(final, derived) == state


# ── Fund_Currency ───────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_fund_currency_exact_divergence_and_convergence():
    js = judge({"Fund_Currency": "USD"}, {"Fund_Currency": "USD"})
    j = js["Fund_Currency"]
    assert (j.outcome, j.distance, j.secondary_value, j.as_of, j.extractor_version) == (dv.DIVERGED, 1.0, "EUR", AS_OF, "fmdb_fields 2")
    assert judge({"Fund_Currency": "EUR"}, {"Fund_Currency": "EUR"})["Fund_Currency"].outcome == dv.CONVERGED
    assert judge({"Fund_Currency": "EUR"}, {"Fund_Currency": "EUR"}, profile=None)["Fund_Currency"].reason == "no_secondary"
    assert judge({"Fund_Currency": "EUR"}, {"Fund_Currency": None})["Fund_Currency"].reason == "primary_unreproduced"


# ── Hedging_Policy ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_hedging_only_a_present_marker_is_evidence():
    assert m1.hedging_distance("Unhedged", "HEDGED") == 1.0
    assert m1.hedging_distance("HEDGED", "HEDGED") == 0.0
    assert m1.hedging_distance("Hedged", m1.NO_MARKER) is None          # a class name without H is not an unhedged class
    assert m1.hedging_distance("Unhedged", "AMBIGUOUS") is None


def test_hedging_judgement_from_own_names():
    hp = {"Hedging_Policy": "Unhedged"}, {"Hedging_Policy": "UNHEDGED"}
    j = judge(*hp, own=["FUND X A ACC (EUR HDG)"])["Hedging_Policy"]       # the marker regex is classify_utils' (FND-0325)
    assert (j.secondary_value, j.outcome) == ("HEDGED", dv.DIVERGED)
    assert judge({"Hedging_Policy": "Hedged"}, {"Hedging_Policy": "HEDGED"}, own=["FUND X A ACC (EUR HDG)"])["Hedging_Policy"].outcome == dv.CONVERGED
    assert judge(*hp, own=["FUND X A EUR ACC"])["Hedging_Policy"].reason == "distance_abstains"
    assert judge(*hp, own=None)["Hedging_Policy"].reason == "no_secondary"   # no stored factsheet text


# ── Asset_Currency ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_currency_labels_map_to_iso_without_guessing():
    assert factsheet_currency_iso("United States Dollar") == "USD"
    assert factsheet_currency_iso("  pound   sterling ") == "GBP"
    assert factsheet_currency_iso("Paraguayan guaraní") == "PYG" and factsheet_currency_iso("Icelandic króna") == "ISK"
    assert factsheet_currency_iso("Other") is None and factsheet_currency_iso("WIR Bank") is None and factsheet_currency_iso(None) is None


def test_currency_edition_validity():
    assert cur([("United States Dollar", 2339.92)])["invalid_reason"] == "row_above_max"
    e = cur([("Euro", 60.0), ("United States Dollar", 40.0), ("Euro", -3.0)])
    assert e["valid"] and e["shares"] == {"EUR": 0.6, "USD": 0.4}


def test_asset_currency_distance():
    e = cur([("Euro", 60.0), ("United States Dollar", 40.0)])
    assert m1.asset_currency_distance("EUR", e) == pytest.approx(0.4)
    assert m1.asset_currency_distance("JPY", e) == pytest.approx(1.0)
    assert m1.asset_currency_distance("MCY", e) == pytest.approx(0.6)       # the largest known share
    assert m1.asset_currency_distance("EUR", cur([("Other", 70.0), ("Euro", 30.0)])) is None   # mostly unmapped
    assert m1.asset_currency_distance("EUR", cur([("Euro", 50.0)])) is None                      # invalid (sum out of band)
    assert m1.asset_currency_distance("EUR", None) is None


def test_asset_currency_never_emits_while_uncalibrated():
    js = judge({"Asset_Currency": "EUR"}, {"Asset_Currency": "EUR"}, edition=cur([("United States Dollar", 100.0)]))
    assert js["Asset_Currency"].reason == "materiality_uncalibrated"
    assert dv.emitted(js.values(), {m1.FX_SWITCH: True})[0] == []


def test_switch_on_emits_info_rows_only_for_the_calibrated_pair():
    js = judge({"Fund_Currency": "USD", "Asset_Currency": "EUR"}, {"Fund_Currency": "USD", "Asset_Currency": "EUR"},
               edition=cur([("United States Dollar", 100.0)]))
    issues, logs = dv.emitted(js.values(), {m1.FX_SWITCH: True})
    assert [(i[0], i[1], i[2]) for i in issues] == [("FCY_SRC_DIVERGENCE", "INFO", "INFO")]
    assert [r[1] for r in logs] == [dv.LOG_STEP]
    assert dv.emitted(js.values(), {m1.FX_SWITCH: False}) == ([], [])
