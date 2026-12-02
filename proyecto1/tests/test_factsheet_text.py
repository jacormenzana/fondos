# -*- coding: utf-8 -*-
"""Pure tests of the page selection for DB factsheets (FND-0475 Slice A, proyecto1/harvest/factsheet_text.py). No DB, no network, no files (R-7)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from proyecto1.harvest.factsheet_text import layout_text, pages_to_read  # noqa: E402

OWN = "LU0690375182"
HEADER = f"PRODUCT REPORT\nFUNDSMITH EQUITY \"T\" (EUR) ACC\n{OWN}\n11/11/2026\nMINIMUM INVESTMENT"
STATS = f"STATISTICS\n{OWN}\nVolatility\n13.60%"
TABLE = f"CLASSES REGISTERED IN SPAIN\nFUNDSMITH \"T\" (USD) INC\nLU2404859584\nUSD\n{OWN}\nEUR"
GLOSSARY = f"GLOSSARY\nDISCLAIMER\n{OWN}"


def test_the_usual_four_page_template_reads_the_header_and_the_table_only():
    assert pages_to_read([HEADER, STATS, TABLE, GLOSSARY], OWN) == [0, 2]


def test_a_table_continuing_on_a_later_page_is_read():
    more = "FUNDSMITH \"I\" (EUR) ACC FR\nLU0690374029\nEUR"
    assert pages_to_read([HEADER, STATS, TABLE, more, GLOSSARY], OWN) == [0, 2, 3]


def test_a_later_page_naming_only_the_own_isin_is_skipped():
    assert pages_to_read([HEADER, TABLE, GLOSSARY, GLOSSARY], OWN) == [0, 1]


def test_no_table_page_reads_every_page():
    assert pages_to_read([HEADER, STATS, GLOSSARY], OWN) == [0, 1, 2]


def test_the_spanish_heading_and_accents_are_recognised():
    es = "CLASES REGISTRADAS EN ESPAÑA\nLU2404859584"
    assert pages_to_read([HEADER, STATS, es, GLOSSARY], OWN) == [0, 2]


def test_the_table_on_the_first_page_is_one_page():
    assert pages_to_read([HEADER + "\n" + TABLE, GLOSSARY], OWN) == [0]


def test_an_empty_document_reads_nothing():
    assert pages_to_read([], OWN) == []


def test_layout_text_joins_in_page_order_and_tolerates_a_missing_text():
    assert layout_text({2: "table", 0: "header", 3: None}) == "header\ntable\n"
