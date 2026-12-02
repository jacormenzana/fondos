# -*- coding: utf-8 -*-
"""
factsheet_text.py -- which pages of a DB factsheet the layout reader needs, and how their text is joined (FND-0475). Pure: no database, no
network, no file access (R-7); proyecto1/harvest/p1_factsheet_sync.py reads the PDF and calls these.

    from proyecto1.harvest.factsheet_text import pages_to_read, layout_text
    pages = pages_to_read(fast_texts, isin)          # fast_texts: PyMuPDF plain text of every page, in order
    text = layout_text({p: plumber_text[p] for p in pages})

Why (measured 2026-12-01/02 on the 2,942 cached factsheets): pdfplumber's layout text is what fmdb_parser needs for the header minimums and the
class table, but it costs about 4.3 s per document over all pages; PyMuPDF reads every page in about 0.09 s but its plain text breaks the parser
(header minimums lost, class rows lost in about 1,394 documents). So PyMuPDF only CHOOSES the pages, and pdfplumber reads only those:
  * page 0 (the header: minimums, applied fees, the document date);
  * the first page that opens the class table ("CLASSES REGISTERED IN SPAIN" / "CLASES REGISTRADAS EN ESPANA");
  * every later page naming an ISIN other than the document's own (the table continuing; the last page names only the own ISIN, in a footer).
  * No table page found: every page (nothing is assumed about an unknown layout).
Every factsheet sampled has 4 pages: header on 0, statistics and breakdowns on 1, the class table on 2, the glossary on 3.
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
from datetime import timedelta

_TABLE_RX = re.compile(r"CLASSES REGISTERED IN SPAIN|CLASES REGISTRADAS EN ESPA")
_ISIN_RX = re.compile(r"\b[A-Z]{2}[A-Z0-9]{9}\d\b")


def _fold(s) -> str:
    return unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().upper()


def pages_to_read(fast_texts, own_isin: str) -> list:
    """The 0-based page indices the layout reader must read, sorted. `fast_texts` = the plain text of every page, in order. Pure."""
    n = len(fast_texts)
    if n == 0:
        return []
    folded = [_fold(t) for t in fast_texts]
    table = next((i for i, t in enumerate(folded) if _TABLE_RX.search(t)), None)
    if table is None:
        return list(range(n))
    own = (own_isin or "").upper()
    pages = {0, table}
    for i in range(table + 1, n):
        if any(m != own for m in _ISIN_RX.findall(folded[i])):
            pages.add(i)
    return sorted(pages)


def layout_text(layout_pages: dict) -> str:
    """{page index: layout text} -> the text the parser reads: the pages joined in page order, a missing text as empty. Pure."""
    return "\n".join((layout_pages[p] or "") for p in sorted(layout_pages))


# --------------------------------------------------------------------------- S1b: the document store's pure decisions

EMPTY_MIN_CHARS = 200                 # a header page or class-table page shorter than this is unreadable (a scanned page, a broken text layer)
MASS_DOWNLOAD_SHARE = 0.10            # downloads NOT due by age above this share of the targets are refused without --allow-mass-download
STATES = ("OK", "FORCE_REFRESH", "EMPTY_TEXT", "NOT_FOUND", "RETIRED")


def pdf_sha256(data: bytes) -> str:
    """The content address of one PDF version (bronze.fund_factsheet_text key). Pure."""
    return hashlib.sha256(data).hexdigest()


def is_unreadable(fast_texts, own_isin: str) -> bool:
    """True when the header page, or the class-table page when there is one, holds under EMPTY_MIN_CHARS characters of text. The glossary page
    (static boilerplate, about 3,200 characters) never counts, so it cannot hide an unreadable document. Pure."""
    if not fast_texts:
        return True
    pages = pages_to_read(fast_texts, own_isin)
    judged = [0] + ([pages[1]] if len(pages) > 1 and len(pages) < len(fast_texts) else [])
    return any(len((fast_texts[i] or "").strip()) < EMPTY_MIN_CHARS for i in judged)


def plan_from_state(targets: dict, sources: dict, text_seen: dict, terms_seen: dict, now, *, canary=frozenset(), days: int = 30,
                    tolerance=timedelta(seconds=2)) -> dict:
    """The refresh decision per target ISIN, from the document state (control.factsheet_sources), never from a file date. Pure.
    `targets` {isin: (lang, href)}; `sources` {isin: {status, doc_href, last_downloaded_at}}; `text_seen` {isin: downloaded_at of the latest stored
    text}; `terms_seen` {isin: last_seen_at of the latest terms row}. Returns sorted ISIN lists:
      download_due  the copy is FACTSHEET_REFRESH_DAYS old, or the last download failed (NOT_FOUND, retried on every run);
      download_new  no state row, FORCE_REFRESH, a returning RETIRED ISIN, or a changed catalogue href (these count for the download guard);
      reparse       the latest stored text is newer than the latest terms row (a withheld run): parsed from the database, no PDF read;
      check         a canary document that is not due: parsed from its stored text, never written;
      skip          nothing to do."""
    out = {"download_due": [], "download_new": [], "reparse": [], "check": [], "skip": []}
    for isin in sorted(targets):
        src, href = sources.get(isin), targets[isin][1]
        if src is None or src["status"] in ("FORCE_REFRESH", "RETIRED") or src.get("doc_href") != href:
            out["download_new"].append(isin)
        elif src["status"] == "NOT_FOUND" or src.get("last_downloaded_at") is None or now - src["last_downloaded_at"] >= timedelta(days=days):
            out["download_due"].append(isin)
        elif src["status"] != "EMPTY_TEXT" and isin in text_seen and (isin not in terms_seen or text_seen[isin] > terms_seen[isin] + tolerance):
            out["reparse"].append(isin)          # EMPTY_TEXT excluded: its kept terms row is older by design, re-parsing it every run changes nothing
        elif isin in canary and isin in text_seen:
            out["check"].append(isin)
        else:
            out["skip"].append(isin)
    return out


def mass_download_refused(plan: dict, n_targets: int, allow: bool) -> bool:
    """The download guard: downloads NOT due by age above MASS_DOWNLOAD_SHARE of the targets are refused unless allowed (a planner bug, or a
    catalogue that changed every URL, must not trigger 2,942 downloads unseen). Due-by-age downloads are never capped. Pure."""
    return not allow and n_targets > 0 and len(plan["download_new"]) > MASS_DOWNLOAD_SHARE * n_targets


def extractor_version(fitz_version: str, plumber_version: str, own: str = "s1b-1") -> str:
    """Our extraction version plus both library versions: a library upgrade shows as a new version (the canary texts are then re-checked). Pure."""
    return f"{own}|pymupdf {fitz_version}|pdfplumber {plumber_version}"


def stored_form(fast_texts, layout_pages: dict) -> dict:
    """The text as bronze.fund_factsheet_text stores it and the parser reads it: {"fast": [page text], "layout": {page: text}}, NUL characters
    removed (jsonb refuses them). The parser always reads this form, so a parse from the database equals the parse at download. Pure."""
    def clean(s):
        return (s or "").replace("\x00", "")
    return {"fast": [clean(t) for t in fast_texts], "layout": {int(p): clean(t) for p, t in layout_pages.items()}}


def state_after_download(old, ok: bool, *, href: str, now, sha=None, unreadable: bool = False, reason=None) -> dict:
    """The control.factsheet_sources row after one download attempt. Pure.
    Failed: NOT_FOUND, fail_count + 1, the attempted href (so the next run retries it as due, not as new); sha and last_downloaded_at None
    (the writer keeps the stored ones: P#1). Succeeded: EMPTY_TEXT when the text is unreadable, else OK; the failure count resets."""
    if not ok:
        return {"status": "NOT_FOUND", "doc_href": href, "pdf_sha256": None, "last_downloaded_at": None,
                "fail_count": ((old or {}).get("fail_count") or 0) + 1, "fail_reason": (reason or "")[:500] or None}
    return {"status": "EMPTY_TEXT" if unreadable else "OK", "doc_href": href, "pdf_sha256": sha, "last_downloaded_at": now,
            "fail_count": 0, "fail_reason": None}


def seed_state(old, *, sha: str, unreadable: bool, mtime, href: str):
    """The state row after a disk copy is extracted with no download (the backfill, --reparse-local). Pure.
    No row: seeded from the copy (its SHA, its file date as the download date). OK / EMPTY_TEXT: the copy's verdict and SHA, the stored href and
    download date kept. NOT_FOUND / FORCE_REFRESH / RETIRED: None (unchanged: a disk copy never cancels a pending download or a retirement)."""
    status = "EMPTY_TEXT" if unreadable else "OK"
    if old is None:
        return {"status": status, "doc_href": href, "pdf_sha256": sha, "last_downloaded_at": mtime, "fail_count": 0, "fail_reason": None}
    if old.get("status") in ("OK", "EMPTY_TEXT"):
        return {"status": status, "doc_href": old.get("doc_href") or href, "pdf_sha256": sha, "last_downloaded_at": None,
                "fail_count": old.get("fail_count") or 0, "fail_reason": None}
    return None


def drift_candidates(stored: dict, disk_sha: dict, current: str) -> list:
    """Extractor drift: the canary documents whose stored text was made by another extractor_version AND whose disk copy is the stored version
    (same SHA), so a newer monthly edition not yet ingested never raises a false alert. `stored` {isin: (extractor_version, sha)}. Pure."""
    return sorted(i for i, (ver, sha) in stored.items() if ver != current and disk_sha.get(i) == sha)
