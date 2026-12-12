"""
scripts/audit/p3/report_integrity.py -- the seal state of the P3 reports, and the quarantine of an edited one (FND-0492, plan items 0.5 / 0.6).

    python scripts/audit/p3/report_integrity.py --verify                 # MATCH / ALTERED / UNSEALED of every report (official, borradores, quarantine)
    python scripts/audit/p3/report_integrity.py --quarantine FILE.xlsx   # move an ALTERED / UNSEALED report and its evidence to <its folder>/quarantine/
    python scripts/audit/p3/report_integrity.py --groups                 # per-manager cap by house (shared/manager_groups.py) vs the raw string, + drift list

--verify and --quarantine never connect to the database; --groups reads it (read-only: PRODUCTION + every DRAFT + the universe) and writes nothing.
--verify reads files only. --quarantine moves the workbook, its month table and its manifest
to the `quarantine` subfolder of the report's folder (out of reach of the promotion gate and of the generator's overwrite check), makes them
writable, and records the move in `<name>.quarantine.json` (sha256 of every moved file, seal state, when, from where). A MATCH report is
refused without --force: it is the generator's own file. A file open in another program (Excel, LibreOffice) is reported, never forced.

Exit codes: 0 OK | 1 --verify found an ALTERED report outside quarantine | 2 quarantine refused (MATCH without --force, missing or locked file) | 100 usage.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[3]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from proyecto3.src import report_seal as rs  # noqa: E402

QUARANTINE_SUBDIR = "quarantine"
RC_OK, RC_ALTERED, RC_REFUSED, RC_USAGE = 0, 1, 2, 100


def _report_dirs(base: Path) -> list:
    """(label, folder) of every place a report lives: the official folder, borradores, and the quarantine of each."""
    out = [("oficial", base), ("borradores", base / "borradores")]
    out += [(f"{label}/{QUARANTINE_SUBDIR}", d / QUARANTINE_SUBDIR) for label, d in list(out)]
    return [(label, d) for label, d in out if d.is_dir()]


def verify_all(base: Path) -> int:
    altered_live = 0
    counts: dict = {}
    for label, d in _report_dirs(base):
        for x in sorted(d.glob("informe_cartera_*.xlsx")):
            state, detail = rs.verify(x)
            counts[state] = counts.get(state, 0) + 1
            if state == rs.ALTERED and QUARANTINE_SUBDIR not in label:
                altered_live += 1
            print(f"{state:9s} {label:24s} {x.name}  ({detail})")
    print("resumen: " + (", ".join(f"{k} {v}" for k, v in sorted(counts.items())) or "ningun informe")
          + (f"; {altered_live} ALTERED fuera de cuarentena" if altered_live else ""))
    return RC_ALTERED if altered_live else RC_OK


def quarantine(xlsx: Path, force: bool = False, now: datetime | None = None) -> int:
    xlsx = Path(xlsx).resolve()
    if not xlsx.exists():
        print(f"ERROR: {xlsx} no existe")
        return RC_REFUSED
    if xlsx.parent.name == QUARANTINE_SUBDIR:
        print(f"ERROR: {xlsx.name} ya esta en cuarentena")
        return RC_REFUSED
    state, detail = rs.verify(xlsx)
    if state == rs.MATCH and not force:
        print(f"ERROR: {xlsx.name} verifica MATCH ({detail}): es el fichero del generador; --force para apartarlo igualmente")
        return RC_REFUSED
    files = rs.report_files(xlsx)
    record = {"report": xlsx.name, "origin": str(xlsx.parent), "state": state, "detail": detail,
              "moved_at": (now or datetime.now(timezone.utc)).isoformat(timespec="seconds"),
              "files": {p.name: rs.sha256(p) for p in files}}
    target = xlsx.parent / QUARANTINE_SUBDIR
    target.mkdir(exist_ok=True)
    clash = [p.name for p in files if (target / p.name).exists()]
    if clash:
        print(f"ERROR: ya hay en {target} ficheros con el mismo nombre: {', '.join(clash)}")
        return RC_REFUSED
    moved = []
    try:
        for p in files:                                         # an atomic rename (same volume): a locked file fails BEFORE anything is copied
            os.replace(p, target / p.name)                      # (shutil.move would fall back to copy + delete and leave a copy behind)
            moved.append(p)
    except OSError as exc:
        for p in reversed(moved):                               # all or nothing: put back what already moved
            os.replace(target / p.name, p)
        if not any(target.iterdir()):
            target.rmdir()
        print(f"ERROR: no se pudo mover {Path(getattr(exc, 'filename', '') or '').name or 'un fichero'} ({type(exc).__name__}): cierre el informe en "
              "Excel / LibreOffice y repita; no se ha movido nada")
        return RC_REFUSED
    rs.set_readonly([target / p.name for p in moved], False)
    (target / f"{xlsx.stem}.quarantine.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
    print(f"CUARENTENA: {xlsx.name} ({state}: {detail}) y {len(files) - 1} fichero(s) de evidencia -> {target}")
    for name, sha in record["files"].items():
        print(f"    {name}  sha256 {sha}")
    return RC_OK


def _groups_report(scenarios: list, universe: list, cap: int) -> list:
    """Pure: the --groups lines. `scenarios` = [(scenario_id, status, [(isin, management_company), ...])], `universe` = [(isin, management_company)]."""
    from shared import manager_groups as mg
    lines = [f"Tope por gestora: {cap} fondos (portfolio_builder.MAX_FUNDS_PER_MGR). Clave actual = cadena bruta; clave nueva = casa (shared/manager_groups.py)."]
    for sid, status, holdings in scenarios:
        raw = {k: v for k, v in _count(holdings, lambda isin, mc: mc or mg.UNKNOWN).items() if len(v) > cap}
        house = mg.breaches(holdings, cap)
        lines.append(f"{status:10s} {sid}: {len(holdings)} fondos; exceso por cadena bruta {len(raw)}, por casa {len(house)}"
                     + ("" if house else " -- OK"))
        names = dict(holdings)
        for h, isins in sorted(house.items()):
            lines.append(f"    {h}: {len(isins)} fondos > {cap}: " + ", ".join(f"{i} ({names[i]})" for i in isins))
        unmapped = mg.drift(set(names.values()) | {mc for _, mc in universe})
        here = sorted(set(names.values()) & set(unmapped))
        if here:
            lines.append("    cadenas sin mapear en la cartera (drift): " + " | ".join(here))
    houses = _count(universe, lambda isin, mc: mg.group_key(mc, isin))
    multi = {h: sorted({mc for i, mc in universe if mg.group_key(mc, i) == h}) for h in houses if h in mg.GROUPS}
    multi = {h: v for h, v in multi.items() if len(v) > 1}
    hosted = sum(1 for i, mc in universe if mg.group_key(mc, i).startswith(mg.HOSTED + " ") or mg.is_hosting(mc))
    lines.append(f"Universo: {len(universe)} fondos, {len({mc for _, mc in universe})} cadenas, {len(houses)} claves de casa; "
                 f"{len(multi)} casas con mas de una cadena legal; {hosted} fondos en ManCo de alojamiento (nunca agrupan)")
    for h, v in sorted(multi.items(), key=lambda kv: -len(houses[kv[0]])):
        lines.append(f"    {h} ({len(houses[h])} fondos): " + " | ".join(v))
    drift = mg.drift(mc for _, mc in universe)
    lines.append(f"Drift (cadenas sin mapear que comparten primera palabra con otra): {len(drift)}" + (": " + " | ".join(drift) if drift else ""))
    return lines


def _count(pairs, keyf) -> dict:
    out: dict = {}
    for isin, mc in pairs:
        out.setdefault(keyf(isin, mc), []).append(isin)
    return out


def groups(conn) -> int:
    from proyecto3.src.portfolio_builder import MAX_FUNDS_PER_MGR
    scen = conn.execute("SELECT scenario_id, status FROM portfolio_scenarios WHERE status IN ('PRODUCTION', 'DRAFT') "
                        "ORDER BY (status = 'PRODUCTION') DESC, built_at DESC").fetchall()
    scenarios = []
    for sid, status in scen:
        rows = conn.execute("SELECT w.isin, m.management_company FROM portfolio_weights w LEFT JOIN fund_master m ON m.isin = w.isin "
                            "WHERE w.scenario_id = %s ORDER BY w.isin", (sid,)).fetchall()
        scenarios.append((sid, status, [(r[0], r[1]) for r in rows]))
    universe = [(r[0], r[1]) for r in conn.execute("SELECT isin, management_company FROM fund_master WHERE in_current_universe = 1").fetchall()]
    for line in _groups_report(scenarios, universe, MAX_FUNDS_PER_MGR):
        print(line)
    return RC_OK


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--verify", action="store_true", help="estado del sello de todos los informes")
    mode.add_argument("--quarantine", metavar="FILE", help="aparta un informe ALTERED / UNSEALED y su evidencia")
    mode.add_argument("--groups", action="store_true", help="tope por gestora por casa (shared/manager_groups.py) frente a la cadena bruta, y drift")
    ap.add_argument("--force", action="store_true", help="con --quarantine: aparta tambien un informe MATCH")
    ap.add_argument("--base", default=None, help="carpeta de informes (por defecto REPORT_DIRS['p3'] de shared.config)")
    try:
        args = ap.parse_args(argv)
    except SystemExit as exc:
        return RC_USAGE if exc.code else RC_OK
    if args.verify:
        from shared.config import REPORT_DIRS
        return verify_all(Path(args.base) if args.base else Path(REPORT_DIRS["p3"]))
    if args.groups:
        from shared.db import get_connection
        conn = get_connection()
        try:
            return groups(conn)
        finally:
            conn.close()
    return quarantine(Path(args.quarantine), force=args.force)


if __name__ == "__main__":
    sys.exit(main())
