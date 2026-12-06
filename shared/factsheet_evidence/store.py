# shared/factsheet_evidence/store.py
# -*- coding: utf-8 -*-
"""The one reader of factsheet breakdown editions for the evidence framework (FND-0482): the latest N editions of one section per ISIN, as printed.
Read-only, one query. Claimed as a loader by every policy that uses it (shared/source_policy.py); the measures and decisions stay pure (measures.py).

The breakdown table keeps every `as_of` (its key), so the edition rule (measures.edition_rule) needs no state of its own: N = 1 is the latest edition
(the Credit_Quality tier), N = 2 the two-consecutive-editions rule (the Geography pilot).
"""
from __future__ import annotations

from typing import Iterable, Optional

SECTIONS = ("asset", "geography", "sector", "credit", "currency")

_Q_EDITIONS = """
SELECT b.isin, b.as_of, b.data_as_of, b.label, b.weight_pct
FROM silver.fund_factsheet_breakdown b
JOIN (SELECT isin, distributor, as_of,
             dense_rank() OVER (PARTITION BY isin ORDER BY as_of DESC) AS k
      FROM (SELECT DISTINCT isin, distributor, as_of FROM silver.fund_factsheet_breakdown
            WHERE section = %s AND (%s::text[] IS NULL OR isin = ANY(%s::text[]))) d) e
  ON e.isin = b.isin AND e.distributor = b.distributor AND e.as_of = b.as_of AND e.k <= %s
WHERE b.section = %s
ORDER BY b.isin, b.as_of DESC, b.rank
"""


def load_editions(conn, section: str, isins: Optional[Iterable[str]] = None, *, n: int = 1) -> dict:
    """{isin: [edition, ...]} newest first, at most `n` editions per ISIN of `section`; edition = {'as_of', 'data_as_of', 'rows': [(label, weight_pct)]}
    with the rows in printed order and 'data_as_of' of the last printed row (one value per edition in practice). All ISINs when `isins` is None."""
    if section not in SECTIONS:
        raise ValueError(f"section {section!r} not in {SECTIONS}")
    if n < 1:
        raise ValueError("n >= 1")
    wanted = None
    if isins is not None:
        wanted = sorted({str(i) for i in isins})
        if not wanted:
            return {}
    out: dict = {}
    for isin, as_of, data_as_of, label, w in conn.execute(_Q_EDITIONS, (section, wanted, wanted, n, section)).fetchall():
        eds = out.setdefault(isin, [])
        if not eds or eds[-1]["as_of"] != as_of:
            eds.append({"as_of": as_of, "data_as_of": data_as_of, "rows": []})
        eds[-1]["rows"].append((label, w))
        eds[-1]["data_as_of"] = data_as_of
    return out
