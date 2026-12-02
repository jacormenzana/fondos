# -*- coding: utf-8 -*-
"""Pure tests of the share-class access predicate (FND-0475 S4, shared/class_access.py). No DB, no network, no files (R-7)."""
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from shared import class_access as ca  # noqa: E402

CAP = 10_000.0
TODAY = date(2026, 12, 2)


def _t(min_initial, ccy="EUR", source="own_row", as_of=date(2026, 11, 11), stem="FUNDSMITH EQUITY"):
    return {"min_initial": min_initial, "min_ccy": ccy, "min_source": source, "as_of": as_of, "name_stem": stem}


def _kid(restriction=None, kmin=None, kccy=None):
    return {"investor_restriction": restriction, "kid_min_initial": kmin, "kid_min_ccy": kccy}


def test_the_db_minimum_against_the_cap_nominal_and_inclusive():
    assert ca.class_verdict(_t(10_000.0), _kid(), None, CAP, TODAY)["verdict"] == ca.ACCESSIBLE
    assert ca.class_verdict(_t(10_001.0, "USD"), _kid(), None, CAP, TODAY)["verdict"] == ca.INACCESSIBLE
    assert ca.class_verdict(_t(0.0), _kid(), None, CAP, TODAY)["verdict"] == ca.ACCESSIBLE


def test_an_unknown_minimum_or_a_conflict_or_no_row_is_unknown():
    assert ca.class_verdict(_t(None, source="conflict"), _kid(), None, CAP, TODAY)["basis"] == "conflict"
    assert ca.class_verdict(_t(None, source=None), _kid(), None, CAP, TODAY)["basis"] == "min_unknown"
    assert ca.class_verdict(None, _kid(), None, CAP, TODAY) == {"verdict": ca.UNKNOWN, "basis": "no_terms", "value": None, "ccy": None, "flags": []}


def test_a_share_count_is_valued_at_the_stored_nav_as_a_flagged_proxy():
    v = ca.class_verdict(_t(1.0, "SHR"), _kid(), 120.5, CAP, TODAY)
    assert (v["verdict"], v["value"]) == (ca.ACCESSIBLE, 120.5) and v["flags"][0].startswith("shares_at_nav")
    assert ca.class_verdict(_t(100.0, "SHR"), _kid(), 120.5, CAP, TODAY)["verdict"] == ca.INACCESSIBLE
    assert ca.class_verdict(_t(1.0, "SHR"), _kid(), None, CAP, TODAY)["basis"] == "shares_no_nav"


def test_the_kid_tie_break_makes_a_disagreeing_db_minimum_unknown():
    v = ca.class_verdict(_t(5_000.0, "USD"), _kid(kmin=100_000.0, kccy="USD"), None, CAP, TODAY)     # iShares D2: DB 5,000, KID / prospectus 100,000
    assert (v["verdict"], v["basis"]) == (ca.UNKNOWN, "kid_disagrees")
    assert ca.class_verdict(_t(5_000.0), _kid(kmin=1_000.0, kccy="EUR"), None, CAP, TODAY)["verdict"] == ca.ACCESSIBLE   # same side: no effect
    assert ca.class_verdict(_t(5_000.0), _kid(kccy="Not_Stated"), None, CAP, TODAY)["verdict"] == ca.ACCESSIBLE


def test_the_restriction_is_reported_and_filters_only_when_switched_on():
    off = ca.class_verdict(_t(0.0), _kid("Institutional Only"), None, CAP, TODAY)
    assert off["verdict"] == ca.ACCESSIBLE and off["flags"] == ["restriction_reported=Institutional Only"]
    on = ca.class_verdict(_t(0.0), _kid("Professional Only"), None, CAP, TODAY, restriction_filter=True)
    assert (on["verdict"], on["basis"]) == (ca.INACCESSIBLE, "restriction")
    assert ca.class_verdict(_t(0.0), _kid("Not_Stated"), None, CAP, TODAY, restriction_filter=True)["verdict"] == ca.ACCESSIBLE


def test_a_stale_factsheet_keeps_its_verdict_flagged():
    v = ca.class_verdict(_t(5_000_000.0, as_of=date(2026, 7, 1)), _kid(), None, CAP, TODAY)
    assert v["verdict"] == ca.INACCESSIBLE and any(f.startswith("stale_factsheet") for f in v["flags"])
    assert not ca.class_verdict(_t(0.0, as_of=date(2026, 8, 4)), _kid(), None, CAP, TODAY)["flags"]      # 120 days exactly: not stale


def test_the_sibling_rule_excludes_an_unknown_only_when_the_sub_fund_has_an_accessible_class():
    verdicts = {"U1": ca.class_verdict(_t(None, source="conflict"), _kid(), None, CAP, TODAY),
                "A1": ca.class_verdict(_t(1_000.0), _kid(), None, CAP, TODAY),
                "I1": ca.class_verdict(_t(5_000_000.0), _kid(), None, CAP, TODAY),
                "U2": ca.class_verdict(_t(None), _kid(), None, CAP, TODAY)}
    keys = {"U1": ("FUNDSMITH", "EQ"), "A1": ("FUNDSMITH", "EQ"), "I1": ("FUNDSMITH", "EQ"), "U2": ("OTHER", "X")}
    eff = ca.apply_sibling_rule(verdicts, keys)
    assert {i: (v["effective"], v["sibling"]) for i, v in eff.items()} == {
        "U1": ("excluded", "A1"), "A1": ("eligible", None), "I1": ("excluded", None), "U2": ("eligible", None)}
    assert ca.exclusion_reason(eff["U1"]) == "class_access: minimum unknown (conflict), accessible sibling A1"
    assert ca.exclusion_reason(eff["I1"]) == "class_access: minimum 5,000,000 EUR above the access cap"
    assert ca.exclusion_reason(eff["A1"]) is None and ca.exclusion_reason(eff["U2"]) is None
    assert ca.best_accessible_sibling("I1", eff, keys) == "A1" and ca.best_accessible_sibling("U2", eff, keys) is None


