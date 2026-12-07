"""FND-0442 Phase 2: the pure pieces of scripts/audit/p1/geo_kiid_global.py (groups, draw-time usability, the sealed draw, the source judgement) and the Q2a
guard of classify_utils.geography_kiid_trace with its amendment (PREREG section 10, log 3617). No database."""
import sys
from collections import Counter
from datetime import date
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent
for _p in (_ROOT, _ROOT / "proyecto1", _ROOT / "scripts" / "audit" / "p1"):
    sys.path.insert(0, str(_p))

import geo_kiid_global as K  # noqa: E402
from core import classify_utils as cu  # noqa: E402

TODAY = date(2026, 12, 6)
PAD = "Datos fundamentales para el inversor. " * 34                         # the KIID objective window starts at character 1200
BENCH_TEXT = PAD + "Objetivos y política de inversión: el fondo trata de superar la rentabilidad del índice MSCI World. Invierte en acciones."
BARE_TEXT = PAD + "Objetivos y política de inversión: el fondo invierte en acciones de empresas de todo el mundo."


def test_the_guard_off_is_the_extractor_as_it_was():
    assert cu.geography_kiid_trace(BENCH_TEXT, benchmark_guard=False) == ("Global", "msci world", "objective")
    assert cu.detect_geography_from_kiid(BENCH_TEXT) == "Global"                          # the switch ships OFF
    assert cu.geography_kiid_trace("", benchmark_guard=False) == (None, None, None)


def test_the_guard_on_returns_none_on_a_benchmark_without_falling_through():
    assert cu.geography_kiid_trace(BENCH_TEXT, benchmark_guard=True) == (None, "msci world", "benchmark_guarded")
    assert cu.geography_kiid_trace(BARE_TEXT, benchmark_guard=True)[0] == cu.geography_kiid_trace(BARE_TEXT, benchmark_guard=False)[0]


def test_the_switch_is_read_by_its_literal_name_and_ships_off():
    import shared.config as cfg
    assert cfg.GEO_KIID_BENCHMARK_GUARD_ENABLED is False
    text = (_ROOT / "proyecto1" / "core" / "classify_utils.py").read_text(encoding="utf-8")
    assert 'getattr(_cfg_catalog, "GEO_KIID_BENCHMARK_GUARD_ENABLED", False)' in text


def test_kiid_groups():
    B = cu.GEO_KIID_BENCHMARK_SIGNALS
    assert K.kiid_group(("Global", "msci world", "objective"), B) == "G1"
    assert K.kiid_group(("Global", "de todo el mundo", "objective"), B) == "G2"
    assert K.kiid_group(("Global", "a escala mundial", "objective"), B) == "G3"
    assert K.kiid_group(("Global", None, "product_name"), B) == "G4"
    assert K.kiid_group(("Global", "estados unidos", "multi_value"), B) == "G4"
    assert K.kiid_group(("Emergentes", "países emergentes", "objective"), B) == "G4"


def _ed(rows, as_of=date(2026, 10, 1)):
    return {"as_of": as_of, "rows": rows}


def test_edition_usability_at_draw_time():
    assert K.edition_usable(_ed([("United States", 60.0), ("Japan", 20.0)]), TODAY)
    assert not K.edition_usable(_ed([("United States", 60.0)], as_of=date(2026, 7, 1)), TODAY)        # older than 120 days
    assert not K.edition_usable(_ed([("United States", 100.5)]), TODAY)                               # a row above 100
    assert not K.edition_usable(_ed([("United States", 60.0), ("Japan", 41.0)]), TODAY)               # total above 100.01
    assert not K.edition_usable(_ed([("Ireland", 70.0), ("Luxembourg", 20.0), ("France", 10.0)]), TODAY)   # domicile-dominated
    assert not K.edition_usable(None, TODAY) and not K.edition_usable(_ed([]), TODAY)
    assert K.edition_usable(_ed([("United States", 60.0), ("Japan", -0.07), ("Ireland", 5.0)]), TODAY)  # weights <= 0 ignored


