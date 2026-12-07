#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""FND-0442 Phase 2 samples (doc/decisiones/PREREG_FND-0442.md section 4). READ-ONLY on the database; writes only the sample lists (ISIN and stratum fields, never
document text) under doc/audit/geo_kiid_global/.

  --stage sample              draw holdout A + its reserve, holdout B + its reserve, then dev; refuses to overwrite an existing draw (a sealed sample is drawn once).
  --stage read --set dev      print the investing sentences of every fund of the dev sample, in batches, to be labelled by reading (document first, blind to the
                              factsheet). holdout_a / reserve_a / holdout_b / reserve_b are refused until a commit message carries GEO-KIID-GLOBAL-FROZEN.
  --stage open --set holdout_a  (holdout_b / reserve_b stay sealed for good: Q2b not viable, PREREG section 10, log 3643)
                              after the freeze only: the frozen code on the holdout prints ONLY n_changed (Geography, Development_Status or
                              Geography_Source would change; holdout B on the 2b tier's SHADOW result, PREREG section 10); below 55 it extends from the reserve
                              in order; writes opened_<holdout>.csv once (ISIN and strata, never an outcome). read / measure on a holdout use that list.
  --stage measure --set dev   the 2a guard against the labels (labels_<set>.csv): per group, Geography_Source with the guard OFF and ON (classify_utils.
                              derive_geography_source, the stored value), and the precision of the changed sources (PREREG section 7: right / changed, one-sided 95 %
                              Wilson and exact lower bounds), and gate 1 (wrong named regions / Emerging). holdout_b / reserve_b: the 2b tier's outcome on the
                              SHADOW result (PREREG section 10). Sealed sets refused before the freeze, like --stage read.
  --stage kappa               the blind inter-rater check (PREREG section 5): Cohen's kappa of the second rater's interrater.csv (a blind fresh agent, PREREG section 10) against labels_dev.csv on the
                              same rows (category = label, or region:<region>); refuses while a row of the second rater's file is unlabelled; lists the disagreements.
                              Gate: kappa >= 0.8 before any calibration.
  --stage calibrate           T_region / T_em per nature group for the 2b factsheet tier (PREREG section 6: zero false positives + 3 pp; a group with fewer
                              than 15 regional / emerging cases: + max(3 pp, Wilson upper bound), PREREG section 10) on the FND-0441 labelled sets + dev, the latest usable edition of each;
                              refused until --stage kappa passes. Prints a proposal; writes nothing.

Populations (current universe, KIID status not WRONG_DOC, none of the excluded ISINs):
  G1 / G2 / G3 = Geography 'Global' sourced 'kiid' whose KIID extractor (classify_utils.geography_kiid_trace, the switch OFF) returns Global through the objective
                 window by a benchmark name (GEO_KIID_BENCHMARK_SIGNALS) / the bare "de todo el mundo" / any other phrase of the Global list;
  G4           = the same funds reached by another route (product-name fallback, the multi-value US guard, an Emerging value): measured in dev only, never fixed here;
  B            = Geography 'Global' sourced 'default', not Monetario / Alternativo, whose latest geography edition is usable at draw time (no older than 120 days,
                 no row above 100, total printed weight above 0 and at most 100.01, Ireland + Luxembourg below half of the total: the domicile guard).
Strata: holdout A / reserve A by (group, nature group); holdout B / reserve B by nature group; dev by group. md5 order inside a stratum (the framework's).
Excluded: the FND-0441 samples and their ALREADY_SEEN documents (PREREG section 2), the Q0 parser sample, and every ISIN named in the PREREG or the decision record
(the funds displayed during this study before the seal)."""
from __future__ import annotations

import argparse
import csv
import re
import subprocess
import sys
from collections import Counter
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
for _p in (ROOT, ROOT / "scripts" / "audit" / "p1"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
from shared.factsheet_evidence import ground_truth as gt                     # noqa: E402
import geo_ground_truth as ggt                                                # noqa: E402  -- the FND-0441 excerpt readers (one implementation)

OUT = ROOT / "doc" / "audit" / "geo_kiid_global"
FROZEN_MARKER = "GEO-KIID-GLOBAL-FROZEN"
SEALED = ("holdout_a", "reserve_a", "holdout_b", "reserve_b")
SEALED_FOR_GOOD = ("holdout_b", "reserve_b")                                  # Q2b not viable (PREREG section 10, log 3643): never opened, kept unseen
SIZES = {"holdout_a": 125, "reserve_a": 100, "holdout_b": 80, "reserve_b": 100, "dev_per_group": 15}
MIN_PER_GROUP_A = 20
EDITION_MAX_AGE_DAYS = 120
DOMICILES = frozenset({"Ireland", "Luxembourg"})
from shared.geo_breakdown import NATURE_GROUP                                 # noqa: E402  -- one map for the draw strata and the tier
_ISIN = re.compile(r"\b[A-Z]{2}[A-Z0-9]{9}\d\b")
_FIELDS = {"holdout_a": ("isin", "group", "nature_group", "language"), "reserve_a": ("isin", "group", "nature_group", "language"),
           "holdout_b": ("isin", "nature_group", "language"), "reserve_b": ("isin", "nature_group", "language"), "dev": ("isin", "group", "nature_group", "language")}


def kiid_group(trace: tuple, benchmark_signals) -> str:
    """G1..G4 of one kiid-Global fund from its geography_kiid_trace (guard OFF). Pure."""
    value, signal, route = trace
    if value != "Global" or route != "objective":
        return "G4"
    if signal in benchmark_signals:
        return "G1"
    return "G2" if signal == "de todo el mundo" else "G3"


def edition_usable(edition, today: date) -> bool:
    """The draw-time usability of a geography edition (module docstring). Pure."""
    if not edition or not edition.get("rows"):
        return False
    as_of = edition.get("as_of")
    if as_of is None or (today - as_of).days > EDITION_MAX_AGE_DAYS:
        return False
    weights = [(label, float(w)) for label, w in edition["rows"] if w is not None]
    if any(w > 100.0 for _, w in weights):
        return False
    total = sum(w for _, w in weights if w > 0)
    if total <= 0 or total > 100.01:
        return False
    return sum(w for label, w in weights if label in DOMICILES and w > 0) < 0.5 * total


def excluded_isins() -> frozenset:
    """PREREG section 4 exclusions: the FND-0441 lists and ALREADY_SEEN, the Q0 sample, every ISIN named in the PREREG and the decision record."""
    out = set(ggt.ALREADY_SEEN)
    for path in list((ROOT / "doc" / "audit" / "geo_ground_truth").glob("*.csv")) + list((ROOT / "doc" / "audit" / "factsheet_parser_check").glob("*.csv")):
        with open(path, encoding="utf-8") as fh:
            out |= {r["isin"] for r in csv.DictReader(fh) if r.get("isin")}
    for doc in (ROOT / "doc" / "decisiones" / "PREREG_FND-0442.md", ROOT / "doc" / "audit" / "GEO_KIID_GLOBAL_FND-0442.md"):
        out |= set(_ISIN.findall(doc.read_text(encoding="utf-8")))
    return frozenset(out)


def _load() -> list:
    import shared.config  # noqa: F401  loads .env
    from shared.db import get_connection
    conn = get_connection()
    try:
        rows = conn.execute("""
            SELECT fm.isin, fm.fund_nature, fm.geography, fm.geography_source, k.raw_kiid_text, k.language, k.kiid_status
            FROM silver.fund_master fm JOIN bronze.fund_kiid_metadata k ON k.isin = fm.isin AND k.kiid_class = 1
            WHERE fm.in_current_universe = 1 AND fm.geography = 'Global' ORDER BY fm.isin
        """).fetchall()
        from shared.factsheet_evidence.store import load_editions
        editions = load_editions(conn, "geography", [r[0] for r in rows if r[3] == "default"], n=1)
        conn.rollback()
    finally:
        conn.close()
    keys = ("isin", "nature", "geography", "source", "text", "language", "status")
    return [dict(zip(keys, r), edition=(editions.get(r[0]) or [None])[0]) for r in rows]


def populations(rows, today: date, exclude=frozenset()) -> dict:
    """{'A': [...], 'B': [...], 'G1'..'G4': [...]} (module docstring). Pure apart from the classifier it calls."""
    from proyecto1.core import classify_utils as cu
    pops = {k: [] for k in ("A", "B", "G1", "G2", "G3", "G4")}
    for r in rows:
        if r["status"] == "WRONG_DOC" or r["isin"] in exclude:
            continue
        lang, ng = r["language"] or "??", NATURE_GROUP.get(r["nature"], "other")
        if r["source"] == "kiid":
            g = kiid_group(cu.geography_kiid_trace(r["text"] or "", benchmark_guard=False), cu.GEO_KIID_BENCHMARK_SIGNALS)
            item = {"isin": r["isin"], "group": g, "nature_group": ng, "language": lang}
            pops[g].append({**item, "stratum": g})
            if g != "G4":
                pops["A"].append({**item, "stratum": f"{g}|{ng}"})
        elif r["source"] == "default" and r["nature"] in NATURE_GROUP and edition_usable(r["edition"], today):
            pops["B"].append({"isin": r["isin"], "nature_group": ng, "language": lang, "stratum": ng})
    return pops


def draw(pops: dict, exclude=frozenset()) -> dict:
    """Holdout A + reserve A, holdout B + reserve B, then dev (15 per group, excluding everything drawn before). Pure."""
    drawn = gt.draw_sealed({"A": pops["A"], "B": pops["B"]},
                           [("holdout_a", "A", SIZES["holdout_a"]), ("reserve_a", "A", SIZES["reserve_a"]),
                            ("holdout_b", "B", SIZES["holdout_b"]), ("reserve_b", "B", SIZES["reserve_b"])], exclude=exclude)
    taken = frozenset(exclude) | {x["isin"] for s in drawn.values() for x in s}
    dev = []
    for g in ("G1", "G2", "G3", "G4"):
        dev += gt.stratified_sample(pops[g], SIZES["dev_per_group"], exclude=taken)
    drawn["dev"] = sorted(dev, key=lambda x: (x["group"], gt.md5_key(x["isin"])))
    per_group = {g: sum(1 for x in drawn["holdout_a"] if x["group"] == g) for g in ("G1", "G2", "G3")}
    if min(per_group.values()) < MIN_PER_GROUP_A:
        raise ValueError(f"holdout A holds fewer than {MIN_PER_GROUP_A} of a group: {per_group}")
    return drawn


def _git_messages() -> list:
    try:
        return subprocess.run(["git", "log", "-300", "--format=%B%x00"], cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", timeout=60,
                              check=True).stdout.split("\0")
    except Exception:                                                  # noqa: BLE001 -- unreadable git means sealed
        return []


def _assert_readable(name: str) -> None:
    """Sealed sets wait for the freeze; holdout B / reserve B stay sealed after it too (Q2b not viable, PREREG section 10, log 3643)."""
    if name in SEALED_FOR_GOOD:
        raise PermissionError(f"{name} stays sealed for good: Q2b is not viable (PREREG section 10, FND-0442 log 3643)")
    gt.assert_readable(name, gt.holdout_unlocked(_git_messages(), FROZEN_MARKER), sealed=SEALED)


def stage_sample(today: date) -> int:
    if OUT.exists() and any(OUT.glob("*.csv")):
        print(f"[REFUSED] {OUT} already holds a draw: a sealed sample is drawn once")
        return 2
    exclude = excluded_isins()
    pops = populations(_load(), today, exclude)
    drawn = draw(pops, exclude)
    OUT.mkdir(parents=True, exist_ok=True)
    lines = [f"# Sealed samples of FND-0442 Phase 2 (PREREG section 4), drawn {today.isoformat()} by scripts/audit/p1/geo_kiid_global.py --stage sample.", "",
             "Populations: " + ", ".join(f"{k} {len(v)}" for k, v in pops.items()) + f"; excluded ISINs {len(exclude)}.",
             f"Sealed until a commit message carries `{FROZEN_MARKER}`: " + ", ".join(SEALED) + ".", ""]
    for name in ("holdout_a", "reserve_a", "holdout_b", "reserve_b", "dev"):
        sample = drawn[name]
        text = gt.sample_csv(sample, _FIELDS[name])
        (OUT / f"{name}.csv").write_bytes(text.encode("utf-8"))
        digest = gt.digest(text)
        lines.append(f"- `{name}.csv`: {len(sample)} funds, sha256 `{digest}`")
        print(f"[SAMPLE] {name}: {len(sample)} funds, sha256 {digest[:16]}")
    (OUT / "SAMPLES.md").write_bytes(("\n".join(lines) + "\n").encode("utf-8"))
    print("[POPULATION] " + ", ".join(f"{k} {len(v)}" for k, v in pops.items()))
    return 0


def stage_read(name: str, batch: int, size: int, width: int) -> int:
    _assert_readable(name)
    listed = _listed(name)
    part = listed[batch * size: (batch + 1) * size]
    docs = {x["isin"]: x for x in ggt._load({r["isin"] for r in part})}
    print(f"[{name}] batch {batch}: funds {batch * size + 1}-{batch * size + len(part)} of {len(listed)}")
    for i, r in enumerate(part, batch * size + 1):
        text = docs.get(r["isin"], {}).get("text")
        body = ggt.investment_sentences(text, width=width) or "(no investing sentence) " + ggt.objective_excerpt(text, width)
        print(f"{i} {r['isin']} {r.get('group', '')} {r['language']} {r['nature_group']}: {body}")
    return 0


EMERGING_STATUSES = frozenset({"Emerging", "Frontier"})
EVIDENCE_SOURCES = frozenset({"kiid", "name", "mandate", "index"})
Z_ONE_SIDED_95 = 1.6448536269514722


def value_right(label: str, region: str, geography, development_status) -> bool:
    """The stored value against a document label (FND-0441 labelling rules, PREREG section 5): global = Global and not Emerging / Frontier; emerging = Global +
    Emerging / Frontier (the standard representation); region = that region; not_stated = no value is right (a region for a silent document is wrong). Pure."""
    em = development_status in EMERGING_STATUSES
    if label == "global":
        return geography == "Global" and not em
    if label == "emerging":
        return geography == "Global" and em
    if label == "region":
        return bool(region) and geography == region
    return False


def source_right(source, label: str, region: str, geography, development_status) -> bool:
    """PREREG section 7, gate 2: `default` is right only on a document that states no mandate; an evidence source is right when its value is; `factsheet` also
    when the document states nothing and the value is Global; any other source (unreproduced, None) is wrong. Pure."""
    if source == "default":
        return label == "not_stated"
    if source == "factsheet" and label == "not_stated":
        return geography == "Global"
    if source in EVIDENCE_SOURCES or source == "factsheet":
        return value_right(label, region, geography, development_status)
    return False


def lower_bounds(k: int, n: int) -> tuple:
    """(one-sided 95 % Wilson lower, exact Clopper-Pearson lower) of k right of n; (None, None) when n is 0."""
    if n == 0:
        return None, None
    from scipy.stats import beta
    from shared.fee_state import wilson_interval
    exact = 0.0 if k == 0 else float(beta.ppf(0.05, k, n - k + 1))
    return wilson_interval(k, n, z=Z_ONE_SIDED_95)[0], exact


def measure_sources(funds) -> dict:
    """funds: dicts with group, src_off, src_on, label, region, geography, development_status. Per group (and 'all'): n, the source transitions, the changed
    sources and how many are right (PREREG section 7 gate 2), and the stored values right (reported, not gating). Pure."""
    out = {}
    for g in sorted({f["group"] for f in funds}) + ["all"]:
        part = [f for f in funds if g == "all" or f["group"] == g]
        changed = [f for f in part if f["src_off"] != f["src_on"]]
        right = [f for f in changed if source_right(f["src_on"], f["label"], f["region"], f["geography"], f["development_status"])]
        named = [f for f in changed if f["geography"] != "Global" or f["development_status"] in EMERGING_STATUSES]
        out[g] = {"n": len(part), "transitions": Counter(f"{f['src_off']}->{f['src_on']}" for f in changed),
                  "changed": len(changed), "right": len(right), "wrong": sorted(f["isin"] for f in changed if f not in right),
                  "wrong_named": sum(not value_right(f["label"], f["region"], f["geography"], f["development_status"]) for f in named),   # gate 1
                  "values_right": sum(value_right(f["label"], f["region"], f["geography"], f["development_status"]) for f in part)}
    return out


def _load_measure(isins, params=None) -> dict:
    import shared.config  # noqa: F401  loads .env
    from shared.db import get_connection
    conn = get_connection()
    try:
        rows = conn.execute("""
            SELECT fm.isin, fm.geography, fm.development_status, fm.fund_name, fm.benchmark_declared, fm.fund_nature, fm.theme, k.raw_kiid_text, k.kiid_status
            FROM silver.fund_master fm JOIN bronze.fund_kiid_metadata k ON k.isin = fm.isin AND k.kiid_class = 1 WHERE fm.isin = ANY(%s)
        """, (list(isins),)).fetchall()
        conn.rollback()
    finally:
        conn.close()
    keys = ("isin", "geography", "development_status", "name", "benchmark", "nature", "theme", "text", "status")
    out = {r[0]: dict(zip(keys, r)) for r in rows}
    if params is not None:                                             # holdout B: the 2b tier's inputs, read as the pipeline reads them
        from shared.config import GEO_FACTSHEET_SUM_MAX_PCT
        from shared.geo_breakdown import load_editions, load_stored_pairs
        conn = get_connection()
        try:
            editions = load_editions(conn, list(isins), n=params["min_editions"], sum_max=float(GEO_FACTSHEET_SUM_MAX_PCT))
            stored = load_stored_pairs(conn, list(isins))
            conn.rollback()
        finally:
            conn.close()
        for isin, d in out.items():
            d["editions"], d["stored"] = editions.get(isin, []), stored.get(isin)
    return out


# --- the opening check (PREREG section 4; Q2b on the shadow result, section 10) ---------------------------------------------------------------------
OPENING_FLOOR = 55                 # PREREG section 4: a holdout opens with at least 55 funds whose Geography, Development_Status or Geography_Source change
OPENING_FLOOR_RULED = {"holdout_a": 44}   # owner ruling (PREREG section 10, log 3645): every changed fund of holdout A + its whole reserve at the frozen code
OPENED_FIELDS = {"holdout_a": _FIELDS["holdout_a"] + ("origin",), "holdout_b": _FIELDS["holdout_b"] + ("origin",)}
RESERVE_OF = {"holdout_a": "reserve_a", "holdout_b": "reserve_b"}


def tier_outcome(result, keep: tuple) -> tuple:
    """The (token, source) Q2b is judged on (PREREG section 10, owner 2026-12-07): the written pair when N editions agree, else the SHADOW result (what the
    tier writes once a second agreeing edition exists), else `keep`. Pure."""
    from shared.factsheet_evidence.tier import WRITE
    if result.evidence == WRITE:
        return result.value, result.source
    if result.shadow is not None:
        return result.shadow[0], result.shadow[1]
    return keep


def b_outcome(d: dict, params: dict) -> tuple:
    """(Geography, Development_Status, Geography_Source) of one holdout-B fund under the 2b tier, judged on its shadow result; the stored triple when the
    tier gives no label. The token is derived as the pipeline derives it (_derive_geography_en, derive_development_status). d: geography,
    development_status, name, nature, editions, stored. Pure apart from the classifier."""
    from proyecto1.core import classify_utils as cu
    token = cu.geography_es_token(d["geography"], d["development_status"])
    stored = d.get("stored") or (None, None)
    r = cu.resolve_geography_factsheet(token, "default", nature=d["nature"], editions=d.get("editions") or [], stored_value=stored[0],
                                       stored_source=stored[1], params=params, detail=True)
    value, source = tier_outcome(r, (token, "default"))
    if source == "default" or not value:
        return d["geography"], d["development_status"], "default"
    name_l = (d.get("name") or "").lower()
    geo = cu._derive_geography_en(value, name_l)
    return geo, cu.derive_development_status(value, geo, name_l), source


def a_changed(d: dict) -> bool:
    """Whether the 2a guard changes one holdout-A fund: its Geography_Source (derive_geography_source OFF vs ON) or its KIID value. Pure apart from the
    classifier."""
    from proyecto1.core import classify_utils as cu
    args = (d["geography"], d["text"], d["name"], d["benchmark"], d["nature"], d["theme"], d["status"])
    if cu.derive_geography_source(*args, benchmark_guard=False) != cu.derive_geography_source(*args, benchmark_guard=True):
        return True
    return cu.geography_kiid_trace(d["text"] or "", benchmark_guard=False)[0] != cu.geography_kiid_trace(d["text"] or "", benchmark_guard=True)[0]


def b_changed(d: dict, params: dict) -> bool:
    return b_outcome(d, params) != (d["geography"], d["development_status"], "default")


def open_holdout(holdout, reserve, changed, floor: int = OPENING_FLOOR) -> tuple:
    """(opened list, n_changed, reserve funds used, floor met): the holdout, extended from the reserve in its order until `floor` changed funds (PREREG
    section 4). `changed(isin)` -> bool. Pure."""
    opened = [{**r, "origin": "holdout"} for r in holdout]
    n = sum(bool(changed(r["isin"])) for r in holdout)
    used = 0
    for r in reserve:
        if n >= floor:
            break
        opened.append({**r, "origin": "reserve"})
        used += 1
        n += bool(changed(r["isin"]))
    return opened, n, used, n >= floor


def stage_open(name: str) -> int:
    """Run the frozen code on a holdout and print ONLY n_changed; write opened_<holdout>.csv (ISIN and strata, never an outcome) once the floor is met."""
    if name not in RESERVE_OF:
        print(f"[REFUSED] --stage open takes holdout_a or holdout_b, not {name}")
        return 2
    _assert_readable(name)
    target = OUT / f"opened_{name}.csv"
    if target.exists():
        print(f"[REFUSED] {target.name} exists: a holdout is opened once")
        return 2
    lists = {}
    for key in (name, RESERVE_OF[name]):
        with open(OUT / f"{key}.csv", encoding="utf-8") as fh:
            lists[key] = list(csv.DictReader(fh))
    params = None
    if name == "holdout_b":
        from shared.geo_breakdown import factsheet_params
        params = factsheet_params(date.today())
        if not any(params["t_region"].values()) and not any(params["t_em"].values()):
            print("[REFUSED] no T_region / T_em in shared.config: calibrate first (--stage calibrate, then the config commit)")
            return 2
    db = _load_measure([r["isin"] for rows in lists.values() for r in rows], params=params)
    check = (lambda i: i in db and a_changed(db[i])) if name == "holdout_a" else (lambda i: i in db and b_changed(db[i], params))
    floor = OPENING_FLOOR_RULED.get(name, OPENING_FLOOR)
    opened, n, used, ok = open_holdout(lists[name], lists[RESERVE_OF[name]], check, floor=floor)
    print(f"[OPEN {name}] n_changed {n} (floor {floor}) | holdout {len(lists[name])} + reserve {used} of {len(lists[RESERVE_OF[name]])}")
    if not ok:
        print(f"[REFUSED] {name} stays sealed: the reserve is exhausted below the floor (PREREG section 4); report to the owner")
        return 1
    text = gt.sample_csv(opened, OPENED_FIELDS[name])
    target.write_bytes(text.encode("utf-8"))
    print(f"[OPEN {name}] {target.name}: {len(opened)} funds, sha256 {gt.digest(text)}")
    return 0


def _listed(name: str) -> list:
    """The funds of one set: an opened holdout (opened_<name>.csv, from --stage open) or the drawn list. A holdout not yet opened is refused."""
    path = OUT / (f"opened_{name}.csv" if name in RESERVE_OF else f"{name}.csv")
    if not path.exists():
        raise PermissionError(f"{name} is not opened: run --stage open --set {name} first (PREREG section 4)")
    with open(path, encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def stage_measure(name: str) -> int:
    _assert_readable(name)
    from proyecto1.core import classify_utils as cu
    listed = _listed(name)
    with open(OUT / f"labels_{name}.csv", encoding="utf-8") as fh:
        labels = {r["isin"]: r for r in csv.DictReader(fh, delimiter=";")}
    params = None
    if name in ("holdout_b", "reserve_b"):                             # Q2b: the 2b tier on the stored (2a-independent) default funds, shadow result
        from shared.geo_breakdown import factsheet_params
        params = factsheet_params(date.today())
    db = _load_measure([r["isin"] for r in listed], params=params)
    funds = []
    for r in listed:
        d, lab = db.get(r["isin"]), labels.get(r["isin"])
        if d is None or lab is None:
            print(f"[SKIP] {r['isin']}: {'not in fund_master' if d is None else 'no label'}")
            continue
        base = {"isin": r["isin"], "group": r.get("group") or r.get("nature_group"), "label": lab["label"], "region": lab.get("region") or ""}
        if params is not None:
            geo, dev, src = b_outcome(d, params)
            funds.append({**base, "geography": geo, "development_status": dev, "src_off": "default", "src_on": src})
            continue
        args = (d["geography"], d["text"], d["name"], d["benchmark"], d["nature"], d["theme"], d["status"])
        funds.append({**base, "geography": d["geography"], "development_status": d["development_status"],
                      "src_off": cu.derive_geography_source(*args, benchmark_guard=False), "src_on": cu.derive_geography_source(*args, benchmark_guard=True)})
    for g, m in measure_sources(funds).items():
        wl, ex = lower_bounds(m["right"], m["changed"])
        bounds = f" | Wilson lower {wl:.3f}, exact lower {ex:.3f}" if wl is not None else ""
        print(f"[{name} {g}] n {m['n']} | changed sources {m['changed']}, right {m['right']}{bounds} | wrong named regions / Emerging {m['wrong_named']} | transitions {dict(m['transitions'])}"
              f" | values right {m['values_right']} of {m['n']}" + (f" | wrong: {', '.join(m['wrong'])}" if m["wrong"] and name not in SEALED else ""))
    return 0


KAPPA_GATE = 0.8


def label_category(row) -> str:
    """One label as a category for the inter-rater check: global / emerging / not_stated / region:<region>. Pure."""
    label = (row.get("label") or "").strip().lower()
    return f"region:{(row.get('region') or '').strip()}" if label == "region" else label


def cohen_kappa(pairs) -> tuple:
    """(kappa, observed agreement) of (rater 1, rater 2) category pairs; kappa is 1.0 when both raters use one same category throughout. Pure."""
    n = len(pairs)
    if n == 0:
        raise ValueError("no pairs")
    observed = sum(a == b for a, b in pairs) / n
    first, second = Counter(a for a, _ in pairs), Counter(b for _, b in pairs)
    expected = sum(first[c] * second[c] for c in set(first) | set(second)) / (n * n)
    return (1.0 if expected == 1.0 else (observed - expected) / (1.0 - expected)), observed


INTERRATER_FILES = {1: "interrater.csv", 2: "interrater_run2.csv", 3: "interrater_run3.csv"}   # PREREG section 10: blind fresh agents, stored unedited
# (run 1 log 3634: FAIL 0.519; run 2 log 3637: FAIL 0.000 by prevalence, observed 0.95; run 3 log 3639: stratified over the calibration labels)


def first_rater_labels(corrected: bool = False) -> dict:
    """{isin: label row} of the whole calibration label set, an ISIN in several files keeping its first label in CALIBRATION_LABELS order (PREREG s10).
    corrected=True applies label_corrections.csv on top (the owner-ruled disputes and the re-read, PREREG s10 log 3641): calibration uses it; the kappa
    gate never does (it judges the labels as they stood when rated)."""
    out = {}
    for path in CALIBRATION_LABELS:
        with open(path, encoding="utf-8") as fh:
            for r in csv.DictReader(fh, delimiter=";"):
                out.setdefault(r["isin"], r)
    if corrected and LABEL_CORRECTIONS.exists():
        with open(LABEL_CORRECTIONS, encoding="utf-8") as fh:
            for r in csv.DictReader(fh, delimiter=";"):
                if r["isin"] not in out:
                    raise ValueError(f"label_corrections.csv corrects an unlabelled ISIN: {r['isin']}")
                out[r["isin"]] = r
    return out


def gwet_ac1(pairs) -> float:
    """Gwet's AC1 of two raters' categories (robust to a dominant category; reported next to kappa, never gating). Pure."""
    n = len(pairs)
    if n == 0:
        raise ValueError("no pairs")
    cats = sorted({c for p in pairs for c in p})
    po = sum(a == b for a, b in pairs) / n
    pi = {c: (sum(a == c for a, _ in pairs) + sum(b == c for _, b in pairs)) / (2 * n) for c in cats}
    pe = sum(p * (1 - p) for p in pi.values()) / max(len(cats) - 1, 1)
    return 1.0 if pe == 1.0 else (po - pe) / (1 - pe)


def stage_kappa(run: int = 3) -> int:
    INTERRATER_FILE = INTERRATER_FILES[run]
    with open(OUT / INTERRATER_FILE, encoding="utf-8") as fh:
        owner = list(csv.DictReader(fh, delimiter=";"))
    mine = first_rater_labels()
    blank = [r["isin"] for r in owner if not (r.get("label") or "").strip()]
    if blank:
        print(f"[REFUSED] {len(blank)} of {len(owner)} rows of {INTERRATER_FILE} are not labelled yet")
        return 2
    missing = [r["isin"] for r in owner if r["isin"] not in mine]
    if missing:
        print(f"[REFUSED] no first-rater label: {', '.join(missing)}")
        return 2
    pairs = [(label_category(r), label_category(mine[r["isin"]])) for r in owner]
    kappa, observed = cohen_kappa(pairs)
    print(f"[KAPPA run {run}] n {len(pairs)} | observed agreement {observed:.3f} | Cohen's kappa {kappa:.3f} | Gwet's AC1 {gwet_ac1(pairs):.3f} (reported) | gate >= {KAPPA_GATE}: "
          + ("PASS" if kappa >= KAPPA_GATE else "FAIL (calibration stops; the rules are revisited)"))
    for r, (o, m) in zip(owner, pairs):
        if o != m:
            print(f"  [DISAGREE] {r['isin']}: second rater {o} | first rater {m}")
    return 0 if kappa >= KAPPA_GATE else 1


CALIBRATION_MARGIN = 0.03          # PREREG section 6: + 3 pp above the highest share among the cases where a label would be a false positive
MIN_CALIBRATION_CASES = 15         # PREREG section 10 (owner 2026-12-07): fewer regional (emerging) cases widen the margin to the Wilson bound
GROUND_TRUTH = ROOT / "doc" / "audit" / "geo_ground_truth"
LABEL_CORRECTIONS = OUT / "label_corrections.csv"   # PREREG s10 (log 3641): owner-ruled disputes and the re-read of the weak not_stated labels
CALIBRATION_LABELS = (GROUND_TRUTH / "labels_dev.csv", GROUND_TRUTH / "labels_holdout.csv", GROUND_TRUTH / "labels_kiidonly.csv", OUT / "labels_dev.csv")


def calibration_edition(editions, usable):
    """The edition a labelled fund is calibrated on: the latest usable one of its latest editions (None when none is usable). Pure."""
    for e in sorted(editions or (), key=lambda e: e["as_of"], reverse=True):
        if usable(e):
            return e
    return None


def _threshold(fp_shares, n_cases: int, margin: float, min_cases: int) -> tuple:
    """(threshold or None, note). Zero false positives: the highest share among the false-positive candidates + margin. Fewer than `min_cases` cases
    (PREREG section 10, owner 2026-12-07): the margin is max(margin, the one-sided 95 % Wilson upper bound of 0 false positives of the candidates). None
    when the threshold would exceed 100 %, or with no case at all."""
    from shared.factsheet_evidence.calibrate import wilson_upper
    if n_cases == 0:
        return None, "no case: tier off for the group"
    top = max(fp_shares) if fp_shares else 0.0
    used, why = margin, f"+ {margin:.0%}"
    if n_cases < min_cases:
        wu = wilson_upper(0, len(fp_shares)) if fp_shares else 1.0
        used, why = max(margin, wu), f"+ max({margin:.0%}, Wilson upper {wu:.1%} of 0/{len(fp_shares)}) ({n_cases} cases < {min_cases})"
    t = top + used
    if t > 1.0:
        return None, f"no threshold: {top:.1%} {why} exceeds 100 %"
    return round(t, 4), f"max false-positive share {top:.1%} {why}"


def calibrate_thresholds(cases, *, writable_regions, margin: float = CALIBRATION_MARGIN, min_cases: int = MIN_CALIBRATION_CASES) -> dict:
    """PREREG section 6 calibration per nature group. cases: dicts with group, label, region, and the calibration edition's top_region, top_share,
    em_share, mapped_share. T_region: zero false positives among the cases a region label would make wrong (any case whose labelled region is not the
    edition's top region: global, emerging, not stated, another region) + margin; T_em: among the cases labelled global, not stated or a writable
    (developed) region. Only cases at or above the mapped-share floor are judged by the rules, so the caller passes those. Returns {group: {...}}. Pure."""
    out = {}
    for g in sorted({c["group"] for c in cases}):
        part = [c for c in cases if c["group"] == g]
        regional = [c for c in part if c["label"] == "region" and c["region"] in writable_regions]
        hits = [c for c in regional if c["top_region"] == c["region"]]
        fp_region = [c["top_share"] for c in part if not (c["label"] == "region" and c["region"] == c["top_region"])]
        emerging = [c for c in part if c["label"] == "emerging"]
        fp_em = [c["em_share"] for c in part if c["label"] in ("global", "not_stated") or (c["label"] == "region" and c["region"] in writable_regions)]
        t_region, note_r = _threshold(fp_region, len(regional), margin, min_cases)
        t_em, note_e = _threshold(fp_em, len(emerging), margin, min_cases)
        out[g] = {"n": len(part), "n_regional": len(regional), "n_emerging": len(emerging), "t_region": t_region, "t_em": t_em,
                  "region_recall": sum(1 for c in hits if t_region is not None and c["top_share"] >= t_region),
                  "em_recall": sum(1 for c in emerging if t_em is not None and c["em_share"] >= t_em), "note_region": note_r, "note_em": note_e}
    return out


def stage_calibrate() -> int:
    if stage_kappa(max(INTERRATER_FILES)) != 0:
        print("[REFUSED] calibration needs the latest blind inter-rater run to pass first (PREREG sections 5 and 10)")
        return 2
    import shared.config  # noqa: F401  loads .env
    from shared import geo_breakdown as gb
    from shared.db import get_connection
    from proyecto1.core import classify_utils as cu
    labels = first_rater_labels(corrected=True)
    params = gb.factsheet_params(date.today())
    conn = get_connection()
    try:
        natures = dict(conn.execute("SELECT isin, fund_nature FROM silver.fund_master WHERE isin = ANY(%s)", (list(labels),)).fetchall())
        editions = gb.load_editions(conn, list(labels), n=params["min_editions"], sum_max=shared.config.GEO_FACTSHEET_SUM_MAX_PCT)
        conn.rollback()
    finally:
        conn.close()
    cases, skipped = [], Counter()
    for isin, lab in labels.items():
        group = NATURE_GROUP.get(natures.get(isin))
        e = calibration_edition(editions.get(isin), lambda x: cu._geo_usable(x, params))
        if group is None or e is None:
            skipped["no group" if group is None else "no usable edition"] += 1
            continue
        if e["mapped_share"] < params["min_mapped_share"]:
            skipped["mapped share below the floor"] += 1
            continue
        cases.append({"isin": isin, "group": group, "label": lab["label"], "region": lab.get("region") or "", "top_region": e["top_region"],
                      "top_share": e["top_share"], "em_share": e["em_share"], "mapped_share": e["mapped_share"]})
    print(f"[CALIBRATE] {len(labels)} labelled funds, {len(cases)} judged; skipped {dict(skipped)}")
    for g, r in calibrate_thresholds(cases, writable_regions=params["writable_regions"]).items():
        print(f"[CALIBRATE {g}] n {r['n']} | T_region {r['t_region']} ({r['note_region']}; regional {r['n_regional']}, recall {r['region_recall']}) | "
              f"T_em {r['t_em']} ({r['note_em']}; emerging {r['n_emerging']}, recall {r['em_recall']})")
    print("[CALIBRATE] a proposal for the decision record; shared/config.py changes only in a commit that cites it")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--stage", choices=["sample", "read", "open", "measure", "kappa", "calibrate"], required=True)
    ap.add_argument("--set", dest="name", choices=list(_FIELDS), default="dev")
    ap.add_argument("--run", type=int, choices=sorted(INTERRATER_FILES), default=max(INTERRATER_FILES), help="--stage kappa: the inter-rater run")
    ap.add_argument("--batch", type=int, default=0)
    ap.add_argument("--size", type=int, default=20)
    ap.add_argument("--width", type=int, default=620)
    args = ap.parse_args(argv)
    try:
        if args.stage == "sample":
            return stage_sample(date.today())
        if args.stage == "open":
            return stage_open(args.name)
        if args.stage == "measure":
            return stage_measure(args.name)
        if args.stage == "kappa":
            return stage_kappa(args.run)
        if args.stage == "calibrate":
            return stage_calibrate()
        return stage_read(args.name, args.batch, args.size, args.width)
    except PermissionError as exc:
        print(f"[REFUSED] {exc}")
        return 3


if __name__ == "__main__":
    sys.exit(main())
