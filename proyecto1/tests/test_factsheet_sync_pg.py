# -*- coding: utf-8 -*-
"""FND-0475 S1: the factsheet sync end to end on a real Postgres, with the network and the PDF text replaced by fixtures.

The sync commits and rolls back its own connection, so the test hands it a proxy that maps both onto an inner savepoint inside pg_conn's
(nothing persists). Run: python scripts/gov/delivery/run_pg_tests.py -- proyecto1/tests/test_factsheet_sync_pg.py
"""
import sys
from argparse import Namespace
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from proyecto1.harvest import factsheet_text as ft  # noqa: E402
from proyecto1.harvest import p1_factsheet_sync as fs  # noqa: E402
from shared import class_access as ca  # noqa: E402

FILLER = "\n".join(["filler line of the factsheet body"] * 12)
HEAD = "CLASSES REGISTERED IN SPAIN\nMinimum Initial Fees\nClasses ISIN Currency Type share Distri- Initial Exit\nInitial Subsequent Management Performance* OCF\n"
PICTET, TIKEHAU, OTHER = "LU0474963815", "LU2098119287", "LU0000000077"


def _doc(title, header, rows):
    return f"PRODUCT REPORT\n{title}\n{FILLER}\n{header}\n{FILLER}\n{HEAD}{rows}\n"


def _pictet(minimum="50,000,000"):
    return _doc(f'PICTET SHORT-TERM MONEY MARKET (EUR) "J" (EUR) ACC {PICTET} 11/11/2026', f"CNMV 194 INITIAL {minimum} EUR\nSUBSEQUENT 0 EUR",
                f'PICTET SHORT-TERM MONEY MARKET (EUR) "J"\n{PICTET} EUR Accumulation {minimum} 0 0.10% - - 0.11% 5.00% 1.00%')


def _tikehau(fr_row="50,000"):
    return _doc(f'TIKEHAU SHORT DURATION "SF" (EUR) ACC {TIKEHAU} 11/11/2026', "- 1623 INITIAL 100 EUR\nSUBSEQUENT 0 EUR",
                f'TIKEHAU SHORT DURATION "SF" (EUR) ACC FR {TIKEHAU} EUR Accumulation {fr_row} 0 - 0.00% 10.00% 0.64% 1.00% 0.00%\n'
                f'TIKEHAU SHORT DURATION "SF" (EUR) ACC {TIKEHAU} EUR Accumulation 100 0 - 0.00% 10.00% 0.64% 1.00% 0.00%')


def _other():
    return _doc(f'SOME FUND "R" (EUR) ACC {OTHER} 11/20/2026', "- 1 INITIAL 0 EUR\nSUBSEQUENT 0 EUR",
                f'SOME FUND "R" (EUR) ACC {OTHER} EUR Accumulation 0 0 1.00% - - 1.20% 3.00% 0.00%')


class _Txn:
    """The sync's commit / rollback land on an inner savepoint, so pg_conn's own savepoint survives."""
    def __init__(self, conn):
        self._c = conn
        conn.execute("SAVEPOINT fs_sync")

    def __getattr__(self, name):
        return getattr(self._c, name)

    def commit(self):
        self._c.execute("RELEASE SAVEPOINT fs_sync")
        self._c.execute("SAVEPOINT fs_sync")

    def rollback(self):
        self._c.execute("ROLLBACK TO SAVEPOINT fs_sync")