def _pops():
    pops = {k: [] for k in ("A", "B", "G1", "G2", "G3", "G4")}
    for g, n in (("G1", 300), ("G2", 160), ("G3", 130), ("G4", 40)):
        for i in range(n):
            item = {"isin": f"{g}X{i:08d}", "group": g, "nature_group": ("equity", "bonds")[i % 2], "language": "ES"}
            pops[g].append({**item, "stratum": g})
            if g != "G4":
                pops["A"].append({**item, "stratum": f"{g}|{item['nature_group']}"})
    pops["B"] = [{"isin": f"BB{i:010d}", "nature_group": ("equity", "mixed", "bonds")[i % 3], "language": "ES", "stratum": ("equity", "mixed", "bonds")[i % 3]}
                 for i in range(250)]
    return pops


def test_the_draw_is_sealed_disjoint_and_sized():
    d = K.draw(_pops())
    assert {k: len(v) for k, v in d.items()} == {"holdout_a": 125, "reserve_a": 100, "holdout_b": 80, "reserve_b": 100, "dev": 60}
    sets = [{x["isin"] for x in v} for v in d.values()]
    assert sum(len(s) for s in sets) == len(set().union(*sets))                                       # no ISIN in two samples
    assert min(Counter(x["group"] for x in d["holdout_a"]).values()) >= K.MIN_PER_GROUP_A
    assert Counter(x["group"] for x in d["dev"]) == {"G1": 15, "G2": 15, "G3": 15, "G4": 15}
    assert [x["isin"] for x in d["holdout_a"]] == [x["isin"] for x in K.draw(_pops())["holdout_a"]]   # deterministic


def test_the_sealed_sets_are_refused_before_the_freeze():
    with pytest.raises(PermissionError):
        K.gt.assert_readable("holdout_a", False, sealed=K.SEALED)
    K.gt.assert_readable("dev", False, sealed=K.SEALED)
    assert K.FROZEN_MARKER == "GEO-KIID-GLOBAL-FROZEN"


def test_the_guard_keeps_a_real_global_phrase_after_the_benchmark():
    text = PAD + "Objetivos: superar al índice MSCI World. El fondo invierte en los mercados mundiales de renta variable."
    assert cu.geography_kiid_trace(text, benchmark_guard=True) == ("Global", "mercados mundiales", "objective")
    em = PAD + "Objetivos: superar al índice MSCI World. Invierte principalmente en mercados emergentes."
    assert cu.geography_kiid_trace(em, benchmark_guard=True) == (None, "msci world", "benchmark_guarded")    # never a later group


# --- 2a amendment (owner ruling, PREREG section 10, log 3617): generic worldwide phrases, guard ON only, inside an investment-mandate sentence ---------------

ANY_COUNTRY = PAD + ("Objectives: to outperform the MSCI World Health Care Index. The fund invests at least 80% in shares of companies with a life sciences "
                     "orientation, in any country. Up to 20% may be invested in developing markets.")
TODO_MUNDO = PAD + ("Objetivos: principales activos negociados: acciones de empresas que tienen su domicilio social y/o su actividad predominante en todo el "
                    "mundo. Índice de referencia: MSCI World.")
CUALQUIER_PAIS = PAD + "Objetivos: batir al MSCI World. El fondo puede invertir en cualquier valor de renta variable de cualquier país o tipo de emisor."


def test_the_amendment_phrases_are_ignored_with_the_guard_off():
    for text in (ANY_COUNTRY, TODO_MUNDO, CUALQUIER_PAIS):
        assert cu.geography_kiid_trace(text, benchmark_guard=False) == ("Global", "msci world", "objective")
    assert cu.GEO_KIID_MANDATE_WORLDWIDE_SIGNALS == ("in any country", "de cualquier país", "en todo el mundo")


@pytest.mark.parametrize("text, signal", [(ANY_COUNTRY, "in any country"), (TODO_MUNDO, "en todo el mundo"), (CUALQUIER_PAIS, "de cualquier país")])
def test_a_worldwide_phrase_in_a_mandate_sentence_keeps_global_with_the_guard_on(text, signal):
    assert cu.geography_kiid_trace(text, benchmark_guard=True) == ("Global", signal, "objective")


