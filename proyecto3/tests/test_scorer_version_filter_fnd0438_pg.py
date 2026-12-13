# proyecto3/tests/test_scorer_version_filter_fnd0438_pg.py
# -*- coding: utf-8 -*-
"""FND-0438 audit 1 on the real DDL: the P3 scorer and the suspicion panel read only the rows of the last P2 evaluation of each fund and family. Run: python scripts/gov/delivery/run_pg_tests.py -- -k version_filter"""
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import pytest

from proyecto3.src import fund_scorer as fs
from shared import config as cfg
from shared import data_suspect as ds

from proyecto3.tests._model_before_jan2027 import model_before_jan2027  # noqa: E402,F401

pytestmark = pytest.mark.usefixtures("model_before_jan2027")      # this module tests the mechanism on synthetic funds, not the shipped model

NOW, OLD = "20261213", "20261101"
FUNDS = ("ES000000CUR1", "ES000000LFT2", "ES000000FRZ3", "ES000000NST4")      # current, with leftovers, frozen at an old version, without state


@pytest.fixture()
def store(pg_app_conn, monkeypatch):
    for switch in ("FUND_DATA_ELIGIBILITY_ENABLED", "P3_WRONG_DOC_EXCLUSION_ENABLED", "DATA_SUSPECT_ENABLED"):
        monkeypatch.setattr(cfg, switch, False)                              # their own tests cover them; here only the metric reads matter
    c = pg_app_conn
    for isin in FUNDS:
        c.execute("INSERT INTO fund_master (isin, fund_name, fund_nature, heuristic_block, heuristic_core, in_current_universe) VALUES (%s, %s, 'Renta Fija Flexible', 'renta_fija', 1, 1)", (isin, isin))

    def put(isin, metric, horizon, value, version, rf=0, mv="v1"):
        c.execute("INSERT INTO fund_metrics (isin, metric, horizon, value, real_flag, metric_version, calculation_date, source_rows, algorithm_version, batch_id) "
                  "VALUES (%s, %s, %s, %s, %s, %s, current_date, 60, %s, 'b')", (isin, metric, horizon, value, rf, mv, version))

    def token(isin, family, version):
        c.execute("INSERT INTO fund_metric_family_state (isin, metric_version, family, input_hash, family_token, calculated_at) VALUES (%s, 'v1', %s, 'h', %s, current_date)", (isin, family, version))

    for isin, version in zip(FUNDS, (NOW, NOW, OLD, OLD)):
        for metric, rf in (("sharpe", 0), ("max_dd", 0), ("return_ann", 1), ("srri_nav", 0)):
            put(isin, metric, "since_inception", 3.0 if metric == "srri_nav" else (-0.1 if metric == "max_dd" else 0.5), version, rf)
    put(FUNDS[0], "fx_contribution_ann", "since_inception", 0.01, NOW)
    put(FUNDS[1], "fx_contribution_ann", "since_inception", 0.09, OLD)       # it became hedged: P2 evaluated the family and wrote nothing
    put(FUNDS[2], "fx_contribution_ann", "since_inception", 0.02, OLD)
    for isin in FUNDS[:2]:
        for family in ("risk", "fx"):
            token(isin, family, NOW)
    for family in ("risk", "fx"):
        token(FUNDS[2], family, OLD)
    return c


def test_the_scorer_does_not_read_a_leftover_and_says_how_many(store, capsys):
    df = fs.load_fund_metrics_for_scoring(store)
    assert set(FUNDS) <= set(df.index) and (df.loc[list(FUNDS), "sharpe"] == 0.5).all()
    assert df.loc[FUNDS[0], "fx_contribution_ann"] == 0.01 and df.loc[FUNDS[2], "fx_contribution_ann"] == 0.02      # a frozen fund keeps its last evaluation
    assert df["fx_contribution_ann"].isna()[FUNDS[1]]
    assert "1 stored metrics of 1 funds not read" in capsys.readouterr().out


def test_a_null_srri_reaches_the_scorer_as_unknown(store):
    store.execute("UPDATE fund_metrics SET value = NULL WHERE isin = %s AND metric = 'srri_nav'", (FUNDS[0],))
    df = fs.load_fund_metrics_for_scoring(store)
    assert fs.srri_unknown(df.loc[FUNDS[0], "srri_nav"]) and fs.check_hard_filters(df.loc[FUNDS[0]], "Defensiva").startswith("srri desconocido")
    assert not fs.srri_unknown(df.loc[FUNDS[1], "srri_nav"])


def test_the_suspicion_panel_drops_the_same_rows(store):
    panel = ds.load_panel(store)
    fx = panel[panel["metric"].str.startswith("fx_contribution_ann")]
    assert set(fx["isin"]) == {FUNDS[0], FUNDS[2]} and len(panel) == 4 * len(FUNDS) + 2 and list(panel.columns) == list(ds.PANEL_COLUMNS)


def test_without_family_versioning_everything_is_read_as_before(store, monkeypatch):
    monkeypatch.setattr(cfg, "FAMILY_VERSIONING_ENABLED", False)
    assert fs.load_fund_metrics_for_scoring(store).loc[FUNDS[1], "fx_contribution_ann"] == 0.09
