"""
tests/test_report_integrity_fnd0492.py -- scripts/audit/p3/report_integrity.py (FND-0492, plan items 0.5 / 0.6): --verify states, --quarantine moves
an ALTERED / UNSEALED report with its evidence and records the hashes, refuses a MATCH one without --force. Files only, no DB.
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

from proyecto3.src import report_seal as rs

_ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("report_integrity_t", _ROOT / "scripts" / "audit" / "p3" / "report_integrity.py")
ri = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ri)


def _report(folder: Path, name: str, sealed: bool) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    x = folder / name
    x.write_bytes(b"PK " + name.encode())
    rs.csv_path(x).write_text("m,r\n", encoding="utf-8")
    rs.manifest_path(x).write_text("{}", encoding="utf-8")
    if sealed:
        rs.seal(x)
    return x


def test_verify_reports_every_state_and_fails_on_a_live_altered_report(tmp_path, capsys):
    _report(tmp_path, "informe_cartera_20261201.xlsx", sealed=True)
    _report(tmp_path / "borradores", "informe_cartera_20261130_a_b1.xlsx", sealed=False)
    assert ri.main(["--verify", "--base", str(tmp_path)]) == ri.RC_OK
    out = capsys.readouterr().out
    assert "MATCH" in out and "UNSEALED" in out
    y = _report(tmp_path / "borradores", "informe_cartera_20261208_a_b2.xlsx", sealed=True)
    rs.set_readonly([y], False)
    y.write_bytes(b"edited")
    assert ri.main(["--verify", "--base", str(tmp_path)]) == ri.RC_ALTERED


def test_quarantine_moves_the_report_and_its_evidence_and_records_the_hashes(tmp_path, capsys):
    d = tmp_path / "borradores"
    x = _report(d, "informe_cartera_20261208_a_b2.xlsx", sealed=True)
    rs.set_readonly([x], False)
    x.write_bytes(b"edited in LibreOffice")
    sha = rs.sha256(x)
    assert ri.main(["--quarantine", str(x)]) == ri.RC_OK
    q = d / ri.QUARANTINE_SUBDIR
    assert not x.exists() and (q / x.name).exists() and (q / rs.csv_path(x).name).exists() and (q / rs.manifest_path(x).name).exists()
    record = json.loads((q / f"{x.stem}.quarantine.json").read_text(encoding="utf-8"))
    assert record["state"] == rs.ALTERED and record["files"][x.name] == sha
    assert rs.verify(q / x.name)[0] == rs.ALTERED                                  # the evidence keeps its state in quarantine
    assert ri.main(["--verify", "--base", str(tmp_path)]) == ri.RC_OK               # ALTERED in quarantine does not fail --verify
    assert ri.main(["--quarantine", str(q / x.name)]) == ri.RC_REFUSED              # already in quarantine


def test_quarantine_refuses_a_match_report_without_force(tmp_path):
    x = _report(tmp_path, "informe_cartera_20261208_a_b3.xlsx", sealed=True)
    assert ri.main(["--quarantine", str(x)]) == ri.RC_REFUSED and x.exists()
    assert ri.main(["--quarantine", str(x), "--force"]) == ri.RC_OK and not x.exists()


def test_usage_and_missing_file(tmp_path):
    assert ri.main([]) == ri.RC_USAGE
    assert ri.main(["--quarantine", str(tmp_path / "nope.xlsx")]) == ri.RC_REFUSED


def test_a_locked_file_moves_nothing_and_leaves_no_copy(tmp_path, monkeypatch, capsys):
    """2026-12-12: shutil.move fell back to copy + delete on a file open in LibreOffice and left a copy in quarantine. Now all or nothing."""
    d = tmp_path / "borradores"
    x = _report(d, "informe_cartera_20261208_a_b4.xlsx", sealed=False)
    real = ri.os.replace
    calls = []

    def _locked_second(src, dst):
        calls.append(src)
        if len(calls) == 2:                                                        # the month table is locked
            raise PermissionError(32, "being used by another process", str(src))
        return real(src, dst)
    monkeypatch.setattr(ri.os, "replace", _locked_second)
    assert ri.main(["--quarantine", str(x)]) == ri.RC_REFUSED
    assert x.exists() and rs.csv_path(x).exists() and rs.manifest_path(x).exists()
    q = d / ri.QUARANTINE_SUBDIR
    assert not any(q.glob("*.xlsx")) and not any(q.glob("*.csv")) and "no se ha movido nada" in capsys.readouterr().out
