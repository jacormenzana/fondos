#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
exit_terms_switch_diff.py -- read-only OFF/ON shadow validation of the exit-terms rule (FND-0495, P3_EXIT_TERMS_ENABLED) on the current universe and portfolio.

    python scripts/audit/p3/exit_terms_switch_diff.py [--out DIR]

It scores the live universe and builds the portfolio in memory (dry run) with the rule OFF and ON, each with class access OFF (today) and ON (the January plan), and
writes the differences as CSV. The terms are read from the STORED KID TEXTS with the production reader (kid_exit_terms), so it runs before the migration and
also checks the stored columns once they exist. The connection is read-only; the switches are flipped in THIS process only and put back.

Checks (PASS/FAIL; exit 1 when any fails):
  C1  OFF adds no exit_terms column: the frame is what it was;
  C2  every fund that becomes ineligible is one the rule names, with that reason text, and every eligible fund the rule names does;
  C3  no other fund changes eligibility (score_final may move: the percentiles are relative);
  C4  no fund the rule names is in the portfolio built with the rule ON;
  C5  the stored columns, when present and filled, equal the reader's output.
"""
from __future__ import annotations

import argparse
import contextlib
import csv
import io
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

Q_TEXTS = """
    SELECT fm.isin, km.raw_kiid_text, km.kiid_published_date
      FROM fund_master fm JOIN fund_kiid_metadata km ON km.isin = fm.isin AND km.kiid_class = 1
     WHERE fm.in_current_universe = 1 AND COALESCE(km.kiid_status, '') <> 'WRONG_DOC'
"""
Q_NAMES = "SELECT isin, fund_name, management_company FROM fund_master"
Q_HELD = """
    SELECT s.scenario_id, s.status, w.isin, w.weight FROM portfolio_weights w JOIN portfolio_scenarios s ON s.scenario_id = w.scenario_id
     WHERE s.status = 'PRODUCTION' OR s.scenario_id = (SELECT scenario_id FROM portfolio_scenarios WHERE status = 'DRAFT' ORDER BY created_at DESC LIMIT 1)
