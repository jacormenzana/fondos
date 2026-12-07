"""The geographic breakdown printed on DB's monthly factsheet, reduced to the measures of the FND-0442 Geography tier (doc/decisiones/PREREG_FND-0442.md section 6),
in ONE place for its readers: the tier (classify_utils.resolve_geography_factsheet, behind GEO_FACTSHEET_TIER_ENABLED), its calibration and its replay
(scripts/audit/p1/geo_kiid_global.py) (P#11).

Source: `silver.fund_factsheet_breakdown`, section `geography` (proyecto1/harvest/p1_factsheet_sync.py); weights as printed, at most ten rows, never normalised to 100.
Country -> region and developed / emerging: classify_utils.FACTSHEET_COUNTRY_REGION / FACTSHEET_DEVELOPED_COUNTRIES (R-1); an unmapped label is UNKNOWN weight.

Measures of one edition, every share on the TOTAL printed weight (rows with a weight <= 0 are ignored):
  region_shares {region: share}     top_region / top_share  the largest mapped region (ties: alphabetical)
  em_share       emerging weight     mapped_share             mapped weight
  domicile_share Ireland + Luxembourg (the Phase 0 domicile guard: a fund of funds prints its target funds' domiciles)
An edition is INVALID when it has no positive row, a row above 100 % or a total above GEO_FACTSHEET_SUM_MAX_PCT (the framework's measure).

Pure functions plus two read-only bulk loaders (the framework's edition reader, and the stored pairs: the retention / hysteresis memory).
"""
from __future__ import annotations

from datetime import date
from typing import Iterable, Optional



def _cu():
    """classify_utils, one copy per process: the pipeline's layout first (proyecto1/ on sys.path), else the package path (as proyecto1/core/source_m1.py)."""
    try:
        from core import classify_utils as cu
    except ImportError:
        from proyecto1.core import classify_utils as cu
    return cu


# The nature groups of the tier's thresholds (PREREG section 6: equity / mixed / bonds). Any other nature has no group: the tier keeps the primary pair.
NATURE_GROUP = {"Renta Variable": "equity", "Mixtos": "mixed", "Renta Fija Flexible": "bonds", "Renta Fija Corto Plazo": "bonds"}


def geo_spec(*, sum_max: float):
    """The geography section's configuration of the framework's edition measure: regions as buckets, rows <= 0 dropped, no row above 100 %."""
    from shared.factsheet_evidence.measures import EditionSpec
    return EditionSpec(bucket=_cu().factsheet_geo_region, min_weight=0.0, sum_min=0.0, sum_max=sum_max, max_row=100.0, drop_nonpositive=True)


def edition_measures(rows: Iterable[tuple], *, sum_max: float) -> dict:
    """Measures of ONE edition from its rows [(label, weight_pct)] (module docstring). Keys: total, region_shares, top_region, top_share, em_share,
    mapped_share, domicile_share, valid, invalid_reason. Shares are 0.0 and the top region None when the total is 0."""
    from shared.factsheet_evidence.measures import measure_edition, top_bucket
    cu = _cu()
    rows = [(label, float(w or 0.0)) for label, w in rows]
    g = measure_edition(rows, geo_spec(sum_max=sum_max))
    total = g["total"]
    positive = [(label, w) for label, w in rows if w > 0.0]

    def share(pred) -> float:
        return sum(w for label, w in positive if pred(label)) / total if total > 0 else 0.0

    top_region, top_share = top_bucket(g)
    return {
        "total": total, "region_shares": {b: s for b, s in g["shares"].items() if b != "UNKNOWN"},
        "top_region": top_region, "top_share": top_share or 0.0,
        "em_share": share(lambda lab: cu.factsheet_geo_development(lab) == "EM"),
        "mapped_share": share(lambda lab: cu.factsheet_geo_development(lab) != "UNKNOWN"),
        "domicile_share": share(lambda lab: (lab or "").strip() in cu.FACTSHEET_FUND_DOMICILES),
        "valid": g["valid"], "invalid_reason": g["invalid_reason"],
    }


def load_editions(conn, isins: Optional[Iterable[str]] = None, *, n: int, sum_max: float) -> dict:
    """{isin: [measures + 'as_of' + 'data_as_of', ...]} newest first, the latest `n` geography editions of each ISIN (all ISINs when `isins` is None). One
    read-only query: the framework's edition reader (shared/factsheet_evidence/store.load_editions)."""
    from shared.factsheet_evidence.store import load_editions as _load
    out = {}
    for isin, eds in _load(conn, "geography", isins, n=n).items():
        out[isin] = [{**edition_measures(e["rows"], sum_max=sum_max), "as_of": e["as_of"], "data_as_of": e["data_as_of"]} for e in eds]
    return out


def load_stored_pairs(conn, isins: Optional[Iterable[str]] = None) -> dict:
    """{isin: (internal geography token, Geography_Source)} of the funds whose stored source is 'factsheet' (the tier's memory: retention and hysteresis).
    Read-only, one query. The token is classify_utils.geography_es_token of the stored (Geography, Development_Status)."""
    token = _cu().geography_es_token
    wanted = None if isins is None else sorted({str(i) for i in isins})
    rows = conn.execute("SELECT isin, geography, development_status, geography_source FROM silver.fund_master "
                        "WHERE geography_source = 'factsheet' AND (%s::text[] IS NULL OR isin = ANY(%s::text[]))", (wanted, wanted)).fetchall()
    return {isin: (token(geo, dev), src) for isin, geo, dev, src in rows}


def factsheet_source_allowed(conn) -> bool:
    """Whether fund_master.geography_source accepts 'factsheet' (the owner's CHECK DDL, PREREG section 9). Read-only, one catalog query."""
    rows = conn.execute("SELECT pg_get_constraintdef(c.oid) FROM pg_constraint c WHERE c.conrelid = 'silver.fund_master'::regclass AND c.contype = 'c'").fetchall()
    return any("geography_source" in d and "'factsheet'" in d for (d,) in rows)


def factsheet_params(today: Optional[date] = None) -> dict:
    """The parameters of the tier (classify_utils.resolve_geography_factsheet), read by name from shared.config: one reading for the pipeline, the replay and
    the tests. `today` dates the usability check (edition age)."""
    from shared.config import (GEO_FACTSHEET_T_REGION_BY_GROUP, GEO_FACTSHEET_T_EM_BY_GROUP, GEO_FACTSHEET_BAND, GEO_FACTSHEET_MIN_MAPPED_SHARE,
                               GEO_FACTSHEET_DOMICILE_MAX_SHARE, GEO_FACTSHEET_MAX_AGE_DAYS, GEO_FACTSHEET_RETAINED_STALE_MONTHS,
                               GEO_FACTSHEET_WRITABLE_REGIONS, GEO_FACTSHEET_MIN_EDITIONS)
    return {"t_region": dict(GEO_FACTSHEET_T_REGION_BY_GROUP), "t_em": dict(GEO_FACTSHEET_T_EM_BY_GROUP), "band": float(GEO_FACTSHEET_BAND),
            "min_mapped_share": float(GEO_FACTSHEET_MIN_MAPPED_SHARE), "domicile_max_share": float(GEO_FACTSHEET_DOMICILE_MAX_SHARE),
            "max_age_days": int(GEO_FACTSHEET_MAX_AGE_DAYS), "retained_stale_months": int(GEO_FACTSHEET_RETAINED_STALE_MONTHS),
            "writable_regions": tuple(GEO_FACTSHEET_WRITABLE_REGIONS), "min_editions": int(GEO_FACTSHEET_MIN_EDITIONS),
            "today": today or date.today()}
