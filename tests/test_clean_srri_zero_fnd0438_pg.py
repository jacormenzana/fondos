# tests/test_clean_srri_zero_fnd0438_pg.py
# -*- coding: utf-8 -*-
"""FND-0438 audit 1: the one-shot cleanup on the real DDL (scripts/mig/fondos/clean_srri_zero_and_leftover_rows.py). Run: python scripts/gov/delivery/run_pg_tests.py -- -k clean_srri"""
import csv
import importlib.util
import sys
from pathlib import Path

import pandas as pd
import pytest

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from shared.metric_run_version import current_mask, load_run_tokens  # noqa: E402

_spec = importlib.util.spec_from_file_location("clean_srri_zero", _ROOT / "scripts" / "mig" / "fondos" / "clean_srri_zero_and_leftover_rows.py")
mig = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mig)

A, FROZEN, NOSTATE = "ES0000000001", "ES0000000002", "ES0000000003"
VERSIONS = ("20261213", "20261213.20261019", "20261214", "20261212", "20261101.20261019", "PRE_V26_UNKNOWN", None)


@pytest.fixture()
def store(pg_app_conn):
    c = pg_app_conn
    for isin in (A, FROZEN, NOSTATE):
        c.execute("INSERT INTO fund_master (isin, fund_name, fund_nature, heuristic_block, heuristic_core, in_current_universe) VALUES (%s, %s, 'Mixtos', 'mixtos', 1, %s)", (isin, isin, int(isin == A)))

    def put(isin, metric, value, version, horizon="since_inception"):
        c.execute("INSERT INTO fund_metrics (isin, metric, horizon, value, real_flag, calculation_date, algorithm_version, batch_id) VALUES (%s, %s, %s, %s, 0, current_date, %s, 'b')",
                  (isin, metric, horizon, value, version))

    for k, v in enumerate(VERSIONS):
        for isin in (A, FROZEN, NOSTATE):
            put(isin, "sharpe", 1.0, v, f"h{k}")                              # token 20261213.20261019
            put(isin, "momentum_1y", 0.1, v, f"h{k}")                         # token 20261213
            put(isin, "not_registered", 1.0, v, f"h{k}")
    put(A, "srri_nav", 0, "20261213.20261019")
    put(A, "srri_nav", 4, "20261213.20261019", "rolling_3y")
    put(NOSTATE, "srri_nav", 0, "20261001")
    put(A, "return_ann_estanflacion", -2.1, "PRE_V26_UNKNOWN")
    put(A, "beta_oil", 0.2, "20261001")
    for isin, risk, rest in ((A, "20261213.20261019", "20261213"), (FROZEN, "20251101", "20251101")):
        for family, token in (("risk", risk), ("momentum", rest), ("regime", rest), ("macro", rest)):
            c.execute("INSERT INTO fund_metric_family_state (isin, metric_version, family, input_hash, family_token, calculated_at) VALUES (%s, 'v1', %s, 'h', %s, current_date)", (isin, family, token))
    return c


def _rows(c):
    return pd.DataFrame([tuple(r) for r in c.execute("SELECT isin, metric, horizon, value, algorithm_version FROM fund_metrics ORDER BY 1, 2, 3").fetchall()],
                        columns=["isin", "metric", "horizon", "value", "algorithm_version"])


def test_the_sql_takes_exactly_the_rows_the_readers_do_not_read(store):
    before = _rows(store)
    current = current_mask(before, load_run_tokens(store))
    params = mig.parameters(store)
    plan = mig.plan(store, params)
    assert plan["leftover_rows"]["rows"] == int((~current).sum()) and plan["srri_zero"] == {"rows": 2, "funds": 2, "rows_in_universe": 1, "funds_in_universe": 1}
    assert plan["  impossible returns"]["rows"] == 1 and plan["impossible, NOT taken"]["rows"] == 0
    done = mig.apply(store, params)
    assert done == {"srri_zero": 2, "leftover_rows": int((~current).sum())}
    after, expected = _rows(store), before[current].reset_index(drop=True)
    assert after[["isin", "metric", "horizon"]].equals(expected[["isin", "metric", "horizon"]])


def test_what_is_never_touched_and_a_second_run_changes_nothing(store):
    params = mig.parameters(store)
    mig.apply(store, params)
    df = _rows(store)
    n = lambda isin, metric: len(df[(df["isin"] == isin) & (df["metric"] == metric)])      # noqa: E731
    assert n(NOSTATE, "sharpe") == n(A, "not_registered") == len(VERSIONS)                  # no state, or not in the registry: not judged
    assert n(FROZEN, "momentum_1y") == len(VERSIONS) - 2                                    # only its unversioned rows are older than its own last evaluation
    assert n(A, "sharpe") == 2 and n(A, "momentum_1y") == 3 and n(A, "beta_oil") == 0 and n(A, "return_ann_estanflacion") == 0
    srri = df[df["metric"] == "srri_nav"]
    assert len(srri) == 3 and srri["value"].isna().sum() == 2 and 4 in set(srri["value"])   # NULL, the row stays
    assert all(v["rows"] == 0 for v in mig.plan(store, params).values())
    assert mig.apply(store, params) == {"srri_zero": 0, "leftover_rows": 0}


def test_the_copy_holds_every_affected_row_and_the_statements_are_complete(store, tmp_path):
    params = mig.parameters(store)
    plan = mig.plan(store, params)
    n = mig.export(store, params, tmp_path / "out" / "copy.csv")
    rows = list(csv.DictReader(open(tmp_path / "out" / "copy.csv", encoding="utf-8")))
    assert n == len(rows) == plan["srri_zero"]["rows"] + plan["leftover_rows"]["rows"] and {r["step"] for r in rows} == {"srri_zero", "leftover_rows"}
    sql = mig.statements(store, params)
    assert "%(" not in sql and sql.count("DELETE FROM") == 1 and sql.count("UPDATE ") == 1 and "beta_oil" in sql and "not_registered" not in sql
