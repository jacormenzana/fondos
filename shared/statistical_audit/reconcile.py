"""Function #12 (AUDITORIA_ESTADISTICA.md §4 #12): annotate the audit's per-fund findings the production alert engine already raised.

Until 2026-11-28 this module DROPPED them (reconcile_with_alerts), matching (isin, metric) on any alert row. The engine writes a row per fund
for each rule it evaluates, about nine in ten of them level OK, so an OK row hid every outlier of that fund and metric in every window (8,673
findings in one run). Owner decision E2 (FND-0467): never suppress. A finding the engine also raised (WARN or ALARM, same fund, metric,
window, nominal series) keeps its place and says so in its evidence.

Pure; no DB access.
"""
from __future__ import annotations

from typing import Callable, Mapping

ALERT_LEVELS = ("WARN", "ALARM")             # an OK row means "evaluated, nothing to report": it corroborates nothing


def isin_metric_window_key(finding: dict) -> "tuple[str, str, str] | None":
    """(isin, metric, window) of a per-fund finding on the nominal series, else None. The runner's group_key convention is
    metric|horizon-or-window|real_flag[|metric_version[|PEER:x]]; the alert engine evaluates nominal series only."""
    isin = finding.get("isin")
    parts = str(finding.get("group_key") or "").split("|")
    if not isin or len(parts) < 3 or parts[2] != "0":
        return None
    return (isin, parts[0], parts[1])


def annotate_with_alerts(findings: list, alerts: Mapping[tuple, str], key_fn: Callable[[dict], "tuple | None"] = isin_metric_window_key) -> tuple:
    """(findings, how many were annotated). `alerts`: {(isin, metric, window): level} of the CURRENT alerts. A matching finding is returned as
    a copy whose evidence ends in ` [also_alerted:<level>]`; nothing is removed and no other field changes."""
    out, annotated = [], 0
    for finding in findings:
        key = key_fn(finding)
        level = alerts.get(key) if key is not None else None
        if level is None:
            out.append(finding)
            continue
        out.append({**finding, "evidence": f"{finding.get('evidence') or ''} [also_alerted:{level}]"})
        annotated += 1
    return out, annotated
