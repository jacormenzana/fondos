# proyecto1/core/source_m1.py
# -*- coding: utf-8 -*-
"""FND-0484: the M1 cross-checks of the selection attributes against the DB monthly factsheet, built on the FND-0482 framework
(shared/factsheet_evidence; norm doc/reglas/NORMAS_FUENTES_EVIDENCIA.md sections 1, 4, 8). M1 never writes an attribute: it emits INFO divergence rows.

Slice 1, the FX trio (owner order: Fund_Currency, Hedging_Policy, Asset_Currency), behind FACTSHEET_M1_FX_ENABLED (ships OFF):
  * Fund_Currency  vs the profile's class currency (`currency`), exact. It replaced the sync's aggregate NORM-021 count for this pair (retired 2026-12-07).
  * Hedging_Policy vs the hedge marker of the class's OWN rows in the factsheet's class table (classify_utils.factsheet_hedge_marker). Only a marker
    that is present is evidence: 'HEDGED' against a primary 'Unhedged' diverges; a missing or ambiguous marker abstains (a class name often omits the
    H, so absence is not evidence of an unhedged class -- the same reading as EXC-HDG-KEEP, which stays untouched).
  * Asset_Currency vs the currency breakdown (exposure, as printed). Semantics UNDECIDED (norm section 1): measured first, threshold after. Distance:
    a declared currency X -> 1 - share(X); 'MCY' (no dominant currency) -> the largest known share. Abstains on an unusable edition or when the mapped
    currencies cover less than ACY_MIN_KNOWN_SHARE of the printed total.

The primary value M1 validates is the one the pass re-derives from its primary signals (KIID text, name): EVIDENCED when that derivation gives the
final value; a value no primary signal of this pass reproduces (a default, a propagation, a held value) is not M1's business (norm section 5, the
operational rule without a *_source column). Pure (R-7) except `load_fx_context`, the one bulk reader, claimed in shared/source_policy.py.
Slice 3, SRRI vs the profile's risk_level, behind FACTSHEET_M1_SRRI_ENABLED (ships OFF): steps on the 1-7 scale, judged only on a PRIIPs KID (the
factsheet prints the PRIIPs SRI; a UCITS SRRI is another scale) and only when this pass extracted the value (srri_state).
Slice 4, Ongoing_Charge vs the profile's ogc_pct, behind FACTSHEET_M1_OGC_ENABLED (ships OFF): relative gap |a - b| / max(a, b) on the ratio scale, judged
only on a PRIIPs KID (a UCITS OCF is an older document) and only when this pass resolved the value (cost_scale.resolve_ongoing_charge source not 'none').
Slice 5, Fund_Nature vs the asset breakdown, behind FACTSHEET_M1_NATURE_ENABLED (ships OFF): the equity share of the edition's KNOWN assets (equity, bonds,
cash; derivatives, funds and other rows carry no class). Renta Variable is judged on 1 - share, the fixed-income natures (RF Flexible, RF Corto Plazo,
Monetario) on the share; Mixtos, Alternativo, Estructurado and Restantes abstain (a breakdown cannot refute them). EVIDENCED only when the classifier's
documentary vote (resolve_nature_evidence's primary: name-dominant, KIID, name) gives the final nature's coarse class. Never a value: M2 is forbidden.
Slice 6, One_Off_Fees (the entry fee) vs DB's applied entry fee (silver.fund_distributor_terms.entry_applied_pct), behind FACTSHEET_M1_FEE_ENABLED (ships
OFF): the KID prints a MAXIMUM and DB charges at most that, so only an applied fee ABOVE the maximum contradicts it (one-sided excess in percentage points;
DB applies 0 % on almost every class). Judged only on a PRIIPs KID and only when this pass extracted the entry fee. The factsheet prints no exit fee.
Slice 7, Sector_Focus vs the sector breakdown, behind FACTSHEET_M1_SECTOR_ENABLED (ships OFF): the largest share, among the GICS sectors of the edition, of a
sector OUTSIDE the declared focus's sectors (a dominant foreign sector contradicts the focus; a thematic fund spread over several sectors does not). Renta
Variable only (a bond fund's sector breakdown is not GICS), and only when the documentary chain (fund_characterizer.documentary_focus) gives the final value.
Slice 10, Geography (the development axis) vs the geography breakdown's Emerging share, behind FACTSHEET_M1_GEO_ENABLED (ships OFF; owner ruling FND-0442
log 3643: the Emerging-share signal is never written, it is an INFO cross-check only). A pass's (Geography, Development_Status) pair that is NOT emerging
(Global / Europe / North America / Japan with Global/Mixed or Developed: the false-positive candidates of the FND-0442 calibration) diverges when the
latest usable edition's Emerging share reaches the nature group's T_em (FACTSHEET_M1_GEO_T_EM_BY_GROUP: equity 0.344, bonds 0.9816, mixed none = silent); the
distance is em_share / T_em, so the registry's materiality is 1.0 for every group. A stored Emerging pair, Asia-Pacific and any other region abstain
(no calibrated threshold in that direction). EVIDENCED only when a primary signal of this pass reproduces the Geography (derive_geography_source:
kiid / name / mandate / index); 'default', 'unreproduced' and a factsheet-held value are not judged.
"""
from __future__ import annotations

from datetime import date
from typing import Optional

from shared import source_policy as sp
from shared.factsheet_evidence import divergence as dv
from shared.factsheet_evidence import measures as ms
from shared.factsheet_evidence.store import load_editions

try:                                   # the pipeline's layout first (proyecto1/ on sys.path): one copy of classify_utils per process
    from core.classify_utils import (_acy_usable, _geo_usable, acy_factsheet_coherent, factsheet_currency_iso, factsheet_hedge_marker, pick_acy_edition_class,
                                     resolve_credit_quality_factsheet)
except ImportError:
    from proyecto1.core.classify_utils import (_acy_usable, _geo_usable, acy_factsheet_coherent, factsheet_currency_iso, factsheet_hedge_marker, pick_acy_edition_class,
                                               resolve_credit_quality_factsheet)

