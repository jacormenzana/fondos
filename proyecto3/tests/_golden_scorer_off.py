# proyecto3/tests/_golden_scorer_off.py
# -*- coding: utf-8 -*-
"""Golden of the scorer with the FND-0479 macro legs OFF (not a test module: leading underscore).

The golden file was written by THIS module from the code BEFORE the macro legs were wired into the scorer (commit 1e6ce32), so the test
test_macro_legs_scorer_fnd0479.py proves that an OFF scorer is byte-identical to the scorer that existed before. Per regime it pins the
sha256 of the canonical CSV of `score_funds_from_df(make_scoring_frame(), regime)` (every column, the detail dict as sorted JSON) and the
exact list of `scoring_metric_requests(regime)`.

A DELIBERATE later change of the scorer (another switch, a new metric) changes the golden: regenerate it in the same commit, saying why:
    C:\\Users\\jacor\\.conda\\envs\\des\\python.exe proyecto3/tests/_golden_scorer_off.py
"""

import hashlib
import json
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

GOLDEN = Path(__file__).with_name("golden_scorer_off_fnd0479.json")
REGIMES = ["Crisis_Financiera", "Shock_Energetico", "Estanflacion", "Recalentamiento", "Recalentamiento_Tardio", "Contraccion", "Expansion"]


def canonical_csv(res) -> str:
    """Every column of a scorer result, the nested detail as sorted JSON, rows in their order: the bytes the golden hashes."""
    out = res.copy()
    if "detail" in out.columns:
        out["detail"] = [json.dumps(d, sort_keys=True, default=str) for d in out["detail"]]
    return out.to_csv(index=False, float_format="%.12g", lineterminator="\n")


def snapshot() -> dict:
    from proyecto3.src import fund_scorer as fs
    from proyecto3.tests._scoring_fixture import make_scoring_frame
    out = {"requests": {"None": [list(t) for t in fs.scoring_metric_requests(None)]}, "scores": {}}
    for regime in REGIMES:
        res = fs.score_funds_from_df(make_scoring_frame(), regime, verbose=False)
        out["scores"][regime] = {"rows": int(len(res)), "sha256": hashlib.sha256(canonical_csv(res).encode("utf-8")).hexdigest()}
        out["requests"][regime] = [list(t) for t in fs.scoring_metric_requests(regime)]
    return out


if __name__ == "__main__":
    GOLDEN.write_text(json.dumps(snapshot(), indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(f"written {GOLDEN}")
