# proyecto1/tests/test_credit_quality_s5_checks_fnd0402.py
# -*- coding: utf-8 -*-
"""FND-0402 plan v3.2 S5: the checks of scripts/audit/p1/credit_quality_factsheet_s5.py catch each violation they name, the sealed-sample digest is
order-free, and the PIT overlay holds only value changes. Pure (no DB, R-7)."""
from __future__ import annotations

import importlib.util
import sys
from datetime import date
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
for _p in (_ROOT, _ROOT / "proyecto1"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

_spec = importlib.util.spec_from_file_location("cq_s5", _ROOT / "scripts" / "audit" / "p1" / "credit_quality_factsheet_s5.py")
s5 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(s5)

from shared import credit_breakdown as cb  # noqa: E402

RFC, RFF = "Renta Fija Corto Plazo", "Renta Fija Flexible"
TODAY = date(2026, 12, 5)
P = cb.factsheet_params()


def ed(hy, ig, data_as_of=date(2026, 9, 1)):
    m = cb.edition_measures([("BB", hy), ("BBB", ig)], min_weight=-10.0, sum_min=80.0, sum_max=110.0)
    m["data_as_of"] = data_as_of
    return m


def row(isin, nature, s1, p1, p2=None, e=None):
    return {"isin": isin, "nature": nature, "s1": s1, "p1": p1, "p2": p2 or p1, "edition": e, "in_universe": True, "stored": s1[0]}


HOLD = row("IE00008TZ2E8", RFC, ("Investment Grade", "default"), ("High Yield", "factsheet"), e=ed(82, 18))


def test_a_clean_replay_passes():
    c = s5.checks([HOLD, row("X1", RFF, ("Mixed", "default"), ("Investment Grade", "factsheet"), e=ed(5, 95))], P, TODAY)
    assert c["ok"] and not any(c["violations"].values())


def test_each_violation_is_caught():
    bad = [row("A", "Renta Variable", ("Not Applicable", "not_applicable"), ("High Yield", "factsheet")),
           row("B", RFF, ("High Yield", "name"), ("Mixed", "factsheet")),
           row("C", RFF, ("Mixed", "kiid"), ("Investment Grade", "factsheet"), e=ed(5, 95)),
           row("D", RFC, ("Investment Grade", "default"), ("Investment Grade", "factsheet"), e=ed(5, 95, data_as_of=date(2026, 1, 1))),
           row("E", RFC, ("Investment Grade", "default"), ("High Yield", "factsheet"), p2=("Mixed", "factsheet")),
           row("F", RFC, ("Investment Grade", "default"), ("Not Applicable", "factsheet"))]
    v = s5.checks([HOLD] + bad, P, TODAY)["violations"]
    assert v["outside_rf"] == ["A"] and v["hy_mandate_lowered"] == ["B"] and v["mixed_mandate_to_ig"] == ["C"]
    assert v["ig_guard"] == ["D"]                                  # C's edition is fresh and clean: only the mandate rule catches it
    assert v["not_fixpoint"] == ["E"] and "F" in v["pair"]


def test_the_hold_fund_must_become_high_yield():
    c = s5.checks([row("IE00008TZ2E8", RFC, ("Investment Grade", "default"), ("Investment Grade", "default"))], P, TODAY)
    assert not c["ok"] and c["hold_value"] == "Investment Grade"


def test_the_digest_ignores_the_order():
    assert s5.digest(["B", "A"]) == s5.digest(["A", "B"]) != s5.digest(["A", "C"])
