"""
scripts/audit/p1/credit_quality_factsheet_s5.py -- FND-0402 plan v3.2 S5: fidelity and impact of the DB factsheet tier of Credit_Quality. READ-ONLY.

It writes nothing to the database and flips no switch: the tier (classify_utils.resolve_credit_quality_factsheet, CREDIT_QUALITY_FACTSHEET_ENABLED OFF) is
called here directly, with the parameters the pipeline would read (shared/credit_breakdown.factsheet_params).

  impact    whole-universe replay with the tier ON. Per fund: the S1 pair (value, source) replayed from the stored name / nature / family / KIID text
            (the S1 replay proved it identical to the pipeline), then pass 1 of the tier with no stored source (the column does not exist yet), then
            pass 2 fed with the pass-1 output as the stored pair (the second P1 pass after the migration). Checks: changes only in RF Corto / RF Flexible;
            0 name/KIID High Yield lowered; 0 name/KIID Mixed raised to Investment Grade; 0 factsheet Investment Grade that breaks the rule-3 guard
            (HY_upper < T_ig, rated share >= cap, age <= window); IE00008TZ2E8 -> High Yield; pass 2 == pass 1 (fixpoint); the pair contract.
            Impact: transitions S1 -> tier and stored -> tier; the named Defensiva diff against the latest scoring, the PRODUCTION and the newest DRAFT.
  seal      draws the stratified eye-check sample BEFORE any PDF is read: changed funds, truncated valid editions, editions with short-term or
            legend-less weight (in that order, disjoint, ordered by sha256 of a fixed salt + ISIN). Writes sample.json and prints its digest, to be
            logged on the ticket before `fidelity` runs.
  fidelity  over the sealed sample (digest re-checked) and every changed fund: (1) storage: the stored text of the edition, re-parsed by the
            production parser (harvest/fmdb_fields.parse_fields), gives the stored rows exactly; (2) an independent read of the PDF page with
            pdfplumber (the stored rows come from PyMuPDF text) gives the same label / weight pairs, when the PDF on disk is the stored version;
            (3) one PNG crop of the printed Credit Quality block per sampled fund, five per sheet, for the eye check (label mapping, truncation, sign).

    python scripts/audit/p1/credit_quality_factsheet_s5.py impact   [--today YYYY-MM-DD] [--out-dir out/audit/fnd0402_credit/s5]
    python scripts/audit/p1/credit_quality_factsheet_s5.py seal     [--out-dir ...]
    python scripts/audit/p1/credit_quality_factsheet_s5.py fidelity [--out-dir ...] [--pdf-dir C:/data/fondos/ficha_db]

`impact` also writes pit_overlay.json ({isin: {"Credit_Quality": tier value}} where it differs from the stored value) for the owner-run PIT sensitivity:
    python scripts/launch/p3_pit_backtest.py --attribute-overlay out/audit/fnd0402_credit/s5/pit_overlay.json   (ON; the same command without it is OFF)

Output under --out-dir: impact.json / impact.md, sample.json, fidelity.json / fidelity.md, crops/sheet_NN.png. Exit 0, or 1 when a check fails.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import Counter
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
for _p in (ROOT, ROOT / "proyecto1"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from core import classify_utils as cu  # noqa: E402
from shared import credit_breakdown as cb  # noqa: E402

RF = ("Renta Fija Corto Plazo", "Renta Fija Flexible")
HOLD_ISIN = "IE00008TZ2E8"
SALT = "FND-0402-S5"
STRATA = (("changed", 15), ("truncated", 10), ("short_or_unknown", 10))
SHORT_TERM = frozenset({"A-1+", "A-1", "A-2", "A-3"})
DEFAULT_OUT = ROOT / "out" / "audit" / "fnd0402_credit" / "s5"

Q_FUNDS = """
    SELECT fm.isin, fm.fund_name, fm.fund_nature, fm.family, fm.credit_quality, fm.in_current_universe, k.raw_kiid_text
    FROM fund_master fm
    LEFT JOIN fund_kiid_metadata k ON k.isin = fm.isin AND k.kiid_class = 1
    ORDER BY fm.isin
