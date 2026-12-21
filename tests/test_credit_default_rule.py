# -*- coding: utf-8 -*-
"""Pure tests of credit option (ii) (FND-0438, owner ruling 2026-12-21: shared/credit_default_rule.py) and of its place in the scorer's hard filters.
No DB, no network (R-7): the loader runs on a fake connection."""
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import shared.config as cfg  # noqa: E402
from shared import credit_default_rule as cdr  # noqa: E402

IG, MX, HY = "Investment Grade", "Mixed", "High Yield"


def test_the_shipped_mode_is_valid_and_narrow_is_the_provisional_default():
    assert cdr.check_mode(cfg.P3_CREDIT_DEFAULT_AS_HY) == "narrow"


@pytest.mark.parametrize("bad", ["Narrow", "on", "", None, True, "ful"])
def test_an_unknown_mode_raises(bad):
    with pytest.raises(ValueError):
        cdr.check_mode(bad)
    with pytest.raises(ValueError):
        cdr.default_credit_reason(IG, "default", bad)


@pytest.mark.parametrize("cq, src, mode, hit", [
    (IG, "default", "narrow", True), (MX, "default", "narrow", False), (HY, "default", "narrow", False),
    (IG, "default", "full", True), (MX, "default", "full", True), (HY, "default", "full", False),      # a stored High Yield is the HY filter's, not this rule's
    (IG, "default", "off", False), (MX, "default", "off", False),
    (IG, "kiid", "full", False), (IG, "name", "full", False), (IG, "factsheet", "full", False), (IG, "regulatory", "full", False),
    (IG, None, "full", False), (None, "default", "full", False), ("", "default", "full", False),
])
def test_the_predicate(cq, src, mode, hit):
    r = cdr.default_credit_reason(cq, src, mode)
    assert (r is not None) == hit
    if hit:
        assert r.startswith("credit_default: ") and f"'{cq}'" in r and mode in r


def test_reasons_from_pairs_keeps_only_hits():
    pairs = [("A", IG, "default"), ("B", MX, "default"), ("C", IG, "kiid"), ("D", HY, "default")]
    assert set(cdr.reasons_from_pairs(pairs, "narrow")) == {"A"}
    assert set(cdr.reasons_from_pairs(pairs, "full")) == {"A", "B"}
    assert cdr.reasons_from_pairs(pairs, "off") == {}


class _Conn:
    def __init__(self, rows):
        self.rows, self.queries = rows, []

    def execute(self, q, params=None):
        self.queries.append(q)
        rows = self.rows

        class _C:
            def fetchall(self_inner):
                return rows
        return _C()


def test_loader_off_runs_no_query():
    c = _Conn([("A", IG, "default")])
    assert cdr.load_default_credit_reasons(c, "off") == {}
    assert c.queries == []


def test_loader_reads_the_stored_pairs(monkeypatch):
    import shared.schema_checks as sc
    monkeypatch.setattr(sc, "optional_column_present", lambda *a, **k: True)
    c = _Conn([("A", IG, "default"), ("B", MX, "default")])
    assert set(cdr.load_default_credit_reasons(c, "narrow")) == {"A"}
    assert len(c.queries) == 1 and "credit_quality_source" in c.queries[0]


def test_loader_without_the_column_returns_nothing(monkeypatch):
    import shared.schema_checks as sc
    monkeypatch.setattr(sc, "optional_column_present", lambda *a, **k: False)
    c = _Conn([("A", IG, "default")])
    assert cdr.load_default_credit_reasons(c, "full") == {}
    assert c.queries == []


# ── its place in the scorer ─────────────────────────────────────────────────────────────────────────
def _row(**kw):
    base = {"max_dd": -0.02, "return_ann_real": 0.03, "Fund_Nature": "Renta Fija Corto Plazo", "Credit_Quality": IG, "srri_nav": 2}
    base.update(kw)
    return pd.Series(base)


def _scorer(monkeypatch, mode):
    from proyecto3.src import fund_scorer as fs
    monkeypatch.setattr(fs._shared_config, "P3_CREDIT_DEFAULT_AS_HY", mode)
    return fs


def test_scorer_excludes_in_defensiva_only(monkeypatch):
    fs = _scorer(monkeypatch, "narrow")
    reason = cdr.default_credit_reason(IG, "default", "narrow")
    assert fs.check_hard_filters(_row(credit_default_reason=reason), "Defensiva") == reason
    assert fs.check_hard_filters(_row(credit_default_reason=reason), "Equilibrada") is None
    assert fs.check_hard_filters(_row(credit_default_reason=reason), "Dinamica") is None


def test_scorer_absent_or_none_never_excludes(monkeypatch):
    fs = _scorer(monkeypatch, "full")
    assert fs.check_hard_filters(_row(), "Defensiva") is None                         # the column is absent (frame loaded with the mode 'off')
    assert fs.check_hard_filters(_row(credit_default_reason=None), "Defensiva") is None


def test_scorer_off_ignores_a_stale_column(monkeypatch):
    fs = _scorer(monkeypatch, "off")
    reason = cdr.default_credit_reason(IG, "default", "narrow")
    assert fs.check_hard_filters(_row(credit_default_reason=reason), "Defensiva") is None


def test_stored_high_yield_keeps_its_own_reason(monkeypatch):
    fs = _scorer(monkeypatch, "full")
    assert fs.check_hard_filters(_row(Credit_Quality=HY), "Defensiva") == "Credit_Quality=High Yield excluido de Defensiva"
