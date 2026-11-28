"""
tests/test_p1p2_cycle_report_flags.py -- FND-0239: the cycle telemetry warnings reach the [ATENCION] lines of the cycle report (pure functions plus the collector with stubs, no database).

The report runs BEFORE telemetry closes the cycle (the end-of-cycle flags are not stored yet), so the collector joins the stored flags of the running cycle with the same catalogue rules evaluated
read-only now. R-7: no database, no pipeline imports.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))
_SPEC = importlib.util.spec_from_file_location("p1p2_cycle_report_flags", _ROOT / "scripts" / "launch" / "p1p2_cycle_report.py")
cr = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(cr)

from shared import cycle_telemetry_flags as ctf  # noqa: E402


class _Cursor:
    def __init__(self, rows):
        self.rows = rows

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return self.rows[0] if self.rows else None


class _Conn:
    """Answers the two reads of the collector: the latest cycle id and the stored flags."""

    def __init__(self, flags, latest="C1"):
        self.flags, self.latest, self.rolled_back = flags, latest, False

    def execute(self, sql, params=None):
        if "FROM control.cycle_run" in sql:
            return _Cursor([(self.latest,)] if self.latest else [])
        return _Cursor(self.flags)

    def rollback(self):
        self.rolled_back = True


@pytest.fixture
def evaluated(monkeypatch):
    now = [("FAMILY_REFRESH_PENDING", "HIGH", "", "3 active funds await the family refresh", 3.0),
           ("STEP_SLOW", "WARN", "P2_CALC", "P2_CALC took 900 s, at 2.0x its baseline", 2.0)]
    monkeypatch.setattr(ctf, "load_facts", lambda conn, cycle_id: {"cycle": cycle_id})
    monkeypatch.setattr(ctf, "evaluate", lambda facts, status: now)
    return now


def test_stored_and_running_flags_are_joined_without_repeating_one(evaluated):
    conn = _Conn([("STEP_SLOW", "WARN", "P2_CALC", "stored wording", "FND-0001"), ("BACKFILL_NO_WORK", "WARN", "run", "recomputed=0", None)])
    out = cr.collect_cycle_flags(conn, "C9")
    assert out["cycle_id"] == "C9"
    got = {(f["flag_code"], f["scope"]): f for f in out["flags"]}
    assert set(got) == {("STEP_SLOW", "P2_CALC"), ("BACKFILL_NO_WORK", "run"), ("FAMILY_REFRESH_PENDING", "")}
    assert got[("STEP_SLOW", "P2_CALC")]["detail"] == "stored wording" and got[("STEP_SLOW", "P2_CALC")]["ap_id"] == "FND-0001"


def test_without_a_cycle_id_the_latest_recorded_cycle_is_used(evaluated):
    assert cr.collect_cycle_flags(_Conn([], latest="C7"), None)["cycle_id"] == "C7"


def test_no_recorded_cycle_says_so_and_adds_no_line(evaluated):
    out = cr.collect_cycle_flags(_Conn([], latest=None), None)
    assert out == {"cycle_id": None, "flags": []}
    assert cr.cycle_flag_lines(out) == []


def test_a_failed_read_never_costs_the_report():
    class Broken(_Conn):
        def execute(self, sql, params=None):
            raise RuntimeError("relation does not exist")

    conn = Broken([])
    out = cr.collect_cycle_flags(conn, "C1")
    assert "error" in out and conn.rolled_back
    assert cr.cycle_flag_lines(out) == [f"telemetria de ciclo: los avisos no se pudieron leer ({out['error']})"]


def test_lines_show_high_first_name_the_ticket_and_skip_info():
    out = {"cycle_id": "C1", "flags": [
        {"flag_code": "A_WARN", "severity": "WARN", "scope": "s", "detail": "d1", "ap_id": None},
        {"flag_code": "B_HIGH", "severity": "HIGH", "scope": "", "detail": "d2", "ap_id": "FND-0002"},
        {"flag_code": "C_INFO", "severity": "INFO", "scope": "", "detail": "d3", "ap_id": None}]}
    lines = cr.cycle_flag_lines(out)
    assert lines == ["telemetria B_HIGH [HIGH]: d2 (ticket FND-0002)", "telemetria A_WARN [WARN] s: d1 (sin ticket)"]


def test_attention_items_carries_the_flag_lines(monkeypatch):
    monkeypatch.setattr(cr, "cycle_flag_lines", lambda out: ["telemetria X [HIGH]: y (sin ticket)"])
    report = {"universe": {"active": 1}, "wrong_doc_stale": [], "nav_stale": [], "real_orphans": {}, "cycle_flags": {"cycle_id": "C1", "flags": []}}
    monkeypatch.setattr(cr, "coverage_pct", lambda r: {})
    assert "telemetria X [HIGH]: y (sin ticket)" in cr.attention_items(report, None)
