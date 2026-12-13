# proyecto1/tests/test_statistical_audit_main_persist_pg.py
# -*- coding: utf-8 -*-
"""FND-0467 on the hermetic Postgres container (python scripts/gov/delivery/run_pg_tests.py): `run_statistical_audit.main()` with --persist, end to end,
for both domains. The persisted run is what the P3 promotion gate reads, and nothing else exercised main()'s own sequence (read, classify, persist,
header). Every table is a copy of the production DDL (LIKE ... INCLUDING ALL) in a throwaway schema that is the only entry of the search_path, with
production transaction semantics (autocommit off). The seed is small and complete: a FULL run over it must not be INCOMPLETE."""
from __future__ import annotations

import datetime as dt
import importlib.util
import os
import sys

import pytest

_ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

_spec = importlib.util.spec_from_file_location("run_statistical_audit_e2e", os.path.join(_ROOT, "scripts", "audit", "stat", "run_statistical_audit.py"))
runner = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = runner
_spec.loader.exec_module(runner)

_TABLES = (
    "fund_master", "fund_cost_schedule", "fund_kiid_metadata", "fund_nav_monthly", "series_inflation", "series_macro", "db_document_catalogue",
    "fund_metrics", "fund_metric_timeseries", "fund_metric_alerts", "fund_metric_state", "fund_metric_family_state", "nav_sources", "p2_pipeline_log", "ingestion_log",
    "audit_statistic", "audit_finding", "audit_finding_isin", "audit_run", "audit_accepted_finding", "audit_exception_event",
)
_AUDIT_TABLES = ("audit_statistic", "audit_finding", "audit_finding_isin", "audit_run")

ISINS = [f"LU00000000{i:02d}" for i in range(1, 9)]
DEFECT_ISIN = ISINS[0]
WINDOWS = ("rolling_1y", "rolling_2y", "rolling_3y", "rolling_5y", "rolling_10y")
TS_METRICS = ("vol_ann", "max_dd", "return_ann", "sharpe", "sortino")
VERSION = "E2E"
BATCH = "b-e2e"
CALC_DATE = dt.date(2026, 11, 1)

# the raw metrics the p2 invariants read (the other identifiers are columns the runner derives) plus the ones Block 6 needs
_VALUES = {
    "return_ann": 0.05, "vol_ann": 0.10, "max_dd": -0.20, "sharpe": 0.40, "sortino": 0.60, "upside_capture": 0.95, "downside_capture": 0.80,
    "capture_ratio": 1.19, "pct_positive_months": 0.58, "pct_negative_months": 0.42, "short_max_drawdown": -0.05, "srri_nav": 4.0,
    "srri_volatility": 0.10, "macro_r2": 0.30, "beta_oil": 0.10,
    **{f"n_obs_{r}": 12.0 for r in ("contraccion", "crisis_financiera", "estanflacion", "expansion", "recalentamiento", "recalentamiento_tardio",
                                    "shock_energetico")},
}


class _KeepOpen:
    """main() closes its connection; the session connection of the test suite must stay open."""

    def __init__(self, conn):
        object.__setattr__(self, "_conn", conn)

    def __getattr__(self, name):
        return getattr(self._conn, name)

    def __setattr__(self, name, value):
        setattr(self._conn, name, value)

    def close(self):
        pass


def _month_ends(first_year: int, last: dt.date) -> list:
    out, year, month = [], first_year, 1
    while True:
        nxt = dt.date(year + (month == 12), month % 12 + 1, 1)
        end = nxt - dt.timedelta(days=1)
        if end > last:
            return out
        out.append(end)
        year, month = nxt.year, nxt.month


def _insert(conn, table: str, rows: list) -> None:
    """Insert `rows` (dicts with the same keys); a NOT NULL column without a default that the rows do not name gets a filler of its type."""
    if not rows:
        return
    required = conn.execute(
        "SELECT column_name, data_type FROM information_schema.columns WHERE table_schema = current_schema() AND table_name = %s "
        "AND is_nullable = 'NO' AND column_default IS NULL AND is_identity = 'NO'", (table,)).fetchall()
    filler = {"integer": 0, "bigint": 0, "smallint": 0, "double precision": 0.0, "boolean": False, "date": CALC_DATE,
              "timestamp with time zone": dt.datetime(2026, 11, 1), "timestamp without time zone": dt.datetime(2026, 11, 1), "jsonb": "{}"}
    extra = {name: filler.get(kind, "x") for name, kind in required if name not in rows[0]}
    columns = list(rows[0]) + list(extra)
    sql = f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({', '.join(['%s'] * len(columns))})"
    conn.cursor().executemany(sql, [[{**row, **extra}[c] for c in columns] for row in rows])


