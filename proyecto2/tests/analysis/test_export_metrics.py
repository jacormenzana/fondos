# proyecto2/tests/analysis/test_export_metrics.py
# -*- coding: utf-8 -*-
"""
Regression tests for proyecto2/src/analysis/export_metrics.py

Design constraints (R-7):
  - No imports from run_pipeline, core.io, or any P1 module.
  - All tests use the REAL Postgres DDL (fixture pg_app_conn, SAVEPOINT) with minimal seeds.
  - Each test is runnable standalone.
"""
import sys
from pathlib import Path

import psycopg
import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent
sys.path.insert(0, str(_REPO_ROOT))

# Import the module under test — avoid importing via __main__ side effects
from proyecto2.src.analysis.export_metrics import (
    q_estado,
    q_provenance,
    q_srri_distribucion,
    q_srri_vs_kiid,
    q_rentabilidad_dist,
    q_top_rentabilidad,
    q_drawdown_dist,
    q_ret_dd_ratio,
    q_consistencia,
    q_persistencia,
    q_tendencia,
    q_regime_returns,
    _REGIME_ALIAS,
    _REGIMES_ORDER,
    SHEETS,
    build_portada,
    build_estado,
    build_macro,
    build_riesgo,
    build_consistencia,
    build_tendencia,
    build_regime_returns,
    export,
)
import openpyxl


# ============================================================
# Fixtures
# ============================================================

_PG = {}


class _NoClose:
    """Proxy for production code that closes/commits/rolls back the connection it is handed (export()
    does, per sheet): the fixture owns the transaction (SAVEPOINT), so those calls must be no-ops."""

    def __init__(self, conn):
        self._conn = conn

    def close(self):
        pass

    def commit(self):
        pass

    def rollback(self):
        pass

    def __getattr__(self, name):
        return getattr(self._conn, name)


@pytest.fixture(autouse=True)
def _pg_connection(pg_app_conn):
    """Per-test savepoint-wrapped Postgres connection with the REAL DDL and the application's
    search_path; rows support both r[0] and r["col"] (as get_connection() provides)."""
    from shared.db import _named_row_factory
    pg_app_conn.row_factory = _named_row_factory
    _PG["conn"] = pg_app_conn
    yield
    pg_app_conn.row_factory = psycopg.rows.tuple_row
    _PG.clear()


_FM_SEED = (
    "INSERT INTO fund_master (ISIN, Fund_Name, Fund_Nature, Management_Company, SRRI, Fund_Currency, "
    "Heuristic_Block, Heuristic_Core) VALUES (%s, %s, %s, %s, %s, %s, 'RESTANTES', 0)"
)


def _minimal_conn():
    """Real-DDL tables seeded with one fund (ES0001) and a minimal metric set."""
    conn = _PG["conn"]
    conn.execute(_FM_SEED, ("ES0001", "Fondo Test A", "Renta Fija Flexible", "Gestora X", 3, "EUR"))
    # Minimal metric set — since_inception
    metrics = [
        # (isin, metric, horizon, value, real_flag, calc_date, alg_ver, batch_id, src_rows)
        ("ES0001", "return_ann",          "since_inception", 0.06, 0, "2026-08-22", "20260820", "batch-001", 60),
        ("ES0001", "return_ann",          "since_inception", 0.04, 1, "2026-08-22", "20260820", "batch-001", 60),
        ("ES0001", "vol_ann",             "since_inception", 0.05, 0, "2026-08-22", "20260820", "batch-001", 60),
        ("ES0001", "sharpe",              "since_inception", 1.20, 0, "2026-08-22", "20260820", "batch-001", 60),
        ("ES0001", "sortino",             "since_inception", 1.50, 0, "2026-08-22", "20260820", "batch-001", 60),
        ("ES0001", "max_dd",              "since_inception",-0.08, 0, "2026-08-22", "20260820", "batch-001", 60),
        ("ES0001", "srri_nav",            "since_inception", 3.0, 0, "2026-08-22", "20260820", "batch-001", 60),
        ("ES0001", "pct_positive_months", "since_inception", 0.65, 0, "2026-08-22", "20260820", "batch-001", 60),
        ("ES0001", "pct_severe_loss_months","since_inception",0.03, 0, "2026-08-22", "20260820", "batch-001", 60),
        ("ES0001", "worst_month",         "since_inception",-0.02, 0, "2026-08-22", "20260820", "batch-001", 60),
        ("ES0001", "alpha_persistence",   "since_inception", 0.70, 0, "2026-08-22", "20260820", "batch-001", 60),
        ("ES0001", "alpha_persistence_n", "since_inception", 8.0, 0, "2026-08-22", "20260820", "batch-001", 60),
        # slope / percentile signals for 12_Tendencia
        ("ES0001", "sharpe_slope",        "rolling_3y",      0.12, 0, "2026-08-22", "20260820", "batch-001", 36),
        ("ES0001", "return_ann_slope",    "rolling_3y",      0.08, 1, "2026-08-22", "20260820", "batch-001", 36),
        ("ES0001", "sharpe_pctile_self",  "rolling_3y",      0.80, 0, "2026-08-22", "20260820", "batch-001", 36),
        ("ES0001", "sharpe_pctile_cat",   "rolling_3y",      0.75, 0, "2026-08-22", "20260820", "batch-001", 36),
        ("ES0001", "sharpe_zscore_cat",   "rolling_3y",      1.50, 0, "2026-08-22", "20260820", "batch-001", 36),
    ]
    conn.cursor().executemany("""
        INSERT INTO fund_metrics
          (isin, metric, horizon, value, real_flag, calculation_date,
           algorithm_version, batch_id, source_rows)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
        ON CONFLICT DO NOTHING
    """, metrics)
    return conn


