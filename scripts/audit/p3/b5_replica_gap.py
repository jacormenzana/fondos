"""Plan B5 session 2, control 3 (FND-0471): where the session-1 builder replica and the real builder part ways, on the newest DRAFT's own inputs. Read-only.

Stages, per sub-portfolio (Defensiva, Equilibrada, Dinamica):
  A  eligible candidate set: the stored candidates of the scoring run the DRAFT was built from (`score_candidates.load_current_candidates`, what the
     live build reads) vs the candidates the replica derives from an in-memory scoring (`score_funds_from_df`);
  B  score per ISIN: stored `fund_scores.score_total` vs the in-memory `score_final` (max |d|);
  C  tie order: exact score ties among the candidates and whether one straddles a selection boundary (the engine sorts by score only);
  D  constraints: the real `PortfolioBuilder.build(dry_run=True)` on the stored candidates (must give the DRAFT 30/30) vs the replica
     (`nature_move_impact.build_selection`) with each of its rules switched to the live one in turn: hysteresis towards the PRODUCTION
     incumbents (the live build has it OFF: PORTFOLIO_HYSTERESIS_ENABLED), the regime weights (PRODUCTION scenario vs today's regime), the
     duplicate-fund twin rule (FND-0444 fallback), the in-universe filter.
The session runs read-only (the server refuses any write). Usage: python scripts/audit/p3/b5_replica_gap.py [--out-dir out/audit/b5]
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import sys
from pathlib import Path

import pandas as pd

_ROOT = Path(__file__).resolve().parents[3]
for _p in (str(_ROOT), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import nature_move_impact as nmi                                                          # noqa: E402  (the session-1 replica)
from proyecto3.src import fund_scorer, ranking_levers as RL                              # noqa: E402
from proyecto3.src import portfolio_builder as pb                                        # noqa: E402
from proyecto3.src.portfolio_engine import PortfolioConstraints, select_within_exposure  # noqa: E402
from proyecto3.src.regime_classifier import RegimeClassifier                             # noqa: E402
from proyecto3.src.score_candidates import exposure_constrained, flag_fx_exposed, load_current_candidates   # noqa: E402
from shared import config as cfg                                                         # noqa: E402
from shared.db import get_connection                                                     # noqa: E402

SUBS = ("Defensiva", "Equilibrada", "Dinamica")


def newest_draft(conn) -> tuple:
    sid = conn.execute("SELECT scenario_id FROM gold.portfolio_scenarios WHERE status = 'DRAFT' ORDER BY created_at DESC, scenario_id DESC LIMIT 1").fetchone()[0]
    sel = {s: set() for s in SUBS}
    for b, i in conn.execute("SELECT block, isin FROM gold.portfolio_weights WHERE scenario_id = %s", (sid,)).fetchall():
        sel.setdefault(b, set()).add(i)
    return sid, sel


def replica(conn, scores, regime_weights, incumbents, master, twins=None, in_universe=None, mgr_twice=False) -> dict:
    """nature_move_impact.build_selection with two optional live rules added (twins, in-universe filter); everything else as the replica does it."""
    constraints = exposure_constrained(PortfolioConstraints(max_funds_per_sub=nmi.MAX_FUNDS_PER_SUB, max_weight_per_fund=nmi.MAX_WEIGHT_PER_FUND,
                                                           min_weight_per_fund=nmi.MIN_WEIGHT_PER_FUND, max_same_nature=nmi.MAX_SAME_NATURE,
                                                           max_funds_per_mgr=nmi.MAX_FUNDS_PER_MGR, hysteresis_band=nmi.HYSTERESIS_BAND,
                                                           weight_method=nmi.WEIGHT_METHOD))
    used, fams, mgr, out = set(), set(), {}, {}
    for sub, w in regime_weights.items():
        if w == 0:
            continue
        cand = nmi.candidates_from_scores(scores, sub, master)
        if in_universe is not None:
            cand = cand[cand["isin"].isin(in_universe)].reset_index(drop=True)
        cand = flag_fx_exposed(conn, cand)
        sel = select_within_exposure(cand, constraints, exclude_isins=used, exclude_families=fams, mgr_global=mgr,
                                     incumbent_isins=frozenset(incumbents.get(sub, ())), twins=twins)
        out[sub] = set(sel["isin"]) if not sel.empty else set()
        if mgr_twice and not sel.empty:          # PortfolioBuilder.build() adds each chosen fund to the manager count AGAIN after the engine did
            for m in sel["management_company"]:
                mgr[m or "Desconocida"] = mgr.get(m or "Desconocida", 0) + 1
    return out


def fidelity(sel: dict, draft: dict) -> dict:
    return {s: f"{len(sel.get(s, set()) & draft.get(s, set()))}/{len(draft.get(s, set()))}" for s in SUBS}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out-dir", default=str(_ROOT / "out" / "audit" / "b5"))
    args = ap.parse_args(argv)
    conn = get_connection()
    conn.execute("SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY")
    conn.commit()
    try:
        draft_id, draft = newest_draft(conn)
        reg = RegimeClassifier(conn).classify_current()
        prod = conn.execute("SELECT scenario_id, macro_regime FROM gold.portfolio_scenarios WHERE status = 'PRODUCTION'").fetchone()
        wrows = conn.execute("SELECT block, sum(weight), array_agg(isin) FROM gold.portfolio_weights WHERE scenario_id = %s GROUP BY block", (prod[0],)).fetchall()
        prod_w = {r[0]: round(float(r[1]), 4) for r in wrows}
        prod_w = {s: prod_w[s] for s in SUBS if s in prod_w}
        incumbents = {r[0]: list(r[2]) for r in wrows}
        master = pd.DataFrame(conn.execute("SELECT isin, management_company FROM fund_master").fetchall(), columns=["isin", "management_company"]).set_index("isin")
        in_univ = {r[0] for r in conn.execute("SELECT isin FROM fund_master WHERE in_current_universe = 1").fetchall()}

        with contextlib.redirect_stdout(io.StringIO()):
            df = fund_scorer.load_fund_metrics_for_scoring(conn, regime=reg.regime)
            levers = RL.LeverConfig.from_config()
            k = fund_scorer.live_recovery_k(conn, df, levers) if levers.l3_k is not None else None
            scores = fund_scorer.score_funds_from_df(df, reg.regime, levers=levers, recovery_k=k)
            stored = load_current_candidates(conn, "v1", reg.regime)
            stored["block"] = stored["block"].astype(str)
            pf = pb.PortfolioBuilder(conn).build(reg, scenario_id="b5_replica_gap", dry_run=True, candidates=stored.copy())
        real = {sp.name: {f["isin"] for f in sp.funds} for sp in pf.sub_portfolios}

        rep = {"draft": draft_id, "production": prod[0], "regime_today": reg.regime, "regime_production": prod[1],
               "weights_today": reg.weights, "weights_production": prod_w, "hysteresis_switch": cfg.PORTFOLIO_HYSTERESIS_ENABLED,
               "twin_switch": cfg.P3_BUILDER_DUPLICATE_FUND_ENABLED, "stages": {}}
        rep["real_builder_vs_draft"] = fidelity(real, draft)

        # ---- A / B / C ----
        for sub in SUBS:
            st = stored[stored["block"] == sub].set_index("isin")["score_total"].astype(float)
            mem = nmi.candidates_from_scores(scores, sub, master).set_index("isin")["score_total"].astype(float)
            mem_u = mem[mem.index.isin(in_univ)]
            both = st.index.intersection(mem.index)
            d = (st.loc[both] - mem.loc[both]).abs()
            ordered = st.sort_values(ascending=False)
            top = ordered.iloc[:40]
            ties = top[top.duplicated(keep=False)]
            cut_score = ordered.iloc[min(len(ordered), 10) - 1] if len(ordered) else None
            rep["stages"][sub] = {
                "A": {"stored": int(len(st)), "in_memory": int(len(mem)), "in_memory_in_universe": int(len(mem_u)),
                      "only_stored": sorted(set(st.index) - set(mem.index))[:10], "only_in_memory_in_universe": sorted(set(mem_u.index) - set(st.index))[:10],
                      "in_memory_out_of_universe": int(len(mem) - len(mem_u))},
                "B": {"common": int(len(both)), "max_abs_score_diff": float(d.max()) if len(d) else None, "n_diff_gt_1e-12": int((d > 1e-12).sum())},
                "C": {"tied_pairs_in_top40": int(len(ties)), "tied_values": sorted({round(float(v), 12) for v in ties})[:10],
                      "tie_at_10th_score": bool(cut_score is not None and (ordered == cut_score).sum() > 1),
                      "tied_isins": {str(round(float(v), 12)): sorted(top[top == v].index) for v in sorted(set(ties))[:5]}},
            }

        # ---- D: the replica with its rules switched to the live ones, one at a time ----
        twins = pb._duplicate_twins(conn, "v1", reg.regime, reg.weights, stored, None)
        variants = {
            "session1_replica (PRODUCTION weights + PRODUCTION incumbents)": replica(conn, scores, prod_w, incumbents, master),
            "+ hysteresis OFF (no incumbents)": replica(conn, scores, prod_w, {}, master),
            "+ today's regime weights": replica(conn, scores, reg.weights, {}, master),
            "+ in-universe filter": replica(conn, scores, reg.weights, {}, master, in_universe=in_univ),
            "+ duplicate-fund twin rule": replica(conn, scores, reg.weights, {}, master, twins=twins, in_universe=in_univ),
            "+ manager counted twice across sub-portfolios (= PortfolioBuilder.build)": replica(conn, scores, reg.weights, {}, master, twins=twins,
                                                                                               in_universe=in_univ, mgr_twice=True),
            "patched nature_move_impact.build_selection (delegates to the builder)": {
                s: set(d["isin"]) for s, d in nmi.build_selection(conn, scores, prod_w, incumbents, master).items()},
        }
        rep["D"] = {name: {"vs_draft": fidelity(sel, draft), "vs_real": fidelity(sel, real),
                           "diverging": {s: {"replica_only": sorted(sel.get(s, set()) - draft.get(s, set())),
                                             "draft_only": sorted(draft.get(s, set()) - sel.get(s, set()))} for s in SUBS
                                         if sel.get(s, set()) != draft.get(s, set())}}
                    for name, sel in variants.items()}
        # hysteresis attribution for the Equilibrada funds the session-1 replica kept wrongly
        v0 = variants["session1_replica (PRODUCTION weights + PRODUCTION incumbents)"]
        att = {}
        for s in SUBS:
            for i in sorted(v0.get(s, set()) - draft.get(s, set())):
                att[i] = {"sub": s, "production_incumbent": i in set(incumbents.get(s, ())),
                          "stored_score": float(stored[(stored["block"] == s) & (stored["isin"] == i)]["score_total"].iloc[0])
                          if ((stored["block"] == s) & (stored["isin"] == i)).any() else None}
        rep["D_session1_wrong_keeps"] = att
        rep["twins_found"] = int(sum(1 for v in twins.values() if v))
    finally:
        conn.rollback()
        conn.close()
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "b5_replica_gap.json").write_text(json.dumps(rep, indent=1, default=str), encoding="utf-8")
    print(json.dumps(rep, indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
