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

import re
import unicodedata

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
