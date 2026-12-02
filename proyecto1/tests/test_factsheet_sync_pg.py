# -*- coding: utf-8 -*-
"""FND-0475 S1: the factsheet sync end to end on a real Postgres, with the network and the PDF text replaced by fixtures.

The sync commits and rolls back its own connection, so the test hands it a proxy that maps both onto an inner savepoint inside pg_conn's
(nothing persists). Run: python scripts/gov/delivery/run_pg_tests.py -- proyecto1/tests/test_factsheet_sync_pg.py
"""
import sys
from argparse import Namespace
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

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
    calls = []

    def fake_download(job):
        isin, href, folder = job
        calls.append(isin)
        (folder / f"{isin}.pdf").write_bytes(b"%PDF fixture")
        return isin, True, ""

    monkeypatch.setattr(fs, "_dirs", lambda: (tmp_path / "ficha_db", tmp_path / "ficha_db_retired"))
    monkeypatch.setattr(fs, "_download_one", fake_download)
    monkeypatch.setattr(fs, "extract_text", lambda path, isin: texts[Path(path).stem])   # Slice A: extract_text(path, isin)
    monkeypatch.setattr(fs, "LOG_DIR", tmp_path / "log")
    return {"conn": _Txn(pg_conn), "texts": texts, "calls": calls, "dir": tmp_path / "ficha_db"}


def _args(**kw):
    return Namespace(**{"dry_run": False, "sync": False, "limit": None, "retire_orphans": False, "reparse_local": False, **kw})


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


def test_two_canary_mismatches_withhold_the_whole_upsert(env):
    env["texts"][PICTET], env["texts"][TIKEHAU] = _pictet("20,000"), _tikehau(fr_row="100")   # a template change that misreads both
    assert fs.run(_args(sync=True), env["conn"]) == fs.RC_WITHHELD
    assert _terms(env["conn"]) == {}
    env["texts"][PICTET], env["texts"][TIKEHAU] = _pictet(), _tikehau()                     # the parser is fixed: the next run re-parses the copies
    env["calls"].clear()
    assert fs.run(_args(sync=True), env["conn"]) == fs.RC_OK
    assert env["calls"] == [] and set(_terms(env["conn"])) == {PICTET, TIKEHAU, OTHER}


def test_one_mismatch_only_warns(env):
    env["texts"][PICTET] = _pictet("20,000")
    assert fs.run(_args(sync=True), env["conn"]) == fs.RC_OK
    assert _terms(env["conn"])[PICTET]["min_initial"] == 20_000.0


def test_sync_refuses_without_the_table(env):
    env["conn"].execute("DROP TABLE silver.fund_distributor_terms")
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


def test_retire_orphans_archives_untargeted_copies(env):
    env["dir"].mkdir(parents=True)
    (env["dir"] / "LU9999999999.pdf").write_bytes(b"%PDF old")
    assert fs.run(_args(retire_orphans=True), env["conn"]) == fs.RC_OK
    assert not (env["dir"] / "LU9999999999.pdf").exists()
    assert len(list((env["dir"].parent / "ficha_db_retired").glob("*/LU9999999999.pdf"))) == 1
