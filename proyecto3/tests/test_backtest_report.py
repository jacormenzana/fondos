# proyecto3/tests/test_backtest_report.py
# -*- coding: utf-8 -*-
"""3_Backtesting of the monthly report (FND-0469). R-7: no DB, no pipeline imports."""
import re
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

openpyxl = pytest.importorskip("openpyxl")
from proyecto3.src import monthly_report as mr  # noqa: E402


class _NoDb:
    def execute(self, *_a, **_k):
        raise AssertionError("the withdrawn sheet must not query the database")


def test_withdrawn_sheet_states_it_is_invalid_and_prints_no_figures():
    wb = openpyxl.Workbook()
    ws = wb.active
    mr._build_backtesting(ws, _NoDb())
    texts = [str(c.value) for row in ws.iter_rows() for c in row if c.value is not None]
    assert "INVALIDO" in ws["A1"].value
    assert not any(re.search(r"\d+(\.\d+)?\s*(%|pp)", t) for t in texts), texts
