# -*- coding: utf-8 -*-
"""
p1_factsheet_sync.py -- DB's monthly factsheet (catalogue codSus FMDB): download, parse, store the share-class access terms (FND-0475 S1).

    python proyecto1/harvest/p1_factsheet_sync.py                    # DRY RUN (default): the refresh plan, no download, no write
    python proyecto1/harvest/p1_factsheet_sync.py --sync             # download the due documents, parse, canary, upsert
    python proyecto1/harvest/p1_factsheet_sync.py --sync --limit 20  # smoke: at most 20 downloads
    python proyecto1/harvest/p1_factsheet_sync.py --sync --retire-orphans   # ... then archive the copies of ISINs no longer targeted
    python proyecto1/harvest/p1_factsheet_sync.py --reparse-local    # no HTTP: re-parse every disk copy (after a parser or cap change)

Target: every ACTIVE ISIN (fund_master.in_current_universe = 1) with an FMDB row in the latest harvest; one document per ISIN, the EN copy, else ES, else
the first href (hrefs verbatim, never built). Storage: C:\\data\\fondos\\ficha_db\\{ISIN}.pdf (latest copy only), retired copies in
ficha_db_retired\\YYYYMMDD\\ (never deleted). Terms: silver.fund_distributor_terms (scripts/mig/fondos/migrate_fund_distributor_terms.py creates it).

Refresh (decided from the STORED row, never from the file date, except that a disk copy newer than its row is re-parsed with no HTTP):
  no row and no copy -> download; a copy newer than the row (or no row) -> re-parse; the catalogue href changed -> download;
  row older than FACTSHEET_REFRESH_DAYS -> download. One cadence for every document: nothing here reads P2 or P3 (owner 2026-12-01: the one-way
  P1 -> P2 -> P3 flow is worth more than the ~3 min a month a tiered refresh would save).

Canary (shared/class_access.canary_check): the 12 hand-checked documents are parsed on every run (from disk when not due); one mismatch warns, two, or a
coverage below 98% on >= 50 documents, WITHHOLD the whole upsert (RC 3). A withheld run's copies stay on disk and are re-parsed by the next run.
A document whose text could not be read (empty_text) never replaces a stored row of the same ISIN.
Never touches the universe, KIID_Status or the KIID files. Run by P1_harvestFunds.bat after the shrink gate; its RC is a warning there.
Switch: shared.config.FACTSHEET_SYNC_ENABLED gates --sync and --retire-orphans (the automatic steps); --dry-run and --reparse-local always run.
Exit codes: 0 ok (warnings included), 1 error, 2 usage / table absent, 3 upsert withheld by the canary, 4 retire refused (too many orphans).
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import threading
import time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

_HARVEST_DIR = Path(__file__).resolve().parent
_ROOT = _HARVEST_DIR.parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from shared import class_access as ca                    # noqa: E402
from proyecto1.harvest.fmdb_parser import MALFORMED, parse_factsheet   # noqa: E402

log = logging.getLogger("p1_factsheet_sync")

DISTRIBUTOR = ca.DISTRIBUTOR_DB
DL_WORKERS, DL_PAUSE_S = 3, 0.2           # Phase A: 2,943 documents in 347 s, no 429
PARSE_WORKERS, PARSE_POOL_MIN = 6, 40     # a process pool below 40 documents costs more than it saves
MAX_ORPHAN_SHARE, ORPHAN_GUARD_MIN = 0.10, 100
SEEN_TOLERANCE = timedelta(seconds=2)     # file mtime vs a stored timestamptz
RC_OK, RC_ERROR, RC_USAGE, RC_WITHHELD, RC_REFUSED = 0, 1, 2, 3, 4
LOG_DIR = _ROOT / "proyecto1" / "log"
COLUMNS = ("isin", "distributor", "as_of", "as_of_source", "min_initial", "min_ccy", "min_source", "hdr_min", "row_min", "entry_applied_pct",
           "class_code", "name_stem", "parse_status", "doc_lang", "doc_href", "last_seen_at")


def _dirs():
    """(active dir, retired base): next to the KIID folders (p1_kiid_sync.KIID_DIR), so the data root is named once."""
    from proyecto1.harvest import p1_kiid_sync as kiid
    return kiid.KIID_DIR.parent / "ficha_db", kiid.KIID_DIR.parent / "ficha_db_retired"


# --------------------------------------------------------------------------- pure

def pick_documents(rows) -> dict:
    """[(isin, idioma, href)] -> {isin: (lang, href)}: EN first, then ES, then any other, ties by href. Pure."""
    rank = {"EN": 0, "ES": 1}
    best = {}
    for isin, idioma, href in rows:
        if not isin or not href:
            continue
        key = (rank.get((idioma or "").upper(), 2), href)
        if isin not in best or key < best[isin][0]:
            best[isin] = (key, ((idioma or "").upper() if (idioma or "").upper() in rank else None, href))
    return {isin: v[1] for isin, v in best.items()}


def plan_refresh(targets: dict, stored: dict, disk: dict, now: datetime, *, canary=frozenset(ca.CANARY), days: int = 30) -> dict:
    """The refresh decision per target ISIN. `targets` {isin: (lang, href)}, `stored` {isin: latest row}, `disk` {isin: aware mtime}.
    Returns {download, reparse, check, skip}: sorted ISIN lists. `check` = a canary document that is not due: parsed from disk, never written. Pure."""
    out = {"download": [], "reparse": [], "check": [], "skip": []}
    for isin in sorted(targets):
        row, mtime, href = stored.get(isin), disk.get(isin), targets[isin][1]
        if mtime is not None and (row is None or mtime > row["last_seen_at"] + SEEN_TOLERANCE):
            out["reparse"].append(isin)
        elif row is None or row.get("doc_href") != href:
            out["download"].append(isin)
        elif now - row["last_seen_at"] >= timedelta(days=days):
            out["download"].append(isin)
        elif isin in canary and mtime is not None:
            out["check"].append(isin)
        else:
            out["skip"].append(isin)
    return out


def _num(v):
    return None if v is None or v == MALFORMED else float(v)


def terms_row(parsed: dict, lang, href, seen_at: datetime) -> dict:
    """One silver.fund_distributor_terms row from a parse_factsheet result. as_of = the printed date, else the download date. Pure."""
    printed = parsed.get("as_of")
    return {"isin": parsed["isin"], "distributor": DISTRIBUTOR, "as_of": printed or seen_at.date().isoformat(),
            "as_of_source": "printed" if printed else "download", "min_initial": _num(parsed.get("min_initial")),
            "min_ccy": parsed.get("min_ccy"), "min_source": parsed.get("min_source"), "hdr_min": _num(parsed.get("hdr_min")),
            "row_min": _num(parsed.get("row_min")), "entry_applied_pct": _num(parsed.get("entry_applied_pct")),
            "class_code": parsed.get("class_code"), "name_stem": parsed.get("name_stem"), "parse_status": parsed["parse_status"],
            "doc_lang": lang if lang in ("EN", "ES") else None, "doc_href": href, "last_seen_at": seen_at}


def rows_to_write(rows: list, stored: dict) -> tuple:
    """(write, kept): an unreadable document (empty_text) never replaces a stored row of the same ISIN (P#1: a failed read erases nothing). Pure."""
    write, kept = [], []
    for r in rows:
        (kept if r["parse_status"] == "empty_text" and r["isin"] in stored else write).append(r)
    return write, kept


KID_COLUMNS = ("investor_restriction", "kid_min_initial", "kid_min_ccy")


def merge_kid_terms(old: dict, new: dict) -> dict:
    """The stored KID access terms after one evaluation (P#1 with the P#10 sentinel): an informative value is never erased by 'Not_Stated',
    'Not_Stated' fills only a NULL, and no text (None) changes nothing. The minimum and its unit move as a pair. Pure."""
    from proyecto1.core.kid_access_terms import NOT_STATED
    out = dict(old)
    r = new.get("investor_restriction")
    if r is not None and (r != NOT_STATED or old.get("investor_restriction") is None):
        out["investor_restriction"] = r
    c = new.get("kid_min_ccy")
    if c is not None and c != NOT_STATED:
        out["kid_min_ccy"], out["kid_min_initial"] = c, new.get("kid_min_initial")
    elif c == NOT_STATED and old.get("kid_min_ccy") is None:
        out["kid_min_ccy"], out["kid_min_initial"] = NOT_STATED, None
    return out


def orphans(disk_isins, targets) -> list:
    """Disk copies whose ISIN is no longer targeted (left the catalogue or the active universe). Pure."""
    return sorted(set(disk_isins) - set(targets))


# --------------------------------------------------------------------------- I/O

def load_targets(conn) -> dict:
    rows = conn.execute(
        "SELECT c.isin, c.idioma, c.href FROM bronze.db_document_catalogue c"
        " JOIN silver.fund_master m ON m.isin = c.isin AND m.in_current_universe = 1"
        " WHERE c.cod_sus = 'FMDB' AND c.href IS NOT NULL AND c.href <> ''"
        " AND c.harvest_ts = (SELECT MAX(harvest_ts) FROM bronze.db_document_catalogue)").fetchall()
    return pick_documents([tuple(r) for r in rows])


def kid_columns_present(conn) -> bool:
    return conn.execute(
        "SELECT count(*) FROM pg_attribute WHERE attrelid = 'silver.fund_master'::regclass AND NOT attisdropped AND attname = ANY(%s)",
        (list(KID_COLUMNS),)).fetchone()[0] == len(KID_COLUMNS)


def sync_kid_terms(conn) -> dict:
    """S3: evaluate the stored KID text of every active ISIN (WRONG_DOC excluded: its text is another fund's) and write the three fund_master
    columns where merge_kid_terms changes them. Its own transaction; independent of the factsheet canary. Skipped (logged) until the owner
    applies scripts/mig/fondos/migrate_fund_master_kid_access_terms.py."""
    from proyecto1.core.kid_access_terms import kid_access_terms
    if not kid_columns_present(conn):
        conn.rollback()
        log.warning("[NORM-014] KID access columns absent: the owner applies scripts/mig/fondos/migrate_fund_master_kid_access_terms.py --apply; skipped")
        return {"kid_terms": "skipped_no_columns"}
    rows = conn.execute(
        "SELECT fm.isin, km.raw_kiid_text, fm.investor_restriction, fm.kid_min_initial, fm.kid_min_ccy"
        " FROM silver.fund_master fm JOIN bronze.fund_kiid_metadata km ON km.isin = fm.isin AND km.kiid_class = 1"
        " WHERE fm.in_current_universe = 1 AND COALESCE(km.kiid_status, '') <> 'WRONG_DOC'").fetchall()
    changes = []
    for isin, text, *old_vals in rows:
        old = dict(zip(KID_COLUMNS, old_vals))
        merged = merge_kid_terms(old, kid_access_terms(text))
        if merged != old:
            changes.append({"isin": isin, **merged})
    if changes:
        with conn.cursor() as cur:
            cur.executemany("UPDATE silver.fund_master SET investor_restriction = %(investor_restriction)s, kid_min_initial = %(kid_min_initial)s,"
                            " kid_min_ccy = %(kid_min_ccy)s WHERE isin = %(isin)s", changes)
    conn.commit()
    log.info("KID access terms: evaluated=%d changed=%d", len(rows), len(changes))
    return {"kid_evaluated": len(rows), "kid_changed": len(changes)}


def disk_index(folder: Path) -> dict:
    if not folder.exists():
        return {}
    return {p.stem: datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.utc) for p in folder.glob("*.pdf")}