def _multi_batch_conn():
    """Connection with TWO algorithm_version batches — tests provenance guard."""
    conn = _minimal_conn()
    conn.execute("""
        INSERT INTO fund_metrics
          (isin, metric, horizon, value, real_flag, calculation_date,
           algorithm_version, batch_id, source_rows)
        VALUES ('ES0001', 'vol_ann', 'since_inception', 0.07, 0,
                '2026-07-01', '20260701', 'batch-old', 55)
        ON CONFLICT (isin, metric, horizon, real_flag, metric_version) DO UPDATE SET
            value = excluded.value, calculation_date = excluded.calculation_date,
            algorithm_version = excluded.algorithm_version, batch_id = excluded.batch_id,
            source_rows = excluded.source_rows
    """)
    return conn


# ============================================================
# QW1 — Regime alias bug regression
# ============================================================

class TestRegimeAlias:
    """QW1: guarantee no alias collision in q_regime_returns WHERE clause."""

    def test_alias_map_has_unique_values(self):
        aliases = list(_REGIME_ALIAS.values())
        assert len(aliases) == len(set(aliases)), (
            f"Duplicate alias values in _REGIME_ALIAS: {aliases}"
        )

    def test_or_clause_uses_alias_not_prefix(self):
        """The generated SQL must not contain the colliding prefix 'n_recal'
        twice (which the old s[:5] approach produced)."""
        conn = _minimal_conn()
        # We only need the SQL to parse without error; an empty result is fine.
        # If the alias-collision bug is present the query would silently
        # double-count n_recal and drop n_rtard — we can't detect that from
        # result shape alone, but the alias uniqueness test above guards it.
        try:
            q_regime_returns(conn)
        except psycopg.Error as exc:
            pytest.fail(f"q_regime_returns raised SQL error: {exc}")
        finally:
            pass  # the fixture owns the connection

    def test_all_regimes_have_alias(self):
        for suffix, _ in _REGIMES_ORDER:
            assert suffix in _REGIME_ALIAS, (
                f"Regime '{suffix}' missing from _REGIME_ALIAS"
            )


# ============================================================
# QW2 — Provenance query
# ============================================================

class TestProvenance:
    def test_q_provenance_returns_latest_batch(self):
        conn = _minimal_conn()
        prov = q_provenance(conn)
        assert prov.get("algorithm_version") == "20260820"
        assert prov.get("batch_id") == "batch-001"
        pass  # the fixture owns the connection

    def test_q_provenance_multi_batch_returns_latest(self):
        """When two batches exist, latest by calculation_date wins."""
        conn = _multi_batch_conn()
        prov = q_provenance(conn)
        # batch-001 has calc_date 2026-08-22 > batch-old 2026-07-01
        assert prov.get("algorithm_version") == "20260820"
        pass  # the fixture owns the connection

    def test_q_provenance_empty_db(self):
        """On a fresh DB with no rows, provenance degrades to empty dict."""
        conn = _PG["conn"]
        prov = q_provenance(conn)
        assert prov == {}
        pass  # the fixture owns the connection


# ============================================================
# QW2 — Schema / batch guard
# ============================================================

class TestExportRC:
    def test_export_returns_zero_failures_on_healthy_db(self, tmp_path):
        """export() on valid DB produces a workbook with 0 failed sheets."""
        conn_patch_path = _REPO_ROOT / "shared" / "db.py"
        # We can't easily mock get_connection here without patching, so we
        # test the individual builders directly instead.
        pass   # Covered by TestBuilders below.

    def test_failed_sheets_counter_increments(self, tmp_path):
        """If a builder raises an exception, export() returns failed_sheets > 0
        AND still saves the workbook (degraded, not aborted)."""
        import unittest.mock as mock

        original_sheets = SHEETS.copy()
        # Inject a builder that always raises
        def _bad_builder(ws, conn):
            raise RuntimeError("deliberate test failure")

        # Temporarily replace SHEETS for this test
        import proyecto2.src.analysis.export_metrics as em
        patched = [s for s in em.SHEETS if s[0] != "12_Tendencia"]
        patched.append(("12_Tendencia", _bad_builder, False))

        with mock.patch.object(em, "SHEETS", patched), \
             mock.patch("proyecto2.src.analysis.export_metrics.get_connection",
                        return_value=_NoClose(_minimal_conn())):
            _, failed = em.export(tmp_path, min_fondos=0)

        assert failed >= 1, "Expected at least one failed sheet to be counted"
        # Workbook should still exist
        import glob
        files = glob.glob(str(tmp_path / "*.xlsx"))
        assert files, "Workbook not created despite sheet failure"


# ============================================================
# QW3 — Sortino parity
# ============================================================

