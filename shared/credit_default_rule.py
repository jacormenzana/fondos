# shared/credit_default_rule.py
# -*- coding: utf-8 -*-
"""Credit option (ii) (FND-0438, owner ruling 2026-12-21): a Credit_Quality that rests on a default (credit_quality_source = 'default', evidence state DEFAULT
of NORMAS_FUENTES_EVIDENCIA.md) is not evidence of a low credit risk, so Defensiva treats it as High Yield. One predicate for the live scorer
(fund_scorer.load_fund_metrics_for_scoring) and the PIT inputs (pit_inputs.load_attributes), switch shared.config.P3_CREDIT_DEFAULT_AS_HY:

    off     nothing is read and no column is added (the behaviour before the rule)
    narrow  a default 'Investment Grade' is treated as High Yield
    full    any default value ('Investment Grade', 'Mixed', ...) is treated as High Yield

The reason is computed at load time from the STORED pair, so the PIT score cache key (a hash of the attribute frame) changes with the mode. An
attribute overlay (pit_inputs.apply_attribute_overlay) that rewrites Credit_Quality does not recompute it: run a credit overlay with the mode 'off'.
The stored attribute is never changed. The scorer acts on the reason in Defensiva only (check_hard_filters), next to the High Yield filter."""
from __future__ import annotations

MODES = ("off", "narrow", "full")
DEFAULT_SOURCE = "default"
HIGH_YIELD = "High Yield"
NARROW_VALUES = frozenset({"Investment Grade"})
REASON_PREFIX = "credit_default"
_Q_PAIRS = "SELECT isin, credit_quality, credit_quality_source FROM silver.fund_master WHERE credit_quality_source = 'default'"


def check_mode(mode) -> str:
    """The mode itself, or ValueError for anything that is not one of MODES."""
    if mode not in MODES:
        raise ValueError(f"P3_CREDIT_DEFAULT_AS_HY must be one of {MODES}, not {mode!r}")
    return mode


def default_credit_reason(credit_quality, source, mode: str) -> "str | None":
    """The exclusion reason for Defensiva of one stored (Credit_Quality, credit_quality_source) pair under `mode`, or None. Pure.
    A stored High Yield is left to the High Yield filter; a missing value is not discovered, not a default, and is not judged here."""
    check_mode(mode)
    if mode == "off" or source != DEFAULT_SOURCE or not isinstance(credit_quality, str) or not credit_quality or credit_quality == HIGH_YIELD:
        return None
    if mode == "narrow" and credit_quality not in NARROW_VALUES:
        return None
    return f"{REASON_PREFIX}: Credit_Quality '{credit_quality}' is a default (no evidence), treated as High Yield in Defensiva (credit option ii, {mode})"


def reasons_from_pairs(pairs, mode: str) -> dict:
    """{isin: reason} for an iterable of (isin, credit_quality, credit_quality_source). Pure."""
    check_mode(mode)
    out = {}
    for isin, cq, src in pairs:
        r = default_credit_reason(cq, src, mode)
        if r:
            out[isin] = r
    return out


def load_default_credit_reasons(conn, mode: str) -> dict:
    """{isin: reason} from fund_master, every fund (the caller restricts to its universe). {} with the mode 'off' (no query) or while the optional column
    credit_quality_source is absent (shared.schema_checks.optional_column_present, one [NORM-022] warning). One read-only query."""
    if check_mode(mode) == "off":
        return {}
    from shared.schema_checks import optional_column_present
    if not optional_column_present(conn, "credit_quality_source", "NORM-022", "scripts/mig/fondos/migrate_fund_master_credit_quality_source.py"):
        return {}
    return reasons_from_pairs(((r[0], r[1], r[2]) for r in conn.execute(_Q_PAIRS).fetchall()), mode)
