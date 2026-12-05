# proyecto1/tests/test_fund_writer_hedging_retract_fnd0325_pg.py
# -*- coding: utf-8 -*-
"""FND-0325 BL-66: the writer side of the Hedging_Policy retraction, against the real DDL (hermetic PG, `pg_conn` savepoint).

COALESCE never writes NULL, so a stale 'Hedged' survives every pass. The pipeline marks a retraction with record['_hedging_policy_cleared'];
only then the column is overwritten ('ow') with the final value, NULL included. Without the marker the stored value stays (P#1)."""
from __future__ import annotations

import os
import sys

_TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
_CORE_DIR = os.path.normpath(os.path.join(_TESTS_DIR, "..", "core"))
_P1_DIR = os.path.normpath(os.path.join(_TESTS_DIR, ".."))
for _p in (_CORE_DIR, _P1_DIR, _TESTS_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import fund_writer  # noqa: E402
from test_fund_writer_pg_upsert import _minimal_partial_record  # noqa: E402

ISIN = "ZZ00000F0325"


def _seed_hedged(conn):
    conn.execute("SET search_path = gold, silver, bronze, control, public")
    fund_writer.upsert_fund_master(conn, _minimal_partial_record(ISIN, "Renta Variable", "TEST FND0325"))
    conn.execute("UPDATE fund_master SET hedging_policy = 'Hedged' WHERE isin = %s", (ISIN,))


def _hp(conn):
    return conn.execute("SELECT hedging_policy FROM fund_master WHERE isin = %s", (ISIN,)).fetchone()[0]


def _record(**over):
    rec = _minimal_partial_record(ISIN, "Renta Variable", "TEST FND0325")
    rec.update(over)
    return rec


def test_without_the_marker_a_null_keeps_the_stored_hedged(pg_conn):
    _seed_hedged(pg_conn)
    fund_writer.upsert_fund_master(pg_conn, _record(Hedging_Policy=None))
    assert _hp(pg_conn) == "Hedged"                                            # P#1: COALESCE, the defect FND-0325 found


def test_a_retraction_writes_null(pg_conn):
    _seed_hedged(pg_conn)
    fund_writer.upsert_fund_master(pg_conn, _record(Hedging_Policy=None, _hedging_policy_cleared=True))
    assert _hp(pg_conn) is None


def test_a_retraction_writes_the_final_value_of_the_rules(pg_conn):
    """The natural-currency default gives UNHEDGED in the same pass: the writer stores it (normalised)."""
    _seed_hedged(pg_conn)
    fund_writer.upsert_fund_master(pg_conn, _record(Hedging_Policy="UNHEDGED", _hedging_policy_cleared=True))
    assert _hp(pg_conn) == "Unhedged"


def test_the_marker_never_reaches_the_sql(pg_conn):
    _seed_hedged(pg_conn)
    rec = _record(Hedging_Policy=None, _hedging_policy_cleared=True)
    fund_writer.upsert_fund_master(pg_conn, rec)
    assert "_hedging_policy_cleared" not in rec