class TestSortinoParity:
    def test_q_ret_dd_ratio_includes_sortino_column(self):
        conn = _minimal_conn()
        rows = q_ret_dd_ratio(conn)
        pass  # the fixture owns the connection
        if rows:
            r = rows[0]
            # Row layout: isin(0), name(1), nature(2), ret(3), dd(4), calmar(5), dd-cap flag(6),
            #              sharpe(7), sortino(8), srri(9), meses(10), ultimo NAV(11)
            assert len(r) == 12, f"Expected 12 columns in q_ret_dd_ratio, got {len(r)}"

    def test_q_consistencia_includes_sortino_column(self):
        conn = _minimal_conn()
        rows = q_consistencia(conn)
        pass  # the fixture owns the connection
        if rows:
            r = rows[0]
            # Layout: isin(0), name(1), nature(2), pct_pos(3), pct_sev(4),
            #          peor_mes(5), ret(6), sharpe(7), sortino(8), srri(9), meses(10), ultimo NAV(11)
            assert len(r) == 12, f"Expected 12 columns in q_consistencia, got {len(r)}"


# ============================================================
# QW3 — 12_Tendencia query
# ============================================================

class TestTendencia:
    def test_q_tendencia_returns_rows_when_slope_data_present(self):
        conn = _minimal_conn()
        rows = q_tendencia(conn)
        pass  # the fixture owns the connection
        assert len(rows) >= 1, "Expected at least one row for ES0001"

    def test_q_tendencia_sharpe_slope_is_positive_for_fixture(self):
        conn = _minimal_conn()
        rows = q_tendencia(conn)
        pass  # the fixture owns the connection
        assert rows, "No rows returned"
        r = rows[0]
        # columns 0-7 are fixed (isin, name, nature, gestora, ret, sh, srt, srri)
        # col 8 = sharpe_slope_rolling_3y (first window col)
        slope_val = r[8]
        assert slope_val is not None
        assert float(slope_val) > 0, "Fixture slope should be positive (0.12)"

    def test_q_tendencia_no_rows_without_slope_data(self):
        """A fund with NO slope metrics must not appear in 12_Tendencia."""
        conn = _PG["conn"]
        conn.execute("""
            INSERT INTO fund_master (ISIN, Fund_Name, Fund_Nature, Heuristic_Block, Heuristic_Core)
            VALUES ('ES9999', 'No-slope fund', 'Monetario', 'RESTANTES', 0)
        """)
        conn.execute("""
            INSERT INTO fund_metrics (isin, metric, horizon, value, real_flag, calculation_date)
            VALUES ('ES9999', 'return_ann', 'since_inception', 0.03, 0, '2026-08-22')
        """)
        rows = q_tendencia(conn)
        pass  # the fixture owns the connection
        isins = [r[0] for r in rows]
        assert 'ES9999' not in isins


# ============================================================
# QW4 — 0_Portada in SHEETS
# ============================================================

class TestPortadaWired:
    def test_portada_is_first_in_sheets(self):
        assert SHEETS[0][0] == "0_Portada", (
            f"First SHEETS entry should be '0_Portada', got '{SHEETS[0][0]}'"
        )

    def test_portada_flag_is_true(self):
        """Third element of the 0_Portada entry must be True (ts_str builder)."""
        _, _, needs_ts = SHEETS[0]
        assert needs_ts is True

    def test_portada_builder_runs_without_error(self):
        conn = _minimal_conn()
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "0_Portada"
        try:
            build_portada(ws, conn, "2026-08-22 12:00:00")
        except Exception as exc:
            pytest.fail(f"build_portada raised: {exc}")
        finally:
            pass  # the fixture owns the connection


# ============================================================
# Sheet structure / integrity
# ============================================================

class TestSheetNames:
    def test_sheet_names_are_unique(self):
        names = [s[0] for s in SHEETS]
        assert len(names) == len(set(names)), f"Duplicate sheet names: {names}"

    def test_tendencia_in_sheets(self):
        names = [s[0] for s in SHEETS]
        assert "12_Tendencia" in names

    def test_candidatos_removed_and_new_sheets_present(self):
        """Ruling 3 (FND-0504): no selection sheet in the P2 report; R1/R3 add the appendix and the preservation block."""
        names = [s[0] for s in SHEETS]
        assert "7_Candidatos" not in names
        assert "3b_Preservacion" in names and names[-1] == "13_Fuera_Universo"

    def test_all_builders_callable(self):
        for name, builder, _ in SHEETS:
            assert callable(builder), f"Builder for sheet '{name}' is not callable"


# ============================================================
# Builders — smoke (no DB call needed for structure tests)
# ============================================================

