# tests/test_backlog_doc_only_pg.py
# -*- coding: utf-8 -*-
"""Phase `doc_only` (db/pg_backlog/99a_doc_only.sql, owner order 2026-11-28): a documents-only delivery is closed as DOC_ONLY by a human, with an owner sign-off log, without code probes;
every other door keeps refusing the value. Hermetic PostgreSQL, the real gate in ENFORCE. Run with python scripts/gov/delivery/run_pg_tests.py."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
for _p in (str(_ROOT), str(_ROOT / "scripts" / "mig" / "backlog"), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import migrate_backlog_v2 as mig  # noqa: E402
from test_backlog_relations_pg import REL, enforce, rfd  # noqa: E402
from test_backlog_transitions_pg import ME, OWNER, _base, _mk, refused, status, tr  # noqa: E402

PHASES = ("relations", "groups", "sync", "hook", "collision", "autonomy", "events", "modules", "probes", "doc_only")
SESSION = "FND_20261128_DEV_DOCTEST"
NOTE = "closed as a documents-only delivery in a test"


@pytest.fixture
def db(pg_conn):
    _base(pg_conn)
    for phase in PHASES:
        mig.migrate(pg_conn, phase)
    enforce(pg_conn)
    return pg_conn


def close_doc(conn, ap, actor=OWNER, release=REL):
    return conn.execute("SELECT backlog.sp_close_doc_only(%s, %s, %s, %s, %s)", (ap, actor, SESSION, release, NOTE)).fetchone()[0]


def signoff(conn, ap, text="Owner sign-off 2026-11-28: accepted"):
    conn.execute("INSERT INTO backlog.BACKLOG_LOGS (action_point_id, username, comment) VALUES (%s, %s, %s)", (ap, ME, text))


def ready(conn, signed=True):
    ap = _mk(conn)
    tr(conn, ap, "IN_PROGRESS")
    rfd(conn, ap)
    if signed:
        signoff(conn, ap)
    return ap


def row(conn, ap):
    return tuple(conn.execute("SELECT status, solution_type, release_version, deployment_ts IS NULL, closure_ts IS NOT NULL FROM backlog.BACKLOG WHERE action_point_id = %s", (ap,)).fetchone())


def test_the_phase_adds_the_door_and_the_value_and_is_idempotent(db):
    have = mig.existing(db, "doc_only")
    assert have["routines"] == ["sp_close_doc_only"] and have["missing_requires"] == []
    mig.migrate(db, "doc_only")
    checks = [r[0] for r in db.execute("SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conrelid = 'backlog.backlog'::regclass AND contype = 'c' "
                                       "AND pg_get_constraintdef(oid) LIKE '%%solution_type%%'").fetchall()]
    assert len(checks) == 1 and "DOC_ONLY" in checks[0]


def test_a_signed_off_ticket_closes_as_doc_only_without_a_probe_and_without_a_deployment(db):
    ap = ready(db)                                                     # no closing condition at all: a CODE_FIX closure would be refused with NO_PROBES
    close_doc(db, ap)
    assert row(db, ap) == ("CLOSED", "DOC_ONLY", REL, True, True)
    detail = db.execute("SELECT detail->>'solution_type' FROM backlog.status_event WHERE action_point_id = %s AND to_status = 'CLOSED'", (ap,)).fetchone()[0]
    assert detail == "DOC_ONLY"


def test_an_invalidated_probe_does_not_block_a_documents_closure(db):
    ap = ready(db)
    db.execute("SELECT backlog.sp_add_close_condition(%s, 'manual', '[]'::jsonb, 'a manual acceptance condition for the test', %s)", (ap, ME))
    db.execute("SELECT backlog.sp_record_probe_event(%s, 'INVALIDATED', NULL, 'IMPACT:aaaaaaaaaaaa', 'system:autopilot')", (ap,))
    close_doc(db, ap)
    assert status(db, ap) == "CLOSED"


@pytest.mark.parametrize("actor", [ME, "system:autopilot"])
def test_only_a_human_closes_doc_only(db, actor):
    ap = ready(db)
    refused(db, "human actor only", close_doc, ap, actor=actor)
    assert status(db, ap) == "READY_FOR_DEPLOY"


def test_refused_without_the_sign_off_log(db):
    ap = ready(db, signed=False)
    signoff(db, ap, "the owner has not signed this: Owner sign-off pending")      # the marker must START the row
    refused(db, "Owner sign-off", close_doc, ap)


def test_refused_unless_ready_for_deploy_and_with_a_release_label(db):
    ap = _mk(db)
    tr(db, ap, "IN_PROGRESS")
    signoff(db, ap)
    refused(db, "READY_FOR_DEPLOY", close_doc, ap)
    other = ready(db)
    refused(db, "release label", close_doc, other, release="nope")


def test_an_open_prerequisite_still_blocks(db):
    blocker, ap = _mk(db), ready(db)
    db.execute("INSERT INTO backlog.backlog_link_event (from_id, to_id, link_type, status, evidence, username) VALUES (%s, %s, 'DEPENDS_ON', 'CONFIRMED', 'test', %s)", (ap, blocker, OWNER))
    refused(db, "delivery gate", close_doc, ap)


def test_the_other_doors_keep_refusing_the_value(db):
    ap = ready(db)
    refused(db, "closing needs solution_type", tr, ap, "CLOSED", actor=OWNER, solution_type="DOC_ONLY", release_version=REL)


def test_the_rollback_removes_the_door_only(db):
    ap = ready(db)
    close_doc(db, ap)
    mig.migrate(db, "doc_only", down=True)
    assert mig.existing(db, "doc_only")["routines"] == [] and row(db, ap)[1] == "DOC_ONLY"
