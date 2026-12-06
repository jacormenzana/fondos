"""FND-0442 Phase 2: the pure pieces of scripts/audit/p1/geo_kiid_global.py (groups, draw-time usability, the sealed draw) and the Q2a guard of
classify_utils.geography_kiid_trace. No database."""
import sys
from collections import Counter
from datetime import date
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent
for _p in (_ROOT, _ROOT / "proyecto1", _ROOT / "scripts" / "audit" / "p1"):
    sys.path.insert(0, str(_p))

import geo_kiid_global as K  # noqa: E402
from core import classify_utils as cu  # noqa: E402

TODAY = date(2026, 12, 6)
PAD = "Datos fundamentales para el inversor. " * 34                         # the KIID objective window starts at character 1200
BENCH_TEXT = PAD + "Objetivos y política de inversión: el fondo trata de superar la rentabilidad del índice MSCI World. Invierte en acciones."
BARE_TEXT = PAD + "Objetivos y política de inversión: el fondo invierte en acciones de empresas de todo el mundo."


def test_the_guard_off_is_the_extractor_as_it_was():
    assert cu.geography_kiid_trace(BENCH_TEXT, benchmark_guard=False) == ("Global", "msci world", "objective")
    assert cu.detect_geography_from_kiid(BENCH_TEXT) == "Global"                          # the switch ships OFF
    assert cu.geography_kiid_trace("", benchmark_guard=False) == (None, None, None)


def test_the_guard_on_returns_none_on_a_benchmark_without_falling_through():
    assert cu.geography_kiid_trace(BENCH_TEXT, benchmark_guard=True) == (None, "msci world", "benchmark_guarded")
    assert cu.geography_kiid_trace(BARE_TEXT, benchmark_guard=True)[0] == cu.geography_kiid_trace(BARE_TEXT, benchmark_guard=False)[0]


def test_the_switch_is_read_by_its_literal_name_and_ships_off():
    import shared.config as cfg
    assert cfg.GEO_KIID_BENCHMARK_GUARD_ENABLED is False
    text = (_ROOT / "proyecto1" / "core" / "classify_utils.py").read_text(encoding="utf-8")
    assert 'getattr(_cfg_catalog, "GEO_KIID_BENCHMARK_GUARD_ENABLED", False)' in text


def test_kiid_groups():
    B = cu.GEO_KIID_BENCHMARK_SIGNALS
    assert K.kiid_group(("Global", "msci world", "objective"), B) == "G1"
    assert K.kiid_group(("Global", "de todo el mundo", "objective"), B) == "G2"
    assert K.kiid_group(("Global", "a escala mundial", "objective"), B) == "G3"
    assert K.kiid_group(("Global", None, "product_name"), B) == "G4"
    assert K.kiid_group(("Global", "estados unidos", "multi_value"), B) == "G4"
    assert K.kiid_group(("Emergentes", "países emergentes", "objective"), B) == "G4"


def _ed(rows, as_of=date(2026, 10, 1)):
    return {"as_of": as_of, "rows": rows}


def test_edition_usability_at_draw_time():
    assert K.edition_usable(_ed([("United States", 60.0), ("Japan", 20.0)]), TODAY)
    assert not K.edition_usable(_ed([("United States", 60.0)], as_of=date(2026, 7, 1)), TODAY)        # older than 120 days
    assert not K.edition_usable(_ed([("United States", 100.5)]), TODAY)                               # a row above 100
    assert not K.edition_usable(_ed([("United States", 60.0), ("Japan", 41.0)]), TODAY)               # total above 100.01
    assert not K.edition_usable(_ed([("Ireland", 70.0), ("Luxembourg", 20.0), ("France", 10.0)]), TODAY)   # domicile-dominated
    assert not K.edition_usable(None, TODAY) and not K.edition_usable(_ed([]), TODAY)
    assert K.edition_usable(_ed([("United States", 60.0), ("Japan", -0.07), ("Ireland", 5.0)]), TODAY)  # weights <= 0 ignored


def _pops():
    pops = {k: [] for k in ("A", "B", "G1", "G2", "G3", "G4")}
    for g, n in (("G1", 300), ("G2", 160), ("G3", 130), ("G4", 40)):
        for i in range(n):
            item = {"isin": f"{g}X{i:08d}", "group": g, "nature_group": ("equity", "bonds")[i % 2], "language": "ES"}
            pops[g].append({**item, "stratum": g})
            if g != "G4":
                pops["A"].append({**item, "stratum": f"{g}|{item['nature_group']}"})
    pops["B"] = [{"isin": f"BB{i:010d}", "nature_group": ("equity", "mixed", "bonds")[i % 3], "language": "ES", "stratum": ("equity", "mixed", "bonds")[i % 3]}
                 for i in range(250)]
    return pops


def test_the_draw_is_sealed_disjoint_and_sized():
    d = K.draw(_pops())
    assert {k: len(v) for k, v in d.items()} == {"holdout_a": 125, "reserve_a": 100, "holdout_b": 80, "reserve_b": 100, "dev": 60}
    sets = [{x["isin"] for x in v} for v in d.values()]
    assert sum(len(s) for s in sets) == len(set().union(*sets))                                       # no ISIN in two samples
    assert min(Counter(x["group"] for x in d["holdout_a"]).values()) >= K.MIN_PER_GROUP_A
    assert Counter(x["group"] for x in d["dev"]) == {"G1": 15, "G2": 15, "G3": 15, "G4": 15}
    assert [x["isin"] for x in d["holdout_a"]] == [x["isin"] for x in K.draw(_pops())["holdout_a"]]   # deterministic


def test_the_sealed_sets_are_refused_before_the_freeze():
    with pytest.raises(PermissionError):
        K.gt.assert_readable("holdout_a", False, sealed=K.SEALED)
    K.gt.assert_readable("dev", False, sealed=K.SEALED)
    assert K.FROZEN_MARKER == "GEO-KIID-GLOBAL-FROZEN"


def test_the_guard_keeps_a_real_global_phrase_after_the_benchmark():
    text = PAD + "Objetivos: superar al índice MSCI World. El fondo invierte en los mercados mundiales de renta variable."
    assert cu.geography_kiid_trace(text, benchmark_guard=True) == ("Global", "mercados mundiales", "objective")
    em = PAD + "Objetivos: superar al índice MSCI World. Invierte principalmente en mercados emergentes."
    assert cu.geography_kiid_trace(em, benchmark_guard=True) == (None, "msci world", "benchmark_guarded")    # never a later group