@pytest.fixture
def env(pg_conn, tmp_path, monkeypatch):
    for isin in (PICTET, TIKEHAU, OTHER):
        pg_conn.execute("INSERT INTO silver.fund_master (isin, fund_name, fund_nature, heuristic_block, heuristic_core, in_current_universe)"
                        " VALUES (%s, %s, 'Monetario', 'monetarios', 0, 1)", (isin, f"fund {isin}"))
        pg_conn.execute("INSERT INTO bronze.db_document_catalogue (harvest_ts, gestora_label, cod_db, link_label, href, isin, cod_sus, idioma)"
                        " VALUES ('99991231_000000', 'G', %s, 'Ficha', %s, %s, 'FMDB', 'EN')", (f"C{isin}", f"https://x/{isin}", isin))
    texts = {PICTET: _pictet(), TIKEHAU: _tikehau(), OTHER: _other()}
    calls, extracted, failing = [], [], set()

    def fake_download(job):
        isin, href, folder = job
        calls.append(isin)
        if isin in failing:
            return isin, False, "HTTP 404"
        (folder / f"{isin}.pdf").write_bytes(b"%PDF " + texts[isin].encode())      # the bytes follow the text: a new text is a new SHA
        return isin, True, ""

    def fake_extract(path, isin):                                                 # S1b: extract_text(path, isin) -> both text layers
        extracted.append(isin)
        return ft.stored_form([texts[Path(path).stem]], {0: texts[Path(path).stem]})

    monkeypatch.setattr(fs, "_dirs", lambda: (tmp_path / "ficha_db", tmp_path / "ficha_db_retired"))
    monkeypatch.setattr(fs, "_download_one", fake_download)
    monkeypatch.setattr(fs, "extract_text", fake_extract)
    monkeypatch.setattr(fs, "LOG_DIR", tmp_path / "log")
    return {"conn": _Txn(pg_conn), "texts": texts, "calls": calls, "extracted": extracted, "failing": failing, "dir": tmp_path / "ficha_db"}


def _args(**kw):
    return Namespace(**{"dry_run": False, "sync": False, "limit": None, "retire_orphans": False, "reparse_local": False, "reparse_stored": False,
                        "allow_mass_download": False, **kw})


def _terms(conn):
    return ca.load_latest_terms(conn)


def test_dry_run_writes_nothing(env):
    assert fs.run(_args(), env["conn"]) == fs.RC_OK
    assert env["calls"] == [] and _terms(env["conn"]) == {}


def test_sync_downloads_parses_and_stores(env):
    assert fs.run(_args(sync=True), env["conn"]) == fs.RC_OK
    assert sorted(env["calls"]) == sorted([PICTET, TIKEHAU, OTHER])
    got = _terms(env["conn"])
    assert (got[PICTET]["min_initial"], got[PICTET]["min_source"], str(got[PICTET]["as_of"])) == (50_000_000.0, "own_row", "2026-11-11")
    assert got[TIKEHAU]["min_initial"] is None and got[TIKEHAU]["min_source"] == "conflict"
    assert got[OTHER]["min_initial"] == 0.0 and got[OTHER]["doc_lang"] == "EN" and got[OTHER]["doc_href"] == f"https://x/{OTHER}"
    env["calls"].clear()                                         # a second run: nothing is due, nothing is downloaded or rewritten
    assert fs.run(_args(sync=True), env["conn"]) == fs.RC_OK
    assert env["calls"] == [] and _terms(env["conn"]) == got


def test_two_canary_mismatches_withhold_the_terms_but_keep_the_text(env, monkeypatch):
    real = fs.parse_factsheet

    def broken(text, isin, lang="EN", cap=None):                                  # a parser fault that misreads both canary documents
        out = real(text, isin, lang, cap=cap)
        return {**out, "min_initial": 1.0} if isin in (PICTET, TIKEHAU) else out

    monkeypatch.setattr(fs, "parse_factsheet", broken)
    assert fs.run(_args(sync=True), env["conn"]) == fs.RC_WITHHELD
    assert _terms(env["conn"]) == {}
    assert _texts(env["conn"]) == 3 and _states(env["conn"]) == {PICTET: "OK", TIKEHAU: "OK", OTHER: "OK"}   # text and state are never withheld
    monkeypatch.setattr(fs, "parse_factsheet", real)                              # the parser is fixed: the next run re-parses from the database
    env["calls"].clear()
    env["extracted"].clear()
    assert fs.run(_args(sync=True), env["conn"]) == fs.RC_OK
    assert env["calls"] == [] and env["extracted"] == [] and set(_terms(env["conn"])) == {PICTET, TIKEHAU, OTHER}