def _cfg():
    from shared import config
    return config


_tls = threading.local()


def _download_one(job):
    """(isin, href, folder) -> (isin, ok, reason). Reuses p1_kiid_sync's retry policy (4xx incl. 429 never retried) and PDF validation."""
    import requests
    from proyecto1.harvest import p1_kiid_sync as kiid
    isin, href, folder = job
    if not hasattr(_tls, "session"):
        _tls.session = requests.Session()
    try:
        ok, content, reason = kiid._download_with_retry(_tls.session, href)
        if ok:
            ok, reason = kiid._validate_pdf(content)
        if not ok:
            return isin, False, reason
        tmp = folder / f"{isin}.pdf.tmp"
        try:
            tmp.write_bytes(content)
            os.replace(tmp, folder / f"{isin}.pdf")
        except OSError as exc:
            tmp.unlink(missing_ok=True)
            return isin, False, f"write failed: {exc}"
        return isin, True, ""
    finally:
        time.sleep(DL_PAUSE_S)


def download(jobs: list, folder: Path) -> tuple:
    """Download [(isin, href)] with DL_WORKERS threads. Returns (ok isins, [{isin, reason}])."""
    folder.mkdir(parents=True, exist_ok=True)
    done, failed = [], []
    with ThreadPoolExecutor(max_workers=DL_WORKERS) as ex:
        for isin, ok, reason in ex.map(_download_one, [(i, h, folder) for i, h in jobs]):
            if ok:
                done.append(isin)
            else:
                log.warning("[NORM-010] factsheet download failed: isin=%s reason=%s", isin, reason)
                failed.append({"isin": isin, "reason": reason})
    return done, failed


