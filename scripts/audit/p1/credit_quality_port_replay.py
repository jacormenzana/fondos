#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
credit_quality_port_replay.py -- FND-0482 S3: identity replay of the Credit_Quality factsheet tier ported onto the evidence framework. READ-ONLY.

The port moves the credit edition measure (shared/credit_breakdown.edition_measures), its loader (credit_breakdown.load_latest) and the month age
(classify_utils._cq_months_old) onto shared/factsheet_evidence (measures.measure_edition, store.load_editions, measures.months_old) and must change no
value. This replay compares the CODE AT A BASE COMMIT (loaded from `git show` under private module names, never a hand copy) with the working tree:

  (1) edition measures: every key of every live credit edition, old loader + old measure vs new loader + new measure (exact equality, floats included);
  (2) the tier, switch ON: resolve_credit_quality_factsheet old vs new on every fund with an edition, under every nature of the tier's thresholds plus one
      without (structural rule), every S1 pair of the domain and every stored pair (including the retention memory 'factsheet'), today = the run date;
  (3) the tier, switch OFF: pipeline._credit_factsheet_context returns None (nothing read), so the S1 chain is untouched by construction.

    python scripts/audit/p1/credit_quality_port_replay.py --base <sha before the port>

Exit 0 when (1) and (2) have 0 differences, 1 otherwise.
"""
from __future__ import annotations

import argparse
import importlib.util
import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
for _p in (ROOT, ROOT / "proyecto1"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

RC_OK, RC_DIFF = 0, 1


def _load(base: str, path: str, name: str, tmp: Path):
    src = subprocess.run(["git", "show", f"{base}:{path}"], cwd=ROOT, check=True, capture_output=True, text=True, encoding="utf-8").stdout
    f = tmp / f"{name}.py"
    f.write_text(src, encoding="utf-8")
    spec = importlib.util.spec_from_file_location(name, f)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", required=True, help="the commit with the pre-port code")
    args = ap.parse_args(argv)

    from shared.env_guard import require_db_driver
    require_db_driver()
    from shared.db import get_connection
    from shared import config as cfg
    from shared import credit_breakdown as new_cb
    from core import classify_utils as new_cu

    band = dict(min_weight=cfg.CQ_EDITION_MIN_WEIGHT_PCT, sum_min=cfg.CQ_EDITION_SUM_MIN_PCT, sum_max=cfg.CQ_EDITION_SUM_MAX_PCT)
    params = new_cb.factsheet_params()
    today = date.today()
    with tempfile.TemporaryDirectory() as tmp:
        old_cb = _load(args.base, "shared/credit_breakdown.py", "credit_breakdown_base", Path(tmp))
        old_cu = _load(args.base, "proyecto1/core/classify_utils.py", "classify_utils_base", Path(tmp))
        conn = get_connection()
        try:
            old_m = old_cb.load_latest(conn, None, **band)
            new_m = new_cb.load_latest(conn, None, **band)
            conn.rollback()
        finally:
            conn.close()

    d1 = sorted(i for i in set(old_m) | set(new_m) if old_m.get(i) != new_m.get(i))
    print(f"(1) edition measures: {len(old_m)} old / {len(new_m)} new editions, {len(d1)} differ" + (f": {d1[:20]}" if d1 else ""))

    natures = list(params["t_hy"]) + ["Renta Variable"]
    s1_pairs = [("Investment Grade", "default"), ("Investment Grade", "name"), ("Mixed", "name"), ("Mixed", "kiid"), ("High Yield", "name"),
                ("High Yield", "kiid"), ("Not Applicable", "not_applicable"), (None, None)]
    stored = [(None, None), ("High Yield", "factsheet"), ("Investment Grade", "factsheet"), ("Mixed", "factsheet"), ("Investment Grade", "default")]
    n = d2 = 0
    sample = []
    for isin, ed in new_m.items():
        for nature in natures:
            for v, s in s1_pairs:
                for sv, ss in stored:
                    for e in (ed, None):
                        kw = dict(nature=nature, edition=e, stored_value=sv, stored_source=ss, today=today, params=params)
                        a = old_cu.resolve_credit_quality_factsheet(v, s, **kw)
                        b = new_cu.resolve_credit_quality_factsheet(v, s, **kw)
                        n += 1
                        if a != b:
                            d2 += 1
                            if len(sample) < 10:
                                sample.append((isin, nature, v, s, sv, ss, a, b))
    print(f"(2) tier ON: {n} cases over {len(new_m)} editions, {d2} differ")
    for x in sample:
        print("    ", x)
    print("(3) tier OFF: CREDIT_QUALITY_FACTSHEET_ENABLED =", cfg.CREDIT_QUALITY_FACTSHEET_ENABLED,
          "-> pipeline._credit_factsheet_context returns None before any read (tests: test_credit_quality_factsheet_fnd0402)")
    return RC_OK if not d1 and not d2 else RC_DIFF


if __name__ == "__main__":
    sys.exit(main())
