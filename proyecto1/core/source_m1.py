# proyecto1/core/source_m1.py
# -*- coding: utf-8 -*-
"""FND-0484: the M1 cross-checks of the selection attributes against the DB monthly factsheet, built on the FND-0482 framework
(shared/factsheet_evidence; norm doc/reglas/NORMAS_FUENTES_EVIDENCIA.md sections 1, 4, 8). M1 never writes an attribute: it emits INFO divergence rows.

Slice 1, the FX trio (owner order: Fund_Currency, Hedging_Policy, Asset_Currency), behind FACTSHEET_M1_FX_ENABLED (ships OFF):
  * Fund_Currency  vs the profile's class currency (`currency`), exact. It replaces the sync's aggregate NORM-021 count for this pair with per-fund rows.
  * Hedging_Policy vs the hedge marker of the class's OWN rows in the factsheet's class table (classify_utils.factsheet_hedge_marker). Only a marker
    that is present is evidence: 'HEDGED' against a primary 'Unhedged' diverges; a missing or ambiguous marker abstains (a class name often omits the
    H, so absence is not evidence of an unhedged class -- the same reading as EXC-HDG-KEEP, which stays untouched).
  * Asset_Currency vs the currency breakdown (exposure, as printed). Semantics UNDECIDED (norm section 1): measured first, threshold after. Distance:
    a declared currency X -> 1 - share(X); 'MCY' (no dominant currency) -> the largest known share. Abstains on an unusable edition or when the mapped
    currencies cover less than ACY_MIN_KNOWN_SHARE of the printed total.

The primary value M1 validates is the one the pass re-derives from its primary signals (KIID text, name): EVIDENCED when that derivation gives the
final value; a value no primary signal of this pass reproduces (a default, a propagation, a held value) is not M1's business (norm section 5, the
operational rule without a *_source column). Pure (R-7) except `load_fx_context`, the one bulk reader, claimed in shared/source_policy.py.
"""
from __future__ import annotations

from datetime import date
from typing import Optional

from shared import source_policy as sp
from shared.factsheet_evidence import divergence as dv
from shared.factsheet_evidence import measures as ms
from shared.factsheet_evidence.store import load_editions

try:                                   # the pipeline's layout first (proyecto1/ on sys.path): one copy of classify_utils per process
    from core.classify_utils import factsheet_currency_iso, factsheet_hedge_marker, resolve_credit_quality_factsheet
except ImportError:
    from proyecto1.core.classify_utils import factsheet_currency_iso, factsheet_hedge_marker, resolve_credit_quality_factsheet

FX_SWITCH = "FACTSHEET_M1_FX_ENABLED"
CQ_SWITCH = "FACTSHEET_M1_CQ_ENABLED"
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


# ── the one bulk reader (claimed as a loader of the FX policies) ────────────────────────────────────────────────────────────────────────────
_Q_PROFILE = ("SELECT DISTINCT ON (isin) isin, as_of, currency, parser_version FROM silver.fund_factsheet_profile "
              "WHERE (%s::text[] IS NULL OR isin = ANY(%s::text[])) ORDER BY isin, as_of DESC")

def load_fx_context(conn, isins=None) -> dict:
    """{'profiles': {isin: {as_of, currency, parser_version}}, 'currency': {isin: measured edition + as_of}}: two read-only bulk queries (all ISINs when
    `isins` is None). The own class-table names are read per ISIN by the caller (p1_factsheet_sync.factsheet_hedge_evidence), only for a fund whose
    Hedging_Policy this pass evidences."""
    wanted = sorted({str(i) for i in isins}) if isins is not None else None
    profiles = {r[0]: {"as_of": r[1], "currency": r[2], "parser_version": r[3]} for r in conn.execute(_Q_PROFILE, (wanted, wanted)).fetchall()}
    currency = {}
    for isin, eds in load_editions(conn, "currency", wanted, n=1).items():          # the framework's edition reader (FND-0482)
        m = ms.measure_edition(eds[0]["rows"], CURRENCY_SPEC)
        m["as_of"] = eds[0]["as_of"]
        currency[isin] = m
    return {"profiles": profiles, "currency": currency, "today": date.today()}
