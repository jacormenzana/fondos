# tests/test_factsheet_evidence.py
# -*- coding: utf-8 -*-
"""FND-0482 S1: the generic DB-factsheet evidence framework (shared/factsheet_evidence). Pure (R-7: no pipeline.py, no DB).
Covers: edition validity and shares on the total printed weight; the stateless edition rule (N = 1 latest-edition tier, N = 2: one edition = shadow, two
agreeing = write, two disagreeing = no write); M1 never acts outside EVIDENCED, rows are INFO and emitted only for a live, calibrated policy; calibration."""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from shared import source_policy as sp  # noqa: E402
from shared.factsheet_evidence import calibrate as cal  # noqa: E402
from shared.factsheet_evidence import divergence as dv  # noqa: E402
from shared.factsheet_evidence import measures as ms  # noqa: E402

GEO = ms.EditionSpec(bucket=lambda lab: lab if lab else "UNKNOWN", min_weight=0.0, sum_min=80.0, sum_max=110.0, max_row=100.0, drop_nonpositive=True)
CREDIT_LIKE = ms.EditionSpec(bucket=lambda lab: lab if lab else "UNKNOWN", min_weight=-10.0, sum_min=80.0, sum_max=110.0)


# ── measures ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_shares_are_on_the_total_printed_weight_not_on_100():
    m = ms.measure_edition([("Europe", 45.0), ("United States", 45.0)], GEO)
    assert m["valid"] and m["total"] == 90.0
    assert m["shares"] == {"Europe": 0.5, "United States": 0.5}


def test_nonpositive_rows_are_ignored_only_when_the_spec_says_so():
    rows = [("Europe", 100.0), ("Cash", -5.0), (None, 0.0)]
    g = ms.measure_edition(rows, GEO)
    assert g["n"] == 1 and g["total"] == 100.0 and g["valid"]
    c = ms.measure_edition(rows, CREDIT_LIKE)
    assert c["n"] == 3 and c["total"] == 95.0 and c["min_row"] == -5.0 and c["valid"]


@pytest.mark.parametrize("rows, spec, reason", [
    ([], GEO, "empty"),
    ([("Cash", -5.0)], GEO, "empty"),                                  # every row dropped
    ([("AAA", 100.0), ("Cash", -12.0)], CREDIT_LIKE, "negative_weight"),
    ([("Europe", 2339.92)], GEO, "row_above_max"),                     # the measured 2,339.92 % currency edition
    ([("Europe", 60.0)], GEO, "sum_out_of_band"),
    ([("Europe", 70.0), ("Asia", 50.0)], GEO, "sum_out_of_band"),
])
def test_an_unusable_edition_says_why(rows, spec, reason):
    m = ms.measure_edition(rows, spec)
    assert not m["valid"] and m["invalid_reason"] == reason


def test_top_bucket_ignores_unknown_and_breaks_ties_deterministically():
    m = ms.measure_edition([(None, 60.0), ("USD", 20.0), ("EUR", 20.0)], GEO)
    assert ms.top_bucket(m) == ("EUR", 0.2)
    assert ms.top_bucket(ms.measure_edition([(None, 100.0)], GEO)) == (None, None)


def test_months_old():
    assert ms.months_old(date(2026, 9, 1), date(2026, 12, 6)) == 3
    assert ms.months_old(None, date(2026, 12, 6)) is None


# ── the edition rule ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def ed(as_of, value, valid=True):
    return {"as_of": as_of, "valid": valid, "v": value}


D1, D2, D3 = date(2026, 10, 1), date(2026, 11, 1), date(2026, 12, 1)
decide = lambda e: e["v"]  # noqa: E731


def test_n1_reads_the_latest_edition_only():
    v = ms.edition_rule([ed(D1, "A"), ed(D2, "B")], n_required=1, decide=decide)
    assert (v.mode, v.value, v.as_of) == (ms.WRITE, "B", D2)
    assert ms.edition_rule([ed(D1, "A"), ed(D2, "B", valid=False)], n_required=1, decide=decide).mode == ms.UNUSABLE


