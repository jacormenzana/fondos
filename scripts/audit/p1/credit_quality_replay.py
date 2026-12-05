"""
scripts/audit/p1/credit_quality_replay.py -- FND-0402 plan v3.2 S1: old-vs-new replay of Credit_Quality over the whole fund_master. READ-ONLY.

S1 moves the Credit_Quality chain into one lineage-carrying resolver and must change no value. This replay proves it on the real inputs, comparing the
CODE AT A BASE COMMIT, run as it was (never a hand copy), with the working tree:

  old  derive_credit_quality of `classify_utils.py` at --base (loaded from `git show` under a private module name), then the P14-defaults + BL-B6-HY-KIID
       block of `pipeline.py` at --base, cut from that file between its two marker comments and executed on a record dict, then the INTER-17 value rule;
  new  classify_utils.derive_credit_quality_sourced -> resolve_credit_quality -> INTER-17 on CQ_NOT_APPLICABLE_NATURES (the pair (value, source)).

Inputs per fund: Fund_Name, Family, the stored Fund_Nature and the KIID text (`fund_kiid_metadata.raw_kiid_text`, KIID_Class 1). To reach every branch,
each fund is replayed under EVERY nature of the domain (plus None), and the post-block stage is also fed the priors None / 'No aplica' /
'Investment Grade' (so BL-B6 sees every KIID text). Checks:
  (1) identical value, old vs new, on every (fund, nature, prior) case;
  (2) the pair invariants: value None <=> source None; 'Not Applicable' <=> 'not_applicable'; source in CQ_SOURCES and never 'factsheet' in S1;
  (3) pair census nature x source on each fund's stored nature (informative), and new value vs the stored Credit_Quality (informative: COALESCE history,
      switches flipped since the last pass).

    python scripts/audit/p1/credit_quality_replay.py [--base 826e352] [--out-dir out/audit/fnd0402_credit/replay]

Output: replay.json and replay.md. Exit 0, or 1 when check (1) or (2) fails.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import subprocess
import sys
import tempfile
import textwrap
from collections import Counter
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
for _p in (ROOT, ROOT / "proyecto1"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from core import classify_utils as cu  # noqa: E402

NATURES = ("Renta Variable", "Mixtos", "Estructurado", "Alternativo", "Monetario", "Renta Fija Corto Plazo", "Renta Fija Flexible", "Restantes", None)
OLD_BLOCK_START = "            # Credit_Quality: default para Nature sin detección (P14)\n"
OLD_BLOCK_END = '"(sub-IG mandate in KIID text)",\n                        ))\n'

Q_UNIVERSE = """
    SELECT fm.isin, fm.fund_name, fm.fund_nature, fm.family, fm.credit_quality, fm.in_current_universe, k.raw_kiid_text
    FROM fund_master fm
    LEFT JOIN fund_kiid_metadata k ON k.isin = fm.isin AND k.kiid_class = 1
    ORDER BY fm.isin
