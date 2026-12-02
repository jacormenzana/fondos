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


# --------------------------------------------------------------------------- S1b pure decisions

from datetime import datetime, timedelta, timezone  # noqa: E402

from proyecto1.harvest import factsheet_text as ft  # noqa: E402

NOW = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)
H = "https://x/getDocumento?codDoc={}&codSus=FMDB"


def _src(status="OK", days_ago=1, href=None, isin="X"):
    return {"status": status, "doc_href": href or H.format(isin), "last_downloaded_at": NOW - timedelta(days=days_ago)}


def test_sha256_is_the_hex_content_address():
    assert ft.pdf_sha256(b"abc") == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


def test_the_empty_guard_judges_the_header_and_table_pages_never_the_glossary():
    long_glossary = "GLOSSARY " * 400
    good_header = HEADER + " x" * 120
    good_table = TABLE + " y" * 120
    assert not ft.is_unreadable([good_header, STATS, good_table, long_glossary], OWN)
    assert ft.is_unreadable(["", STATS, good_table, long_glossary], OWN)           # a scanned header page: the glossary cannot hide it
    assert ft.is_unreadable([good_header, STATS, "CLASSES REGISTERED IN SPAIN", long_glossary], OWN)
    assert ft.is_unreadable([], OWN)


def test_plan_from_state_one_case_per_rule():
    ids = ("NEW", "FRC", "RET", "HREF", "OLD", "NF", "EMP", "WH", "CAN", "SK")
    t = {i: ("EN", H.format(i)) for i in ids}
    sources = {"FRC": _src("FORCE_REFRESH", isin="FRC"), "RET": _src("RETIRED", isin="RET"), "HREF": _src(href="https://x/old"),
               "OLD": _src(days_ago=30, isin="OLD"), "NF": _src("NOT_FOUND", days_ago=2, isin="NF"), "EMP": _src("EMPTY_TEXT", isin="EMP"),
               "WH": _src(isin="WH"), "CAN": _src(isin="CAN"), "SK": _src(isin="SK"), "EMW": _src("EMPTY_TEXT", isin="EMW")}
    t["EMW"] = ("EN", H.format("EMW"))
    seen = NOW - timedelta(days=1)
    text_seen = {"WH": seen, "CAN": seen, "SK": seen, "EMP": seen, "EMW": seen}
    terms_seen = {"WH": seen - timedelta(days=1), "CAN": seen, "SK": seen, "EMP": seen,   # WH: a withheld run left the text newer than its terms
                  "EMW": seen - timedelta(days=5)}                                         # EMW: an unreadable text never replaces its kept terms row
    plan = ft.plan_from_state(t, sources, text_seen, terms_seen, NOW, canary=frozenset({"CAN"}), days=30)
    assert plan == {"download_due": ["NF", "OLD"], "download_new": ["FRC", "HREF", "NEW", "RET"], "reparse": ["WH"], "check": ["CAN"],
                    "skip": ["EMP", "EMW", "SK"]}


def test_the_download_guard_counts_only_downloads_not_due_by_age():
    plan = {"download_new": ["A"] * 11, "download_due": ["B"] * 2000}
    assert ft.mass_download_refused(plan, 100, allow=False)
    assert not ft.mass_download_refused(plan, 100, allow=True)
    assert not ft.mass_download_refused({"download_new": ["A"] * 10, "download_due": []}, 100, allow=False)
    assert not ft.mass_download_refused({"download_new": [], "download_due": ["B"] * 2942}, 2942, allow=False)


def test_extractor_version_names_both_libraries():
    assert ft.extractor_version("1.24.10", "0.11.4") == "s1b-1|pymupdf 1.24.10|pdfplumber 0.11.4"


def test_stored_form_drops_nul_characters_and_keys_pages_by_number():
    assert ft.stored_form(["a\x00b", None], {"2": "t\x00", 0: None}) == {"fast": ["ab", ""], "layout": {2: "t", 0: ""}}


def test_a_failed_download_counts_and_keeps_the_stored_version():
    old = {"status": "OK", "fail_count": 0, "pdf_sha256": "a" * 64}
    s1 = ft.state_after_download(old, False, href="h2", now=NOW, reason="HTTP 404")
    assert s1 == {"status": "NOT_FOUND", "doc_href": "h2", "pdf_sha256": None, "last_downloaded_at": None, "fail_count": 1, "fail_reason": "HTTP 404"}
    s3 = ft.state_after_download({**old, **s1, "fail_count": 2}, False, href="h2", now=NOW, reason="x")
    assert s3["fail_count"] == 3
    ok = ft.state_after_download(s3, True, href="h2", now=NOW, sha="b" * 64)
    assert (ok["status"], ok["fail_count"], ok["pdf_sha256"], ok["last_downloaded_at"]) == ("OK", 0, "b" * 64, NOW)
    assert ft.state_after_download(None, True, href="h", now=NOW, sha="c" * 64, unreadable=True)["status"] == "EMPTY_TEXT"


def test_seed_state_never_cancels_a_pending_download_or_a_retirement():
    mtime = NOW - timedelta(days=2)
    s = ft.seed_state(None, sha="a" * 64, unreadable=False, mtime=mtime, href="h")
    assert (s["status"], s["pdf_sha256"], s["last_downloaded_at"], s["doc_href"]) == ("OK", "a" * 64, mtime, "h")
    kept = ft.seed_state({"status": "EMPTY_TEXT", "doc_href": "old", "fail_count": 0}, sha="b" * 64, unreadable=False, mtime=mtime, href="h")
    assert (kept["status"], kept["doc_href"], kept["last_downloaded_at"]) == ("OK", "old", None)
    for status in ("NOT_FOUND", "FORCE_REFRESH", "RETIRED"):
        assert ft.seed_state({"status": status}, sha="a" * 64, unreadable=False, mtime=mtime, href="h") is None


def test_drift_is_checked_only_on_copies_that_are_the_stored_version():
    stored = {"A": ("v1", "s1"), "B": ("v1", "s2"), "C": ("v2", "s3"), "D": ("v1", "s4")}
    disk = {"A": "s1", "B": "s-newer-edition", "C": "s3"}
    assert ft.drift_candidates(stored, disk, current="v2") == ["A"]
