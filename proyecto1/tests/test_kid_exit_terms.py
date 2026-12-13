# -*- coding: utf-8 -*-
"""Pure tests of the KID exit terms (FND-0495, proyecto1/core/kid_exit_terms.py). No DB, no pipeline import (R-7).

The texts are wordings measured on the stored KIDs on 2026-12-13 (shortened, no fund named: P#5)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from proyecto1.core.kid_exit_terms import (INTERVAL_BD, detect_dealing_frequency, is_eltif, kid_exit_terms, redemption_notice)  # noqa: E402

FRIDAYS = ("Los inversores podrán comprar o vender acciones del Fondo cada viernes en el que los bancos suelen estar abiertos al público en Dublín (un «Día hábil»). "
           "En el caso de que un viernes no caiga en un Día hábil, el siguiente Día hábil servirá de Día de negociación. "
           "El plazo para presentar las solicitudes de suscripción es como máximo hasta las 12:00 horas, al menos un (1) Día hábil antes del Día de negociación correspondiente. "
           "El plazo para presentar las solicitudes de reembolso es como máximo hasta las 12:00 horas (Reino Unido), al menos seis (6) Días hábiles antes del Día de negociación. "
           "La liquidación de los reembolsos se producirá cuatro (4) Días hábiles después del Día de negociación correspondiente (T+4). ")
TEMPLATE_ANY_DAY = "Usted puede comprar o vender acciones del producto, sin penalizaciones, cualquier día hábil normal, tal y como se detalla en el Folleto."


def _t(text):
    d = kid_exit_terms(text)
    return d["kid_exit_basis"], d["kid_dealing_interval_bd"], d["kid_redemption_notice_bd"]


def test_a_fixed_dealing_day_beats_the_generic_any_business_day_sentence():
    assert _t(FRIDAYS + TEMPLATE_ANY_DAY) == ("Stated", 5, 6)          # it read Daily; settlement T+4 and the subscription deadline do not count
    assert _t(TEMPLATE_ANY_DAY) == ("Stated", 1, None)


@pytest.mark.parametrize("text, expected", [
    ("Frecuencia de negociación: Puede comprar y vender acciones cada dos semanas, el segundo y el cuarto viernes del mes (o el siguiente día hábil), "
     "y el último día hábil del mes.", "Bi-Weekly"),
    ("The Net Asset Value of this Fund is calculated on each Friday and on each month-end day that is also a business day.", "Weekly"),
    ("Shares may be redeemed every Wednesday.", "Weekly"),
    ("Las participaciones se pueden reembolsar de lunes a viernes.", "Daily"),
    ("Frecuencia de operaciones: Diaria", "Daily"),
    ("Las acciones pueden reembolsarse en cualquier fecha de valoración.", "Daily"),
    ("Las órdenes cursadas a partir de las 15:00 horas o en un día inhábil se tramitarán junto con las realizadas al día siguiente hábil.", "Daily"),
    # a daily NAV can be indicative: it does not prove daily dealing
    ("El valor liquidativo de este Subfondo se calcula diariamente.", None),
    ("The benchmark performance is published every Friday.", None),
])
def test_dealing_wordings(text, expected):
    assert detect_dealing_frequency(text) == expected


@pytest.mark.parametrize("text, days", [
    ("Subscription, redemption and switching orders must be received by the Administrator no later than 4:00 p.m. Irish time seven business days preceding a Dealing Day.", 7),
    ("Las órdenes de reembolso deben recibirse antes de las 11:00, a más tardar un (1) Día Hábil antes del Día de Valoración.", 1),
    ("El producto tiene un plazo de notificación de 12 meses.", 252),
    ("Redemptions require a notice period of 3 months.", 63),
    ("Redemption requests must be sent 30 days in advance.", 22),                    # calendar days
    ("El reembolso exige un preaviso; el período de preaviso de 2 semanas es obligatorio.", 10),
    # not an investor's notice: settlement, a subscription deadline, the fund redeeming its holders
    ("El reembolso se abonará en un plazo de 5 días hábiles.", None),
    ("Las suscripciones se reciben 3 días hábiles antes del día de negociación.", None),
    ("El productor puede cancelar o reembolsar acciones a discreción de los Consejeros, previa notificación con un mínimo de 30 días de antelación a los Accionistas.", None),
    ("Las órdenes de reembolso deben recibirse antes de las 14:00 del Día de Valoración.", None),
])
def test_redemption_notice(text, days):
    got = redemption_notice(text)
    assert (got[0] if got else None) == days


def test_the_vehicle_and_the_lockup():
    assert _t("Este producto es un ELTIF con arreglo al Reglamento (UE) 2015/760.")[0] == "ELTIF"
    assert _t("Investors cannot request the redemption of their shares during the life of the product.")[0] == "No_Redemption"
    assert _t("El reembolso solo es posible transcurridos 36 meses. El plazo de notificación de 12 meses es obligatorio.") == ("No_Redemption", None, 252)
    assert not is_eltif("El fondo puede invertir hasta un 10% de su patrimonio en ELTIF y otros activos.")        # an eligible asset, not the vehicle


def test_not_stated_is_not_null_and_the_interval_domain_is_the_stored_one():
    assert _t("Puede reembolsar su inversión en cualquier momento, según se indica en el folleto.") == ("Not_Stated", None, None)
    for empty in ("", "   ", None):
        assert _t(empty) == (None, None, None)
    from shared.config import DOMAIN_VALUES
    assert set(INTERVAL_BD) == set(DOMAIN_VALUES["Liquidity_Profile"]) - {"Not Applicable"}
