# -*- coding: utf-8 -*-
"""Pure tests of the factsheet sync's decisions (FND-0475 S1, proyecto1/harvest/p1_factsheet_sync.py). No DB, no network, no files (R-7)."""
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from proyecto1.harvest import p1_factsheet_sync as fs  # noqa: E402

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
H = "https://x/getDocumento?codDoc={}&idioma=EN&codSus=FMDB"


def _row(days_ago, href=None, isin="LU0000000001"):
    return {"last_seen_at": NOW - timedelta(days=days_ago), "doc_href": href or H.format(isin), "name_stem": None}


def test_pick_documents_prefers_en_then_es_then_href():
    rows = [("A", "ES", "h-es"), ("A", "EN", "h-en"), ("B", "FR", "h2"), ("B", "ES", "h-es"), ("C", None, "z"), ("C", "DE", "a"),
            ("D", "EN", ""), (None, "EN", "h")]
    assert fs.pick_documents(rows) == {"A": ("EN", "h-en"), "B": ("ES", "h-es"), "C": (None, "a")}


def test_plan_refresh_decides_from_the_stored_row_not_the_file_date():   # the rule while the document store is absent
    t = {i: ("EN", H.format(i)) for i in ("N1", "N2", "D1", "R1", "R3", "HR", "CK", "SK")}
    stored = {"D1": _row(30, isin="D1"), "R1": _row(29, isin="R1"), "R3": _row(5, isin="R3"),
              "HR": _row(1, href="https://x/old"), "CK": _row(3, isin="CK"), "SK": _row(3, isin="SK")}
    disk = {"N2": NOW - timedelta(days=90),                                 # a copy with no row: re-parse, no HTTP
            "R3": NOW - timedelta(days=1),                                  # a copy newer than its row (a withheld run): re-parse
            "R1": NOW - timedelta(days=200),                                # an old file date never forces a download
            "CK": NOW - timedelta(days=3)}
    plan = fs.plan_refresh(t, stored, disk, now=NOW, canary=frozenset({"CK"}), days=30)
    assert plan == {"download": ["D1", "HR", "N1"], "reparse": ["N2", "R3"], "check": ["CK"], "skip": ["R1", "SK"]}


def test_the_sync_reads_nothing_from_p2_or_p3():
    src = Path(fs.__file__).read_text(encoding="utf-8")
    assert "gold." not in src and "fund_scores" not in src and "fund_metrics" not in src   # owner 2026-12-01: one-way P1 -> P2 -> P3


def test_terms_row_dates_and_numbers():
    seen = NOW - timedelta(hours=1)
    printed = {"isin": "A", "as_of": "2026-11-11", "min_initial": 0.0, "min_ccy": "EUR", "min_source": "own_row", "hdr_min": "MALFORMED",
               "row_min": 0.0, "entry_applied_pct": None, "class_code": "T", "name_stem": "F", "parse_status": "ok"}
    r = fs.terms_row(printed, "EN", "h", seen)
    assert (r["as_of"], r["as_of_source"], r["hdr_min"], r["min_initial"], r["doc_lang"], r["last_seen_at"]) == ("2026-11-11", "printed", None, 0.0, "EN", seen)
    r = fs.terms_row({**printed, "as_of": None}, None, "h", seen)
    assert (r["as_of"], r["as_of_source"], r["doc_lang"], r["distributor"]) == ("2026-12-01", "download", None, "DB")
    assert set(r) == set(fs.COLUMNS)


def test_an_unreadable_document_never_replaces_a_stored_row():
    rows = [{"isin": "A", "parse_status": "empty_text"}, {"isin": "B", "parse_status": "empty_text"}, {"isin": "A2", "parse_status": "min_unknown"}]
    write, kept = fs.rows_to_write(rows, stored={"A": {}, "A2": {}})
    assert [r["isin"] for r in write] == ["B", "A2"] and [r["isin"] for r in kept] == ["A"]