@pytest.mark.parametrize("tail", [
    "The fund is available to investors in any country.",                                   # a sales restriction: investors
    "La gestora tiene oficinas en todo el mundo y gestiona acciones.",                      # manager scope (60 characters before the phrase)
    "El fondo invierte en bonos, excluyendo en todo el mundo los de alto riesgo.",          # negation before the phrase
    "Los rendimientos se publican en todo el mundo.",                                       # no verb of investing, no holding noun
    "El folleto se comercializa en todo el mundo entre bonos.",                             # distribution wording
])
def test_a_worldwide_phrase_outside_a_mandate_sentence_is_not_a_signal(tail):
    text = PAD + "Objetivos: batir al MSCI World. " + tail
    assert cu.geography_kiid_trace(text, benchmark_guard=True) == (None, "msci world", "benchmark_guarded")


def test_every_occurrence_is_tried_and_the_sentence_is_bounded():
    text = PAD + "Objetivos: batir al MSCI World. Se distribuye en todo el mundo. El fondo invierte en acciones de empresas en todo el mundo."
    assert cu.geography_kiid_trace(text, benchmark_guard=True) == ("Global", "en todo el mundo", "objective")
    w = "uno. el fondo invierte 2.5% en bonos en todo el mundo; otra frase."
    i = w.find("en todo el mundo")
    assert cu._geo_sentence_at(w, i, len("en todo el mundo")).strip() == "el fondo invierte 2.5% en bonos en todo el mundo;"   # '2.5' is not a sentence end


def test_derive_geography_source_measures_both_guard_states():
    args = ("Global", ANY_COUNTRY, "FUND X", None, "Renta Variable", None)
    assert cu.derive_geography_source(*args, benchmark_guard=False) == "kiid"
    assert cu.derive_geography_source(*args, benchmark_guard=True) == "kiid"
    bench_only = PAD + "Objetivos: superar la rentabilidad del índice MSCI World."
    assert cu.derive_geography_source("Global", bench_only, "FUND X", None, "Renta Variable", None, benchmark_guard=True) == "default"
    assert cu.derive_geography_source("Global", bench_only, "FUND X", None, "Renta Variable", None) == "kiid"        # None = the switch, OFF


def test_value_and_source_judgement():
    assert K.value_right("global", "", "Global", "Global/Mixed") and not K.value_right("global", "", "Global", "Emerging")
    assert K.value_right("emerging", "", "Global", "Frontier") and not K.value_right("emerging", "", "Europe", "Emerging")
    assert K.value_right("region", "Europe", "Europe", "Developed") and not K.value_right("region", "", "Europe", "Developed")
    assert not K.value_right("not_stated", "", "Global", "Global/Mixed")
    assert K.source_right("default", "not_stated", "", "Global", "Global/Mixed") and not K.source_right("default", "global", "", "Global", "Global/Mixed")
    assert K.source_right("name", "global", "", "Global", "Global/Mixed") and not K.source_right("kiid", "not_stated", "", "Global", "Global/Mixed")
    assert K.source_right("factsheet", "not_stated", "", "Global", "Global/Mixed") and not K.source_right("unreproduced", "global", "", "Global", "Global/Mixed")


def test_measure_sources_counts_the_changed_and_the_right():
    f = lambda isin, g, off, on, label: {"isin": isin, "group": g, "src_off": off, "src_on": on, "label": label, "region": "", "geography": "Global",
                                         "development_status": "Global/Mixed"}
    m = K.measure_sources([f("A", "G1", "kiid", "kiid", "global"), f("B", "G1", "kiid", "name", "global"), f("C", "G1", "kiid", "default", "global"),
                           f("D", "G2", "kiid", "kiid", "not_stated")])
    assert (m["G1"]["changed"], m["G1"]["right"], m["G1"]["wrong"]) == (2, 1, ["C"])
    assert m["G1"]["transitions"] == {"kiid->name": 1, "kiid->default": 1}
    assert (m["all"]["n"], m["all"]["values_right"], m["G2"]["changed"]) == (4, 3, 0)
    wl, ex = K.lower_bounds(3, 3)
    assert 0.52 < wl < 0.53 and 0.36 < ex < 0.37 and K.lower_bounds(0, 0) == (None, None)