def test_one_mismatch_only_warns(env):
    env["texts"][PICTET] = _pictet("20,000")
    assert fs.run(_args(sync=True), env["conn"]) == fs.RC_OK
    assert _terms(env["conn"])[PICTET]["min_initial"] == 20_000.0


def test_sync_refuses_without_the_table(env):
    env["conn"].execute("DROP TABLE silver.fund_distributor_terms CASCADE")
    assert fs.run(_args(sync=True), env["conn"]) == fs.RC_USAGE
    assert fs.run(_args(), env["conn"]) == fs.RC_OK               # the dry run still reports the plan


def test_switch_off_does_nothing(env, monkeypatch):
    from shared import config
    monkeypatch.setattr(config, "FACTSHEET_SYNC_ENABLED", False)
    assert fs.run(_args(sync=True), env["conn"]) == fs.RC_OK
    assert env["calls"] == [] and _terms(env["conn"]) == {}


def _kid(conn, isin, text, status="CACHED"):
    conn.execute("INSERT INTO bronze.fund_kiid_metadata (isin, kiid_class, raw_kiid_text, kiid_status) VALUES (%s, 1, %s, %s)", (isin, text, status))


def _fm_kid(conn, isin):
    return tuple(conn.execute("SELECT investor_restriction, kid_min_initial, kid_min_ccy FROM silver.fund_master WHERE isin = %s", (isin,)).fetchone())


def test_sync_writes_the_kid_access_terms_and_never_erases_them(env):
    c = env["conn"]
    _kid(c, PICTET, "Inversión mínima inicial: 50.000.000 EUR. Reservada a clientes profesionales.")
    _kid(c, TIKEHAU, "Documento sin condiciones de acceso.")
    _kid(c, OTHER, "Reservada a inversores institucionales. Inversión mínima: 1 participación", status="WRONG_DOC")   # another fund's text
    c.commit()                                                                     # keep the seed past the sync's own rollback
    assert fs.run(_args(sync=True), c) == fs.RC_OK
    assert _fm_kid(c, PICTET) == ("Professional Only", 50_000_000.0, "EUR")
    assert _fm_kid(c, TIKEHAU) == ("Not_Stated", None, "Not_Stated")
    assert _fm_kid(c, OTHER) == (None, None, None)                                 # WRONG_DOC is never evaluated
    c.execute("UPDATE bronze.fund_kiid_metadata SET raw_kiid_text = 'Nueva versión sin condiciones.' WHERE isin = %s", (PICTET,))
    c.commit()                                                                     # keep the change past the sync's own rollback
    assert fs.run(_args(sync=True), c) == fs.RC_OK
    assert _fm_kid(c, PICTET) == ("Professional Only", 50_000_000.0, "EUR")       # Not_Stated never erases a stated value


def test_kid_step_is_skipped_until_the_columns_exist(env):
    c = env["conn"]
    c.execute("ALTER TABLE silver.fund_master DROP COLUMN investor_restriction, DROP COLUMN kid_min_initial, DROP COLUMN kid_min_ccy")
    c.commit()                                                                     # keep the drop past the sync's own rollback
    assert not fs.kid_columns_present(c)
    assert fs.run(_args(sync=True), c) == fs.RC_OK                                 # the factsheet terms are still written
    assert set(_terms(c)) == {PICTET, TIKEHAU, OTHER}


def test_kid_columns_migration_is_idempotent(env):
    import importlib.util
    root = Path(__file__).resolve().parents[2]
    spec = importlib.util.spec_from_file_location("migrate_fund_master_kid_access_terms", root / "scripts" / "mig" / "fondos" / "migrate_fund_master_kid_access_terms.py")
    mig = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mig)
    c = env["conn"]
    c.execute("ALTER TABLE silver.fund_master DROP COLUMN investor_restriction, DROP COLUMN kid_min_initial, DROP COLUMN kid_min_ccy")
    assert mig.missing_columns(c) == list(mig.COLUMNS)
    ddl = mig.statement(mig.DDL_FILE.read_text(encoding="utf-8"))
    mig.migrate(c, ddl)
    mig.migrate(c, ddl)
    assert mig.missing_columns(c) == []