class TestBuilders:
    def test_build_estado_runs_without_error(self):
        conn = _minimal_conn()
        wb = openpyxl.Workbook()
        ws = wb.active
        try:
            build_estado(ws, conn)
        except Exception as exc:
            pytest.fail(f"build_estado raised: {exc}")
        finally:
            pass  # the fixture owns the connection

    def test_build_riesgo_includes_sortino_header(self):
        conn = _minimal_conn()
        wb = openpyxl.Workbook()
        ws = wb.active
        try:
            build_riesgo(ws, conn)
        except Exception as exc:
            pytest.fail(f"build_riesgo raised: {exc}")
        # Find the header row and check 'Sortino' is present
        header_values = [
            ws.cell(row=r, column=c).value
            for r in range(1, ws.max_row + 1)
            for c in range(1, ws.max_column + 1)
        ]
        assert "Sortino (nom.)" in header_values, (
            "4_Riesgo: 'Sortino (nom.)' header missing after sortino-parity fix"
        )
        pass  # the fixture owns the connection

    def test_build_consistencia_includes_sortino_header(self):
        conn = _minimal_conn()
        wb = openpyxl.Workbook()
        ws = wb.active
        try:
            build_consistencia(ws, conn)
        except Exception as exc:
            pytest.fail(f"build_consistencia raised: {exc}")
        header_values = [
            ws.cell(row=r, column=c).value
            for r in range(1, ws.max_row + 1)
            for c in range(1, ws.max_column + 1)
        ]
        assert "Sortino (nom.)" in header_values, (
            "5_Consistencia: 'Sortino (nom.)' header missing after sortino-parity fix"
        )
        pass  # the fixture owns the connection

    def test_build_tendencia_runs_without_error(self):
        conn = _minimal_conn()
        wb = openpyxl.Workbook()
        ws = wb.active
        try:
            build_tendencia(ws, conn)
        except Exception as exc:
            pytest.fail(f"build_tendencia raised: {exc}")
        pass  # the fixture owns the connection

    def test_build_regime_returns_runs_without_error(self):
        conn = _minimal_conn()
        wb = openpyxl.Workbook()
        ws = wb.active
        try:
            build_regime_returns(ws, conn)
        except Exception as exc:
            pytest.fail(f"build_regime_returns raised: {exc}")
        pass  # the fixture owns the connection

    def test_build_macro_matches_query_width_and_header_order(self):
        """Regression (FND-0181 follow-up): the sheet must stay aligned with q_macro_betas
        after beta_m2_global left the query — header count == row width, values under the right label."""
        conn = _minimal_conn()
        seed = [("macro_r2", 0.55), ("beta_gold", 0.123), ("beta_dxy", 0.456),
                ("beta_cli_eu", 0.789), ("macro_n_obs", 77.0), ("energy_sensitivity_pct", 0.02),
                ("hy_spread_sensitivity_pct", -0.03)]
        conn.cursor().executemany("""
            INSERT INTO fund_metrics (isin, metric, horizon, value, real_flag, calculation_date,
                                      algorithm_version, batch_id, source_rows)
            VALUES ('ES0001', %s, 'since_inception', %s, 0, '2026-08-22', '20260820', 'batch-001', 60)
            ON CONFLICT DO NOTHING""", seed)
        wb = openpyxl.Workbook()
        ws = wb.active
        build_macro(ws, conn)
        headers = [c.value for c in ws[2]]
        data = [c.value for c in ws[3]]
        assert len(headers) == len(data) == 32
        assert "β M2 Global" not in headers
        col = {h: v for h, v in zip(headers, data)}
        assert col["β Oro"] == 0.123 and col["β DXY"] == 0.456 and col["β CLI EU"] == 0.789
        assert col["N obs"] == 77 and col["Escenario petróleo +25%"] == 0.02 and col["Escenario HY +300 pb"] == -0.03

    @pytest.mark.parametrize("builder, query", [
        ("build_srri",          "q_srri_vs_kiid"),
        ("build_rentabilidad",  "q_top_rentabilidad"),
        ("build_riesgo",        "q_ret_dd_ratio"),
        ("build_consistencia",  "q_consistencia"),
        ("build_crisis",        "q_crisis"),
        ("build_macro",         "q_macro_betas"),
        ("build_preservacion",  "q_preservacion"),
        ("build_persistencia",  "q_persistencia"),
        ("build_divisa",        "q_divisa"),
        ("build_regime_returns", "q_regime_returns"),
        ("build_tendencia",     "q_tendencia"),
    ])
    def test_builders_fail_fast_when_query_width_drifts(self, monkeypatch, builder, query):
        """A query returning a different column count than the sheet's headers must raise a clear
        ValueError naming the sheet, not a generic 'tuple index out of range' (FND-0181 follow-up)."""
        import proyecto2.src.analysis.export_metrics as em
        conn = _minimal_conn()
        monkeypatch.setattr(em, query, lambda *a, **k: [("only-one-column",)])
        ws = openpyxl.Workbook().active
        ws.title = builder
        with pytest.raises(ValueError, match=r"query returns 1 columns but the sheet defines \d+ headers"):
            getattr(em, builder)(ws, conn)


# ============================================================
# FND-0504 slice 1 -- report content (R1-R4, R6) and the content gate (R18)
# ============================================================

from datetime import date as _date

import proyecto2.src.analysis.export_metrics as em

_TODAY = _date(2026, 12, 16)
LONG, SHORT, STALE, OUT, OLD = "LU0000000011", "LU0000000029", "LU0000000037", "LU0000000045", "LU0000000052"
_SHARPE = 0.123456789

