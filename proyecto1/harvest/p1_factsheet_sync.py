# -*- coding: utf-8 -*-
"""
p1_factsheet_sync.py -- DB's monthly factsheet (catalogue codSus FMDB): download, store the text, parse, store the share-class access terms (FND-0475).

    python proyecto1/harvest/p1_factsheet_sync.py                    # DRY RUN (default): the refresh plan, no download, no write
    python proyecto1/harvest/p1_factsheet_sync.py --sync             # download the due documents, store their text, parse, canary, upsert
    python proyecto1/harvest/p1_factsheet_sync.py --sync --limit 20  # smoke: at most 20 downloads
    python proyecto1/harvest/p1_factsheet_sync.py --sync --retire-orphans   # ... then archive the copies of ISINs no longer targeted
    python proyecto1/harvest/p1_factsheet_sync.py --reparse-local    # no HTTP: re-extract every disk copy and store its text (an extractor change)
    python proyecto1/harvest/p1_factsheet_sync.py --reparse-stored   # no HTTP, no PDF read: re-parse the stored texts (a parser or cap change)

Target: every ACTIVE ISIN (fund_master.in_current_universe = 1) with an FMDB row in the latest harvest; one document per ISIN, the EN copy, else ES, else
the first href (hrefs verbatim, never built). Storage: C:\\data\\fondos\\ficha_db\\{ISIN}.pdf (latest copy only), retired copies in
ficha_db_retired\\YYYYMMDD\\ (never deleted). Terms: silver.fund_distributor_terms (scripts/mig/fondos/migrate_fund_distributor_terms.py creates it).

Document store (S1b; scripts/mig/fondos/migrate_factsheet_document_store.py creates it): bronze.fund_factsheet_text holds the text of every PDF
version (keyed by its SHA-256) and control.factsheet_sources the state of each document (OK, FORCE_REFRESH, EMPTY_TEXT, NOT_FOUND, RETIRED).
The refresh is decided from that state (factsheet_text.plan_from_state), never from a file date:
  no state row, FORCE_REFRESH, a returning RETIRED ISIN or a changed catalogue href -> download (counted by the download guard);
  FACTSHEET_REFRESH_DAYS since the last download, or NOT_FOUND -> download (never capped);
  stored text newer than the terms row (a withheld run) -> re-parse from the database; a canary document -> parsed, never written.
A download whose SHA equals the latest stored text only moves the state's dates; a new SHA is extracted and stored. The text and the state are
written in their own transaction before the canary; the terms upsert stays behind it. The first run after the migration (state empty) first
backfills the store from the disk copies (the --reparse-local path, no HTTP). One cadence for every document: nothing here reads P2 or P3
(owner 2026-12-01). While the store is absent the sync keeps the earlier rule (stored terms row + file date) and logs NORM-015.

Canary (shared/class_access.canary_check): the 12 hand-checked documents are parsed on every run (from the stored text when not due); one mismatch
warns, two, or a coverage below 98% on >= 50 documents, WITHHOLD the whole terms upsert (RC 3); the next run re-parses from the stored text.
The 12 stored terms rows are compared with the canary on every run, even when nothing is written. A change of extractor_version re-extracts the
canary copies whose disk SHA is the stored one and compares the texts (a difference warns).
A document whose text could not be read (empty_text) never replaces a stored row of the same ISIN.
Factsheet fields (FND-0476; scripts/mig/fondos/migrate_factsheet_fields.py creates the tables): every terms row written also writes the other
fields of its document (harvest/fmdb_fields.py: profile, breakdowns, top 10) in the same transaction, behind the same canary. An empty parse writes
nothing; the profile is upserted by COALESCE; a breakdown section or the top 10 is replaced only by a parse that read it. Tables absent -> NORM-020.
The KIID values of fund_master are judged per fund by the M1 cross-checks of the P1 pass (proyecto1/core/source_m1.py, FND-0484); NORM-021, the
aggregate count this sync printed, is retired (owner, 2026-12-07, FND-0484 log 3628); the remaining pairs on demand: scripts/audit/p1/factsheet_fields_audit.py.
Never touches the universe, KIID_Status or the KIID files. Run by P1_harvestFunds.bat after the shrink gate; its RC is a warning there.
Switch: shared.config.FACTSHEET_SYNC_ENABLED gates --sync and --retire-orphans (the automatic steps); the dry run and the re-parse modes always run.
Exit codes: 0 ok (warnings included), 1 error, 2 usage / table absent, 3 upsert withheld by the canary, 4 refused (too many orphans to retire, or
too many downloads not due by age without --allow-mass-download).
"""
from __future__ import annotations

import argparse
import functools
import json
import logging
import os
import sys
import threading
import time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

