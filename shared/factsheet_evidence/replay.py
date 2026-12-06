# shared/factsheet_evidence/replay.py
# -*- coding: utf-8 -*-
"""COALESCE-faithful replay of a tier under every combination of its switches (FND-0482). Pure (R-7): the caller loads the stored rows, runs nothing
against the database and writes the CSV texts this module returns.

A replay answers "what would the store hold after one pass with these switches", so it applies the writer's rule, not the resolver's output:
fund_writer upserts every extracted column with COALESCE(excluded.col, col) (P#1), so a resolver that returns None never erases a stored value. Only
the columns regenerated every pass (`regenerated`, e.g. SRRI_Visual) take the new value as it is.

  * switch_combinations(['A', 'B']) -> the 2^n combinations, all OFF first (the baseline), in binary order;
  * replay(rows, resolver, combo, columns) -> the Change rows whose persisted value differs from the stored one;
  * replay_all(...) -> {combination label: [Change]}, one entry per combination (one CSV each, to_csv);
  * versus(base, other) -> the cells where two combinations persist different values (an OFF/ON diff).
"""
from __future__ import annotations

import csv
import io
import itertools
from dataclasses import dataclass
from typing import Callable, Iterable, Mapping, Optional, Sequence

CSV_FIELDS = ("isin", "column", "stored", "new", "persisted")


def coalesce(stored, new):
    """The writer's rule: COALESCE(excluded.col, col)."""
    return stored if new is None else new


def switch_combinations(switches: Sequence[str]) -> list:
    """Every ON/OFF combination of `switches` as {switch: bool}, all OFF first."""
    names = list(dict.fromkeys(switches))
    return [dict(zip(names, bits)) for bits in itertools.product((False, True), repeat=len(names))]


def combination_label(combo: Mapping[str, bool]) -> str:
    """A file-name-safe label: 'baseline' when every switch is OFF, else the ON switches joined by '+'."""
    on = [k for k, v in combo.items() if v]
    return "+".join(on) if on else "baseline"


@dataclass(frozen=True)
class Change:
    isin: str
    column: str
    stored: object
    new: object
    persisted: object


def replay(rows: Iterable[tuple], resolver: Callable[[str, Mapping, Mapping], Mapping], combo: Mapping[str, bool], columns: Sequence[str],
           regenerated: Iterable[str] = ()) -> list:
    """`rows`: (isin, stored values {column: value}). `resolver(isin, stored, combo)` -> {column: new value} of one pass. Returns the changes of the
    persisted values (COALESCE, except the `regenerated` columns), sorted by ISIN and column order."""
    regen = set(regenerated)
    out = []
    for isin, stored in sorted(rows, key=lambda r: r[0]):
        new = resolver(isin, stored, combo) or {}
        for col in columns:
            old, nv = stored.get(col), new.get(col)
            persisted = nv if col in regen else coalesce(old, nv)
            if persisted != old:
                out.append(Change(isin, col, old, nv, persisted))
    return out


def replay_all(rows: Sequence[tuple], resolver, switches: Sequence[str], columns: Sequence[str], regenerated: Iterable[str] = ()) -> dict:
    """{combination label: [Change]} for every combination of `switches` (the rows are read once by the caller and replayed per combination)."""
    rows = list(rows)
    return {combination_label(c): replay(rows, resolver, c, columns, regenerated) for c in switch_combinations(switches)}


def persisted_state(rows: Sequence[tuple], changes: Sequence[Change], columns: Sequence[str]) -> dict:
    """{(isin, column): persisted value} after applying `changes` to the stored rows."""
    state = {(isin, c): stored.get(c) for isin, stored in rows for c in columns}
    state.update({(ch.isin, ch.column): ch.persisted for ch in changes})
    return state


def versus(rows: Sequence[tuple], base: Sequence[Change], other: Sequence[Change], columns: Sequence[str]) -> list:
    """[(isin, column, base value, other value)] where two combinations persist different values."""
    a, b = persisted_state(rows, base, columns), persisted_state(rows, other, columns)
    return sorted((k[0], k[1], a[k], b[k]) for k in a if a[k] != b[k])


def to_csv(changes: Sequence[Change], extra: Optional[Mapping[str, Callable[[Change], object]]] = None) -> str:
    """One combination's changes as CSV text (LF, header first); `extra` adds named columns computed from each change."""
    extra = dict(extra or {})
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(list(CSV_FIELDS) + list(extra))
    for ch in changes:
        w.writerow([ch.isin, ch.column, ch.stored, ch.new, ch.persisted] + [fn(ch) for fn in extra.values()])
    return buf.getvalue()