def test_n2_one_edition_is_shadow():
    v = ms.edition_rule([ed(D3, "Europa")], n_required=2, decide=decide)
    assert (v.mode, v.value, v.editions_used) == (ms.SHADOW, "Europa", 1)


def test_n2_two_agreeing_editions_write():
    v = ms.edition_rule([ed(D3, "Europa"), ed(D2, "Europa"), ed(D1, "Asia")], n_required=2, decide=decide)
    assert (v.mode, v.value, v.as_of) == (ms.WRITE, "Europa", D3)


def test_n2_two_disagreeing_editions_do_not_write():
    assert ms.edition_rule([ed(D2, "Asia"), ed(D3, "Europa")], n_required=2, decide=decide).mode == ms.DISAGREE


def test_n2_an_invalid_edition_among_the_latest_two_is_unusable_and_none_when_undecided():
    assert ms.edition_rule([ed(D2, "Europa", valid=False), ed(D3, "Europa")], n_required=2, decide=decide).mode == ms.UNUSABLE
    assert ms.edition_rule([ed(D2, None), ed(D3, "Europa")], n_required=2, decide=decide).mode == ms.NONE
    assert ms.edition_rule([], n_required=2, decide=decide).mode == ms.NONE
    with pytest.raises(ValueError):
        ms.edition_rule([], n_required=0, decide=decide)


# ── divergence (M1) ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def j(state=sp.EVIDENCED, primary="USD", secondary="EUR", materiality=0.0, attribute="Credit_Quality"):
    return dv.judge("LU0000000001", attribute, primary_value=primary, primary_source="kiid_text", primary_state=state, secondary_value=secondary,
                    distance=dv.exact_distance, materiality=materiality, as_of=date(2026, 11, 30), rule="exact", extractor_version="x 1")


@pytest.mark.parametrize("state", [s for s in sp.STATES if s != sp.EVIDENCED])
def test_m1_validates_evidence_only(state):
    out = j(state=state)
    assert out.outcome == dv.SKIPPED and out.reason == f"primary_{state.lower()}"
    assert dv.dq_issue(out) is None and dv.log_row(out) is None


def test_m1_skips_a_missing_side_an_uncalibrated_materiality_and_an_abstaining_distance():
    assert j(primary=None).reason == "no_primary"
    assert j(secondary=None).reason == "no_secondary"
    assert j(materiality=None).reason == "materiality_uncalibrated"
    out = dv.judge("X", "Credit_Quality", primary_value=1, primary_source="kiid_text", primary_state=sp.EVIDENCED, secondary_value=2,
                   distance=lambda a, b: None, materiality=0.0)
    assert out.reason == "distance_abstains"


def test_a_divergence_is_an_info_row_with_both_values_both_sources_and_the_edition():
    out = j()
    assert out.outcome == dv.DIVERGED and out.distance == 1.0
    code, level, status, msg = dv.dq_issue(out)
    assert (code, level, status) == ("CQ_SRC_DIVERGENCE", "INFO", "INFO")
    assert msg.startswith("[LU0000000001] [CQ_SRC_DIVERGENCE] v=1 ")
    rec = dv.parse_record(msg)
    assert rec == {"code": "CQ_SRC_DIVERGENCE", "v": 1, "isin": "LU0000000001", "attribute": "Credit_Quality", "outcome": "diverged",
                   "primary": "USD", "primary_source": "kiid_text", "secondary": "EUR", "secondary_source": "factsheet_db", "as_of": "2026-11-30",
                   "distance": 1.0, "materiality": 0.0, "rule": "exact", "extractor": "x 1"}
    assert dv.log_row(out)[:3] == ("LU0000000001", dv.LOG_STEP, "INFO")
    assert dv.parse_record(dv.log_row(out)[3]) == rec                         # the history line is the same record


