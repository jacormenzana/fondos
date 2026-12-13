# proyecto1/tests/test_credit_quality_factsheet_fnd0402.py
# -*- coding: utf-8 -*-
"""FND-0402 plan v3.2 S3: the DB factsheet tier of Credit_Quality (classify_utils.resolve_credit_quality_factsheet). Pure (R-7: no pipeline.py, no DB).
Covers the plan's verification list: rules 1-3, the hysteresis, the asymmetric freshness, HY_upper on truncated editions, edition validity, the retention guard
(review 3), the evaluation order, and the owner's values of 2026-12-05 in shared.config (switch OFF)."""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[2]
for _p in (_ROOT, _ROOT / "proyecto1"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import shared.config as cfg  # noqa: E402
from core import classify_utils as cu  # noqa: E402
from shared import credit_breakdown as cb  # noqa: E402

RFC, RFF = "Renta Fija Corto Plazo", "Renta Fija Flexible"
TODAY = date(2026, 12, 5)
P = cb.factsheet_params()
BAND = dict(min_weight=-10.0, sum_min=80.0, sum_max=110.0)


def ed(hy, ig, unknown=0.0, *, data_as_of=date(2026, 9, 1), extra=()):
    """A credit edition with `hy` / `ig` / `unknown` percent (plus extra rows), measured by the production code."""
    rows = [("BB", hy), ("BBB", ig)] + ([(None, unknown)] if unknown else []) + list(extra)
    m = cb.edition_measures(rows, **BAND)
    m["data_as_of"] = data_as_of
    return m


def run(value, source, nature, edition, stored=(None, None), today=TODAY):
    return cu.resolve_credit_quality_factsheet(value, source, nature=nature, edition=edition, stored_value=stored[0], stored_source=stored[1], today=today, params=P)


def test_config_carries_the_owner_values_and_ships_on():
    assert cfg.CREDIT_QUALITY_FACTSHEET_ENABLED is True          # the owner's order of 2026-12-13
    assert P == {"t_hy": {RFC: 0.40, RFF: 0.50}, "band": 0.10, "t_ig": 0.15, "ig_min_rated_share": 0.80, "ig_window_months": 6,
                 "usable_min_rated_share": 0.50, "retained_stale_months": 12}


# ── 1. structural rules ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("value, source, nature", [
    ("Not Applicable", "not_applicable", "Renta Variable"),
    ("Investment Grade", "regulatory", "Monetario"),
    ("Not Applicable", "not_applicable", "Mixtos"),
    (None, None, "Restantes"),
])
def test_natures_without_a_threshold_keep_the_s1_pair(value, source, nature):
    assert run(value, source, nature, ed(90, 10)) == (value, source, None)


def test_a_stored_factsheet_hy_whose_nature_turns_rv_is_not_applicable():
    assert run("Not Applicable", "not_applicable", "Renta Variable", None, stored=("High Yield", "factsheet")) == ("Not Applicable", "not_applicable", None)


def test_the_same_fund_turning_monetario_is_regulatory_ig():
    assert run("Investment Grade", "regulatory", "Monetario", ed(90, 10), stored=("High Yield", "factsheet")) == ("Investment Grade", "regulatory", None)


@pytest.mark.parametrize("source", ["name", "kiid"])
def test_a_hy_mandate_is_never_lowered(source):
    assert run("High Yield", source, RFF, ed(0, 100)) == ("High Yield", source, None)


# ── 3. rule 2 and hysteresis ─────────────────────────────────────────────────────────────

def test_rule2_makes_a_silent_ig_fund_high_yield():
    v, s, dq = run("Investment Grade", "default", RFC, ed(82.3, 17.7))
    assert (v, s) == ("High Yield", "factsheet") and dq[0] == "CQ_FACTSHEET" and dq[2] == "INFO"


def test_thresholds_are_per_nature():
    assert run("Investment Grade", "default", RFC, ed(45, 55))[:2] == ("High Yield", "factsheet")   # RFC 0.40
    assert run("Mixed", "default", RFF, ed(45, 55))[:2] == ("Mixed", "factsheet")                  # RFF 0.50: mid-band