def extract_text(path: Path, isin: str) -> str:
    """The text fmdb_parser reads: PyMuPDF's plain text of every page chooses the pages (factsheet_text.pages_to_read), and pdfplumber's layout
    text is read only on those (about 2.1 s per document instead of 4.3 s; 0 field differences on the 2,942 copies, 2026-12-02)."""
    import fitz                                    # PyMuPDF, already used by proyecto1/core (dla_extractor, dla2_ocr_fallback)
    import pdfplumber
    from proyecto1.harvest.factsheet_text import layout_text, pages_to_read
    with fitz.open(str(path)) as doc:
        fast = [page.get_text() for page in doc]
    pages = pages_to_read(fast, isin)
    with pdfplumber.open(str(path)) as pdf:
        return layout_text({i: pdf.pages[i].extract_text() for i in pages})


def _parse_one(job) -> dict:
    """(isin, path, lang, cap) -> parse_factsheet result; an unreadable PDF is empty_text with the reason (never raises)."""
    isin, path, lang, cap = job
    try:
        text = extract_text(Path(path), isin)
    except Exception as exc:
        return {"isin": isin, "parse_status": "empty_text", "reasons": [f"extract_error {type(exc).__name__}"], "min_source": None}
    return parse_factsheet(text, isin, lang or "EN", cap=cap)


