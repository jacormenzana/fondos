"""The credit-rating breakdown printed on DB's monthly factsheet, reduced to the measures of FND-0402 plan v3.2 (section S2), in ONE place for its three readers:
the S0b credit watch of the P3 build and the promotion, the S2 calibration tables and (behind its switch) the S3 factsheet tier of Credit_Quality (P#11).

Source: `silver.fund_factsheet_breakdown`, section `credit` (`proyecto1/harvest/p1_factsheet_sync.py`); weights as printed, at most ten rows, never normalised to 100.
Labels are S&P-style. HY = BB+ and below (with CC / C / SD / D); IG = BBB- and above plus the short-term A-1+ / A-1 / A-2 / A-3. Any other label (the legend-less codes 850, 852, 995, 997,
'Other', a NULL `label`) is UNKNOWN weight: it is never given a meaning (plan v3.2: evidence only).

Measures of one edition (percent of NAV as printed):
  S  printed sum (negative rows included)      M  missing tail = max(0, 100 - S), the rows cut by the top-10 truncation
  U  unknown weight                            R  rated weight = IG + HY
  HY_rated = HY / R (point estimate)           HY_upper = (HY + M) / (R + M), the worst case that reads the cut tail as HY
  rated_share = R / S
An edition is INVALID (it abstains) when a row weighs below `min_weight` or S falls outside [sum_min, sum_max] (owner-approved 80-110 %, review 3).

Pure functions plus one read-only bulk loader.
"""
from __future__ import annotations

from typing import Iterable, Mapping, Optional

IG_LABELS = frozenset({"AAA", "AA+", "AA", "AA-", "A+", "A", "A-", "BBB+", "BBB", "BBB-", "A-1+", "A-1", "A-2", "A-3"})
HY_LABELS = frozenset({"BB+", "BB", "BB-", "B+", "B", "B-", "CCC+", "CCC", "CCC-", "CC", "C", "SD", "D"})


def rating_bucket(label: Optional[str]) -> str:
    """'IG' | 'HY' | 'UNKNOWN' for one normalised factsheet label."""
    lab = (label or "").strip()
    if lab in IG_LABELS:
        return "IG"
    if lab in HY_LABELS:
        return "HY"
    return "UNKNOWN"


def edition_measures(rows: Iterable[tuple], *, min_weight: float, sum_min: float, sum_max: float) -> dict:
    """Measures of ONE edition from its rows [(label, weight_pct)]. Keys: S, M, U, R, IG, HY, HY_rated, HY_upper, rated_share, min_row, valid, invalid_reason.
    A ratio whose denominator is 0 is None. `invalid_reason` is 'empty', 'negative_weight' or 'sum_out_of_band' (the first that applies), None when valid."""
    ig = hy = unk = 0.0
    total = 0.0
    min_row = None
    n = 0
    for label, w in rows:
        w = float(w or 0.0)
        n += 1
        total += w
        min_row = w if min_row is None else min(min_row, w)
        b = rating_bucket(label)
        if b == "IG":
            ig += w
        elif b == "HY":
            hy += w
        else:
            unk += w
    m = max(0.0, 100.0 - total)
    r = ig + hy
    reason = None
    if n == 0:
        reason = "empty"
    elif min_row is not None and min_row < min_weight:
        reason = "negative_weight"
    elif not (sum_min <= total <= sum_max):
        reason = "sum_out_of_band"
    return {
        "S": total, "M": m, "U": unk, "R": r, "IG": ig, "HY": hy,
        "HY_rated": (hy / r) if r > 0 else None,
        "HY_upper": ((hy + m) / (r + m)) if (r + m) > 0 else None,
        "rated_share": (r / total) if total > 0 else None,
        "min_row": min_row, "valid": reason is None, "invalid_reason": reason,
    }


_Q_LATEST = """
SELECT b.isin, b.as_of, b.data_as_of, b.label, b.weight_pct
FROM silver.fund_factsheet_breakdown b
JOIN (SELECT DISTINCT ON (isin) isin, distributor, as_of
      FROM silver.fund_factsheet_breakdown
      WHERE section = 'credit' AND (%s::text[] IS NULL OR isin = ANY(%s::text[]))
      ORDER BY isin, as_of DESC, distributor) e
  ON e.isin = b.isin AND e.distributor = b.distributor AND e.as_of = b.as_of
WHERE b.section = 'credit'
ORDER BY b.isin, b.rank
"""


def load_latest(conn, isins: Optional[Iterable[str]] = None, *, min_weight: float, sum_min: float, sum_max: float) -> dict:
    """{isin: measures + 'as_of' + 'data_as_of'} for the latest credit edition of each ISIN (all of them when `isins` is None). One read-only query."""
    wanted = None
    if isins is not None:
        wanted = sorted({str(i) for i in isins})
        if not wanted:
            return {}
    rows_by: dict = {}
    meta: dict = {}
    for isin, as_of, data_as_of, label, w in conn.execute(_Q_LATEST, (wanted, wanted)).fetchall():
        rows_by.setdefault(isin, []).append((label, w))
        meta[isin] = (as_of, data_as_of)
    out = {}
    for isin, rows in rows_by.items():
        m = edition_measures(rows, min_weight=min_weight, sum_min=sum_min, sum_max=sum_max)
        m["as_of"], m["data_as_of"] = meta[isin]
        out[isin] = m
    return out


