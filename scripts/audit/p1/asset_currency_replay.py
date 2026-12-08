"""
scripts/audit/p1/asset_currency_replay.py -- FND-0325: old-vs-new replay of Asset_Currency over the whole active universe. READ-ONLY.

What a P1 pass would persist with ASSET_CURRENCY_CLASS_TAIL_ENABLED OFF (today) and ON (S2: the class-tail guard of the name detector and the retraction of a
stored value only the class tail reproduces), from the stored KIID text, name and value. It uses the pipeline's own pure functions (P#11), never a copy:
classify_utils.detect_asset_currency_from_kiid_text / detect_asset_currency_from_name (class_tail_guard forced), decide_asset_currency_retraction and
derive_asset_currency_source.

Model of one pass (pipeline order): derived = KIID text, else name; a non-NULL derived value is written (COALESCE keeps the stored one otherwise). ON only: no
derived value + a stored value + retraction -> NULL value and source ('ow'). The ON pass runs twice (fixpoint: the second pass must change nothing).

Checks: (1) switch OFF equals the forced-OFF derivation for every fund (the switch-off path is unchanged); (2) every move OFF -> ON; (3) the retraction never
creates a value and never touches a value the guarded derivation still gives; (4) the currency-exposure KPI (shared/fx_exposure, with the unknown share) of
PRODUCTION and the newest DRAFT, before and after; (5) the DB factsheet top currency of each move, for information only (the factsheet often prints the class
currency of hedged classes: it is NOT ground truth).
S4 (FND-0325 option A, owner 2026-12-08): a third pass, S2 + S4 ON = the ON pass followed by the DB factsheet fallback
(classify_utils.resolve_asset_currency_factsheet on the unhedged class source_m1.acy_factsheet_inputs picks, the pipeline's own functions), with its own
fixpoint and exposure KPI; the NULL-fill count (NULL -> a factsheet value) and the discrepancy count (a primary or stored non-factsheet value against the
label the fallback's rule gives on the same edition: what the ACY M1 materiality will judge) are reported.

    python scripts/audit/p1/asset_currency_replay.py [--out-dir out/audit/fnd0325_acy/replay]

Output: replay.json, moves.csv and replay.md in the output directory. Exit 0, or 1 when check (1), (3) or the fixpoint fails.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
for _p in (ROOT, ROOT / "proyecto1"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from core.classify_utils import (  # noqa: E402
    decide_asset_currency_retraction, derive_asset_currency_source, detect_asset_currency_from_kiid_text, detect_asset_currency_from_name,
    resolve_asset_currency_factsheet)

Q_UNIVERSE = ("SELECT m.isin, m.fund_name, m.fund_currency, m.hedging_policy, m.asset_currency, m.asset_currency_source, k.raw_kiid_text, k.kiid_status "
              "FROM silver.fund_master m LEFT JOIN bronze.fund_kiid_metadata k ON k.isin = m.isin AND k.kiid_class = 1 "
              "WHERE m.in_current_universe = 1 ORDER BY m.isin")
BATCH = 500


def replay_fund(name, stored, text, status, min_chars, *, guard: bool) -> dict:
    """One P1 pass for one fund. Pure. Returns {"final", "source", "how"}."""
    derived = (detect_asset_currency_from_kiid_text(text) if text else None) or detect_asset_currency_from_name(name, class_tail_guard=guard)
    if derived:
        return {"final": derived, "source": _source(derived, text, name, status, guard), "how": "derived"}
    if guard and stored:
        retract, why = decide_asset_currency_retraction(stored, text, status, name, min_chars)
        if retract:
            return {"final": None, "source": None, "how": f"retracted:{why}"}
        return {"final": stored, "source": _source(stored, text, name, status, guard), "how": f"kept:{why}"}
    return {"final": stored, "source": _source(stored, text, name, status, guard) if stored else None, "how": "stored"}


def replay_s4(isin, on: dict, stored, stored_src, status, ctx) -> dict:
    """The S4 fallback after an ON pass (pipeline order: retraction, then the fallback). Pure given `ctx` (source_m1.load_acy_factsheet_context)."""
    from core import source_m1 as m1
    primary = on["final"] if on["how"] == "derived" else None
    st = (None, None) if on["how"].startswith("retracted") else (stored, stored_src)
    pick, eds = m1.acy_factsheet_inputs(isin, ctx)
    v, s, dq = resolve_asset_currency_factsheet(primary, None, editions=eds, edition_isin=pick, stored_value=st[0], stored_source=st[1],
                                                kiid_status=status, params=ctx["params"])
    if s == "factsheet" and v:
        return {"final": v, "source": "factsheet", "how": f"factsheet:{dq[0] if dq else 'unchanged'}", "pick": pick}
    return {**on, "pick": pick}


def factsheet_label(isin, status, ctx):
    """What the fallback's rule gives on the fund's unhedged-class edition, ignoring the primary (for the discrepancy count)."""
    from core import source_m1 as m1
    pick, eds = m1.acy_factsheet_inputs(isin, ctx)
    v, s, _ = resolve_asset_currency_factsheet(None, None, editions=eds, edition_isin=pick, kiid_status=status, params=ctx["params"])
    return v if s == "factsheet" else None


def _source(value, text, name, status, guard):
    """derive_asset_currency_source under the forced guard state (the function reads the name detector, whose default follows the switch)."""
    import shared.config as cfg
    live = cfg.ASSET_CURRENCY_CLASS_TAIL_ENABLED
    cfg.ASSET_CURRENCY_CLASS_TAIL_ENABLED = guard
    try:
        return derive_asset_currency_source(value, text, name, status)
    finally:
        cfg.ASSET_CURRENCY_CLASS_TAIL_ENABLED = live


def exposure(conn, scenario_id, acy_override: dict) -> dict | None:
    from shared import fx_exposure as fx
    from shared.config import MAX_NON_EUR_UNHEDGED_WEIGHT
    if not scenario_id:
        return None
    weights = {r[0]: float(r[1]) for r in conn.execute(
        "SELECT isin, SUM(weight) FROM portfolio_weights WHERE scenario_id = %s GROUP BY isin", (scenario_id,)).fetchall()}
    attrs = fx.load_attrs(conn, list(weights))
    holdings = []
    for i, w in weights.items():
        fc, hp, ac = attrs.get(i, (None, None, None))
        holdings.append((w, fc, hp, acy_override[i] if i in acy_override else ac))
    s = fx.summarize(fx.exposure_by_currency(holdings), MAX_NON_EUR_UNHEDGED_WEIGHT, unknown=fx.unknown_weight(holdings))
    return {"scenario": scenario_id, "non_eur": round(s["non_eur"], 4), "mcy": round(s["mcy"], 4), "unknown": round(s["unknown"], 4),
            "over_budget": s["over_budget"], "by_currency": {k: round(v, 4) for k, v in s["by_currency"].items()}, "line": fx.format_line(s)}


def _rows(conn):
    with conn.cursor(name="acy_replay") as cur:
        cur.execute(Q_UNIVERSE)
        while True:
            batch = cur.fetchmany(BATCH)
            if not batch:
                return
            yield from batch


def _fs_top(ctx, isin):
    from core import source_m1 as m1
    ed = ctx["currency"].get(isin)
    if not ed or not ed.get("valid"):
        return None, None
    shares = {b: s for b, s in (ed.get("shares") or {}).items() if b != "UNKNOWN"}
    if sum(shares.values()) < m1.ACY_MIN_KNOWN_SHARE:
        return None, None
    b, s = max(shares.items(), key=lambda kv: (kv[1], kv[0]))
    return b, round(s, 4)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out-dir", default=str(ROOT / "out" / "audit" / "fnd0325_acy" / "replay"))
    args = ap.parse_args(argv)
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)

    from shared import config
    from shared.db import get_connection
    from core import source_m1 as m1
    from proyecto3.src.scenario_lifecycle import production_scenario_id, latest_draft_id

    min_chars = int(config.HEDGING_RETRACT_MIN_KIID_CHARS)
    conn = get_connection()
    try:
        conn.execute("SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY")
        live_switch = bool(getattr(config, "ASSET_CURRENCY_CLASS_TAIL_ENABLED", False))
        n = 0
        off_mismatch, fixpoint_fail, violations, moves = [], [], [], []
        stored_counts, off_counts, on_counts, source_on = Counter(), Counter(), Counter(), Counter()
        s4_counts, source_s4, s4_fill, s4_disc = Counter(), Counter(), Counter(), Counter()
        s4_fixpoint_fail, s4_moves = [], []
        acy_ctx = m1.load_acy_factsheet_context(conn)
        for isin, name, fc, hp, stored, stored_src, text, status in _rows(conn):
            if status == "WRONG_DOC":
                continue
            n += 1
            if not live_switch and detect_asset_currency_from_name(name) != detect_asset_currency_from_name(name, class_tail_guard=False):
                off_mismatch.append(isin)
            off = replay_fund(name, stored, text, status, min_chars, guard=False)
            on = replay_fund(name, stored, text, status, min_chars, guard=True)
            on2 = replay_fund(name, on["final"], text, status, min_chars, guard=True)
            if on2["final"] != on["final"]:
                fixpoint_fail.append(isin)
            if on["how"].startswith("retracted") and (not stored or on["final"] is not None):
                violations.append(isin)
            stored_counts[stored or "NULL"] += 1
            off_counts[off["final"] or "NULL"] += 1
            on_counts[on["final"] or "NULL"] += 1
            source_on[on["source"] or "NULL"] += 1
            s4 = replay_s4(isin, on, stored, stored_src, status, acy_ctx)
            on_s4 = replay_fund(name, s4["final"], text, status, min_chars, guard=True)      # the next pass sees the S4 value as stored
            s4b = replay_s4(isin, on_s4, s4["final"], s4["source"], status, acy_ctx)
            if s4b["final"] != s4["final"]:
                s4_fixpoint_fail.append(isin)
            s4_counts[s4["final"] or "NULL"] += 1
            source_s4[s4["source"] or "NULL"] += 1
            if s4["source"] == "factsheet" and not on["final"]:
                s4_fill[s4["final"]] += 1
            if s4["final"] and s4["source"] != "factsheet":
                fl = factsheet_label(isin, status, acy_ctx)
                s4_disc["no usable unhedged-class edition" if fl is None else ("agree" if fl == s4["final"] else f"differ ({s4['final']} vs {fl})")] += 1
            if s4["final"] != off["final"]:
                s4_moves.append({"isin": isin, "off": off["final"], "s4": s4["final"], "how": s4["how"], "pick": s4.get("pick")})
            if on["final"] != off["final"]:
                moves.append({"isin": isin, "name": name, "fund_currency": fc, "hedging_policy": hp, "stored": stored,
                              "off": off["final"], "on": on["final"], "how": on["how"]})
        fs_ctx = m1.load_fx_context(conn, [m["isin"] for m in moves])      # (5) information only
        prod, draft = production_scenario_id(conn), latest_draft_id(conn)
        held = {sid: {r[0] for r in conn.execute("SELECT DISTINCT isin FROM portfolio_weights WHERE scenario_id = %s", (sid,)).fetchall()}
                for sid in (prod, draft) if sid}
        override_on = {m["isin"]: m["on"] for m in moves}
        override_s4 = {m["isin"]: m["s4"] for m in s4_moves}
        expo = {"production": {"before": exposure(conn, prod, {}), "after": exposure(conn, prod, override_on),
                               "after_s4": exposure(conn, prod, override_s4)},
                "newest_draft": {"before": exposure(conn, draft, {}), "after": exposure(conn, draft, override_on),
                                 "after_s4": exposure(conn, draft, override_s4)}}
    finally:
        conn.close()

    fs_verdict = Counter()
    for m in moves:
        m["held"] = [sid for sid, s in held.items() if m["isin"] in s]
        b, s = _fs_top(fs_ctx, m["isin"])
        m["fs_top"], m["fs_share"] = b, s
        fs_verdict["no usable edition" if b is None else ("factsheet top = off value" if b == m["off"] else "factsheet top != off value")] += 1
    by_kind = Counter(f"{m['off'] or 'NULL'} -> {m['on'] or 'NULL'} ({m['how']})" for m in moves)
    res = {"generated": datetime.now().isoformat(timespec="seconds"), "scanned": n, "live_switch": live_switch,
           "stored": dict(stored_counts.most_common()), "off": dict(off_counts.most_common()), "on": dict(on_counts.most_common()),
           "source_on": dict(source_on.most_common()), "switch_off_mismatch": off_mismatch, "fixpoint_fail": fixpoint_fail,
           "retraction_violations": violations, "moves": len(moves), "moves_by_kind": dict(by_kind.most_common()),
           "moves_vs_factsheet": dict(fs_verdict.most_common()), "held_moves": [m["isin"] for m in moves if m["held"]], "exposure": expo,
           "s4": {"final": dict(s4_counts.most_common()), "source": dict(source_s4.most_common()), "null_fill": dict(s4_fill.most_common()),
                  "null_fill_total": sum(s4_fill.values()), "discrepancy": dict(s4_disc.most_common()), "fixpoint_fail": s4_fixpoint_fail,
                  "moves_vs_off": len(s4_moves), "moves_by_kind": dict(Counter(f"{m['off'] or 'NULL'} -> {m['s4'] or 'NULL'} ({m['how'].split(':')[0]})"
                                                                            for m in s4_moves).most_common(25))}}
    with open(out / "moves_s4.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["isin", "off", "s4", "how", "pick"])
        w.writeheader()
        w.writerows(s4_moves)
    (out / "replay.json").write_text(json.dumps(res, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    with open(out / "moves.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["isin", "name", "fund_currency", "hedging_policy", "stored", "off", "on", "how", "fs_top", "fs_share", "held"])
        w.writeheader()
        for m in moves:
            w.writerow({**m, "held": ";".join(m["held"])})
    md = [f"# FND-0325 Asset_Currency replay (read-only), {res['generated']}", "",
          f"Active funds scanned (WRONG_DOC excluded): {n}; live switch: {'ON' if live_switch else 'OFF'}.",
          f"Stored: {res['stored']}", f"OFF pass: {res['off']}", f"ON pass:  {res['on']}", f"ON sources: {res['source_on']}", "",
          f"Switch-OFF equivalence: {'PASS' if not off_mismatch else 'FAIL ' + str(off_mismatch[:10])}. "
          f"Fixpoint (2nd ON pass changes nothing): {'PASS' if not fixpoint_fail else 'FAIL ' + str(fixpoint_fail[:10])}. "
          f"Retraction never creates a value: {'PASS' if not violations else 'FAIL ' + str(violations[:10])}.", "",
          f"## Moves OFF -> ON: {len(moves)}", ""] + [f"- {k}: {v}" for k, v in res["moves_by_kind"].items()] + [
          "", "## Moves vs the DB factsheet top currency (information only: not ground truth)", ""] + [
          f"- {k}: {v}" for k, v in res["moves_vs_factsheet"].items()] + [""]
    s4r = res["s4"]
    md += [f"## S2 + S4 ON (factsheet fallback): final {s4r['final']}", f"Sources: {s4r['source']}",
           f"NULL-fill (NULL -> factsheet value): {s4r['null_fill_total']} {s4r['null_fill']}",
           f"Discrepancy (primary / stored value vs the fallback's label on the same edition): {s4r['discrepancy']}",
           f"Fixpoint: {'PASS' if not s4r['fixpoint_fail'] else 'FAIL ' + str(s4r['fixpoint_fail'][:10])}. Moves vs OFF: {s4r['moves_vs_off']}", ""] + [
           f"- {k}: {v}" for k, v in s4r["moves_by_kind"].items()] + ["", "## Currency exposure (shared/fx_exposure; after = S2 ON, after_s4 = S2 + S4 ON)", ""]
    for k, v in expo.items():
        for when in ("before", "after", "after_s4"):
            md.append(f"- {k} {when}: " + (v[when]["line"] + f" [{v[when]['scenario']}]" if v[when] else "none"))
    md += ["", f"Moves held in PRODUCTION or the newest DRAFT: {res['held_moves'] or 'none'}.", "", "Every move: moves.csv."]
    (out / "replay.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md))
    return 1 if (off_mismatch or fixpoint_fail or violations or s4_fixpoint_fail) else 0


if __name__ == "__main__":
    sys.exit(main())
