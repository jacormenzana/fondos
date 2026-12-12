"""
proyecto3/tests/test_report_seal_fnd0492.py -- the seal of a P3 report (FND-0492, plan item 0.5).

MATCH passes; ALTERED (an edited workbook or month table, a sealed file gone), UNSEALED (no manifest, a manifest without a seal) refuse,
both when the generator would overwrite the report and at promotion (GATE:REPORT_ALTERED). Files only, no DB.
"""
from __future__ import annotations

import json
import os
import stat

import pytest

from proyecto3.src import report_seal as rs
from proyecto3.src import scenario_lifecycle as lc

SID = "cartera_x_202612_b20261208225059"


def _report(tmp_path, day="20261208", csv=True, manifest=True):
    x = tmp_path / f"informe_cartera_{day}_{SID}.xlsx"
    x.write_bytes(b"PK workbook " + day.encode())
    if csv:
        rs.csv_path(x).write_text("month,ret\n2026-11,0.01\n", encoding="utf-8")
    if manifest:
        rs.manifest_path(x).write_text(json.dumps({"scenario_id": SID, "engine": "point_in_time"}), encoding="utf-8")
    return x


def _writable(p):
    return bool(os.stat(p).st_mode & stat.S_IWUSR)


def _edit(p, data: bytes):
    rs.set_readonly([p], False)
    p.write_bytes(data)


def test_a_sealed_report_is_match_and_read_only(tmp_path):
    x = _report(tmp_path)
    art = rs.seal(x, SID)
    assert art["xlsx_sha256"] == rs.sha256(x) and art["csv_sha256"] == rs.sha256(rs.csv_path(x))
    assert rs.verify(x)[0] == rs.MATCH
    assert not any(_writable(p) for p in rs.report_files(x))
    manifest = json.loads(rs.manifest_path(x).read_text(encoding="utf-8"))
    assert manifest["engine"] == "point_in_time" and manifest["scenario_id"] == SID       # the backtest evidence is kept


def test_a_report_without_backtest_evidence_gets_a_manifest(tmp_path):
    x = _report(tmp_path, csv=False, manifest=False)
    art = rs.seal(x, SID)
    assert art["csv_sha256"] is None and rs.verify(x)[0] == rs.MATCH


def test_an_edited_workbook_or_month_table_is_altered(tmp_path):
    x = _report(tmp_path)
    rs.seal(x, SID)
    _edit(x, b"PK workbook edited in LibreOffice")
    assert rs.verify(x)[0] == rs.ALTERED
    y = _report(tmp_path, day="20261209")
    rs.seal(y, SID)
    _edit(rs.csv_path(y), b"month,ret\n2026-11,0.99\n")
    assert rs.verify(y)[0] == rs.ALTERED


def test_a_missing_sealed_file_is_altered(tmp_path):
    x = _report(tmp_path)
    rs.seal(x, SID)
    rs.set_readonly([rs.csv_path(x)], False)
    rs.csv_path(x).unlink()
    assert rs.verify(x)[0] == rs.ALTERED


def test_no_manifest_or_a_manifest_without_seal_is_unsealed(tmp_path):
    assert rs.verify(_report(tmp_path, manifest=False))[0] == rs.UNSEALED
    assert rs.verify(_report(tmp_path, day="20261209"))[0] == rs.UNSEALED
    x = _report(tmp_path, day="20261210")
    rs.manifest_path(x).write_text("{not json", encoding="utf-8")
    assert rs.verify(x)[0] == rs.UNSEALED


def test_overwrite_only_a_match_report(tmp_path):
    rs.prepare_overwrite(tmp_path / "informe_cartera_20261212.xlsx")                       # nothing there: nothing to do
    x = _report(tmp_path)
    rs.seal(x, SID)
    rs.prepare_overwrite(x)
    assert all(_writable(p) for p in rs.report_files(x))                                   # MATCH: writable, ready to be replaced
    rs.seal(x, SID)
    _edit(x, b"edited")
    with pytest.raises(rs.ReportSealError, match="ALTERED"):
        rs.prepare_overwrite(x)
    with pytest.raises(rs.ReportSealError, match="UNSEALED"):
        rs.prepare_overwrite(_report(tmp_path, day="20261209"))


def test_scenario_seal_problem(tmp_path):
    assert "no hay informe" in rs.scenario_seal_problem(tmp_path, SID)
    old = _report(tmp_path, day="20261201")                                                 # an old unsealed report does not block ...
    new = _report(tmp_path, day="20261208")
    rs.seal(new, SID)
    assert rs.scenario_seal_problem(tmp_path, SID) is None
    rs.seal(old, SID)
    _edit(old, b"edited")                                                                   # ... an ALTERED one does, whatever its date
    assert "ALTERED" in rs.scenario_seal_problem(tmp_path, SID)


def test_the_newest_report_must_be_match(tmp_path):
    old = _report(tmp_path, day="20261201")
    rs.seal(old, SID)
    _report(tmp_path, day="20261208")                                                       # newest, written before the seal existed
    assert "UNSEALED" in rs.scenario_seal_problem(tmp_path, SID)


def test_quarantine_is_out_of_reach(tmp_path):
    q = tmp_path / "quarantine"
    q.mkdir()
    _report(q)
    assert "no hay informe" in rs.scenario_seal_problem(tmp_path, SID)


def test_the_gate_is_hard_and_no_override_covers_it():
    from datetime import datetime, timezone
    from shared.statistical_audit.gating import AuditScope
    out = lc.evaluate_promotion(status="DRAFT", n_funds=30, weight_sum=1.0, stale_checks=[], exposure_non_eur=0.2, budget=0.3,
                                audit=AuditScope(run_id="r", run_ts=datetime(2026, 12, 12, 12, tzinfo=timezone.utc)),
                                built_at=datetime(2026, 12, 12, 11, tzinfo=timezone.utc), ap_exists=True,
                                accept_alarms="un motivo", accept_ap="FND-0492", report_seal_problem="x.xlsx esta ALTERED")
    assert any(b.startswith(f"[GATE:{lc.GATE_REPORT_ALTERED}]") for b in out.blockers)
    assert lc.GATE_REPORT_ALTERED not in lc.OVERRIDABLE_GATES


def test_the_report_cli_exits_4_on_a_seal_refusal(monkeypatch, capsys):
    import importlib.util
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    spec = importlib.util.spec_from_file_location("p3_generate_report_t", root / "scripts" / "launch" / "p3_generate_report.py")
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    import shared.db
    import proyecto3.src.monthly_report as mr

    class _Conn:
        def close(self):
            pass
    monkeypatch.setattr(shared.db, "get_connection", lambda: _Conn())

    def _refuse(*a, **k):
        raise rs.ReportSealError("x.xlsx ya existe y esta ALTERED")
    monkeypatch.setattr(mr, "generate_report", _refuse)
    assert cli.main(["--scenario", SID]) == cli.EXIT_REPORT_SEAL == 4
    assert "ALTERED" in capsys.readouterr().out
