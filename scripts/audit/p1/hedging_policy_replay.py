"""
scripts/audit/p1/hedging_policy_replay.py -- FND-0325: old-vs-new replay of Hedging_Policy over the whole active universe. READ-ONLY.

What a P1 pass would persist with HEDGING_RETRACTION_ENABLED OFF (today) and ON, from the stored KIID text, name, stored value and, for a
stored 'Hedged' that no other signal supports, the DB factsheet. It uses the pipeline's own pure functions (P#11), never a copy:
kiid_parser.derive_hedging_policy (text first, then name), kiid_parser.decide_hedging_retraction (the BL-66 decision),
fund_characterizer.detect_currency_hedged (BL-45 input of a retracted fund) and classify_utils.natural_currency_hedging_default.

Model of one pass (pipeline order): derived = derive_hedging_policy(...); a non-NULL derived value is written (COALESCE keeps it otherwise).
ON only: stored 'Hedged' + derived NULL + retraction -> BL-45 from the characterizer (Unhedged -> Unhedged), else the natural-currency
default (UNHEDGED or NULL), written with 'ow'. The replay runs the ON pass twice (fixpoint: the second pass must change nothing).

Checks: (1) switch OFF equals the forced-OFF derivation for every fund (the switch-off path is unchanged); (2) every move OFF -> ON with its
source; (3) the 15 EXPOSED classes of the FND-0325 audit; (4) the rows stored Unhedged or NULL with a characterizer hedge signal stay as
they are (the retraction never creates a value); (5) the currency-exposure KPI (shared/fx_exposure, with the unknown share) of PRODUCTION
and the newest DRAFT, before and after.

    python scripts/audit/p1/hedging_policy_replay.py [--out-dir out/audit/fnd0325_hedge/replay]

Output: replay.json, moves.csv and replay.md in the output directory. Exit 0, or 1 when check (1), the fixpoint or check (4) fails.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
for _p in (ROOT, ROOT / "proyecto1"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from core.kiid_parser import derive_hedging_policy, decide_hedging_retraction  # noqa: E402
from core.fund_characterizer import detect_currency_hedged  # noqa: E402
from core.classify_utils import natural_currency_hedging_default  # noqa: E402

AUDIT_JSON = ROOT / "out" / "audit" / "fnd0325_hedge" / "fx_hedge_audit.json"
BATCH = 200

Q_UNIVERSE = """
    SELECT fm.isin, fm.fund_name, fm.hedging_policy, k.language, k.kiid_status, k.raw_kiid_text,
           fm.fund_currency, fm.geography, fm.asset_currency
    FROM fund_master fm
    JOIN fund_kiid_metadata k ON k.isin = fm.isin AND k.kiid_class = 1
    WHERE fm.in_current_universe = 1
    ORDER BY fm.isin