_HARVEST_DIR = Path(__file__).resolve().parent
_ROOT = _HARVEST_DIR.parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from shared import class_access as ca                    # noqa: E402
from proyecto1.harvest import factsheet_text as ft       # noqa: E402
from proyecto1.harvest import fmdb_fields                 # noqa: E402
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
TEXT_TABLE, STATE_TABLE = "bronze.fund_factsheet_text", "control.factsheet_sources"
STORE_MIGRATION = "scripts/mig/fondos/migrate_factsheet_document_store.py"
FIELDS_TABLES = ("silver.fund_factsheet_profile", "silver.fund_factsheet_breakdown", "silver.fund_factsheet_holding")
FIELDS_MIGRATION = "scripts/mig/fondos/migrate_factsheet_fields.py"
PROFILE_COLUMNS = ("isin", "distributor", "as_of", "pdf_sha256", "parser_version") + fmdb_fields.PROFILE_KEYS + fmdb_fields.STAT_KEYS
PROFILE_UPSERT = (   # a literal, so the SQL sweep EXPLAINs it; proyecto1/tests/test_factsheet_sync.py keeps it equal to PROFILE_COLUMNS
    "INSERT INTO silver.fund_factsheet_profile (isin, distributor, as_of, pdf_sha256, parser_version, share_type, inception_date, "
    "currency, horizon_years, risk_level, db_risk_profile, complexity, mgmt_fee_pct, ogc_pct, ogc_date, perf_fee_pct, aum_date, "
    "aum_fund_mill, aum_fund_ccy, aum_class_mill, aum_class_ccy, volatility, volatility_bench, sharpe, sharpe_bench, max_dd, "
    "max_dd_bench, correlation, beta, alpha, te, info_ratio, last_seen_at) VALUES (%(isin)s, %(distributor)s, %(as_of)s, "
    "%(pdf_sha256)s, %(parser_version)s, %(share_type)s, %(inception_date)s, %(currency)s, %(horizon_years)s, %(risk_level)s, "
    "%(db_risk_profile)s, %(complexity)s, %(mgmt_fee_pct)s, %(ogc_pct)s, %(ogc_date)s, %(perf_fee_pct)s, %(aum_date)s, "
    "%(aum_fund_mill)s, %(aum_fund_ccy)s, %(aum_class_mill)s, %(aum_class_ccy)s, %(volatility)s, %(volatility_bench)s, %(sharpe)s, "
    "%(sharpe_bench)s, %(max_dd)s, %(max_dd_bench)s, %(correlation)s, %(beta)s, %(alpha)s, %(te)s, %(info_ratio)s, now())"
    " ON CONFLICT (isin, distributor, as_of) DO UPDATE SET pdf_sha256 = EXCLUDED.pdf_sha256, parser_version = EXCLUDED.parser_version, "
    "share_type = COALESCE(EXCLUDED.share_type, fund_factsheet_profile.share_type), "
    "inception_date = COALESCE(EXCLUDED.inception_date, fund_factsheet_profile.inception_date), "
    "currency = COALESCE(EXCLUDED.currency, fund_factsheet_profile.currency), "
    "horizon_years = COALESCE(EXCLUDED.horizon_years, fund_factsheet_profile.horizon_years), "
    "risk_level = COALESCE(EXCLUDED.risk_level, fund_factsheet_profile.risk_level), "
    "db_risk_profile = COALESCE(EXCLUDED.db_risk_profile, fund_factsheet_profile.db_risk_profile), "
    "complexity = COALESCE(EXCLUDED.complexity, fund_factsheet_profile.complexity), "
    "mgmt_fee_pct = COALESCE(EXCLUDED.mgmt_fee_pct, fund_factsheet_profile.mgmt_fee_pct), "
    "ogc_pct = COALESCE(EXCLUDED.ogc_pct, fund_factsheet_profile.ogc_pct), "
    "ogc_date = COALESCE(EXCLUDED.ogc_date, fund_factsheet_profile.ogc_date), "
    "perf_fee_pct = COALESCE(EXCLUDED.perf_fee_pct, fund_factsheet_profile.perf_fee_pct), "
    "aum_date = COALESCE(EXCLUDED.aum_date, fund_factsheet_profile.aum_date), "
    "aum_fund_mill = COALESCE(EXCLUDED.aum_fund_mill, fund_factsheet_profile.aum_fund_mill), "
    "aum_fund_ccy = COALESCE(EXCLUDED.aum_fund_ccy, fund_factsheet_profile.aum_fund_ccy), "
    "aum_class_mill = COALESCE(EXCLUDED.aum_class_mill, fund_factsheet_profile.aum_class_mill), "
    "aum_class_ccy = COALESCE(EXCLUDED.aum_class_ccy, fund_factsheet_profile.aum_class_ccy), "
    "volatility = COALESCE(EXCLUDED.volatility, fund_factsheet_profile.volatility), "
    "volatility_bench = COALESCE(EXCLUDED.volatility_bench, fund_factsheet_profile.volatility_bench), "
    "sharpe = COALESCE(EXCLUDED.sharpe, fund_factsheet_profile.sharpe), "
    "sharpe_bench = COALESCE(EXCLUDED.sharpe_bench, fund_factsheet_profile.sharpe_bench), "
    "max_dd = COALESCE(EXCLUDED.max_dd, fund_factsheet_profile.max_dd), "
    "max_dd_bench = COALESCE(EXCLUDED.max_dd_bench, fund_factsheet_profile.max_dd_bench), "
    "correlation = COALESCE(EXCLUDED.correlation, fund_factsheet_profile.correlation), "
    "beta = COALESCE(EXCLUDED.beta, fund_factsheet_profile.beta), alpha = COALESCE(EXCLUDED.alpha, fund_factsheet_profile.alpha), "
    "te = COALESCE(EXCLUDED.te, fund_factsheet_profile.te), "
    "info_ratio = COALESCE(EXCLUDED.info_ratio, fund_factsheet_profile.info_ratio), last_seen_at = now()")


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
    """The refresh decision while the document store is ABSENT (graceful degradation; factsheet_text.plan_from_state replaces it once the
    store exists). `targets` {isin: (lang, href)}, `stored` {isin: latest row}, `disk` {isin: aware mtime}.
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


KID_COLUMNS = ca.KID_COLUMNS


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


def fields_rows(terms: list, docs: dict) -> dict:
    """The factsheet-field rows of the terms rows written: `terms` [terms_row], `docs` {isin: {fast, layout, sha}}.
    Returns {profiles, breakdowns, holdings, empty}: an empty parse (or no text) gives no row (P#1); each row carries the terms row's key. Pure."""
    out = {"profiles": [], "breakdowns": [], "holdings": [], "empty": []}
    for t in terms:
        d = docs.get(t["isin"])
        f = fmdb_fields.parse_fields(d.get("fast"), d.get("layout")) if d else None
        if f is None or fmdb_fields.is_empty(f):
            out["empty"].append(t["isin"])
            continue
        key = {"isin": t["isin"], "distributor": t["distributor"], "as_of": t["as_of"]}
        out["profiles"].append({**key, "pdf_sha256": d.get("sha"), "parser_version": fmdb_fields.PARSER_VERSION, **f["profile"]})
        out["breakdowns"] += [{**key, **b} for b in f["breakdowns"]]
        out["holdings"] += [{**key, **h} for h in f["holdings"]]
    return out


def field_docs(extracted: dict = None, stored: dict = None) -> dict:
    """{isin: {fast, layout, sha}} for fields_rows, from _extract_one results and / or load_texts(fast=True) rows; an extracted text wins. Pure."""
    out = {i: {"fast": d.get("fast"), "layout": d.get("layout"), "sha": d.get("pdf_sha256")} for i, d in (stored or {}).items()}
    out.update({i: {"fast": r["doc"]["fast"], "layout": r["doc"]["layout"], "sha": r["sha"]} for i, r in (extracted or {}).items()})
    return out


def orphans(disk_isins, targets) -> list:
    """Disk copies whose ISIN is no longer targeted (left the catalogue or the active universe). Pure."""
    return sorted(set(disk_isins) - set(targets))


def parse_stored(doc: dict, isin: str, lang, cap) -> dict:
    """Parse one stored text (factsheet_text.stored_form): the same call at download and from the database. Pure."""
    return parse_factsheet(ft.layout_text(doc["layout"]), isin, lang or "EN", cap=cap)


# --------------------------------------------------------------------------- I/O

def load_targets(conn) -> dict:
    rows = conn.execute(
        "SELECT c.isin, c.idioma, c.href FROM bronze.db_document_catalogue c"
        " JOIN silver.fund_master m ON m.isin = c.isin AND m.in_current_universe = 1"
        " WHERE c.cod_sus = 'FMDB' AND c.href IS NOT NULL AND c.href <> ''"
        " AND c.harvest_ts = (SELECT MAX(harvest_ts) FROM bronze.db_document_catalogue)").fetchall()
    return pick_documents([tuple(r) for r in rows])


kid_columns_present = ca.kid_columns_present          # one check, shared with the S4 predicate (P#11)


def store_present(conn) -> bool:
    """True when both document-store tables exist (the owner applies STORE_MIGRATION)."""
    return all(conn.execute("SELECT to_regclass(%s) IS NOT NULL", (t,)).fetchone()[0] for t in (TEXT_TABLE, STATE_TABLE))


def fields_present(conn) -> bool:
    """True when the three factsheet-field tables exist (the owner applies FIELDS_MIGRATION)."""
    return all(conn.execute("SELECT to_regclass(%s) IS NOT NULL", (t,)).fetchone()[0] for t in FIELDS_TABLES)


def write_fields(conn, rows: dict) -> dict:
    """Write fields_rows() in the caller's transaction (after the terms upsert: the tables reference it). The profile by COALESCE (a value no
    longer read never erases a stored one; lineage and parser version always move); a breakdown section and the top 10 of a document are
    replaced only where this parse read rows (an absent section keeps its stored rows)."""
    prof, brk, hold = rows["profiles"], rows["breakdowns"], rows["holdings"]
    with conn.cursor() as cur:
        if prof:
            cur.executemany(PROFILE_UPSERT, prof)
        sections = sorted({(r["isin"], r["distributor"], r["as_of"], r["section"]) for r in brk})
        if sections:
            cur.executemany("DELETE FROM silver.fund_factsheet_breakdown WHERE isin = %s AND distributor = %s AND as_of = %s AND section = %s", sections)
            cur.executemany("INSERT INTO silver.fund_factsheet_breakdown (isin, distributor, as_of, section, rank, label_raw, label, weight_pct, data_as_of)"
                            " VALUES (%(isin)s, %(distributor)s, %(as_of)s, %(section)s, %(rank)s, %(label_raw)s, %(label)s, %(weight_pct)s,"
                            " %(data_as_of)s) ON CONFLICT (isin, distributor, as_of, section, rank) DO UPDATE SET label_raw = EXCLUDED.label_raw,"
                            " label = EXCLUDED.label, weight_pct = EXCLUDED.weight_pct, data_as_of = EXCLUDED.data_as_of", brk)
        tops = sorted({(r["isin"], r["distributor"], r["as_of"]) for r in hold})
        if tops:
            cur.executemany("DELETE FROM silver.fund_factsheet_holding WHERE isin = %s AND distributor = %s AND as_of = %s", tops)
            cur.executemany("INSERT INTO silver.fund_factsheet_holding (isin, distributor, as_of, rank, name, weight_pct)"
                            " VALUES (%(isin)s, %(distributor)s, %(as_of)s, %(rank)s, %(name)s, %(weight_pct)s)"
                            " ON CONFLICT (isin, distributor, as_of, rank) DO UPDATE SET name = EXCLUDED.name, weight_pct = EXCLUDED.weight_pct", hold)
    return {"profiles": len(prof), "breakdown_rows": len(brk), "breakdown_sections": len(sections), "holdings": len(hold), "empty": len(rows["empty"])}


_SOURCE_COLS = ("status", "doc_href", "pdf_sha256", "last_downloaded_at", "fail_count")


def load_sources(conn) -> dict:
    """{isin: state row} from control.factsheet_sources."""
    rows = conn.execute("SELECT isin, status, doc_href, pdf_sha256, last_downloaded_at, fail_count FROM control.factsheet_sources"
                        " WHERE distributor = %s", (DISTRIBUTOR,)).fetchall()
    return {r[0]: dict(zip(_SOURCE_COLS, tuple(r)[1:])) for r in rows}


def load_text_index(conn) -> dict:
    """{isin: {downloaded_at, pdf_sha256, extractor_version}} of the latest stored text per ISIN (no text read)."""
    rows = conn.execute("SELECT DISTINCT ON (isin) isin, downloaded_at, pdf_sha256, extractor_version FROM bronze.fund_factsheet_text"
                        " WHERE distributor = %s ORDER BY isin, downloaded_at DESC", (DISTRIBUTOR,)).fetchall()
    return {r[0]: {"downloaded_at": r[1], "pdf_sha256": r[2], "extractor_version": r[3]} for r in rows}


def load_texts(conn, isins, fast: bool = False) -> dict:
    """{isin: {layout, fast, downloaded_at, pdf_sha256, doc_lang, doc_href, extractor_version}}: the latest stored text of each ISIN."""
    if not isins:
        return {}
    rows = conn.execute("SELECT DISTINCT ON (isin) isin, downloaded_at, pdf_sha256, doc_lang, doc_href, extractor_version, text_layout"
                        + (", text_fast" if fast else ", NULL") +
                        " FROM bronze.fund_factsheet_text WHERE distributor = %s AND isin = ANY(%s) ORDER BY isin, downloaded_at DESC",
                        (DISTRIBUTOR, sorted(isins))).fetchall()
    return {r[0]: {"downloaded_at": r[1], "pdf_sha256": r[2], "doc_lang": r[3], "doc_href": r[4], "extractor_version": r[5],
                   "layout": {int(k): v for k, v in (r[6] or {}).items()}, "fast": r[7]} for r in rows}


def factsheet_hedge_evidence(conn, isin: str):
    """FND-0325: the DB factsheet's evidence on one class's hedge, for the P1 Hedging_Policy retraction. None when no text is stored for the ISIN;
    else {"error": None, "parse_status", "own_names", "as_of", "extractor_version"} from the latest stored text, parsed exactly as at download
    (load_texts + parse_stored). Read-only; the caller turns an exception into {"error": ...} (an error is never read as 'no evidence')."""
    doc = load_texts(conn, [isin]).get(isin)
    if not doc:
        return None
    p = parse_stored(doc, isin, doc.get("doc_lang"), None)
    return {"error": None, "parse_status": p.get("parse_status"), "own_names": list(p.get("own_names") or []),
            "as_of": p.get("as_of"), "extractor_version": doc.get("extractor_version")}


def store_texts(conn, rows: list) -> int:
    """Upsert text rows {isin, pdf_sha256, as_of, downloaded_at, doc_href, doc_lang, doc, extractor_version}. A known version (same SHA) is
    re-extracted in place (--reparse-local) and becomes the latest again (a PDF that reverted to an earlier edition); as_of and doc_href by COALESCE."""
    if not rows:
        return 0
    from psycopg.types.json import Jsonb
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO bronze.fund_factsheet_text (isin, distributor, pdf_sha256, as_of, downloaded_at, doc_href, doc_lang, page_count, text_fast,"
            " text_layout, extractor_version, extracted_at) VALUES (%(isin)s, %(distributor)s, %(pdf_sha256)s, %(as_of)s, %(downloaded_at)s,"
            " %(doc_href)s, %(doc_lang)s, %(page_count)s, %(text_fast)s, %(text_layout)s, %(extractor_version)s, now())"
            " ON CONFLICT (isin, distributor, pdf_sha256) DO UPDATE SET as_of = COALESCE(EXCLUDED.as_of, fund_factsheet_text.as_of),"
            " downloaded_at = EXCLUDED.downloaded_at, doc_href = COALESCE(EXCLUDED.doc_href, fund_factsheet_text.doc_href),"
            " doc_lang = COALESCE(EXCLUDED.doc_lang, fund_factsheet_text.doc_lang), page_count = EXCLUDED.page_count,"
            " text_fast = EXCLUDED.text_fast, text_layout = EXCLUDED.text_layout, extractor_version = EXCLUDED.extractor_version,"
            " extracted_at = EXCLUDED.extracted_at",
            [{"isin": r["isin"], "distributor": DISTRIBUTOR, "pdf_sha256": r["pdf_sha256"], "as_of": r.get("as_of"),
              "downloaded_at": r["downloaded_at"], "doc_href": r.get("doc_href"), "doc_lang": r.get("doc_lang") if r.get("doc_lang") in ("EN", "ES") else None,
              "page_count": len(r["doc"]["fast"]), "text_fast": Jsonb(r["doc"]["fast"]),
              "text_layout": Jsonb({str(p): t for p, t in r["doc"]["layout"].items()}), "extractor_version": r["extractor_version"]} for r in rows])
    return len(rows)


def store_states(conn, states: dict, now: datetime) -> int:
    """Upsert {isin: state row}; a None sha, href or download date keeps the stored one (P#1)."""
    if not states:
        return 0
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO control.factsheet_sources (isin, distributor, status, doc_href, pdf_sha256, last_downloaded_at, last_checked_at, fail_count,"
            " fail_reason) VALUES (%(isin)s, %(distributor)s, %(status)s, %(doc_href)s, %(pdf_sha256)s, %(last_downloaded_at)s, %(now)s,"
            " %(fail_count)s, %(fail_reason)s)"
            " ON CONFLICT (isin, distributor) DO UPDATE SET status = EXCLUDED.status,"
            " doc_href = COALESCE(EXCLUDED.doc_href, factsheet_sources.doc_href),"
            " pdf_sha256 = COALESCE(EXCLUDED.pdf_sha256, factsheet_sources.pdf_sha256),"
            " last_downloaded_at = COALESCE(EXCLUDED.last_downloaded_at, factsheet_sources.last_downloaded_at),"
            " last_checked_at = EXCLUDED.last_checked_at, fail_count = EXCLUDED.fail_count, fail_reason = EXCLUDED.fail_reason",
            [{"isin": i, "distributor": DISTRIBUTOR, "now": now, **s} for i, s in sorted(states.items())])
    return len(states)


def mark_retired(conn, isins: list, now: datetime) -> int:
    if not isins:
        return 0
    cur = conn.execute("UPDATE control.factsheet_sources SET status = 'RETIRED', last_checked_at = %s WHERE distributor = %s AND isin = ANY(%s)",
                       (now, DISTRIBUTOR, sorted(isins)))
    return cur.rowcount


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


def sync_exit_terms(conn) -> dict:
    """FND-0495: evaluate the stored KID text of every active ISIN (WRONG_DOC excluded) and write the three exit-terms columns where they differ. They are
    one unit read from one text, so the current text replaces them whole; no text (None) changes nothing. Its own transaction; skipped (logged) until the
    owner applies scripts/mig/fondos/migrate_fund_master_kid_exit_terms.py."""
    from proyecto1.core.kid_exit_terms import kid_exit_terms
    from shared.exit_terms import COLUMNS, columns_present
    if not columns_present(conn):
        conn.rollback()
        log.warning("[NORM-014] KID exit-terms columns absent: the owner applies scripts/mig/fondos/migrate_fund_master_kid_exit_terms.py --apply; skipped")
        return {"kid_exit_terms": "skipped_no_columns"}
    rows = conn.execute(
        "SELECT fm.isin, km.raw_kiid_text, fm.kid_exit_basis, fm.kid_dealing_interval_bd, fm.kid_redemption_notice_bd"
        " FROM silver.fund_master fm JOIN bronze.fund_kiid_metadata km ON km.isin = fm.isin AND km.kiid_class = 1"
        " WHERE fm.in_current_universe = 1 AND COALESCE(km.kiid_status, '') <> 'WRONG_DOC'").fetchall()
    changes = []
    for isin, text, *old in rows:
        new = kid_exit_terms(text)
        if new["kid_exit_basis"] is not None and [new[c] for c in COLUMNS] != old:
            changes.append({"isin": isin, **new})
    if changes:
        with conn.cursor() as cur:
            cur.executemany("UPDATE silver.fund_master SET kid_exit_basis = %(kid_exit_basis)s, kid_dealing_interval_bd = %(kid_dealing_interval_bd)s,"
                            " kid_redemption_notice_bd = %(kid_redemption_notice_bd)s WHERE isin = %(isin)s", changes)
    conn.commit()
    log.info("KID exit terms: evaluated=%d changed=%d", len(rows), len(changes))
    return {"exit_terms_evaluated": len(rows), "exit_terms_changed": len(changes)}


def disk_index(folder: Path) -> dict:
    if not folder.exists():
        return {}
    return {p.stem: datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.utc) for p in folder.glob("*.pdf")}