def _fm_exit(conn, isin):
    return tuple(conn.execute("SELECT kid_exit_basis, kid_dealing_interval_bd, kid_redemption_notice_bd FROM silver.fund_master WHERE isin = %s", (isin,)).fetchone())


def test_sync_writes_the_kid_exit_terms_as_one_unit(env):
    """FND-0495: the current text replaces the three columns whole; no text and WRONG_DOC change nothing."""
    c = env["conn"]
    _kid(c, PICTET, "Puede comprar y vender acciones cada viernes. Las órdenes de reembolso deben recibirse seis (6) días hábiles antes del día de negociación.")
    _kid(c, TIKEHAU, "Documento sin condiciones de salida.")
    _kid(c, OTHER, "Este producto es un ELTIF.", status="WRONG_DOC")
    c.commit()
    assert fs.run(_args(sync=True), c) == fs.RC_OK
    assert _fm_exit(c, PICTET) == ("Stated", 5, 6)
    assert _fm_exit(c, TIKEHAU) == ("Not_Stated", None, None)
    assert _fm_exit(c, OTHER) == (None, None, None)
    c.execute("UPDATE bronze.fund_kiid_metadata SET raw_kiid_text = 'Puede comprar y vender acciones cualquier día hábil.' WHERE isin = %s", (PICTET,))
    c.execute("UPDATE bronze.fund_kiid_metadata SET raw_kiid_text = NULL WHERE isin = %s", (TIKEHAU,))
    c.commit()
    assert fs.run(_args(sync=True), c) == fs.RC_OK
    assert _fm_exit(c, PICTET) == ("Stated", 1, None)                             # the old notice does not outlive the document that stated it
    assert _fm_exit(c, TIKEHAU) == ("Not_Stated", None, None)
    from shared import exit_terms as et
    c.execute("UPDATE bronze.fund_kiid_metadata SET kiid_published_date = '2014-02-12' WHERE isin = %s", (PICTET,))
    terms = et.load_exit_terms(c)
    assert terms[PICTET]["kid_dealing_interval_bd"] == 1 and terms[PICTET][et.KID_DATE].year == 2014 and terms[TIKEHAU][et.KID_DATE] is None


def test_exit_terms_migration_is_idempotent_and_the_sync_waits_for_it(env):
    import importlib.util
    root = Path(__file__).resolve().parents[2]
    spec = importlib.util.spec_from_file_location("migrate_fund_master_kid_exit_terms", root / "scripts" / "mig" / "fondos" / "migrate_fund_master_kid_exit_terms.py")
    mig = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mig)
    c = env["conn"]
    c.execute("ALTER TABLE silver.fund_master DROP COLUMN kid_exit_basis, DROP COLUMN kid_dealing_interval_bd, DROP COLUMN kid_redemption_notice_bd")
    c.commit()
    assert fs.sync_exit_terms(c) == {"kid_exit_terms": "skipped_no_columns"}
    ddl = mig.statement(mig.DDL_FILE.read_text(encoding="utf-8"))
    mig.migrate(c, ddl)
    mig.migrate(c, ddl)
    assert mig.missing_columns(c) == []


def test_retire_orphans_archives_untargeted_copies(env):
    env["dir"].mkdir(parents=True)
    (env["dir"] / "LU9999999999.pdf").write_bytes(b"%PDF old")
    assert fs.run(_args(retire_orphans=True), env["conn"]) == fs.RC_OK
    assert not (env["dir"] / "LU9999999999.pdf").exists()
    assert len(list((env["dir"].parent / "ficha_db_retired").glob("*/LU9999999999.pdf"))) == 1


# --------------------------------------------------------------------------- S1b: the document store


def _texts(conn):
    return conn.execute("SELECT count(*) FROM bronze.fund_factsheet_text").fetchone()[0]


def _states(conn):
    return dict(conn.execute("SELECT isin, status FROM control.factsheet_sources").fetchall())


