# -*- coding: utf-8 -*-
"""Pure tests of the DB monthly factsheet reader (FND-0475, proyecto1/harvest/fmdb_parser.py). No DB, no network (R-7).

Fixtures are trimmed from real factsheet texts (2026-11, catalogue codSus FMDB); amounts and layout are kept, filler lines dropped."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from proyecto1.harvest.fmdb_parser import class_code, name_stem, parse_factsheet, parse_number  # noqa: E402

CAP = 10_000
FILLER = "\n".join(["filler line of the factsheet body"] * 12)
TABLE_HEAD = ("CLASSES REGISTERED IN SPAIN\nMinimum Initial Fees\nClasses ISIN Currency Type share Distri- Initial Exit\n"
              "Initial Subsequent Management Performance* OCF\nbutions Max. Max.\n")


def _doc(title, header, rows):
    return f"PRODUCT REPORT\n{title}\n{FILLER}\n{header}\n{FILLER}\n{TABLE_HEAD}{rows}\n"


PICTET = _doc('PICTET SHORT-TERM MONEY MARKET (EUR) "J" (EUR) ACC LU0474963815 11/11/2026',
              "CNMV 194 INITIAL 50,000,000 EUR\nSUBSEQUENT 0 EUR CLASS 1,398.35663 (mill.) EUR\n"
              "SUSCRIPTION APPLIED IN DB* - MANAGEMENT 0.04% RISK PROFILE -\nREDEMPTION APPLIED IN DB* - DISTRIBUTIONS -\nOGC** (06/19/2026) 0.11% COMPLEXITY INDICATOR -",
              'PICTET SHORT-TERM MONEY MARKET (EUR) "J"\nLU0474963815 EUR Accumulation 50,000,000 0 0.10% - - 0.11% 5.00% 1.00%')
TIKEHAU = _doc('TIKEHAU SHORT DURATION "SF" (EUR) ACC LU2098119287 11/11/2026',
               "- 1623 INITIAL 100 EUR\nSUBSEQUENT 0 EUR CLASS 800.63438 (mill.) EUR\nSUSCRIPTION APPLIED IN DB* 0% MANAGEMENT 0.50% RISK PROFILE CONSERVATIVE\n"
               "REDEMPTION APPLIED IN DB* 0% DISTRIBUTIONS 0.00%\nOGC** (04/27/2026) 0.64% COMPLEXITY INDICATOR NO",
               'TIKEHAU SHORT DURATION "SF" (EUR) ACC FR LU2098119287 EUR Accumulation 50,000 0 - 0.00% 10.00% 0.64% 1.00% 0.00%\n'
               'TIKEHAU SHORT DURATION "SF" (EUR) ACC LU2098119287 EUR Accumulation 100 0 - 0.00% 10.00% 0.64% 1.00% 0.00%')
ELEVA = _doc('ELEVA ABSOLUTE RETURN EUROPE "A1" (EUR) ACC LU1331971769 11/10/2026',
             "- 1350 INITIAL 1 SHRS\nSUBSEQUENT 0 SHRS CLASS 1,018.18293 (mill.) EUR\nSUSCRIPTION APPLIED IN DB* 0% MANAGEMENT 2.00% RISK PROFILE MODERATE\n"
             "OGC** (05/12/2026) 2.1% COMPLEXITY INDICATOR NO",
             'ELEVA ABSOLUTE RETURN EUROPE "A1" (EUR)\nLU1331971769 EUR Accumulation 1 0 - - 20.00% 2.10% 3.00% 0.00%\n'
             'ELEVA ABSOLUTE RETURN EUROPE "A1" (EUR)\nLU1331971769 EUR Accumulation 1 0 - - 20.00% 2.10% 3.00% 0.00%')
HSBC = _doc('HSBC GIF INDIAN EQUITY "AC" (USD) ACC LU0164881194 11/11/2026',
            "- 137 INITIAL 5,000 USD\nSUBSEQUENT 0 USD\nSUSCRIPTION APPLIED IN DB* 0%",
            'HSBC GIF INDIAN EQUITY "AC" (USD) ACC LU0164881194 USD Accumulation 5,000 0 - - - 1.90% 5.00% 0.00%\n'
            'HSBC GIF INDIAN EQUITY "AC" (SGD) ACC LU0164881194 SGD Accumulation 50,000 0 - - - 1.90% 5.00% 0.00%\n'
            'HSBC GIF INDIAN EQUITY "AC" (EUR) ACC FR LU0164881194 EUR Accumulation 5,000 0 - - - 1.90% 5.00% 0.00%')
OSTRUM = _doc('OSTRUM CREDIT ULTRA SHORT PLUS "N" (EUR) ACC FR0014002LE9 11/11/2026',
              "- 2001 INITIAL 0 EUR\nSUBSEQUENT 0 EUR",
              'OSTRUM CREDIT ULTRA SHORT PLUS "N" (EUR) ACC FR0014002LE9 EUR Accumulation 500,000 0 - - 0.00% 0.27% 0.00% 0.00%\n'
              'OSTRUM CREDIT ULTRA SHORT PLUS "N" (EUR) ACC FR FR0014002LE9 EUR Accumulation 0 0 - - 20.00% 0.27% 2.00% 5.00%')


def test_numbers():
    assert parse_number("1,000,000", "EN") == 1_000_000
    assert parse_number("1.000.000", "ES") == 1_000_000
    assert parse_number("0", "EN") == 0.0 and parse_number("0.00%", "EN") == 0.0 and parse_number("0,00%", "ES") == 0.0
    assert parse_number("-", "EN") is None and parse_number("", "ES") is None and parse_number(None, "EN") is None
    assert parse_number("0.08%", "EN") == 0.08 and parse_number("1,08%", "ES") == 1.08
    assert parse_number("5.000.0000", "ES") == "MALFORMED"


def test_single_row_with_wrapped_name():
    r = parse_factsheet(PICTET, "LU0474963815", "EN", cap=CAP)
    assert r["as_of"] == "2026-11-11"                       # EN copies print MM/DD/YYYY
    assert (r["min_initial"], r["min_ccy"], r["min_source"]) == (50_000_000, "EUR", "own_row")
    assert r["class_code"] == "J" and r["name_stem"] == "PICTET SHORT TERM MONEY MARKET EUR"
    assert r["ocf_pct"] == 0.11 and r["entry_applied_pct"] is None       # "-" is unknown, never 0
    row = r["class_table"][0]
    assert row["name_src"] == "previous_line" and row["entry_max"] == 5.0 and row["mgmt"] == 0.10


def test_duplicate_rows_across_the_cap_are_a_conflict():
    # Tikehau SF: two registrations of the same ISIN (50,000 and 100). Rows that would give different verdicts are a conflict, not "first row wins".
    r = parse_factsheet(TIKEHAU, "LU2098119287", "EN", cap=CAP)
    assert r["min_source"] == "conflict" and r["min_initial"] is None and r["parse_status"] == "min_unknown"
    assert r["hdr_min"] == 100 and r["own_rows"] == 2 and "own_rows_disagree" in r["reasons"]
    # Ostrum N: the header (0) is wrong here (the manager states 500,000), which is why the header does not settle such rows.
    r = parse_factsheet(OSTRUM, "FR0014002LE9", "EN", cap=CAP)
    assert r["min_source"] == "conflict" and r["min_initial"] is None


def test_duplicate_rows_in_other_dealing_currencies_use_the_header_currency():
    r = parse_factsheet(HSBC, "LU0164881194", "EN", cap=CAP)
    assert (r["min_initial"], r["min_ccy"], r["min_source"]) == (5_000, "USD", "own_row")


def test_agreeing_duplicates_and_share_units():
    r = parse_factsheet(ELEVA, "LU1331971769", "EN", cap=CAP)
    assert (r["min_initial"], r["min_ccy"]) == (1, "SHR") and r["as_of"] == "2026-11-10"
    assert r["own_rows"] == 2 and "own_rows_disagree" not in r["reasons"]
    assert r["class_code"] == "A1" and r["name_stem"] == "ELEVA ABSOLUTE RETURN EUROPE"


def test_share_count_duplicates_keep_the_highest():
    doc = _doc('X FUND "I" (EUR) ACC FR0000000001 11/11/2026', "- 1 INITIAL 1 SHRS",
               'X FUND "I" (EUR) ACC FR FR0000000001 EUR Accumulation 0 0 - - - 0.20% 0.00% 0.00%\n'
               'X FUND "I" (EUR) ACC FR0000000001 EUR Accumulation 1 0 - - - 0.20% 0.00% 0.00%')
    r = parse_factsheet(doc, "FR0000000001", "EN", cap=CAP)
    assert (r["min_initial"], r["min_ccy"], r["min_source"]) == (1, "SHR", "own_row")


def test_header_row_disagreement_on_the_same_side_keeps_the_row_across_is_conflict():
    same = _doc('Y FUND "A" (EUR) ACC LU0000000002 11/11/2026', "- 1 INITIAL 1,000 EUR",
                'Y FUND "A" (EUR) ACC LU0000000002 EUR Accumulation 5,000 0 1.00% - - 1.20% 0.00% 0.00%')
    r = parse_factsheet(same, "LU0000000002", "EN", cap=CAP)
    assert (r["min_initial"], r["min_source"]) == (5_000, "own_row") and "header_row_disagree" in r["reasons"]
    across = same.replace("5,000 0 1.00%", "50,000 0 1.00%")
    r = parse_factsheet(across, "LU0000000002", "EN", cap=CAP)
    assert r["min_source"] == "conflict" and r["min_initial"] is None
    r = parse_factsheet(same, "LU0000000002", "EN")              # no cap given: any disagreement is a conflict
    assert r["min_source"] == "conflict"


def test_dash_is_unknown_zero_is_zero_and_header_fallback():
    doc = _doc('Z FUND "A" (EUR) ACC LU0000000003 11/11/2026', "CNMV 1 INITIAL - EUR\nSUBSEQUENT 0 EUR",
               'Z FUND "A" (EUR) ACC LU0000000003 EUR Accumulation - 0 1.00% - - 1.20% 0.00% 0.00%\n'
               'Z FUND "B" (EUR) ACC LU0000000004 EUR Accumulation 0 0 1.00% - - 1.20% 0.00% 0.00%')
    r = parse_factsheet(doc, "LU0000000003", "EN", cap=CAP)
    assert r["min_initial"] is None and r["parse_status"] == "min_unknown"
    assert next(x for x in r["class_table"] if x["isin"] == "LU0000000004")["min"] == 0.0
    no_table = _doc('W FUND A EUR LU0000000005 11/11/2026', "- 1 INITIAL 2,000 EUR", "").replace(TABLE_HEAD, "")
    r = parse_factsheet(no_table, "LU0000000005", "EN", cap=CAP)
    assert (r["min_initial"], r["min_ccy"], r["min_source"]) == (2_000, "EUR", "header") and "no_class_table" in r["reasons"]


def test_spanish_copy_dates_and_units():
    doc = _doc('V FUND "A1" (EUR) ACC LU0000000006 05/11/2026', "- 1 INICIAL 10 participaciones\nADICIONAL 1 participaciones", "")
    r = parse_factsheet(doc, "LU0000000006", "ES", cap=CAP)
    assert r["as_of"] == "2026-11-05"                         # ES copies print DD/MM/YYYY
    assert (r["min_initial"], r["min_ccy"]) == (10, "SHR")
    doc = _doc('V FUND "A" (EUR) ACC LU0000000007 11/11/2026', "- 1 INICIAL 1.000.000 EUR", "")
    assert parse_factsheet(doc, "LU0000000007", "ES", cap=CAP)["min_initial"] == 1_000_000


def test_no_readable_date_and_empty_text():
    doc = _doc('U FUND "A" (EUR) ACC LU0000000008', "- 1 INITIAL 500 EUR", "")
    r = parse_factsheet(doc, "LU0000000008", "EN", cap=CAP)
    assert r["as_of"] is None and "no_date" in r["reasons"] and r["min_initial"] == 500   # persistence falls back to the download date
    assert parse_factsheet("", "LU0000000008", "EN")["parse_status"] == "empty_text"


def test_name_stem_and_class_code():
    assert name_stem('FUNDSMITH EQUITY FUND "T" (EUR) ACC') == "FUNDSMITH EQUITY FUND"
    assert name_stem("VANGUARD EUROPEAN STOCK INDEX (USD) ACC") == "VANGUARD EUROPEAN STOCK INDEX"
    assert name_stem('ISHARES EURO GOVT BD INDEX (IE) "D" (EUR) ACC') == "ISHARES EURO GOVT BD INDEX"
    assert name_stem("") is None
    assert class_code('FUNDSMITH EQUITY FUND "T" (EUR) ACC') == "T" and class_code("NO CODE HERE") is None


def test_a_name_wrapped_over_three_lines_keeps_its_tail_and_class_code():
    rows = ('MORGAN STANLEY INVESTMENT FUNDS GLOBAL\nLU0360612351 USD Income 0 0 - - - 0.86% 0.00% 0.00%\nBRANDS "ZX" (USD) INC\n'
            'MORGAN STANLEY INVESTMENT FUNDS GLOBAL\nLU0119620176 USD Accumulation 0 0 - - - 0.86% 0.00% 0.00%\nBRANDS "I" (USD) ACC\n'
            'DWS INVEST II GLOBAL EQUITY HIGH CONVICTION\nLU0826453069 EUR Accumulation 2,000,000 0 - - - 0.86% 0.00% 0.00%\n"FC" (EUR) ACC')
    doc = _doc('MORGAN STANLEY INVESTMENT FUNDS GLOBAL BRANDS "I" (USD) ACC LU0119620176 11/11/2026', "INITIAL 0 USD\nSUBSEQUENT 0 USD", rows)
    r = parse_factsheet(doc, "LU0119620176", "EN", cap=CAP)
    assert (r["class_code"], r["name_stem"]) == ("I", "MORGAN STANLEY INVESTMENT FUNDS GLOBAL BRANDS")
    assert [x["name_src"] for x in r["class_table"]] == ["previous_line+next_line"] * 3
    d = parse_factsheet(doc.replace("LU0119620176 11/11", "LU0826453069 11/11"), "LU0826453069", "EN", cap=CAP)
    assert (d["class_code"], d["name_stem"]) == ("FC", "DWS INVEST II GLOBAL EQUITY HIGH CONVICTION")   # (its minimum: a conflict with this header, by design)


def test_the_next_rows_head_is_never_taken_as_a_tail():
    rows = ('ALPHA GLOBAL FUND (EUR) ACC\nLU0000000018 EUR Accumulation 0 0 - - - 1.00% 0.00% 0.00%\n'
            'BETA FUND "R" (EUR) ACC\nLU0000000026 EUR Accumulation 0 0 - - - 1.00% 0.00% 0.00%')
    doc = _doc('ALPHA GLOBAL FUND (EUR) ACC LU0000000018 11/11/2026', "INITIAL 0 EUR\nSUBSEQUENT 0 EUR", rows)
    r = parse_factsheet(doc, "LU0000000018", "EN", cap=CAP)
    assert r["class_code"] is None and r["name_stem"] == "ALPHA GLOBAL FUND"
    assert [x["name_src"] for x in r["class_table"]] == ["previous_line", "previous_line"]