def test_the_history_record_round_trips_awkward_values():
    """Owner ruling 2026-12-06 (FND-0484 log 3586): ingestion_log is the history, so every line must read back exactly: quotes, spaces,
    brackets, an equals sign, non-ASCII text and a missing side survive."""
    out = dv.judge("LU0000000002", "Credit_Quality", primary_value='Mixed "x=1" [y] é', primary_source=None, primary_state=sp.EVIDENCED,
                   secondary_value="High Yield", distance=lambda a, b: 2.0, materiality=0.0, as_of=None, rule=None, extractor_version=None)
    rec = dv.parse_record(dv.log_row(out)[3])
    assert rec["primary"] == 'Mixed "x=1" [y] é' and rec["secondary"] == "High Yield" and rec["distance"] == 2.0
    assert rec["primary_source"] is None and rec["as_of"] is None and rec["rule"] is None and rec["extractor"] is None
    assert list(rec)[1:] == list(dv.RECORD_KEYS)


@pytest.mark.parametrize("msg", ["[CQ_SRC_DIVERGENCE] free text", "no code v=1", "[CQ_SRC_DIVERGENCE] v=2 isin=\"X\""])
def test_parse_record_refuses_a_line_that_is_not_a_complete_record(msg):
    with pytest.raises(ValueError):
        dv.parse_record(msg)


def test_a_convergence_writes_no_dq_row_and_one_converged_history_line():
    out = j(secondary=" usd ")
    assert out.outcome == dv.CONVERGED and dv.dq_issue(out) is None
    assert dv.log_row(out)[3].startswith("[CQ_SRC_CONVERGED]")


def test_info_is_unranked_so_a_divergence_never_raises_the_flag():
    from shared.config import DATA_QUALITY_SEVERITY
    assert sp.DIVERGENCE_LEVEL not in DATA_QUALITY_SEVERITY


def test_nothing_is_emitted_while_the_policy_is_planned_or_uncalibrated():
    for p in sp.POLICIES:
        if p.m1_status.startswith("planned") or sp.materiality_threshold(p.attribute) is None:
            assert not sp.m1_may_emit(p.attribute, {k: True for k in ("CREDIT_QUALITY_FACTSHEET_ENABLED",)})
    assert dv.emitted([j()], {"CREDIT_QUALITY_FACTSHEET_ENABLED": True}) == ([], [])


def test_m1_may_emit_follows_status_switch_and_materiality(monkeypatch):
    import dataclasses
    base = sp.policy("Credit_Quality")
    for m1, mat, switches, want in [
        ("dormant:CQ_M1_ENABLED", "exact", None, False),                       # omitted switch = OFF (fail-safe)
        ("dormant:CQ_M1_ENABLED", "exact", {"CQ_M1_ENABLED": True}, True),
        ("enforced", "exact", None, True),
        ("enforced", "planned:FND-0484", None, False),                         # uncalibrated
        ("enforced", "0.25", None, True),
    ]:
        monkeypatch.setitem(sp._BY_ATTRIBUTE, "Credit_Quality", dataclasses.replace(base, m1_status=m1, materiality=mat))
        assert sp.m1_may_emit("Credit_Quality", switches) is want, (m1, mat, switches)
    monkeypatch.setitem(sp._BY_ATTRIBUTE, "Credit_Quality", dataclasses.replace(base, m1_status="enforced", materiality="exact"))
    issues, logs = dv.emitted([j(), j(secondary="USD"), j(state=sp.DEFAULT)])
    assert [i[0] for i in issues] == ["CQ_SRC_DIVERGENCE"]
    assert [r[3].split("]")[0] + "]" for r in logs] == ["[CQ_SRC_DIVERGENCE]", "[CQ_SRC_CONVERGED]"]


def test_materiality_grammar():
    assert sp.materiality_threshold("Benchmark_Asset_Class") is None          # not_a_defect
    assert sp.materiality_threshold("Credit_Quality") is None or isinstance(sp.materiality_threshold("Credit_Quality"), float)


# ── calibrate ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_quantile_matches_linear_interpolation():
    assert cal.quantile([0.0, 1.0, 2.0, 3.0], 0.5) == 1.5
    assert cal.quantile([], 0.5) is None and cal.quantile([7.0], 0.9) == 7.0


