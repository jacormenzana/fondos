# shared/source_policy.py
# -*- coding: utf-8 -*-
"""Machine mirror of doc/reglas/NORMAS_FUENTES_EVIDENCIA.md: which source may set a fund attribute, in which evidence state, and what a
disagreement between sources produces. Pure (standard library only, R-7); nothing here reads the database or shared.config.

The document is canonical for the rules; this module is their executable form and tests/test_source_policy.py keeps the two equal, checks that every
named function exists (by AST, no import) and scans proyecto1/ and shared/ so that every production use of a non-KIID source is claimed here or on the
test's ingestion allow-list (FND-0482). Every fund_master column that the selection path (P3 and the shared modules it imports) reads is governed by a policy
(`columns`, `source_column`, `derived_attributes`) or listed with a reason in SELECTION_EXEMPT (§8, FND-0484); the same test scans the selection SQL for it.

Vocabulary (the document's section in brackets):
  * sources [§1]: where a value can come from. Primary = the KIID / KID document and the signals printed in it (text, official name, benchmark).
  * evidence states [§2]: what the stored or evaluated value rests on. INDETERMINATE exists only in memory during one pass; SECONDARY_HELD is a stored value
    that a secondary source wrote.
  * modes [§1]: M1 = cross-validation (compare and record a divergence, never write); M2 = secondary classification (write, only in `allowed_states`).
  * status: 'enforced' | 'enforced:<SWITCH>' (live behind a switch that is ON) | 'dormant:<SWITCH>' (built, switch OFF) | 'planned:FND-nnnn' |
    'forbidden' (M2 that the norm prohibits) | 'not_a_defect' (M1 where the owner ruled a disagreement is not a defect).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Mapping, Optional

# ── §1 sources ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
PRIMARY_SOURCES = ("kiid_text", "fund_name", "kiid_benchmark")              # the KIID / KID document and what it prints
SECONDARY_SOURCES = ("factsheet_db", "morningstar", "p2_realized")         # DB monthly factsheet (FMDB), fund_benchmarks MORNINGSTAR, P2 realised metrics
RULE_SOURCES = ("default", "regulatory")                                    # filled by a rule: never evidence
SOURCES = PRIMARY_SOURCES + SECONDARY_SOURCES + RULE_SOURCES

# ── §2 evidence states ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
EVIDENCED = "EVIDENCED"
DEFAULT = "DEFAULT"
INDETERMINATE = "INDETERMINATE"           # in memory only: the primary was read and its signals contradict each other or say nothing specific
NOT_DISCOVERED = "NOT_DISCOVERED"         # NULL (P#10)
UNREPRODUCED = "UNREPRODUCED"
SECONDARY_HELD = "SECONDARY_HELD"         # stored, written by a secondary source (M2)
WRONG_DOC = "WRONG_DOC"
STATES = (EVIDENCED, DEFAULT, INDETERMINATE, NOT_DISCOVERED, UNREPRODUCED, SECONDARY_HELD, WRONG_DOC)
FORBIDDEN_SECONDARY_STATES = frozenset({EVIDENCED, WRONG_DOC})              # M2 never acts here (construction rule)
IN_MEMORY_STATES = frozenset({INDETERMINATE})

# The stored literals of each *_source column and the state they mean (§2). The keys must equal the column's CHECK list in db/pg/20_silver.sql.
SOURCE_VALUE_STATE: dict = {
    "geography_source": {
        "kiid": EVIDENCED, "name": EVIDENCED, "mandate": EVIDENCED, "index": EVIDENCED,
        "default": DEFAULT, "unreproduced": UNREPRODUCED, "wrong_doc": WRONG_DOC,
    },
    "credit_quality_source": {
        "kiid": EVIDENCED, "name": EVIDENCED, "regulatory": EVIDENCED, "not_applicable": EVIDENCED,
        "default": DEFAULT, "factsheet": SECONDARY_HELD,
    },
    "asset_currency_source": {                              # FND-0483 / FND-0325 S1
        "kiid": EVIDENCED, "name": EVIDENCED, "factsheet": SECONDARY_HELD, "unreproduced": UNREPRODUCED, "wrong_doc": WRONG_DOC,
    },
}

SEMANTICS = ("DECLARED", "EFFECTIVE", "UNDECIDED")    # what the attribute means: the declared mandate, the effective exposure, or not yet ruled
DIVERGENCE_LEVEL = "INFO"                              # the only level a divergence row may carry (§4): unranked, it never raises Data_Quality_Flag

_STATUS_RE = re.compile(r"^(enforced|forbidden|not_a_defect|(enforced|dormant):[A-Z0-9_]+_ENABLED|planned:FND-\d{4})$")


def _check_status(where: str, status: str) -> None:
    if not _STATUS_RE.match(status or ""):
        raise ValueError(f"{where}: unknown status {status!r}")


def switch_of(status: str) -> Optional[str]:
    """The switch named by an 'enforced:<SWITCH>' / 'dormant:<SWITCH>' status, else None."""
    head, _, tail = (status or "").partition(":")
    return tail if head in ("enforced", "dormant") and tail else None


@dataclass(frozen=True)
class SourcePolicy:
    """One attribute's sourcing policy (§7). `code_sources` = the pure decision functions ('path::function'); `feeders` = the functions that read a
    secondary source and hand it to them; `loaders` = the feeders whose RETURN value carries secondary-source data (their callers are scanned too);
    `controls` = the config constants ('config:NAME') and audit rules ('audit_rule:ID') of this policy."""
    attribute: str
    semantics: str
    primary: tuple
    secondary_sources: tuple                 # ordered precedence: the first usable candidate in an allowed state acts
    allowed_states: tuple                    # states in which M2 may act
    source_column: Optional[str]
    m1_status: str
    m2_status: str
    divergence_code: Optional[str]
    divergence_level: Optional[str]
    materiality: str                         # the threshold beyond which a difference is a divergence, or 'planned:FND-nnnn'
    derived_attributes: tuple                # attributes computed from this one: they inherit its evidence state (§5)
    conflict_rule: str
    code_sources: tuple
    feeders: tuple = ()
    loaders: tuple = ()
    controls: tuple = ()
    columns: tuple = ()                      # the fund_master columns that hold this attribute (lower case; the source column and derived ones apart)

    def __post_init__(self):
        where = f"SourcePolicy {self.attribute}"
        if any(not re.fullmatch(r"[a-z][a-z0-9_]*", c) for c in self.columns):
            raise ValueError(f"{where}: columns are lower-case fund_master column names")
        if self.semantics not in SEMANTICS:
            raise ValueError(f"{where}: semantics {self.semantics!r} not in {SEMANTICS}")
        bad = set(self.allowed_states) & FORBIDDEN_SECONDARY_STATES
        if bad:
            raise ValueError(f"{where}: M2 can never act in {sorted(bad)}")
        unknown = set(self.allowed_states) - set(STATES)
        if unknown:
            raise ValueError(f"{where}: unknown states {sorted(unknown)}")
        if set(self.primary) - set(PRIMARY_SOURCES) or set(self.secondary_sources) - set(SECONDARY_SOURCES):
            raise ValueError(f"{where}: a primary must be in {PRIMARY_SOURCES} and a secondary in {SECONDARY_SOURCES}")
        _check_status(where + " m1", self.m1_status)
        _check_status(where + " m2", self.m2_status)
        if (self.divergence_code is None) != (self.divergence_level is None):
            raise ValueError(f"{where}: a divergence code and its level go together")
        if self.divergence_level not in (None, DIVERGENCE_LEVEL):
            raise ValueError(f"{where}: a divergence row is {DIVERGENCE_LEVEL!r}, never {self.divergence_level!r} (it would raise Data_Quality_Flag)")
        if not set(self.loaders) <= set(self.feeders):
            raise ValueError(f"{where}: every loader is also a feeder")


@dataclass(frozen=True)
class SourceException:
    """A registered deviation from the general rule (§7), backed by an owner decision; evaluated APART from the ordinary M2 flow (active_exceptions)."""
    id: str
    attribute: str
    rule: str
    owner_decision: str
    status: str
    code_sources: tuple
    feeders: tuple = ()
    loaders: tuple = ()
    controls: tuple = ()

    def __post_init__(self):
        if not re.match(r"^EXC-[A-Z0-9]+(-[A-Z0-9]+)+$", self.id):
            raise ValueError(f"exception id {self.id!r} is not EXC-<ATTR>-<NAME>")
        if not (self.owner_decision or "").strip():
            raise ValueError(f"{self.id}: an exception needs a recorded owner decision")
        _check_status(self.id, self.status)
        if self.status in ("forbidden", "not_a_defect"):
            raise ValueError(f"{self.id}: status {self.status!r} is for policies, not exceptions")
        if not set(self.loaders) <= set(self.feeders):
            raise ValueError(f"{self.id}: every loader is also a feeder")


_CU = "proyecto1/core/classify_utils.py"
_KP = "proyecto1/core/kiid_parser.py"
_PL = "proyecto1/core/pipeline.py"
_FB = "proyecto1/core/fund_family_builder.py"
_CB = "shared/credit_breakdown.py"
_GB = "shared/geo_breakdown.py"
_FC = "proyecto1/core/fund_characterizer.py"
_SM1 = "proyecto1/core/source_m1.py"
_M1FX = "enforced:FACTSHEET_M1_FX_ENABLED"   # FND-0484 slice 1: the FX trio's M1 (source_m1.fx_judgements), ON by the owner's order of 2026-12-06 (log 3586)
_FE_STORE = "shared/factsheet_evidence/store.py::load_editions"   # FND-0482: the framework's one edition reader
_FX_LOADERS = (f"{_SM1}::load_fx_context", f"{_PL}::_fx_m1_context", _FE_STORE)
_ACY_FS_LOADERS = (f"{_SM1}::load_acy_factsheet_context", f"{_PL}::_acy_factsheet_context")   # FND-0325 S4: the Asset_Currency fallback's one read
_SRRI_LOADERS = (f"{_SM1}::load_srri_context", f"{_SM1}::_profiles", f"{_PL}::_srri_m1_context")
_SECT_LOADERS = (f"{_SM1}::load_sector_context", f"{_PL}::_sector_m1_context")
_IFOC_LOADERS = (f"{_SM1}::load_ifocus_context", f"{_PL}::_ifocus_m1_context")
_ACC_LOADERS = (f"{_SM1}::load_access_context", f"{_PL}::_access_m1_context")
_GEO_M1_LOADERS = (f"{_SM1}::load_geo_context", f"{_PL}::_geo_m1_context")
_FEE_LOADERS = (f"{_SM1}::load_fee_context", f"{_PL}::_fee_m1_context")
_NAT_LOADERS = (f"{_SM1}::load_nature_context", f"{_PL}::_nature_m1_context")
_OGC_LOADERS = (f"{_SM1}::load_ogc_context", f"{_SM1}::load_srri_context", f"{_SM1}::_profiles", f"{_PL}::_ogc_m1_context")
_M1 = "planned:FND-0484"     # the selection cross-checks against the DB factsheet (FND-0484, after FND-0442), in the owner's order: FX trio, Credit_Quality,
                             # Fund_Nature, then SRRI and costs; NORM-021 (the sync's aggregate KIID-vs-factsheet count) retired for per-fund INFO rows (2026-12-07)

POLICIES: tuple = (
    SourcePolicy(
        attribute="Credit_Quality", semantics="EFFECTIVE", primary=("kiid_text", "fund_name"), secondary_sources=("factsheet_db",),
        allowed_states=(DEFAULT, NOT_DISCOVERED, INDETERMINATE, SECONDARY_HELD), source_column="credit_quality_source",
        m1_status="enforced:FACTSHEET_M1_CQ_ENABLED", m2_status="enforced:CREDIT_QUALITY_FACTSHEET_ENABLED",
        divergence_code="CQ_SRC_DIVERGENCE", divergence_level=DIVERGENCE_LEVEL, materiality="exact", derived_attributes=(),
        conflict_rule="name / KIID evidence persists; the factsheet moves an evidenced value only through EXC-CQ-PRUDENTIAL; M1: an evidenced pair vs the "
                      "edition's own reading (tier without memory), ordinal steps",
        code_sources=(f"{_CU}::resolve_credit_quality", f"{_CU}::resolve_credit_quality_factsheet", f"{_SM1}::cq_judgement", f"{_SM1}::credit_reading",
                      f"{_SM1}::credit_distance"),
        feeders=(f"{_PL}::_credit_factsheet_context", f"{_PL}::run_block", f"{_CB}::load_latest", f"{_CB}::load_stored_pairs", f"{_CB}::watch", _FE_STORE,
                 f"{_PL}::_cq_m1_context", f"{_PL}::_cq_m1_issues"),
        loaders=(f"{_PL}::_credit_factsheet_context", f"{_CB}::load_latest", f"{_CB}::load_stored_pairs", f"{_CB}::watch", _FE_STORE, f"{_PL}::_cq_m1_context"),
        controls=("config:CREDIT_QUALITY_FACTSHEET_ENABLED", "config:FACTSHEET_M1_CQ_ENABLED"), columns=("credit_quality",)),
    SourcePolicy(
        attribute="Geography", semantics="DECLARED", primary=("kiid_text", "fund_name", "kiid_benchmark"), secondary_sources=("factsheet_db",),
        allowed_states=(DEFAULT, NOT_DISCOVERED, INDETERMINATE, SECONDARY_HELD), source_column="geography_source",
        m1_status="enforced:FACTSHEET_M1_GEO_ENABLED", m2_status="dormant:GEO_FACTSHEET_TIER_ENABLED",   # M1: FND-0484 slice 10, ON (owner, log 3659); M2: FND-0442 Q2b (not viable, log 3643)
        divergence_code="GEO_SRC_DIVERGENCE", divergence_level=DIVERGENCE_LEVEL, materiality="1.0",   # em_share / T_em of the group (FACTSHEET_M1_GEO_T_EM_BY_GROUP)
        derived_attributes=("Investment_Universe", "Development_Status"),
        conflict_rule="KIID text, then name, then the KIID mandate phrase, then a single-region equity index; the factsheet fills only an unevidenced value "
                      "after two agreeing editions. M1 (development axis): a non-emerging pair evidenced by a primary signal whose latest usable "
                      "geography edition holds an Emerging share at or above its nature group's T_em (distance em_share / T_em); INFO only, never a value",
        code_sources=(f"{_CU}::derive_geography_source", f"{_CU}::resolve_geography_factsheet", f"{_SM1}::geo_judgement", f"{_SM1}::geo_distance",
                      f"{_SM1}::geo_state", f"{_SM1}::geo_em_reading", f"{_SM1}::geo_pair"),
        feeders=(f"{_PL}::_geo_factsheet_context", f"{_PL}::run_block", f"{_GB}::load_editions", f"{_GB}::load_stored_pairs", _FE_STORE)
                + _GEO_M1_LOADERS + (f"{_PL}::_geo_m1_issues",),
        loaders=(f"{_PL}::_geo_factsheet_context", f"{_GB}::load_editions", f"{_GB}::load_stored_pairs", _FE_STORE) + _GEO_M1_LOADERS,
        controls=("config:GEO_MANDATE_FALLBACK_ENABLED", "config:FACTSHEET_M1_GEO_ENABLED", "config:FACTSHEET_M1_GEO_T_EM_BY_GROUP") + tuple(f"config:{c}" for c in (
            "GEO_FACTSHEET_TIER_ENABLED", "GEO_FACTSHEET_T_REGION_BY_GROUP", "GEO_FACTSHEET_T_EM_BY_GROUP", "GEO_FACTSHEET_BAND",
            "GEO_FACTSHEET_MIN_MAPPED_SHARE", "GEO_FACTSHEET_DOMICILE_MAX_SHARE", "GEO_FACTSHEET_MAX_AGE_DAYS", "GEO_FACTSHEET_SUM_MAX_PCT",
            "GEO_FACTSHEET_RETAINED_STALE_MONTHS", "GEO_FACTSHEET_WRITABLE_REGIONS", "GEO_FACTSHEET_MIN_EDITIONS")), columns=("geography",)),
    SourcePolicy(
        attribute="Hedging_Policy", semantics="DECLARED", primary=("kiid_text", "fund_name"), secondary_sources=("factsheet_db",),
        allowed_states=(), source_column=None, m1_status=_M1FX, m2_status="planned:FND-0483",
        divergence_code="HDG_SRC_DIVERGENCE", divergence_level=DIVERGENCE_LEVEL, materiality="exact", derived_attributes=(),
        conflict_rule="the class's own hedge token in the name first (FND-0325 S7, HEDGING_CLASS_TOKEN_ENABLED, ON), then KIID text, then the rest "
                      "of the name; the factsheet only keeps a stored 'Hedged' (EXC-HDG-KEEP), never writes one; M1: a present own-class hedge "
                      "marker against an evidenced 'Unhedged' diverges, a missing marker abstains",
        code_sources=(f"{_KP}::derive_hedging_policy", f"{_SM1}::fx_judgements", f"{_SM1}::hedging_distance"),
        feeders=_FX_LOADERS + (f"{_PL}::_fx_m1_issues", f"{_PL}::run_block"), loaders=_FX_LOADERS,
        controls=("config:FACTSHEET_M1_FX_ENABLED",), columns=("hedging_policy",)),
    SourcePolicy(
        attribute="Asset_Currency", semantics="EFFECTIVE", primary=("kiid_text", "fund_name"), secondary_sources=("factsheet_db",),   # EFFECTIVE: owner 2026-12-08 (log 3697)
        allowed_states=(NOT_DISCOVERED, SECONDARY_HELD), source_column="asset_currency_source", m1_status=_M1FX,
        m2_status="enforced:ASSET_CURRENCY_FACTSHEET_ENABLED",
        divergence_code="ACY_SRC_DIVERGENCE", divergence_level=DIVERGENCE_LEVEL, materiality=_M1, derived_attributes=(),
        conflict_rule="KIID text, then the name (EFFECTIVE: the portfolio's currency exposure before the class hedge; the class currency is never an "
                      "asset currency); the factsheet fallback (FND-0325 S4) acts only where the primary gives nothing, reading the currency breakdown of "
                      "an UNHEDGED class of the family (top share >= ASSET_CURRENCY_FACTSHEET_SINGLE_SHARE -> that code, else MCY); M1 vs the currency "
                      "breakdown is built but its materiality stays uncalibrated (never emits) until the name detector stops returning the class currency "
                      "(FND-0484 record); FND-0325 fixes of 2026-12-15, ON since 2026-12-16 (owner): (a) a factsheet value the fund's own factsheet GEOGRAPHY contradicts is not "
                      "written (ASSET_CURRENCY_FACTSHEET_COHERENCE_ENABLED), (b) a NULL-policy class with no hedge token or abbreviation reads its own "
                      "edition, always through (a) (ASSET_CURRENCY_FACTSHEET_NULL_POLICY_ENABLED)",
        code_sources=(f"{_CU}::detect_asset_currency_from_kiid_text", f"{_CU}::detect_asset_currency_from_name", f"{_CU}::derive_asset_currency_source",
                      f"{_CU}::decide_asset_currency_retraction", f"{_SM1}::fx_judgements",
                      f"{_SM1}::asset_currency_distance", f"{_CU}::resolve_asset_currency_factsheet", f"{_CU}::pick_acy_edition_class",
                      f"{_SM1}::acy_factsheet_inputs", f"{_SM1}::acy_factsheet_guard", f"{_CU}::acy_factsheet_coherent",
                      f"{_CU}::acy_null_policy_class_ok"),
        feeders=_FX_LOADERS + _ACY_FS_LOADERS + (f"{_SM1}::load_geo_context", f"{_PL}::_fx_m1_issues", f"{_PL}::run_block"),
        loaders=_FX_LOADERS + _ACY_FS_LOADERS + (f"{_SM1}::load_geo_context",),
        controls=("config:FACTSHEET_M1_FX_ENABLED", "config:ASSET_CURRENCY_FACTSHEET_ENABLED", "config:ASSET_CURRENCY_FACTSHEET_SINGLE_SHARE",
                  "config:ASSET_CURRENCY_FACTSHEET_MIN_EDITIONS", "config:ASSET_CURRENCY_FACTSHEET_COHERENCE_ENABLED",
                  "config:ASSET_CURRENCY_FACTSHEET_NULL_POLICY_ENABLED", "config:ASSET_CURRENCY_FACTSHEET_EUR_MIN_EUROPE",
                  "config:ASSET_CURRENCY_FACTSHEET_FOREIGN_MAX_EUROPE"), columns=("asset_currency",)),
    SourcePolicy(
        attribute="Fund_Nature", semantics="DECLARED", primary=("kiid_text", "fund_name", "kiid_benchmark"),
        secondary_sources=("morningstar", "p2_realized", "factsheet_db"), allowed_states=(), source_column=None,
        m1_status="enforced:FACTSHEET_M1_NATURE_ENABLED", m2_status="forbidden",
        divergence_code="NAT_SRC_DIVERGENCE", divergence_level=DIVERGENCE_LEVEL, materiality="0.75", derived_attributes=(),   # owner, log 3608
        conflict_rule="KIID-primary vote; a secondary source never derives the nature, it can only arbitrate through EXC-NAT-ARB1 / EXC-NAT-SRRI-NAV. M1 vs the "
                      "factsheet asset breakdown: the share of the known assets that contradicts the nature, only for Renta Variable and the fixed-income "
                      "natures, only when the documentary vote gives the final nature",
        code_sources=(f"{_CU}::resolve_nature_evidence", f"{_SM1}::nature_judgement", f"{_SM1}::nature_distance", f"{_SM1}::nature_state",
                      f"{_SM1}::equity_share", f"{_SM1}::nature_documentary_vote"),
        feeders=(f"{_FB}::_load_family_evidence", f"{_FB}::correct_family_inconsistencies", f"{_PL}::run_block") + _NAT_LOADERS
                + (f"{_PL}::_nature_m1_issues",),
        loaders=(f"{_FB}::_load_family_evidence",) + _NAT_LOADERS, controls=("config:FACTSHEET_M1_NATURE_ENABLED",), columns=("fund_nature",)),
    SourcePolicy(
        attribute="Benchmark_Asset_Class", semantics="EFFECTIVE", primary=("kiid_benchmark",), secondary_sources=("morningstar",),
        allowed_states=(), source_column=None, m1_status="not_a_defect", m2_status="forbidden",
        divergence_code=None, divergence_level=None, materiality="not_a_defect", derived_attributes=(),
        conflict_rule="fund_benchmarks.asset_class: MORNINGSTAR prevails (EXC-BM-MORNINGSTAR); a KIID row fills a NULL Morningstar class; "
                      "a non-null disagreement is not a defect (SC-H weighs both)",
        code_sources=("proyecto1/core/benchmark_normalizer.py::merge_benchmark_sources",),
        feeders=(f"{_FB}::_load_family_evidence", f"{_PL}::run_block")),
    # ── attributes read by the selection path (§8): KIID facts cross-checked against the DB factsheet (M1, FND-0484); M2 forbidden (the KID is the
    #    regulatory document of the class; a new M2 needs an owner decision, §6)
    SourcePolicy(
        attribute="Fund_Currency", semantics="DECLARED", primary=("kiid_text", "fund_name"), secondary_sources=("factsheet_db",),
        allowed_states=(), source_column=None, m1_status=_M1FX, m2_status="forbidden",
        divergence_code="FCY_SRC_DIVERGENCE", divergence_level=DIVERGENCE_LEVEL, materiality="exact", derived_attributes=(),
        conflict_rule="KIID text, then the name's currency word; M1 vs factsheet profile.currency, exact (per-fund rows; NORM-021's count retired)",
        code_sources=(f"{_KP}::resolve_fund_currency", f"{_SM1}::fx_judgements"),
        feeders=_FX_LOADERS + (f"{_PL}::_fx_m1_issues", f"{_PL}::run_block"), loaders=_FX_LOADERS,
        controls=("config:FACTSHEET_M1_FX_ENABLED",), columns=("fund_currency",)),
    SourcePolicy(
        attribute="SRRI", semantics="DECLARED", primary=("kiid_text",), secondary_sources=("factsheet_db",),
        allowed_states=(), source_column=None, m1_status="enforced:FACTSHEET_M1_SRRI_ENABLED", m2_status="forbidden",
        divergence_code="SRRI_SRC_DIVERGENCE", divergence_level=DIVERGENCE_LEVEL, materiality="1", derived_attributes=(),   # 2+ steps: owner, log 3593
        conflict_rule="the KID / KIID risk indicator; srri_nav (P2) never sets it. M1 vs factsheet profile.risk_level in SRI steps, 2+ steps, only on a "
                      "PRIIPs KID (a UCITS SRRI is another scale) and only when this pass extracted the value (CONFLICT abstains)",
        code_sources=("proyecto1/core/srri_text.py::extract_srri", f"{_SM1}::srri_judgement", f"{_SM1}::srri_distance", f"{_SM1}::srri_state"),
        feeders=_SRRI_LOADERS + (f"{_PL}::_srri_m1_issues", f"{_PL}::run_block"), loaders=_SRRI_LOADERS,
        controls=("config:FACTSHEET_M1_SRRI_ENABLED",), columns=("srri",)),
    SourcePolicy(
        attribute="Ongoing_Charge", semantics="DECLARED", primary=("kiid_text",), secondary_sources=("factsheet_db",),
        allowed_states=(), source_column=None, m1_status="enforced:FACTSHEET_M1_OGC_ENABLED", m2_status="forbidden",
        divergence_code="OGC_SRC_DIVERGENCE", divergence_level=DIVERGENCE_LEVEL, materiality="0.10", derived_attributes=(),   # owner, log 3604
        conflict_rule="the KID cost table (decimal ratio, cost_scale.resolve_ongoing_charge). M1 vs factsheet profile.ogc_pct / 100: relative gap "
                      "|a - b| / max(a, b) above the materiality, only on a PRIIPs KID (a UCITS OCF is an older document) and only when this pass resolved "
                      "the value (source not 'none')",
        code_sources=("proyecto1/core/cost_scale.py::resolve_ongoing_charge", f"{_SM1}::ogc_judgement", f"{_SM1}::ogc_distance", f"{_SM1}::ogc_state"),
        feeders=_OGC_LOADERS + (f"{_PL}::_ogc_m1_issues", f"{_PL}::run_block"), loaders=_OGC_LOADERS,
        controls=("config:FACTSHEET_M1_OGC_ENABLED",), columns=("ongoing_charge_recurrent",)),
    SourcePolicy(
        attribute="One_Off_Fees", semantics="DECLARED", primary=("kiid_text",), secondary_sources=("factsheet_db",),
        allowed_states=(), source_column=None, m1_status="enforced:FACTSHEET_M1_FEE_ENABLED", m2_status="forbidden",
        divergence_code="FEE_SRC_DIVERGENCE", divergence_level=DIVERGENCE_LEVEL, materiality="0", derived_attributes=(),   # owner, log 3608
        conflict_rule="the KID entry / exit cost rows (maxima); the DB terms' entry_applied_pct is what the distributor charges, a cross-check, "
                      "never a replacement; the factsheet prints no exit fee. M1: an applied entry fee ABOVE the KID maximum (pp), PRIIPs KID only, "
                      "this pass's extraction only",
        code_sources=(f"{_KP}::_detect_entry_fee", f"{_KP}::_detect_exit_fee", f"{_SM1}::fee_judgement", f"{_SM1}::fee_distance", f"{_SM1}::fee_state"),
        feeders=_FEE_LOADERS + (f"{_PL}::_fee_m1_issues", f"{_PL}::run_block"), loaders=_FEE_LOADERS,
        controls=("config:FACTSHEET_M1_FEE_ENABLED",), columns=("entry_fee_pct", "exit_fee_pct")),
    SourcePolicy(
        attribute="Investment_Focus", semantics="DECLARED", primary=("kiid_text", "fund_name"), secondary_sources=("factsheet_db",),
        allowed_states=(), source_column=None, m1_status="enforced:FACTSHEET_M1_IFOCUS_ENABLED", m2_status="forbidden",
        divergence_code="IFOC_SRC_DIVERGENCE", divergence_level=DIVERGENCE_LEVEL, materiality="0.9", derived_attributes=(),   # owner ruling log 3610, ON log 3613
        conflict_rule="the characterizer on KIID text and name; the factsheet sector breakdown is exposure, a cross-check of the declared focus. "
                      "M1: the largest GICS share of a fund declared 'Broad' (the no-theme default, judged only through EXC-IFOC-BROAD), Renta Variable only",
        code_sources=(f"{_FC}::detect_investment_focus", f"{_FC}::documentary_focus", f"{_SM1}::ifocus_judgement", f"{_SM1}::ifocus_distance",
                      f"{_SM1}::ifocus_state", f"{_SM1}::ifocus_documentary"),
        feeders=_IFOC_LOADERS + (f"{_PL}::_ifocus_m1_issues", f"{_PL}::run_block"), loaders=_IFOC_LOADERS,
        controls=("config:FACTSHEET_M1_IFOCUS_ENABLED",), columns=("investment_focus",)),
    SourcePolicy(
        attribute="Sector_Focus", semantics="DECLARED", primary=("kiid_text", "fund_name"), secondary_sources=("factsheet_db",),
        allowed_states=(), source_column=None, m1_status="enforced:FACTSHEET_M1_SECTOR_ENABLED", m2_status="forbidden",
        divergence_code="SECT_SRC_DIVERGENCE", divergence_level=DIVERGENCE_LEVEL, materiality="0.9", derived_attributes=(),   # owner, log 3610
        conflict_rule="the characterizer, only for Investment_Focus = 'Sector' (NULL otherwise by design); the factsheet sector breakdown is a cross-check. "
                      "M1: the largest GICS share outside the focus's sectors, Renta Variable only, only when the documentary chain gives the final value",
        code_sources=(f"{_FC}::detect_sector_focus", f"{_FC}::documentary_focus", f"{_FC}::detect_theme_documentary", f"{_SM1}::sector_judgement",
                      f"{_SM1}::sector_distance", f"{_SM1}::sector_state", f"{_SM1}::sector_shares", f"{_SM1}::sector_documentary"),
        feeders=_SECT_LOADERS + (f"{_PL}::_sector_m1_issues", f"{_PL}::run_block"), loaders=_SECT_LOADERS,
        controls=("config:FACTSHEET_M1_SECTOR_ENABLED",), columns=("sector_focus",)),
    SourcePolicy(
        attribute="Class_Access_KID", semantics="DECLARED", primary=("kiid_text",), secondary_sources=("factsheet_db",),
        allowed_states=(), source_column=None, m1_status="enforced:FACTSHEET_M1_ACCESS_ENABLED", m2_status="forbidden",
        divergence_code="ACC_SRC_DIVERGENCE", divergence_level=DIVERGENCE_LEVEL, materiality="0.5", derived_attributes=(),   # owner, log 3613
        conflict_rule="the KID's investor restriction and minimum (FND-0475 S3); the DB terms' min_initial is a different fact (what the distributor "
                      "requires), compared, never merged. M1: the relative gap between the minimum this pass's KID text states and DB's latest "
                      "minimum, same unit only (the restriction has no DB counterpart)",
        code_sources=("proyecto1/core/kid_access_terms.py::kid_access_terms", f"{_SM1}::access_judgement", f"{_SM1}::access_distance",
                      f"{_SM1}::access_state", f"{_SM1}::kid_min_reading"),
        feeders=_ACC_LOADERS + (f"{_PL}::_access_m1_issues", f"{_PL}::run_block"), loaders=_ACC_LOADERS,
        controls=("config:FACTSHEET_M1_ACCESS_ENABLED",),
        columns=("investor_restriction", "kid_min_initial", "kid_min_ccy")),
    # ── NAV valid-from (FND-0517): from which date a class's NAV is its own; not a fund_master column (silver.fund_nav_valid_from, S2)
    SourcePolicy(
        attribute="NAV_Valid_From", semantics="DECLARED", primary=("kiid_text",), secondary_sources=("factsheet_db",),
        allowed_states=(), source_column=None, m1_status="planned:FND-0517", m2_status="planned:FND-0517",
        divergence_code=None, divergence_level=None, materiality="planned:FND-0517", derived_attributes=(),
        conflict_rule="a class-level KIID launch date decides (kiid_class_launch); without one, the DB factsheet launch date acts only through "
                      "EXC-NAVVF-LU-VINTAGE (the ISIN vintage corroborates it); REVIEW / FLAG never cut; bronze NAV is never deleted",
        code_sources=("proyecto1/core/kiid_class_launch.py::class_launch", "shared/nav_valid.py::decide"),
        controls=("config:NAV_VALID_FROM_ENABLED",)),
)

# fund_master columns the selection path reads that need no source policy, each with its reason (§8). The test fails on a selection column that is
# neither governed nor listed here, and on an entry the selection path no longer reads.
SELECTION_EXEMPT: dict = {
    "isin": "identity key",
    "fund_name": "identity and display; the official name is itself a primary signal (section 1), not a classified attribute",
    "management_company": "the manager named by the master list / harvest load (pipeline), not extracted from the KIID; the DB factsheet profile "
                          "stores no manager field",
    "fund_family_id": "a grouping built from the share classes (fund_family_builder), not a sourced fact",
    "srri_quality_flag": "a flag on how the SRRI was validated; SRRI itself has a policy",
    "in_current_universe": "universe membership (master list, NAV quarantine): out of scope of this norm (section 0)",
    "data_quality_flag": "the DQ output of P1 itself, not a fund fact",
    "created_at": "technical row timestamp",
    "benchmark_type": "no DB factsheet counterpart; read only by the PIT study pit_p35a_prep",
    "style_profile": "no DB factsheet counterpart; read only by the PIT study pit_p35a_prep",
    "strategy": "read only by the report warning block (report_warnings, WARN only: it never selects, ranks or blocks); its undercount of "
                "index trackers is FND-0494",
    "kid_exit_basis": "an exit term the KID states (kid_exit_terms.py, FND-0495); the DB factsheet publishes no dealing frequency, notice or lock-up",
    "kid_dealing_interval_bd": "an exit term the KID states (FND-0495); no DB factsheet counterpart",
    "kid_redemption_notice_bd": "an exit term the KID states (FND-0495); no DB factsheet counterpart",
}

EXCEPTIONS: tuple = (
    SourceException(
        id="EXC-CQ-PRUDENTIAL", attribute="Credit_Quality",
        rule="the factsheet tier raises a name-derived 'Investment Grade' or 'Mixed' to 'High Yield' (HY_rated >= T_hy, with hysteresis); a name / KIID High Yield is never lowered",
        owner_decision="owner 2026-12-05, FND-0402 (Credit_Quality = effective exposure, prudential: it feeds the Defensiva High Yield hard filter)",
        status="enforced:CREDIT_QUALITY_FACTSHEET_ENABLED",
        code_sources=(f"{_CU}::resolve_credit_quality_factsheet",), feeders=(f"{_PL}::_credit_factsheet_context",),
        loaders=(f"{_PL}::_credit_factsheet_context",), controls=("config:CREDIT_QUALITY_FACTSHEET_ENABLED",)),
    SourceException(
        id="EXC-HDG-KEEP", attribute="Hedging_Policy",
        rule="the factsheet's own-class hedge marker KEEPS a stored 'Hedged' that no KIID / name / characterizer signal reproduces; it never creates or changes a value",
        owner_decision="owner order 2026-12-05, FND-0325 (HEDGING_RETRACTION_ENABLED ON, commit 404aad0; logs 3488-3489)",
        status="enforced:HEDGING_RETRACTION_ENABLED",
        code_sources=(f"{_KP}::hedging_retraction", f"{_KP}::decide_hedging_retraction"),
        feeders=("proyecto1/harvest/p1_factsheet_sync.py::factsheet_hedge_evidence", f"{_PL}::run_block"),
        loaders=("proyecto1/harvest/p1_factsheet_sync.py::factsheet_hedge_evidence",),
        controls=("config:HEDGING_RETRACTION_ENABLED",)),
    SourceException(
        id="EXC-IFOC-BROAD", attribute="Investment_Focus",
        rule="M1 judges the no-theme default 'Broad' (a DEFAULT, which norm section 5 leaves unjudged) against the factsheet's largest GICS sector share; "
             "an INFO row only, it never writes the focus",
        owner_decision="owner ruling 2026-12-06, FND-0484 log 3610 (judge Broad at 0.9; measured: about 30 RV Broad funds above 0.9 in one sector)",
        status="enforced:FACTSHEET_M1_IFOCUS_ENABLED",
        code_sources=(f"{_SM1}::ifocus_judgement", f"{_SM1}::ifocus_state"),
        feeders=_IFOC_LOADERS + (f"{_PL}::_ifocus_m1_issues", f"{_PL}::run_block"), loaders=_IFOC_LOADERS,
        controls=("config:FACTSHEET_M1_IFOCUS_ENABLED",)),
    SourceException(
        id="EXC-NAT-ARB1", attribute="Fund_Nature",
        rule="a KIID nature vote that no other signal backs yields to two independent signals (name / KIID benchmark / Morningstar asset_class) agreeing on another nature, "
             "unless the realised volatility fits that nature worse; explicit-rule natures and the RF split are never arbitrated",
        owner_decision="FND-0288 (ARB-1), measured over the whole universe before adoption",
        status="enforced",
        code_sources=(f"{_CU}::resolve_nature_evidence",),
        feeders=(f"{_FB}::_load_family_evidence", f"{_PL}::run_block"), loaders=(f"{_FB}::_load_family_evidence",)),
    SourceException(
        id="EXC-NAT-SRRI-NAV", attribute="Fund_Nature",
        rule="P1 reads the P2 realised-volatility band (fund_metrics.srri_nav) to veto / arbitrate Fund_Nature, never to derive it; no NAV = ex-ante-only classification",
        owner_decision="accepted 2026-07-17 (AGENTS.md bounded P1 <- P2 exception; PRINCIPIOS_DISENO.md P#6 scope)",
        status="enforced",
        code_sources=(f"{_CU}::resolve_nature_evidence", f"{_CU}::realised_vol_band"),
        feeders=(f"{_FB}::_load_family_evidence", f"{_PL}::run_block"), loaders=(f"{_FB}::_load_family_evidence",)),
    SourceException(
        id="EXC-BM-MORNINGSTAR", attribute="Benchmark_Asset_Class",
        rule="when both fund_benchmarks rows exist, the MORNINGSTAR asset_class prevails over the KIID one (except a NULL Morningstar class)",
        owner_decision="owner decision 2026-09-26 (MODELO_SEMANTICO.md section 7: the two labels answer different questions)",
        status="enforced",
        code_sources=("proyecto1/core/benchmark_normalizer.py::merge_benchmark_sources",),
        feeders=(f"{_FB}::_load_family_evidence", f"{_PL}::run_block"), loaders=(f"{_FB}::_load_family_evidence",)),
    SourceException(
        id="EXC-NAVVF-LU-VINTAGE", attribute="NAV_Valid_From",
        rule="with no class-level KIID launch date, the DB factsheet launch date sets the NAV valid-from date only where the LU ISIN vintage corroborates "
             "it (held-out precision 89.6 %, under the 90 % bar for a second signal) and is not more than 2 years after the vintage edge; other prefixes: no cut",
        owner_decision="owner ruling 2026-12-21, FND-0517 S0 decisions (item 1: LU accepted at 89.6 % as an explicit exception; item 2: FR rejected)",
        status="planned:FND-0517",
        code_sources=("shared/nav_valid.py::decide", "shared/isin_vintage.py::calibrate", "shared/isin_vintage.py::younger_than_first_nav"),
        controls=("config:NAV_VALID_FROM_ENABLED",)),
)

# The closed divergence-code catalogue, derived from the policies (one derivation, no second literal).
DIVERGENCE_CODES: dict = {p.divergence_code: p.divergence_level for p in POLICIES if p.divergence_code}

_BY_ATTRIBUTE = {p.attribute: p for p in POLICIES}


def governed_columns() -> dict:
    """{fund_master column: policy attribute} for every column a policy governs: its `columns`, its source column and its derived attributes."""
    out: dict = {}
    for p in POLICIES:
        for c in p.columns + ((p.source_column,) if p.source_column else ()) + tuple(d.lower() for d in p.derived_attributes):
            out[c] = p.attribute
    return out


def policy(attribute: str) -> SourcePolicy:
    """The policy of `attribute`; KeyError for an attribute the norm does not cover."""
    return _BY_ATTRIBUTE[attribute]


def state_of_stored(source_column: str, literal: Optional[str]) -> str:
    """The evidence state of a stored source literal (§2): NULL = NOT_DISCOVERED; an unknown literal raises (never guessed)."""
    if literal is None:
        return NOT_DISCOVERED
    return SOURCE_VALUE_STATE[source_column][literal]


def _status_live(status: str, switches: Optional[Mapping[str, bool]]) -> bool:
    if status == "enforced":
        return True
    sw = switch_of(status)
    return bool(sw and switches and switches.get(sw))


def secondary_may_act(attribute: str, state: str, candidate_source: Optional[str] = None, *,
                      switches: Optional[Mapping[str, bool]] = None) -> bool:
    """Whether the ORDINARY M2 flow may let a secondary source write `attribute` in `state` (§3). Never True in EVIDENCED or WRONG_DOC, never for an
    attribute without a source column, never for a planned / forbidden M2, and for a switched M2 only when the caller passes its switch as ON
    (`switches`, e.g. {"CREDIT_QUALITY_FACTSHEET_ENABLED": True}; omitted = OFF, fail-safe). Registered exceptions are NOT reached here: active_exceptions()."""
    p = _BY_ATTRIBUTE.get(attribute)
    if p is None or state in FORBIDDEN_SECONDARY_STATES or state not in p.allowed_states or not p.source_column:
        return False
    if candidate_source is not None and candidate_source not in p.secondary_sources:
        return False
    return _status_live(p.m2_status, switches)


def materiality_threshold(attribute: str) -> Optional[float]:
    """The calibrated materiality of `attribute` as a distance threshold (a divergence is a distance ABOVE it): 'exact' = 0.0 (any difference of a
    categorical value), a number = itself; None while it is 'planned:FND-nnnn' / 'not_a_defect' (uncalibrated: nothing is emitted, §4)."""
    m = _BY_ATTRIBUTE[attribute].materiality
    if m == "exact":
        return 0.0
    try:
        return float(m)
    except ValueError:
        return None


def m1_may_emit(attribute: str, switches: Optional[Mapping[str, bool]] = None) -> bool:
    """Whether the M1 cross-check of `attribute` may emit its divergence rows (§4): a policy with an INFO divergence code, a calibrated materiality and a
    live M1 status ('enforced', or 'enforced:<SWITCH>' / 'dormant:<SWITCH>' with the switch passed as ON; omitted = OFF, fail-safe)."""
    p = _BY_ATTRIBUTE.get(attribute)
    if p is None or not p.divergence_code or p.divergence_level != DIVERGENCE_LEVEL or materiality_threshold(attribute) is None:
        return False
    return _status_live(p.m1_status, switches)


def active_exceptions(attribute: str, switches: Optional[Mapping[str, bool]] = None) -> tuple:
    """The registered exceptions of `attribute` that are live: 'enforced', or switched with the switch passed as ON. Evaluated apart from M2 (§6)."""
    return tuple(e for e in EXCEPTIONS if e.attribute == attribute and _status_live(e.status, switches))
