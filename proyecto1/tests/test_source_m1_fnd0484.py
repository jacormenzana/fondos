# proyecto1/tests/test_source_m1_fnd0484.py
# -*- coding: utf-8 -*-
"""FND-0484 slice 1: the M1 cross-checks of the FX trio against the DB factsheet (proyecto1/core/source_m1.py). Pure (R-7: no pipeline.py, no DB).
Covers: the evidence state from the pass's own derivation; the three distances (exact class currency, a PRESENT own-class hedge marker only, the
currency breakdown share); the currency label map (R-1, classify_utils); the registry wiring (switch OFF, INFO codes, Asset_Currency uncalibrated)."""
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
from shared import source_policy as sp  # noqa: E402
from shared.factsheet_evidence import divergence as dv  # noqa: E402
from shared.factsheet_evidence import measures as ms  # noqa: E402
from core import source_m1 as m1  # noqa: E402
from core.classify_utils import factsheet_currency_iso  # noqa: E402

AS_OF = date(2026, 11, 11)
PROFILE = {"as_of": AS_OF, "currency": "EUR", "parser_version": "fmdb_fields 2"}


def cur(rows):
    e = ms.measure_edition(rows, m1.CURRENCY_SPEC)
    e["as_of"] = AS_OF
    return e


def judge(final, derived, *, profile=PROFILE, own=None, edition=None):
    return {j.attribute: j for j in m1.fx_judgements("LU0000000001", final=final, derived=derived, profile=profile, own_names=own,
                                                     currency_edition=edition)}


# ── switch, registry ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_fx_is_on_by_owner_order_and_registered_as_enforced_info():
    assert cfg.FACTSHEET_M1_FX_ENABLED is True                                # owner order 2026-12-06, FND-0484 log 3586
    for a, code in (("Fund_Currency", "FCY_SRC_DIVERGENCE"), ("Hedging_Policy", "HDG_SRC_DIVERGENCE"), ("Asset_Currency", "ACY_SRC_DIVERGENCE")):
        p = sp.policy(a)
        assert p.m1_status == f"enforced:{m1.FX_SWITCH}" and p.divergence_code == code and p.divergence_level == "INFO"
        assert not sp.m1_may_emit(a)                                         # switch omitted = OFF
        assert not sp.m1_may_emit(a, {m1.FX_SWITCH: False})
    assert sp.m1_may_emit("Fund_Currency", {m1.FX_SWITCH: True}) and sp.m1_may_emit("Hedging_Policy", {m1.FX_SWITCH: True})
    assert sp.materiality_threshold("Asset_Currency") is None and not sp.m1_may_emit("Asset_Currency", {m1.FX_SWITCH: True})


# ── evidence state ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("final, derived, state", [
    ("Hedged", "HEDGED", sp.EVIDENCED), ("USD", "usd", sp.EVIDENCED), (None, "USD", sp.NOT_DISCOVERED),
    ("Unhedged", None, sp.UNREPRODUCED),                 # the natural-currency default: no primary signal of this pass
    ("EUR", "USD", sp.UNREPRODUCED),
])
def test_primary_state(final, derived, state):
    assert m1.primary_state(final, derived) == state


# ── Fund_Currency ───────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_fund_currency_exact_divergence_and_convergence():
    js = judge({"Fund_Currency": "USD"}, {"Fund_Currency": "USD"})
    j = js["Fund_Currency"]
    assert (j.outcome, j.distance, j.secondary_value, j.as_of, j.extractor_version) == (dv.DIVERGED, 1.0, "EUR", AS_OF, "fmdb_fields 2")
    assert judge({"Fund_Currency": "EUR"}, {"Fund_Currency": "EUR"})["Fund_Currency"].outcome == dv.CONVERGED
    assert judge({"Fund_Currency": "EUR"}, {"Fund_Currency": "EUR"}, profile=None)["Fund_Currency"].reason == "no_secondary"
    assert judge({"Fund_Currency": "EUR"}, {"Fund_Currency": None})["Fund_Currency"].reason == "primary_unreproduced"


# ── Hedging_Policy ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_hedging_only_a_present_marker_is_evidence():
    assert m1.hedging_distance("Unhedged", "HEDGED") == 1.0
    assert m1.hedging_distance("HEDGED", "HEDGED") == 0.0
    assert m1.hedging_distance("Hedged", m1.NO_MARKER) is None          # a class name without H is not an unhedged class
    assert m1.hedging_distance("Unhedged", "AMBIGUOUS") is None


def test_hedging_judgement_from_own_names():
    hp = {"Hedging_Policy": "Unhedged"}, {"Hedging_Policy": "UNHEDGED"}
    j = judge(*hp, own=["FUND X A ACC (EUR HDG)"])["Hedging_Policy"]       # the marker regex is classify_utils' (FND-0325)
    assert (j.secondary_value, j.outcome) == ("HEDGED", dv.DIVERGED)
    assert judge({"Hedging_Policy": "Hedged"}, {"Hedging_Policy": "HEDGED"}, own=["FUND X A ACC (EUR HDG)"])["Hedging_Policy"].outcome == dv.CONVERGED
    assert judge(*hp, own=["FUND X A EUR ACC"])["Hedging_Policy"].reason == "distance_abstains"
    assert judge(*hp, own=None)["Hedging_Policy"].reason == "no_secondary"   # no stored factsheet text


# ── Asset_Currency ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_currency_labels_map_to_iso_without_guessing():
    assert factsheet_currency_iso("United States Dollar") == "USD"
    assert factsheet_currency_iso("  pound   sterling ") == "GBP"
    assert factsheet_currency_iso("Paraguayan guaraní") == "PYG" and factsheet_currency_iso("Icelandic króna") == "ISK"
    assert factsheet_currency_iso("Other") is None and factsheet_currency_iso("WIR Bank") is None and factsheet_currency_iso(None) is None