"""
Q_DEFENSIVA = """
    SELECT isin, eligible, score_total, as_of_date FROM fund_scores
    WHERE block = 'Defensiva' AND as_of_date = (SELECT max(as_of_date) FROM fund_scores)
"""
Q_HELD = """
    SELECT s.status, s.scenario_id, w.isin FROM portfolio_weights w JOIN portfolio_scenarios s ON s.scenario_id = w.scenario_id
    WHERE w.block = 'Defensiva' AND s.scenario_id IN (
        (SELECT scenario_id FROM portfolio_scenarios WHERE status = 'PRODUCTION' LIMIT 1),
        (SELECT scenario_id FROM portfolio_scenarios WHERE status = 'DRAFT' ORDER BY created_at DESC LIMIT 1))
"""
Q_EDITION_ROWS = """
    SELECT b.as_of, b.rank, b.label_raw, b.label, b.weight_pct, b.data_as_of
    FROM silver.fund_factsheet_breakdown b
    WHERE b.isin = %s AND b.section = 'credit'
      AND b.as_of = (SELECT max(as_of) FROM silver.fund_factsheet_breakdown WHERE isin = %s AND section = 'credit')
    ORDER BY b.rank
"""
Q_TEXT = """
    SELECT pdf_sha256, text_fast, text_layout FROM bronze.fund_factsheet_text
    WHERE isin = %s AND as_of = %s ORDER BY extracted_at DESC LIMIT 1