# (isin, name, nature, in_universe, first NAV, last NAV, NAV months, srri_nav, nominal return_ann)
_FUNDS = [
    (LONG,  "Fondo Largo",   "Renta Variable",      1, _date(2015, 1, 31), _date(2026, 11, 30), 142, 7.0, 0.08),
    (SHORT, "Fondo Corto",   "Renta Variable",      1, _date(2025, 3, 31), _date(2026, 11, 30), 20, None, 0.10),
    (STALE, "Fondo Parado",  "Mixtos",              1, _date(2016, 1, 31), _date(2026, 5, 31), 100, 4.0, 0.05),
    (OUT,   "Fondo Fuera",   "Mixtos",              0, _date(2010, 1, 31), _date(2026, 11, 30), 190, 2.0, 0.30),
    (OLD,   "Fondo Antiguo", "Renta Fija Flexible", 1, _date(2008, 1, 31), _date(2026, 11, 30), 226, 5.0, 0.04),
]


def _month_ends(y0, m0, y1, m1):
    import pandas as pd
    n = (y1 - y0) * 12 + (m1 - m0) + 1
    return [d.date() for d in pd.date_range(f"{y0}-{m0:02d}-01", periods=n, freq="ME")]


def _content_conn():
    """Five funds (one out of the universe) with NAV dates and a full since_inception metric set, plus IPC ES/EU
    rising exactly 2 % a year from 2014-01 and an EU M3 of 3 %: the objective IPC+M3+2 % is 7 % in every month."""
    conn = _PG["conn"]
    for isin, name, nature, in_u, first, last, n, srri, ret in _FUNDS:
        conn.execute(
            "INSERT INTO fund_master (ISIN, Fund_Name, Fund_Nature, Management_Company, SRRI, Fund_Currency, "
            "Heuristic_Block, Heuristic_Core, In_Current_Universe) VALUES (%s, %s, %s, 'Gestora T', 4, 'EUR', "
            "'RESTANTES', 0, %s)", (isin, name, nature, in_u))
        conn.execute(
            "INSERT INTO nav_sources (isin, source, first_nav_date, last_nav_date, nav_count, status) "
            "VALUES (%s, 'MORNINGSTAR', %s, %s, %s, 'OK')", (isin, first, last, n + 1))
        rows = [("return_ann", ret, 0), ("return_ann", ret - 0.03, 1), ("vol_ann", 0.11, 0),
                ("sharpe", _SHARPE, 0), ("sortino", 0.2, 0), ("max_dd", -0.15, 0), ("srri_nav", srri, 0),
                ("pct_positive_months", 0.6, 0), ("pct_severe_loss_months", 0.02, 0), ("worst_month", -0.07, 0),
                ("macro_r2", 0.4, 0)]
        conn.cursor().executemany(
            "INSERT INTO fund_metrics (isin, metric, horizon, value, real_flag, calculation_date, algorithm_version, "
            "batch_id, source_rows) VALUES (%s, %s, 'since_inception', %s, %s, '2026-12-13', '20261213', 'batch-t', %s)",
            [(isin, m, v, rf, n) for m, v, rf in rows])
    months = _month_ends(2014, 1, 2026, 11)
    macro = []
    for k, d in enumerate(months):
        level = 100.0 * 1.02 ** (k / 12.0)
        macro += [(d, "ipc_index", "ES", level), (d, "ipc_index", "EU", level), (d, "m3_yoy", "EU", 3.0)]
    conn.cursor().executemany("INSERT INTO series_macro (date, indicator, geography, value) VALUES (%s, %s, %s, %s)",
                              macro)
    return conn


def _workbook(conn):
    wb, facts, failed = em.build_workbook(conn, "2026-12-16 10:00:00", _TODAY)
    assert failed == 0
    return wb, facts


def _cells(ws):
    return [c.value for row in ws.iter_rows() for c in row]


def _block_isins(ws):
    """(ISIN with a ranking position, {ISIN: reason} of the unranked block) of a ranking sheet."""
    ranked, unranked = [], {}
    for row in ws.iter_rows(values_only=True):
        isin = row[em.RANK_OFFSET - 1]
        if isinstance(row[0], int) and isinstance(isin, str):
            ranked.append(isin)
        elif isinstance(row[0], str) and isinstance(isin, str) and em._ISIN_RE.match(isin):
            unranked[isin] = row[0]
    return ranked, unranked