def parse_all(jobs: list) -> dict:
    """[(isin, path, lang, cap)] -> {isin: parsed}; a process pool for large runs (Phase A: 6 processes)."""
    if len(jobs) < PARSE_POOL_MIN:
        return {j[0]: _parse_one(j) for j in jobs}
    with ProcessPoolExecutor(max_workers=PARSE_WORKERS) as ex:
        return {r["isin"]: r for r in ex.map(_parse_one, jobs, chunksize=8)}


def upsert(conn, rows: list) -> int:
    if not rows:
        return 0
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO silver.fund_distributor_terms (isin, distributor, as_of, as_of_source, min_initial, min_ccy, min_source, hdr_min, row_min,"
            " entry_applied_pct, class_code, name_stem, parse_status, doc_lang, doc_href, last_seen_at)"
            " VALUES (%(isin)s, %(distributor)s, %(as_of)s, %(as_of_source)s, %(min_initial)s, %(min_ccy)s, %(min_source)s, %(hdr_min)s, %(row_min)s,"
            " %(entry_applied_pct)s, %(class_code)s, %(name_stem)s, %(parse_status)s, %(doc_lang)s, %(doc_href)s, %(last_seen_at)s)"
            " ON CONFLICT (isin, distributor, as_of) DO UPDATE SET as_of_source = EXCLUDED.as_of_source, min_initial = EXCLUDED.min_initial,"
            " min_ccy = EXCLUDED.min_ccy, min_source = EXCLUDED.min_source, hdr_min = EXCLUDED.hdr_min, row_min = EXCLUDED.row_min,"
            " entry_applied_pct = EXCLUDED.entry_applied_pct, class_code = EXCLUDED.class_code, name_stem = EXCLUDED.name_stem,"
            " parse_status = EXCLUDED.parse_status, doc_lang = EXCLUDED.doc_lang, doc_href = EXCLUDED.doc_href, last_seen_at = EXCLUDED.last_seen_at",
            rows)
    return len(rows)


