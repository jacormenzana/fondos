# shared/factsheet_evidence/calibrate.py
# -*- coding: utf-8 -*-
"""Calibration of an M1 materiality (FND-0482; norm NORMAS_FUENTES_EVIDENCIA.md section 4: "each code has a threshold calibrated by the calibrate module;
until then it is planned and nothing is emitted"). Pure (R-7): the caller reads the primary / factsheet pairs read-only and hands over the distances.

Two calibrations, one per kind of evidence:
  * unlabelled (the M1 default): the distribution of the primary-vs-factsheet distance over the universe. A categorical attribute is 'exact' (any
    difference is a divergence) and the table reports the disagreement rate; a numeric one proposes the larger of a rounding floor and a high quantile of
    the distances (the tail beyond what the two sources' different dates and methods explain), and reports the rate that threshold would emit;
  * labelled (a sealed ground-truth set, FND-0402 / FND-0442 style): the zero-false-positive threshold -- above the largest score of a case labelled
    correct -- plus a margin.
The output is a proposal written to the decision record; the registry's `materiality` changes only in a commit that cites that record.
"""
from __future__ import annotations

import math
from typing import Iterable, Optional, Sequence

QUANTILES = (0.50, 0.75, 0.90, 0.95, 0.99)


def quantile(sorted_values: Sequence[float], q: float) -> Optional[float]:
    """Linear-interpolation quantile (numpy's default) of an ascending sequence; None when empty."""
    if not sorted_values:
        return None
    if len(sorted_values) == 1:
        return float(sorted_values[0])
    pos = q * (len(sorted_values) - 1)
    lo, hi = math.floor(pos), math.ceil(pos)
    return float(sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (pos - lo))


def distribution(distances: Iterable[Optional[float]]) -> dict:
    """{n, abstained, zero, nonzero, max, q50..q99} of the distances (None = the comparison abstained, counted apart)."""
    vals, abstained = [], 0
    for d in distances:
        if d is None:
            abstained += 1
        else:
            vals.append(float(d))
    vals.sort()
    out = {"n": len(vals), "abstained": abstained, "zero": sum(1 for v in vals if v == 0.0), "max": vals[-1] if vals else None}
    out["nonzero"] = out["n"] - out["zero"]
    for q in QUANTILES:
        out[f"q{int(q * 100)}"] = quantile(vals, q)
    return out


def rate_above(distances: Iterable[Optional[float]], threshold: float) -> tuple:
    """(count, n, share) of the non-abstaining distances strictly above `threshold`: what a materiality of `threshold` would emit."""
    vals = [float(d) for d in distances if d is not None]
    k = sum(1 for v in vals if v > threshold)
    return k, len(vals), (k / len(vals) if vals else None)


def propose_numeric(distances: Sequence[Optional[float]], *, floor: float, q: float = 0.95) -> dict:
    """The unlabelled proposal for a numeric attribute: max(floor, the q-quantile of the distances), with the count and share it would emit."""
    vals = sorted(float(d) for d in distances if d is not None)
    qv = quantile(vals, q)
    threshold = max(floor, qv) if qv is not None else floor
    k, n, share = rate_above(vals, threshold)
    return {"kind": "numeric", "threshold": threshold, "floor": floor, "quantile": q, "q_value": qv, "emitted": k, "n": n, "share": share}


def propose_exact(distances: Sequence[Optional[float]]) -> dict:
    """The proposal for a categorical attribute: materiality 'exact' (0), with the count and share of disagreements it would emit."""
    k, n, share = rate_above(distances, 0.0)
    return {"kind": "exact", "threshold": 0.0, "emitted": k, "n": n, "share": share}


def wilson_upper(k: int, n: int, z: float = 1.645) -> Optional[float]:
    """One-sided Wilson upper bound of a proportion k / n (z = 1.645: 95 %); None when n = 0."""
    if n <= 0:
        return None
    p = k / n
    den = 1 + z * z / n
    centre = p + z * z / (2 * n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return min(1.0, (centre + half) / den)


def zero_fp_threshold(correct_scores: Sequence[float], *, margin: float) -> Optional[float]:
    """The labelled proposal: the largest score among the cases labelled CORRECT (where a divergence would be a false positive) plus `margin`; None
    without labelled cases. "Not stated" labels are passed as correct (a false positive), the plan's conservative reading."""
    vals = [float(s) for s in correct_scores if s is not None]
    return max(vals) + margin if vals else None


def render(attribute: str, dist: dict, proposal: dict, *, note: str = "") -> list:
    """Markdown lines for the decision record: the distribution and the proposal of one attribute."""
    def f(v):
        return "n/a" if v is None else (f"{v:.4g}" if isinstance(v, float) else str(v))
    lines = [f"**{attribute}** ({proposal['kind']}){': ' + note if note else ''}", "",
             "| n | abstained | zero | non-zero | q50 | q75 | q90 | q95 | q99 | max | proposed materiality | would emit |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|",
             f"| {dist['n']} | {dist['abstained']} | {dist['zero']} | {dist['nonzero']} | {f(dist['q50'])} | {f(dist['q75'])} | {f(dist['q90'])} | "
             f"{f(dist['q95'])} | {f(dist['q99'])} | {f(dist['max'])} | {'exact' if proposal['kind'] == 'exact' else f(proposal['threshold'])} | "
             f"{proposal['emitted']} of {proposal['n']} ({f(None if proposal['share'] is None else round(100 * proposal['share'], 2))} %) |", ""]
    return lines