def test_currency_edition_validity():
    assert cur([("United States Dollar", 2339.92)])["invalid_reason"] == "row_above_max"
    e = cur([("Euro", 60.0), ("United States Dollar", 40.0), ("Euro", -3.0)])
    assert e["valid"] and e["shares"] == {"EUR": 0.6, "USD": 0.4}


def test_asset_currency_distance():
    e = cur([("Euro", 60.0), ("United States Dollar", 40.0)])
    assert m1.asset_currency_distance("EUR", e) == pytest.approx(0.4)
    assert m1.asset_currency_distance("JPY", e) == pytest.approx(1.0)
    assert m1.asset_currency_distance("MCY", e) == pytest.approx(0.6)       # the largest known share
    assert m1.asset_currency_distance("EUR", cur([("Other", 70.0), ("Euro", 30.0)])) is None   # mostly unmapped
    assert m1.asset_currency_distance("EUR", cur([("Euro", 50.0)])) is None                      # invalid (sum out of band)
    assert m1.asset_currency_distance("EUR", None) is None


def test_asset_currency_never_emits_while_uncalibrated():
    js = judge({"Asset_Currency": "EUR"}, {"Asset_Currency": "EUR"}, edition=cur([("United States Dollar", 100.0)]))
    assert js["Asset_Currency"].reason == "materiality_uncalibrated"
    assert dv.emitted(js.values(), {m1.FX_SWITCH: True})[0] == []


def test_switch_on_emits_info_rows_only_for_the_calibrated_pair():
    js = judge({"Fund_Currency": "USD", "Asset_Currency": "EUR"}, {"Fund_Currency": "USD", "Asset_Currency": "EUR"},
               edition=cur([("United States Dollar", 100.0)]))
    issues, logs = dv.emitted(js.values(), {m1.FX_SWITCH: True})
    assert [(i[0], i[1], i[2]) for i in issues] == [("FCY_SRC_DIVERGENCE", "INFO", "INFO")]
    assert [r[1] for r in logs] == [dv.LOG_STEP]
    assert dv.emitted(js.values(), {m1.FX_SWITCH: False}) == ([], [])


# ── slice 2: Credit_Quality on the ported FND-0402 tier ──────────────────────────────────────────────────────────────────────────────────
from shared import credit_breakdown as cb  # noqa: E402

RFF = "Renta Fija Flexible"
P = cb.factsheet_params()
TODAY = date(2026, 12, 6)


def cq_ed(hy, ig, *, data_as_of=date(2026, 10, 1)):
    m = cb.edition_measures([("BB", hy), ("BBB", ig)], min_weight=-10.0, sum_min=80.0, sum_max=110.0)
    m["data_as_of"], m["as_of"] = data_as_of, AS_OF
    return m


def cq(value, source, edition, nature=RFF):
    return m1.cq_judgement("LU0000000001", value=value, source=source, nature=nature, edition=edition, params=P, today=TODAY)


def test_the_pipeline_reads_each_switch_by_its_literal_name():
    """pipeline.py reads the switches with literal getattr names (a computed name makes shared/test_impact treat config as read whole, so every config
    change would select the cycle end-to-end tests); this keeps the literals equal to source_m1's constants."""
    from pathlib import Path
    text = (Path(__file__).resolve().parents[1] / "core" / "pipeline.py").read_text(encoding="utf-8")
    for sw in (m1.FX_SWITCH, m1.CQ_SWITCH, m1.SRRI_SWITCH, m1.OGC_SWITCH, m1.NATURE_SWITCH, m1.FEE_SWITCH, m1.SECTOR_SWITCH,
               m1.IFOCUS_SWITCH, m1.ACCESS_SWITCH, m1.GEO_SWITCH):
        assert text.count(f'getattr(_cfg_m1, "{sw}", False)') == 2, sw
    assert "getattr(_cfg_m1, _m1." not in text


def test_cq_is_on_by_owner_order_enforced_info_exact():
    assert cfg.FACTSHEET_M1_CQ_ENABLED is True                                # owner order 2026-12-06, FND-0484 log 3586
    p = sp.policy("Credit_Quality")
    assert p.m1_status == f"enforced:{m1.CQ_SWITCH}" and p.materiality == "exact" and p.divergence_level == "INFO"
    assert not sp.m1_may_emit("Credit_Quality") and sp.m1_may_emit("Credit_Quality", {m1.CQ_SWITCH: True})


def test_credit_reading_is_the_tier_without_memory():
    assert m1.credit_reading(cq_ed(80, 20), RFF, P, TODAY) == "High Yield"
    assert m1.credit_reading(cq_ed(30, 70), RFF, P, TODAY) == "Mixed"
    assert m1.credit_reading(cq_ed(5, 95), RFF, P, TODAY) == "Investment Grade"
    assert m1.credit_reading(cq_ed(5, 95, data_as_of=date(2025, 1, 1)), RFF, P, TODAY) is None     # IG outside the freshness window: no reading
    assert m1.credit_reading(cq_ed(80, 20), "Renta Variable", P, TODAY) is None                     # no threshold for the nature
    assert m1.credit_reading(None, RFF, P, TODAY) is None


def test_credit_distance_counts_steps():
    assert m1.credit_distance("Investment Grade", "High Yield") == 2.0
    assert m1.credit_distance("Mixed", "High Yield") == 1.0
    assert m1.credit_distance("Not Applicable", "High Yield") is None


@pytest.mark.parametrize("source, state_reason", [("default", "primary_default"), ("factsheet", "primary_secondary_held"),
                                                  (None, "primary_not_discovered")])
def test_cq_m1_judges_evidenced_pairs_only(source, state_reason):
    assert cq("Investment Grade", source, cq_ed(80, 20)).reason == state_reason