def retire(isins: list, folder: Path, retired_base: Path, today: str) -> list:
    """Move the copies to retired_base/today/ (never deleted, never overwritten)."""
    dest_dir = retired_base / today
    dest_dir.mkdir(parents=True, exist_ok=True)
    moved = []
    for isin in isins:
        src, dest = folder / f"{isin}.pdf", dest_dir / f"{isin}.pdf"
        if dest.exists():
            dest = dest_dir / f"{isin}_{datetime.now():%H%M%S%f}.pdf"
        os.replace(src, dest)
        moved.append(isin)
    return moved


# --------------------------------------------------------------------------- run

def run(args, conn) -> int:
    cfg = _cfg()
    folder, retired_base = _dirs()
    now = datetime.now(timezone.utc)
    present = ca.terms_table_present(conn)
    if not present and (args.sync or args.reparse_local):
        log.error("[ERROR-004] %s is absent: the owner applies scripts/mig/fondos/migrate_fund_distributor_terms.py --apply first", ca.TABLE)
        return RC_USAGE
    targets = load_targets(conn)
    stored = ca.load_latest_terms(conn) if present else {}
    disk = disk_index(folder)
    conn.rollback()                                            # the reads end here; the write is one transaction after the canary
    report = {"started": now.isoformat(), "targets": len(targets), "stored": len(stored), "on_disk": len(disk)}

    if args.reparse_local:
        plan = {"download": [], "reparse": sorted(i for i in targets if i in disk), "check": [], "skip": sorted(i for i in targets if i not in disk)}
    else:
        plan = plan_refresh(targets, stored, disk, now, days=cfg.FACTSHEET_REFRESH_DAYS)
    lost = orphans(disk, targets)
    report["plan"] = {k: len(v) for k, v in plan.items()}
    report["orphans"] = len(lost)
    log.info("factsheets: targets=%d stored=%d on_disk=%d | download=%d reparse=%d check=%d skip=%d orphans=%d",
             len(targets), len(stored), len(disk), *(len(plan[k]) for k in ("download", "reparse", "check", "skip")), len(lost))

    if not (args.sync or args.reparse_local or args.retire_orphans):
        log.info("DRY RUN: nothing downloaded, parsed or written. --sync applies the plan.")
        return RC_OK
    if (args.sync or args.retire_orphans) and not cfg.FACTSHEET_SYNC_ENABLED:
        log.info("FACTSHEET_SYNC_ENABLED is False: nothing done (the stored terms stay).")
        return RC_OK

    rc = RC_OK
    if args.sync or args.reparse_local:
        rc = _sync(args, conn, cfg, folder, targets, stored, plan, report)
    if args.retire_orphans:
        if len(disk) >= ORPHAN_GUARD_MIN and len(lost) > MAX_ORPHAN_SHARE * len(disk):
            log.error("[ERROR-005] retire REFUSED: %d of %d copies would be archived (> %.0f%%): a truncated harvest?", len(lost), len(disk), 100 * MAX_ORPHAN_SHARE)
            report["retired"], rc = 0, rc or RC_REFUSED
        else:
            report["retired"] = len(retire(lost, folder, retired_base, now.astimezone().strftime("%Y%m%d")))
            log.info("archived %d orphan copies to %s", report["retired"], retired_base)
    _write_report(report)
    return rc


