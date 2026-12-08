"""
tests/test_p1_run_block_e2e_pg.py -- FND-0325 S5: P1's run_block end to end on a throwaway Postgres built from the real db/pg DDL, with EVERY `*_ENABLED`
switch of shared.config ON. The FND-0484 lesson: a reader or writer that only fails inside the ~2,800-line pass (an EffectiveReader whitelist KeyError, a
column the writer names before the DDL has it) is invisible to the unit tests; only a real pass finds it.

Two share classes of one fund family: A, hedged to EUR (stored Hedged, EURHDG token), and its unhedged sibling B (USD class), whose DB factsheet prints a
currency breakdown (USD 85 %). Neither the KIID text nor (with the class-tail guard ON) the name gives an asset currency, so the S4 fallback must give both
USD, source 'factsheet', with one ACY_FACTSHEET row each (DQ table and ingestion_log); a second pass changes nothing (fixpoint): no current DQ row, no new history line.

Isolation: a fresh database per test (CREATE DATABASE, the DDL files, DROP DATABASE ... WITH (FORCE)); FONDOS_PG_DSN points at it so any connection the pass
opens lands there (the pass is the CLI's own main(), with its connection and commit); the backlog DSNs are removed; HTTP is refused (the KIIDs are CACHED
texts). --stop-on-error: a per-fund exception fails the test with its traceback. Run: python scripts/gov/delivery/run_pg_tests.py -- -k run_block_e2e
"""
from __future__ import annotations