def test_cq_m1_divergence_and_convergence():
    j = cq("Investment Grade", "name", cq_ed(80, 20))
    assert (j.outcome, j.distance, j.secondary_value) == (dv.DIVERGED, 2.0, "High Yield")
    issues, logs = dv.emitted([j], {m1.CQ_SWITCH: True})
    assert [(i[0], i[1]) for i in issues] == [("CQ_SRC_DIVERGENCE", "INFO")] and logs[0][1] == dv.LOG_STEP
    assert cq("High Yield", "kiid", cq_ed(80, 20)).outcome == dv.CONVERGED
    assert cq("Investment Grade", "name", cq_ed(5, 95, data_as_of=date(2025, 1, 1))).reason == "distance_abstains"
    assert cq("Investment Grade", "name", None).reason == "no_secondary"
    assert dv.emitted([j], {m1.CQ_SWITCH: False}) == ([], [])


# ── slice 3: SRRI (FACTSHEET_M1_SRRI_ENABLED, ships OFF) ─────────────────────────────────────────────────────────────────────────────────────
SPROF = {"as_of": AS_OF, "risk_level": 4, "parser_version": "fmdb_fields 2"}


def srri(final=4, extracted=4, status="MATCH", kid="PRIIPS_KID", profile=SPROF):
    return m1.srri_judgement("LU0000000001", final=final, extracted=extracted, validation_status=status, kid_format=kid, profile=profile)


def test_srri_is_on_by_owner_order_at_two_steps():
    assert cfg.FACTSHEET_M1_SRRI_ENABLED is True                              # owner order 2026-12-06, FND-0484 log 3593
    p = sp.policy("SRRI")
    assert p.m1_status == f"enforced:{m1.SRRI_SWITCH}" and p.divergence_code == "SRRI_SRC_DIVERGENCE" and sp.materiality_threshold("SRRI") == 1.0
    assert p.m2_status == "forbidden" and p.divergence_level == "INFO"
    assert not sp.m1_may_emit("SRRI") and sp.m1_may_emit("SRRI", {m1.SRRI_SWITCH: True})


@pytest.mark.parametrize("status, extracted, state", [
    ("MATCH", 4, sp.EVIDENCED), ("TEXT_ONLY", 4, sp.EVIDENCED), ("VISUAL_ONLY", "4", sp.EVIDENCED),
    ("CONFLICT", 4, sp.INDETERMINATE),                       # visual and textual readings disagree: never judged
    ("MATCH", 5, sp.UNREPRODUCED),                           # the final value is not this pass's extraction
    (None, 4, sp.UNREPRODUCED), ("NOT_AVAILABLE", None, sp.NOT_DISCOVERED),
])
def test_srri_state_is_this_pass_extraction(status, extracted, state):
    assert m1.srri_state(4 if state != sp.NOT_DISCOVERED else None, extracted, status) == state


def test_srri_diverges_from_two_steps_and_a_one_step_gap_is_time_lag_noise():
    out = srri(final=5)
    assert out.outcome == dv.SKIPPED                           # 5 is not the extraction (4): unreproduced
    one = srri(final=5, extracted=5)
    assert one.outcome == dv.CONVERGED and one.distance == 1.0 and dv.dq_issue(one) is None      # 1 step: no DQ row, a converged history line
    assert dv.log_row(one)[3].startswith("[SRRI_SRC_CONVERGED]")
    out = srri(final=6, extracted=6)
    assert out.outcome == dv.DIVERGED and out.distance == 2.0 and out.secondary_value == 4
    code, level, _, msg = dv.dq_issue(out)
    assert (code, level) == ("SRRI_SRC_DIVERGENCE", "INFO") and dv.parse_record(msg)["primary"] == 6 and dv.parse_record(msg)["materiality"] == 1.0
    assert srri().outcome == dv.CONVERGED


def test_srri_abstains_off_the_factsheet_scale_without_a_profile_and_on_conflict():
    assert srri(final=6, extracted=6, kid="UCITS_KIID").reason == "distance_abstains"     # a UCITS SRRI is another scale than the factsheet's SRI
    assert srri(final=6, extracted=6, kid=None).reason == "distance_abstains"
    assert srri(final=6, extracted=6, profile=None).reason == "no_secondary"
    assert srri(final=6, extracted=6, profile={**SPROF, "risk_level": None}).reason == "no_secondary"
    assert srri(final=6, extracted=6, status="CONFLICT").reason == "primary_indeterminate"


def test_srri_emits_only_with_its_switch():
    out = srri(final=6, extracted=6)
    assert dv.emitted([out]) == ([], [])
    issues, logs = dv.emitted([out], {m1.SRRI_SWITCH: True})
    assert [i[0] for i in issues] == ["SRRI_SRC_DIVERGENCE"] and len(logs) == 1



# ── slice 4: Ongoing_Charge (FACTSHEET_M1_OGC_ENABLED, ships OFF) ────────────────────────────────────────────────────────────────────────
OPROF = {"as_of": AS_OF, "ogc_pct": 1.50, "ogc_date": date(2026, 10, 31), "parser_version": "fmdb_fields 2"}


def ogc(value=0.015, source="management_fee", kid="PRIIPS_KID", profile=OPROF):
    return m1.ogc_judgement("LU0000000001", value=value, source=source, kid_format=kid, profile=profile)


def test_ogc_is_on_by_owner_order_at_a_tenth():
    assert cfg.FACTSHEET_M1_OGC_ENABLED is True                               # owner order 2026-12-06, FND-0484 log 3604
    p = sp.policy("Ongoing_Charge")
    assert p.m1_status == f"enforced:{m1.OGC_SWITCH}" and p.divergence_code == "OGC_SRC_DIVERGENCE" and p.divergence_level == "INFO"
    assert sp.materiality_threshold("Ongoing_Charge") == pytest.approx(0.10) and p.m2_status == "forbidden"
    assert not sp.m1_may_emit("Ongoing_Charge") and sp.m1_may_emit("Ongoing_Charge", {m1.OGC_SWITCH: True})