def _sync(args, conn, cfg, folder, targets, stored, plan, report) -> int:
    report.update(sync_kid_terms(conn))
    todo =plan["download"][: args.limit] if args.limit is not None else plan["download"]
    done, failed = download([(i, targets[i][1]) for i in todo], folder) if todo else ([], [])
    report["downloaded"], report["download_failed"] = len(done), failed
    to_parse = sorted(set(done) | set(plan["reparse"]) | set(plan["check"]))
    disk = disk_index(folder)
    parsed = parse_all([(i, str(folder / f"{i}.pdf"), targets[i][0], cfg.CLASS_ACCESS_MIN_CAP) for i in to_parse if i in disk])
    verdict = ca.canary_check(parsed, len(parsed))
    report["canary"] = verdict
    for isin, why in verdict["mismatches"].items():
        log.warning("[NORM-013] canary mismatch %s: %s", isin, why)
    if verdict["not_checked"]:
        log.warning("[NORM-013] canary documents not checked (no copy or not targeted): %s", ", ".join(verdict["not_checked"]))
    log.info("canary: verdict=%s coverage=%.4f (%d of %d, gated=%s) mismatches=%d", verdict["verdict"], verdict["coverage"], verdict["n_ok"],
             verdict["n_attempted"], verdict["coverage_gated"], len(verdict["mismatches"]))
    if verdict["verdict"] == "withhold":
        log.error("[ERROR-006] upsert WITHHELD by the canary: nothing written; the copies stay on disk and the next run re-parses them")
        report["written"] = 0
        return RC_WITHHELD
    write_set = set(done) | set(plan["reparse"])
    rows = [terms_row(parsed[i], targets[i][0], targets[i][1], disk[i]) for i in sorted(write_set) if i in parsed]
    write, kept = rows_to_write(rows, stored)
    report["written"], report["kept_unreadable"] = upsert(conn, write), [r["isin"] for r in kept]
    conn.commit()
    log.info("written=%d kept_unreadable=%d download_failed=%d", report["written"], len(kept), len(failed))
    return RC_OK


def _write_report(report: dict) -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    path = LOG_DIR / f"factsheet_sync_report_{datetime.now():%Y%m%d_%H%M%S}.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    log.info("report -> %s", path)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="the refresh plan only (default)")
    ap.add_argument("--sync", action="store_true", help="download the due documents, parse, canary, upsert")
    ap.add_argument("--limit", type=int, default=None, help="at most N downloads (with --sync)")
    ap.add_argument("--retire-orphans", action="store_true", help="archive the copies of ISINs no longer targeted")
    ap.add_argument("--reparse-local", action="store_true", help="re-parse every disk copy, no HTTP")
    args = ap.parse_args(argv)
    if args.dry_run and (args.sync or args.retire_orphans or args.reparse_local) or (args.reparse_local and args.sync):
        ap.error("--dry-run excludes the other modes; --reparse-local excludes --sync")
    if args.limit is not None and (args.limit < 0 or not args.sync):
        ap.error("--limit N needs --sync and N >= 0")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s", datefmt="%H:%M:%S")
    from shared.env_guard import require_db_driver
    require_db_driver()
    from shared.db import get_connection
    conn = get_connection()
    try:
        return run(args, conn)
    except Exception:
        log.exception("[ERROR-007] factsheet sync failed")
        conn.rollback()
        return RC_ERROR
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
