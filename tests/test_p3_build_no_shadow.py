# -*- coding: utf-8 -*-
"""--no-shadow on scripts/launch/p3_build_portfolio.py (plan 2026-12-12, item 0.1): a measurement build writes no forward-shadow row.

The R6 reader (scripts/audit/p3/p3_shadow_read.py) takes the LAST shadow row of each calendar month, so a measurement DRAFT built
late in a month would silently replace that month's R6 evidence. Pure tests: the shadow writers are replaced by recorders, no DB."""
import importlib.util
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def bp():
    spec = importlib.util.spec_from_file_location("p3_build_portfolio_under_test", _ROOT / "scripts" / "launch" / "p3_build_portfolio.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def recorded(bp, monkeypatch):
    calls = []
    for name in ("_hysteresis_shadow", "_fee_penalty_shadow", "_baseline_shadow"):
        monkeypatch.setattr(bp, name, lambda *a, _n=name, **k: calls.append(_n))
    return calls


def test_no_shadow_writes_no_shadow_row(bp, recorded, capsys):
    assert bp._run_shadows(None, None, None, "s", None, no_shadow=True) == 0
    assert recorded == []
    assert bp.MEASUREMENT_LINE in capsys.readouterr().out


def test_default_runs_the_three_shadows_in_order(bp, recorded):
    assert bp._run_shadows(None, None, None, "s", None) == 3
    assert recorded == ["_hysteresis_shadow", "_fee_penalty_shadow", "_baseline_shadow"]


def test_parse_args_reads_the_flag_and_keeps_the_positional_scenario(bp):
    kw = bp.parse_args(["--no-shadow", "--dry-run", "cartera_x"])
    assert kw == dict(scenario_id="cartera_x", dry_run=True, allow_stale=False, replace_draft=False, no_shadow=True)
    assert bp.parse_args([])["no_shadow"] is False


def test_main_accepts_no_shadow(bp):
    import inspect
    assert "no_shadow" in inspect.signature(bp.main).parameters
