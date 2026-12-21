# -*- coding: utf-8 -*-
"""FND-0517 S1: the class-level launch date read from KIID text (proyecto1/core/kiid_class_launch.py). Pure (R-7): no pipeline, no database.
The phrasings are the ones the stored texts use (S0a, 2026-12-21)."""
import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from proyecto1.core.kiid_class_launch import class_launch, parse_date  # noqa: E402

TODAY = date(2026, 12, 21)


@pytest.mark.parametrize("text, want, precision", [
    ("The Unit Class was launched on 02/12/2003.", date(2003, 12, 2), "day"),
    ("This share class was launched on 11 June 2001. ", date(2001, 6, 11), "day"),
    ("This share class was launched in January 2015. ", date(2015, 1, 1), "month"),
    ("The class was launched in 1998.", date(1998, 1, 1), "year"),
    ("Share class launch date - 5 September 2003.", date(2003, 9, 5), "day"),
    ("Performance is shown for full calendar years since this share class was launched in 2016 and can be found", date(2016, 1, 1), "year"),
    ("El rendimiento se muestra para años naturales completos desde que se lanzó esta clase de acciones el 04/11/2019 y se puede",
     date(2019, 11, 4), "day"),
    ("Fecha de lanzamiento El Fondo se lanzó el 19/08/1996. Esta clase se lanzó el 03/05/2010.", date(2010, 5, 3), "day"),
    # a line break inside the phrase (the stored texts keep the PDF's lines)
    ("The Fund was launched in February 1999. The share class was\nlaunched in March 2004.", date(2004, 3, 1), "month"),
])
def test_class_level_phrases(text, want, precision):
    got = class_launch(text, today=TODAY)
    assert got is not None and got.launch == want and got.precision == precision


@pytest.mark.parametrize("text", [
    "The Fund was launched in February 1999.",                          # fund level: an older class carries it
    "Fecha de lanzamiento El Fondo se lanzó el 19/08/1996.",
    "The sub-fund was launched on 01/02/2010.",
    "Rentabilidad desde el lanzamiento del producto en 2015.",          # product horizon, no class date
    "The share class was launched. Past performance from 2010.",        # the date is in another sentence
    "",
    None,
])
def test_no_class_level_date(text):
    assert class_launch(text, today=TODAY) is None


def test_two_years_contradict_and_give_no_date():
    assert class_launch("The class was launched in 2010. This share class was launched in 2012.", today=TODAY) is None


def test_the_most_precise_statement_of_one_year_wins():
    got = class_launch("The class was launched in 2010. Share class launch date - 5 September 2010.", today=TODAY)
    assert got.launch == date(2010, 9, 5) and got.precision == "day"


def test_two_different_days_of_one_year_give_no_date():
    assert class_launch("The Unit Class was launched on 02/03/2010. Share class launch date - 5 September 2010.", today=TODAY) is None


def test_a_future_date_is_ignored():
    assert class_launch("The share class was launched on 01/01/2030.", today=TODAY) is None


@pytest.mark.parametrize("s, want", [
    ("31/02/2010", (date(2010, 1, 1), "year")),          # impossible day: the year only
    ("5 de septiembre de 2003", (date(2003, 9, 5), "day")),
    ("enero de 2015", (date(2015, 1, 1), "month")),
    ("02.12.2003", (date(2003, 12, 2), "day")),
    ("1st March 2004", (date(2004, 3, 1), "day")),
    ("soon", None),
])
def test_parse_date(s, want):
    assert parse_date(s) == want
