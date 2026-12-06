# shared/factsheet_evidence/divergence.py
# -*- coding: utf-8 -*-
"""M1 cross-validation (FND-0482; norm NORMAS_FUENTES_EVIDENCIA.md sections 1, 4): the primary value of an attribute against the DB factsheet. Pure (R-7).

M1 NEVER writes the attribute. When the primary value is EVIDENCED and the factsheet gives a value, the two are compared with the attribute's distance; a
distance above the attribute's calibrated materiality is a DIVERGENCE, emitted as:
  * the current-state DQ tuple (check_code = the policy's `divergence_code`, level INFO -- unranked in DATA_QUALITY_SEVERITY, so Data_Quality_Flag, which
    fund_family_builder reads to arbitrate a family's Fund_Nature, never moves); the caller appends it to the pass's DQ issues of the ISIN;
  * one history line for the insert-only ingestion log (step SOURCE_M1): the two values, the two sources, the edition's as_of, the rule, the extractor.
A comparison within materiality writes no DQ row (the table holds what is wrong NOW) and one `<PREFIX>_SRC_CONVERGED` history line.

ingestion_log is THE divergence history (owner ruling 2026-12-06, FND-0484 log 3586: no DDL on control.audit_finding). Every message is one structured
record, `[<CODE>] k=v k=v ...` (the DQ message carries the `[<ISIN>] ` prefix before it): fixed keys RECORD_KEYS, each value JSON-encoded (a string quoted,
a number bare, null for none), so `parse_record` reads any line back into a dict without guessing (audited traceability). RECORD_VERSION is bumped when
the keys change.

Emission is gated by the registry (source_policy.m1_may_emit): a policy whose M1 is planned, dormant behind a switch that is OFF, forbidden or not a
defect, or whose materiality is not calibrated, emits nothing. The level comes from the registry and can only be INFO.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date
from typing import Callable, Mapping, Optional

from shared import source_policy as sp

SKIPPED, CONVERGED, DIVERGED = "skipped", "converged", "diverged"
LOG_STEP = "SOURCE_M1"
RECORD_VERSION = 1
RECORD_KEYS = ("v", "isin", "attribute", "outcome", "primary", "primary_source", "secondary", "secondary_source", "as_of", "distance", "materiality",
               "rule", "extractor")
_KV_RE = re.compile(r'([a-z_]+)=("(?:[^"\\]|\\.)*"|[^\s"]+)')
_CODE_RE = re.compile(r"\[([A-Z][A-Z0-9_]*)\]")


@dataclass(frozen=True)
class Judgement:
    """The M1 outcome for one (ISIN, attribute). `outcome`: skipped (with `reason`), converged or diverged; `distance` and `materiality` are set
    for converged / diverged."""
    isin: str
    attribute: str
    outcome: str
    reason: Optional[str] = None
    primary_value: object = None
    primary_source: Optional[str] = None
    secondary_value: object = None
    secondary_source: str = "factsheet_db"
    as_of: Optional[date] = None
    rule: Optional[str] = None
    extractor_version: Optional[str] = None
    distance: Optional[float] = None
    materiality: Optional[float] = None

    @property
    def code(self) -> Optional[str]:
        return sp.policy(self.attribute).divergence_code


def exact_distance(primary, secondary) -> float:
    """The distance of a categorical attribute: 0 when equal (case and surrounding blanks ignored), else 1. Materiality 'exact' = 0."""
    return 0.0 if str(primary).strip().upper() == str(secondary).strip().upper() else 1.0


def judge(isin: str, attribute: str, *, primary_value, primary_source: Optional[str], primary_state: str, secondary_value,
          distance: Callable[[object, object], Optional[float]], materiality: Optional[float], as_of: Optional[date] = None,
          rule: Optional[str] = None, extractor_version: Optional[str] = None) -> Judgement:
    """Compare one primary value with the factsheet's. Skipped (no emission) when the primary is not EVIDENCED (M1 validates evidence; a DEFAULT or a
    NOT_DISCOVERED value is M2's business), when a side is missing, when the materiality is not calibrated, or when the distance abstains (None)."""
    base = dict(isin=isin, attribute=attribute, primary_value=primary_value, primary_source=primary_source, secondary_value=secondary_value,
                as_of=as_of, rule=rule, extractor_version=extractor_version)
    sp.policy(attribute)                                           # KeyError for an attribute the norm does not cover
    if primary_state != sp.EVIDENCED:
        return Judgement(outcome=SKIPPED, reason=f"primary_{primary_state.lower()}", **base)
    if primary_value is None or secondary_value is None:
        return Judgement(outcome=SKIPPED, reason="no_primary" if primary_value is None else "no_secondary", **base)
    if materiality is None:
        return Judgement(outcome=SKIPPED, reason="materiality_uncalibrated", **base)
    d = distance(primary_value, secondary_value)
    if d is None:
        return Judgement(outcome=SKIPPED, reason="distance_abstains", **base)
    return Judgement(outcome=DIVERGED if d > materiality else CONVERGED, distance=float(d), materiality=float(materiality), **base)