"""


def eligibility_diff(off, on, reasons: dict) -> dict:
    """off / on = scorer frames with isin, subportfolio, eligible, exclusion_reason. Returns newly_out, foreign (newly out but not named by the rule),
    back_in, missed (named by the rule and still eligible), wrong_text. Pure."""
    a = {(r.isin, r.subportfolio): bool(r.eligible) for r in off.itertuples()}
    b = {(r.isin, r.subportfolio): (bool(r.eligible), r.exclusion_reason) for r in on.itertuples()}
    out = sorted(k for k, e in a.items() if e and not b.get(k, (False, None))[0])
    return {"newly_out": out,
            "foreign": [k for k in out if k[0] not in reasons],
            "back_in": sorted(k for k, (e, _) in b.items() if e and not a.get(k, False)),
            "missed": sorted(k for k, (e, _) in b.items() if e and k[0] in reasons),
            "wrong_text": [k for k in out if k in b and k[0] in reasons and b[k][1] != reasons[k[0]]]}


def _write(path: Path, header: list, rows: list) -> None:
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(header)
        w.writerows(rows)


def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", default=None, help="folder for the CSV files (default: none written)")
    args = ap.parse_args(argv)

    from proyecto1.core.kid_exit_terms import kid_exit_terms
    from proyecto3.src import fund_scorer as fs
    from proyecto3.src.fee_penalty_shadow import candidates_from_scores
    from proyecto3.src.portfolio_builder import PortfolioBuilder
    from proyecto3.src.regime_classifier import RegimeClassifier
    from shared import config as cfg
    from shared import exit_terms as et
    from shared.db import get_connection

    checks: list = []
    conn = get_connection()
    conn.rollback()
    conn.read_only = True
    saved = (cfg.P3_EXIT_TERMS_ENABLED, cfg.P3_CLASS_ACCESS_ENABLED, et.load_exit_terms)
    try:
        terms = {i: {**kid_exit_terms(t), et.KID_DATE: d} for i, t, d in conn.execute(Q_TEXTS).fetchall()}
        names = {r[0]: (r[1], r[2]) for r in conn.execute(Q_NAMES).fetchall()}
        mgr = {i: n[1] for i, n in names.items()}
        reasons, warnings = et.reasons_and_warnings(terms, cfg.P3_EXIT_WINDOW_MAX_BD, et.oldest_kid_date(date.today(), cfg.P3_EXIT_KID_MAX_AGE_YEARS))
        print(f"KID texts read: {len(terms)}; the rule excludes {len(reasons)}; kept with a warning {len(warnings)}")
        for i in sorted(reasons):
            print(f"  {i} {names[i][0]:32s} {reasons[i]}")
        stored = None
        if et.columns_present(conn):
            try:
                stored = {i: t for i, t in et.load_exit_terms(conn).items() if i in terms}
            except RuntimeError:
                pass
        if stored is None:
            print("C5 not applicable: the columns are absent or empty (the migration and the sync have not run)")
        else:
            checks.append(("C5 stored columns = the reader's output", all(stored[i] == terms[i] for i in terms if terms[i]["kid_exit_basis"])))
        et.load_exit_terms = lambda _conn: terms                        # this process only: the terms the sync would store

        builder, port_rows, elig_rows, pf = PortfolioBuilder(conn), [], [], {}
        with contextlib.redirect_stdout(io.StringIO()):
            regime = RegimeClassifier(conn).classify_current()
        for access in (False, True):
            cfg.P3_CLASS_ACCESS_ENABLED = access
            scores = {}
            for rule in (False, True):
                cfg.P3_EXIT_TERMS_ENABLED = rule
                with contextlib.redirect_stdout(io.StringIO()):
                    df = fs.load_fund_metrics_for_scoring(conn, regime=regime.regime)
                    scores[rule] = fs.score_funds_from_df(df, regime.regime, verbose=False)
                    pf[access, rule] = builder.build(regime, scenario_id="READONLY_SHADOW", dry_run=True, candidates=candidates_from_scores(scores[rule], mgr))
                if not rule:
                    checks.append((f"C1 OFF adds no column (class access {'ON' if access else 'OFF'})", not {"exit_terms_reason", "exit_terms_warning"} & set(df.columns)))
            tag = f"class access {'ON' if access else 'OFF'}"
            d = eligibility_diff(scores[False], scores[True], reasons)
            n = {r: (int(scores[r]["eligible"].sum()), scores[r].loc[scores[r]["eligible"].astype(bool), "isin"].nunique()) for r in (False, True)}
            print(f"\n[{tag}] regime {regime.regime}: eligible rows / funds OFF {n[False]} -> ON {n[True]}")
            for isin, sub in d["newly_out"]:
                print(f"  out  {sub:12s} {isin} {names[isin][0]}")
                elig_rows.append((tag, sub, isin, names[isin][0], "out", reasons.get(isin, "family representative changed")))
            for isin, sub in d["back_in"]:
                print(f"  in   {sub:12s} {isin} {names[isin][0]}")
                elig_rows.append((tag, sub, isin, names[isin][0], "in", "becomes its family's representative"))
            checks += [(f"C2 every fund out is named by the rule, with its text, and none is missed ({tag})", not (d["foreign"] or d["missed"] or d["wrong_text"])),
                       (f"C3 no other fund changes eligibility ({tag})", not d["back_in"])]
            held = {r: {(f["isin"], f["subportfolio"]): float(f["weight"]) for f in pf[access, r].all_funds} for r in (False, True)}
            checks.append((f"C4 no excluded fund in the portfolio with the rule ON ({tag})", not {i for i, _ in held[True]} & set(reasons)))
            for k in sorted(set(held[False]) | set(held[True]), key=lambda k: (k[1], k[0])):
                a, b = held[False].get(k), held[True].get(k)
                state = "out" if b is None else "in" if a is None else "same" if abs(a - b) < 5e-5 else "weight"
                note = reasons.get(k[0]) or warnings.get(k[0]) or ""
                port_rows.append((tag, k[1], k[0], names[k[0]][0], a, b, state, note))
                if state != "same" or note:
                    print(f"  portfolio {state:6s} {k[1]:12s} {k[0]} {names[k[0]][0]:32s} {a} -> {b} {note}")
        stored_rows = []
        for sid, status, isin, w in conn.execute(Q_HELD).fetchall():
            note = reasons.get(isin) or warnings.get(isin)
            if note:
                stored_rows.append((sid, status, isin, names[isin][0], w, note))
        print("\nstored scenarios (PRODUCTION and the newest DRAFT), funds with an exclusion or a warning:")
        for r in sorted(stored_rows):
            print("  " + " | ".join(str(x) for x in r))
        if args.out:
            out = Path(args.out)
            out.mkdir(parents=True, exist_ok=True)
            _write(out / "eligibility_diff.csv", ["class_access", "subportfolio", "isin", "fund_name", "change", "why"], elig_rows)
            _write(out / "portfolio_diff.csv", ["class_access", "subportfolio", "isin", "fund_name", "weight_rule_off", "weight_rule_on", "change", "exit_terms_note"], port_rows)
            _write(out / "stored_scenarios.csv", ["scenario_id", "status", "isin", "fund_name", "weight", "exit_terms_note"], sorted(stored_rows))
            _write(out / "exit_terms.csv", ["isin", "fund_name", "kid_exit_basis", "kid_dealing_interval_bd", "kid_redemption_notice_bd", "kid_date", "result", "text"],
                   [(i, names[i][0], *t.values(), "excluded" if i in reasons else "warning" if i in warnings else "ok", reasons.get(i) or warnings.get(i) or "")
                    for i, t in sorted(terms.items())])
            print(f"written: {out}")
    finally:
        cfg.P3_EXIT_TERMS_ENABLED, cfg.P3_CLASS_ACCESS_ENABLED, et.load_exit_terms = saved
        conn.rollback()
        conn.close()
    print("\nRESULTS")
    for label, ok in checks:
        print(f"  {'PASS' if ok else 'FAIL'}  {label}")
    return 0 if all(ok for _, ok in checks) else 1


if __name__ == "__main__":
    sys.exit(main())
