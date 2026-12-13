"""The P3 model the owner ordered for the January 2027 build (2026-12-13; doc/decisiones/D5_STOP_REDESIGN.md section 6): the four switches and the manager rule as shipped,
and that the pieces a run needs under them are refused when missing instead of being skipped. No DB (R-7)."""
import numpy as np
import pandas as pd
import pytest

from proyecto3.src import manager_rule as mr
from proyecto3.src.portfolio_engine import DEFAULT_CONSTRAINTS, select_within_exposure
from shared import config as cfg


def test_the_four_switches_are_on_and_the_manager_rule_is_fifteen_percent_per_house():
    assert cfg.P3_CLASS_ACCESS_ENABLED is True
    assert cfg.P3_FEE_AWARE_CLASS_ENABLED is True
    assert cfg.P3_EXIT_TERMS_ENABLED is True
    assert cfg.CREDIT_QUALITY_FACTSHEET_ENABLED is True
    assert cfg.P3_MANAGER_RULE == "weight:0.15" == DEFAULT_CONSTRAINTS.manager_rule
    assert not mr.parse(cfg.P3_MANAGER_RULE).legacy


def test_the_levers_that_were_not_ordered_stay_off():
    for name in ("P3_L4_FEE_PENALTY_ENABLED", "PORTFOLIO_HYSTERESIS_ENABLED", "P3_L1_PEER_FILTER_ENABLED", "P3_L2_OVEREXTENSION_ENABLED", "P3_L3_RECOVERY_MODULATION_ENABLED",
                 "P3_L5_NATURE_SCALE_ENABLED", "P3_L6_CHASE_CONTROL_ENABLED"):
        assert getattr(cfg, name) is False, name


def test_a_selection_without_the_sub_portfolio_weight_or_the_duplicate_map_is_refused_not_skipped():
    from proyecto3.src.pit_backtest import build_weights
    pool = pd.DataFrame([{"isin": "A", "score_total": 0.9, "fund_name": "A", "fund_nature": "Mixtos", "management_company": "H", "fund_family_id": "F"}])
    with pytest.raises(ValueError, match="sub_weight"):
        select_within_exposure(pool, DEFAULT_CONSTRAINTS)
    with pytest.raises(ValueError, match="duplicate map"):
        build_weights(pd.DataFrame(columns=["as_of", "isin"]), pd.DataFrame(), pd.DataFrame(), pd.DatetimeIndex([]))


def test_a_pit_run_without_the_fees_frame_is_refused_not_skipped(tmp_path):
    from proyecto3.src.pit_cache import ParquetCache
    from proyecto3.src.pit_run import PitInputs, compute_pit_scores
    at = pd.date_range("2010-01-31", periods=48, freq="ME")
    nav = pd.DataFrame({"A": np.linspace(100.0, 140.0, 48)}, index=at)
    inputs = PitInputs(nav=nav, attrs=pd.DataFrame({"Fund_Nature": ["Mixtos"]}, index=["A"]), ipc=None, rate=None)
    with pytest.raises(ValueError, match="fees"):
        compute_pit_scores(inputs, at[-1:], pd.Series("Expansion", index=at), ParquetCache(tmp_path, enabled=False))