"""


def _inter17(value, source, nature):
    if nature in cu.CQ_NOT_APPLICABLE_NATURES and value is not None and value != "Not Applicable":
        return "Not Applicable", "not_applicable"
    return value, source


def s1_pair(name, nature, family, text, hy_token):
    v, s = cu.resolve_credit_quality(*cu.derive_credit_quality_sourced(nature, (name or "").lower(), hy_token), nature=nature, family=family,
                                     fund_name=name, kiid_text=text)
    return _inter17(v, s, nature)


def _age(d, today):
    return None if d is None else (today.year * 12 + today.month) - (d.year * 12 + d.month)


def replay(funds, editions, params, today, hy_token) -> list:
    rows = []
    for isin, name, nature, family, stored, in_univ, text in funds:
        v0, s0 = s1_pair(name, nature, family, text, hy_token)
        e = editions.get(isin)
        v1, s1, dq1 = cu.resolve_credit_quality_factsheet(v0, s0, nature=nature, edition=e, today=today, params=params)
        v2, s2, _ = cu.resolve_credit_quality_factsheet(v0, s0, nature=nature, edition=e, stored_value=v1, stored_source=s1, today=today, params=params)
        rows.append({"isin": isin, "name": name, "nature": nature, "stored": stored, "in_universe": in_univ == 1, "s1": (v0, s0), "p1": (v1, s1),
                     "p2": (v2, s2), "dq": dq1[0] if dq1 else None, "edition": e})
    return rows


def checks(rows, params, today) -> dict:
    bad = {"outside_rf": [], "hy_mandate_lowered": [], "mixed_mandate_to_ig": [], "ig_guard": [], "not_fixpoint": [], "pair": []}
    for r in rows:
        (v0, s0), (v1, s1), (v2, s2), e = r["s1"], r["p1"], r["p2"], r["edition"]
        if (v1, s1) != (v0, s0) and r["nature"] not in RF:
            bad["outside_rf"].append(r["isin"])
        if s0 in ("name", "kiid") and v0 == "High Yield" and v1 != "High Yield":
            bad["hy_mandate_lowered"].append(r["isin"])
        if s0 in ("name", "kiid") and v0 == "Mixed" and v1 == "Investment Grade":
            bad["mixed_mandate_to_ig"].append(r["isin"])
        if v1 == "Investment Grade" and s1 == "factsheet":
            ok = bool(e and e["valid"] and e["HY_upper"] is not None and e["HY_upper"] < params["t_ig"] and (e["rated_share"] or 0) >= params["ig_min_rated_share"]
                      and (_age(e["data_as_of"], today) is not None and _age(e["data_as_of"], today) <= params["ig_window_months"]))
            if not ok:
                bad["ig_guard"].append(r["isin"])
        if (v2, s2) != (v1, s1):
            bad["not_fixpoint"].append(r["isin"])
        for v, s in ((v1, s1), (v2, s2)):
            if not (((v is None) == (s is None)) and ((v == "Not Applicable") == (s == "not_applicable")) and (s is None or s in cu.CQ_SOURCES)):
                bad["pair"].append(r["isin"])
    hold = next((r for r in rows if r["isin"] == HOLD_ISIN), None)
    return {"violations": {k: v for k, v in bad.items()}, "hold_isin": HOLD_ISIN, "hold_value": hold["p1"][0] if hold else None,
            "ok": not any(bad.values()) and bool(hold) and hold["p1"][0] == "High Yield"}


def impact(rows, scores, held) -> dict:
    uni = [r for r in rows if r["in_universe"]]
    by_s1 = Counter((r["nature"], r["s1"][0], r["p1"][0]) for r in uni if r["p1"][0] != r["s1"][0])
    by_stored = Counter((r["nature"], r["stored"], r["p1"][0]) for r in uni if r["p1"][0] != r["stored"])
    dq = Counter(r["dq"] for r in uni if r["dq"])
    labelled = Counter((r["nature"], r["p1"][0]) for r in uni if r["p1"][1] == "factsheet")
    elig = {i for i, s in scores.items() if s[0] == 1}
    rank = {i: k for k, i in enumerate(sorted(elig, key=lambda i: -(scores[i][1] or 0)), 1)}
    named = []
    for r in uni:
        to_hy = r["p1"][0] == "High Yield" and r["stored"] != "High Yield"
        from_hy = r["stored"] == "High Yield" and r["p1"][0] != "High Yield"
        if not (to_hy or from_hy):
            continue
        h = sorted(held.get(r["isin"], ()))
        if r["isin"] in scores or h:
            e = r["edition"] or {}
            named.append({"isin": r["isin"], "name": r["name"], "nature": r["nature"], "direction": "to HY" if to_hy else "from HY", "stored": r["stored"],
                          "s1": list(r["s1"]), "tier": list(r["p1"]), "hy_rated": e.get("HY_rated"), "rated_share": e.get("rated_share"),
                          "data_as_of": str(e.get("data_as_of")), "def_eligible": r["isin"] in elig, "def_rank": rank.get(r["isin"]), "held": h})
    named.sort(key=lambda x: (x["direction"], x["def_rank"] or 10**6, x["isin"]))
    return {"funds": len(rows), "in_universe": len(uni), "changed_vs_s1": sum(by_s1.values()), "changed_vs_stored": sum(by_stored.values()),
            "transitions_vs_s1": {f"{n} | {a} -> {b}": c for (n, a, b), c in sorted(by_s1.items(), key=str)},
            "transitions_vs_stored": {f"{n} | {a} -> {b}": c for (n, a, b), c in sorted(by_stored.items(), key=str)},
            "dq_codes": dict(dq), "factsheet_labelled": {f"{n} | {v}": c for (n, v), c in sorted(labelled.items(), key=str)},
            "defensiva_named": named, "defensiva_eligible_total": len(elig),
            "held_counts": {k: sum(1 for v in held.values() if k in v) for k in ("PRODUCTION", "DRAFT")}}


def render_impact(r: dict) -> str:
    c, i = r["checks"], r["impact"]
    L = [f"# Credit_Quality factsheet tier, S5 impact replay (FND-0402), {r['generated']}", "",
         f"Tier ON in memory (switch {'ON' if r['switch'] else 'OFF'} in shared.config); today {r['today']}; params {json.dumps(r['params'])}; "
         f"FND-0459 token {'ON' if r['hy_token'] else 'OFF'}. Scoring {r['scoring_as_of']}; PRODUCTION {r['scenarios'].get('PRODUCTION')}; newest DRAFT {r['scenarios'].get('DRAFT')}.", "",
         f"## Checks: **{'PASS' if c['ok'] else 'FAIL'}**", ""]
    L += [f"- {k}: **{len(v)}**" + (f" ({', '.join(v[:10])})" if v else "") for k, v in c["violations"].items()]
    L += [f"- {c['hold_isin']} -> **{c['hold_value']}**", "",
          f"## Impact (in universe: {i['in_universe']} of {i['funds']})", "", f"Changed vs the S1 pair: **{i['changed_vs_s1']}**; vs the stored value: **{i['changed_vs_stored']}**.", "",
          "| nature | S1 -> tier | funds |", "|---|---|---|"]
    L += [f"| {k.split(' | ')[0]} | {k.split(' | ')[1]} | {v} |" for k, v in i["transitions_vs_s1"].items()]
    L += ["", "| nature | stored -> tier | funds |", "|---|---|---|"]
    L += [f"| {k.split(' | ')[0]} | {k.split(' | ')[1]} | {v} |" for k, v in i["transitions_vs_stored"].items()]
    L += ["", f"DQ codes (pass 1): {i['dq_codes']}", f"Values labelled 'factsheet': {i['factsheet_labelled']}", "",
          f"## Defensiva named diff (High Yield moves vs stored; {i['defensiva_eligible_total']} eligible in the scoring; held PROD {i['held_counts']['PRODUCTION']}, DRAFT {i['held_counts']['DRAFT']})", "",
          "| dir | ISIN | name | nature | stored | S1 | tier | HY_rated | rated | data | eligible | rank | held |", "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for n in i["defensiva_named"]:
        hy = "" if n["hy_rated"] is None else f"{n['hy_rated']:.0%}"
        rs = "" if n["rated_share"] is None else f"{n['rated_share']:.0%}"
        L.append(f"| {n['direction']} | {n['isin']} | {(n['name'] or '')[:40]} | {n['nature']} | {n['stored']} | {n['s1'][0]} ({n['s1'][1]}) | {n['tier'][0]} ({n['tier'][1]}) | "
                 f"{hy} | {rs} | {n['data_as_of']} | {'yes' if n['def_eligible'] else 'no'} | {n['def_rank'] or ''} | {'/'.join(n['held'])} |")
    return "\n".join(L) + "\n"


def load(conn, today):
    from shared.config import CQ_EDITION_MIN_WEIGHT_PCT, CQ_EDITION_SUM_MIN_PCT, CQ_EDITION_SUM_MAX_PCT
    funds = [tuple(x) for x in conn.execute(Q_FUNDS).fetchall()]
    editions = cb.load_latest(conn, None, min_weight=CQ_EDITION_MIN_WEIGHT_PCT, sum_min=CQ_EDITION_SUM_MIN_PCT, sum_max=CQ_EDITION_SUM_MAX_PCT)
    return funds, editions


def cmd_impact(conn, out: Path, today: date, short_holders: set) -> int:
    import shared.config as cfg
    hy_token = bool(getattr(cfg, "CREDIT_QUALITY_HIGHYIELD_TOKEN_ENABLED", False))
    params = cb.factsheet_params()
    funds, editions = load(conn, today)
    rows = replay(funds, editions, params, today, hy_token)
    sc_rows = conn.execute(Q_DEFENSIVA).fetchall()
    scores = {x[0]: (x[1], x[2]) for x in sc_rows}
    held, scen = {}, {}
    for status, sid, isin in conn.execute(Q_HELD).fetchall():
        held.setdefault(isin, set()).add(status)
        scen[status] = sid
    r = {"generated": datetime.now().isoformat(timespec="seconds"), "today": str(today), "params": params, "switch": bool(cfg.CREDIT_QUALITY_FACTSHEET_ENABLED),
         "hy_token": hy_token, "scoring_as_of": str(sc_rows[0][3]) if sc_rows else None, "scenarios": scen,
         "checks": checks(rows, params, today), "impact": impact(rows, scores, held)}
    r["changed"] = [{"isin": x["isin"], "nature": x["nature"], "s1": list(x["s1"]), "tier": list(x["p1"]), "stored": x["stored"], "in_universe": x["in_universe"]}
                    for x in rows if x["p1"] != x["s1"]]
    r["strata_pool"] = strata_pool(rows, short_holders)
    out.mkdir(parents=True, exist_ok=True)
    # the owner-run PIT sensitivity (never the R6 baseline): every fund whose tier value differs from the stored one, retired funds included (the PIT universe has them)
    overlay = {x["isin"]: {"Credit_Quality": x["p1"][0]} for x in rows if x["p1"][0] != x["stored"]}
    (out / "pit_overlay.json").write_text(json.dumps(overlay, indent=1, sort_keys=True), encoding="utf-8")
    r["pit_overlay_isins"] = len(overlay)
    (out / "impact.json").write_text(json.dumps(r, indent=2, default=str), encoding="utf-8")
    (out / "impact.md").write_text(render_impact(r), encoding="utf-8")
    print(render_impact(r))
    print(f"written: {out}")
    return 0 if r["checks"]["ok"] else 1


def strata_pool(rows, short_holders: set) -> dict:
    """The candidates of each stratum: in-universe RF funds with an edition. Evidence of WHICH funds can be drawn; the draw itself is `seal`."""
    pool = {k: [] for k, _ in STRATA}
    for r in rows:
        e = r["edition"]
        if not (r["in_universe"] and r["nature"] in RF and e):
            continue
        if r["p1"] != r["s1"]:
            pool["changed"].append(r["isin"])
        if e["valid"] and e["M"] > 0.5:
            pool["truncated"].append(r["isin"])
        if e["U"] > 0 or r["isin"] in short_holders:
            pool["short_or_unknown"].append(r["isin"])
    return pool


def _salted(isin: str) -> str:
    return hashlib.sha256(f"{SALT}|{isin}".encode()).hexdigest()


def digest(isins) -> str:
    return hashlib.sha256(json.dumps(sorted(isins)).encode()).hexdigest()


def cmd_seal(out: Path) -> int:
    imp = json.loads((out / "impact.json").read_text(encoding="utf-8"))
    pool, taken, strata = imp["strata_pool"], [], {}
    for name, n in STRATA:
        cand = sorted((i for i in pool[name] if i not in taken), key=_salted)
        strata[name] = cand[:n]
        taken += cand[:n]
    sample = {"sealed_at": datetime.now().isoformat(timespec="seconds"), "rule": f"strata {STRATA}, disjoint in that order, by sha256('{SALT}|'+ISIN)",
              "impact_generated": imp["generated"], "strata": strata, "isins": sorted(taken), "digest": digest(taken)}
    (out / "sample.json").write_text(json.dumps(sample, indent=2), encoding="utf-8")
    print(f"sealed {len(taken)} ISINs: " + ", ".join(f"{k} {len(v)}" for k, v in strata.items()))
    print(f"digest sha256 {sample['digest']}")
    return 0


_PAIR = re.compile(r"^(.*?)\s+(-?\d+(?:\.\d+)?)%$")


def plumber_pairs(pdf_path: Path, page_no: int):
    """(pairs, bbox) of the Credit Quality block read with pdfplumber from page `page_no`: [(label_raw, weight)] in printed order, the block's bbox for the crop. None when not found."""
    import pdfplumber
    with pdfplumber.open(str(pdf_path)) as pdf:
        page = pdf.pages[page_no]
        words = page.extract_words(keep_blank_chars=False, use_text_flow=True)
        heads = [w for w in words if w["text"] == "Credit"]
        head = next((w for w in heads if any(x["text"] == "Quality" and abs(x["top"] - w["top"]) < 3 and 0 < x["x0"] - w["x1"] < 15 for x in words)), None)
        if head is None:
            return None
        col_l, col_r = head["x0"] - 5, head["x0"] + 250
        others = [w for w in words if w["text"] in ("Currency", "Sector", "Asset", "Geographic") and w["top"] > head["top"] + 5 and col_l <= w["x0"] <= col_r]
        bottom = min([w["top"] for w in others] + [head["top"] + 230])
        crop = page.crop((max(0, col_l), max(0, head["top"] - 4), min(page.width, col_r), min(page.height, bottom))).dedupe_chars()
        # word level: the page overlays the pie-chart labels (comma decimals) on the table lines; a token with a comma is chart text, never a table cell
        # (the table prints dot decimals)
        cw = [w for w in crop.extract_words(use_text_flow=False) if "," not in w["text"]]
        lines: list = []
        for w in sorted(cw, key=lambda w: (w["top"], w["x0"])):
            if lines and abs(lines[-1][0] - w["top"]) < 2.5:
                lines[-1][1].append(w)
            else:
                lines.append([w["top"], [w]])
        pairs = []
        for _top, ws in lines:
            ws.sort(key=lambda w: w["x0"])
            m = _PAIR.match(" ".join(w["text"] for w in ws).strip())
            if m and not ws[0]["text"].startswith(("Data", "Credit", "Source")):
                pairs.append((m.group(1).strip(), float(m.group(2))))
        return pairs, (max(0, col_l), max(0, head["top"] - 4), min(page.width, col_r), min(page.height, bottom))