def _seed(conn) -> None:
    _insert(conn, "fund_master", [{
        "isin": isin, "fund_name": f"Fund {n}", "fund_nature": "Renta Variable", "in_current_universe": 1, "fund_currency": "EUR",
        "ongoing_charge_recurrent": 0.0140 + n * 0.0001, "entry_fee_pct": 0.0, "exit_fee_pct": 0.0, "entry_fee_pct_max": 0.0, "exit_fee_pct_max": 0.0,
        "management_fee_pct": 1.20 + n * 0.01, "transaction_cost_pct": 0.20, "performance_fee_pct": 0.0, "performance_fee_basis": None,
        "aci_1y": 1.70 + n * 0.01, "aci_rhp": 1.70 + n * 0.01, "cost_rhp_years": 5,
    } for n, isin in enumerate(ISINS)])
    _insert(conn, "fund_cost_schedule", [{
        "isin": isin, "horizon_years": years, "is_rhp": int(years == 5), "total_costs_eur": 170.0 * years + n, "total_costs_pct": 1.70 * years + n / 100.0,
        "annual_impact_pct": 1.70 + n * 0.01,
        "source": "PRIIPS_COSTS_OVER_TIME",
    } for n, isin in enumerate(ISINS) for years in (1, 5)])
    # the one planted COST defect: a second RHP row (SCHEDULE_MULTIPLE_RHP_ROWS, hard), so the run is FAIL and names its fund
    conn.execute("UPDATE fund_cost_schedule SET is_rhp = 1 WHERE isin = %s", (DEFECT_ISIN,))

    months = _month_ends(2012, dt.date(2026, 10, 31))
    _insert(conn, "fund_nav_monthly", [{"isin": isin, "date": d, "nav": 100.0 * (1.004 + n * 0.0001) ** i * (1.0 + 0.01 * ((i % 3) - 1))}
                                       for n, isin in enumerate(ISINS) for i, d in enumerate(months)])
    _insert(conn, "series_inflation", [{"date": d, "geography": "ES", "ipc_index": 100.0 * 1.002 ** i} for i, d in enumerate(_month_ends(2011, dt.date(2026, 10, 31)))])

    rows = []
    for n, isin in enumerate(ISINS):
        bump = n * 0.001
        for horizon in ("since_inception",) + WINDOWS:
            for metric, value in _VALUES.items():
                if horizon != "since_inception" and metric not in TS_METRICS:
                    continue
                v = value + bump if not metric.startswith(("n_obs_", "srri_nav")) else value
                rows.append((isin, metric, horizon, 0, v))
                if metric == "return_ann":
                    rows.append((isin, metric, horizon, 1, v - 0.02))
                elif metric in TS_METRICS:
                    rows.append((isin, metric, horizon, 1, v - 0.005))
    _insert(conn, "fund_metrics", [{"isin": i, "metric": m, "horizon": h, "real_flag": r, "value": v, "metric_version": "v1", "calculation_date": CALC_DATE,
                                    "algorithm_version": VERSION, "batch_id": BATCH, "source_rows": 120} for i, m, h, r, v in rows])
    latest = {(i, m, h, r): v for i, m, h, r, v in rows}
    # the one planted P2 defect: a positive since_inception drawdown (MAX_DD_RANGE, hard); the rolling windows stay consistent with the timeseries
    conn.execute("UPDATE fund_metrics SET value = 0.5 WHERE isin = %s AND metric = 'max_dd' AND horizon = 'since_inception'", (DEFECT_ISIN,))
    _insert(conn, "fund_metric_timeseries", [{
        "isin": isin, "metric": metric, "window_label": window, "date": d, "value_nominal": latest[(isin, metric, window, 0)],
        "value_real": latest[(isin, metric, window, 1)], "has_real": True, "source_rows": 120, "algorithm_version": VERSION, "batch_id": BATCH,
    } for isin in ISINS for metric in TS_METRICS for window in WINDOWS for d in months[-3:]])
    _insert(conn, "db_document_catalogue", [{"harvest_ts": dt.datetime(2026, 11, 1), "cod_db": "x", "href": "x"}])