def test_cohen_kappa_and_label_categories():
    assert K.label_category({"label": "region", "region": "Europe"}) == "region:Europe" and K.label_category({"label": " Global "}) == "global"
    assert K.cohen_kappa([("global", "global")] * 5) == (1.0, 1.0)                                 # one same category throughout
    k, obs = K.cohen_kappa([("global", "global")] * 14 + [("emerging", "emerging")] * 3 + [("not_stated", "not_stated")] * 2 + [("global", "emerging")])
    assert obs == 0.95 and 0.884 < k < 0.886                                                       # (0.95 - pe) / (1 - pe), pe = 226 / 400
    assert K.cohen_kappa([("a", "b"), ("b", "a")])[0] < 0 and K.KAPPA_GATE == 0.8
    with pytest.raises(ValueError):
        K.cohen_kappa([])


# --- 2b calibration (PREREG section 6) -------------------------------------------------------------------------------------------------------------

def _case(group, label, region="", top_region="Europe", top_share=0.5, em_share=0.0):
    return {"isin": f"X{label}{top_share}{em_share}", "group": group, "label": label, "region": region, "top_region": top_region, "top_share": top_share,
            "em_share": em_share, "mapped_share": 0.9}


def test_calibration_is_zero_false_positives_plus_three_points():
    cases = ([_case("equity", "region", "Europe", "Europe", 0.90 + i / 1000) for i in range(15)]
             + [_case("equity", "global", top_region="North America", top_share=0.62, em_share=0.10),
                _case("equity", "not_stated", top_region="Europe", top_share=0.70),
                _case("equity", "region", "North America", "Europe", 0.75)]                       # a wrong region would be written: a candidate too
             + [_case("equity", "emerging", top_region="China", top_share=0.30, em_share=0.80 + i / 100) for i in range(15)])
    r = K.calibrate_thresholds(cases, writable_regions=("Europe", "North America", "Japan"))["equity"]
    assert r["t_region"] == 0.78 and r["n_regional"] == 16 and r["region_recall"] == 15            # 0.75 + 0.03
    assert r["t_em"] == 0.13 and r["n_emerging"] == 15 and r["em_recall"] == 15                    # 0.10 + 0.03


def test_small_groups_get_the_wilson_margin_and_no_threshold_above_one():
    small = ([_case("bonds", "region", "Europe", "Europe", 0.95) for _ in range(10)]
             + [_case("bonds", "global", top_region="North America", top_share=0.60 - i / 1000) for i in range(50)])
    r = K.calibrate_thresholds(small, writable_regions=("Europe",))["bonds"]
    assert r["t_region"] == round(0.60 + 1.6448536 ** 2 / (50 + 1.6448536 ** 2), 4) and "Wilson" in r["note_region"]   # 0.60 + 5.1 %, not + 3 pp
    assert r["t_em"] is None and "no case" in r["note_em"] and r["region_recall"] == 10
    full = [_case("mixed", "region", "Europe", "Europe", 0.99) for _ in range(15)] + [_case("mixed", "not_stated", top_share=0.99)]
    assert K.calibrate_thresholds(full, writable_regions=("Europe",))["mixed"]["t_region"] is None                       # 0.99 + 3 pp > 100 %


def test_the_calibration_edition_is_the_latest_usable():
    from datetime import date as d
    eds = [{"as_of": d(2026, 11, 30), "ok": False}, {"as_of": d(2026, 10, 31), "ok": True}, {"as_of": d(2026, 9, 30), "ok": True}]
    assert K.calibration_edition(eds, lambda e: e["ok"])["as_of"] == d(2026, 10, 31)
    assert K.calibration_edition([], lambda e: True) is None and K.calibration_edition(None, lambda e: True) is None


