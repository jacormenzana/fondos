"""
proyecto3/src/report_seal.py -- the seal of a P3 report (FND-0492, P3 report audit plan item 0.5).

A report is the workbook `informe_cartera_*.xlsx`, its month table `<stem>_backtest.csv` and its manifest `<stem>_backtest_manifest.json`.
After the last save, `seal` writes `artifacts: {xlsx_sha256, csv_sha256, written_at}` into the manifest and makes the three files read-only.
`verify` says what a report is now:

    MATCH     the manifest has a seal and every sealed file hashes to it
    ALTERED   the manifest has a seal and a file differs from it (or a sealed file is gone)
    UNSEALED  no manifest, or a manifest without a seal (every report written before the seal existed)

The generator overwrites a report of the same name only when it verifies MATCH (`prepare_overwrite`); an ALTERED or UNSEALED file is
quarantined first (`scripts/audit/p3/report_integrity.py --quarantine`). The promotion gate GATE:REPORT_ALTERED refuses unless the scenario's
newest report is MATCH. Why: on 2026-12-09 00:00:48 a DRAFT workbook was edited and saved in LibreOffice after it was written (column L
`=F*K/100` and `SUM(L3:L32)` added) and nothing could tell it from the generated file. No DB access; R-7.
"""
from __future__ import annotations

import hashlib
import json
import os
import stat
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

MATCH, ALTERED, UNSEALED = "MATCH", "ALTERED", "UNSEALED"
SEAL_KEY = "artifacts"


class ReportSealError(RuntimeError):
    """An existing report cannot be overwritten: it is not MATCH."""


def csv_path(xlsx: Path) -> Path:
    return xlsx.with_name(xlsx.stem + "_backtest.csv")


def manifest_path(xlsx: Path) -> Path:
    return xlsx.with_name(xlsx.stem + "_backtest_manifest.json")


def report_files(xlsx: Path) -> list:
    """The report's files that exist (workbook, month table, manifest)."""
    xlsx = Path(xlsx)
    return [p for p in (xlsx, csv_path(xlsx), manifest_path(xlsx)) if p.exists()]


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def set_readonly(paths, readonly: bool) -> None:
    for p in paths:
        mode = os.stat(p).st_mode
        os.chmod(p, (mode & ~(stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH)) if readonly else (mode | stat.S_IWUSR))


def _read_manifest(xlsx: Path) -> Optional[dict]:
    m = manifest_path(xlsx)
    if not m.exists():
        return None
    try:
        data = json.loads(m.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def seal(xlsx: Path, scenario_id: Optional[str] = None, now: Optional[datetime] = None) -> dict:
    """Hash the workbook and its month table into the manifest (created when the report has no backtest evidence) and make the files read-only.
    Call it after the LAST write of the report."""
    xlsx = Path(xlsx)
    manifest = _read_manifest(xlsx) or {}
    if scenario_id is not None:
        manifest.setdefault("scenario_id", scenario_id)
    csv = csv_path(xlsx)
    manifest[SEAL_KEY] = {"xlsx_sha256": sha256(xlsx), "csv_sha256": sha256(csv) if csv.exists() else None,
                          "written_at": (now or datetime.now(timezone.utc)).isoformat(timespec="seconds")}
    m = manifest_path(xlsx)
    if m.exists():
        set_readonly([m], False)
    m.write_text(json.dumps(manifest, indent=2, default=str), encoding="utf-8")
    set_readonly(report_files(xlsx), True)
    return manifest[SEAL_KEY]


def verify(xlsx: Path) -> tuple:
    """(state, detail) of one report. Pure on the files: reads, never writes."""
    xlsx = Path(xlsx)
    manifest = _read_manifest(xlsx)
    if manifest is None:
        return UNSEALED, "sin manifiesto"
    art = manifest.get(SEAL_KEY)
    if not isinstance(art, dict) or not art.get("xlsx_sha256"):
        return UNSEALED, "manifiesto sin sello (informe anterior al sello o manifiesto ilegible)"
    if not xlsx.exists():
        return ALTERED, "el libro sellado no existe"
    got = sha256(xlsx)
    if got != art["xlsx_sha256"]:
        return ALTERED, f"el libro no coincide con su sello (sha256 {got[:12]} != {art['xlsx_sha256'][:12]}, sellado {art.get('written_at')})"
    want_csv, csv = art.get("csv_sha256"), csv_path(xlsx)
    if want_csv:
        if not csv.exists():
            return ALTERED, "la tabla mensual sellada no existe"
        if sha256(csv) != want_csv:
            return ALTERED, "la tabla mensual no coincide con su sello"
    return MATCH, f"sellado {art.get('written_at')}"


def prepare_overwrite(xlsx: Path) -> None:
    """Before the generator writes `xlsx`: nothing there = nothing to do; a MATCH report is made writable to be replaced; anything else raises
    ReportSealError (deterministic, instead of a PermissionError or a silent overwrite of an edited file)."""
    xlsx = Path(xlsx)
    if not xlsx.exists():
        return
    state, detail = verify(xlsx)
    if state != MATCH:
        raise ReportSealError(f"{xlsx.name} ya existe y esta {state} ({detail}): pongalo en cuarentena antes de regenerarlo "
                              f"(python scripts/audit/p3/report_integrity.py --quarantine \"{xlsx}\")")
    set_readonly(report_files(xlsx), False)


def scenario_reports(directory: Path, scenario_id: str) -> list:
    """The reports of one scenario in `directory` (not its subfolders: quarantine is out of reach), oldest first by file name date."""
    directory = Path(directory)
    if not directory.is_dir():
        return []
    return sorted(directory.glob(f"informe_cartera_*_{scenario_id}.xlsx"))


def scenario_seal_problem(directory: Path, scenario_id: str) -> Optional[str]:
    """None when the scenario's newest report is MATCH and none of its reports is ALTERED; else why (GATE:REPORT_ALTERED)."""
    reports = scenario_reports(directory, scenario_id)
    if not reports:
        return (f"no hay informe del escenario en {directory}: genere el informe sellado antes de promover "
                f"(P3_generateReport.bat --scenario {scenario_id})")
    for p in reports:
        state, detail = verify(p)
        if state == ALTERED:
            return f"{p.name} esta ALTERED ({detail}): cuarentena (report_integrity.py --quarantine) y regenerelo"
    state, detail = verify(reports[-1])
    if state != MATCH:
        return f"el informe mas reciente {reports[-1].name} esta {state} ({detail}): regenerelo sellado (P3_generateReport.bat --scenario {scenario_id})"
    return None
