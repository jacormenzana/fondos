"""
tests/test_manager_groups.py -- shared/manager_groups.py (FND-0492 plan item 0.10; the cap change itself is FND-0490, post-R6).

The house key joins the legal names of one house (the Amundi trio of the 12-08 17:18 DRAFT, the DWS pair of audit item A2), a hosting
ManCo never groups, and the drift list names an unmapped string that shares its first word with another. Pure.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

from shared import manager_groups as mg


def test_the_legal_names_of_one_house_share_a_key():
    assert {mg.group_key(x) for x in ("AMUNDI LUXEMBOURG S.A.", "AMUNDI S.A. (FR)", "AMUNDI ASSET MANAGEMENT", "AMUNDI S.A. (FR)2",
                                      "CPR ASSET MANAGEMENT")} == {"AMUNDI"}
    assert mg.group_key("DWS INVESTMENT S.A. LUXEMBOURG 3") == mg.group_key("DEUTSCHE ASSET MANAGEMENT S.A.") == "DEUTSCHE BANK / DWS"
    assert mg.group_key("JPMorgan") == mg.group_key("JPMORGAN LIQUIDITY FUNDS") == "JPMORGAN"


def test_an_unmapped_name_is_its_own_house_and_similar_first_words_do_not_merge():
    assert mg.group_key("Robeco Institutional Asset Management B.V.") == "ROBECO INSTITUTIONAL ASSET MANAGEMENT B V"
    assert mg.group_key("CREDIT MUTUEL ASSET MANAGEMENT") != mg.group_key("CREDIT SUISSE GESTION, S. G. I. I. C., S. A.")
    assert mg.group_key("ROTHSCHILD AND CO ASSET MANAGEMENT") != mg.group_key("EDMOND DE ROTHSCHILD ASSET MNG FRANCE")
    assert mg.group_key("UBSX CAPITAL") != "UBS"                                     # a prefix matches whole words only


def test_a_hosting_manco_never_groups():
    a = mg.group_key("WAYSTONE MANAGEMENT COMPANY (IE) LIMITED", "IE0000000001")
    b = mg.group_key("WAYSTONE MANAGEMENT COMPANY (IE) LIMITED", "IE0000000002")
    assert a != b and a.startswith(mg.HOSTED)
    assert mg.group_key("WAYSTONE MANAGEMENT COMPANY (LUX) S.A. - GAMCO", "LU1") == mg.group_key("WAYSTONE MANAGEMENT COMPANY (LUX) S.A. - GAMCO", "LU2") == "GAMCO"
    assert mg.group_key("CARNE GLOBAL FUND MANAGERS LUX - APOLLO", "LU3") == "APOLLO"
    assert mg.mapped_group("FUNDPARTNER SOLUTIONS (EUROPE) S.A.") is None              # Pictet's platform hosts others: not PICTET


def test_unknown_and_breaches():
    assert mg.group_key(None) == mg.group_key("  ") == mg.UNKNOWN
    holdings = [("IE00B905SX62", "AMUNDI ASSET MANAGEMENT"), ("LU0442407853", "AMUNDI LUXEMBOURG S.A."),
                ("LU0996179429", "AMUNDI LUXEMBOURG S.A."), ("LU1", "PICTET ASSET MANAGEMENT")]
    assert mg.breaches(holdings, 2) == {"AMUNDI": ["IE00B905SX62", "LU0442407853", "LU0996179429"]}
    assert mg.breaches(holdings, 3) == {}


def test_drift_names_an_unmapped_string_that_shares_its_first_word():
    assert mg.drift(["ROBECO INSTITUTIONAL", "ROBECO LUXEMBOURG S.A.", "AMUNDI S.F.", "CARNE GLOBAL X", "CARNE GLOBAL Y", "AXA IM"]) == \
        ["ROBECO INSTITUTIONAL", "ROBECO LUXEMBOURG S.A."]
    assert mg.drift(["AMUNDI NEW ENTITY IRELAND", "AMUNDI LUXEMBOURG S.A."]) == []        # a new legal name of a mapped house is covered


def test_the_groups_report_flags_the_house_breach_the_raw_string_misses():
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("report_integrity_g", root / "scripts" / "audit" / "p3" / "report_integrity.py")
    ri = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ri)
    holdings = [("IE00B905SX62", "AMUNDI ASSET MANAGEMENT"), ("LU0442407853", "AMUNDI LUXEMBOURG S.A."), ("LU0996179429", "AMUNDI LUXEMBOURG S.A.")]
    lines = ri._groups_report([("d1", "DRAFT", holdings)], holdings + [("X1", "ROBECO A"), ("X2", "ROBECO B")], 2)
    text = "\n".join(lines)
    assert "exceso por cadena bruta 0, por casa 1" in text and "AMUNDI: 3 fondos > 2" in text
    assert "Drift (cadenas sin mapear que comparten primera palabra con otra): 2" in text
