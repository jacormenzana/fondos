# -*- coding: utf-8 -*-
"""FND-0479 A2: the return-free feasibility script (scripts/audit/p3/macro_legs_feasibility.py). Synthetic panels only (R-7)."""
import importlib.util
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

_ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("macro_legs_feasibility", _ROOT / "scripts" / "audit" / "p3" / "macro_legs_feasibility.py")
fz = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fz)


def test_threshold_is_read_from_the_committed_prereg():
    assert fz.prereg_threshold() == pytest.approx(0.05)


def test_threshold_missing_refuses(tmp_path):
    p = tmp_path / "x.md"
    p.write_text("## 4. A2\nno number here\n## 5. Runs\n", encoding="utf-8")
    with pytest.raises(SystemExit):
        fz.prereg_threshold(p)


def test_asof_rows_carries_forward_and_never_looks_ahead():
    panel = pd.DataFrame({"A": [1.0, 2.0]}, index=pd.to_datetime(["2008-03-31", "2008-06-30"]))
    got = fz.asof_rows(panel, pd.to_datetime(["2008-01-31", "2008-03-31", "2008-05-31", "2008-07-31"]))
    assert np.isnan(got["A"].iloc[0])                                          # before the first evaluation date: nothing
    assert got["A"].tolist()[1:] == [1.0, 1.0, 2.0]                            # May uses March, never June


def test_top_change():
    cell = pd.DataFrame({"isin": [f"I{i}" for i in range(12)], "score_final": np.linspace(1.0, 0.45, 12), "eligible": True})
    assert fz.top_change(cell, pd.Series(dtype=float)) == 0.0
    mult = pd.Series({"I0": 0.4, "I1": 0.4})                                   # the top two fall out, I10 and I11 come in
    assert fz.top_change(cell, mult) == pytest.approx(0.2)
    cell.loc[cell["isin"] == "I11", "eligible"] = False
    assert fz.top_change(cell, mult) == pytest.approx(0.1)                     # only I10 can come in


def _scores(regime: str, n: int = 60) -> pd.DataFrame:
    rng = np.random.default_rng(3)
    return pd.DataFrame({"as_of": pd.Timestamp("2008-10-31"), "regime": regime, "isin": [f"X{i:03d}" for i in range(n)],
                         "fund_nature": "Renta Variable", "fund_family_id": [f"F{i}" for i in range(n)], "subportfolio": "Dinamica",
                         "score_final": rng.uniform(0, 1, n), "eligible": True})


def _panels(isins):
    rng = np.random.default_rng(4)
    idx = pd.to_datetime(["2008-09-30"])
    betas = {s: pd.DataFrame([rng.normal(0, 1e-3, len(isins))], index=idx, columns=isins) for s in fz.SIGNALS}
    vol = pd.DataFrame([rng.uniform(0.05, 0.25, len(isins))], index=idx, columns=isins)
    return betas, vol


def test_run_judges_each_family_on_its_own_months():
    s = _scores("Crisis_Financiera")
    betas, vol = _panels(s["isin"].tolist())
    top3 = s.sort_values("score_final", ascending=False)["isin"].head(3).tolist()
    betas["beta_spread_hy"].loc[:, top3] = -1.0                                # planted: the three best scores carry the HY malus
    res = fz.run(s, betas, vol, 0.05)
    v = res["verdict"]
    assert v["crisis"]["months"] == 1 and v["inflation"]["months"] == 0
    assert v["crisis"]["mean_top_n_change"] > 0 and v["inflation"]["passes"] is False
    assert set(res["cells"]["family"]) == {"crisis"}


def test_run_regime_outside_both_families_writes_nothing():
    s = _scores("Expansion")
    betas, vol = _panels(s["isin"].tolist())
    res = fz.run(s, betas, vol, 0.05)
    assert res["cells"].empty and all(not v["passes"] for v in res["verdict"].values())
