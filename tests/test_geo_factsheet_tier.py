"""FND-0442 Q2b: the DB factsheet Geography tier (classify_utils.resolve_geography_factsheet, PREREG_FND-0442 section 6), its country map and the measures of
shared/geo_breakdown.py. Pure: no database, no pipeline import (R-7)."""
import sys
from datetime import date
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent
for _p in (_ROOT, _ROOT / "proyecto1"):
    sys.path.insert(0, str(_p))

from core import classify_utils as cu  # noqa: E402
from shared import geo_breakdown as gb  # noqa: E402

TODAY = date(2026, 12, 7)
PARAMS = {"t_region": {"equity": 0.80, "mixed": 0.85, "bonds": 0.85}, "t_em": {"equity": 0.60, "mixed": 0.70, "bonds": 0.70}, "band": 0.05,
          "min_mapped_share": 0.70, "domicile_max_share": 0.50, "max_age_days": 120, "retained_stale_months": 12,
          "writable_regions": ("Europe", "North America", "Japan"), "min_editions": 2, "today": TODAY}


def ed(rows, as_of=date(2026, 11, 30), data_as_of=date(2026, 10, 31)):
    return {**gb.edition_measures(rows, sum_max=100.01), "as_of": as_of, "data_as_of": data_as_of}


def two(rows):
    return [ed(rows, as_of=date(2026, 11, 30)), ed(rows, as_of=date(2026, 10, 31))]


def tier(editions, *, value=None, source="default", nature="Renta Variable", stored=(None, None), params=PARAMS):
    return cu.resolve_geography_factsheet(value, source, nature=nature, editions=editions, stored_value=stored[0], stored_source=stored[1], params=params)


EUROPE = [("France", 30.0), ("Germany", 25.0), ("United Kingdom", 20.0), ("Switzerland", 10.0), ("Netherlands", 8.0), ("Poland", 2.0)]
US = [("United States", 92.0), ("Canada", 3.0), ("Other", 2.0)]
GLOBAL = [("United States", 55.0), ("Japan", 8.0), ("United Kingdom", 6.0), ("France", 5.0), ("China", 4.0), ("Canada", 3.0)]
EM = [("China", 25.0), ("Taiwan", 18.0), ("India", 17.0), ("Korea (Republic of)", 12.0), ("Brazil", 6.0), ("South Africa", 4.0)]
CHINA = [("China", 70.0), ("Hong Kong", 20.0), ("Taiwan", 4.0)]


# --- the map and the measures -------------------------------------------------------------------------------------------------------------------

def test_the_country_map():
    assert cu.factsheet_geo_region("United States") == "North America" and cu.factsheet_geo_region("European Union") == "Europe"
    assert cu.factsheet_geo_region("Hong Kong") == "China" and cu.factsheet_geo_region("Poland") == "Eastern Europe"
    for unmapped in ("Namibia", "Other", "Not available", "Supranational", "Global", "Cayman Islands", "Bermuda", "Jersey", None, ""):
        assert cu.factsheet_geo_region(unmapped) == "UNKNOWN" and cu.factsheet_geo_development(unmapped) == "UNKNOWN"
    assert cu.factsheet_geo_development("Hong Kong") == "DM" and cu.factsheet_geo_development("Taiwan") == "EM"
    assert set(cu.FACTSHEET_COUNTRY_REGION.values()) <= cu._EN_GEOGRAPHIES - {"Global"}
    assert cu.FACTSHEET_DEVELOPED_COUNTRIES <= set(cu.FACTSHEET_COUNTRY_REGION)


def test_tokens_of_the_stored_pair():
    assert cu.geography_es_token("Europe", "Developed") == "Europa" and cu.geography_es_token("North America", None) == "EEUU"
    assert cu.geography_es_token("Global", "Emerging") == "Emergentes" and cu.geography_es_token("Global", "Global/Mixed") == "Global"
    assert cu.geography_es_token(None, None) is None and cu.geography_es_token("Japan", "Developed") == "Japón"


def test_edition_measures_on_the_total_printed_weight():
    m = gb.edition_measures([("United States", 60.0), ("Ireland", 10.0), ("Other", 10.0), ("Brazil", 0.0), ("China", -0.07)], sum_max=100.01)
    assert m["valid"] and m["total"] == 80.0 and m["top_region"] == "North America" and m["top_share"] == 0.75
    assert m["mapped_share"] == 0.875 and m["domicile_share"] == 0.125 and m["em_share"] == 0.0
    assert gb.edition_measures([("United States", 100.5)], sum_max=100.01)["invalid_reason"] == "row_above_max"
    assert gb.edition_measures([("United States", 60.0), ("Japan", 41.0)], sum_max=100.01)["invalid_reason"] == "sum_out_of_band"
    assert gb.edition_measures([("Other", 0.0)], sum_max=100.01)["invalid_reason"] == "empty"


# --- the tier ------------------------------------------------------------------------------------------------------------------------------------

def test_two_agreeing_editions_write_a_region_with_its_info_row():
    v, s, dq = tier(two(EUROPE))
    assert (v, s) == ("Europa", "factsheet") and dq[0] == "GEO_FACTSHEET" and dq[2] == "INFO"
    assert tier(two(US))[:2] == ("EEUU", "factsheet")


def test_one_edition_is_shadow_evidence_only():
    r = cu.resolve_geography_factsheet(None, "default", nature="Renta Variable", editions=two(EUROPE)[:1], params=PARAMS, detail=True)
    assert r.triple == (None, "default", None) and r.evidence == "shadow" and r.shadow[0] == "Europa"