"""

_CANON = {"hedged": "Hedged", "unhedged": "Unhedged", "partial": "Partially Hedged", "partially hedged": "Partially Hedged"}


def canon(v):
    """The stored form of a Hedging_Policy value (the writer stores Title case); None stays None."""
    if v is None or not str(v).strip():
        return None
    return _CANON.get(str(v).strip().lower(), str(v))


def replay_fund(isin, name, stored, lang, status, text, fc, geo, load_fs, *, retraction: bool) -> dict:
    """One P1 pass for one fund. Pure apart from `load_fs()` (the factsheet evidence, read only when it can change the answer).
    Returns {"final", "source"}."""
    derived, tag = derive_hedging_policy(text, lang, name, fnd0325=retraction)
    if derived:
        return {"final": canon(derived), "source": f"derived:{tag}"}
    if retraction and canon(stored) == "Hedged":
        ch = detect_currency_hedged((name or "").lower(), text)
        retract, why, _fs = decide_hedging_retraction(stored, text, status, lang, name, ch, load_fs, enabled=True)
        if not retract:
            return {"final": canon(stored), "source": f"kept:{why}"}
        if ch == "Unhedged":
            return {"final": "Unhedged", "source": "retracted:BL45_characterizer_unhedged"}
        if natural_currency_hedging_default(fc, geo, name) == "UNHEDGED":
            return {"final": "Unhedged", "source": "retracted:natural_currency_default"}
        return {"final": None, "source": "retracted:null"}
    return {"final": canon(stored), "source": "stored"}


def exposure(conn, scenario_id, hp_override: dict) -> dict | None:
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
        holdings.append((w, fc, hp_override.get(i, hp), ac))
    s = fx.summarize(fx.exposure_by_currency(holdings), MAX_NON_EUR_UNHEDGED_WEIGHT, unknown=fx.unknown_weight(holdings))
    return {"scenario": scenario_id, "non_eur": round(s["non_eur"], 4), "mcy": round(s["mcy"], 4), "unknown": round(s["unknown"], 4),
            "over_budget": s["over_budget"], "by_currency": {k: round(v, 4) for k, v in s["by_currency"].items()}, "line": fx.format_line(s)}


def _rows(conn):
    with conn.cursor(name="hedging_replay") as cur:
        cur.execute(Q_UNIVERSE)
        while True:
            batch = cur.fetchmany(BATCH)
            if not batch:
                return
            yield from batch


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out-dir", default=str(ROOT / "out" / "audit" / "fnd0325_hedge" / "replay"))
    args = ap.parse_args(argv)
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)

    from shared import config
    from shared.db import get_connection, fail_soft_block
    from proyecto1.harvest.p1_factsheet_sync import factsheet_hedge_evidence
    from proyecto3.src.scenario_lifecycle import production_scenario_id, latest_draft_id

    exposed15 = []
    if AUDIT_JSON.exists():
        exposed15 = [r["isin"] for r in json.loads(AUDIT_JSON.read_text(encoding="utf-8"))["records"]
                     if r.get("verdict") == "EXPOSED" and canon(r.get("hedging_policy")) == "Hedged"]

    conn = get_connection()
    try:
        conn.execute("SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY")
        live_switch = bool(getattr(config, "HEDGING_RETRACTION_ENABLED", False))
        n = 0
        off_mismatch, fixpoint_fail, created, sig_by_derivation = [], [], [], []
        moves, fs_reads = [], 0
        sig_rows = {"Unhedged": 0, "NULL": 0}
        stored_counts: dict = {}
        on_final: dict = {}
        for isin, name, stored, lang, status, text, fc, geo, ac in _rows(conn):
            n += 1
            stored_c = canon(stored)
            stored_counts[stored_c or "NULL"] = stored_counts.get(stored_c or "NULL", 0) + 1

            def load(_i=isin):
                nonlocal fs_reads
                fs_reads += 1
                with fail_soft_block(conn):
                    return factsheet_hedge_evidence(conn, _i)

            # (1) the switch-OFF path is unchanged: the live-switch derivation equals the forced-OFF one (only meaningful while OFF)
            if not live_switch and derive_hedging_policy(text, lang, name) != derive_hedging_policy(text, lang, name, fnd0325=False):
                off_mismatch.append(isin)
            off = replay_fund(isin, name, stored, lang, status, text, fc, geo, load, retraction=False)
            on = replay_fund(isin, name, stored, lang, status, text, fc, geo, load, retraction=True)
            on2 = replay_fund(isin, name, on["final"], lang, status, text, fc, geo, load, retraction=True)
            if on2["final"] != on["final"]:
                fixpoint_fail.append(isin)
            on_final[isin] = on["final"]
            # (4) a stored Unhedged / NULL with a characterizer hedge signal: the change must not create a value
            if stored_c in (None, "Unhedged") and detect_currency_hedged((name or "").lower(), text) == "Hedged":
                sig_rows["Unhedged" if stored_c else "NULL"] += 1
                if on["final"] != off["final"]:
                    (created if on["source"].startswith("retracted") else sig_by_derivation).append(isin)
            if on["final"] != off["final"]:
                moves.append({"isin": isin, "name": name, "fund_currency": fc, "asset_currency": ac, "stored": stored_c,
                              "off": off["final"], "on": on["final"], "off_source": off["source"], "on_source": on["source"],
                              "exposed15": isin in exposed15})
        prod, draft = production_scenario_id(conn), latest_draft_id(conn)
        held = {}
        for sid in (prod, draft):
            if sid:
                held[sid] = {r[0] for r in conn.execute("SELECT DISTINCT isin FROM portfolio_weights WHERE scenario_id = %s", (sid,)).fetchall()}
        override_on = {m["isin"]: m["on"] for m in moves}
        expo = {"production": {"before": exposure(conn, prod, {}), "after": exposure(conn, prod, override_on)},
                "newest_draft": {"before": exposure(conn, draft, {}), "after": exposure(conn, draft, override_on)}}
    finally:
        conn.close()

    for m in moves:
        m["held"] = [sid for sid, s in held.items() if m["isin"] in s]
    by_kind: dict = {}
    for m in moves:
        k = f"{m['off'] or 'NULL'} -> {m['on'] or 'NULL'} ({m['on_source']})"
        by_kind[k] = by_kind.get(k, 0) + 1
    e15 = {i: (on_final.get(i, "not active"), next((m["on_source"] for m in moves if m["isin"] == i), "unchanged")) for i in exposed15}
    res = {"generated": datetime.now().isoformat(timespec="seconds"), "scanned": n, "live_switch": live_switch, "stored": stored_counts,
           "switch_off_mismatch": off_mismatch, "fixpoint_fail": fixpoint_fail, "factsheet_reads": fs_reads,
           "moves": len(moves), "moves_by_kind": dict(sorted(by_kind.items(), key=lambda kv: -kv[1])),
           "exposed15": e15, "characterizer_signal_rows": sig_rows, "characterizer_signal_rows_changed": created,
           "characterizer_signal_rows_changed_by_derivation": sig_by_derivation,
           "held_moves": [m["isin"] for m in moves if m["held"]], "exposure": expo}
    (out / "replay.json").write_text(json.dumps(res, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    with open(out / "moves.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["isin", "name", "fund_currency", "asset_currency", "stored", "off", "on", "off_source", "on_source",
                                          "exposed15", "held"])
        w.writeheader()
        for m in moves:
            w.writerow({**m, "held": ";".join(m["held"])})
    md = [f"# FND-0325 Hedging_Policy replay (read-only), {res['generated']}", "",
          f"Active funds scanned: {n}; stored: {stored_counts}; live switch: {'ON' if live_switch else 'OFF'}; factsheet reads: {fs_reads}.",
          f"Switch-OFF equivalence: {'PASS' if not off_mismatch else 'FAIL ' + str(off_mismatch[:10])}. "
          f"Fixpoint (2nd ON pass changes nothing): {'PASS' if not fixpoint_fail else 'FAIL ' + str(fixpoint_fail[:10])}.",
          f"Rows stored Unhedged/NULL with a characterizer hedge signal: {sig_rows}; changed by a retraction: {len(created)} (must be 0); "
          f"by the derivation's pattern fixes: {len(sig_by_derivation)} {sig_by_derivation[:10]}.", "",
          f"## Moves OFF -> ON: {len(moves)}", ""] + [f"- {k}: {v}" for k, v in res["moves_by_kind"].items()] + [
          "", "## The 15 EXPOSED classes (FND-0325 audit): final ON value, source", ""] + [
          f"- {i}: {v[0]} ({v[1]})" for i, v in e15.items()] + ["", "## Currency exposure (shared/fx_exposure)", ""]
    for k, v in expo.items():
        for when in ("before", "after"):
            md.append(f"- {k} {when}: " + (v[when]["line"] + f" [{v[when]['scenario']}]" if v[when] else "none"))
    md += ["", f"Moves held in PRODUCTION or the newest DRAFT: {res['held_moves'] or 'none'}.", "", "Every move: moves.csv."]
    (out / "replay.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md))
    return 1 if (off_mismatch or fixpoint_fail or created) else 0


if __name__ == "__main__":
    sys.exit(main())