@pytest.fixture()
def audit_db(pg_session_conn, pg_conn_module_schema):
    conn, schema = pg_session_conn, pg_conn_module_schema
    found = dict(conn.execute(
        "SELECT table_name, table_schema FROM information_schema.tables WHERE table_schema IN ('bronze', 'silver', 'gold', 'control') "
        "AND table_name = ANY(%s)", (list(_TABLES),)).fetchall())
    for table in _TABLES:
        assert table in found, f"{table} is not in the hermetic DDL"
        conn.execute(f"CREATE TABLE {schema}.{table} (LIKE {found[table]}.{table} INCLUDING ALL)")
    view = conn.execute("SELECT pg_get_viewdef('gold.v_fund_metric_timeseries_long'::regclass, true)").fetchone()[0]
    conn.execute(f"SET search_path = {schema}")
    conn.execute(f"CREATE VIEW v_fund_metric_timeseries_long AS {view.replace('gold.', schema + '.')}")
    _seed(conn)
    conn.commit()
    conn.autocommit = False
    try:
        yield conn
    finally:
        conn.rollback()
        conn.autocommit = True


def _run_main(monkeypatch, conn, domain: str, run_id: str) -> int:
    monkeypatch.setattr(runner, "get_connection", lambda *a, **k: _KeepOpen(conn))
    monkeypatch.setattr(sys, "argv", ["run_statistical_audit.py", "--domain", domain, "--persist", "--run-id", run_id])
    return runner.main()


def _stored(conn, run_id: str) -> dict:
    return {t: conn.execute(f"SELECT count(*) FROM {t} WHERE run_id = %s", (run_id,)).fetchone()[0] for t in _AUDIT_TABLES}


@pytest.mark.parametrize("domain, stored_domain, planted_rule", [("costs", "cost_attributes", "SCHEDULE_MULTIPLE_RHP_ROWS"), ("p2", "p2_metrics", "MAX_DD_RANGE")])
def test_main_persists_a_full_complete_run_and_a_rerun_replaces_it(monkeypatch, capsys, audit_db, domain, stored_domain, planted_rule):
    run_id = f"e2e_{domain}"
    assert _run_main(monkeypatch, audit_db, domain, run_id) == 0
    out = capsys.readouterr().out

    header = audit_db.execute("SELECT domain, scope, status, universe_size FROM audit_run WHERE run_id = %s", (run_id,)).fetchall()
    assert len(header) == 1
    assert tuple(header[0])[:2] == (stored_domain, "FULL")
    assert header[0][2] == "FAIL", out                              # complete (never INCOMPLETE) and the planted hard defect decides it
    assert header[0][3] == len(ISINS)

    first = _stored(audit_db, run_id)
    assert first["audit_statistic"] > 0 and first["audit_finding"] > 0 and first["audit_run"] == 1
    named = audit_db.execute("SELECT isin FROM audit_finding_isin WHERE run_id = %s AND rule_id = %s", (run_id, planted_rule)).fetchall()
    assert [r[0] for r in named] == [DEFECT_ISIN]
    assert f"Run header: control.audit_run FULL/{header[0][2]}" in out

    assert _run_main(monkeypatch, audit_db, domain, run_id) == 0
    assert _stored(audit_db, run_id) == first                       # the same run id replaces its rows, it never adds to them


def test_the_p2_audit_counts_a_leftover_row_and_does_not_judge_it(audit_db):
    """FND-0438 audit 1: a row older than the last evaluation of its fund and family is what rule c2 of the P2 gate reports; here it would be a hard finding on a number P2 no longer publishes."""
    isin = ISINS[1]
    audit_db.execute("UPDATE fund_metrics SET algorithm_version = '20200102' WHERE isin = %s", (isin,))              # the seed's 'E2E' is not a version
    audit_db.execute("UPDATE fund_metrics SET value = 0.7, algorithm_version = '20200101' WHERE isin = %s AND metric = 'max_dd' AND horizon = 'since_inception'", (isin,))
    n = audit_db.execute("SELECT count(*) FROM fund_metrics WHERE isin = %s AND metric = 'max_dd' AND horizon = 'since_inception'", (isin,)).fetchone()[0]
    offenders = lambda run: {i for f in run.findings if f["rule_id"] == "MAX_DD_RANGE" for i in f["violating_isins"]}   # noqa: E731
    assert isin in offenders(runner.run_p2_audit(audit_db))                  # no state row: not judged a leftover, so the audit reads it
    audit_db.execute("INSERT INTO fund_metric_family_state (isin, metric_version, family, input_hash, family_token, calculated_at) VALUES (%s, 'v1', 'risk', 'h', '20200102', current_date)", (isin,))
    run = runner.run_p2_audit(audit_db)
    assert run.populations["leftover_rows_not_read"] == n and isin not in offenders(run) and DEFECT_ISIN in offenders(run)