import os
import sys
import uuid
from datetime import date
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
for _p in (_ROOT, _ROOT / "proyecto1"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

psycopg = pytest.importorskip("psycopg")
from psycopg.conninfo import conninfo_to_dict, make_conninfo  # noqa: E402

DDL_FILES = ("00_roles_schemas", "10_bronze", "20_silver", "30_gold", "35_control", "40_matviews")
FAMILY = "FAM_E2E_0325"
A = "LU9032500011"          # EUR class hedged to EUR
B = "LU9032500029"          # USD class, unhedged: its factsheet is the one the fallback reads
HARVEST = "2026-12-01T00:00:00"

_KIID = (
    "Key Investor Information. This document provides you with key investor information about this fund. It is not marketing material. "
    "Objectives and investment policy. The fund aims to increase the value of your investment over the long term. The fund invests at least "
    "two thirds of its assets in shares of companies of any size, in any industry and in any country of the world, including emerging markets. "
    "The investment manager selects companies with strong balance sheets, sustainable competitive advantages and attractive valuations. "
    "The fund may use derivatives for efficient portfolio management. Income is reinvested. You can buy and sell shares on any business day. "
    "Risk and reward profile. Lower risk, typically lower rewards; higher risk, typically higher rewards. 1 2 3 4 5 6 7. The fund is in category 6 "
    "because it invests in company shares, whose prices can move a lot. Historical data may not be a reliable indication of the future risk profile. "
    "The lowest category does not mean risk free. Charges. The charges you pay are used to pay the costs of running the fund, including marketing "
    "and distribution. These charges reduce the potential growth of your investment. Entry charge 5.00%. Exit charge none. Ongoing charges 1.80%. "
    "Performance fee none. Past performance. Past performance is not a reliable indicator of future results. The fund was launched in 2010. "
    "Practical information. The depositary is a bank in Luxembourg. Further information, the prospectus and the latest reports are available free "
    "of charge from the management company. The tax legislation of the home state may have an impact on your personal tax position. "
)
KIID_TEXT = (_KIID * 4)[:6000]


@pytest.fixture()
def e2e_conn(monkeypatch):
    dsn = os.environ.get("FONDOS_TEST_PG_DSN")
    if not dsn:
        pytest.skip("FONDOS_TEST_PG_DSN not set: run through scripts/gov/delivery/run_pg_tests.py")
    name = f"fondos_e2e_{uuid.uuid4().hex[:10]}"
    with psycopg.connect(dsn, autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{name}"')
    e2e_dsn = make_conninfo(**{**conninfo_to_dict(dsn), "dbname": name})
    conn = None
    try:
        with psycopg.connect(e2e_dsn, autocommit=True) as ddl:
            for stem in DDL_FILES:
                ddl.execute((_ROOT / "db" / "pg" / f"{stem}.sql").read_text(encoding="utf-8"))
        monkeypatch.setenv("FONDOS_PG_DSN", e2e_dsn)
        monkeypatch.setenv("FONDOS_DB_BACKEND", "postgres")
        for var in ("FONDOS_BACKLOG_PG_DSN", "FONDOS_BACKLOG_PG_DSN_AGENT", "FONDOS_BACKLOG_PG_DSN_HUMAN", "FONDOS_PG_DSN_OWNER"):
            monkeypatch.delenv(var, raising=False)
        conn = psycopg.connect(e2e_dsn, autocommit=True)             # seeds and reads; the pass opens its own connection (the CLI's get_connection)
        conn.execute("SET search_path = gold, silver, bronze, control, public")
        yield conn
    finally:
        if conn is not None and not conn.closed:
            conn.close()
        with psycopg.connect(dsn, autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


def _seed(conn):
    conn.execute("INSERT INTO fund_families (family_id, family_name, fund_nature, n_funds, updated_at) VALUES (%s, 'ACME GLOBAL OPPORTUNITIES', "
                 "'Renta Variable', 2, now())", (FAMILY,))
    for isin, name, ccy, hp in ((A, "ACME GLOBAL OPPORTUNITIES A EURHDG ACC", "EUR", "Hedged"),
                                (B, "ACME GLOBAL OPPORTUNITIES A USD ACC", "USD", "Unhedged")):
        conn.execute("INSERT INTO db_document_catalogue (harvest_ts, gestora_label, cod_db, fund_name, isin, link_label, href, cod_sus, idioma) "
                     "VALUES (%s, 'ACME ASSET MANAGEMENT', %s, %s, %s, 'KIID', %s, 'KIID', 'EN')",
                     (HARVEST, f"DB{isin}", name, isin, f"https://example.invalid/kiid/{isin}.pdf"))
        conn.execute("INSERT INTO fund_kiid_metadata (isin, kiid_class, kiid_status, raw_kiid_text, kiid_downloaded_at) VALUES (%s, 1, 'CACHED', %s, now())",
                     (isin, KIID_TEXT))
        conn.execute("INSERT INTO fund_master (isin, fund_name, fund_currency, hedging_policy, fund_family_id, fund_nature, heuristic_block, heuristic_core, "
                     "in_current_universe) VALUES (%s, %s, %s, %s, %s, 'Renta Variable', 'renta_variable', 1, 1)", (isin, name, ccy, hp, FAMILY))
    as_of = date(2026, 11, 30)
    conn.execute("INSERT INTO fund_distributor_terms (isin, distributor, as_of, as_of_source, parse_status) VALUES (%s, 'DB', %s, 'printed', 'ok')", (B, as_of))
    for rank, (label, w) in enumerate((("United States Dollar", 85.0), ("Euro", 10.0), ("Japanese Yen", 5.0)), start=1):
        conn.execute("INSERT INTO fund_factsheet_breakdown (isin, distributor, as_of, section, rank, label_raw, label, weight_pct, data_as_of) "
                     "VALUES (%s, 'DB', %s, 'currency', %s, %s, %s, %s, %s)", (B, as_of, rank, label, label, w, date(2026, 10, 1)))


def _all_switches_on(monkeypatch):
    from shared import config as cfg
    on = [n for n in dir(cfg) if n.endswith("_ENABLED") and isinstance(getattr(cfg, n), bool)]
    for n in on:
        monkeypatch.setattr(cfg, n, True)
    return on


def _no_http(monkeypatch):
    import requests

    def _refuse(*a, **k):
        raise AssertionError("HTTP attempted in the hermetic run_block test")
    monkeypatch.setattr(requests.Session, "request", _refuse)


def _pass(monkeypatch):
    """One P1 pass exactly as the owner runs it: proyecto1/run_block.py main() (its own connection, schema and EffectiveReader alignment checks,
    run_block, the global normalisation, the universe reconciliation, the commit)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("run_block_cli_e2e", _ROOT / "proyecto1" / "run_block.py")
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    monkeypatch.setattr(sys, "argv", ["run_block.py", "--nature-first", "--master-db", "--list-isin", f"{A},{B}", "--stop-on-error"])
    cli.main()


def _state(conn):
    rows = conn.execute("SELECT isin, asset_currency, asset_currency_source FROM fund_master WHERE isin = ANY(%s) ORDER BY isin", ([A, B],)).fetchall()
    return {r[0]: (r[1], r[2]) for r in rows}


def _acy_dq(conn):
    return conn.execute("SELECT COUNT(*) FROM fund_data_quality_issues WHERE check_code = 'ACY_FACTSHEET' AND isin = ANY(%s)", ([A, B],)).fetchone()[0]


def _acy_log(conn):
    return conn.execute("SELECT COUNT(*) FROM ingestion_log WHERE step = 'ACY_FACTSHEET' AND isin = ANY(%s)", ([A, B],)).fetchone()[0]


def _errors(conn):
    return conn.execute("SELECT isin, step, message FROM ingestion_log WHERE status = 'ERROR' AND isin = ANY(%s)", ([A, B],)).fetchall()


def _published(conn):
    return {r[0] for r in conn.execute("SELECT DISTINCT isin FROM ingestion_log WHERE step = 'PUBLISH_FUND' AND status = 'OK' AND isin = ANY(%s)",
                                       ([A, B],)).fetchall()}


def test_run_block_end_to_end_every_switch_on_fills_from_the_unhedged_sibling(e2e_conn, monkeypatch):
    _seed(e2e_conn)
    switches = _all_switches_on(monkeypatch)
    assert "ASSET_CURRENCY_FACTSHEET_ENABLED" in switches and "ASSET_CURRENCY_CLASS_TAIL_ENABLED" in switches
    _no_http(monkeypatch)

    _pass(monkeypatch)
    assert _published(e2e_conn) == {A, B}
    assert _errors(e2e_conn) == []
    assert _state(e2e_conn) == {A: ("USD", "factsheet"), B: ("USD", "factsheet")}
    assert _acy_dq(e2e_conn) == 2
    assert _acy_log(e2e_conn) == 2

    _pass(monkeypatch)                                                  # fixpoint: the second pass changes nothing and logs no new change
    assert _errors(e2e_conn) == []
    assert _state(e2e_conn) == {A: ("USD", "factsheet"), B: ("USD", "factsheet")}
    assert _acy_dq(e2e_conn) == 0                                        # the DQ table is the current state: an unchanged value carries no row
    assert _acy_log(e2e_conn) == 2                                       # the history: no new ACY_FACTSHEET line


def test_run_block_end_to_end_fallback_off_never_writes_factsheet(e2e_conn, monkeypatch):
    _seed(e2e_conn)
    _all_switches_on(monkeypatch)
    from shared import config as cfg
    monkeypatch.setattr(cfg, "ASSET_CURRENCY_FACTSHEET_ENABLED", False)
    _no_http(monkeypatch)

    _pass(monkeypatch)
    assert _published(e2e_conn) == {A, B}
    assert _errors(e2e_conn) == []
    state = _state(e2e_conn)
    assert all(src != "factsheet" for _, src in state.values()), state
    assert _acy_dq(e2e_conn) == 0
