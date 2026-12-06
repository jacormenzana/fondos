# shared/factsheet_evidence/ground_truth.py
# -*- coding: utf-8 -*-
"""Ground truth for a factsheet tier (FND-0482; generalised from scripts/audit/p1/geo_ground_truth.py, FND-0441). Pure (R-7): no database, no files,
no git: the caller reads the populations, the commit messages and the labels, and writes the sample lists.

The discipline every attribute pilot follows (PREREG_FND-0442 section 5 is its first configuration):
  * samples are STRATIFIED (proportional allocation with largest remainder) and ordered by md5(ISIN) inside a stratum: deterministic, input order never
    matters, and an ISIN's place does not depend on its spelling;
  * they are drawn once, SEALED, in a fixed order (draw_sealed): the holdout first, then its reserve, then the development sample, each excluding what was
    drawn before from the same population, and every sample excluding the documents already seen while analysing the problem;
  * the holdout opens only after the rules are frozen: a commit message carrying the attribute's marker (holdout_unlocked); before that, reading a
    sealed ISIN raises PermissionError (assert_readable / assert_isins_readable);
  * the holdout judges a change only when the change moves enough of it: n_changed (the holdout funds whose value the change moves) must reach a
    floor before it is opened (opening_check); a holdout under the floor is topped up from the sealed reserve in md5 order (top_up), never redrawn.
"""
from __future__ import annotations

import csv
import hashlib
import io
from typing import Iterable, Mapping, Optional, Sequence

SEALED_DEFAULT = ("holdout", "reserve")


def md5_key(isin: str) -> str:
    return hashlib.md5(isin.encode("utf-8")).hexdigest()


def stratified_sample(items, n: int, exclude=frozenset()) -> list:
    """`items`: dicts with `isin` and `stratum`. Proportional allocation of `n` over the strata (largest remainder), taking inside each stratum the first
    ISINs in md5 order. Deterministic."""
    pool = [x for x in items if x["isin"] not in exclude]
    if n >= len(pool):
        return sorted(pool, key=lambda x: md5_key(x["isin"]))
    strata: dict = {}
    for x in pool:
        strata.setdefault(x["stratum"], []).append(x)
    quota = {k: n * len(v) / len(pool) for k, v in strata.items()}
    take = {k: int(q) for k, q in quota.items()}
    for k in sorted(quota, key=lambda k: (-(quota[k] - take[k]), str(k)))[: n - sum(take.values())]:
        take[k] += 1
    out = []
    for k in sorted(strata, key=str):
        out += sorted(strata[k], key=lambda x: md5_key(x["isin"]))[: take[k]]
    return sorted(out, key=lambda x: md5_key(x["isin"]))


def draw_sealed(populations: Mapping[str, list], plan: Sequence[tuple], exclude=frozenset()) -> dict:
    """{sample name: sample} drawn in `plan` order. `plan`: (name, population name, n) tuples, e.g. holdout, reserve, dev; each sample excludes `exclude`
    and every earlier sample drawn from the same population. Names are unique."""
    out: dict = {}
    taken: dict = {}
    for name, pop, n in plan:
        if name in out:
            raise ValueError(f"sample {name!r} drawn twice")
        out[name] = stratified_sample(populations[pop], n, exclude=frozenset(exclude) | taken.get(pop, frozenset()))
        taken[pop] = taken.get(pop, frozenset()) | {x["isin"] for x in out[name]}
    return out


def sample_csv(sample: Iterable[Mapping], fields: Sequence[str]) -> str:
    """The text of one sample list (LF, header first): ISIN and the stratum fields only, never document text."""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(list(fields))
    w.writerows([x[f] for f in fields] for x in sample)
    return buf.getvalue()


def digest(text: str) -> str:
    """sha256 of a sample list, as recorded in its manifest (the seal)."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def holdout_unlocked(messages: Iterable[str], marker: str) -> bool:
    """Whether a commit message carries `marker` (the rules the holdout judges are frozen)."""
    return any(marker in (m or "") for m in messages)


def assert_readable(name: str, frozen: bool, sealed: Sequence[str] = SEALED_DEFAULT) -> None:
    if name in sealed and not frozen:
        raise PermissionError(f"the {name} sample is sealed: no commit message carries the freeze marker yet")


def assert_isins_readable(isins, holdout, frozen: bool) -> None:
    sealed = set(isins) & set(holdout)
    if sealed and not frozen:
        raise PermissionError(f"{len(sealed)} of the ISINs belong to the sealed holdout")


def opening_check(holdout_isins: Iterable[str], changed_isins: Iterable[str], floor: int) -> tuple:
    """(may open, n_changed): the holdout may judge a change only when at least `floor` of its funds are moved by it."""
    n = len(set(holdout_isins) & set(changed_isins))
    return n >= floor, n


def top_up(holdout_isins: Sequence[str], reserve_isins: Sequence[str], changed_isins: Iterable[str], floor: int) -> Optional[list]:
    """The reserve ISINs to add, in md5 order, until the holdout holds `floor` changed funds: [] when it already does, None when the reserve cannot
    reach the floor (the change is then judged insufficiently testable, never by a redraw). Only changed reserve funds are added."""
    changed = set(changed_isins)
    have = len(set(holdout_isins) & changed)
    if have >= floor:
        return []
    add = [i for i in sorted(set(reserve_isins) - set(holdout_isins), key=md5_key) if i in changed][: floor - have]
    return add if have + len(add) >= floor else None
