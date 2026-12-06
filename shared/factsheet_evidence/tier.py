# shared/factsheet_evidence/tier.py
# -*- coding: utf-8 -*-
"""The factsheet tier template (FND-0482; norm NORMAS_FUENTES_EVIDENCIA.md section 3, M2). Pure (R-7): no database, no I/O.

A tier decides whether the DB factsheet may set an attribute on this pass, given the primary pair of the pass (value, source), the stored pair (the
memory: hysteresis and retention read it) and the measured editions of the attribute's section. Every attribute tier is a CONFIGURATION of this one
evaluation order (TierSpec), never a bespoke chain:

  1. structural   -- spec.structural, in order: a step that returns a result ends the evaluation (a nature without a threshold, a primary mandate
                     that the factsheet never overrides, a source outside the tier's scope);
  2. evidence     -- the latest `min_consecutive_editions` (N) editions by as_of, read statelessly. Each must be usable (spec.usable) and the rule chain
                     (step 4) must reach the same (value, source) on each: then the result of the latest edition is WRITTEN. Fewer than N usable
                     editions that agree = SHADOW (evidence only: the result is reported in `shadow`, nothing is written); usable editions that
                     disagree = DISAGREE; an unusable one among the latest N = UNUSABLE; no edition = NONE. N = 1 is a latest-edition tier;
  3. retention    -- whenever step 2 did not WRITE and the stored value came from this tier (stored_source == spec.secondary_source):
                     spec.retention(case, latest edition or None, mode) decides (keep it with a DQ WARN, or yield to a higher layer). No silent revert;
  4. rules        -- spec.rules on ONE edition, in order (threshold, hysteresis band, ...): the first result wins; none = the primary pair (case.keep);
  5. fallthrough  -- the primary pair unchanged.

A result is the pipeline triple (value, source, dq), dq = None or (check_code, dq_level, log_status, message). TierResult adds the step that decided,
the evidence mode and the shadow result, for the replay and the reports.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Callable, Mapping, Optional, Sequence

WRITE, SHADOW, DISAGREE, UNUSABLE, NONE = "write", "shadow", "disagree", "unusable", "none"


@dataclass(frozen=True)
class TierCase:
    """One fund on one pass: the primary pair, the measured editions (any order), the stored pair, the tier's parameters and the attribute's inputs
    (`ctx`: the nature, today, ...)."""
    value: object
    source: Optional[str]
    editions: Sequence[dict] = ()
    stored_value: object = None
    stored_source: Optional[str] = None
    params: Mapping = field(default_factory=dict)
    ctx: Mapping = field(default_factory=dict)

    @property
    def keep(self) -> tuple:
        """The primary pair unchanged, no DQ row."""
        return (self.value, self.source, None)


@dataclass(frozen=True)
class TierSpec:
    """An attribute tier as configuration. `structural`: steps (case) -> result | None. `usable`: (edition, params) -> bool. `retention`:
    (case, latest edition | None, evidence mode) -> result | None, or None for a tier without memory. `rules`: steps (case, edition) -> result | None."""
    name: str
    secondary_source: str
    usable: Callable[[dict, Mapping], bool]
    structural: tuple = ()
    retention: Optional[Callable[[TierCase, Optional[dict], str], Optional[tuple]]] = None
    rules: tuple = ()
    min_consecutive_editions: int = 1

    def __post_init__(self):
        if self.min_consecutive_editions < 1:
            raise ValueError("min_consecutive_editions >= 1")


@dataclass(frozen=True)
class TierResult:
    value: object
    source: Optional[str]
    dq: Optional[tuple]
    step: str                      # 'structural:<fn>' | 'retention' | 'rule:<fn>' | 'rules:none' | 'fallthrough'
    evidence: Optional[str] = None  # WRITE / SHADOW / DISAGREE / UNUSABLE / NONE (None when a structural step decided)
    shadow: Optional[tuple] = None  # SHADOW: the result the rules would write once N editions agree

    @property
    def triple(self) -> tuple:
        return (self.value, self.source, self.dq)


def _name(fn) -> str:
    return getattr(fn, "__name__", type(fn).__name__)


def _chain(spec: TierSpec, case: TierCase, edition: dict) -> tuple:
    """(result, step) of the rule chain on one usable edition."""
    for rule in spec.rules:
        r = rule(case, edition)
        if r is not None:
            return r, f"rule:{_name(rule)}"
    return case.keep, "rules:none"


def latest_editions(editions: Sequence[dict], n: int) -> list:
    """The latest `n` editions by as_of (an edition without as_of sorts last)."""
    return sorted(editions, key=lambda e: e.get("as_of") or date.min, reverse=True)[:n]


def resolve(spec: TierSpec, case: TierCase) -> TierResult:
    """Evaluate `case` under `spec` (module docstring: structural -> evidence -> retention -> rules -> fallthrough)."""
    for step in spec.structural:
        r = step(case)
        if r is not None:
            return TierResult(*r, step=f"structural:{_name(step)}")
    n = spec.min_consecutive_editions
    latest = latest_editions(case.editions, n)
    shadow = None
    if not latest:
        mode = NONE
    elif not all(spec.usable(e, case.params) for e in latest):
        mode = UNUSABLE
    else:
        chained = [_chain(spec, case, e) for e in latest]
        agree = len({(r[0], r[1]) for r, _ in chained}) == 1
        if agree and len(latest) >= n:
            (r, step) = chained[0]
            return TierResult(*r, step=step, evidence=WRITE)
        mode = SHADOW if agree else DISAGREE
        shadow = chained[0][0] if agree else None
    if spec.retention is not None and case.stored_value and case.stored_source == spec.secondary_source:
        r = spec.retention(case, latest[0] if latest else None, mode)
        if r is not None:
            return TierResult(*r, step="retention", evidence=mode, shadow=shadow)
    return TierResult(*case.keep, step="fallthrough", evidence=mode, shadow=shadow)
