#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
class_access_switch_diff.py -- read-only OFF/ON validation of FND-0475 S4 (P3_CLASS_ACCESS_ENABLED) on a deterministic 40-ISIN sample.

    python scripts/audit/p3/class_access_switch_diff.py [--regime Shock_Energetico] [--pit-start 2022-01-31] [--no-pit] [--out report.txt]

Owner HARD RULE: never the full population. The sample is up to SAMPLE_EXCLUDED active classes the predicate excludes (shared/class_access.access_reasons,
md5 order, with a monthly NAV and metrics), then controls in md5 order, 40 in all. Nothing is written; the switch is flipped in THIS process only and put back.
The eligible-pool and PRODUCTION impact over the whole universe is printed from the predicate alone (no scoring), as information.

  LIVE  fund_scorer.load_fund_metrics_for_scoring (the real loader) + score_funds_from_df, OFF vs ON.
  PIT   Backtester.run_pit(isins=sample, use_cache=False), OFF vs ON, from --pit-start: the same rule through the scorer's check_hard_filters.

Checks (each prints PASS/FAIL; exit 1 when any fails):
  L1/P1  the (fund, block) pairs that become ineligible belong ONLY to classes the predicate excludes, and at least one does when such a class is scored;
  L2/P2  every exclusion carries that class's shared reason text (class_access: ...);
  L3/P3  every other fund keeps the same eligibility and the same score_final;
  L4     the loader with the switch OFF returns no class_access_reason column (the frame is what it was before).
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

SAMPLE_SIZE = 40
SAMPLE_EXCLUDED = 10

# Literal SQL (the EXPLAIN sweep needs to see it): active classes with a monthly NAV and metrics, the pool the sample is drawn from.
Q_POOL = """
    SELECT fm.isin
      FROM fund_master fm
     WHERE fm.in_current_universe = 1
       AND EXISTS (SELECT 1 FROM fund_nav_monthly n WHERE n.isin = fm.isin)
       AND EXISTS (SELECT 1 FROM fund_metrics m WHERE m.isin = fm.isin AND m.metric = 'sharpe')
"""
Q_PRODUCTION = """
    SELECT w.isin FROM portfolio_weights w JOIN portfolio_scenarios s ON s.scenario_id = w.scenario_id WHERE s.status = 'PRODUCTION'
"""


def _md5(isin: str) -> str:
    return hashlib.md5(isin.encode()).hexdigest()


def pick_sample(pool, excluded) -> tuple:
    """(excluded_in_sample, sample): up to SAMPLE_EXCLUDED excluded classes of the pool, then controls, both in md5 order, SAMPLE_SIZE in all. Pure."""
    ordered = sorted(set(pool), key=_md5)
    exc = [i for i in ordered if i in excluded][:SAMPLE_EXCLUDED]
    controls = [i for i in ordered if i not in excluded][: SAMPLE_SIZE - len(exc)]
    return exc, exc + controls