@pytest.mark.parametrize("value, source, state", [
    (0.015, "management_fee", sp.EVIDENCED), (0.015, "parser", sp.EVIDENCED),
    (None, "none", sp.NOT_DISCOVERED),                        # no clean candidate this pass: COALESCE keeps the stored value, M1 does not judge it
    (0.015, "none", sp.NOT_DISCOVERED), (0.015, None, sp.NOT_DISCOVERED),
])
def test_ogc_state_is_this_pass_resolution(value, source, state):
    assert m1.ogc_state(value, source) == state


def test_ogc_relative_gap_converges_within_and_diverges_above_the_materiality():
    out = ogc()
    assert out.outcome == dv.CONVERGED and out.distance == pytest.approx(0.0) and out.secondary_value == pytest.approx(0.015)
    near = ogc(value=0.0140)                                  # 1.40 % vs 1.50 %: 6.7 % relative
    assert near.outcome == dv.CONVERGED and near.distance == pytest.approx(0.1 / 1.5)
    far = ogc(value=0.0100)                                   # 1.00 % vs 1.50 %: 33 % relative
    assert far.outcome == dv.DIVERGED and far.distance == pytest.approx(1 / 3)
    code, level, _, msg = dv.dq_issue(far)
    rec = dv.parse_record(msg)
    assert (code, level) == ("OGC_SRC_DIVERGENCE", "INFO") and rec["primary"] == pytest.approx(0.01) and rec["primary_source"] == "kid:management_fee"
    assert rec["as_of"] == "2026-10-31"                       # the profile's ogc_date, not the edition date
    assert m1.ogc_distance("PRIIPS_KID")(0.0, 0.0) == 0.0


def test_ogc_abstains_off_priips_without_a_profile_and_without_a_resolution():
    assert ogc(kid="UCITS_KIID").reason == "distance_abstains"     # a UCITS OCF is an older document than the factsheet's figure
    assert ogc(kid=None).reason == "distance_abstains"
    assert ogc(profile=None).reason == "no_secondary"
    assert ogc(profile={**OPROF, "ogc_pct": None}).reason == "no_secondary"
    assert ogc(value=None, source="none").reason == "primary_not_discovered"
    assert m1.ogc_distance("PRIIPS_KID")(-0.01, 0.015) is None


def test_ogc_emits_only_with_its_switch():
    out = ogc(value=0.005)
    assert dv.emitted([out]) == ([], [])
    issues, logs = dv.emitted([out], {m1.OGC_SWITCH: True})
    assert [i[0] for i in issues] == ["OGC_SRC_DIVERGENCE"] and len(logs) == 1


def test_the_oc_resolution_runs_before_the_m1_hooks_and_the_dq_rollup():
    src = (Path(__file__).resolve().parents[1] / "core" / "pipeline.py").read_text(encoding="utf-8")
    resolved = src.index("_oc_value, _oc_source, _oc_fmt = _resolve_fund_oc(")
    hook = src.index("_dq_issues.extend(_ogc_m1_issues(")
    rollup = src.index('fund_master_record["Data_Quality_Flag"] = _finalize_data_quality_issues(')
    assert resolved < hook < rollup



# ── slice 5: Fund_Nature (FACTSHEET_M1_NATURE_ENABLED, ships OFF) ──────────────────────────────────────────────────────────────────────
def asset_ed(*rows):
    return {"as_of": AS_OF, "data_as_of": AS_OF, "rows": list(rows)}


EQUITY_ED = asset_ed(("Common Stock", 95.0), ("Cash", 5.0))
BOND_ED = asset_ed(("Corporate Bond", 60.0), ("Government Bonds", 35.0), ("Cash", 5.0))


def nat(final="Renta Variable", documentary="Renta Variable", edition=EQUITY_ED):
    return m1.nature_judgement("LU0000000001", final=final, documentary=documentary, edition=edition)


def test_nature_is_on_by_owner_order_at_three_quarters():
    assert cfg.FACTSHEET_M1_NATURE_ENABLED is True                            # owner order 2026-12-06, FND-0484 log 3608 (corrects 3605)
    p = sp.policy("Fund_Nature")
    assert p.m1_status == f"enforced:{m1.NATURE_SWITCH}" and p.divergence_code == "NAT_SRC_DIVERGENCE" and p.divergence_level == "INFO"
    assert sp.materiality_threshold("Fund_Nature") == pytest.approx(0.75) and p.m2_status == "forbidden"
    assert not sp.m1_may_emit("Fund_Nature") and sp.m1_may_emit("Fund_Nature", {m1.NATURE_SWITCH: True})


def test_equity_share_counts_only_known_assets_and_abstains_on_an_unclassed_edition():
    assert m1.equity_share(EQUITY_ED) == pytest.approx(0.95)
    assert m1.equity_share(asset_ed(("Common Stock", 50.0), ("Futures", 30.0), ("Cash", 20.0))) == pytest.approx(50 / 70, abs=1e-4)   # derivatives carry no class
    assert m1.equity_share(asset_ed(("Funds / ETFs", 80.0), ("Cash", 20.0))) is None          # a fund of funds: 20 % known, abstain
    assert m1.equity_share(asset_ed(("Common Stock", 40.0))) is None                          # sum out of band
    assert m1.equity_share(None) is None and m1.equity_share(asset_ed()) is None


@pytest.mark.parametrize("final, documentary, state", [
    ("Renta Variable", "Renta Variable", sp.EVIDENCED),
    ("Renta Fija Corto Plazo", "Renta Fija Flexible", sp.EVIDENCED),        # the same coarse class: a breakdown cannot tell the subtypes apart
    ("Renta Variable", "Mixtos", sp.UNREPRODUCED),                           # an arbitration or a family correction: not M1's business
    ("Renta Variable", None, sp.UNREPRODUCED), ("Mixtos", "Mixtos", sp.EVIDENCED), (None, "Renta Variable", sp.NOT_DISCOVERED),
])
def test_nature_state_is_the_documentary_vote(final, documentary, state):
    assert m1.nature_state(final, documentary) == state