def test_disagreeing_editions_write_nothing():
    assert tier([ed(EUROPE, as_of=date(2026, 11, 30)), ed(US, as_of=date(2026, 10, 31))]) == (None, "default", None)


def test_emerging_global_and_the_no_label_cases():
    assert tier(two(EM))[:2] == ("Emergentes", "factsheet")
    assert tier(two(GLOBAL))[:2] == ("Global", "factsheet")
    assert tier(two(CHINA)) == (None, "default", None)                                       # a dominant region the tier cannot write
    assert tier(two([("United States", 40.0), ("Other", 30.0), ("Not available", 30.0)])) == (None, "default", None)   # mapped share below 0.70


@pytest.mark.parametrize("kwargs", [{"source": "kiid", "value": "Global"}, {"source": "mandate", "value": "Global"}, {"nature": "Monetario"},
                                    {"nature": "Alternativo"}, {"nature": "Restantes"}])
def test_structural_cases_keep_the_primary_pair(kwargs):
    value, source = kwargs.get("value"), kwargs.get("source", "default")
    assert tier(two(EUROPE), **kwargs) == (value, source, None)


def test_uncalibrated_groups_keep_the_tier_off():
    off = {**PARAMS, "t_region": {"equity": None, "mixed": None, "bonds": None}}
    assert tier(two(EUROPE), params=off) == (None, "default", None)
    v, s, dq = tier(two(EUROPE), params=off, stored=("Europa", "factsheet"))                   # a stored factsheet value is never silently reverted
    assert (v, s) == ("Europa", "factsheet") and dq[0] == "GEO_FACTSHEET_RETAINED"


def test_unusable_editions():
    dom = [("Ireland", 70.0), ("Luxembourg", 20.0), ("United States", 10.0)]
    assert tier(two(dom)) == (None, "default", None)                                           # fund domiciles, not exposure
    old = [ed(EUROPE, as_of=date(2026, 6, 30)), ed(EUROPE, as_of=date(2026, 5, 31))]
    assert tier(old) == (None, "default", None)                                                # older than 120 days


def test_retention_and_its_stale_code():
    v, s, dq = tier([], stored=("EEUU", "factsheet"))
    assert (v, s) == ("EEUU", "factsheet") and dq[:2] == ("GEO_FACTSHEET_RETAINED", "WARN")
    stale = [ed(EUROPE, as_of=date(2025, 10, 31), data_as_of=date(2025, 9, 30))]
    assert tier(stale, stored=("Europa", "factsheet"))[2][0] == "GEO_FACTSHEET_RETAINED_STALE"
    v, s, dq = tier(two([("United States", 40.0), ("Other", 60.0)]), stored=("EEUU", "factsheet"))   # usable editions, no label: retained, not reverted
    assert (v, s) == ("EEUU", "factsheet") and dq[0] == "GEO_FACTSHEET_RETAINED"


def test_hysteresis_and_no_repeated_info_row():
    near = [("France", 40.0), ("Germany", 41.0), ("United States", 19.0)]                     # Europe 0.81: below T_region 0.85 (mixed), above 0.80
    assert tier(two(near), nature="Mixtos")[:2] == ("Global", "factsheet")
    assert tier(two(near), nature="Mixtos", stored=("Europa", "factsheet")) == ("Europa", "factsheet", None)
    assert tier(two(EUROPE), stored=("Europa", "factsheet")) == ("Europa", "factsheet", None)


def test_the_switch_ships_off_and_the_thresholds_are_uncalibrated():
    import shared.config as cfg
    assert cfg.GEO_FACTSHEET_TIER_ENABLED is False
    assert set(cfg.GEO_FACTSHEET_T_REGION_BY_GROUP.values()) == {None} and set(cfg.GEO_FACTSHEET_T_EM_BY_GROUP.values()) == {None}
    p = gb.factsheet_params(TODAY)
    assert p["min_editions"] == 2 and p["min_mapped_share"] == 0.70 and p["writable_regions"] == ("Europe", "North America", "Japan")


# --- wiring (static: the pipeline is not imported, R-7) ----------------------------------------------------------------------------------------

class _Conn:
    def __init__(self, defs):
        self.defs = defs

    def execute(self, sql, params=None):
        assert "pg_constraint" in sql
        return self

    def fetchall(self):
        return [(d,) for d in self.defs]


def test_the_ddl_guard_reads_the_geography_source_check():
    before = "CHECK (((geography_source IS NULL) OR (geography_source = ANY (ARRAY['kiid'::text, 'default'::text]))))"
    after = before.replace("'default'::text", "'default'::text, 'factsheet'::text")
    assert gb.factsheet_source_allowed(_Conn([before])) is False
    assert gb.factsheet_source_allowed(_Conn([after, "CHECK ((srri >= 1))"])) is True
    assert gb.factsheet_source_allowed(_Conn(["CHECK ((credit_quality_source = ANY (ARRAY['factsheet'::text])))"])) is False


def test_the_pipeline_reads_the_switch_by_name_and_calls_the_tier_only_when_nothing_else_gave_a_value():
    src = (_ROOT / "proyecto1" / "core" / "pipeline.py").read_text(encoding="utf-8")
    assert 'getattr(_cfg_geo, "GEO_FACTSHEET_TIER_ENABLED", False)' in src
    assert "if not _geo_es_final and _geo_fs is not None:" in src
    assert src.index("_geo_from_index = bool(_geo_es_final)") < src.index("resolve_geography_factsheet(\n") < src.index("_geo_en_final = _derive_geography_en(")
    assert src.count("_geo_from_factsheet = None") == 2                                        # per fund, and at the tier slot
