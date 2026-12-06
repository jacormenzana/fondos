# shared/source_policy.py
# -*- coding: utf-8 -*-
"""Machine mirror of doc/reglas/NORMAS_FUENTES_EVIDENCIA.md: which source may set a fund attribute, in which evidence state, and what a
disagreement between sources produces. Pure (standard library only, R-7); nothing here reads the database or shared.config.

The document is canonical for the rules; this module is their executable form and tests/test_source_policy.py keeps the two equal, checks that every
named function exists (by AST, no import) and scans proyecto1/ and shared/ so that every production use of a non-KIID source is claimed here or on the
test's ingestion allow-list (FND-0482).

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

    def __post_init__(self):
        where = f"SourcePolicy {self.attribute}"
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

POLICIES: tuple = (
    SourcePolicy(
        attribute="Credit_Quality", semantics="EFFECTIVE", primary=("kiid_text", "fund_name"), secondary_sources=("factsheet_db",),
        allowed_states=(DEFAULT, NOT_DISCOVERED, INDETERMINATE, SECONDARY_HELD), source_column="credit_quality_source",
        m1_status="planned:FND-0482", m2_status="dormant:CREDIT_QUALITY_FACTSHEET_ENABLED",
        divergence_code="CQ_SRC_DIVERGENCE", divergence_level=DIVERGENCE_LEVEL, materiality="planned:FND-0482", derived_attributes=(),
        conflict_rule="name / KIID evidence persists; the factsheet moves an evidenced value only through EXC-CQ-PRUDENTIAL",
        code_sources=(f"{_CU}::resolve_credit_quality", f"{_CU}::resolve_credit_quality_factsheet"),
        feeders=(f"{_PL}::_credit_factsheet_context", f"{_PL}::run_block", f"{_CB}::load_latest", f"{_CB}::load_stored_pairs", f"{_CB}::watch"),
        loaders=(f"{_PL}::_credit_factsheet_context", f"{_CB}::load_latest", f"{_CB}::load_stored_pairs", f"{_CB}::watch"),
        controls=("config:CREDIT_QUALITY_FACTSHEET_ENABLED",)),
    SourcePolicy(
        attribute="Geography", semantics="DECLARED", primary=("kiid_text", "fund_name", "kiid_benchmark"), secondary_sources=("factsheet_db",),
        allowed_states=(DEFAULT, NOT_DISCOVERED, INDETERMINATE, SECONDARY_HELD), source_column="geography_source",
        m1_status="planned:FND-0482", m2_status="planned:FND-0442",
        divergence_code="GEO_SRC_DIVERGENCE", divergence_level=DIVERGENCE_LEVEL, materiality="planned:FND-0482",
        derived_attributes=("Investment_Universe", "Development_Status"),
        conflict_rule="KIID text, then name, then the KIID mandate phrase, then a single-region equity index; the factsheet fills only an unevidenced value "
                      "after two agreeing editions",
        code_sources=(f"{_CU}::derive_geography_source",),
        controls=("config:GEO_MANDATE_FALLBACK_ENABLED",)),
    SourcePolicy(
        attribute="Hedging_Policy", semantics="DECLARED", primary=("kiid_text", "fund_name"), secondary_sources=("factsheet_db",),
        allowed_states=(), source_column=None, m1_status="planned:FND-0482", m2_status="planned:FND-0483",
        divergence_code=None, divergence_level=None, materiality="planned:FND-0482", derived_attributes=(),
        conflict_rule="KIID text then name; the factsheet only keeps a stored 'Hedged' (EXC-HDG-KEEP), never writes one",
        code_sources=(f"{_KP}::derive_hedging_policy",)),
    SourcePolicy(
        attribute="Asset_Currency", semantics="UNDECIDED", primary=("kiid_text", "fund_name"), secondary_sources=("factsheet_db",),
        allowed_states=(), source_column=None, m1_status="planned:FND-0482", m2_status="planned:FND-0483",
        divergence_code=None, divergence_level=None, materiality="planned:FND-0482", derived_attributes=(),
        conflict_rule="KIID text and name; no secondary source until its source column exists (FND-0483)",
        code_sources=(f"{_CU}::detect_asset_currency_from_kiid_text", f"{_CU}::detect_asset_currency_from_name")),
    SourcePolicy(
        attribute="Fund_Nature", semantics="DECLARED", primary=("kiid_text", "fund_name", "kiid_benchmark"),
        secondary_sources=("morningstar", "p2_realized"), allowed_states=(), source_column=None,
        m1_status="planned:FND-0482", m2_status="forbidden",
        divergence_code=None, divergence_level=None, materiality="planned:FND-0482", derived_attributes=(),
        conflict_rule="KIID-primary vote; a secondary source never derives the nature, it can only arbitrate through EXC-NAT-ARB1 / EXC-NAT-SRRI-NAV",
        code_sources=(f"{_CU}::resolve_nature_evidence",),
        feeders=(f"{_FB}::_load_family_evidence", f"{_FB}::correct_family_inconsistencies", f"{_PL}::run_block"),
        loaders=(f"{_FB}::_load_family_evidence",)),
    SourcePolicy(
        attribute="Benchmark_Asset_Class", semantics="EFFECTIVE", primary=("kiid_benchmark",), secondary_sources=("morningstar",),
        allowed_states=(), source_column=None, m1_status="not_a_defect", m2_status="forbidden",
        divergence_code=None, divergence_level=None, materiality="not_a_defect", derived_attributes=(),
        conflict_rule="fund_benchmarks.asset_class: MORNINGSTAR prevails (EXC-BM-MORNINGSTAR); a KIID row fills a NULL Morningstar class; "
                      "a non-null disagreement is not a defect (SC-H weighs both)",
        code_sources=("proyecto1/core/benchmark_normalizer.py::merge_benchmark_sources",),
        feeders=(f"{_FB}::_load_family_evidence", f"{_PL}::run_block")),
)

EXCEPTIONS: tuple = (
    SourceException(
        id="EXC-CQ-PRUDENTIAL", attribute="Credit_Quality",
        rule="the factsheet tier raises a name-derived 'Investment Grade' or 'Mixed' to 'High Yield' (HY_rated >= T_hy, with hysteresis); a name / KIID High Yield is never lowered",
        owner_decision="owner 2026-12-05, FND-0402 (Credit_Quality = effective exposure, prudential: it feeds the Defensiva High Yield hard filter)",
        status="dormant:CREDIT_QUALITY_FACTSHEET_ENABLED",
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
        code_sources=(f"{_CU}::resolve_nature_evidence",),
        feeders=(f"{_FB}::_load_family_evidence", f"{_PL}::run_block"), loaders=(f"{_FB}::_load_family_evidence",)),
    SourceException(
        id="EXC-BM-MORNINGSTAR", attribute="Benchmark_Asset_Class",
        rule="when both fund_benchmarks rows exist, the MORNINGSTAR asset_class prevails over the KIID one (except a NULL Morningstar class)",
        owner_decision="owner decision 2026-09-26 (MODELO_SEMANTICO.md section 7: the two labels answer different questions)",
        status="enforced",
        code_sources=("proyecto1/core/benchmark_normalizer.py::merge_benchmark_sources",),
        feeders=(f"{_FB}::_load_family_evidence", f"{_PL}::run_block"), loaders=(f"{_FB}::_load_family_evidence",)),
)

# The closed divergence-code catalogue, derived from the policies (one derivation, no second literal).
DIVERGENCE_CODES: dict = {p.divergence_code: p.divergence_level for p in POLICIES if p.divergence_code}

_BY_ATTRIBUTE = {p.attribute: p for p in POLICIES}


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


def active_exceptions(attribute: str, switches: Optional[Mapping[str, bool]] = None) -> tuple:
    """The registered exceptions of `attribute` that are live: 'enforced', or switched with the switch passed as ON. Evaluated apart from M2 (§6)."""
    return tuple(e for e in EXCEPTIONS if e.attribute == attribute and _status_live(e.status, switches))