FX_SWITCH = "FACTSHEET_M1_FX_ENABLED"
CQ_SWITCH = "FACTSHEET_M1_CQ_ENABLED"
SRRI_SWITCH = "FACTSHEET_M1_SRRI_ENABLED"
SRRI_SAME_SCALE = "PRIIPS_KID"
OGC_SWITCH = "FACTSHEET_M1_OGC_ENABLED"
OGC_SAME_DOCUMENT = "PRIIPS_KID"
NATURE_SWITCH = "FACTSHEET_M1_NATURE_ENABLED"
FEE_SWITCH = "FACTSHEET_M1_FEE_ENABLED"
FEE_SAME_DOCUMENT = "PRIIPS_KID"
SECTOR_SWITCH = "FACTSHEET_M1_SECTOR_ENABLED"
SECTOR_MIN_KNOWN_SHARE = 0.50                  # the sector edition must give a GICS sector to at least half of its printed total
SECTOR_NATURES = frozenset({"Renta Variable"})
IFOCUS_SWITCH = "FACTSHEET_M1_IFOCUS_ENABLED"
ACCESS_SWITCH = "FACTSHEET_M1_ACCESS_ENABLED"
GEO_SWITCH = "FACTSHEET_M1_GEO_ENABLED"
GEO_PRIMARY_SOURCES = frozenset({"kiid", "name", "mandate", "index"})   # classify_utils.derive_geography_source: a signal of this pass gives the value
GEO_NOT_EMERGING_GEOGRAPHY = frozenset({"Global", "Europe", "North America", "Japan"})   # the pairs the FND-0442 T_em calibration judged as non-emerging
GEO_NOT_EMERGING_DEVELOPMENT = frozenset({"Global/Mixed", "Developed"})
IFOCUS_EXCEPTION = "EXC-IFOC-BROAD"             # the registered exception that lets M1 judge the no-theme default 'Broad' (owner, log 3610)
NATURE_MIN_KNOWN_SHARE = 0.50                  # the asset edition must give a class to at least half of its printed total
FX_ATTRIBUTES = ("Fund_Currency", "Hedging_Policy", "Asset_Currency")
ACY_MIN_KNOWN_SHARE = 0.50                     # the currency edition must map at least half of its printed total to ISO codes
NO_MARKER = "NO_MARKER"


def _currency_bucket(label: Optional[str]) -> str:
    return factsheet_currency_iso(label) or "UNKNOWN"


# Same validity as the credit breakdown (owner-approved 80-110 % band, FND-0402 review 3), plus the framework's per-row ceiling (the measured
# 2,339.92 % edition) and no non-positive rows (a currency share is never negative: 143 such rows in 2026-12).
CURRENCY_SPEC = ms.EditionSpec(bucket=_currency_bucket, min_weight=0.0, sum_min=80.0, sum_max=110.0, max_row=100.0, drop_nonpositive=True)


def _norm(v) -> Optional[str]:
    s = str(v).strip().upper() if v is not None else ""
    return s or None


def primary_state(final, derived) -> str:
    """EVIDENCED when this pass's primary derivation gives the final value; NOT_DISCOVERED for a NULL final value; else UNREPRODUCED."""
    if _norm(final) is None:
        return sp.NOT_DISCOVERED
    return sp.EVIDENCED if _norm(derived) is not None and _norm(derived) == _norm(final) else sp.UNREPRODUCED


def hedging_distance(primary, marker) -> Optional[float]:
    """0 / 1 against a PRESENT 'HEDGED' marker; None (abstain) for a missing or ambiguous marker."""
    if marker != "HEDGED":
        return None
    return 0.0 if _norm(primary) == "HEDGED" else 1.0


def asset_currency_distance(primary, edition: Optional[dict]) -> Optional[float]:
    """1 - share(X) for a declared currency X; the largest known share for 'MCY'; None when the edition is unusable or mostly unmapped."""
    if not edition or not edition.get("valid"):
        return None
    shares = edition.get("shares") or {}
    known = sum(s for b, s in shares.items() if b != "UNKNOWN")
    if known < ACY_MIN_KNOWN_SHARE:
        return None
    p = _norm(primary)
    if p == "MCY":
        return ms.top_bucket(edition)[1]
    return 1.0 - shares.get(p, 0.0)


def _edition_summary(edition: Optional[dict]) -> Optional[str]:
    if not edition:
        return None
    if not edition.get("valid"):
        return f"invalid edition ({edition.get('invalid_reason')})"
    top = sorted(((b, s) for b, s in (edition.get("shares") or {}).items()), key=lambda kv: (-kv[1], kv[0]))[:3]
    return ", ".join(f"{b} {s:.0%}" for b, s in top)


def fx_judgements(isin: str, *, final: dict, derived: dict, profile: Optional[dict], own_names, currency_edition: Optional[dict],
                  primary_sources: Optional[dict] = None) -> list:
    """The three FX judgements of one ISIN. `final` / `derived` = {attribute: value} (the pass's final value, its primary re-derivation);
    `profile` = {as_of, currency, parser_version} of the latest factsheet profile (None: no factsheet); `own_names` = the own class-table rows' names
    (None: no stored text); `currency_edition` = the latest currency edition measured with CURRENCY_SPEC plus 'as_of'. Pure."""
    src = primary_sources or {}
    as_of = (profile or {}).get("as_of")
    ext = (profile or {}).get("parser_version")
    out = []

    a = "Fund_Currency"
    out.append(dv.judge(isin, a, primary_value=final.get(a), primary_source=src.get(a, "kiid_text|fund_name"),
                        primary_state=primary_state(final.get(a), derived.get(a)), secondary_value=(profile or {}).get("currency"),
                        distance=dv.exact_distance, materiality=sp.materiality_threshold(a), as_of=as_of, rule="exact", extractor_version=ext))

    a = "Hedging_Policy"
    marker = None if own_names is None else (factsheet_hedge_marker(own_names) or NO_MARKER)
    out.append(dv.judge(isin, a, primary_value=final.get(a), primary_source=src.get(a, "kiid_text|fund_name"),
                        primary_state=primary_state(final.get(a), derived.get(a)), secondary_value=marker, distance=hedging_distance,
                        materiality=sp.materiality_threshold(a), as_of=as_of, rule="own-class hedge marker", extractor_version=ext))

    a = "Asset_Currency"
    d = asset_currency_distance(final.get(a), currency_edition)
    out.append(dv.judge(isin, a, primary_value=final.get(a), primary_source=src.get(a, "kiid_text|fund_name"),
                        primary_state=primary_state(final.get(a), derived.get(a)),
                        secondary_value=_edition_summary(currency_edition), distance=lambda *_: d, materiality=sp.materiality_threshold(a),
                        as_of=(currency_edition or {}).get("as_of", as_of), rule="1 - share(declared) | top share (MCY)", extractor_version=ext))
    return out