def _cfg() -> SimpleNamespace:
    """The three settings the sync reads, by name and at call time (a test's monkeypatch of shared.config holds). Never the module object itself: a
    function that receives the whole module may read any constant, so the impact selector (FND-0385) would tie every shared/config.py change to this
    sync and, through P1_harvestFunds.bat, to the cycle end-to-end tests."""
    from shared import config
    return SimpleNamespace(FACTSHEET_REFRESH_DAYS=config.FACTSHEET_REFRESH_DAYS, FACTSHEET_SYNC_ENABLED=config.FACTSHEET_SYNC_ENABLED,
                           CLASS_ACCESS_MIN_CAP=config.CLASS_ACCESS_MIN_CAP)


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


def extract_text(path: Path, isin: str) -> dict:
    """Both text layers of one PDF, in factsheet_text.stored_form: PyMuPDF's plain text of every page ("fast": it chooses the pages and keeps
    page 1's statistics in order) and pdfplumber's layout text of the chosen pages only ("layout": what fmdb_parser reads; about 2.1 s per
    document instead of 4.3 s, 0 field differences on the 2,942 copies, 2026-12-02)."""
    import fitz                                    # PyMuPDF, already used by proyecto1/core (dla_extractor, dla2_ocr_fallback)
    import pdfplumber
    with fitz.open(str(path)) as doc:
        fast = [page.get_text() for page in doc]
    pages = ft.pages_to_read(fast, isin)
    with pdfplumber.open(str(path)) as pdf:
        return ft.stored_form(fast, {i: pdf.pages[i].extract_text() for i in pages})