def _subsequence(part, whole) -> bool:
    it = iter(whole)
    return all(any(x == y for y in it) for x in part)


def cmd_fidelity(conn, out: Path, pdf_dir: Path) -> int:
    from harvest import fmdb_fields
    sample = json.loads((out / "sample.json").read_text(encoding="utf-8"))
    if digest(sample["isins"]) != sample["digest"]:
        print("REFUSED: sample.json does not match its sealed digest", file=sys.stderr)
        return 2
    imp = json.loads((out / "impact.json").read_text(encoding="utf-8"))
    changed = sorted({c["isin"] for c in imp["changed"]})
    targets = sorted(set(sample["isins"]) | set(changed))
    res, crops = [], []
    for isin in targets:
        rows = [tuple(x) for x in conn.execute(Q_EDITION_ROWS, (isin, isin)).fetchall()]
        rec = {"isin": isin, "in_sample": isin in sample["isins"], "changed": isin in changed, "stored_rows": len(rows)}
        if not rows:
            rec["storage"] = "NO_EDITION"
            res.append(rec)
            continue
        as_of = rows[0][0]
        stored = [(r[1], r[2], r[3], None if r[4] is None else round(float(r[4]), 4), str(r[5]) if r[5] else None) for r in rows]
        t = conn.execute(Q_TEXT, (isin, as_of)).fetchone()
        if t is None:
            rec["storage"] = "NO_TEXT"
        else:
            sha, fast, layout = t[0], t[1], t[2]
            parsed = [b for b in fmdb_fields.parse_fields(fast, layout)["breakdowns"] if b["section"] == "credit"]
            again = [(b["rank"], b["label_raw"], b["label"], None if b["weight_pct"] is None else round(float(b["weight_pct"]), 4), b["data_as_of"]) for b in parsed]
            rec["storage"] = "IDENTICAL" if again == stored else "DIFFERS"
            if again != stored:
                rec["storage_diff"] = {"stored": stored, "reparsed": again}
            rec["text_sha"] = sha
        if rec["in_sample"]:
            pdf = pdf_dir / f"{isin}.pdf"
            if not pdf.exists():
                rec["pdf"] = "MISSING"
            else:
                pdf_sha = hashlib.sha256(pdf.read_bytes()).hexdigest()
                rec["pdf"] = "SAME_VERSION" if pdf_sha == rec.get("text_sha") else "OTHER_VERSION"
                page_no = next((k for k, p in enumerate(t[1] if t else []) if "STATISTICS" in p), None)
                got = plumber_pairs(pdf, page_no) if page_no is not None else None
                if got is None:
                    rec["independent"] = "NOT_FOUND"
                else:
                    pairs, bbox = got
                    mine = [(r[1], r[3]) for r in stored]
                    theirs = [(a, round(b, 4)) for a, b in pairs]
                    rec["independent"] = "AGREES" if theirs == mine else ("AGREES_SUBSET" if theirs and _subsequence(theirs, mine) else "DIFFERS")
                    # AGREES_SUBSET: every row pdfplumber reads is a stored row, in the printed order; the rows it cannot isolate (a table line that shares
                    # its baseline with a pie-chart label) are left to the eye check of the crop
                    if rec["independent"] == "DIFFERS":
                        rec["independent_diff"] = {"stored": mine, "pdfplumber": pairs}
                    crops.append((isin, pdf, page_no, bbox, stored))
        res.append(rec)
    sheets = render_crops(crops, out / "crops")
    summ = {"sample": len(sample["isins"]), "changed": len(changed), "targets": len(targets),
            "storage": dict(Counter(r.get("storage") for r in res)), "pdf": dict(Counter(r.get("pdf") for r in res if r["in_sample"])),
            "independent": dict(Counter(r.get("independent") for r in res if r["in_sample"])), "sheets": sheets}
    doc = {"generated": datetime.now().isoformat(timespec="seconds"), "sample_digest": sample["digest"], "summary": summ, "funds": res}
    (out / "fidelity.json").write_text(json.dumps(doc, indent=2, default=str), encoding="utf-8")
    L = [f"# Credit_Quality factsheet tier, S5 fidelity (FND-0402), {doc['generated']}", "", f"Sealed sample digest {sample['digest']}.", "",
         f"- storage re-parse (sample + changed, {summ['targets']} funds): {summ['storage']}",
         f"- PDF on disk vs stored text (sample): {summ['pdf']}", f"- independent pdfplumber read (sample): {summ['independent']}",
         f"- crop sheets for the eye check: {len(sheets)} in crops/", ""]
    L += [f"- {r['isin']}: storage {r.get('storage')}, pdf {r.get('pdf', '-')}, independent {r.get('independent', '-')}"
          for r in res if r.get("storage") != "IDENTICAL" or r.get("independent") not in (None, "AGREES")]
    (out / "fidelity.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L))
    bad = any(r.get("storage") == "DIFFERS" for r in res)
    return 1 if bad else 0


def render_crops(crops, cdir: Path) -> list:
    """Five crops per sheet, each captioned with the ISIN and the stored rows, for the eye check. Returns the sheet paths."""
    import fitz
    from PIL import Image, ImageDraw
    cdir.mkdir(parents=True, exist_ok=True)
    imgs = []
    for isin, pdf, page_no, bbox, stored in crops:
        with fitz.open(str(pdf)) as doc:
            pix = doc[page_no].get_pixmap(dpi=150, clip=fitz.Rect(*bbox))
            im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
        cap = f"{isin}  stored: " + "; ".join(f"{r[1]}={r[3]}" for r in stored)
        w = max(im.width, 900)
        canvas = Image.new("RGB", (w, im.height + 40), "white")
        ImageDraw.Draw(canvas).text((4, 4), cap[:160], fill="black")
        canvas.paste(im, (0, 36))
        imgs.append(canvas)
    sheets = []
    for k in range(0, len(imgs), 5):
        part = imgs[k:k + 5]
        sheet = Image.new("RGB", (max(i.width for i in part), sum(i.height for i in part) + 10 * len(part)), "white")
        y = 0
        for i in part:
            sheet.paste(i, (0, y))
            y += i.height + 10
        p = cdir / f"sheet_{k // 5 + 1:02d}.png"
        sheet.save(p)
        sheets.append(str(p))
    return sheets


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("mode", choices=("impact", "seal", "fidelity"))
    ap.add_argument("--out-dir", default=str(DEFAULT_OUT))
    ap.add_argument("--today", help="YYYY-MM-DD (default: today)")
    ap.add_argument("--pdf-dir", default="C:/data/fondos/ficha_db")
    args = ap.parse_args(argv)
    out = Path(args.out_dir)
    if args.mode == "seal":
        return cmd_seal(out)
    today = date.fromisoformat(args.today) if args.today else date.today()
    from shared.db import get_connection
    conn = get_connection()
    try:
        if args.mode == "impact":
            short = conn.execute("SELECT DISTINCT isin FROM silver.fund_factsheet_breakdown WHERE section = 'credit' AND label = ANY(%s)", (sorted(SHORT_TERM),)).fetchall()
            return cmd_impact(conn, out, today, {x[0] for x in short})
        return cmd_fidelity(conn, out, Path(args.pdf_dir))
    finally:
        conn.rollback()
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
