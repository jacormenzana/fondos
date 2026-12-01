# -*- coding: utf-8 -*-
"""Pure tests of the KID access terms (FND-0475 S3, proyecto1/core/kid_access_terms.py). No DB, no pipeline import (R-7).

Snippets are trimmed from real KID texts (Phase A, 2026-11-30); the whole-universe replay reproduced Phase A's 5 restrictions and 294 of 294
explicit minimums cross-checked against DB."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from proyecto1.core.kid_access_terms import (INSTITUTIONAL, NOT_STATED, PROFESSIONAL, investor_restriction,  # noqa: E402
                                             kid_access_terms, kid_minimum)

PAD = "Este documento le proporciona información fundamental sobre este producto de inversión. " * 3


def test_restrictions_as_phase_a_labelled_them():
    assert investor_restriction("Inversores minoristas objetivo: Reservada a los clientes profesionales conforme a la MIF.")[0] == PROFESSIONAL
    assert investor_restriction("Las participaciones HI (hedged) se reservan exclusivamente para inversores institucionales.")[0] == INSTITUTIONAL
    # LU2471066774: a clean-class condition, still labelled Institutional Only (recorded, never filtered on)
    lu = "El producto está reservado para inversores institucionales e inversores minoristas asesorados por intermediarios"
    assert investor_restriction(lu)[0] == INSTITUTIONAL
    # Owner ruling 2026-12-01: the English order (adjective before noun) is read too; universe-wide it adds exactly LU0573573127.
    assert investor_restriction("The A Classes are exclusively offered to Institutional Investors subscribing for a minimum")[0] == INSTITUTIONAL
    assert investor_restriction("This share class is available only to institutional clients.")[0] == INSTITUTIONAL
    assert investor_restriction("Reserved for professional investors within the meaning of MiFID.")[0] == PROFESSIONAL
    assert investor_restriction("Shares are reserved for investors institutional only")[0] == INSTITUTIONAL
    assert investor_restriction("Suitable for retail and institutional investors.") is None            # no exclusivity word


def test_no_restriction_without_the_exclusivity_word_or_beyond_the_window():
    assert investor_restriction("Dirigido a inversores minoristas e inversores profesionales.") is None
    assert investor_restriction("Reservada " + "x" * 80 + " a clientes profesionales") is None
    assert investor_restriction("solo. Inversores institucionales") is None          # the window never crosses a full stop


def test_minimums():
    assert kid_minimum(PAD + "Inversión mínima inicial: 100.000 EUR") == (100_000.0, "EUR")
    assert kid_minimum("Minimum initial investment amount: USD 5,000,000 is required") is None    # currency before the amount: not read (Phase A rule)
    assert kid_minimum("Minimum initial investment: 5,000,000 USD") == (5_000_000.0, "USD")
    assert kid_minimum("La suscripción mínima es de 1 millón EUR") == (1_000_000.0, "EUR")
    assert kid_minimum("La suscripción mínima es de 1 millón de euros") is None      # "de" between the amount and the unit: not read (Phase A rule)
    assert kid_minimum("importe mínimo inicial de 1 participación") == (1.0, "SHR")
    assert kid_minimum("Mindestanlage 500 €") == (500.0, "EUR")
    assert kid_minimum("Inversión mínima: " + "y" * 150 + " 1.000 EUR") is None      # bounded window (R-6)
    assert kid_minimum("No minimum stated here") is None


def test_terms_and_sentinels():
    t = kid_access_terms(PAD + "Inversión mínima inicial: 100.000 EUR. Reservada a clientes profesionales.")
    assert t == {"investor_restriction": PROFESSIONAL, "kid_min_initial": 100_000.0, "kid_min_ccy": "EUR"}
    assert kid_access_terms(PAD) == {"investor_restriction": NOT_STATED, "kid_min_initial": None, "kid_min_ccy": NOT_STATED}
    for empty in (None, "", "   "):
        assert kid_access_terms(empty) == {"investor_restriction": None, "kid_min_initial": None, "kid_min_ccy": None}