def test_nature_diverges_when_the_majority_of_known_assets_contradicts_it():
    assert nat().outcome == dv.CONVERGED and nat().distance == pytest.approx(0.05)
    rv_on_bonds = nat(edition=BOND_ED)
    assert rv_on_bonds.outcome == dv.DIVERGED and rv_on_bonds.distance == pytest.approx(1.0)
    rf_on_equity = nat(final="Renta Fija Flexible", documentary="Renta Fija Flexible", edition=EQUITY_ED)
    assert rf_on_equity.outcome == dv.DIVERGED and rf_on_equity.distance == pytest.approx(0.95)
    assert nat(final="Monetario", documentary="Monetario", edition=BOND_ED).outcome == dv.CONVERGED
    code, level, _, msg = dv.dq_issue(rv_on_bonds)
    rec = dv.parse_record(msg)
    assert (code, level) == ("NAT_SRC_DIVERGENCE", "INFO") and rec["primary"] == "Renta Variable" and rec["secondary"] == 0.0


def test_nature_abstains_for_natures_a_breakdown_cannot_refute_and_without_a_usable_edition():
    for n in ("Mixtos", "Alternativo", "Estructurado", "Restantes"):
        assert nat(final=n, documentary=n, edition=BOND_ED).reason == "distance_abstains"
    assert nat(edition=None).reason == "no_secondary"
    assert nat(documentary="Mixtos").reason == "primary_unreproduced"


def test_nature_emits_only_with_its_switch():
    out = nat(edition=BOND_ED)
    assert dv.emitted([out]) == ([], [])
    issues, logs = dv.emitted([out], {m1.NATURE_SWITCH: True})
    assert [i[0] for i in issues] == ["NAT_SRC_DIVERGENCE"] and len(logs) == 1


def test_nature_documentary_vote_is_the_classifier_primary():
    from core.classify_utils import resolve_nature_evidence
    text = "The fund invests at least 75% of its assets in equities of European companies."
    assert m1.nature_documentary_vote(text, "Acme European Equity Fund A") == resolve_nature_evidence("acme european equity fund a", text)[2]["primary"]



# ── slice 6: One_Off_Fees, the entry fee (FACTSHEET_M1_FEE_ENABLED, ships OFF) ───────────────────────────────────────────────────────────
TERMS = {"as_of": date(2026, 11, 11), "entry_applied_pct": 0.0}


def fee(extracted=3.0, kid="PRIIPS_KID", terms=TERMS):
    return m1.fee_judgement("LU0000000001", extracted=extracted, kid_format=kid, terms=terms)


def test_fee_is_on_by_owner_order_at_any_excess():
    assert cfg.FACTSHEET_M1_FEE_ENABLED is True                               # owner order 2026-12-06, FND-0484 log 3608
    p = sp.policy("One_Off_Fees")
    assert p.m1_status == f"enforced:{m1.FEE_SWITCH}" and p.divergence_code == "FEE_SRC_DIVERGENCE" and p.divergence_level == "INFO"
    assert sp.materiality_threshold("One_Off_Fees") == 0.0 and p.m2_status == "forbidden"
    assert not sp.m1_may_emit("One_Off_Fees") and sp.m1_may_emit("One_Off_Fees", {m1.FEE_SWITCH: True})


def test_fee_charging_less_than_the_kid_maximum_never_diverges():
    assert fee().outcome == dv.CONVERGED and fee().distance == 0.0                     # DB applies 0 % against a 3 % maximum: the usual case
    assert fee(terms={**TERMS, "entry_applied_pct": 3.0}).outcome == dv.CONVERGED       # the maximum itself
    assert fee(extracted=0.0, terms={**TERMS, "entry_applied_pct": 0.0}).outcome == dv.CONVERGED


def test_fee_above_the_kid_maximum_diverges_in_percentage_points():
    out = fee(terms={**TERMS, "entry_applied_pct": 5.0})
    assert out.outcome == dv.DIVERGED and out.distance == pytest.approx(2.0)
    code, level, _, msg = dv.dq_issue(out)
    rec = dv.parse_record(msg)
    assert (code, level) == ("FEE_SRC_DIVERGENCE", "INFO") and rec["primary"] == 3.0 and rec["secondary"] == 5.0 and rec["as_of"] == "2026-11-11"


def test_fee_abstains_off_priips_without_terms_and_without_this_pass_extraction():
    assert fee(kid="UCITS_KIID", terms={**TERMS, "entry_applied_pct": 5.0}).reason == "distance_abstains"
    assert fee(terms=None).reason == "no_secondary"
    assert fee(terms={**TERMS, "entry_applied_pct": None}).reason == "no_secondary"
    assert fee(extracted=None).reason == "primary_not_discovered"                     # a CACHED pass: COALESCE keeps the stored maximum
    assert m1.fee_state(None) == sp.NOT_DISCOVERED and m1.fee_state(0.0) == sp.EVIDENCED


def test_fee_emits_only_with_its_switch():
    out = fee(terms={**TERMS, "entry_applied_pct": 5.0})
    assert dv.emitted([out]) == ([], [])
    issues, logs = dv.emitted([out], {m1.FEE_SWITCH: True})
    assert [i[0] for i in issues] == ["FEE_SRC_DIVERGENCE"] and len(logs) == 1



# ── slice 7: Sector_Focus (FACTSHEET_M1_SECTOR_ENABLED, ships OFF) ──────────────────────────────────────────────────────────────────────
def sector_ed(*rows):
    return {"as_of": AS_OF, "data_as_of": AS_OF, "rows": list(rows)}


