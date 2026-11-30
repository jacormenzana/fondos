# proyecto1/tests/test_derivatives_purpose_fnd0460.py
# -*- coding: utf-8 -*-
"""FND-0460: Derivatives_Usage is the PURPOSE the KIID states (None / Hedging Only / Investment / Both), never imputed.

Before: the parser said YES / NO / LIMITED, classify_utils turned YES into a purpose chosen from Fund_Nature (541 'Both' and 805 'Investment'
came from that map) and the pipeline stored 'None' when nothing was detected (1,136 funds, only 1 with an explicit "no derivatives" text).
The cases below are phrasings measured on the stored KIID texts on 2026-11-30 (shortened, no fund named: P#5).

R-7: no imports of pipeline.py or core.io.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

_TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
_CORE_DIR = os.path.normpath(os.path.join(_TESTS_DIR, "..", "core"))
if _CORE_DIR not in sys.path:
    sys.path.insert(0, _CORE_DIR)

import kiid_parser  # noqa: E402
from kiid_parser import _detect_derivatives_purpose as detect  # noqa: E402

_ROOT = Path(_TESTS_DIR).resolve().parents[1]


@pytest.mark.parametrize("text, expected", [
    # hedging side: hedging, risk or cost reduction, efficient portfolio management
    ("El fondo realiza operaciones con derivados con fines de cobertura.", "Hedging Only"),
    ("Derivados uso: cobertura; gestión eficaz de la cartera. Tipos: consúltese el folleto.", "Hedging Only"),
    ("Los instrumentos derivados se emplean para cubrir los riesgos de divisa con respecto al euro.", "Hedging Only"),
    ("El gestor podrá utilizar derivados para reducir el riesgo o gestionar el fondo de forma más eficiente.", "Hedging Only"),
    ("Derivatives may be used only for hedging.", "Hedging Only"),
    # investment side
    ("Podrán emplearse derivados para fines de inversión.", "Investment"),
    ("El fondo puede invertir en instrumentos derivados (futuros, opciones), en vez de hacerlo directamente en los valores subyacentes.",
     "Investment"),
    ("The fund may use derivatives to gain exposure to bond markets.", "Investment"),
    # both stated
    ("El fondo podrá utilizar derivados para reducir el riesgo o los costes y/o generar ingresos o crecimiento adicionales.", "Both"),
    ("Uso de derivados: a efectos de inversión y para reducir riesgos y costes.", "Both"),
    ("El fondo puede utilizar derivados con fines de cobertura, gestión eficiente de la cartera e inversión.", "Both"),
    ("The fund may use derivatives with the aim of risk or cost reduction or to generate additional capital or income.", "Both"),
    ("The fund may invest up to 10% in derivative instruments for investment, efficient portfolio management or hedging purposes.", "Both"),
    ("La cartera utiliza instrumentos derivados para obtener exposición a tipos de interés y cubrirse frente a determinados riesgos.", "Both"),
    # explicitly none
    ("El fondo no utiliza instrumentos derivados.", "None"),
    ("La cartera no incluye derivados ni instrumentos sin calificación.", "None"),
    ("The fund does not use derivatives.", "None"),
    # "none ... except" is not 'None'
    ("El fondo no utiliza derivados salvo con fines de cobertura.", "Hedging Only"),
    # a mention with no stated purpose is not discovered (P#10): NULL, never a default
    ("La contraparte de un derivado puede incumplir sus obligaciones y originar la correspondiente pérdida.", None),
    ("Aunque la mayor parte de sus posiciones (excluidos los derivados) son componentes del índice de referencia.", None),
    ("El fondo invierte en renta variable europea de gran capitalización.", None),
    # 'derivada de' ("arising from") and the leverage-measurement disclosure are not about the fund's derivatives
    ("El depositario responderá de cualquier pérdida derivada de su negligencia; el fondo cubrirá los gastos.", None),
    ("El apalancamiento se calcula como la suma de los valores nocionales de los derivados y acuerdos de cobertura.", None),
    # a negated purpose does not count
    ("El fondo podrá utilizar derivados con fines de cobertura, no con fines de inversión.", "Hedging Only"),
    ("", None),
    (None, None),
])
def test_derivatives_purpose(text, expected):
    assert detect(text, "ES") == expected


def test_purpose_is_read_in_the_sentence_of_the_mention_only():
    text = ("El fondo invierte en bonos para generar ingresos. Los derivados pueden incrementar las pérdidas. "
            "La cartera tiene cobertura de divisa.")
    assert detect(text, "ES") is None


def test_the_switch_is_on_and_the_legacy_detector_is_the_rollback(monkeypatch):
    from shared import config as cfg
    assert cfg.DERIVATIVES_USAGE_PURPOSE_TEXT_ENABLED is True           # owner order 2026-11-30
    assert kiid_parser._derivatives_purpose_on() is True
    monkeypatch.setattr(cfg, "DERIVATIVES_USAGE_PURPOSE_TEXT_ENABLED", False)
    assert kiid_parser._derivatives_purpose_on() is False
    assert kiid_parser._detect_derivatives_usage("el fondo puede utilizar derivados.", "ES") == "YES"


def test_every_value_is_in_the_domain():
    from shared.config import DOMAIN_VALUES
    for value in ("None", "Hedging Only", "Investment", "Both"):
        assert value in DOMAIN_VALUES["Derivatives_Usage"]


def test_replay_plan_writes_only_the_rows_that_differ():
    sys.path.insert(0, str(_ROOT / "scripts" / "mig" / "fondos"))
    from fnd0460_derivatives_usage_replay import plan
    rows = [
        ("A", "None", "ES", "El fondo invierte en acciones."),                       # imputed default -> NULL
        ("B", "Investment", "ES", "Derivados con fines de cobertura."),              # nature map -> text
        ("C", "Both", "ES", "Podrá utilizar derivados para reducir el riesgo y generar ingresos."),   # already right
        ("D", None, "ES", "El fondo no utiliza instrumentos derivados."),            # explicit none
    ]
    assert plan(rows, detect) == [("A", "None", None), ("B", "Investment", "Hedging Only"), ("D", None, "None")]