def test_kid_terms_merge_never_erases_an_informative_value():
    NS = "Not_Stated"
    empty = {"investor_restriction": None, "kid_min_initial": None, "kid_min_ccy": None}
    found = {"investor_restriction": "Professional Only", "kid_min_initial": 100_000.0, "kid_min_ccy": "EUR"}
    silent = {"investor_restriction": NS, "kid_min_initial": None, "kid_min_ccy": NS}
    no_text = {"investor_restriction": None, "kid_min_initial": None, "kid_min_ccy": None}
    assert fs.merge_kid_terms(empty, found) == found
    assert fs.merge_kid_terms(empty, silent) == silent                     # Not_Stated fills a NULL
    assert fs.merge_kid_terms(found, silent) == found                      # ... and never erases a value
    assert fs.merge_kid_terms(found, no_text) == found and fs.merge_kid_terms(empty, no_text) == empty
    newer = {"investor_restriction": "Institutional Only", "kid_min_initial": 5.0, "kid_min_ccy": "SHR"}
    assert fs.merge_kid_terms(found, newer) == newer                       # a new stated value replaces, the pair moves together
    assert fs.merge_kid_terms(silent, found) == found


def test_orphans_are_copies_no_longer_targeted():
    assert fs.orphans({"A", "B", "C"}, {"A": 1, "D": 1}) == ["B", "C"]


def test_cli_refuses_mixed_modes(capsys):
    import pytest
    for argv in (["--dry-run", "--sync"], ["--reparse-local", "--sync"], ["--limit", "3"], ["--sync", "--limit", "-1"],
                 ["--reparse-stored", "--sync"], ["--reparse-stored", "--reparse-local"], ["--reparse-stored", "--retire-orphans"],
                 ["--dry-run", "--reparse-stored"], ["--allow-mass-download"], ["--reparse-local", "--allow-mass-download"]):
        with pytest.raises(SystemExit) as e:
            fs.main(argv)
        assert e.value.code == 2


def test_profile_upsert_names_every_profile_column_and_keeps_values_by_coalesce():   # FND-0476: the literal SQL follows the parser keys
    import re
    cols = re.search(r"\((.*?)\) VALUES", fs.PROFILE_UPSERT).group(1).split(", ")
    assert tuple(cols) == fs.PROFILE_COLUMNS + ("last_seen_at",)
    for c in fs.PROFILE_COLUMNS[5:]:
        assert f"{c} = COALESCE(EXCLUDED.{c}, fund_factsheet_profile.{c})" in fs.PROFILE_UPSERT


def test_fields_rows_take_the_terms_key_and_skip_empty_parses():
    stats = "STATISTICS\nVolatility\n13.53%\n13.17%\nGeographic Breakdown\nData to 09/2026\nSpain\n60.00%\n"
    terms = [{"isin": "LU0000000001", "distributor": "DB", "as_of": "2026-11-11"}, {"isin": "LU0000000002", "distributor": "DB", "as_of": "2026-11-11"},
             {"isin": "LU0000000003", "distributor": "DB", "as_of": "2026-11-11"}]
    docs = fs.field_docs(stored={"LU0000000001": {"fast": [stats], "layout": {0: ""}, "pdf_sha256": "a" * 64},
                                 "LU0000000002": {"fast": ["nothing"], "layout": {0: "nothing"}, "pdf_sha256": "b" * 64}})
    out = fs.fields_rows(terms, docs)
    assert out["empty"] == ["LU0000000002", "LU0000000003"]
    assert [(p["isin"], p["as_of"], p["pdf_sha256"], p["volatility"], p["parser_version"]) for p in out["profiles"]] == [
        ("LU0000000001", "2026-11-11", "a" * 64, 13.53, fs.fmdb_fields.PARSER_VERSION)]
    assert [(b["isin"], b["section"], b["label"], b["weight_pct"]) for b in out["breakdowns"]] == [("LU0000000001", "geography", "Spain", 60.0)]


def test_field_docs_prefer_the_text_extracted_this_run():
    got = fs.field_docs(extracted={"LU0000000001": {"isin": "LU0000000001", "sha": "c" * 64, "doc": {"fast": ["new"], "layout": {0: "new"}}}},
                        stored={"LU0000000001": {"fast": ["old"], "layout": {0: "old"}, "pdf_sha256": "a" * 64}})
    assert got == {"LU0000000001": {"fast": ["new"], "layout": {0: "new"}, "sha": "c" * 64}}
