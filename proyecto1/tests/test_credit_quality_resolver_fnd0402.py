# proyecto1/tests/test_credit_quality_resolver_fnd0402.py
# -*- coding: utf-8 -*-
"""FND-0402 plan v3.2 S1: one Credit_Quality resolver that carries its source, behaviour-identical to the chain it replaced
(derive_credit_quality -> P14 defaults -> BL-B6-HY-KIID -> INTER-17). Pure (R-7: no pipeline.py, no DB).
The whole-universe old-vs-new identity is proven by scripts/audit/p1/credit_quality_replay.py; these tests pin each branch and the pair contract."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[2]
for _p in (_ROOT, _ROOT / "proyecto1"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from core import classify_utils as cu  # noqa: E402

RFF, RFC = "Renta Fija Flexible", "Renta Fija Corto Plazo"
HY_KIID = "El fondo invierte principalmente en bonos con calificación inferior a grado de inversión emitidos por empresas europeas."
IG_ALLOWANCE = ("El fondo invierte al menos dos tercios en bonos con grado de inversión y podrá invertir hasta un 10% en bonos "
                "con calificación inferior a grado de inversión.")


@pytest.mark.parametrize("nature, name, expected", [
    ("Renta Variable", "x equity", ("Not Applicable", "not_applicable")),
    ("Mixtos", "x balanced", ("Not Applicable", "not_applicable")),
    ("Alternativo", "x", ("Not Applicable", "not_applicable")),
    ("Estructurado", "x", ("Not Applicable", "not_applicable")),
    ("Monetario", "x high yield", ("Investment Grade", "regulatory")),
    (RFC, "x high yield short", ("High Yield", "name")),
    (RFC, "x short term", ("Investment Grade", "default")),
    (RFF, "x high yield bond", ("High Yield", "name")),
    (RFF, "x total return bond", ("Mixed", "name")),
    (RFF, "x emerging market debt", ("Mixed", "name")),
    (RFF, "x euro government bond", ("Investment Grade", "name")),
    (RFF, "x euro bond", ("Mixed", "default")),
    ("Restantes", "x", (None, None)),
    (None, "x", (None, None)),
])
def test_derive_reports_the_branch_that_fired(nature, name, expected):
    assert cu.derive_credit_quality_sourced(nature, name, False) == expected
    assert cu.derive_credit_quality(nature, name, False) == expected[0]          # the value-only API is unchanged


def test_compact_hy_token_follows_its_switch():
    assert cu.derive_credit_quality_sourced(RFF, "x highyield", True) == ("High Yield", "name")
    assert cu.derive_credit_quality_sourced(RFF, "x highyield", False) == ("Mixed", "default")


@pytest.mark.parametrize("nature, family, expected", [
    ("Renta Variable", None, ("Not Applicable", "not_applicable")),
    (RFF, None, ("Mixed", "default")),
    (RFC, None, ("Mixed", "default")),
    ("Monetario", None, ("Investment Grade", "regulatory")),
    ("Mixtos", "Income Oriented", ("Not Applicable", "not_applicable")),
    ("Mixtos", "Balanced", ("Mixed", "default")),
    ("Restantes", None, (None, None)),
])
def test_p14_defaults_fill_an_empty_value_with_its_source(nature, family, expected):
    assert cu.resolve_credit_quality(None, None, nature=nature, family=family) == expected


def test_no_aplica_is_normalised_with_its_source():
    assert cu.resolve_credit_quality("No aplica", None, nature=RFF) == ("Not Applicable", "not_applicable")


def test_a_present_value_keeps_its_source():
    assert cu.resolve_credit_quality("Mixed", "name", nature=RFF, kiid_text=HY_KIID) == ("Mixed", "name")   # BL-B6 only lifts IG
    assert cu.resolve_credit_quality("High Yield", "name", nature=RFF) == ("High Yield", "name")


def test_bl_b6_lifts_ig_to_hy_from_the_kiid():
    assert cu.resolve_credit_quality("Investment Grade", "default", nature=RFC, fund_name="X Short Term", kiid_text=HY_KIID) == ("High Yield", "kiid")


@pytest.mark.parametrize("nature, name, text", [
    ("Monetario", "X Liquidity", HY_KIID),                 # FIX-B6-3a: Monetario never
    (RFF, "X Euro Government Bond", HY_KIID),              # FIX-B6-2: IG-primary name guard
    (RFF, "X US Aggregate", HY_KIID),                      # FIX-B6-3b
    (RFC, "X Short Term", IG_ALLOWANCE),                   # FIX-B6-4: an allowance is not a mandate
    (RFC, "X Short Term", None),                           # no text
])
def test_bl_b6_guards(nature, name, text):
    v, s = cu.resolve_credit_quality("Investment Grade", "default", nature=nature, fund_name=name, kiid_text=text)
    assert v == "Investment Grade" and s == "default"


def test_pair_contract_over_every_branch():
    """value None <=> source None; 'Not Applicable' <=> not_applicable; the S1 chain never yields 'factsheet'."""
    natures = ["Renta Variable", "Mixtos", "Alternativo", "Estructurado", "Monetario", RFC, RFF, "Restantes", None]
    names = ["x", "x high yield", "x total return", "x government bond", "x embi"]
    for nat in natures:
        for name in names:
            for text in (None, HY_KIID, IG_ALLOWANCE):
                v, s = cu.resolve_credit_quality(*cu.derive_credit_quality_sourced(nat, name, False), nature=nat, family=None, fund_name=name, kiid_text=text)
                assert (v is None) == (s is None)
                assert (v == "Not Applicable") == (s == "not_applicable")
                assert s is None or (s in cu.CQ_SOURCES and s != "factsheet")


def test_inter17_moves_the_source_with_the_value():
    rec = {"Fund_Nature": "Renta Variable", "Credit_Quality": "High Yield", cu.CQ_SOURCE_KEY: "name", "Fund_Name": "x"}
    cr = cu.validate_all_semantic_consistency(rec)["corrected_record"]
    assert cr["Credit_Quality"] == "Not Applicable" and cr[cu.CQ_SOURCE_KEY] == "not_applicable"


def test_inter17_natures_exclude_mixtos():
    assert cu.CQ_NOT_APPLICABLE_NATURES == {"Renta Variable", "Alternativo", "Estructurado"}


def test_derive_v20_attributes_sets_value_and_source_together():
    rec = cu.derive_v20_attributes({"Fund_Nature": RFF}, "X Global High Yield Bond")
    assert (rec["Credit_Quality"], rec[cu.CQ_SOURCE_KEY]) == ("High Yield", "name")
    rec = cu.derive_v20_attributes({"Fund_Nature": "Restantes"}, "X")
    assert cu.CQ_SOURCE_KEY not in rec