def _load_module(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _checks(tag: str, facts: dict, reasons: dict, scored: bool) -> list:
    newly = facts["newly_ineligible"]
    wrong_text = newly[[reasons.get(i) != r for i, r in zip(newly["isin"], newly["exclusion_reason_on"])]] if len(newly) else newly
    return [(f"{tag}1 only excluded classes become ineligible" + (" (and at least one does)" if scored else ""),
             facts["foreign"].empty and (not scored or len(newly) > 0)),
            (f"{tag}2 every exclusion carries the shared reason", wrong_text.empty),
            (f"{tag}3 no other fund changes eligibility or score_final", facts["moved"].empty)]


def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--regime", default=None, help="default: the regime of the latest persisted scoring")
    ap.add_argument("--pit-start", default="2022-01-31")
    ap.add_argument("--pit-end", default=None)
    ap.add_argument("--no-pit", action="store_true", help="skip the PIT half (live only)")
    ap.add_argument("--out", default=None, help="also write this report to a text file")
    args = ap.parse_args(argv)

    from shared import class_access as ca
    from shared import config as cfg
    from shared.db import get_connection
    from proyecto3.src import fund_scorer as fs

    wd = _load_module(ROOT / "scripts" / "audit" / "p3" / "wrong_doc_switch_diff.py", "wrong_doc_switch_diff")   # its pure compare_scores only (P#11)
    lines: list = []

    def say(s: str = "") -> None:
        print(s)
        lines.append(s)

    checks: list = []
    conn = get_connection()
    saved = cfg.P3_CLASS_ACCESS_ENABLED
    try:
        if not ca.inputs_present(conn):
            say("error: the FND-0475 migrations are not applied (silver.fund_distributor_terms / the fund_master KID columns)")
            return 2
        cap, restr = cfg.CLASS_ACCESS_MIN_CAP, cfg.CLASS_ACCESS_RESTRICTION_FILTER_ENABLED
        eff = ca.access_verdicts(conn, date.today(), cap, restr)
        reasons = {i: r for i, v in eff.items() if (r := ca.exclusion_reason(v))}
        pool = [r[0] for r in conn.execute(Q_POOL).fetchall()]
        prod = sorted(r[0] for r in conn.execute(Q_PRODUCTION).fetchall())
        say(f"predicate (cap {cap:,.0f}, restriction filter {'ON' if restr else 'OFF'}): pool with metrics {len(pool)}, of which excluded "
            f"{sum(1 for i in pool if i in reasons)}; PRODUCTION excluded {sum(1 for i in prod if i in reasons)} of {len(prod)}")
        for i in prod:
            if i in reasons:
                say(f"  PRODUCTION {i}: {reasons[i]}")
        exc_list, sample = pick_sample(pool, reasons)
        exc = set(exc_list)
        say(f"sample: {len(sample)} ISINs = {len(exc_list)} excluded + {len(sample) - len(exc_list)} controls (md5 order)")

        regime = args.regime
        if regime is None:
            row = conn.execute("SELECT regime FROM fund_scores WHERE regime IS NOT NULL ORDER BY calculated_at DESC LIMIT 1").fetchone()
            if row is None:
                say("error: no persisted scoring to take the regime from; pass --regime")
                return 2
            regime = row[0]

        # ---------------- LIVE ----------------
        say(f"\n[LIVE] regime={regime}")
        cfg.P3_CLASS_ACCESS_ENABLED = False
        df_off = fs.load_fund_metrics_for_scoring(conn, regime=regime)
        cfg.P3_CLASS_ACCESS_ENABLED = True
        df_on = fs.load_fund_metrics_for_scoring(conn, regime=regime)
        checks.append(("L4 OFF loader has no class_access_reason column", "class_access_reason" not in df_off.columns))
        s_off, s_on = df_off.loc[df_off.index.intersection(sample)], df_on.loc[df_on.index.intersection(sample)]
        scored = bool(exc & set(s_on.index))
        cfg.P3_CLASS_ACCESS_ENABLED = False
        res_off = fs.score_funds_from_df(s_off, regime, verbose=False)
        cfg.P3_CLASS_ACCESS_ENABLED = True
        res_on = fs.score_funds_from_df(s_on, regime, verbose=False)
        facts = wd.compare_scores(res_off, res_on, exc, None, ["isin", "subportfolio"])
        for _, r in facts["newly_ineligible"].iterrows():
            say(f"  excluded  {r['subportfolio']:12s} {r['isin']}  -> {r['exclusion_reason_on']}")
        say(f"  family-representative changes (information): {len(facts['family_only'])}")
        checks += _checks("L", facts, reasons, scored)

        # ---------------- PIT ----------------
        if not args.no_pit:
            from proyecto3.src.backtesting import Backtester
            say(f"\n[PIT] run_pit(isins=sample, use_cache=False) from {args.pit_start}")
            runs = {}
            for flag in (False, True):
                cfg.P3_CLASS_ACCESS_ENABLED = flag
                bt = Backtester(conn)
                bt.run_pit(start_date=args.pit_start, end_date=args.pit_end, isins=sample, use_cache=False)
                runs[flag] = bt.last_pit_run.scores.copy()
            p_off, p_on = runs[False], runs[True]
            pf = wd.compare_scores(p_off, p_on, exc, None, ["as_of", "isin", "subportfolio"])
            say(f"  (date, fund, block) rows that become ineligible: {len(pf['newly_ineligible'])} across {pf['newly_ineligible']['isin'].nunique()} funds"
                f"; family-representative changes (information): {len(pf['family_only'])}")
            checks += _checks("P", pf, reasons, bool(exc & set(p_on["isin"])) if len(p_on) else False)
        conn.rollback()
    finally:
        cfg.P3_CLASS_ACCESS_ENABLED = saved
        conn.close()

    say("\nRESULTS")
    for label, ok in checks:
        say(f"  {'PASS' if ok else 'FAIL'}  {label}")
    allok = all(ok for _, ok in checks)
    say(f"\nOVERALL: {'PASS' if allok else 'FAIL'} ({sum(ok for _, ok in checks)}/{len(checks)})")
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"written: {args.out}")
    return 0 if allok else 1


if __name__ == "__main__":
    sys.exit(main())