def test_distribution_and_the_two_unlabelled_proposals():
    d = [0.0] * 90 + [0.1] * 5 + [1.0] * 4 + [None]
    dist = cal.distribution(d)
    assert (dist["n"], dist["abstained"], dist["zero"], dist["nonzero"], dist["max"]) == (99, 1, 90, 9, 1.0)
    ex = cal.propose_exact(d)
    assert (ex["threshold"], ex["emitted"], ex["n"]) == (0.0, 9, 99)
    nu = cal.propose_numeric(d, floor=0.2, q=0.95)
    assert nu["threshold"] == 0.2 and nu["emitted"] == 4                 # the q95 (0.1) is below the floor
    assert cal.propose_numeric([0.0] * 10 + [5.0] * 10, floor=0.2, q=0.5)["threshold"] == 2.5


def test_labelled_proposal_and_wilson():
    assert cal.zero_fp_threshold([0.10, 0.31, None], margin=0.03) == pytest.approx(0.34)
    assert cal.zero_fp_threshold([], margin=0.03) is None
    assert cal.wilson_upper(0, 15) == pytest.approx(0.1528, abs=1e-3)
    assert cal.wilson_upper(0, 0) is None


def test_render_is_a_markdown_table():
    lines = cal.render("Fund_Currency", cal.distribution([0.0, 1.0]), cal.propose_exact([0.0, 1.0]), note="profile.currency")
    assert lines[0].startswith("**Fund_Currency** (exact): profile.currency")
    assert lines[4].count("|") == 13 and "1 of 2 (50 %)" in lines[4]


# ── tier template (FND-0482 S1) ─────────────────────────────────────────────────────────────────────────────────────────────────────────
from shared.factsheet_evidence import tier as tr  # noqa: E402


def _toy(n):
    """A Geography-like toy: 'Europe' when the share >= 0.7, hysteresis down to 0.6 for a stored factsheet value; Monetario is structural."""
    def no_scope(case):
        return case.keep if case.ctx.get("nature") == "Monetario" else None

    def threshold(case, e):
        return ("Europe", "factsheet", ("GEO_FACTSHEET", "INFERRED", "INFO", "x")) if e["share"] >= 0.7 else None

    def band(case, e):
        held = case.stored_value == "Europe" and case.stored_source == "factsheet"
        return ("Europe", "factsheet", None) if held and e["share"] >= 0.6 else None

    def retention(case, edition, mode):
        return case.stored_value, "factsheet", ("GEO_FACTSHEET_RETAINED", "WARN", "WARN", mode)

    return tr.TierSpec(name="toy", secondary_source="factsheet", usable=lambda e, p: e.get("valid", False), structural=(no_scope,),
                       retention=retention, rules=(threshold, band), min_consecutive_editions=n)


def _ted(day, share, valid=True):
    return {"as_of": date(2026, day, 1), "share": share, "valid": valid}


def _tcase(eds, stored=(None, None), nature="Renta Variable"):
    return tr.TierCase("Global", "default", editions=eds, stored_value=stored[0], stored_source=stored[1], ctx={"nature": nature})


def test_tier_n1_writes_on_the_latest_edition_only():
    r = tr.resolve(_toy(1), _tcase([_ted(10, 0.2), _ted(11, 0.8)]))
    assert (r.value, r.source, r.evidence, r.step) == ("Europe", "factsheet", tr.WRITE, "rule:threshold")


def test_tier_n2_one_edition_is_shadow_evidence_and_writes_nothing():
    r = tr.resolve(_toy(2), _tcase([_ted(11, 0.8)]))
    assert r.triple == ("Global", "default", None) and r.evidence == tr.SHADOW and r.shadow[:2] == ("Europe", "factsheet")


def test_tier_n2_two_agreeing_editions_write_and_older_editions_are_ignored():
    r = tr.resolve(_toy(2), _tcase([_ted(9, 0.1, valid=False), _ted(10, 0.75), _ted(11, 0.9)]))
    assert (r.value, r.evidence) == ("Europe", tr.WRITE)


