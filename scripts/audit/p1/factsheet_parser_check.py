#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Accuracy of the DB factsheet breakdown parser against the PDF itself (FND-0442 Phase 0). READ-ONLY on the database; writes only the sealed
sample list under doc/audit/factsheet_parser_check/. Works for any breakdown section (geography, asset, sector, credit, currency).

  --stage sample --section geography [--n 30]   draw the sealed sample BEFORE any PDF is opened; refuses to overwrite an existing draw.
  --stage read   --section geography            per sealed ISIN: the PDF path and whether the file on disk is the stored version (SHA-256). Blind: the
                                                parsed rows are printed only with --show-parsed, after the PDF rows are recorded.
  --stage score  --section geography --labels F  compare the rows read from the PDFs (CSV: isin, rank, label_raw, weight_pct) with the parsed rows.

Population: in-universe funds with a stored edition of the section (latest as_of). Strata: rows printed (10 = the capped list, fewer) x total weight
(<75, 75-100, >100). Sampling, ordering and the bounds are the ones of geo_ground_truth (P#11)."""
from __future__ import annotations

import argparse
import csv
import hashlib
import math
import sys
from pathlib import Path

from geo_ground_truth import stratified_sample        # same folder (scripts/audit/p1): run by path, its folder is on sys.path

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "doc" / "audit" / "factsheet_parser_check"
PDF_DIR = Path(r"C:\data\fondos\ficha_db")
GATE = 0.98                                            # PREREG_FND-0442.md: row-level agreement, else the factsheet branch is frozen
WEIGHT_TOL = 0.01                                      # percentage points: the PDF prints two decimals at most
MIN_COMPARABLE = 27                                    # PREREG_FND-0442.md section 3: of the 30 sealed editions


def total_bucket(total) -> str:
    if total is None:
        return "none"
    return "<75" if total < 75 else ("75-100" if total <= 100.0001 else ">100")


def wilson_lower(k: int, n: int, z: float = 1.6449) -> float:
    """One-sided 95 % Wilson lower bound of k successes in n."""
    if n == 0:
        return 0.0
    p = k / n
    den = 1 + z * z / n
    return (p + z * z / (2 * n) - z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))) / den


def compare(parsed: dict, read: dict) -> dict:
    """`parsed` / `read`: {isin: {rank: (label_raw, weight)}}. A row agrees when the label text and the weight (within WEIGHT_TOL) are equal;
    a row printed in the PDF but not parsed, or parsed but not printed, is a disagreement. Pure."""
    rows = agree = editions = editions_ok = 0
    bad = []
    for isin in sorted(read):
        p, r = parsed.get(isin, {}), read[isin]
        ok_edition = True
        for rank in sorted(set(p) | set(r)):
            rows += 1
            a, b = p.get(rank), r.get(rank)
            same = (a is not None and b is not None and a[0].strip().lower() == b[0].strip().lower()
                    and a[1] is not None and b[1] is not None and abs(a[1] - b[1]) <= WEIGHT_TOL)
            agree += same
            if not same:
                ok_edition = False
                bad.append((isin, rank, a, b))
        editions += 1
        editions_ok += ok_edition
    return {"rows": rows, "agree": agree, "editions": editions, "editions_ok": editions_ok, "bad": bad}


def _conn():
    sys.path.insert(0, str(ROOT))
    import shared.config  # noqa: F401  loads .env
    from shared.db import get_connection
    return get_connection()


def _editions(section: str) -> dict:
    """{isin: {"as_of", "rows": {rank: (label_raw, weight)}}} for the latest edition of `section`, in-universe funds only."""
    conn = _conn()
    try:
        rows = conn.execute("""
            SELECT b.isin, b.as_of, b.rank, b.label_raw, b.weight_pct
            FROM silver.fund_factsheet_breakdown b
            JOIN (SELECT isin, max(as_of) AS as_of FROM silver.fund_factsheet_breakdown WHERE section = %s GROUP BY isin) l
              ON l.isin = b.isin AND l.as_of = b.as_of
            JOIN fund_master fm ON fm.isin = b.isin AND fm.in_current_universe = 1
            WHERE b.section = %s ORDER BY b.isin, b.rank""", (section, section)).fetchall()
    finally:
        conn.close()
    out: dict = {}
    for isin, as_of, rank, raw, w in rows:
        e = out.setdefault(isin, {"as_of": as_of, "rows": {}})
        e["rows"][int(rank)] = (raw, None if w is None else float(w))
    return out