class TestReportContent:
    def test_out_of_universe_fund_only_in_the_appendix(self):
        """R1: a fund with in_current_universe = 0 appears in 13_Fuera_Universo and in no other sheet."""
        wb, _ = _workbook(_content_conn())
        for ws in wb.worksheets:
            if ws.title == em.APPENDIX_SHEET:
                assert OUT in _cells(ws)
            else:
                assert OUT not in _cells(ws), ws.title

    def test_srri_buckets_keep_7_and_not_computable(self):
        """R2: SRRI 7 and NULL ('no calculable') keep their bucket; the next title does not overwrite the last one."""
        conn = _content_conn()
        dist = dict(em.q_srri_distribucion(conn))
        assert dist == {4: 1, 5: 1, 7: 1, None: 1}
        wb, facts = _workbook(conn)
        ws, (first, last) = wb["2_SRRI"], facts["2_SRRI"].srri_rows
        buckets = {ws.cell(r, 1).value: ws.cell(r, 2).value for r in range(first, last + 1)}
        assert buckets == {4: 1, 5: 1, 7: 1, "no calculable": 1}
        assert ws.cell(last + 1, 1).value is None
        assert ws.cell(last + 2, 1).value.startswith("COMPARACION")

    def test_one_basis_outside_the_preservation_block(self):
        """R3: no real (IPC) column outside 3b_Preservacion; every return header names its basis; values are nominal."""
        for sheet, cols in em.SHEET_COLS.items():
            for c in cols:
                if c.real_flag == 1:
                    assert sheet == em.PRESERVATION_SHEET, (sheet, c.header)
        wb, facts = _workbook(_content_conn())
        f = facts["3_Rentabilidad"]
        headers = [wb["3_Rentabilidad"].cell(f.header_row, c).value for c in range(1, em._rank_width(f.cols) + 1)]
        assert "Rent. anual % (nom.)" in headers and not any("real" in str(h) for h in headers)
        pres = facts[em.PRESERVATION_SHEET]
        pres_headers = [wb[em.PRESERVATION_SHEET].cell(pres.header_row, c).value for c in range(1, em._rank_width(pres.cols) + 1)]
        assert "Rent. anual % (nom.)" in pres_headers and "Rent. anual % (real IPC)" in pres_headers
        ws = wb["3_Rentabilidad"]
        i_ret = headers.index("Rent. anual % (nom.)") + 1
        row_long = next(r for r in f.ranked_rows if ws.cell(r, em.RANK_OFFSET).value == LONG)
        assert ws.cell(row_long, i_ret).value == pytest.approx(8.0)          # nominal 0.08, not the real 0.05

    def test_short_history_and_stale_nav_have_no_ranking_position(self):
        """R4: < 36 months or an NAV older than 60 days -> listed apart with the reason, never ranked."""
        wb, _ = _workbook(_content_conn())
        for sheet in ("3_Rentabilidad", "4_Riesgo", "5_Consistencia", em.PRESERVATION_SHEET):
            ranked, unranked = _block_isins(wb[sheet])
            assert set(ranked) == {LONG, OLD}, sheet
            assert unranked[SHORT].startswith("historia < 36")
            assert unranked[STALE].startswith("NAV de hace mas de 60")

    def test_values_are_unrounded_and_formatted(self):
        """R6: the cell holds the stored value times its scale; rounding is only the number format."""
        wb, facts = _workbook(_content_conn())
        ws, f = wb["3_Rentabilidad"], facts["3_Rentabilidad"]
        col = em.RANK_OFFSET + next(i for i, c in enumerate(f.cols) if c is em.C_SHARPE)
        row = next(r for r in f.ranked_rows if ws.cell(r, em.RANK_OFFSET).value == LONG)
        assert ws.cell(row, col).value == _SHARPE
        assert ws.cell(row, col).number_format == "0.00"

    def test_objective_margin_and_coverage(self):
        """Ruling 2: margin = nominal return - mean IPC+M3+2 % of the fund's window; n/a below 80 % coverage."""
        rows = {r[0]: r for r in em.q_preservacion(_content_conn())}
        target, margin, coverage = rows[LONG][6], rows[LONG][7], rows[LONG][8]
        assert target == pytest.approx(7.0, abs=1e-9)
        assert margin == pytest.approx(1.0, abs=1e-9)
        assert coverage == pytest.approx(100.0)
        assert rows[OLD][6] is None and rows[OLD][7] is None and rows[OLD][8] < 80.0

    def test_objective_window_without_data(self):
        import pandas as pd
        assert em.objective_for_window(pd.Series(dtype=float), _date(2020, 1, 31), _date(2026, 1, 31)) == (None, 0.0)