BIOTECH_ED = sector_ed(("Health Care", 98.0), ("Not available", 2.0))
TECH_ED = sector_ed(("Information Technology", 70.0), ("Telecommunications", 20.0), ("Consumer Discretionary", 10.0))
AI_ED = sector_ed(("Information Technology", 40.0), ("Industrials", 30.0), ("Consumer Discretionary", 30.0))


def sect(final="Technology & Innovation", documentary="Technology & Innovation", nature="Renta Variable", edition=TECH_ED):
    return m1.sector_judgement("LU0000000001", final=final, documentary=documentary, nature=nature, edition=edition)


def test_sector_is_on_by_owner_order_at_nine_tenths():
    assert cfg.FACTSHEET_M1_SECTOR_ENABLED is True                            # owner order 2026-12-06, FND-0484 log 3610
    p = sp.policy("Sector_Focus")
    assert p.m1_status == f"enforced:{m1.SECTOR_SWITCH}" and p.divergence_code == "SECT_SRC_DIVERGENCE" and p.divergence_level == "INFO"
    assert sp.materiality_threshold("Sector_Focus") == pytest.approx(0.9) and p.m2_status == "forbidden"
    assert not sp.m1_may_emit("Sector_Focus") and sp.m1_may_emit("Sector_Focus", {m1.SECTOR_SWITCH: True})


def test_sector_shares_keep_only_gics_sectors_and_abstain_on_an_unclassed_edition():
    assert m1.sector_shares(BIOTECH_ED) == {"Health Care": 1.0}
    assert m1.sector_shares(sector_ed(("Government", 70.0), ("Financials", 30.0))) is None       # a bond fund: 30 % GICS-classed
    assert m1.sector_shares(None) is None


def test_a_dominant_foreign_sector_diverges_and_a_spread_thematic_fund_does_not():
    assert sect().outcome == dv.CONVERGED and sect().distance == pytest.approx(0.1)
    biotech = sect(edition=BIOTECH_ED)                        # a biotech fund labelled Technology & Innovation (the theme-detector defect, log 3609)
    assert biotech.outcome == dv.DIVERGED and biotech.distance == pytest.approx(1.0)
    assert sect(edition=AI_ED).outcome == dv.CONVERGED        # an AI fund spread over IT, industrials and consumer: no foreign sector dominates
    code, level, _, msg = dv.dq_issue(biotech)
    rec = dv.parse_record(msg)
    assert (code, level) == ("SECT_SRC_DIVERGENCE", "INFO") and rec["primary"] == "Technology & Innovation" and rec["secondary"] == "Health Care:1.0"
    assert sect(final="Energy & Resources", documentary="Energy & Resources", edition=sector_ed(("Materials", 60.0), ("Energy", 40.0))).outcome == dv.CONVERGED


def test_sector_abstains_off_equity_for_unmapped_focus_and_when_unreproduced():
    assert sect(nature="Renta Fija Flexible", edition=BIOTECH_ED).reason == "distance_abstains"
    assert sect(final="Multi-Theme", documentary="Multi-Theme", edition=BIOTECH_ED).reason == "distance_abstains"
    assert sect(documentary="Healthcare & Life Sciences", edition=BIOTECH_ED).reason == "primary_unreproduced"
    assert sect(edition=None).reason == "no_secondary"
    assert m1.sector_state(None, None) == sp.NOT_DISCOVERED


def test_sector_emits_only_with_its_switch():
    out = sect(edition=BIOTECH_ED)
    assert dv.emitted([out]) == ([], [])
    issues, logs = dv.emitted([out], {m1.SECTOR_SWITCH: True})
    assert [i[0] for i in issues] == ["SECT_SRC_DIVERGENCE"] and len(logs) == 1


def test_documentary_focus_is_the_characterizer_chain():
    from core.fund_characterizer import documentary_focus, detect_theme_documentary
    assert detect_theme_documentary("acme global equity fund", None, "Renta Variable") == "Core/General"
    assert detect_theme_documentary("acme global equity fund", None, "Monetario") is None
    theme, focus, sector = documentary_focus("acme global financials fund", None, "Renta Variable")
    assert focus in ("Broad", "Sector", "Thematic") and m1.sector_documentary("ACME GLOBAL FINANCIALS FUND", None, "Renta Variable") == sector


# ── slice 8: Investment_Focus (FACTSHEET_M1_IFOCUS_ENABLED, ships OFF; EXC-IFOC-BROAD) ───────────────────────────────────────────────────────────────
def ifoc(final="Broad", documentary="Broad", theme="Core/General", nature="Renta Variable", edition=BIOTECH_ED):
    return m1.ifocus_judgement("LU0000000001", final=final, documentary=documentary, theme=theme, nature=nature, edition=edition)


def test_ifocus_is_on_by_owner_order_at_nine_tenths():
    assert cfg.FACTSHEET_M1_IFOCUS_ENABLED is True                            # owner order 2026-12-06, FND-0484 log 3613
    p = sp.policy("Investment_Focus")
    assert p.m1_status == f"enforced:{m1.IFOCUS_SWITCH}" and p.divergence_code == "IFOC_SRC_DIVERGENCE" and p.divergence_level == "INFO"
    assert sp.materiality_threshold("Investment_Focus") == pytest.approx(0.9) and p.m2_status == "forbidden"
    assert not sp.m1_may_emit("Investment_Focus") and sp.m1_may_emit("Investment_Focus", {m1.IFOCUS_SWITCH: True})
    assert [e.id for e in sp.active_exceptions("Investment_Focus")] == []
    assert [e.id for e in sp.active_exceptions("Investment_Focus", {m1.IFOCUS_SWITCH: True})] == [m1.IFOCUS_EXCEPTION]