def test_tier_n2_disagreeing_editions_write_nothing_and_a_stored_factsheet_value_is_retained():
    eds = [_ted(10, 0.2), _ted(11, 0.9)]
    assert tr.resolve(_toy(2), _tcase(eds)).triple == ("Global", "default", None)
    r = tr.resolve(_toy(2), _tcase(eds, stored=("Europe", "factsheet")))
    assert r.step == "retention" and r.value == "Europe" and r.dq[0] == "GEO_FACTSHEET_RETAINED" and r.evidence == tr.DISAGREE


def test_tier_an_unusable_or_missing_edition_goes_to_retention_never_a_silent_revert():
    r = tr.resolve(_toy(2), _tcase([_ted(10, 0.9), _ted(11, 0.9, valid=False)], stored=("Europe", "factsheet")))
    assert (r.step, r.evidence, r.value) == ("retention", tr.UNUSABLE, "Europe")
    r = tr.resolve(_toy(1), _tcase([], stored=("Europe", "factsheet")))
    assert (r.step, r.evidence, r.dq[3]) == ("retention", tr.NONE, tr.NONE)
    assert tr.resolve(_toy(1), _tcase([], stored=("Europe", "kiid"))).step == "fallthrough"     # not this tier's value: no memory


def test_tier_hysteresis_reads_the_stored_pair_and_structural_steps_come_first():
    held = ("Europe", "factsheet")
    assert tr.resolve(_toy(1), _tcase([_ted(11, 0.65)], stored=held)).step == "rule:band"
    assert tr.resolve(_toy(1), _tcase([_ted(11, 0.65)])).step == "rules:none"
    r = tr.resolve(_toy(1), _tcase([_ted(11, 0.95)], stored=held, nature="Monetario"))
    assert r.step == "structural:no_scope" and r.evidence is None and r.triple == ("Global", "default", None)


def test_tier_spec_refuses_zero_editions():
    with pytest.raises(ValueError):
        tr.TierSpec(name="x", secondary_source="factsheet", usable=lambda e, p: True, min_consecutive_editions=0)


def test_credit_quality_is_a_configuration_of_the_template():
    sys.path.insert(0, str(_ROOT / "proyecto1"))
    from core import classify_utils as cu
    spec = cu.credit_quality_tier()
    assert isinstance(spec, tr.TierSpec) and spec.min_consecutive_editions == 1 and spec.secondary_source == "factsheet"
    assert [f.__name__ for f in spec.rules] == ["_cq_rule2", "_cq_hysteresis", "_cq_rule3_ig", "_cq_rule3_mid"]


# ── ground truth and replay (FND-0482 S2) ───────────────────────────────────────────────────────────────────────────────────────────────
from shared.factsheet_evidence import ground_truth as gtm  # noqa: E402
from shared.factsheet_evidence import replay as rp  # noqa: E402


def _pop(n_a=60, n_b=40):
    return [{"isin": f"{k}{i:03d}", "stratum": k} for k, n in (("A", n_a), ("B", n_b)) for i in range(n)]


def test_sealed_draws_are_disjoint_in_plan_order_and_exclude_seen_documents():
    seen = {"A000", "B001"}
    d = gtm.draw_sealed({"p": _pop()}, [("holdout", "p", 30), ("reserve", "p", 20), ("dev", "p", 25)], exclude=seen)
    sets = {k: {x["isin"] for x in v} for k, v in d.items()}
    assert [len(sets[k]) for k in ("holdout", "reserve", "dev")] == [30, 20, 25]
    assert not (sets["holdout"] & sets["reserve"]) and not (sets["holdout"] & sets["dev"]) and not (sets["reserve"] & sets["dev"])
    assert not seen & (sets["holdout"] | sets["reserve"] | sets["dev"])
    assert d == gtm.draw_sealed({"p": list(reversed(_pop()))}, [("holdout", "p", 30), ("reserve", "p", 20), ("dev", "p", 25)], exclude=seen)
    with pytest.raises(ValueError):
        gtm.draw_sealed({"p": _pop()}, [("x", "p", 1), ("x", "p", 1)])