def _state(conn, isin):
    return tuple(conn.execute("SELECT status, fail_count, last_downloaded_at, pdf_sha256 FROM control.factsheet_sources WHERE isin = %s",
                              (isin,)).fetchone())


def test_store_then_reparse_stored_reads_no_pdf(env):
    c = env["conn"]
    assert fs.run(_args(sync=True), c) == fs.RC_OK
    got = _terms(c)
    assert _texts(c) == 3 and _states(c) == {PICTET: "OK", TIKEHAU: "OK", OTHER: "OK"}
    for p in env["dir"].glob("*.pdf"):
        p.unlink()                                                                # no copy on disk: the parse can only come from the database
    env["calls"].clear()
    env["extracted"].clear()
    assert fs.run(_args(reparse_stored=True), c) == fs.RC_OK
    assert env["calls"] == [] and env["extracted"] == [] and _terms(c) == got


def test_reparse_stored_needs_the_store(env):
    env["conn"].execute("DROP TABLE bronze.fund_factsheet_text")
    assert fs.run(_args(reparse_stored=True), env["conn"]) == fs.RC_USAGE


def test_without_the_store_the_sync_keeps_the_earlier_rule(env):
    env["conn"].execute("DROP TABLE control.factsheet_sources")
    assert fs.run(_args(sync=True), env["conn"]) == fs.RC_OK
    assert set(_terms(env["conn"])) == {PICTET, TIKEHAU, OTHER} and _texts(env["conn"]) == 0


def test_the_first_run_backfills_the_store_from_the_disk_copies(env):
    env["dir"].mkdir(parents=True)
    for isin, text in env["texts"].items():
        (env["dir"] / f"{isin}.pdf").write_bytes(b"%PDF " + text.encode())       # copies from before the store, no state row yet
    assert fs.run(_args(sync=True), env["conn"]) == fs.RC_OK
    assert env["calls"] == [] and sorted(env["extracted"]) == sorted(env["texts"])  # no HTTP: the copies seeded the state
    assert _texts(env["conn"]) == 3 and _states(env["conn"]) == {PICTET: "OK", TIKEHAU: "OK", OTHER: "OK"}
    assert set(_terms(env["conn"])) == {PICTET, TIKEHAU, OTHER}


def test_same_sha_moves_only_the_dates_and_a_new_sha_is_a_new_text(env):
    c = env["conn"]
    assert fs.run(_args(sync=True), c) == fs.RC_OK
    c.execute("UPDATE control.factsheet_sources SET last_downloaded_at = last_downloaded_at - interval '40 days'")
    c.commit()
    before = _state(c, PICTET)
    env["calls"].clear()
    env["extracted"].clear()
    env["texts"][OTHER] = _other().replace("11/20/2026", "12/20/2026")           # only OTHER has a new monthly edition
    assert fs.run(_args(sync=True), c) == fs.RC_OK
    assert sorted(env["calls"]) == sorted([PICTET, TIKEHAU, OTHER]) and env["extracted"] == [OTHER]
    after = _state(c, PICTET)
    assert after[2] > before[2] and after[3] == before[3] and _texts(c) == 4
    assert str(_terms(c)[OTHER]["as_of"]) == "2026-12-20"


def test_failed_downloads_count_and_warn_from_three(env):
    c = env["conn"]
    assert fs.run(_args(sync=True), c) == fs.RC_OK
    kept = _terms(c)[OTHER]
    env["failing"].add(OTHER)
    c.execute("UPDATE control.factsheet_sources SET last_downloaded_at = last_downloaded_at - interval '40 days' WHERE isin = %s", (OTHER,))
    c.commit()
    for n in (1, 2, 3):                                                           # NOT_FOUND is retried on every run
        assert fs.run(_args(sync=True), c) == fs.RC_OK
        assert _state(c, OTHER)[:2] == ("NOT_FOUND", n)
    assert ca.factsheet_failing(c) == [OTHER] and _terms(c)[OTHER] == kept     # the stored terms row stays
    env["failing"].clear()
    assert fs.run(_args(sync=True), c) == fs.RC_OK
    assert _state(c, OTHER)[:2] == ("OK", 0) and ca.factsheet_failing(c) == []