def test_a_broad_fund_dominated_by_one_sector_diverges_through_the_exception():
    out = ifoc()                                              # a 'Broad' default whose factsheet is all Health Care
    assert out.outcome == dv.DIVERGED and out.distance == pytest.approx(1.0) and out.primary_source == "default (EXC-IFOC-BROAD)"
    code, level, _, msg = dv.dq_issue(out)
    rec = dv.parse_record(msg)
    assert (code, level) == ("IFOC_SRC_DIVERGENCE", "INFO") and rec["primary"] == "Broad" and rec["secondary"] == "Health Care:1.0"
    assert ifoc(edition=AI_ED).outcome == dv.CONVERGED        # a broad fund spread over sectors: 0.4 is below 0.9
    assert ifoc(theme=None).outcome == dv.DIVERGED            # the no-theme default with no theme at all is the same DEFAULT


def test_ifocus_abstains_off_equity_for_sector_and_thematic_and_when_unreproduced():
    assert ifoc(nature="Renta Fija Flexible").reason == "distance_abstains"
    assert ifoc(final="Sector", documentary="Sector", theme="Biotechnology").reason == "distance_abstains"
    assert ifoc(final="Thematic", documentary="Thematic", theme="Artificial Intelligence").reason == "distance_abstains"
    assert ifoc(documentary="Sector").reason == "primary_unreproduced"
    assert ifoc(edition=None).reason == "no_secondary"
    assert m1.ifocus_state(None, None, None) == sp.NOT_DISCOVERED
    assert m1.ifocus_state("Broad", "Broad", "Core/General") == sp.DEFAULT
    assert m1.ifocus_state("Sector", "Sector", "Biotechnology") == sp.EVIDENCED


def test_ifocus_emits_only_with_its_switch():
    out = ifoc()
    assert dv.emitted([out]) == ([], [])
    issues, logs = dv.emitted([out], {m1.IFOCUS_SWITCH: True})
    assert [i[0] for i in issues] == ["IFOC_SRC_DIVERGENCE"] and len(logs) == 1


def test_ifocus_documentary_is_the_characterizer_chain():
    from core.fund_characterizer import documentary_focus
    theme, focus, _ = documentary_focus("acme global equity fund", None, "Renta Variable")
    assert m1.ifocus_documentary("ACME GLOBAL EQUITY FUND", None, "Renta Variable") == (theme, focus) == ("Core/General", "Broad")


# ── slice 9: Class_Access_KID (FACTSHEET_M1_ACCESS_ENABLED, ships OFF) ──────────────────────────────────────────────────────────────────────────────
KID_MIN = "Minimum initial investment: 100,000 EUR. Other text."


def acc(text=KID_MIN, terms=None):
    terms = {"as_of": AS_OF, "min_initial": 1_000_000.0, "min_ccy": "EUR", "min_source": "own_row"} if terms is None else terms
    return m1.access_judgement("LU0000000001", kiid_text=text, terms=terms)


def test_access_is_on_by_owner_order_at_one_half():
    assert cfg.FACTSHEET_M1_ACCESS_ENABLED is True                            # owner order 2026-12-06, FND-0484 log 3613
    p = sp.policy("Class_Access_KID")
    assert p.m1_status == f"enforced:{m1.ACCESS_SWITCH}" and p.divergence_code == "ACC_SRC_DIVERGENCE" and p.divergence_level == "INFO"
    assert sp.materiality_threshold("Class_Access_KID") == pytest.approx(0.5) and p.m2_status == "forbidden"
    assert not sp.m1_may_emit("Class_Access_KID") and sp.m1_may_emit("Class_Access_KID", {m1.ACCESS_SWITCH: True})


def test_kid_min_reading_is_kid_access_terms():
    assert m1.kid_min_reading(KID_MIN) == (100000.0, "EUR")
    assert m1.kid_min_reading("No minimum is stated here.") is None and m1.kid_min_reading(None) is None


def test_access_distance_is_the_relative_gap_in_one_unit():
    assert m1.access_distance("100000 EUR", "1e+06 EUR") == pytest.approx(0.9)
    assert m1.access_distance("5000 USD", "5000 USD") == 0.0 and m1.access_distance("0 EUR", "0 EUR") == 0.0
    assert m1.access_distance("5000 USD", "5000 EUR") is None          # another currency: a different measure, not a gap
    assert m1.access_distance("1 SHR", "6.01 EUR") is None and m1.access_distance(None, "1 EUR") is None


def test_a_different_minimum_diverges_and_the_same_converges():
    out = acc()
    assert out.outcome == dv.DIVERGED and out.distance == pytest.approx(0.9)
    code, level, _, msg = dv.dq_issue(out)
    rec = dv.parse_record(msg)
    assert (code, level) == ("ACC_SRC_DIVERGENCE", "INFO") and rec["primary"] == "100000 EUR" and rec["secondary"] == "1e+06 EUR"
    assert acc(terms={"as_of": AS_OF, "min_initial": 100000.0, "min_ccy": "EUR"}).outcome == dv.CONVERGED
    assert acc(text="No minimum here.").reason == "primary_not_discovered"
    assert acc(terms={}).reason == "no_secondary"
    assert acc(terms={"as_of": AS_OF, "min_initial": 100000.0, "min_ccy": "USD"}).reason == "distance_abstains"


def test_access_emits_only_with_its_switch():
    out = acc()
    assert dv.emitted([out]) == ([], [])
    issues, logs = dv.emitted([out], {m1.ACCESS_SWITCH: True})
    assert [i[0] for i in issues] == ["ACC_SRC_DIVERGENCE"] and len(logs) == 1


# ── slice 10: Geography, development axis (FACTSHEET_M1_GEO_ENABLED, ships OFF) ──────────────────────────────────────────
GEO_TODAY = date(2026, 12, 7)
GEO_PARAMS = {"min_mapped_share": 0.70, "domicile_max_share": 0.50, "max_age_days": 120, "today": GEO_TODAY}
GEO_T_EM = {"equity": 0.344, "bonds": 0.9816, "mixed": None}
EM_ROWS = [("China", 40.0), ("India", 20.0), ("United States", 30.0), ("Other", 10.0)]          # em 0.60, mapped 0.90