def test_a_mixed_mandate_is_raised_to_hy_by_the_factsheet():
    assert run("Mixed", "name", RFF, ed(60, 40))[:2] == ("High Yield", "factsheet")


def test_hysteresis_short_circuit_never_reaches_rule3():
    # stored (HY, factsheet), usable edition with T_hy - B <= HY_rated < T_hy: stays HY directly
    v, s, dq = run("Mixed", "default", RFF, ed(42, 58), stored=("High Yield", "factsheet"))
    assert (v, s) == ("High Yield", "factsheet") and "hysteresis" in dq[3]
    # below the band it leaves HY (rule 3 mid-band here)
    assert run("Mixed", "default", RFF, ed(39, 61), stored=("High Yield", "factsheet"))[:2] == ("Mixed", "factsheet")


def test_hysteresis_needs_a_factsheet_stored_source():
    assert run("Mixed", "default", RFF, ed(42, 58), stored=("High Yield", "name"))[:2] == ("Mixed", "factsheet")


# ── 4. rule 3 ────────────────────────────────────────────────────────────────────────────

def test_ig_confirmation_needs_both_sources():
    assert run("Investment Grade", "default", RFC, ed(5, 95))[:2] == ("Investment Grade", "factsheet")
    assert run("Mixed", "default", RFF, ed(5, 95))[:2] == ("Investment Grade", "factsheet")


@pytest.mark.parametrize("source", ["name", "kiid"])
def test_a_mixed_mandate_is_never_raised_to_ig(source):
    assert run("Mixed", source, RFF, ed(5, 95)) == ("Mixed", source, None)


def test_freshness_is_asymmetric():
    old = date(2026, 3, 1)                                         # 9 months old
    assert run("Investment Grade", "default", RFC, ed(82, 18, data_as_of=old))[:2] == ("High Yield", "factsheet")   # HY counts at any age
    assert run("Investment Grade", "default", RFC, ed(5, 95, data_as_of=old)) == ("Investment Grade", "default", None)   # IG needs <= 6 months
    assert run("Investment Grade", "default", RFC, ed(5, 95, data_as_of=date(2026, 6, 1)))[:2] == ("Investment Grade", "factsheet")   # 6 months: inside


def test_hy_upper_counts_the_truncated_tail_against_ig():
    trunc = ed(5, 85)                                              # printed sum 90: tail 10 -> HY_upper = 15/100 = 0.15, not < 0.15
    assert trunc["valid"] and trunc["HY_upper"] == pytest.approx(0.15)
    assert run("Investment Grade", "default", RFC, trunc) == ("Investment Grade", "default", None)


def test_rated_share_cap_for_ig():
    assert run("Investment Grade", "default", RFC, ed(3, 70, unknown=27)) == ("Investment Grade", "default", None)   # rated 73% < 80%


def test_mid_band_keeps_the_lineage_of_a_mandate_mixed_and_labels_a_default_one():
    assert run("Mixed", "name", RFF, ed(30, 70)) == ("Mixed", "name", None)
    assert run("Mixed", "kiid", RFF, ed(30, 70)) == ("Mixed", "kiid", None)
    assert run("Mixed", "default", RFF, ed(30, 70))[:2] == ("Mixed", "factsheet")


def test_mid_band_needs_a_usable_edition():
    assert run("Mixed", "default", RFF, ed(20, 20, unknown=60)) == ("Mixed", "default", None)    # rated 40% < 50%


def test_below_t_ig_without_confirmation_falls_back_to_s1():
    assert run("Mixed", "default", RFF, ed(10, 90, data_as_of=date(2026, 1, 1))) == ("Mixed", "default", None)


# ── edition validity ─────────────────────────────────────────────────────────────────────

def test_an_edition_summing_85_is_valid_and_one_with_a_minus_15_weight_is_not():
    assert cb.edition_measures([("BBB", 80.0), ("BB", 5.0)], **BAND)["valid"]
    bad = ed(60, 40, extra=[("A", -15.0)])
    assert not bad["valid"]
    assert run("Investment Grade", "default", RFC, bad) == ("Investment Grade", "default", None)


# ── 2. retention guard (review 3) ────────────────────────────────────────────────────────