# --- the opening check and Q2b on the shadow result (PREREG sections 4 and 10) -----------------------------------------------------------------------
from shared import geo_breakdown as gb  # noqa: E402

B_PARAMS = {"t_region": {"equity": 0.80, "mixed": 0.85, "bonds": 0.85}, "t_em": {"equity": 0.60, "mixed": 0.70, "bonds": 0.70}, "band": 0.05,
            "min_mapped_share": 0.70, "domicile_max_share": 0.50, "max_age_days": 120, "retained_stale_months": 12,
            "writable_regions": ("Europe", "North America", "Japan"), "min_editions": 2, "today": date(2026, 12, 7)}
EUROPE_ROWS = [("France", 30.0), ("Germany", 25.0), ("United Kingdom", 20.0), ("Switzerland", 10.0), ("Netherlands", 8.0), ("Poland", 2.0)]
EM_ROWS = [("China", 25.0), ("Taiwan", 18.0), ("India", 17.0), ("Korea (Republic of)", 12.0), ("Brazil", 6.0), ("South Africa", 4.0)]


def _bed(rows, as_of):
    return {**gb.edition_measures(rows, sum_max=100.01), "as_of": as_of, "data_as_of": as_of}


def _b(rows, n=1, nature="Renta Variable", name="Some Equity Fund"):
    eds = [_bed(rows, date(2026, 11, 30)), _bed(rows, date(2026, 10, 31))][:n]
    return {"geography": "Global", "development_status": "Global/Mixed", "name": name, "nature": nature, "editions": eds, "stored": None}


def test_q2b_is_judged_on_the_shadow_result_of_one_edition():
    assert K.b_outcome(_b(EUROPE_ROWS, n=1), B_PARAMS) == ("Europe", "Developed", "factsheet")             # shadow: what a second agreeing edition writes
    assert K.b_outcome(_b(EUROPE_ROWS, n=2), B_PARAMS) == ("Europe", "Developed", "factsheet")             # written
    assert K.b_outcome(_b(EM_ROWS, n=1), B_PARAMS) == ("Global", "Emerging", "factsheet")
    assert K.b_changed(_b(EUROPE_ROWS), B_PARAMS) and K.b_changed(_b(EM_ROWS), B_PARAMS)
    assert K.b_outcome(_b(EUROPE_ROWS, nature="Monetario"), B_PARAMS) == ("Global", "Global/Mixed", "default")   # structural: no label
    assert not K.b_changed(_b([]), B_PARAMS) and not K.b_changed(_b(EUROPE_ROWS, n=0), B_PARAMS)
    off = {**B_PARAMS, "t_region": {"equity": None, "mixed": None, "bonds": None}, "t_em": {"equity": None, "mixed": None, "bonds": None}}
    assert not K.b_changed(_b(EUROPE_ROWS), off)                                                           # uncalibrated: the tier gives nothing


def test_tier_outcome_prefers_the_written_pair_then_the_shadow_then_keep():
    from shared.factsheet_evidence.tier import TierResult
    assert K.tier_outcome(TierResult("Europa", "factsheet", None, "rule:x", evidence="write"), ("Global", "default")) == ("Europa", "factsheet")
    assert K.tier_outcome(TierResult("Global", "default", None, "fallthrough", evidence="shadow", shadow=("EEUU", "factsheet", None)),
                          ("Global", "default")) == ("EEUU", "factsheet")
    assert K.tier_outcome(TierResult("Global", "default", None, "fallthrough", evidence="disagree"), ("Global", "default")) == ("Global", "default")