"""


def git_show(base: str, path: str) -> str:
    return subprocess.run(["git", "show", f"{base}:{path}"], cwd=ROOT, check=True, capture_output=True, text=True, encoding="utf-8").stdout


def load_old_classify_utils(base: str, tmp: Path):
    """classify_utils.py at `base`, imported under a private name (the module aliases itself only under its two canonical names)."""
    f = tmp / "classify_utils_base.py"
    f.write_text(git_show(base, "proyecto1/core/classify_utils.py"), encoding="utf-8")
    spec = importlib.util.spec_from_file_location("classify_utils_base", f)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def old_post_block(base: str):
    """The P14 + BL-B6 block of pipeline.py at `base`, compiled as a function of (fund_master_record, kiid_text, isin) -> (record, dq_issues)."""
    src = git_show(base, "proyecto1/core/pipeline.py")
    i = src.index(OLD_BLOCK_START)
    j = src.index(OLD_BLOCK_END, i) + len(OLD_BLOCK_END)
    body = textwrap.dedent(src[i:j])
    code = compile("def _old(fund_master_record, kiid_text, isin, _dq_issues, re):\n" + textwrap.indent(body, "    ") + "\n    return fund_master_record\n",
                   f"{base}:pipeline.py[P14+BL-B6]", "exec")
    ns: dict = {}
    exec(code, ns)                                                 # noqa: S102 -- the repository's own code at a named commit
    return ns["_old"], body.count("\n")


def inter17(value, nature, natures):
    return "Not Applicable" if (nature in natures and value is not None and value != "Not Applicable") else value


def replay(rows, old_cu, old_block, hy_token: bool) -> dict:
    mism, bad_pairs = [], []
    cases = 0
    census = Counter()
    vs_stored = Counter()
    moved = []
    old_natures = {"Renta Variable", "Alternativo", "Estructurado"}            # INTER-17 at the base commit (a literal set there)
    for isin, name, stored_nat, family, stored_cq, in_univ, text in rows:
        name_l = (name or "").lower()
        for nat in NATURES:
            d_old = old_cu.derive_credit_quality(nat, name_l, hy_token)
            d_new, s_new = cu.derive_credit_quality_sourced(nat, name_l, hy_token)
            priors = [(d_old, d_new, s_new), (None, None, None), ("No aplica", "No aplica", None), ("Investment Grade", "Investment Grade", "default")]
            for k, (p_old, p_new, ps_new) in enumerate(priors):
                cases += 1
                rec = {"Credit_Quality": p_old, "Fund_Nature": nat, "Family": family, "Fund_Name": name}
                v_old = inter17(old_block(rec, text, isin, [], re)["Credit_Quality"], nat, old_natures)
                v_new, s = cu.resolve_credit_quality(p_new, ps_new, nature=nat, family=family, fund_name=name, kiid_text=text)
                v_new2 = inter17(v_new, nat, cu.CQ_NOT_APPLICABLE_NATURES)
                if v_new2 != v_new:
                    s = "not_applicable"
                if v_old != v_new2:
                    mism.append({"isin": isin, "nature": nat, "prior": k, "old": v_old, "new": v_new2, "source": s})
                ok = ((v_new2 is None) == (s is None)) and ((v_new2 == "Not Applicable") == (s == "not_applicable")) \
                    and (s is None or (s in cu.CQ_SOURCES and s != "factsheet"))
                if not ok and k == 0:                                # priors 1-3 are synthetic stage inputs; the pair contract is on the real chain
                    bad_pairs.append({"isin": isin, "nature": nat, "value": v_new2, "source": s})
                if k == 0 and nat == stored_nat:
                    census[(nat, s)] += 1
                    vs_stored[("same" if v_new2 == stored_cq else "differs")] += 1
                    if v_new2 != stored_cq and in_univ == 1 and len(moved) < 200:
                        moved.append({"isin": isin, "nature": nat, "stored": stored_cq, "replay": v_new2, "source": s})
    return {"cases": cases, "mismatches": mism, "bad_pairs": bad_pairs,
            "census": {f"{n} | {s}": c for (n, s), c in sorted(census.items(), key=lambda kv: (str(kv[0][0]), str(kv[0][1])))},
            "vs_stored": dict(vs_stored), "differs_from_stored_sample": moved}


def render_md(r: dict) -> str:
    L = [f"# Credit_Quality S1 replay (FND-0402), {r['generated']}", "",
         f"Base {r['base']} vs working tree; {r['funds']} funds x {len(NATURES)} natures x 4 priors = {r['cases']} cases; "
         f"FND-0459 token switch {'ON' if r['hy_token'] else 'OFF'} (as configured). Old P14+BL-B6 block: {r['old_block_lines']} lines.", "",
         f"- (1) value mismatches old vs new: **{len(r['mismatches'])}**",
         f"- (2) pair-invariant violations: **{len(r['bad_pairs'])}**",
         f"- verdict: **{'IDENTICAL' if r['ok'] else 'FAIL'}**", "",
         "## Pair census, stored nature x source (all fund_master rows)", "", "| Fund_Nature | source | funds |", "|---|---|---|"]
    L += [f"| {k.split(' | ')[0]} | {k.split(' | ')[1]} | {v} |" for k, v in r["census"].items()]
    L += ["", f"New value vs stored Credit_Quality (informative): {r['vs_stored']}", ""]
    return "\n".join(L) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--base", default="826e352", help="commit with the pre-S1 code (default: the handoff commit of 2026-12-05)")
    ap.add_argument("--out-dir", default=str(ROOT / "out" / "audit" / "fnd0402_credit" / "replay"))
    args = ap.parse_args(argv)
    import shared.config as cfg
    from shared.db import get_connection
    hy_token = bool(getattr(cfg, "CREDIT_QUALITY_HIGHYIELD_TOKEN_ENABLED", False))
    with tempfile.TemporaryDirectory() as td:
        old_cu = load_old_classify_utils(args.base, Path(td))
    old_block, n_lines = old_post_block(args.base)
    conn = get_connection()
    try:
        rows = conn.execute(Q_UNIVERSE).fetchall()
    finally:
        conn.rollback()
        conn.close()
    r = replay([tuple(x) for x in rows], old_cu, old_block, hy_token)
    r.update({"generated": datetime.now().isoformat(timespec="seconds"), "base": args.base, "funds": len(rows), "hy_token": hy_token,
              "old_block_lines": n_lines})
    r["ok"] = not r["mismatches"] and not r["bad_pairs"]
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "replay.json").write_text(json.dumps(r, indent=2, default=str), encoding="utf-8")
    (out / "replay.md").write_text(render_md(r), encoding="utf-8")
    print(render_md(r))
    print(f"written: {out}")
    return 0 if r["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
