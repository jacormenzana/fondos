# proyecto3/tests/test_c6_haircut.py
# -*- coding: utf-8 -*-
"""FND-0499: the pure rules of scripts/audit/p3/c6_haircut.py, the C6 survivorship haircut of D5 (PREREG.md, FND-0499 log 3866). R-7: no database and
none of the git-ignored frozen inputs; the script is loaded by path. Covered: the synthetic self-test (known gaps recovered), the cap of 3 x rate, the
zero floor, the rule that a favourable shared gap never lowers the haircut, the two-nature sub-fund, the refusal when an input hash differs, and the
evidence-folder default that the --full figures were re-derived with (logged SHA-256 unchanged)."""
import hashlib
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import pandas as pd
import pytest

spec = importlib.util.spec_from_file_location("c6_haircut", _ROOT / "scripts" / "audit" / "p3" / "c6_haircut.py")
c6 = importlib.util.module_from_spec(spec)
sys.modules["c6_haircut"] = c6
spec.loader.exec_module(c6)

RV, MX, FF, AL = c6.RV, c6.MX, c6.FF, c6.AL
W = {RV: .5, MX: .3, FF: .1, AL: .1}
LAM = {RV: .01, MX: .02, FF: .03, AL: .5}


def test_the_synthetic_self_test_recovers_the_known_gaps(capsys):
    c6.self_test()
    assert "SELF-TEST OK" in capsys.readouterr().out


def test_the_closure_share_is_three_times_the_rate_capped_at_one():
    assert c6.share(0.0) == 0.0
    assert c6.share(0.1) == pytest.approx(0.3)
    assert c6.share(1 / 3) == pytest.approx(1.0)
    assert c6.share(0.5) == 1.0 and c6.share(2.0) == 1.0


def test_the_literal_haircut_adds_equity_and_the_shared_gap():
    got = c6.haircut_literal(W, LAM, .001, .05, .2, .04)
    eq = .5 * (.03 * .05 + .003 * .2)
    rest = (.3 * .06 + .1 * .09 + .1 * 1.0) * .04                                            # Alternativo: 3 x 0.5 is capped at 1
    assert got == pytest.approx(eq + rest, abs=1e-15)


def test_a_favourable_shared_gap_never_lowers_the_haircut():
    eq = .5 * (.03 * .05 + .003 * .2)
    assert c6.haircut_literal(W, LAM, .001, .05, .2, -.04) == pytest.approx(eq, abs=1e-15)
    assert c6.haircut_literal(W, LAM, .001, .05, .2, -.04) >= c6.haircut_literal(W, LAM, .001, .05, .2, 0.0) - 1e-15


def test_the_haircut_is_floored_at_zero_and_raw_only_without_the_floor():
    assert c6.haircut_literal(W, LAM, .001, -.05, 0.0, -.04) == 0.0
    assert c6.haircut_literal(W, LAM, .001, -.05, 0.0, -.04, floor=False) < 0.0
    assert c6.haircut_buyable(W, LAM, -.01) == 0.0
    assert c6.haircut_buyable(W, LAM, -.01, floor=False) < 0.0
    assert c6.haircut_buyable(W, {**LAM, MX: 0.0}, .01) == pytest.approx((.5 * .03 + .1 * .09 + .1 * 1.0) * .01)   # a nature with no closure adds nothing


def test_a_sub_fund_with_classes_in_two_natures_is_one_vote_averaged_over_both():
    rows = [{"isin": "A1", "fund": "F", "nat": MX, "sf": "s1", "months": 36, "ret": .01, "dd": -.10, "surv_ret": .03, "surv_dd": -.08, "n_surv": 5, "end": "2026-05-31"},
            {"isin": "A2", "fund": "F", "nat": FF, "sf": "s1", "months": 36, "ret": .02, "dd": -.06, "surv_ret": .02, "surv_dd": -.05, "n_surv": 7, "end": "2026-05-31"},
            {"isin": "B1", "fund": "G", "nat": MX, "sf": "s2", "months": 24, "ret": .00, "dd": -.12, "surv_ret": .01, "surv_dd": -.09, "n_surv": 5, "end": "2026-04-30"}]
    by_nature = c6.unit_rows(pd.DataFrame(rows), True)
    assert len(by_nature) == 3
    u = c6.unit_rows(pd.DataFrame(rows), False).set_index("sf")
    assert len(u) == 2 and u.loc["s1", "nat"] == "+".join(sorted((MX, FF)))
    assert u.loc["s1", "loss_ret"] == pytest.approx(((.03 - .01) + (.02 - .02)) / 2)
    assert u.loc["s1", "loss_dd"] == pytest.approx(((-.08 + .10) + (-.05 + .06)) / 2)
    assert u.loc["s2", "loss_ret"] == pytest.approx(.01)


def test_an_input_whose_hash_differs_from_the_manifest_is_refused(tmp_path, monkeypatch):
    inputs = tmp_path / "inputs"
    inputs.mkdir()
    (inputs / "fund_map.csv").write_text("isin\nX\n", encoding="utf-8")
    good = hashlib.sha256((inputs / "fund_map.csv").read_bytes()).hexdigest()
    (inputs / "manifest.json").write_text(json.dumps({"fund_map.csv": "0" * 64}), encoding="utf-8")
    monkeypatch.setattr(c6, "EVIDENCE", tmp_path)
    with pytest.raises(SystemExit, match="INPUT CHECK FAILED: hash of fund_map.csv"):
        c6.load_inputs()
    assert good != "0" * 64


def test_the_evidence_folder_defaults_to_the_logged_one_and_the_root_is_the_repository():
    assert c6.ROOT == _ROOT and (c6.ROOT / "AGENTS.md").exists()
    assert c6.EVIDENCE == _ROOT / "out" / "audit" / "fnd0499_c6"
    assert c6.RESULTS == c6.EVIDENCE / "results"


def test_the_command_line_names_both_folder_options():
    r = subprocess.run([sys.executable, "-X", "utf8", str(_ROOT / "scripts" / "audit" / "p3" / "c6_haircut.py"), "--help"],
                       cwd=_ROOT, capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert r.returncode == 0, r.stderr[-400:]
    assert "--evidence-dir" in r.stdout and "--results-dir" in r.stdout