@functools.lru_cache(maxsize=1)
def current_extractor_version() -> str:
    import fitz
    import pdfplumber
    return ft.extractor_version(fitz.__version__, pdfplumber.__version__)


def _extract_one(job) -> dict:
    """(isin, path, lang, cap) -> {isin, sha, doc, parsed}; never raises: an unreadable PDF has an empty doc and parses as empty_text."""
    isin, path, lang, cap = job
    sha = None
    try:
        sha = ft.pdf_sha256(Path(path).read_bytes())
        doc = extract_text(Path(path), isin)
    except Exception as exc:
        return {"isin": isin, "sha": sha, "doc": ft.stored_form([], {}),
                "parsed": {"isin": isin, "parse_status": "empty_text", "reasons": [f"extract_error {type(exc).__name__}"], "min_source": None}}
    return {"isin": isin, "sha": sha, "doc": doc, "parsed": parse_stored(doc, isin, lang, cap)}


def parse_all(jobs: list) -> dict:
    """[(isin, path, lang, cap)] -> {isin: _extract_one result}; a process pool for large runs (Phase A: 6 processes)."""
    if len(jobs) < PARSE_POOL_MIN:
        return {j[0]: _extract_one(j) for j in jobs}
    with ProcessPoolExecutor(max_workers=PARSE_WORKERS) as ex:
        return {r["isin"]: r for r in ex.map(_extract_one, jobs, chunksize=8)}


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
    reparse_stored = getattr(args, "reparse_stored", False)
    present, store = ca.terms_table_present(conn), store_present(conn)
    if reparse_stored and not (present and store):
        log.error("[ERROR-008] --reparse-stored needs %s and the document store (%s, %s): the owner applies %s --apply first",
                  ca.TABLE, TEXT_TABLE, STATE_TABLE, STORE_MIGRATION)
        return RC_USAGE
    if not present and (args.sync or args.reparse_local):
        log.error("[ERROR-004] %s is absent: the owner applies scripts/mig/fondos/migrate_fund_distributor_terms.py --apply first", ca.TABLE)
        return RC_USAGE
    if not store:
        log.warning("[NORM-015] document store absent (%s, %s): the owner applies %s --apply; refresh decided by the stored terms row and the"
                    " file date until then", TEXT_TABLE, STATE_TABLE, STORE_MIGRATION)
    fields = present and fields_present(conn)
    if present and not fields and (args.sync or args.reparse_local or reparse_stored):
        log.warning("[NORM-020] factsheet-field tables absent (%s): the owner applies %s --apply; the terms are written alone until then",
                    ", ".join(FIELDS_TABLES), FIELDS_MIGRATION)
    targets = load_targets(conn)
    stored = ca.load_latest_terms(conn) if present else {}
    disk = disk_index(folder)
    sources = load_sources(conn) if store else {}
    text_idx = load_text_index(conn) if store else {}
    conn.rollback()                                            # the reads end here; every write below is its own transaction
    backfill = store and not sources and bool(disk) and not reparse_stored    # the first run after the migration, with copies to seed from
    report = {"started": now.isoformat(), "targets": len(targets), "stored": len(stored), "on_disk": len(disk), "store": store,
              "states": len(sources), "texts": len(text_idx), "backfill": backfill, "fields_tables": fields}

    if reparse_stored:
        plan = {"reparse": sorted(i for i in targets if i in text_idx), "skip": sorted(i for i in targets if i not in text_idx)}
    elif args.reparse_local or backfill:
        plan = {"reparse": sorted(i for i in targets if i in disk), "skip": sorted(i for i in targets if i not in disk)}
    elif store:
        plan = _state_plan(cfg, targets, sources, text_idx, stored, now)
    else:
        plan = plan_refresh(targets, stored, disk, now, days=cfg.FACTSHEET_REFRESH_DAYS)
    lost = orphans(disk, targets)
    report["plan"] = {k: len(v) for k, v in plan.items()}
    report["orphans"] = len(lost)
    log.info("factsheets: targets=%d stored=%d on_disk=%d states=%d texts=%d%s | %s | orphans=%d", len(targets), len(stored), len(disk),
             len(sources), len(text_idx), " | BACKFILL first (state empty)" if backfill else "",
             " ".join(f"{k}={len(v)}" for k, v in plan.items()), len(lost))

    if not (args.sync or args.reparse_local or reparse_stored or args.retire_orphans):
        if sources and ft.mass_download_refused(plan, len(targets), allow=False):
            log.warning("DRY RUN: --sync would be REFUSED by the download guard (%d downloads not due by age)", len(plan["download_new"]))
        _stored_canary(conn, report, present)
        log.info("DRY RUN: nothing downloaded, parsed or written. --sync applies the plan.")
        return RC_OK
    if (args.sync or args.retire_orphans) and not cfg.FACTSHEET_SYNC_ENABLED:
        log.info("FACTSHEET_SYNC_ENABLED is False: nothing done (the stored terms stay).")
        return RC_OK

    rc = RC_OK
    if args.sync or args.reparse_local or reparse_stored:
        if store:
            rc = _sync_store(args, conn, cfg, folder, targets, stored, sources, text_idx, plan, report, backfill, now)
        else:
            rc = _sync(args, conn, cfg, folder, targets, stored, plan, report)
    if args.retire_orphans:
        if len(disk) >= ORPHAN_GUARD_MIN and len(lost) > MAX_ORPHAN_SHARE * len(disk):
            log.error("[ERROR-005] retire REFUSED: %d of %d copies would be archived (> %.0f%%): a truncated harvest?", len(lost), len(disk), 100 * MAX_ORPHAN_SHARE)
            report["retired"], rc = 0, rc or RC_REFUSED
        else:
            moved = retire(lost, folder, retired_base, now.astimezone().strftime("%Y%m%d"))
            report["retired"] = len(moved)
            if store:
                report["retired_states"] = mark_retired(conn, moved, now)
                conn.commit()
            log.info("archived %d orphan copies to %s", report["retired"], retired_base)
    _stored_canary(conn, report, present)
    _write_report(report)
    return rc


