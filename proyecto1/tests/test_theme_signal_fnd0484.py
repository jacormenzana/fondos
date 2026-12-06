# -*- coding: utf-8 -*-
"""FND-0484 log 3609: a theme signal inside a longer matching signal yields to it ('tech' inside 'biotech' / 'medtech'), and the longer signal takes the
shadowed signal's place in the map order. Runs without pipeline.py or core.io (R-7)."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
for p in (ROOT, ROOT / "proyecto1"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from core.classify_utils import THEMATIC_MAP, detect_theme, map_theme_to_sector_focus, match_theme_signal  # noqa: E402
from core.fund_characterizer import THEMATIC_MAP_EXTENDED, detect_theme_extended, documentary_focus  # noqa: E402

TOY = {"tech": "Technology", " ai ": "Artificial Intelligence", "biotech": "Biotechnology", "medtech": "Healthcare"}


@pytest.mark.parametrize("name, theme", [
    ("acme biotech p usd acc", "Biotechnology"),
    ("acme medtech ss ai eur inc", "Healthcare"),          # the covering signal takes 'tech''s slot, ahead of the class code ' ai '
    ("acme tech fund", "Technology"),
    ("acme biotech and tech fund", "Technology"),          # a free 'tech' occurrence keeps its own slot
    ("acme global fund", None), ("", None),
])
def test_a_signal_inside_a_longer_one_yields_to_it(name, theme):
    assert match_theme_signal(name, TOY) == theme


@pytest.mark.parametrize("name, theme", [
    ("pictet biotech p usd acc", "Biotechnology"),
    ("bellevue medtech ss ai eur inc", "Healthcare"),
    ("variopart.gl.medtech p2 eur ac", "Healthcare"),
    ("axa wf fram robotech a acc", "Robotics"),             # its explicit signal, no longer shadowed by 'tech'
    ("ab int tech prtf a eur acc", "Technology"),
    ("bgf fintech a2 (eur) acc", "Technology"),             # no longer signal covers it: unchanged
])
def test_detect_theme_on_real_name_shapes(name, theme):
    assert detect_theme(name) == theme


@pytest.mark.parametrize("name, theme", [
    ("pictet biotech p usd acc", "Biotechnology"),
    ("bellevue medtech ss ai eur inc", "Healthcare / MedTech"),
    ("bgf fintech a2 (eur) acc", "Technology"),
    ("robeco sust water d eur acc", "Water"),
])
def test_detect_theme_extended_on_real_name_shapes(name, theme):
    assert detect_theme_extended(name) == theme


def test_biotech_and_medtech_reach_the_healthcare_sector_focus():
    for theme in (detect_theme("pictet biotech p usd acc"), detect_theme("bellevue medtech ss b usd acc"),
                  detect_theme_extended("bb.a medtech&services b acc")):
        assert map_theme_to_sector_focus(theme) == "Healthcare & Life Sciences"
    assert documentary_focus("dws esg biotech", None, "Renta Variable")[1:] == ("Sector", "Healthcare & Life Sciences")


def test_both_maps_list_the_longer_health_signals():
    assert {"biotech", "medtech"} <= set(THEMATIC_MAP) and {"biotech", "medtech"} <= set(THEMATIC_MAP_EXTENDED)