def test_retention_on_rated_share_below_the_floor():
    v, s, dq = run("Investment Grade", "default", RFC, ed(20, 20, unknown=60), stored=("High Yield", "factsheet"))
    assert (v, s) == ("High Yield", "factsheet") and dq[0] == "CQ_FACTSHEET_RETAINED" and dq[1] == "WARN"


@pytest.mark.parametrize("edition", [None, "invalid"])
def test_retention_on_a_missing_or_invalid_edition(edition):
    e = ed(60, 40, extra=[("A", -15.0)]) if edition == "invalid" else None
    v, s, dq = run("Investment Grade", "default", RFC, e, stored=("High Yield", "factsheet"))
    assert (v, s) == ("High Yield", "factsheet") and dq[0] == "CQ_FACTSHEET_RETAINED"


def test_retention_turns_stale_after_12_months():
    stale = ed(20, 20, unknown=60, data_as_of=date(2025, 10, 1))
    assert run("Investment Grade", "default", RFC, stale, stored=("High Yield", "factsheet"))[2][0] == "CQ_FACTSHEET_RETAINED_STALE"


def test_a_mandate_wins_over_a_retained_value():
    assert run("High Yield", "name", RFF, None, stored=("Investment Grade", "factsheet")) == ("High Yield", "name", None)
    assert run("Mixed", "kiid", RFF, None, stored=("Investment Grade", "factsheet")) == ("Mixed", "kiid", None)
    assert run("Mixed", "kiid", RFF, None, stored=("High Yield", "factsheet"))[:2] == ("High Yield", "factsheet")   # raising Mixed to HY is allowed


def test_no_retention_without_a_stored_factsheet_source():
    assert run("Investment Grade", "default", RFC, None, stored=("High Yield", "name")) == ("Investment Grade", "default", None)


def test_the_pair_contract_holds_on_every_output():
    editions = [None, ed(90, 10), ed(45, 55), ed(30, 70), ed(5, 95), ed(20, 20, unknown=60), ed(60, 40, extra=[("A", -15.0)])]
    stored = [(None, None), ("High Yield", "factsheet"), ("Investment Grade", "factsheet"), ("Mixed", "factsheet"), ("High Yield", "name")]
    s1 = [("Investment Grade", "default"), ("Mixed", "default"), ("Mixed", "name"), ("High Yield", "kiid"), ("Investment Grade", "name")]
    for nat in (RFC, RFF):
        for e in editions:
            for st in stored:
                for v0, s0 in s1:
                    v, s, _ = run(v0, s0, nat, e, stored=st)
                    assert v is not None and s in cu.CQ_SOURCES and (v == "Not Applicable") == (s == "not_applicable")


# ── S4: schema, migration and writer ─────────────────────────────────────────────────────

def test_schema_and_migration_declare_the_closed_vocabulary_and_the_pair_rule():
    import re
    for rel in ("db/pg/20_silver.sql", "db/migrations/20261205_fund_master_credit_quality_source.sql"):
        sql = (_ROOT / rel).read_text(encoding="utf-8")
        found = re.search(r"credit_quality_source\s+IN\s*\(([^)]*)\)", sql)
        assert found, rel
        assert set(re.findall(r"'([a-z_]+)'", found.group(1))) == set(cu.CQ_SOURCES), rel
        assert "fund_master_credit_quality_source_pair" in sql and "'Not Applicable'" in sql, rel
    assert "Credit_Quality_Source: credit_quality_source" in (_ROOT / "db" / "pg" / "rename_map.yaml").read_text(encoding="utf-8")


def test_the_migration_script_defaults_to_a_dry_run():
    src = (_ROOT / "scripts" / "mig" / "fondos" / "migrate_fund_master_credit_quality_source.py").read_text(encoding="utf-8")
    assert '"--apply"' in src and "store_true" in src and "DRY RUN" in src


def test_the_writer_writes_both_or_neither_and_only_once_the_column_exists():
    src = (_ROOT / "proyecto1" / "core" / "fund_writer.py").read_text(encoding="utf-8")
    assert "source_column_present(conn)" in src
    assert "'ow' if _cq_has_value else 'co'" in src