def _state_plan(cfg, targets, sources, text_idx, stored, now) -> dict:
    return ft.plan_from_state(targets, sources, {i: v["downloaded_at"] for i, v in text_idx.items()},
                              {i: r["last_seen_at"] for i, r in stored.items()}, now, canary=frozenset(ca.CANARY), days=cfg.FACTSHEET_REFRESH_DAYS)


def _judge_and_write(conn, parsed: dict, write_meta: dict, stored: dict, report: dict, docs: dict = None) -> int:
    """The canary over every document parsed this run, then the terms upsert of `write_meta` {isin: (lang, href, seen_at)} in one transaction,
    unless the canary withholds it (RC 3: nothing written, the next run re-parses). With the field tables present (report["fields_tables"]),
    the same transaction writes the factsheet fields of every terms row written, from `docs` (field_docs)."""
    verdict = ca.canary_check(parsed, len(parsed))
    report["canary"] = verdict
    for isin, why in verdict["mismatches"].items():
        log.warning("[NORM-013] canary mismatch %s: %s", isin, why)
    if verdict["not_checked"]:
        log.warning("[NORM-013] canary documents not checked (no copy or not targeted): %s", ", ".join(verdict["not_checked"]))
    log.info("canary: verdict=%s coverage=%.4f (%d of %d, gated=%s) mismatches=%d", verdict["verdict"], verdict["coverage"], verdict["n_ok"],
             verdict["n_attempted"], verdict["coverage_gated"], len(verdict["mismatches"]))
    if verdict["verdict"] == "withhold":
        log.error("[ERROR-006] terms upsert WITHHELD by the canary: nothing written; the next run re-parses these documents")
        report["written"] = 0
        return RC_WITHHELD
    rows = [terms_row(parsed[i], *write_meta[i]) for i in sorted(write_meta) if i in parsed]
    write, kept = rows_to_write(rows, stored)
    report["written"], report["kept_unreadable"] = upsert(conn, write), [r["isin"] for r in kept]
    frows = fields_rows(write, docs) if report.get("fields_tables") and docs is not None else None
    if frows is not None:
        report["fields"] = write_fields(conn, frows)
    conn.commit()
    log.info("written=%d kept_unreadable=%d", report["written"], len(kept))
    if frows is not None:
        log.info("factsheet fields: %s", " ".join(f"{k}={v}" for k, v in report["fields"].items()))
    return RC_OK