def test_a_retired_isin_that_returns_is_downloaded_again(env):
    c = env["conn"]
    assert fs.run(_args(sync=True), c) == fs.RC_OK
    c.execute("UPDATE silver.fund_master SET in_current_universe = 0 WHERE isin = %s", (OTHER,))
    c.commit()
    assert fs.run(_args(retire_orphans=True), c) == fs.RC_OK
    assert _states(c)[OTHER] == "RETIRED" and not (env["dir"] / f"{OTHER}.pdf").exists()
    c.execute("UPDATE silver.fund_master SET in_current_universe = 1 WHERE isin = %s", (OTHER,))
    c.commit()
    env["calls"].clear()
    assert fs.run(_args(sync=True, allow_mass_download=True), c) == fs.RC_OK   # 1 returning of 3 targets is above the guard's 10%
    assert env["calls"] == [OTHER] and _states(c)[OTHER] == "OK"


def test_the_download_guard_refuses_mass_downloads_not_due_by_age(env):
    c = env["conn"]
    assert fs.run(_args(sync=True), c) == fs.RC_OK
    c.execute("UPDATE bronze.db_document_catalogue SET href = href || '&v=2' WHERE isin = %s", (OTHER,))   # 1 of 3 hrefs changed: 33% > 10%
    c.commit()
    env["calls"].clear()
    env["extracted"].clear()
    assert fs.run(_args(sync=True), c) == fs.RC_REFUSED
    assert env["calls"] == []
    assert fs.run(_args(sync=True, allow_mass_download=True), c) == fs.RC_OK
    assert env["calls"] == [OTHER] and env["extracted"] == []                  # same content behind the new href: nothing re-extracted
    href = c.execute("SELECT doc_href FROM control.factsheet_sources WHERE isin = %s", (OTHER,)).fetchone()[0]
    assert href.endswith("&v=2") and _states(c)[OTHER] == "OK"                # the state follows the catalogue
    env["calls"].clear()
    assert fs.run(_args(sync=True), c) == fs.RC_OK and env["calls"] == []      # and the next run plans nothing new


# --------------------------------------------------------------------------- FND-0476: the factsheet fields, in the transaction of the terms

FIELDS_PAGE = ("\nISIN LU0000000077 ACCUMULATION 04/24/2001 EUR\nAUM DATE 11/06/2026\nFUND 1,725.5 (mill.) USD\n"
               "FEES DB CLASSIFICATION\nMANAGEMENT 1.50% RISK PROFILE RISKY\nOGC** (02/25/2026) 1.79% COMPLEXITY INDICATOR NO\n"
               "STATISTICS\nVolatility\n13.53%\n13.17%\nBeta\n0.82%\nTOP 10 HOLDINGS\n1.Shell PLC\n3.34\n2.Microsoft Corp\n3.10\nTotal\n6.44\n"
               "Geographic Breakdown\nData to 09/2026\n55,27%\nUnited States\n55.27%\n056\n1.58%\n"
               "Credit Quality\nData to 09/2026\n850\n77.64%\n")


def _fields(conn, isin=OTHER):
    prof = conn.execute("SELECT as_of, currency, inception_date, mgmt_fee_pct, ogc_date, aum_fund_mill, volatility, volatility_bench, beta,"
                        " parser_version FROM silver.fund_factsheet_profile WHERE isin = %s", (isin,)).fetchall()
    brk = conn.execute("SELECT section, rank, label_raw, label, weight_pct FROM silver.fund_factsheet_breakdown WHERE isin = %s"
                       " ORDER BY section, rank", (isin,)).fetchall()
    hold = conn.execute("SELECT rank, name, weight_pct FROM silver.fund_factsheet_holding WHERE isin = %s ORDER BY rank", (isin,)).fetchall()
    return [tuple(r) for r in prof], [tuple(r) for r in brk], [tuple(r) for r in hold]