def factsheet_params() -> dict:
    """The parameters of the S3 factsheet tier (classify_utils.resolve_credit_quality_factsheet), read by name from shared.config: one reading for the pipeline, the replay and the tests."""
    from shared.config import (CQ_T_HY_BY_NATURE, CQ_HY_EXIT_BAND, CQ_T_IG, CQ_IG_MIN_RATED_SHARE, CQ_IG_WINDOW_MONTHS, CQ_USABLE_MIN_RATED_SHARE,
                               CQ_RETAINED_STALE_MONTHS)
    return {"t_hy": dict(CQ_T_HY_BY_NATURE), "band": float(CQ_HY_EXIT_BAND), "t_ig": float(CQ_T_IG), "ig_min_rated_share": float(CQ_IG_MIN_RATED_SHARE),
            "ig_window_months": int(CQ_IG_WINDOW_MONTHS), "usable_min_rated_share": float(CQ_USABLE_MIN_RATED_SHARE), "retained_stale_months": int(CQ_RETAINED_STALE_MONTHS)}


_Q_SOURCE_COLUMN = ("SELECT 1 FROM pg_attribute WHERE attrelid = 'silver.fund_master'::regclass AND attname = 'credit_quality_source' "
                    "AND NOT attisdropped")
_Q_STORED_PAIRS = "SELECT isin, credit_quality, credit_quality_source FROM silver.fund_master"
_source_column_seen: dict = {}


def source_column_present(conn) -> bool:
    """Whether fund_master.credit_quality_source exists (FND-0402 S4, added by db/migrations/20261205_fund_master_credit_quality_source.sql, owner-applied).
    Checked once per connection, in its own SAVEPOINT; absent -> one [NORM-022] warning per process and the column is never named."""
    key = id(conn)
    if key not in _source_column_seen:
        from shared.db import fail_soft_block
        try:
            with fail_soft_block(conn):
                _source_column_seen[key] = conn.execute(_Q_SOURCE_COLUMN).fetchone() is not None
        except Exception:                                            # noqa: BLE001 -- unreadable catalog = absent (the writer then skips the column)
            _source_column_seen[key] = False
        if not _source_column_seen[key] and not _source_column_seen.get("warned"):
            _source_column_seen["warned"] = True
            import logging
            logging.getLogger(__name__).warning("[NORM-022] fund_master.credit_quality_source absent: Credit_Quality_Source is not written until the owner applies "
                                                "scripts/mig/fondos/migrate_fund_master_credit_quality_source.py --apply")
    return _source_column_seen[key]


def load_stored_pairs(conn) -> dict:
    """{isin: (credit_quality, credit_quality_source)} from fund_master: the hysteresis / retention memory of the S3 tier. {} while the column is absent. One read-only query."""
    if not source_column_present(conn):
        return {}
    return {r[0]: (r[1], r[2]) for r in conn.execute(_Q_STORED_PAIRS).fetchall()}


def watch(conn, isins: Iterable[str]) -> list:
    """The S0b credit watch for the selected Defensiva funds `isins`, with the thresholds of `shared.config`. The read runs in its own SAVEPOINT (a failed query never aborts the caller's
    transaction) and re-raises: the caller prints an AVISO and carries on."""
    from shared import config
    from shared.db import fail_soft_block
    isins = list(isins)
    with fail_soft_block(conn):
        measures = load_latest(conn, isins, min_weight=config.CQ_EDITION_MIN_WEIGHT_PCT,
                               sum_min=config.CQ_EDITION_SUM_MIN_PCT, sum_max=config.CQ_EDITION_SUM_MAX_PCT)
    return watch_lines(measures, isins, config.P3_CREDIT_WATCH_HY_RATED_MIN)


def watch_lines(measures: Mapping[str, dict], isins: Iterable[str], hy_min: float) -> list:
    """FND-0402 S0b credit watch: one sentence per fund of `isins` whose factsheet HY_rated is at least `hy_min`. Print-only: it never excludes. Pure."""
    lines = []
    for isin in sorted(set(isins)):
        m = measures.get(isin)
        if not m or m.get("HY_rated") is None or m["HY_rated"] < hy_min:
            continue
        note = "" if m["valid"] else f"; edition INVALID ({m['invalid_reason']})"
        lines.append(f"credit watch: {isin} factsheet HY {m['HY_rated']:.1%} of its rated weight (rated {m['R']:.1f}% of {m['S']:.1f}% printed, "
                     f"data to {m.get('data_as_of')}{note}); the Defensiva High Yield filter reads Credit_Quality, not the factsheet (FND-0402)")
    return lines
