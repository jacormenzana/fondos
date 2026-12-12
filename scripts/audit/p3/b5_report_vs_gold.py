"""Plan B5 session 2, control 4 (FND-0471): the monthly report's sheets against the stored state they claim to show. Read-only.

For one written report (default: the newest workbook in the DRAFT folder) and its scenario:
  1_Cartera  every row's sub-portfolio, ISIN and weight vs gold.portfolio_weights; the score vs the stored fund_scores row of the scoring run the build read
             (latest as_of per block, the scenario's regime); since-inception real return and max drawdown vs fund_metrics; the last NAV date vs
             fund_nav_monthly (a stale cache or a parallel path shows up as a difference);
  0_Portada  the regime and sub-portfolio weights vs the scenario; the non-EUR exposure vs shared.fx_exposure.portfolio_summary recomputed now on the
             stored weights (same denominator); the declared cash vs the scenario notes;
  2_Regimen  the historical distribution (months per regime) vs RegimeClassifier.classify_historical() (the live, unlagged labels the sheet uses).
Usage: python scripts/audit/p3/b5_report_vs_gold.py [--xlsx PATH] [--out-dir out/audit/b5]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import openpyxl

_ROOT = Path(__file__).resolve().parents[3]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from proyecto3.src.regime_classifier import RegimeClassifier   # noqa: E402
from shared import config as cfg                               # noqa: E402
from shared import fx_exposure                                 # noqa: E402
from shared.db import get_connection                           # noqa: E402

TOL_PCT = 0.05      # the sheet rounds weights to 0.1 pp and metrics to 4 decimals
TOL_VAL = 6e-5


def sheet_rows(wb, name):
    return [list(r) for r in wb[name].iter_rows(values_only=True)]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--xlsx", default=None)
    ap.add_argument("--out-dir", default=str(_ROOT / "out" / "audit" / "b5"))
    args = ap.parse_args(argv)
    path = Path(args.xlsx) if args.xlsx else max((_ROOT / "out" / "reports" / "p3" / "borradores").glob("informe_cartera_*.xlsx"), key=lambda p: p.stat().st_mtime)
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    cart = sheet_rows(wb, "1_Cartera")
    sid = re.search(r"Escenario:\s*(\S+)", str(cart[0][0])).group(1)
    head = cart[1]
    col = {h: i for i, h in enumerate(head) if h}
    rows = [r for r in cart[2:] if r[0] in ("Defensiva", "Equilibrada", "Dinamica")]
    conn = get_connection()
    conn.read_only = True
    sc = conn.execute("SELECT macro_regime, notes FROM gold.portfolio_scenarios WHERE scenario_id = %s", (sid,)).fetchone()
    regime = sc[0]
    gw = {(b, i): float(w) for b, i, w in conn.execute("SELECT block, isin, weight FROM gold.portfolio_weights WHERE scenario_id = %s", (sid,)).fetchall()}
    isins = sorted({i for _, i in gw})
    fs = {(b, i): float(s) for b, i, s in conn.execute("""
        SELECT fs.block, fs.isin, fs.score_total FROM fund_scores fs
        JOIN (SELECT block, max(as_of_date) AS d FROM fund_scores WHERE score_version = 'v1' AND regime = %s GROUP BY block) r
          ON r.block = fs.block AND r.d = fs.as_of_date
        WHERE fs.score_version = 'v1' AND fs.regime = %s AND fs.isin = ANY(%s)""", (regime, regime, isins)).fetchall()}
    fm = {(i, m, int(rf)): float(v) for i, m, rf, v in conn.execute("""
        SELECT isin, metric, real_flag, value FROM fund_metrics WHERE horizon = 'since_inception' AND isin = ANY(%s)
          AND metric IN ('return_ann', 'max_dd') AND value IS NOT NULL""", (isins,)).fetchall()}
    last_nav = {i: str(d) for i, d in conn.execute("SELECT isin, max(date) FROM fund_nav_monthly WHERE isin = ANY(%s) GROUP BY isin", (isins,)).fetchall()}

    bad = {"weight": [], "score": [], "return_real": [], "max_dd": [], "last_nav": []}
    seen = set()
    for r in rows:
        b, i = r[col["Sub-cartera"]], r[col["ISIN"]]
        seen.add((b, i))
        w = gw.get((b, i))
        # FND-0492 E-08: since 2026-12-12 the weight cell is a fraction (0.0%); older reports stored percent units (a weight is 3-20 %, so < 1 is a fraction)
        cell_w = float(r[col["Peso %"]])
        cell_pct = 100 * cell_w if cell_w < 1 else cell_w
        if w is None or abs(100 * w - cell_pct) > TOL_PCT:
            bad["weight"].append((b, i, r[col["Peso %"]], None if w is None else round(100 * w, 4)))
        s = fs.get((b, i))
        if s is None or abs(s - float(r[col["Score (v1, régimen del escenario)"]])) > TOL_VAL:
            bad["score"].append((b, i, r[col["Score (v1, régimen del escenario)"]], s))
        for key, (m, rf) in (("return_real", ("return_ann", 1)), ("max_dd", ("max_dd", 0))):
            hdr = "Rent. desde inicio % anualiz. (real IPC)" if key == "return_real" else "Max DD % (desde inicio)"
            v, x = r[col[hdr]], fm.get((i, m, rf))
            if (v is None) != (x is None) or (v is not None and abs(float(v) - x) > TOL_VAL):
                bad[key].append((b, i, v, x))
        if str(r[col["Fecha último VL"]]) != last_nav.get(i):
            bad["last_nav"].append((b, i, r[col["Fecha último VL"]], last_nav.get(i)))
    missing = sorted(set(gw) - seen)

    cover = {str(r[0]): r[1] for r in sheet_rows(wb, "0_Portada") if r and r[0] is not None and len(r) > 1}
    summ = fx_exposure.portfolio_summary(conn, {i: sum(w for (b, j), w in gw.items() if j == i) for i in isins}, cfg.MAX_NON_EUR_UNHEDGED_WEIGHT)
    fx_line = str(cover.get("EXPOSICION DIVISA NO-EUR", ""))
    fx_sheet = float(re.match(r"\s*([\d.]+)%", fx_line).group(1)) / 100 if re.match(r"\s*([\d.]+)%", fx_line) else None
    notes = sc[1] or ""
    m_cash = re.search(r'"cash_weight":\s*([-\d.eE]+)', notes)
    cash_notes = float(m_cash.group(1)) if m_cash else None
    cash_sheet = float(str(cover.get("LIQUIDEZ ESTRUCTURAL DECLARADA", "nan%")).split("%")[0]) / 100
    sub_sheet = {k: float(str(cover.get(k)).rstrip("%")) / 100 for k in ("Defensiva", "Equilibrada", "Dinamica")}
    sub_gold = {k: round(sum(w for (b, _), w in gw.items() if b == k), 4) for k in sub_sheet}

    reg = sheet_rows(wb, "2_Regimen")
    dist_sheet, on = {}, False
    for r in reg:
        if r[0] == "Regimen":
            on = True
            continue
        if on:
            if r[0] is None or str(r[0]).startswith("CLASIFICACION"):
                break
            dist_sheet[str(r[0])] = int(r[1])
    hist = RegimeClassifier(conn).classify_historical()
    dist_live = hist["regime"].value_counts().to_dict()

    rep = {"workbook": str(path.relative_to(_ROOT)), "scenario": sid, "regime": regime, "rows": len(rows), "gold_positions": len(gw),
           "positions_missing_in_sheet": missing, "row_mismatches": {k: v for k, v in bad.items()},
           "cover": {"regime_sheet": cover.get("REGIMEN MACRO"), "sub_weights_sheet": sub_sheet, "sub_weights_gold": sub_gold,
                     "fx_sheet": fx_sheet, "fx_recomputed": summ.get("net_exposed", summ), "fx_line": fx_line, "cash_sheet": cash_sheet, "cash_notes": cash_notes},
           "regime_distribution": {"sheet": dist_sheet, "live_classifier": {k: int(v) for k, v in dist_live.items()}}}
    n_bad = sum(len(v) for v in bad.values()) + len(missing)
    rep["verdict"] = "PASS" if n_bad == 0 and dist_sheet == rep["regime_distribution"]["live_classifier"] and cover.get("REGIMEN MACRO") == regime else "CHECK"
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "b5_report_vs_gold.json").write_text(json.dumps(rep, indent=1, default=str), encoding="utf-8")
    print(json.dumps(rep, indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