# ── slice 2: Credit_Quality (FACTSHEET_M1_CQ_ENABLED, ships OFF) ─────────────────────────────────────────────────────────────────────────────
# The factsheet's own reading of a credit edition is the ported FND-0402 tier run with no memory and no evidence (a 'default' Investment Grade input): rule 2
# (HY_rated >= T_hy) -> High Yield, rule 3 -> Investment Grade or the Mixed mid-band; anything else (no usable edition, IG not confirmed, a nature without a
# threshold) is no reading, so M1 abstains. The distance is the step count on the ordinal scale IG < Mixed < High Yield.
_CQ_ORDER = {"Investment Grade": 0, "Mixed": 1, "High Yield": 2}


def credit_reading(edition: Optional[dict], nature: Optional[str], params: dict, today: Optional[date]) -> Optional[str]:
    """What the credit edition alone says (the tier without memory); None when it says nothing usable. Pure."""
    v, src, _ = resolve_credit_quality_factsheet("Investment Grade", "default", nature=nature, edition=edition, stored_value=None, stored_source=None,
                                                 today=today, params=params)
    return v if src == "factsheet" else None


def credit_distance(primary, reading) -> Optional[float]:
    """Steps between two credit classes on IG < Mixed < High Yield (0, 1, 2); None for a value off the scale."""
    if primary not in _CQ_ORDER or reading not in _CQ_ORDER:
        return None
    return float(abs(_CQ_ORDER[primary] - _CQ_ORDER[reading]))


def cq_judgement(isin: str, *, value, source: Optional[str], nature: Optional[str], edition: Optional[dict], params: dict,
                 today: Optional[date]):
    """The Credit_Quality M1 judgement of one fund from this pass's final pair (value, credit_quality_source literal). The state is the literal's (norm
    section 2): 'kiid' / 'name' are EVIDENCED and judged; 'default' and a held 'factsheet' value are not (M2 / EXC-CQ-PRUDENTIAL business). Pure."""
    try:
        state = sp.state_of_stored("credit_quality_source", source)
    except KeyError:
        state = sp.UNREPRODUCED
    reading = credit_reading(edition, nature, params, today) if state == sp.EVIDENCED else None
    return dv.judge(isin, "Credit_Quality", primary_value=value, primary_source=source, primary_state=state,
                    secondary_value=reading if reading is not None else (None if not edition else "no usable reading"),
                    distance=lambda p, r: credit_distance(p, r), materiality=sp.materiality_threshold("Credit_Quality"),
                    as_of=(edition or {}).get("as_of"), rule="tier reading without memory, ordinal steps",
                    extractor_version=None)


# ── slice 3: SRRI (FACTSHEET_M1_SRRI_ENABLED, ships OFF) ─────────────────────────────────────────────────────────────────────────────────
_SRRI_STATE = {"MATCH": sp.EVIDENCED, "TEXT_ONLY": sp.EVIDENCED, "VISUAL_ONLY": sp.EVIDENCED, "CONFLICT": sp.INDETERMINATE,
               "NOT_AVAILABLE": sp.NOT_DISCOVERED}