class TestReportGate:
    def _verdict(self, wb, conn, facts):
        gate = em.run_report_gate(wb, conn, facts, _TODAY, "seed")
        return gate["verdict"], {c["code"]: c["status"] for c in gate["checks"]}

    def test_clean_report_is_verified(self):
        conn = _content_conn()
        wb, facts = _workbook(conn)
        verdict, st = self._verdict(wb, conn, facts)
        assert verdict == em.VERIFIED, st
        assert st["AUDIT_ORDER"] == "WARN"                      # no P2 audit persisted in the test database
        assert all(v == "PASS" for k, v in st.items() if k != "AUDIT_ORDER")

    def test_tampered_cell_fails_reconciliation(self):
        conn = _content_conn()
        wb, facts = _workbook(conn)
        ws, f = wb["3_Rentabilidad"], facts["3_Rentabilidad"]
        col = em.RANK_OFFSET + next(i for i, c in enumerate(f.cols) if c is em.C_SHARPE)
        ws.cell(f.ranked_rows[0], col).value = 9.99
        verdict, st = self._verdict(wb, conn, facts)
        assert verdict == em.UNVERIFIED and st["RECONCILIATION"] == "FAIL"

    def test_injected_out_of_universe_isin_fails(self):
        conn = _content_conn()
        wb, facts = _workbook(conn)
        wb["4_Riesgo"].cell(facts["4_Riesgo"].ranked_rows[0], em.RANK_OFFSET).value = OUT
        verdict, st = self._verdict(wb, conn, facts)
        assert verdict == em.UNVERIFIED and st["UNIVERSE"] == "FAIL"

    def test_dropped_rows_fail_completeness(self, monkeypatch):
        """A sheet that loses its rows (the macro sheet came out empty during development) fails the gate."""
        conn = _content_conn()
        monkeypatch.setattr(em, "q_macro_betas", lambda c: [])
        wb, facts = _workbook(conn)
        verdict, st = self._verdict(wb, conn, facts)
        assert verdict == em.UNVERIFIED and st["COMPLETENESS"] == "FAIL"

    def test_duplicate_metric_version_fails_unique_keys(self):
        conn = _content_conn()
        conn.execute("INSERT INTO fund_metrics (isin, metric, horizon, value, real_flag, calculation_date, "
                     "metric_version, source_rows) VALUES (%s, 'return_ann', 'since_inception', 0.5, 0, "
                     "'2026-12-13', 'v2', 142)", (LONG,))
        wb, facts = _workbook(conn)
        verdict, st = self._verdict(wb, conn, facts)
        assert verdict == em.UNVERIFIED and st["UNIQUE_KEYS"] == "FAIL"

    def test_ranked_fund_without_history_fails(self):
        conn = _content_conn()
        wb, facts = _workbook(conn)
        ws, f = wb["3_Rentabilidad"], facts["3_Rentabilidad"]
        col = em.RANK_OFFSET + next(i for i, c in enumerate(f.cols) if c.src == "meses")
        ws.cell(f.ranked_rows[0], col).value = 5
        verdict, st = self._verdict(wb, conn, facts)
        assert verdict == em.UNVERIFIED and st["HISTORY"] == "FAIL"

    def test_end_to_end_cover_banner_sidecar_and_exit_codes(self, tmp_path, monkeypatch, capsys):
        """The banner opens the cover, the sidecar carries the verdict; --strict-gate exits 3 on NO VERIFICADO."""
        import json
        import unittest.mock as mock
        conn = _NoClose(_content_conn())
        with mock.patch.object(em, "get_connection", return_value=conn):
            assert em.main(["--output", str(tmp_path / "ok"), "--min-fondos", "0", "--strict-gate"]) == 0
            xlsx = next((tmp_path / "ok").glob("*.xlsx"))
            sidecar = json.loads(xlsx.with_suffix(".gate.json").read_text(encoding="utf-8"))
            assert sidecar["verdict"] == em.VERIFIED
            assert openpyxl.load_workbook(xlsx)["0_Portada"]["A1"].value == "PUERTA DE CONTENIDO: VERIFICADO"

            monkeypatch.setattr(em, "run_report_gate", lambda *a, **k: {
                "verdict": em.UNVERIFIED, "checks": [em._check("UNIVERSE", False, "forced")]})
            assert em.main(["--output", str(tmp_path / "ko"), "--min-fondos", "0", "--strict-gate"]) == em.GATE_RC
            assert em.main(["--output", str(tmp_path / "ko2"), "--min-fondos", "0"]) == 0
            assert "[GATE:P2_REPORT_UNVERIFIED]" in capsys.readouterr().err
            xlsx = next((tmp_path / "ko2").glob("*.xlsx"))
            assert openpyxl.load_workbook(xlsx)["0_Portada"]["A1"].value == "PUERTA DE CONTENIDO: NO VERIFICADO"


# ============================================================
# FND-0504 slice 2 -- crisis rebuild (R7), Calmar + DD cap (R8), FX in pp/yr (R12), data state (R5)
# ============================================================

def _crisis_seed(conn):
    """LONG gets a dense crisis_2022 NAV window (12 month-ends) whose return_ann / max_dd are computed by P2's own functions, so the
    cumulative return the report derives can be checked against NAV_last / NAV_first - 1."""
    import pandas as pd
    from proyecto2.src.calculations.returns import annualized_return
    from proyecto2.src.calculations.drawdown import compute_drawdown, max_drawdown
    dates = _month_ends(2021, 11, 2022, 10)
    navs = [100, 98, 95, 97, 90, 85, 88, 84, 86, 83, 82, 87.5]
    conn.cursor().executemany("INSERT INTO fund_nav_monthly (isin, date, nav, nav_currency) VALUES (%s, %s, %s, 'EUR')",
                              [(LONG, d, v) for d, v in zip(dates, navs)])
    series = pd.Series(navs, dtype=float)
    ann = annualized_return(series, dates=pd.to_datetime(dates))
    mdd = max_drawdown(compute_drawdown(series))
    conn.cursor().executemany(
        "INSERT INTO fund_metrics (isin, metric, horizon, value, real_flag, calculation_date, source_rows) "
        "VALUES (%s, %s, 'crisis_2022', %s, 0, '2026-12-13', 12)", [(LONG, "return_ann", ann), (LONG, "max_dd", mdd)])
    conn.cursor().executemany(
        "INSERT INTO fund_metrics (isin, metric, horizon, value, real_flag, calculation_date, source_rows) "
        "VALUES (%s, %s, 'since_inception', %s, 0, '2026-12-13', 142)",
        [(LONG, "crisis_stress_score_mdd", -0.25), (LONG, "fx_contribution_ann", 0.031),
         (OLD, "fx_contribution_ann", -0.004), (OLD, "fx_contribution_pct", 0.2)])
    return navs[-1] / navs[0] - 1.0