def stage_sample(section: str, n: int) -> int:
    path = OUT / f"{section}_sample.csv"
    if path.exists():
        print(f"[REFUSED] {path} exists: a sealed sample is drawn once")
        return 2
    eds = _editions(section)
    items = []
    for isin, e in eds.items():
        total = sum(w for _, w in e["rows"].values() if w is not None)
        k = len(e["rows"])
        items.append({"isin": isin, "stratum": f"{'top10' if k >= 10 else 'short'}|{total_bucket(total)}", "rows": k, "total": round(total, 2)})
    sample = stratified_sample(items, n)
    OUT.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["isin", "stratum"])
        w.writerows([x["isin"], x["stratum"]] for x in sample)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    with open(OUT / "SAMPLES.md", "a", encoding="utf-8", newline="\n") as fh:
        fh.write(f"- `{path.name}`: {len(sample)} of {len(items)} in-universe editions of section `{section}`, sha256 `{digest}`\n")
    print(f"[SAMPLE] {section}: {len(sample)} of {len(items)}, sha256 {digest[:16]}")
    return 0


def _sealed(section: str) -> list:
    with open(OUT / f"{section}_sample.csv", encoding="utf-8") as fh:
        return [r["isin"] for r in csv.DictReader(fh)]


def _stored_sha(isins) -> dict:
    conn = _conn()
    try:
        rows = conn.execute("SELECT DISTINCT ON (isin) isin, pdf_sha256 FROM bronze.fund_factsheet_text WHERE isin = ANY(%s) ORDER BY isin, as_of DESC",
                            (list(isins),)).fetchall()
    finally:
        conn.close()
    return {i: s for i, s in rows}


def stage_read(section: str, show_parsed: bool = False) -> int:
    """Blind by default: the parsed rows are NOT printed, so reading the PDF is not anchored on the parser's answer (PREREG_FND-0442 section 3)."""
    isins = _sealed(section)
    eds, shas = _editions(section), _stored_sha(isins)
    for i, isin in enumerate(isins, 1):
        pdf = PDF_DIR / f"{isin}.pdf"
        same = _pdf_is_stored(isin, shas)
        e = eds.get(isin, {"as_of": None, "rows": {}})
        print(f"{i} {isin} as_of={e['as_of']} pdf={'SAME' if same else 'DIFFERENT/MISSING'} {pdf}")
        if show_parsed:
            for rank, (raw, wgt) in sorted(e["rows"].items()):
                print(f"    {rank:>2} {raw} | {wgt}")
    return 0


def _pdf_is_stored(isin: str, shas: dict) -> bool:
    pdf = PDF_DIR / f"{isin}.pdf"
    return pdf.exists() and hashlib.sha256(pdf.read_bytes()).hexdigest() == shas.get(isin)


def stage_score(section: str, labels: Path) -> int:
    """PREREG_FND-0442 section 3: a PDF whose SHA-256 differs from the stored version is reported and not compared; at least MIN_COMPARABLE
    sealed editions must be comparable, and every comparable one must have been read."""
    sealed = _sealed(section)
    shas = _stored_sha(sealed)
    differ = sorted(i for i in sealed if not _pdf_is_stored(i, shas))
    isins = set(sealed) - set(differ)
    read: dict = {}
    with open(labels, encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            if r["isin"] in isins:
                read.setdefault(r["isin"], {})[int(r["rank"])] = (r["label_raw"], float(r["weight_pct"]))
    missing = sorted(isins - set(read))
    eds = _editions(section)
    res = compare({i: eds.get(i, {"rows": {}})["rows"] for i in read}, read)
    share = res["agree"] / res["rows"] if res["rows"] else 0.0
    print(f"[{section}] PDF differs from the stored version (not compared): {', '.join(differ) or 'none'}")
    print(f"[{section}] editions read {res['editions']} of {len(isins)} comparable (not read: {', '.join(missing) or 'none'})")
    print(f"rows agree {res['agree']} of {res['rows']} = {share:.1%} (one-sided 95 % Wilson lower {wilson_lower(res['agree'], res['rows']):.1%}); "
          f"editions fully right {res['editions_ok']} of {res['editions']}")
    for isin, rank, a, b in res["bad"]:
        print(f"  DIFF {isin} rank {rank}: parsed {a} | pdf {b}")
    verdict = "PASS" if share >= GATE and not missing and len(isins) >= MIN_COMPARABLE else "FAIL"
    print(f"GATE (row agreement >= {GATE:.0%}, at least {MIN_COMPARABLE} comparable, every comparable edition read): {verdict}")
    return 0 if verdict == "PASS" else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--stage", choices=["sample", "read", "score"], required=True)
    ap.add_argument("--section", choices=["geography", "asset", "sector", "credit", "currency"], required=True)
    ap.add_argument("--n", type=int, default=30)
    ap.add_argument("--labels", type=Path)
    ap.add_argument("--show-parsed", action="store_true", help="--stage read: also print the parsed rows (only after the PDF rows are recorded)")
    a = ap.parse_args(argv)
    if a.stage == "sample":
        return stage_sample(a.section, a.n)
    if a.stage == "read":
        return stage_read(a.section, a.show_parsed)
    if a.labels is None:
        ap.error("--stage score needs --labels")
    return stage_score(a.section, a.labels)


if __name__ == "__main__":
    sys.exit(main())