def test_the_holdout_and_its_reserve_stay_sealed_until_the_marker():
    assert not gtm.holdout_unlocked(["feat: x", None], "GEO-KIID-GLOBAL-FROZEN")
    assert gtm.holdout_unlocked(["feat: x", "rules frozen GEO-KIID-GLOBAL-FROZEN"], "GEO-KIID-GLOBAL-FROZEN")
    for name in ("holdout", "reserve"):
        with pytest.raises(PermissionError):
            gtm.assert_readable(name, frozen=False)
        gtm.assert_readable(name, frozen=True)
    gtm.assert_readable("dev", frozen=False)


def test_the_holdout_opens_only_above_the_n_changed_floor_and_is_topped_up_from_the_reserve():
    holdout, reserve = ["H1", "H2", "H3"], ["R1", "R2", "R3", "R4"]
    assert gtm.opening_check(holdout, {"H1", "R1"}, floor=2) == (False, 1)
    add = gtm.top_up(holdout, reserve, {"H1", "R1", "R3", "R4"}, floor=3)
    assert len(add) == 2 and set(add) <= {"R1", "R3", "R4"} and add == sorted(add, key=gtm.md5_key)
    assert gtm.top_up(holdout, reserve, {"H1", "H2"}, floor=2) == []
    assert gtm.top_up(holdout, reserve, {"H1", "R2"}, floor=5) is None                   # the reserve cannot reach the floor: never a redraw


def test_a_sample_list_carries_no_document_text_and_its_digest_is_the_seal():
    txt = gtm.sample_csv([{"isin": "LU1", "language": "ES", "nature": "RV", "text": "secret"}], ("isin", "language", "nature"))
    assert txt == "isin,language,nature\nLU1,ES,RV\n" and "secret" not in txt
    assert gtm.digest(txt) == gtm.digest(txt) and len(gtm.digest(txt)) == 64


def _rows():
    return [("LU2", {"Geography": "Europe", "Geography_Source": "kiid", "SRRI_Visual": 4}),
            ("LU1", {"Geography": "Global", "Geography_Source": "default", "SRRI_Visual": 3})]


def _resolver(isin, stored, combo):
    if isin == "LU1" and combo.get("GEO_TIER_ENABLED"):
        return {"Geography": "Asia", "Geography_Source": "factsheet", "SRRI_Visual": None}
    return {"Geography": None, "Geography_Source": None, "SRRI_Visual": None}         # an extractor that found nothing: COALESCE keeps the stored values


def test_replay_is_coalesce_faithful_and_regenerated_columns_take_the_new_value():
    cols = ("Geography", "Geography_Source")
    assert rp.replay(_rows(), _resolver, {"GEO_TIER_ENABLED": False}, cols) == []
    ch = rp.replay(_rows(), _resolver, {"GEO_TIER_ENABLED": True}, cols)
    assert [(c.isin, c.column, c.persisted) for c in ch] == [("LU1", "Geography", "Asia"), ("LU1", "Geography_Source", "factsheet")]
    regen = rp.replay(_rows(), _resolver, {"GEO_TIER_ENABLED": False}, ("SRRI_Visual",), regenerated=("SRRI_Visual",))
    assert {(c.isin, c.persisted) for c in regen} == {("LU1", None), ("LU2", None)}


def test_replay_runs_every_switch_combination_baseline_first_and_diffs_two_of_them():
    combos = rp.switch_combinations(["A", "B", "A"])
    assert combos == [{"A": False, "B": False}, {"A": False, "B": True}, {"A": True, "B": False}, {"A": True, "B": True}]
    assert [rp.combination_label(c) for c in combos] == ["baseline", "B", "A", "A+B"]
    out = rp.replay_all(_rows(), _resolver, ["GEO_TIER_ENABLED"], ("Geography",))
    assert set(out) == {"baseline", "GEO_TIER_ENABLED"} and out["baseline"] == []
    assert rp.versus(_rows(), out["baseline"], out["GEO_TIER_ENABLED"], ("Geography",)) == [("LU1", "Geography", "Global", "Asia")]
    csv_text = rp.to_csv(out["GEO_TIER_ENABLED"], extra={"rule": lambda c: "t"})
    assert csv_text == "isin,column,stored,new,persisted,rule\nLU1,Geography,Global,Asia,Asia,t\n"