def test_a_retired_class_never_serves_as_the_sibling():
    verdicts = {"U1": ca.class_verdict(_t(None), _kid(), None, CAP, TODAY), "A_OLD": ca.class_verdict(_t(0.0), _kid(), None, CAP, TODAY)}
    keys = {"U1": ("M", "S"), "A_OLD": ("M", "S")}
    eff = ca.apply_sibling_rule(verdicts, keys, buyable={"U1"})
    assert eff["U1"]["effective"] == "eligible" and ca.best_accessible_sibling("U1", eff, keys, buyable={"U1"}) is None


def test_the_sibling_key_is_the_stem_of_a_coded_row_only():
    assert ca.sibling_key(" Fundsmith Equity Fund ", "T") == "FUNDSMITH EQUITY FUND"
    assert ca.sibling_key("MORGAN STANLEY INVESTMENT FUNDS GLOBAL", None) is None      # an uncoded stem can be a wrapped fragment
    assert ca.sibling_key("", "A") is None and ca.sibling_key(None, None) is None


def test_health_counts():
    verdicts = {"A": ca.class_verdict(_t(0.0), _kid(), None, CAP, TODAY), "C": ca.class_verdict(_t(None, source="conflict"), _kid(), None, CAP, TODAY)}
    h = ca.health_counts(ca.apply_sibling_rule(verdicts, {"A": ("M", "S"), "C": ("M", "S")}))
    assert h == {"accessible": 1, "inaccessible": 0, "unknown": 1, "excluded": 1, "unknown_excluded_by_sibling": 1, "conflict": 1,
                 "kid_disagrees": 0, "stale": 0}


def test_access_note_in_spanish_for_the_report_and_the_promotion_printout():
    eff = ca.apply_sibling_rule({"I": ca.class_verdict(_t(5_000_000.0), _kid(), None, CAP, TODAY),
                                 "S": ca.class_verdict(_t(1.0, "SHR"), _kid(), 50.0, CAP, TODAY),
                                 "U": ca.class_verdict(_t(None, source="conflict"), _kid(), None, CAP, TODAY)},
                                {"I": ("M", "X"), "S": ("M", "X"), "U": ("M", "X")})
    assert ca.access_note(eff["I"], "S") == ("no", "NO accesible: minimo 5,000,000 EUR; alternativa accesible S")
    assert ca.access_note(eff["S"], None) == ("ok", "Accesible: minimo 50 SHR (participaciones valoradas al VL, aproximado)")
    assert ca.access_note(eff["U"], "S") == ("unknown", "Desconocido (conflict) -> excluida con el filtro; alternativa accesible S")
    assert ca.access_note(None, None) == ("na", "N/D")


def test_health_line_names_the_draft_classes_that_cannot_be_bought():
    eff = ca.apply_sibling_rule({"A": ca.class_verdict(_t(0.0), _kid(), None, CAP, TODAY),
                                 "I": ca.class_verdict(_t(50_000.0), _kid(), None, CAP, TODAY),
                                 "R": ca.class_verdict(_t(50_000.0), _kid(), None, CAP, TODAY)}, {})
    line = ca.health_line(eff, active={"A", "I"}, draft=["A", "I"])
    assert "active: accessible 1, inaccessible 1, unknown 0" in line and line.endswith("DRAFT: 1 of 2 not accessible (I)")
    assert ca.health_line(eff, {"A"}, ["A"], failing=["X", "Y"]).endswith("| factsheet downloads failing 3+ runs: 2 (X, Y)")   # FND-0475 S1b
    assert ca.health_line(eff, {"A"}, ["A"], failing=[]).endswith("failing 3+ runs: 0")


def test_the_scorer_applies_the_column_only_with_the_switch_on(monkeypatch):
    import pandas as pd
    from proyecto3.src import fund_scorer as fs
    row = pd.Series({"class_access_reason": "class_access: minimum 50,000 EUR above the access cap", "max_dd": -0.05, "return_ann_real": 0.05})
    monkeypatch.setattr(fs._shared_config, "P3_CLASS_ACCESS_ENABLED", True)
    assert fs.check_hard_filters(row, "Equilibrada") == "class_access: minimum 50,000 EUR above the access cap"
    monkeypatch.setattr(fs._shared_config, "P3_CLASS_ACCESS_ENABLED", False)
    assert fs.check_hard_filters(row, "Equilibrada") != row["class_access_reason"]
    monkeypatch.setattr(fs._shared_config, "P3_CLASS_ACCESS_ENABLED", True)
    assert fs.check_hard_filters(pd.Series({"max_dd": -0.05, "return_ann_real": 0.05}), "Equilibrada") is None   # absent column never excludes (PIT frames OFF)
