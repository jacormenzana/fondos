# shared/factsheet_evidence/measures.py
# -*- coding: utf-8 -*-
"""Measures of one factsheet breakdown edition, and the stateless edition rule (FND-0482; norm NORMAS_FUENTES_EVIDENCIA.md section 3.3). Pure (R-7).

An EDITION is the rows [(label, weight_pct)] of one section (asset, geography, sector, credit, currency) of one ISIN for one `as_of`, as printed: at most
ten rows, never normalised to 100. Each attribute configures the measure with its own bucket function and bounds (EditionSpec); the measure itself is one:
  * rows with a weight <= 0 are ignored when `drop_nonpositive` (a geography / currency share is never negative); otherwise they count in the total
    (the credit breakdown keeps its negative cash rows, FND-0402);
  * shares are taken on the TOTAL printed weight (not on 100): a top-10 truncation lowers every share alike instead of inventing a tail;
  * an edition is unusable (`valid` False, with the first reason that applies): 'empty', 'negative_weight' (a row below `min_weight`), 'row_above_max'
    (a row above `max_row`, e.g. 100 %: a parser or layout error), 'sum_out_of_band' (the total outside [sum_min, sum_max]).

The edition rule (owner points B and E of the FND-0442 plan): an attribute needs `n_required` consecutive editions (the latest N by `as_of`), all valid
and all deciding the same value, before a secondary value may be WRITTEN. Fewer editions than N, all valid and agreeing = SHADOW (evidence that writes
nothing). It reads only the editions it is given: no state, no table, no flag (the breakdown table keeps every `as_of`).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Callable, Iterable, Optional, Sequence

INVALID_REASONS = ("empty", "negative_weight", "row_above_max", "sum_out_of_band")


@dataclass(frozen=True)
class EditionSpec:
    """How one attribute measures an edition. `bucket(label) -> str` maps a normalised label to the attribute's bucket ('UNKNOWN' for a label it gives
    no meaning); `min_weight` / `max_row` / `sum_min` / `sum_max` in percent of NAV; `max_row` None = no per-row ceiling."""
    bucket: Callable[[Optional[str]], str]
    min_weight: float
    sum_min: float
    sum_max: float
    max_row: Optional[float] = None
    drop_nonpositive: bool = False


def measure_edition(rows: Iterable[tuple], spec: EditionSpec) -> dict:
    """Measures of ONE edition from its rows [(label, weight_pct)]. Keys: n (rows counted), total, buckets {bucket: weight}, shares {bucket: weight / total}
    (empty when total <= 0), min_row, max_row, valid, invalid_reason (one of INVALID_REASONS, None when valid). A NULL weight reads as 0."""
    n, total = 0, 0.0
    min_row = max_row = None
    buckets: dict = {}
    for label, w in rows:
        w = float(w or 0.0)
        if spec.drop_nonpositive and w <= 0.0:
            continue
        n += 1
        total += w
        min_row = w if min_row is None else min(min_row, w)
        max_row = w if max_row is None else max(max_row, w)
        b = spec.bucket(label)
        buckets[b] = buckets.get(b, 0.0) + w
    reason = None
    if n == 0:
        reason = "empty"
    elif min_row < spec.min_weight:
        reason = "negative_weight"
    elif spec.max_row is not None and max_row > spec.max_row:
        reason = "row_above_max"
    elif not (spec.sum_min <= total <= spec.sum_max):
        reason = "sum_out_of_band"
    shares = {b: w / total for b, w in buckets.items()} if total > 0 else {}
    return {"n": n, "total": total, "buckets": buckets, "shares": shares, "min_row": min_row, "max_row": max_row,
            "valid": reason is None, "invalid_reason": reason}


def top_bucket(measures: dict, *, exclude: Sequence[str] = ("UNKNOWN",)) -> tuple:
    """(bucket, share) of the largest known bucket of a measured edition, (None, None) when there is none. Ties: the alphabetically first (deterministic)."""
    known = [(b, s) for b, s in (measures.get("shares") or {}).items() if b not in exclude]
    if not known:
        return None, None
    return min(known, key=lambda kv: (-kv[1], kv[0]))


def months_old(data_as_of: Optional[date], today: Optional[date]) -> Optional[int]:
    """Whole calendar months between an edition's `data_as_of` (the month its data refers to) and `today`; None when either is unknown."""
    if data_as_of is None or today is None:
        return None
    return (today.year * 12 + today.month) - (data_as_of.year * 12 + data_as_of.month)


# ── the stateless edition rule ────────────────────────────────────────────────────────────────────────────────────────────────────────────────
WRITE, SHADOW, DISAGREE, UNUSABLE, NONE = "write", "shadow", "disagree", "unusable", "none"


@dataclass(frozen=True)
class EditionVerdict:
    """What the latest `n_required` editions say. mode: 'write' (N valid editions decide the same value), 'shadow' (fewer than N editions, all valid and
    agreeing: evidence only), 'disagree' (valid editions deciding different values), 'unusable' (one of the latest N is invalid), 'none' (no edition, or
    no edition decides a value). `value` is set for write / shadow only; `as_of` = the latest edition used."""
    mode: str
    value: object = None
    as_of: Optional[date] = None
    editions_used: int = 0


def edition_rule(editions: Sequence[dict], *, n_required: int, decide: Callable[[dict], object]) -> EditionVerdict:
    """Apply the edition rule to `editions` = measured editions, each with 'as_of' (any order; the latest `n_required` by as_of are read).
    `decide(edition) -> value | None` is the attribute's reading of ONE valid edition. N = 1 reproduces a latest-edition tier (Credit_Quality)."""
    if n_required < 1:
        raise ValueError("n_required >= 1")
    latest = sorted(editions, key=lambda e: e["as_of"], reverse=True)[:n_required]
    if not latest:
        return EditionVerdict(NONE)
    as_of = latest[0]["as_of"]
    if not all(e.get("valid") for e in latest):
        return EditionVerdict(UNUSABLE, as_of=as_of, editions_used=len(latest))
    values = [decide(e) for e in latest]
    if any(v is None for v in values):
        return EditionVerdict(NONE, as_of=as_of, editions_used=len(latest))
    if len(set(values)) > 1:
        return EditionVerdict(DISAGREE, as_of=as_of, editions_used=len(latest))
    mode = WRITE if len(latest) >= n_required else SHADOW
    return EditionVerdict(mode, values[0], as_of, len(latest))