def _sync(args, conn, cfg, folder, targets, stored, plan, report) -> int:
    """The sync while the document store is absent (graceful degradation): download, parse the disk copies, canary, upsert."""
    report.update(sync_kid_terms(conn))
    report.update(sync_exit_terms(conn))
    todo = plan["download"][: args.limit] if args.limit is not None else plan["download"]
    done, failed = download([(i, targets[i][1]) for i in todo], folder) if todo else ([], [])
    report["downloaded"], report["download_failed"] = len(done), failed
    to_parse = sorted(set(done) | set(plan["reparse"]) | set(plan["check"]))
    disk = disk_index(folder)
    res = parse_all([(i, str(folder / f"{i}.pdf"), targets[i][0], cfg.CLASS_ACCESS_MIN_CAP) for i in to_parse if i in disk])
    parsed = {i: r["parsed"] for i, r in res.items()}
    meta = {i: (targets[i][0], targets[i][1], disk[i]) for i in set(done) | set(plan["reparse"]) if i in disk}
    return _judge_and_write(conn, parsed, meta, stored, report, field_docs(extracted=res))


def _sync_store(args, conn, cfg, folder, targets, stored, sources, text_idx, plan, report, backfill, now) -> int:
    """The sync with the document store: --reparse-stored, --reparse-local (and the automatic backfill), then the state-driven --sync."""
    cap = cfg.CLASS_ACCESS_MIN_CAP
    if getattr(args, "reparse_stored", False):
        t0 = time.monotonic()
        docs = load_texts(conn, plan["reparse"], fast=bool(report.get("fields_tables")))
        conn.rollback()
        parsed = {i: parse_stored(d, i, d["doc_lang"] or targets[i][0], cap) for i, d in docs.items()}
        rc = _judge_and_write(conn, parsed, {i: (d["doc_lang"], d["doc_href"], d["downloaded_at"]) for i, d in docs.items()}, stored, report,
                              field_docs(stored=docs))
        report["reparse_stored_s"] = round(time.monotonic() - t0, 1)
        log.info("--reparse-stored: %d stored texts parsed in %.1f s", len(docs), report["reparse_stored_s"])
        return rc
    report.update(sync_kid_terms(conn))
    report.update(sync_exit_terms(conn))
    if args.reparse_local or backfill:
        rc = _store_local(conn, cap, folder, targets, stored, sources, plan["reparse"], report, now)
        if rc != RC_OK or not args.sync:
            return rc
        sources, text_idx, stored = load_sources(conn), load_text_index(conn), ca.load_latest_terms(conn)
        conn.rollback()
        plan = _state_plan(cfg, targets, sources, text_idx, stored, now)
        report["plan_after_backfill"] = {k: len(v) for k, v in plan.items()}
        log.info("backfill done; plan from the new state: %s", " ".join(f"{k}={len(v)}" for k, v in plan.items()))
    return _store_download(args, conn, cap, folder, targets, stored, sources, text_idx, plan, report, now)


