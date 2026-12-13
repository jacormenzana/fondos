# proyecto3/tests/test_srri_unknown_fnd0438.py
# -*- coding: utf-8 -*-
"""FND-0438 audit 1 (2026-12-13): an unknown realised risk class never passes the Defensiva cap as if it were the lowest. Pure (the loader: test_scorer_version_filter_fnd0438_pg.py)."""
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import numpy as np
import pandas as pd
import pytest

from proyecto3.src import fund_scorer as fs
from proyecto3.tests._scoring_fixture import make_scoring_frame

UNKNOWN = "srri desconocido"


def _row(**kw):
    """A row every other Defensiva filter lets through."""
    return pd.Series({"max_dd": -0.02, "return_ann_real": 0.03, "Credit_Quality": "Investment Grade", **kw})


@pytest.mark.parametrize("srri,reason", [(np.nan, UNKNOWN), (None, UNKNOWN), (0.0, UNKNOWN), (1.0, None), (float(fs.MAX_SRRI_DEFENSIVE), None), (float(fs.MAX_SRRI_DEFENSIVE + 1), "srri=")])
def test_defensiva_judges_null_as_unknown(srri, reason):
    got = fs.check_hard_filters(_row(srri_nav=srri), "Defensiva")
    assert got is None if reason is None else got.startswith(reason)


def test_only_the_sub_portfolio_with_the_cap_and_only_a_frame_with_the_column():
    assert fs.check_hard_filters(_row(), "Defensiva") is None                              # a frame that does not carry the metric is not judged
    for sub in set(fs.SUBPORTFOLIO_MAPPING) - {"Defensiva"}:
        assert fs.check_hard_filters(_row(srri_nav=np.nan), sub) is None


def test_scalar_and_vector_forms_agree():
    vals = [np.nan, None, 0, 0.5, 1, 4, 7]
    assert [bool(fs.srri_unknown(v)) for v in vals] == fs.srri_unknown(pd.Series(vals, dtype=object)).tolist() == [True, True, True, True, False, False, False]


def test_the_scorer_excludes_the_fund_and_says_why():
    df = make_scoring_frame()
    natures = fs.SUBPORTFOLIO_MAPPING["Defensiva"]
    res = fs.score_funds_from_df(df, "Expansion", verbose=False)
    d = res[res["subportfolio"] == "Defensiva"].set_index("isin")
    unknown = [i for i in df.index[df["Fund_Nature"].isin(natures) & df["srri_nav"].isna()] if i in d.index]
    assert unknown and not d.loc[unknown, "eligible"].any()
    assert d.loc[unknown, "exclusion_reason"].str.startswith(UNKNOWN).any()


def test_the_crisis_decomposition_applies_the_same_rule():
    src = (_ROOT / "proyecto3" / "src" / "pit_crisis_decompose.py").read_text(encoding="utf-8")
    assert "srri_unknown(" in src