def _int(v) -> Optional[int]:
    try:
        return int(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def srri_state(final, extracted, validation_status: Optional[str]) -> str:
    """The evidence state of this pass's SRRI: EVIDENCED when the pass extracted it (MATCH / TEXT_ONLY / VISUAL_ONLY) and the extraction is the final
    value; CONFLICT (visual and textual readings disagree) is INDETERMINATE; no value is NOT_DISCOVERED; anything else UNREPRODUCED."""
    if _int(final) is None:
        return sp.NOT_DISCOVERED
    state = _SRRI_STATE.get(validation_status or "", sp.UNREPRODUCED)
    if state == sp.EVIDENCED and _int(extracted) != _int(final):
        return sp.UNREPRODUCED
    return state


def srri_distance(kid_format: Optional[str]):
    """Steps between two risk indicators on the 1-7 scale; abstains (None) unless the KID is a PRIIPs KID, the factsheet's scale."""
    def distance(primary, secondary) -> Optional[float]:
        a, b = _int(primary), _int(secondary)
        if kid_format != SRRI_SAME_SCALE or a is None or b is None:
            return None
        return float(abs(a - b))
    return distance


def srri_judgement(isin: str, *, final, extracted, validation_status: Optional[str], kid_format: Optional[str], profile: Optional[dict]):
    """The SRRI M1 judgement of one fund: this pass's final SRRI against the latest factsheet profile's risk_level. Pure."""
    prof = profile or {}
    return dv.judge(isin, "SRRI", primary_value=_int(final), primary_source="kiid_text", primary_state=srri_state(final, extracted, validation_status),
                    secondary_value=_int(prof.get("risk_level")), distance=srri_distance(kid_format), materiality=sp.materiality_threshold("SRRI"),
                    as_of=prof.get("as_of"), rule=f"SRI steps, same scale only ({kid_format or 'unknown format'})",
                    extractor_version=prof.get("parser_version"))


# ── slice 4: Ongoing_Charge (FACTSHEET_M1_OGC_ENABLED, ships OFF) ────────────────────────────────────────────────────────────────────────
def _ratio(v) -> Optional[float]:
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def ogc_state(value, source: Optional[str]) -> str:
    """The evidence state of this pass's ongoing charge: EVIDENCED when cost_scale.resolve_ongoing_charge gave a value from a named candidate; no clean
    candidate (source 'none', the stored value kept by COALESCE) is NOT_DISCOVERED for this pass."""
    if _ratio(value) is None or source in (None, "none"):
        return sp.NOT_DISCOVERED
    return sp.EVIDENCED


def ogc_distance(kid_format: Optional[str]):
    """The relative gap |a - b| / max(a, b) of two ratios (0 when both are 0); abstains (None) unless the KID is a PRIIPs KID, or on a negative value."""
    def distance(primary, secondary) -> Optional[float]:
        a, b = _ratio(primary), _ratio(secondary)
        if kid_format != OGC_SAME_DOCUMENT or a is None or b is None or a < 0 or b < 0:
            return None
        top = max(a, b)
        return 0.0 if top == 0 else abs(a - b) / top
    return distance


def ogc_judgement(isin: str, *, value, source: Optional[str], kid_format: Optional[str], profile: Optional[dict]):
    """The Ongoing_Charge M1 judgement of one fund: this pass's resolved ratio against the latest factsheet profile's ogc_pct (percent -> ratio). Pure."""
    prof = profile or {}
    pct = _ratio(prof.get("ogc_pct"))
    r = _ratio(value)
    return dv.judge(isin, "Ongoing_Charge", primary_value=None if r is None else round(r, 8), primary_source=f"kid:{source}", primary_state=ogc_state(value, source),
                    secondary_value=None if pct is None else round(pct / 100.0, 8), distance=ogc_distance(kid_format),
                    materiality=sp.materiality_threshold("Ongoing_Charge"), as_of=prof.get("ogc_date") or prof.get("as_of"),
                    rule=f"relative gap, ratio vs ogc_pct/100, PRIIPs KID only ({kid_format or 'unknown format'})",
                    extractor_version=prof.get("parser_version"))


# ── slice 5: Fund_Nature (FACTSHEET_M1_NATURE_ENABLED, ships OFF) ──────────────────────────────────────────────────────────────────────
_NATURE_COARSE = {"Renta Variable": "EQUITY", "Renta Fija Flexible": "FIXED_INCOME", "Renta Fija Corto Plazo": "FIXED_INCOME", "Monetario": "FIXED_INCOME"}
_ASSET_EQUITY = frozenset({"Common Stock", "Preferred Stock", "Equity", "Equity (Other)", "Warrants", "Rights"})
_ASSET_BOND = frozenset({"Debt (Other)", "Corporate Bond", "Government Bonds", "Asset-Backed Securities", "Mortgage-Backed Securities",
                         "Private Debt (Other)", "Convertible Bonds", "Floating Rate Notes", "Municipal Bonds"})
_ASSET_CASH = frozenset({"Cash", "Bank Deposits", "Certificates of Deposit", "Cash & Equivalents (Other)", "Treasury Bills", "Repos",
                         "Money Market Funds / ETFs"})


def _asset_bucket(label: Optional[str]) -> str:
    if label in _ASSET_EQUITY:
        return "EQUITY"
    if label in _ASSET_BOND:
        return "BOND"
    if label in _ASSET_CASH:
        return "CASH"
    return "UNKNOWN"                           # derivatives, funds / ETFs, real estate, commodities, other, N/A


ASSET_SPEC = ms.EditionSpec(bucket=_asset_bucket, min_weight=0.0, sum_min=80.0, sum_max=120.0, drop_nonpositive=True)


def nature_coarse(nature: Optional[str]) -> Optional[str]:
    """EQUITY / FIXED_INCOME for the natures an asset breakdown can refute; None for the rest (Mixtos, Alternativo, Estructurado, Restantes)."""
    return _NATURE_COARSE.get(nature or "")


def equity_share(edition: Optional[dict]) -> Optional[float]:
    """The equity share of the edition's known assets (equity + bonds + cash), rounded to 4 places; None when the edition is missing or invalid, or
    gives a class to less than NATURE_MIN_KNOWN_SHARE of its printed total."""
    if not edition:
        return None
    m = ms.measure_edition(edition.get("rows") or (), ASSET_SPEC)
    known = sum(m["buckets"].get(b, 0.0) for b in ("EQUITY", "BOND", "CASH"))
    if not m["valid"] or m["total"] <= 0 or known <= 0 or known / m["total"] < NATURE_MIN_KNOWN_SHARE:
        return None
    return round(m["buckets"].get("EQUITY", 0.0) / known, 4)


def nature_state(final: Optional[str], documentary: Optional[str]) -> str:
    """EVIDENCED when the classifier's documentary vote gives the final nature (the same coarse class for the natures M1 judges); a nature no documentary
    signal of this pass reproduces (an arbitration, a family correction, a held value) is UNREPRODUCED; no nature is NOT_DISCOVERED."""
    if not final:
        return sp.NOT_DISCOVERED
    if documentary == final or (nature_coarse(final) is not None and nature_coarse(documentary) == nature_coarse(final)):
        return sp.EVIDENCED
    return sp.UNREPRODUCED


def nature_distance(primary, secondary) -> Optional[float]:
    """The share of the known assets that contradicts the nature: 1 - equity share for Renta Variable, the equity share for a fixed-income nature;
    abstains (None) for a nature a breakdown cannot refute."""
    coarse = nature_coarse(primary)
    s = _ratio(secondary)
    if coarse is None or s is None:
        return None
    return round(1.0 - s, 4) if coarse == "EQUITY" else s


def nature_documentary_vote(kiid_text: Optional[str], fund_name: Optional[str]) -> Optional[str]:
    """The classifier's documentary primary for this pass (resolve_nature_evidence with no benchmark, Morningstar or volatility input: P#11, one classifier)."""
    try:
        from core.classify_utils import resolve_nature_evidence
    except ImportError:
        from proyecto1.core.classify_utils import resolve_nature_evidence
    _nature, _conf, trace = resolve_nature_evidence((fund_name or "").lower(), kiid_text or "")
    return trace.get("primary")


def nature_judgement(isin: str, *, final: Optional[str], documentary: Optional[str], edition: Optional[dict]):
    """The Fund_Nature M1 judgement of one fund: this pass's final nature against the latest asset edition's equity share. Pure."""
    ed = edition or {}
    return dv.judge(isin, "Fund_Nature", primary_value=final, primary_source=f"documentary:{documentary}", primary_state=nature_state(final, documentary),
                    secondary_value=equity_share(edition), distance=nature_distance, materiality=sp.materiality_threshold("Fund_Nature"),
                    as_of=ed.get("data_as_of") or ed.get("as_of"), rule=f"equity share of known assets, {nature_coarse(final) or 'abstains'}",
                    extractor_version=None)


# ── slice 6: One_Off_Fees, the entry fee (FACTSHEET_M1_FEE_ENABLED, ships OFF) ───────────────────────────────────────────────────────────
def fee_state(extracted) -> str:
    """EVIDENCED when this pass extracted the KID's maximum entry fee (the record holds it); a pass that extracted none (a CACHED pass, no cost row) leaves
    the stored value to COALESCE: NOT_DISCOVERED for this pass."""
    return sp.EVIDENCED if _ratio(extracted) is not None else sp.NOT_DISCOVERED


def fee_distance(kid_format: Optional[str]):
    """The applied entry fee's excess over the KID maximum, in percentage points (0 when DB charges the maximum or less); abstains (None) unless the KID is
    a PRIIPs KID, or on a negative value."""
    def distance(primary, secondary) -> Optional[float]:
        a, b = _ratio(primary), _ratio(secondary)
        if kid_format != FEE_SAME_DOCUMENT or a is None or b is None or a < 0 or b < 0:
            return None
        return round(max(0.0, b - a), 4)
    return distance


def fee_judgement(isin: str, *, extracted, kid_format: Optional[str], terms: Optional[dict]):
    """The One_Off_Fees M1 judgement of one fund: this pass's KID maximum entry fee against DB's latest applied entry fee. Pure."""
    t = terms or {}
    return dv.judge(isin, "One_Off_Fees", primary_value=_ratio(extracted), primary_source="kiid_entry_max", primary_state=fee_state(extracted),
                    secondary_value=_ratio(t.get("entry_applied_pct")), distance=fee_distance(kid_format),
                    materiality=sp.materiality_threshold("One_Off_Fees"), as_of=t.get("as_of"),
                    rule=f"applied entry fee above the KID maximum, pp, PRIIPs KID only ({kid_format or 'unknown format'})", extractor_version=None)


# ── slice 7: Sector_Focus (FACTSHEET_M1_SECTOR_ENABLED, ships OFF) ──────────────────────────────────────────────────────────────────
GICS_SECTORS = frozenset({"Information Technology", "Telecommunications", "Health Care", "Financials", "Energy", "Materials", "Utilities", "Real Estate",
                          "Consumer Discretionary", "Consumer Staples", "Industrials"})
SECTOR_FOCUS_GICS = {                          # the GICS sectors each declared focus covers (a sector outside it contradicts the focus)
    "Technology & Innovation": frozenset({"Information Technology", "Telecommunications"}),
    "Healthcare & Life Sciences": frozenset({"Health Care"}),
    "Financial Services": frozenset({"Financials"}),
    "Energy & Resources": frozenset({"Energy", "Materials"}),
    "Materials & Mining": frozenset({"Materials"}),
    "Utilities & Environment": frozenset({"Utilities", "Industrials"}),
    "Real Assets": frozenset({"Real Estate", "Utilities"}),
    "Consumer": frozenset({"Consumer Discretionary", "Consumer Staples"}),
}
SECTOR_SPEC = ms.EditionSpec(bucket=lambda label: label if label in GICS_SECTORS else "UNKNOWN", min_weight=0.0, sum_min=80.0, sum_max=120.0,
                             drop_nonpositive=True)


def sector_shares(edition: Optional[dict]) -> Optional[dict]:
    """{GICS sector: share of the GICS-classed total}, rounded to 4 places; None when the edition is missing or invalid, or classes less than
    SECTOR_MIN_KNOWN_SHARE of its printed total."""
    if not edition:
        return None
    m = ms.measure_edition(edition.get("rows") or (), SECTOR_SPEC)
    known = sum(w for b, w in m["buckets"].items() if b != "UNKNOWN")
    if not m["valid"] or m["total"] <= 0 or known <= 0 or known / m["total"] < SECTOR_MIN_KNOWN_SHARE:
        return None
    return {b: round(w / known, 4) for b, w in m["buckets"].items() if b != "UNKNOWN"}


def sector_state(final: Optional[str], documentary: Optional[str]) -> str:
    """EVIDENCED when the documentary chain gives the final Sector_Focus; a held or block-set value it does not reproduce is UNREPRODUCED."""
    if not final:
        return sp.NOT_DISCOVERED
    return sp.EVIDENCED if documentary == final else sp.UNREPRODUCED


def sector_distance(nature: Optional[str]):
    """The largest share of a GICS sector outside the declared focus's sectors; abstains (None) off Renta Variable or for a focus without a GICS mapping
    (Inflation-Linked, Multi-Theme)."""
    def distance(primary, secondary) -> Optional[float]:
        covered = SECTOR_FOCUS_GICS.get(primary or "")
        if nature not in SECTOR_NATURES or covered is None or not secondary:
            return None
        return max((w for b, w in secondary.items() if b not in covered), default=0.0)
    return distance


def sector_judgement(isin: str, *, final: Optional[str], documentary: Optional[str], nature: Optional[str], edition: Optional[dict]):
    """The Sector_Focus M1 judgement of one fund: this pass's final Sector_Focus against the latest sector edition. Pure."""
    ed = edition or {}
    shares = sector_shares(edition)
    top = max(shares.items(), key=lambda kv: kv[1]) if shares else None
    printed = ";".join(f"{b}:{w}" for b, w in sorted(shares.items(), key=lambda kv: (-kv[1], kv[0]))) if shares else None   # one record value
    measure = sector_distance(nature)
    return dv.judge(isin, "Sector_Focus", primary_value=final, primary_source="documentary", primary_state=sector_state(final, documentary),
                    secondary_value=printed, distance=lambda primary, _printed: measure(primary, shares),
                    materiality=sp.materiality_threshold("Sector_Focus"),
                    as_of=ed.get("data_as_of") or ed.get("as_of"),
                    rule=f"largest GICS share outside the focus, RV only (top {top[0]} {top[1]})" if top else "largest GICS share outside the focus, RV only",
                    extractor_version=None)


def sector_documentary(name: Optional[str], kiid_text: Optional[str], nature: Optional[str]) -> Optional[str]:
    """The Sector_Focus the documentary chain gives for this pass (fund_characterizer.documentary_focus: P#11, the characterizer's own chain)."""
    try:
        from core.fund_characterizer import documentary_focus
    except ImportError:
        from proyecto1.core.fund_characterizer import documentary_focus
    return documentary_focus((name or "").lower(), kiid_text, nature)[2]


# ── slice 8: Investment_Focus (FACTSHEET_M1_IFOCUS_ENABLED, ships OFF; 'Broad' judged under EXC-IFOC-BROAD) ─────────────────────────────────────────
def ifocus_state(final: Optional[str], documentary: Optional[str], theme: Optional[str]) -> str:
    """EVIDENCED when the documentary chain gives the final value from a detected theme; DEFAULT for a 'Broad' the chain gives because no theme was
    detected (norm section 5: a sentinel set by a rule); UNREPRODUCED when the chain does not give the final value."""
    if not final:
        return sp.NOT_DISCOVERED
    if documentary != final:
        return sp.UNREPRODUCED
    if final == "Broad" and theme in (None, "Core/General"):
        return sp.DEFAULT
    return sp.EVIDENCED


def ifocus_distance(nature: Optional[str]):
    """The largest GICS sector share of a fund declared 'Broad'; abstains (None) off Renta Variable and for 'Sector' / 'Thematic' (the Sector_Focus check
    judges those)."""
    def distance(primary, secondary) -> Optional[float]:
        if nature not in SECTOR_NATURES or primary != "Broad" or not secondary:
            return None
        return max(secondary.values(), default=0.0)
    return distance


def ifocus_judgement(isin: str, *, final: Optional[str], documentary: Optional[str], theme: Optional[str], nature: Optional[str],
                     edition: Optional[dict]):
    """The Investment_Focus M1 judgement of one fund: this pass's final value against the latest sector edition. A DEFAULT 'Broad' is judged only through
    EXC-IFOC-BROAD (its record names the exception as the primary source); any other DEFAULT is skipped by dv.judge. Pure."""
    ed = edition or {}
    state = ifocus_state(final, documentary, theme)
    by_exception = state == sp.DEFAULT and final == "Broad"
    shares = sector_shares(edition)
    top = max(shares.items(), key=lambda kv: kv[1]) if shares else None
    printed = ";".join(f"{b}:{w}" for b, w in sorted(shares.items(), key=lambda kv: (-kv[1], kv[0]))) if shares else None   # one record value
    measure = ifocus_distance(nature)
    return dv.judge(isin, "Investment_Focus", primary_value=final,
                    primary_source=f"default ({IFOCUS_EXCEPTION})" if by_exception else "documentary",
                    primary_state=sp.EVIDENCED if by_exception else state,
                    secondary_value=printed, distance=lambda primary, _printed: measure(primary, shares),
                    materiality=sp.materiality_threshold("Investment_Focus"),
                    as_of=ed.get("data_as_of") or ed.get("as_of"),
                    rule=f"largest GICS share of a Broad fund, RV only (top {top[0]} {top[1]})" if top else "largest GICS share of a Broad fund, RV only",
                    extractor_version=None)


def ifocus_documentary(name: Optional[str], kiid_text: Optional[str], nature: Optional[str]) -> tuple:
    """(theme, Investment_Focus) the documentary chain gives for this pass (fund_characterizer.documentary_focus: P#11, the characterizer's own chain)."""
    try:
        from core.fund_characterizer import documentary_focus
    except ImportError:
        from proyecto1.core.fund_characterizer import documentary_focus
    theme, focus, _sector = documentary_focus((name or "").lower(), kiid_text, nature)
    return theme, focus


# ── slice 9: Class_Access_KID (FACTSHEET_M1_ACCESS_ENABLED, ships OFF) ─────────────────────────────────────────────────────────────────────────
def kid_min_reading(kiid_text: Optional[str]) -> Optional[tuple]:
    """(value, unit) of the minimum this pass's KID text states (kid_access_terms, the one reader: P#11); None when the text states none."""
    try:
        from core.kid_access_terms import kid_access_terms, NOT_STATED
    except ImportError:
        from proyecto1.core.kid_access_terms import kid_access_terms, NOT_STATED
    t = kid_access_terms(kiid_text)
    if t["kid_min_ccy"] in (None, NOT_STATED) or t["kid_min_initial"] is None:
        return None
    return float(t["kid_min_initial"]), t["kid_min_ccy"]


def access_state(reading: Optional[tuple]) -> str:
    """EVIDENCED when this pass's KID text states a minimum, NOT_DISCOVERED otherwise (a stored value the text no longer gives is not judged)."""
    return sp.EVIDENCED if reading else sp.NOT_DISCOVERED


def access_distance(primary, secondary) -> Optional[float]:
    """Relative gap abs(a - b) / max(a, b) between the KID minimum and DB's, both '<value> <unit>' with the SAME unit (an ISO currency or SHR); 0 when
    both are 0. Abstains (None) when the units differ: a currency or a share count against money is a different measure, not a gap."""
    try:
        (a, ua), (b, ub) = primary.split(" ", 1), secondary.split(" ", 1)
        a, b = float(a), float(b)
    except (AttributeError, ValueError):
        return None
    if ua != ub:
        return None
    top = max(abs(a), abs(b))
    return 0.0 if top == 0 else round(abs(a - b) / top, 8)


def _min_str(value, unit) -> Optional[str]:
    return None if value is None or not unit else f"{float(value):g} {unit}"


def access_judgement(isin: str, *, kiid_text: Optional[str], terms: Optional[dict]):
    """The Class_Access_KID M1 judgement of one fund: the minimum this pass's KID text states against DB's latest factsheet minimum. Pure."""
    t = terms or {}
    reading = kid_min_reading(kiid_text)
    return dv.judge(isin, "Class_Access_KID", primary_value=_min_str(*reading) if reading else None, primary_source="kiid_text",
                    primary_state=access_state(reading), secondary_value=_min_str(t.get("min_initial"), t.get("min_ccy")), distance=access_distance,
                    materiality=sp.materiality_threshold("Class_Access_KID"), as_of=t.get("as_of"),
                    rule=f"relative gap of the minimum initial investment, same unit only (DB min_source {t.get('min_source')})", extractor_version=None)


# ── slice 10: Geography, development axis (FACTSHEET_M1_GEO_ENABLED, ships OFF) ────────────────────────────────────────────────────────────────
def geo_state(source: Optional[str]) -> str:
    """The evidence state of this pass's Geography from its derived Geography_Source: EVIDENCED for a primary signal, DEFAULT for an unsupported
    'Global', SECONDARY_HELD for a factsheet-tier value, INDETERMINATE for a document that is not the fund's, UNREPRODUCED otherwise."""
    if not source:
        return sp.NOT_DISCOVERED
    if source in GEO_PRIMARY_SOURCES:
        return sp.EVIDENCED
    return {"default": sp.DEFAULT, "factsheet": sp.SECONDARY_HELD, "wrong_doc": sp.INDETERMINATE}.get(source, sp.UNREPRODUCED)


def geo_pair(geography: Optional[str], development: Optional[str]) -> Optional[str]:
    """One record value for the stored pair: 'Geography|Development_Status'; None without a Geography."""
    return f"{geography}|{development}" if geography else None


def geo_em_reading(edition: Optional[dict], params: dict) -> Optional[float]:
    """The Emerging share of the latest geography edition, read as the FND-0442 calibration read it (geo_kiid_global --stage calibrate): None when the
    edition is unusable (classify_utils._geo_usable: valid, the domicile guard, age) or maps less than params['min_mapped_share'] of its printed total."""
    if not edition or not _geo_usable(edition, params) or edition.get("mapped_share", 0.0) < params["min_mapped_share"]:
        return None
    return round(float(edition["em_share"]), 4)


def geo_distance(t_em: Optional[float]):
    """em_share / T_em for a non-emerging pair (GEO_NOT_EMERGING_*), so a share at or above the group's T_em is a distance >= 1; abstains (None) without a
    threshold (a nature group with none, e.g. mixed) and for any other pair (Emerging / Frontier, Asia-Pacific, other regions: uncalibrated direction)."""
    def distance(pair, em_share) -> Optional[float]:
        if not t_em or em_share is None or not pair:
            return None
        geo, _, dev = str(pair).partition("|")
        if geo not in GEO_NOT_EMERGING_GEOGRAPHY or dev not in GEO_NOT_EMERGING_DEVELOPMENT:
            return None
        return round(float(em_share) / float(t_em), 4)
    return distance


def geo_judgement(isin: str, *, geography: Optional[str], development: Optional[str], source: Optional[str], nature: Optional[str],
                  edition: Optional[dict], params: dict, t_em_by_group: dict):
    """The Geography M1 judgement of one fund: this pass's (Geography, Development_Status) pair against the latest usable edition's Emerging share. Pure."""
    from shared.geo_breakdown import NATURE_GROUP
    ed = edition or {}
    group = NATURE_GROUP.get(nature or "")
    t_em = t_em_by_group.get(group) if group else None
    em = geo_em_reading(edition, params)
    return dv.judge(isin, "Geography", primary_value=geo_pair(geography, development), primary_source=source, primary_state=geo_state(source),
                    secondary_value=em, distance=geo_distance(t_em), materiality=sp.materiality_threshold("Geography"),
                    as_of=ed.get("data_as_of") or ed.get("as_of"),
                    rule=f"factsheet Emerging share / T_em {t_em} (group {group}), non-emerging pairs only", extractor_version=None)


# ── the one bulk reader (claimed as a loader of the FX policies) ────────────────────────────────────────────────────────────────────────────
_Q_PROFILE = ("SELECT DISTINCT ON (isin) isin, as_of, currency, parser_version, risk_level, ogc_pct, ogc_date FROM silver.fund_factsheet_profile "
              "WHERE (%s::text[] IS NULL OR isin = ANY(%s::text[])) ORDER BY isin, as_of DESC")
_Q_KID_FORMAT = "SELECT isin, kid_format FROM silver.fund_master WHERE (%s::text[] IS NULL OR isin = ANY(%s::text[]))"

def _profiles(conn, wanted) -> dict:
    """{isin: {as_of, currency, parser_version, risk_level, ogc_pct, ogc_date}} of the latest factsheet profile: one read-only bulk query."""
    return {r[0]: {"as_of": r[1], "currency": r[2], "parser_version": r[3], "risk_level": r[4], "ogc_pct": r[5], "ogc_date": r[6]}
            for r in conn.execute(_Q_PROFILE, (wanted, wanted)).fetchall()}


def load_srri_context(conn, isins=None) -> dict:
    """{'profiles': {isin: latest profile}, 'kid_format': {isin: stored fund_master.kid_format}} (the stored format is the fallback for a pass
    whose record lacks it, R-4): two read-only bulk queries."""
    wanted = sorted({str(i) for i in isins}) if isins is not None else None
    kid = {r[0]: r[1] for r in conn.execute(_Q_KID_FORMAT, (wanted, wanted)).fetchall()}
    return {"profiles": _profiles(conn, wanted), "kid_format": kid}


def load_nature_context(conn, isins=None) -> dict:
    """{'asset': {isin: latest asset edition}}: one read-only bulk query through the framework's edition reader (FND-0482)."""
    wanted = sorted({str(i) for i in isins}) if isins is not None else None
    return {"asset": {isin: eds[0] for isin, eds in load_editions(conn, "asset", wanted, n=1).items() if eds}}


_Q_TERMS = ("SELECT DISTINCT ON (isin) isin, as_of, entry_applied_pct FROM silver.fund_distributor_terms "
            "WHERE (%s::text[] IS NULL OR isin = ANY(%s::text[])) ORDER BY isin, as_of DESC NULLS LAST")


def load_fee_context(conn, isins=None) -> dict:
    """{'terms': {isin: {as_of, entry_applied_pct}} of DB's latest terms row, 'kid_format': {isin: stored kid_format}}: two read-only bulk queries."""
    wanted = sorted({str(i) for i in isins}) if isins is not None else None
    terms = {r[0]: {"as_of": r[1], "entry_applied_pct": r[2]} for r in conn.execute(_Q_TERMS, (wanted, wanted)).fetchall()}
    kid = {r[0]: r[1] for r in conn.execute(_Q_KID_FORMAT, (wanted, wanted)).fetchall()}
    return {"terms": terms, "kid_format": kid}


def load_sector_context(conn, isins=None) -> dict:
    """{'sector': {isin: latest sector edition}}: one read-only bulk query through the framework's edition reader (FND-0482)."""
    wanted = sorted({str(i) for i in isins}) if isins is not None else None
    return {"sector": {isin: eds[0] for isin, eds in load_editions(conn, "sector", wanted, n=1).items() if eds}}


def load_access_context(conn, isins=None) -> dict:
    """{'terms': {isin: DB's latest terms row}}: shared.class_access.load_latest_terms (P#11, the one reader of the table), narrowed to `isins`."""
    from shared.class_access import load_latest_terms
    terms = load_latest_terms(conn)
    if isins is not None:
        wanted = {str(i) for i in isins}
        terms = {i: t for i, t in terms.items() if i in wanted}
    return {"terms": terms}


def load_ifocus_context(conn, isins=None) -> dict:
    """The Investment_Focus context: the same latest sector editions as Sector_Focus (load_sector_context)."""
    return load_sector_context(conn, isins)


def load_ogc_context(conn, isins=None) -> dict:
    """The Ongoing_Charge context: the same profiles and stored kid_format as SRRI (load_srri_context)."""
    return load_srri_context(conn, isins)


def load_fx_context(conn, isins=None) -> dict:
    """{'profiles': {isin: {as_of, currency, parser_version}}, 'currency': {isin: measured edition + as_of}}: two read-only bulk queries (all ISINs when
    `isins` is None). The own class-table names are read per ISIN by the caller (p1_factsheet_sync.factsheet_hedge_evidence), only for a fund whose
    Hedging_Policy this pass evidences."""
    wanted = sorted({str(i) for i in isins}) if isins is not None else None
    profiles = _profiles(conn, wanted)
    currency = {}
    for isin, eds in load_editions(conn, "currency", wanted, n=1).items():          # the framework's edition reader (FND-0482)
        m = ms.measure_edition(eds[0]["rows"], CURRENCY_SPEC)
        m["as_of"] = eds[0]["as_of"]
        currency[isin] = m
    return {"profiles": profiles, "currency": currency, "today": date.today()}


def acy_factsheet_params() -> dict:
    """The Asset_Currency fallback's parameters (FND-0325 S4), read at call time from shared.config."""
    from shared import config as _cfg
    return {"single_share": float(_cfg.ASSET_CURRENCY_FACTSHEET_SINGLE_SHARE), "min_known_share": float(ACY_MIN_KNOWN_SHARE),
            "min_editions": int(_cfg.ASSET_CURRENCY_FACTSHEET_MIN_EDITIONS),
            # FND-0325 fixes (a) / (b), both OFF by default (owner order 2026-12-15): (b) always runs its fills through the guard of (a)
            "coherence": bool(getattr(_cfg, "ASSET_CURRENCY_FACTSHEET_COHERENCE_ENABLED", False)),
            "null_policy": bool(getattr(_cfg, "ASSET_CURRENCY_FACTSHEET_NULL_POLICY_ENABLED", False)),
            "eur_min_europe": float(getattr(_cfg, "ASSET_CURRENCY_FACTSHEET_EUR_MIN_EUROPE", 0.40)),
            "foreign_max_europe": float(getattr(_cfg, "ASSET_CURRENCY_FACTSHEET_FOREIGN_MAX_EUROPE", 0.60))}


_Q_ACY_CLASSES = "SELECT isin, fund_family_id, hedging_policy, fund_name, asset_currency, asset_currency_source FROM fund_master"


def load_acy_factsheet_context(conn, params: Optional[dict] = None) -> dict:
    """FND-0325 S4: ONE bulk read of what the Asset_Currency fallback needs for every fund: the measured currency editions (newest first, at most
    params['min_editions'] per ISIN), the classes of each family (isin, hedging_policy, fund_name) and the stored (asset_currency, asset_currency_source)
    pairs (the retention memory). Read-only. Needs fund_master.asset_currency_source (the caller checks it)."""
    params = params or acy_factsheet_params()
    editions = {}
    for isin, eds in load_editions(conn, "currency", None, n=params["min_editions"]).items():
        out = []
        for e in eds:
            m = ms.measure_edition(e["rows"], CURRENCY_SPEC)
            m["as_of"], m["data_as_of"] = e["as_of"], e.get("data_as_of")
            out.append(m)
        editions[isin] = out
    families, family_of, stored, own = {}, {}, {}, {}
    for isin, fam, hp, name, acy, src in conn.execute(_Q_ACY_CLASSES).fetchall():
        own[isin] = (hp, name)
        if fam is not None:
            families.setdefault(fam, []).append((isin, hp, name))
            family_of[isin] = fam
        if acy:
            stored[isin] = (acy, src)
    usable = {i for i, eds in editions.items() if eds and _acy_usable(eds[0], params)}
    europe = None
    if params.get("coherence") or params.get("null_policy"):        # FND-0325 (a) / (b): the Europe share of each fund's latest valid geography edition
        europe = {i: float((e.get("region_shares") or {}).get("Europe", 0.0))
                  for i, e in load_geo_context(conn)["geography"].items() if e and e.get("valid")}
    return {"editions": editions, "families": families, "family_of": family_of, "stored": stored, "usable": usable, "params": params, "own": own,
            "europe": europe}


def acy_factsheet_inputs(isin: str, ctx: dict) -> tuple:
    """(edition_isin, editions) the fallback reads for `isin`: an unhedged class of its family (classify_utils.pick_acy_edition_class); with FND-0325 fix (b)
    ON, a NULL-policy fund with no hedge token or abbreviation reads its own edition first (only with a geography to check it against: fix (a) runs on it)."""
    fam = ctx["family_of"].get(isin)
    own = None
    if (ctx.get("params") or {}).get("null_policy") and isin in (ctx.get("europe") or {}):
        own = (ctx.get("own") or {}).get(isin)
    pick = pick_acy_edition_class(isin, ctx["families"].get(fam, ()) if fam is not None else (), ctx["usable"], own=own)
    return pick, (ctx["editions"].get(pick, []) if pick else [])


def acy_factsheet_guard(isin: str, value, nature, edition_isin, ctx: dict) -> "tuple[bool, str]":
    """FND-0325 fix (a): (ok, why) of a factsheet Asset_Currency value against the geography of the fund (else of the class it read). Runs when the coherence
    switch is ON, and always on a fill read from a NULL-policy class (fix b). A fund with no valid geography edition is never rejected."""
    p = ctx["params"]
    own = (ctx.get("own") or {}).get(edition_isin) if edition_isin else None
    null_read = own is not None and own[0] is None
    if not (p.get("coherence") or (p.get("null_policy") and null_read)):
        return True, ""
    europe = ctx.get("europe") or {}
    share = europe.get(isin, europe.get(edition_isin))
    return acy_factsheet_coherent(value, nature, share, eur_min_europe=p["eur_min_europe"], foreign_max_europe=p["foreign_max_europe"])


def load_geo_context(conn, isins=None, today: Optional[date] = None) -> dict:
    """{'geography': {isin: latest geography edition, measured}, 'params': the tier's usability parameters (geo_breakdown.factsheet_params), 't_em':
    FACTSHEET_M1_GEO_T_EM_BY_GROUP}: one read-only bulk query through shared.geo_breakdown.load_editions (the framework's edition reader, P#11)."""
    from shared import geo_breakdown as gb
    from shared.config import GEO_FACTSHEET_SUM_MAX_PCT, FACTSHEET_M1_GEO_T_EM_BY_GROUP
    wanted = sorted({str(i) for i in isins}) if isins is not None else None
    eds = gb.load_editions(conn, wanted, n=1, sum_max=GEO_FACTSHEET_SUM_MAX_PCT)
    return {"geography": {isin: e[0] for isin, e in eds.items() if e}, "params": gb.factsheet_params(today), "t_em": dict(FACTSHEET_M1_GEO_T_EM_BY_GROUP)}