def _text_row(r: dict, downloaded_at, href, lang) -> dict:
    """One store_texts row from an _extract_one result; as_of is the printed date the parse read."""
    return {"isin": r["isin"], "pdf_sha256": r["sha"], "as_of": r["parsed"].get("as_of"), "downloaded_at": downloaded_at, "doc_href": href,
            "doc_lang": lang, "doc": r["doc"], "extractor_version": current_extractor_version()}


def _store_local(conn, cap, folder, targets, stored, sources, isins, report, now) -> int:
    """--reparse-local and the backfill: extract every disk copy of `isins`, store its text and seed / refresh its state (no HTTP), then the
    canary and the terms upsert. The href and language of a copy are its state's, else its terms row's (the catalogue href at download time),
    else today's catalogue."""
    disk = disk_index(folder)
    t0 = time.monotonic()
    res = parse_all([(i, str(folder / f"{i}.pdf"), targets[i][0], cap) for i in isins if i in disk])
    texts, states, meta = [], {}, {}
    for i, r in sorted(res.items()):
        if r["sha"] is None:
            continue                                            # the copy could not even be read: nothing to store
        href = (sources.get(i) or {}).get("doc_href") or (stored.get(i) or {}).get("doc_href") or targets[i][1]
        lang = (stored.get(i) or {}).get("doc_lang") or targets[i][0]
        texts.append(_text_row(r, disk[i], href, lang))
        s = ft.seed_state(sources.get(i), sha=r["sha"], unreadable=ft.is_unreadable(r["doc"]["fast"], i), mtime=disk[i], href=href)
        if s is not None:
            states[i] = s
        meta[i] = (lang, href, disk[i])
    report["texts_stored"], report["states_written"] = store_texts(conn, texts), store_states(conn, states, now)
    conn.commit()
    report["extract_s"] = round(time.monotonic() - t0, 1)
    log.info("stored %d texts and %d states from the disk copies in %.1f s (no HTTP)", len(texts), len(states), report["extract_s"])
    return _judge_and_write(conn, {i: r["parsed"] for i, r in res.items()}, meta, stored, report, field_docs(extracted=res))