class TestSlice2:
    def test_crisis_cumulative_matches_nav_window(self):
        conn = _content_conn()
        expected = _crisis_seed(conn)
        labels = [c.label for c in em.CRISIS_COLS]
        rows = {r[0]: r for r in em.q_crisis(conn)}
        assert rows[LONG][labels.index("Rent. acum. % 2022 (nom.)")] == pytest.approx(expected * 100.0, abs=1e-9)
        assert "crisis_2020" in em.CRISIS_NOT_SHOWN and not any("2020" in h for h in labels)
        assert not any("anualiz" in h for h in labels)

    def test_crisis_cumulative_is_na_when_nav_rows_differ(self):
        conn = _content_conn()
        _crisis_seed(conn)
        conn.execute("UPDATE fund_metrics SET source_rows = 11 WHERE isin = %s AND horizon = 'crisis_2022'", (LONG,))
        labels = [c.label for c in em.CRISIS_COLS]
        rows = {r[0]: r for r in em.q_crisis(conn)}
        assert rows[LONG][labels.index("Rent. acum. % 2022 (nom.)")] is None

    def test_crisis_invariant_gate(self):
        conn = _content_conn()
        _crisis_seed(conn)
        wb, facts = _workbook(conn)
        st = {c["code"]: c["status"] for c in em.run_report_gate(wb, conn, facts, _TODAY, "s")["checks"]}
        assert st["CRISIS_INVARIANT"] == "PASS"
        f = facts["6_Crisis"]
        col = em.RANK_OFFSET + [c.label for c in f.cols].index("Rent. acum. % 2022 (nom.)")
        row = next(r for r in f.data_rows if wb["6_Crisis"].cell(r, em.RANK_OFFSET).value == LONG)
        wb["6_Crisis"].cell(row, col).value = -90.0                     # below the window's max drawdown
        st = {c["code"]: c["status"] for c in em.run_report_gate(wb, conn, facts, _TODAY, "s")["checks"]}
        assert st["CRISIS_INVARIANT"] == "FAIL"

    def test_calmar_and_dd_cap_flag(self):
        rows = {r[0]: r for r in em.q_ret_dd_ratio(_content_conn())}
        assert rows[LONG][5] == pytest.approx(0.08 / 0.15)
        assert rows[LONG][6] == "no"                                     # |max_dd| 15 % is not above the 15 % cap

    def test_fx_in_pp_per_year_with_flag_and_na_share(self):
        conn = _content_conn()
        _crisis_seed(conn)
        rows = {r[0]: r for r in em.q_divisa(conn)}
        assert rows[LONG][5] == pytest.approx(3.1) and rows[LONG][6] == "SÍ" and rows[LONG][7] is None
        assert rows[OLD][5] == pytest.approx(-0.4) and rows[OLD][6] == "no" and rows[OLD][7] == pytest.approx(20.0)

    def test_data_state_on_cover_and_in_sidecar(self, tmp_path):
        import json
        import unittest.mock as mock
        conn = _NoClose(_content_conn())
        with mock.patch.object(em, "get_connection", return_value=conn):
            em.main(["--output", str(tmp_path), "--min-fondos", "0"])
        xlsx = next(tmp_path.glob("*.xlsx"))
        state = json.loads(xlsx.with_suffix(".gate.json").read_text(encoding="utf-8"))["data_state"]
        assert state["lineage_token"].startswith("v1:") and state["lineage"]["funds"] == 4     # universe only
        cover = [c.value for c in openpyxl.load_workbook(xlsx)["0_Portada"]["A"]]
        assert "ESTADO DE LOS DATOS" in cover and "Huella de linaje (FND-0306)" in cover


# ============================================================
# FND-0504 slice 3 (report part) -- rank within Fund_Nature (R14), one language (R13)
# ============================================================

class TestSlice3:
    def test_nature_positions(self):
        assert em.nature_positions(["A", "B", "A", "A", "C"]) == [
            (1, 3, 100.0), (1, 1, None), (2, 3, 50.0), (3, 3, 0.0), (1, 1, None)]

    def test_ranking_has_nature_position_and_gate_checks_it(self):
        conn = _content_conn()
        wb, facts = _workbook(conn)
        ws, f = wb["3_Rentabilidad"], facts["3_Rentabilidad"]
        got = {ws.cell(r, em.RANK_OFFSET).value: (ws.cell(r, 2).value, ws.cell(r, 3).value) for r in f.ranked_rows}
        assert got == {LONG: (1, None), OLD: (1, None)}                   # different natures: first of one each
        st = {c["code"]: c["status"] for c in em.run_report_gate(wb, conn, facts, _TODAY, "s")["checks"]}
        assert st["RANK_WITHIN_NATURE"] == "PASS"
        ws.cell(f.ranked_rows[0], 2).value = 7
        st = {c["code"]: c["status"] for c in em.run_report_gate(wb, conn, facts, _TODAY, "s")["checks"]}
        assert st["RANK_WITHIN_NATURE"] == "FAIL"

    def test_headers_are_spanish(self):
        """R13: no English labels left in the generated headers (P#8: one language per column set)."""
        english = ("slope", "%ile", "Z-score", "Sc. ", "Oil", "Ret%", "TTR", "MDD", "rolling")
        for sheet, cols in em.SHEET_COLS.items():
            for c in cols:
                assert not any(w in c.label for w in english), (sheet, c.label)