def test_open_holdout_extends_from_the_reserve_in_order_until_the_floor():
    hold = [{"isin": f"H{i}"} for i in range(10)]
    res = [{"isin": f"R{i}"} for i in range(10)]
    changed = {"H1", "H2", "H3", "R0", "R4", "R5", "R9"}.__contains__
    opened, n, used, ok = K.open_holdout(hold, res, changed, floor=5)
    assert (n, used, ok) == (5, 5, True) and [r["isin"] for r in opened][-1] == "R4" and opened[-1]["origin"] == "reserve"
    assert K.open_holdout(hold, res, changed, floor=3)[1:] == (3, 0, True)                                  # the holdout alone meets it
    assert K.open_holdout(hold, res, changed, floor=8)[1:] == (7, 10, False)                                 # reserve exhausted: stays sealed
    assert K.OPENING_FLOOR == 55 and K.OPENED_FIELDS["holdout_b"][-1] == "origin"
    assert K.OPENING_FLOOR_RULED == {"holdout_a": 44}                                                       # owner ruling, log 3645


def test_the_opening_check_refuses_before_the_freeze_and_a_dev_set(monkeypatch):
    monkeypatch.setattr(K, "_git_messages", lambda: ["feat: no marker"])
    with pytest.raises(PermissionError):
        K.stage_open("holdout_b")
    with pytest.raises(PermissionError):
        K.stage_measure("holdout_a")
    assert K.stage_open("dev") == 2
    assert K.main(["--stage", "open", "--set", "holdout_a"]) == 3                                            # refused, sealed


def test_holdout_b_stays_sealed_after_the_freeze(monkeypatch):
    monkeypatch.setattr(K, "_git_messages", lambda: ["docs: freeze\n\nGEO-KIID-GLOBAL-FROZEN"])            # Q2b not viable (log 3643)
    for name in ("holdout_b", "reserve_b"):
        with pytest.raises(PermissionError, match="sealed for good"):
            K._assert_readable(name)
    with pytest.raises(PermissionError, match="sealed for good"):
        K.stage_open("holdout_b")
    K._assert_readable("holdout_a")                                                                          # unlocked by the marker
    K._assert_readable("dev")


def test_measure_counts_wrong_named_regions_for_gate_one():
    f = lambda isin, geo, dev, label, region="": {"isin": isin, "group": "equity", "src_off": "default", "src_on": "factsheet", "label": label,
                                                  "region": region, "geography": geo, "development_status": dev}
    m = K.measure_sources([f("A", "Europe", "Developed", "region", "Europe"), f("B", "Europe", "Developed", "global"),
                           f("C", "Global", "Emerging", "global"), f("D", "Global", "Global/Mixed", "not_stated")])
    assert m["equity"]["wrong_named"] == 2 and (m["equity"]["changed"], m["equity"]["right"]) == (4, 2)


def test_gwet_ac1_is_robust_where_kappa_collapses():
    run2 = [("global", "global")] * 19 + [("not_stated", "global")]
    assert K.cohen_kappa(run2)[0] == 0.0 and 0.94 < K.gwet_ac1(run2) < 0.95                       # the prevalence paradox of run 2
    assert K.gwet_ac1([("global", "global")] * 5 + [("emerging", "emerging")] * 5) == 1.0
    with pytest.raises(ValueError):
        K.gwet_ac1([])


def test_label_corrections_apply_to_calibration_only(tmp_path, monkeypatch):
    a, b = tmp_path / "a.csv", tmp_path / "b.csv"
    a.write_text("isin;label;region;quote\nX1;not_stated;;q\nX2;global;;q\n", encoding="utf-8")
    b.write_text("isin;label;region;quote\nX1;global;;later file\n", encoding="utf-8")
    corr = tmp_path / "corr.csv"
    corr.write_text("isin;label;region;quote;basis\nX1;region;North America;q;ruling\n", encoding="utf-8")
    monkeypatch.setattr(K, "CALIBRATION_LABELS", (a, b))
    monkeypatch.setattr(K, "LABEL_CORRECTIONS", corr)
    assert K.label_category(K.first_rater_labels()["X1"]) == "not_stated"                       # first file wins; the kappa gate sees the label as rated
    assert K.label_category(K.first_rater_labels(corrected=True)["X1"]) == "region:North America"
    corr.write_text("isin;label;region;quote;basis\nZZ;global;;q;ruling\n", encoding="utf-8")
    with pytest.raises(ValueError):
        K.first_rater_labels(corrected=True)                                                    # never a label for an unlabelled ISIN