def _store_download(args, conn, cap, folder, targets, stored, sources, text_idx, plan, report, now) -> int:
    """--sync with the store: the download guard, the downloads, the text and state writes (their own transaction, never withheld), the
    re-parse of stored texts (withheld runs, the canary), the canary and the terms upsert, then the extractor-drift check."""
    n_new = len(plan["download_new"])
    if not sources:
        log.info("first fill (state empty, no disk copy): the download guard does not apply to %d downloads", n_new)
    elif ft.mass_download_refused(plan, len(targets), getattr(args, "allow_mass_download", False)):
        log.error("[ERROR-009] download REFUSED: %d downloads not due by age (> %.0f%% of %d targets): a planner bug or a catalogue that changed"
                  " every URL? Re-run with --allow-mass-download when it is deliberate", n_new, 100 * ft.MASS_DOWNLOAD_SHARE, len(targets))
        report["download_refused"] = n_new
        return RC_REFUSED
    elif ft.mass_download_refused(plan, len(targets), False):
        log.warning("[NORM-019] mass download AUTHORISED by --allow-mass-download: %d downloads not due by age", n_new)
    todo = sorted(plan["download_due"] + plan["download_new"])
    todo = todo[: args.limit] if args.limit is not None else todo
    done, failed = download([(i, targets[i][1]) for i in todo], folder) if todo else ([], [])
    report["downloaded"], report["download_failed"] = len(done), failed
    disk = disk_index(folder)

    states, same, fresh = {}, [], []
    for f in failed:
        states[f["isin"]] = ft.state_after_download(sources.get(f["isin"]), False, href=targets[f["isin"]][1], now=now, reason=f["reason"])
    repeated = sorted(i for i, s in states.items() if s["fail_count"] >= ca.FAILING_RUNS)
    for i in repeated:
        log.warning("[NORM-017] factsheet download failed %d runs in a row: isin=%s reason=%s", states[i]["fail_count"], i, states[i]["fail_reason"])
    report["repeated_failures"] = repeated
    shas = {}
    for i in done:
        try:
            shas[i] = ft.pdf_sha256((folder / f"{i}.pdf").read_bytes())
        except OSError:
            shas[i] = None
        (same if shas[i] is not None and (text_idx.get(i) or {}).get("pdf_sha256") == shas[i] else fresh).append(i)
    if same:
        old_fast = load_texts(conn, same, fast=True)
        conn.rollback()
        for i in same:
            unreadable = ft.is_unreadable((old_fast.get(i) or {}).get("fast") or [], i)
            states[i] = ft.state_after_download(sources.get(i), True, href=targets[i][1], now=now, sha=shas[i], unreadable=unreadable)
        log.info("[NORM-016] %d downloads have the SHA of their stored text: only the state dates move, nothing extracted", len(same))
    res = parse_all([(i, str(folder / f"{i}.pdf"), targets[i][0], cap) for i in fresh if i in disk])
    texts = []
    for i, r in sorted(res.items()):
        unreadable = ft.is_unreadable(r["doc"]["fast"], i)
        if r["sha"] is not None:
            texts.append(_text_row(r, disk[i], targets[i][1], targets[i][0]))
        states[i] = ft.state_after_download(sources.get(i), True, href=targets[i][1], now=now, sha=r["sha"], unreadable=unreadable)
    report["texts_stored"], report["states_written"] = store_texts(conn, texts), store_states(conn, states, now)
    conn.commit()
    moved = {}
    for s in states.values():
        moved[s["status"]] = moved.get(s["status"], 0) + 1
    report["state_transitions"] = moved
    log.info("[NORM-017] state written: %s | texts stored %d | same SHA %d", moved or "none", len(texts), len(same))

    # stored texts parsed this run: withheld runs (reparse), the canary documents not extracted now, and same-SHA texts newer than their terms
    lagging = {i for i in same if i not in stored or text_idx[i]["downloaded_at"] > stored[i]["last_seen_at"] + SEEN_TOLERANCE}
    reparse = (set(plan["reparse"]) - set(fresh)) | lagging
    from_db = reparse | ((set(ca.CANARY) & set(targets)) - set(res))
    docs = load_texts(conn, from_db, fast=bool(report.get("fields_tables")))
    conn.rollback()
    parsed = {i: parse_stored(d, i, d["doc_lang"] or targets[i][0], cap) for i, d in docs.items()}
    parsed.update({i: r["parsed"] for i, r in res.items()})
    meta = {i: (targets[i][0], targets[i][1], disk[i]) for i in res}
    meta.update({i: (d["doc_lang"], d["doc_href"], d["downloaded_at"]) for i, d in docs.items() if i in reparse})
    rc = _judge_and_write(conn, parsed, meta, stored, report, field_docs(extracted=res, stored=docs))
    _extractor_drift(conn, folder, targets, report)
    return rc


def _extractor_drift(conn, folder, targets, report) -> None:
    """G4: when the canary texts were stored by another extractor_version, re-extract the canary copies whose disk SHA is the stored one and
    compare the texts. A difference warns (NORM-018); it never blocks (the terms were already judged by the canary)."""
    docs = load_texts(conn, set(ca.CANARY) & set(targets), fast=True)
    conn.rollback()
    current = current_extractor_version()
    if all(d["extractor_version"] == current for d in docs.values()):
        report["extractor_drift"] = {"checked": 0, "differ": []}
        return
    disk_sha = {}
    for i in docs:
        p = folder / f"{i}.pdf"
        if p.exists():
            disk_sha[i] = ft.pdf_sha256(p.read_bytes())
    cands = ft.drift_candidates({i: (d["extractor_version"], d["pdf_sha256"]) for i, d in docs.items()}, disk_sha, current)
    differ = [i for i in cands if extract_text(folder / f"{i}.pdf", i) != {"fast": docs[i]["fast"], "layout": docs[i]["layout"]}]
    for i in differ:
        log.warning("[NORM-018] extractor drift: %s re-extracted with %s differs from its stored text (%s)", i, current, docs[i]["extractor_version"])
    report["extractor_drift"] = {"checked": len(cands), "differ": differ, "current": current}
    log.info("extractor drift check: %d canary copies re-extracted, %d differ", len(cands), len(differ))


def _stored_canary(conn, report, present) -> None:
    """Every run: the 12 persisted terms rows against CANARY, even when nothing is written (a mismatch warns, NORM-013)."""
    if not present:
        return
    rows = ca.load_latest_terms(conn)
    conn.rollback()
    found = {i: ca.canary_mismatch(i, rows[i]) for i in ca.CANARY if i in rows}
    bad = {i: why for i, why in found.items() if why}
    for i, why in bad.items():
        log.warning("[NORM-013] stored canary row %s: %s", i, why)
    report["canary_stored"] = {"rows": len(found), "mismatches": bad}
    log.info("stored canary rows: %d of %d match", len(found) - len(bad), len(ca.CANARY))


def _write_report(report: dict) -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    path = LOG_DIR / f"factsheet_sync_report_{datetime.now():%Y%m%d_%H%M%S}.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    log.info("report -> %s", path)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="the refresh plan only (default)")
    ap.add_argument("--sync", action="store_true", help="download the due documents, store their text, parse, canary, upsert")
    ap.add_argument("--limit", type=int, default=None, help="at most N downloads (with --sync)")
    ap.add_argument("--retire-orphans", action="store_true", help="archive the copies of ISINs no longer targeted")
    ap.add_argument("--reparse-local", action="store_true", help="re-extract every disk copy and store its text, no HTTP")
    ap.add_argument("--reparse-stored", action="store_true", help="re-parse every stored text: no HTTP, no PDF read")
    ap.add_argument("--allow-mass-download", action="store_true", help="authorise more than 10%% of downloads not due by age (with --sync)")
    args = ap.parse_args(argv)
    if args.dry_run and (args.sync or args.retire_orphans or args.reparse_local or args.reparse_stored) or (args.reparse_local and args.sync):
        ap.error("--dry-run excludes the other modes; --reparse-local excludes --sync")
    if args.reparse_stored and (args.sync or args.reparse_local or args.retire_orphans):
        ap.error("--reparse-stored runs alone")
    if args.limit is not None and (args.limit < 0 or not args.sync):
        ap.error("--limit N needs --sync and N >= 0")
    if args.allow_mass_download and not args.sync:
        ap.error("--allow-mass-download needs --sync")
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