def geo_ed(rows=EM_ROWS, as_of=date(2026, 12, 1)):
    from shared.geo_breakdown import edition_measures
    return {**edition_measures(rows, sum_max=100.01), "as_of": as_of, "data_as_of": date(2026, 10, 31)}


def geo(geography="Global", development="Global/Mixed", source="kiid", nature="Renta Variable", edition=None, t_em=GEO_T_EM):
    return m1.geo_judgement("LU0000000001", geography=geography, development=development, source=source, nature=nature,
                            edition=geo_ed() if edition is None else edition, params=GEO_PARAMS, t_em_by_group=t_em)


def test_geo_is_on_enforced_info_with_the_calibrated_thresholds():
    assert cfg.FACTSHEET_M1_GEO_ENABLED is True                                        # owner order, FND-0484 log 3659
    assert cfg.FACTSHEET_M1_GEO_T_EM_BY_GROUP == {"equity": 0.344, "bonds": 0.9816, "mixed": None}   # FND-0442 calibration, log 3642
    p = sp.policy("Geography")
    assert p.m1_status == f"enforced:{m1.GEO_SWITCH}" and p.divergence_code == "GEO_SRC_DIVERGENCE" and p.divergence_level == "INFO"
    assert sp.materiality_threshold("Geography") == pytest.approx(1.0)
    assert not sp.m1_may_emit("Geography") and sp.m1_may_emit("Geography", {m1.GEO_SWITCH: True})


def test_geo_state_follows_the_derived_source():
    assert all(m1.geo_state(s) == sp.EVIDENCED for s in ("kiid", "name", "mandate", "index"))
    assert m1.geo_state("default") == sp.DEFAULT and m1.geo_state("factsheet") == sp.SECONDARY_HELD
    assert m1.geo_state("wrong_doc") == sp.INDETERMINATE and m1.geo_state("unreproduced") == sp.UNREPRODUCED
    assert m1.geo_state(None) == sp.NOT_DISCOVERED


def test_geo_em_reading_applies_the_calibration_usability():
    assert m1.geo_em_reading(geo_ed(), GEO_PARAMS) == pytest.approx(0.6)
    assert m1.geo_em_reading(geo_ed(as_of=date(2026, 6, 1)), GEO_PARAMS) is None                 # older than 120 days
    assert m1.geo_em_reading(geo_ed([("Luxembourg", 60.0), ("China", 40.0)]), GEO_PARAMS) is None  # the domicile guard
    assert m1.geo_em_reading(geo_ed([("China", 30.0), ("Other", 70.0)]), GEO_PARAMS) is None        # mapped share below 0.70
    assert m1.geo_em_reading(None, GEO_PARAMS) is None


def test_geo_distance_judges_non_emerging_pairs_only():
    d = m1.geo_distance(0.344)
    assert d("Global|Global/Mixed", 0.688) == pytest.approx(2.0) and d("Europe|Developed", 0.0) == 0.0
    assert d("Global|Emerging", 0.05) is None and d("Asia-Pacific|Global/Mixed", 0.9) is None and d("China|Emerging", 1.0) is None
    assert m1.geo_distance(None)("Global|Global/Mixed", 0.9) is None and d("Global|Global/Mixed", None) is None


def test_an_emerging_share_above_t_em_diverges_on_a_global_mixed_pair():
    out = geo()
    assert out.outcome == dv.DIVERGED and out.distance == pytest.approx(round(0.6 / 0.344, 4))
    code, level, _, msg = dv.dq_issue(out)
    rec = dv.parse_record(msg)
    assert (code, level) == ("GEO_SRC_DIVERGENCE", "INFO") and rec["primary"] == "Global|Global/Mixed" and rec["secondary"] == pytest.approx(0.6)
    assert rec["primary_source"] == "kiid" and rec["materiality"] == pytest.approx(1.0)
    low = geo(edition=geo_ed([("United States", 60.0), ("Japan", 30.0), ("China", 10.0)]))
    assert low.outcome == dv.CONVERGED


def test_geo_abstains_where_nothing_is_calibrated():
    assert geo(nature="Mixtos").reason == "distance_abstains"                   # mixed: no T_em
    assert geo(nature="Monetario").reason == "distance_abstains"                # no nature group
    assert geo(development="Emerging").reason == "distance_abstains"            # the stored Emerging direction is uncalibrated
    assert geo(source="default").reason == "primary_default"                     # an unsupported Global is M2's business
    assert geo(edition={}).reason == "no_secondary"
    assert geo(nature="Renta Fija Flexible").outcome == dv.CONVERGED             # bonds T_em 0.9816 > 0.60


def test_geo_emits_only_with_its_switch():
    out = geo()
    assert dv.emitted([out]) == ([], [])
    issues, logs = dv.emitted([out], {m1.GEO_SWITCH: True})
    assert [i[0] for i in issues] == ["GEO_SRC_DIVERGENCE"] and len(logs) == 1


def test_every_effective_field_the_pipeline_reads_is_whitelisted():
    """A literal eff.get("X", ...) in pipeline.py with X outside _EFF_FIELDS_WHITELIST raises KeyError for EVERY fund of the pass (the fund is not
    published): the Geography M1 call site reads Development_Status, which the whitelist lacked until slice 10."""
    import re
    from core._db_utils import _EFF_FIELDS_WHITELIST
    text = (Path(__file__).resolve().parents[1] / "core" / "pipeline.py").read_text(encoding="utf-8")
    read = set(re.findall(r'\beff\.get\("([A-Za-z_]+)"', text))
    assert "Development_Status" in read and read - _EFF_FIELDS_WHITELIST == set()