def test_sync_writes_the_fields_with_the_terms_row_key(env):
    env["texts"][OTHER] = _other() + FIELDS_PAGE
    assert fs.run(_args(sync=True), env["conn"]) == fs.RC_OK
    prof, brk, hold = _fields(env["conn"])
    assert [p[:9] for p in prof] == [(_terms(env["conn"])[OTHER]["as_of"], "EUR", date(2001, 4, 24), 1.5,
                                      date(2026, 2, 25), 1725.5, 13.53, 13.17, 0.82)]
    assert prof[0][9] == fs.fmdb_fields.PARSER_VERSION
    assert brk == [("credit", 1, "850", None, 77.64), ("geography", 1, "United States", "United States", 55.27), ("geography", 2, "056", "Belgium", 1.58)]
    assert hold == [(1, "Shell PLC", 3.34), (2, "Microsoft Corp", 3.10)]
    assert _fields(env["conn"], PICTET) == ([], [], [])          # a text with no field (the fixtures of S1) writes no field row


def test_the_canary_withholds_the_fields_too(env, monkeypatch):
    env["texts"][OTHER] = _other() + FIELDS_PAGE
    real = fs.parse_factsheet
    monkeypatch.setattr(fs, "parse_factsheet", lambda t, i, lang="EN", cap=None: {**real(t, i, lang, cap=cap), "min_initial": 1.0}
                        if i in (PICTET, TIKEHAU) else real(t, i, lang, cap=cap))
    assert fs.run(_args(sync=True), env["conn"]) == fs.RC_WITHHELD
    assert _fields(env["conn"]) == ([], [], [])


def test_reparse_stored_fills_the_fields_and_an_empty_section_keeps_its_rows(env, monkeypatch):
    env["texts"][OTHER] = _other() + FIELDS_PAGE
    assert fs.run(_args(sync=True), env["conn"]) == fs.RC_OK
    first = _fields(env["conn"])
    real = fs.fmdb_fields.parse_fields

    def no_credit(fast, layout):                                 # a later parse that misses one section and the top 10
        out = real(fast, layout)
        return {**out, "breakdowns": [b for b in out["breakdowns"] if b["section"] != "credit"], "holdings": [],
                "profile": {**out["profile"], "volatility": None}}

    monkeypatch.setattr(fs.fmdb_fields, "parse_fields", no_credit)
    assert fs.run(_args(reparse_stored=True), env["conn"]) == fs.RC_OK
    assert _fields(env["conn"]) == first                         # P#1: nothing read is never an erase


def test_without_the_field_tables_the_terms_are_written_alone(env, caplog):
    for t in fs.FIELDS_TABLES:
        env["conn"].execute(f"DROP TABLE {t}")
    env["texts"][OTHER] = _other() + FIELDS_PAGE
    assert fs.run(_args(sync=True), env["conn"]) == fs.RC_OK
    assert set(_terms(env["conn"])) == {PICTET, TIKEHAU, OTHER} and "[NORM-020]" in caplog.text


def test_the_fields_migration_creates_its_tables_and_grants_idempotently(env):
    import importlib.util
    spec = importlib.util.spec_from_file_location("migrate_factsheet_fields", Path(__file__).resolve().parents[2] / "scripts" / "mig" / "fondos"
                                                  / "migrate_factsheet_fields.py")
    mig = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mig)
    from migrate_factsheet_document_store import grant_problems, migrate, statements, table_exists
    c = env["conn"]
    for t in reversed(fs.FIELDS_TABLES):
        c.execute(f"DROP TABLE {t}")
    ddls = statements(mig.TABLES)
    migrate(c, ddls, grantees=mig.GRANTEES, never=mig.NEVER)
    migrate(c, ddls, grantees=mig.GRANTEES, never=mig.NEVER)
    assert [t for t, _ in ddls] == list(fs.FIELDS_TABLES)
    assert all(table_exists(c, t) and grant_problems(c, t, mig.GRANTEES, mig.NEVER) == [] for t in fs.FIELDS_TABLES)