def test_the_framework_is_pure():
    import ast
    for name in ("measures", "divergence", "calibrate", "tier", "ground_truth", "replay"):
        tree = ast.parse((_ROOT / "shared" / "factsheet_evidence" / f"{name}.py").read_text(encoding="utf-8"))
        imported = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        imported |= {(n.module or "").split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        assert imported <= {"__future__", "dataclasses", "datetime", "typing", "math", "json", "re", "csv", "hashlib", "io", "itertools", "shared"}, \
            (name, imported)                                                     # stdlib only, in memory: no file, no database, no git
        assert "open" not in {getattr(n.func, "id", None) for n in ast.walk(tree) if isinstance(n, ast.Call)}, name
        assert "execute" not in {getattr(n.func, "attr", None) for n in ast.walk(tree) if isinstance(n, ast.Call)}, name


# ── FND-0482 S3: the Credit_Quality tier on the framework ────────────────────────────────────────────────────────────────────────────────
def test_credit_measures_are_the_framework_measure_with_the_credit_spec():
    from shared import credit_breakdown as cb
    band = dict(min_weight=-10.0, sum_min=80.0, sum_max=110.0)
    rows = [("BB", 30.0), ("BBB", 50.0), (None, 5.0), ("Cash", -4.0), ("850", None)]
    c = cb.edition_measures(rows, **band)
    g = ms.measure_edition(rows, cb.credit_spec(**band))
    assert (c["S"], c["HY"], c["IG"], c["U"], c["min_row"], c["valid"], c["invalid_reason"]) == (
        g["total"], g["buckets"]["HY"], g["buckets"]["IG"], g["buckets"]["UNKNOWN"], g["min_row"], g["valid"], g["invalid_reason"])
    assert c["R"] == 80.0 and c["HY_rated"] == pytest.approx(0.375) and c["M"] == pytest.approx(19.0)


class _FakeConn:
    def __init__(self, rows):
        self.rows, self.args = rows, None

    def execute(self, sql, args):
        self.args = args
        return self

    def fetchall(self):
        return self.rows


def test_the_edition_reader_groups_rows_newest_first_in_printed_order():
    from shared.factsheet_evidence import store
    rows = [("LU1", D3, D2, "AAA", 60.0), ("LU1", D3, D2, "BB", 40.0), ("LU1", D2, D1, "AAA", 100.0), ("IE2", D3, D3, "A", 100.0)]
    conn = _FakeConn(rows)
    out = store.load_editions(conn, "credit", ["LU1", "IE2", "LU1"], n=2)
    assert conn.args == ("credit", ["IE2", "LU1"], ["IE2", "LU1"], 2, "credit")
    assert [e["as_of"] for e in out["LU1"]] == [D3, D2] and out["LU1"][0]["rows"] == [("AAA", 60.0), ("BB", 40.0)]
    assert out["LU1"][0]["data_as_of"] == D2 and out["IE2"][0]["rows"] == [("A", 100.0)]
    assert store.load_editions(conn, "credit", [], n=1) == {}
    with pytest.raises(ValueError):
        store.load_editions(conn, "holdings")
    with pytest.raises(ValueError):
        store.load_editions(conn, "credit", n=0)


def test_n1_edition_rule_is_the_latest_edition_the_credit_tier_reads():
    eds = [{"as_of": D2, "valid": True, "v": "old"}, {"as_of": D3, "valid": True, "v": "new"}]
    assert ms.edition_rule(eds, n_required=1, decide=lambda e: e["v"]).value == "new"