def _jv(v) -> str:
    """One value of a record: JSON (a date as its ISO string; anything else JSON cannot encode, as its str)."""
    if isinstance(v, date):
        v = v.isoformat()
    return json.dumps(v, ensure_ascii=False, default=str)


def _describe(j: Judgement) -> str:
    """The key=value body of a record, keys in RECORD_KEYS order."""
    vals = (RECORD_VERSION, j.isin, j.attribute, j.outcome, j.primary_value, j.primary_source, j.secondary_value, j.secondary_source, j.as_of,
            j.distance, j.materiality, j.rule, j.extractor_version)
    return " ".join(f"{k}={_jv(v)}" for k, v in zip(RECORD_KEYS, vals))


def parse_record(message: str) -> dict:
    """The dict of one SOURCE_M1 log message or M1 DQ message: `code` (the last bracketed code before the body) plus every RECORD_KEYS key.
    ValueError when the message is not a complete record of a known version."""
    head, sep, _ = message.partition(" v=")
    codes = _CODE_RE.findall(head)
    if not sep or not codes:
        raise ValueError(f"not an M1 record: {message[:80]!r}")
    out = {"code": codes[-1]}
    for k, v in _KV_RE.findall(message[len(head) + 1:]):
        out[k] = json.loads(v)
    missing = [k for k in RECORD_KEYS if k not in out]
    if missing or out["v"] != RECORD_VERSION:
        raise ValueError(f"incomplete or unknown M1 record (missing {missing}, v={out.get('v')!r})")
    return out


def dq_issue(j: Judgement) -> Optional[tuple]:
    """The pipeline DQ tuple (check_code, dq_level, log_status, message) of a divergence, None otherwise. Level INFO from the registry, never WARN."""
    if j.outcome != DIVERGED:
        return None
    p = sp.policy(j.attribute)
    if not p.divergence_code or p.divergence_level != sp.DIVERGENCE_LEVEL:
        raise ValueError(f"{j.attribute}: no INFO divergence code in the registry")
    return (p.divergence_code, p.divergence_level, p.divergence_level, f"[{j.isin}] [{p.divergence_code}] {_describe(j)}")


def converged_code(attribute: str) -> Optional[str]:
    """`<PREFIX>_SRC_CONVERGED` for the policy's `<PREFIX>_SRC_DIVERGENCE`, None when the policy has no code."""
    code = sp.policy(attribute).divergence_code
    return code.replace("_SRC_DIVERGENCE", "_SRC_CONVERGED") if code else None


def log_row(j: Judgement) -> Optional[tuple]:
    """(isin, step, status, message) for the insert-only ingestion log: the history of a divergence or of a convergence; None for a skip."""
    if j.outcome == SKIPPED:
        return None
    code = sp.policy(j.attribute).divergence_code if j.outcome == DIVERGED else converged_code(j.attribute)
    return (j.isin, LOG_STEP, sp.DIVERGENCE_LEVEL, f"[{code}] {_describe(j)}")


def emitted(judgements, switches: Optional[Mapping[str, bool]] = None) -> tuple:
    """(dq_issues, log_rows) of the judgements whose policy may emit (source_policy.m1_may_emit with `switches`); the rest emit nothing."""
    issues, logs = [], []
    for j in judgements:
        if not sp.m1_may_emit(j.attribute, switches):
            continue
        dq = dq_issue(j)
        if dq:
            issues.append(dq)
        row = log_row(j)
        if row:
            logs.append(row)
    return issues, logs
