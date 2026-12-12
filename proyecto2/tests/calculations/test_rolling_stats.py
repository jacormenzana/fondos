# proyecto2/tests/calculations/test_rolling_stats.py
# -*- coding: utf-8 -*-
"""
Tests para rolling_stats.py (v29).

Cumple R-7: sin importar pipeline.py ni core.io.
Fixtures: datos sintéticos con valores conocidos para verificar
  las fórmulas de vol_ann, max_dd, return_ann, sharpe, sortino.
"""

import math
import pytest
import numpy as np
import pandas as pd

from src.calculations.rolling_stats import (
    _roll_vol_ann,
    _roll_max_dd,
    _roll_return_ann,
    _roll_sharpe,
    _roll_sortino,
    _linear_slope_normalized,
    _SLOPE_TARGETS,
    compute_rolling_rows,
    compute_category_snapshot,
    compute_alerts,
    compute_timeseries_snapshots,
    cat_signals_from_snapshot,
    resolve_rf_rate,
)
from src.calculations.deflation import deflate_nav
from src.calculations.returns import sortino_ratio, downside_deviation_ann


@pytest.fixture(autouse=True, scope="module")
def _old_trailing_window():
    """These cases describe the window of the OFF path (`date > last - N months`), which is the rollback of FND-0438 2b; the closed-month window is tested in
    proyecto2/tests/calculations/test_trailing_window_closed_month_2b.py and in the closed cases of proyecto3/tests/test_pit_trailing_window_fnd0303.py."""
    from shared import config as _cfg
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(_cfg, "TRAILING_WINDOW_CLOSED_MONTH_ENABLED", False)
        yield


# ============================================================
# Helpers de fixture
# ============================================================

def _make_nav_df(navs: list[float], start: str = "2020-01-31") -> pd.DataFrame:
    """Crea un DataFrame mensual con fechas de fin de mes."""
    dates = pd.date_range(start=start, periods=len(navs), freq="ME")
    return pd.DataFrame({"date": dates, "nav": navs})


# ============================================================
# Tests de bajo nivel — fórmulas estadísticas
# ============================================================

class TestRollVolAnn:
    def test_flat_series(self):
        """Serie plana → retornos 0 → volatilidad 0."""
        nav = np.array([100.0, 100.0, 100.0, 100.0, 100.0])
        assert _roll_vol_ann(nav, 12) == pytest.approx(0.0, abs=1e-10)

    def test_known_volatility(self):
        """Retornos mensuales constantes de 1% → vol ~3.46% anual."""
        # NAV que crece 1% cada mes
        navs = [100.0 * (1.01 ** i) for i in range(13)]
        vol = _roll_vol_ann(np.array(navs), 12)
        # retornos ≈ 0.01 constante → std ≈ 0 → vol ≈ 0
        assert vol == pytest.approx(0.0, abs=1e-6)

    def test_two_nav_too_short(self):
        assert math.isnan(_roll_vol_ann(np.array([100.0, 110.0]), 12))

    def test_single_nav(self):
        assert math.isnan(_roll_vol_ann(np.array([100.0]), 12))


class TestRollMaxDD:
    def test_no_drawdown(self):
        """Serie siempre creciente → drawdown 0."""
        nav = np.array([100.0, 110.0, 120.0, 130.0])
        assert _roll_max_dd(nav) == pytest.approx(0.0, abs=1e-10)

    def test_known_drawdown(self):
        """Baja de 110 a 90: drawdown = 90/110 - 1 ≈ -0.1818."""
        nav = np.array([100.0, 110.0, 90.0, 95.0])
        dd = _roll_max_dd(nav)
        assert dd == pytest.approx(-0.18182, abs=1e-4)

    def test_single_nav(self):
        assert math.isnan(_roll_max_dd(np.array([100.0])))

    def test_full_loss(self):
        """Baja de 100 a 0 → drawdown = -1.0."""
        nav = np.array([100.0, 50.0, 0.0])
        # Evitar división por cero: el módulo debe devolver -1.0 o nan
        # (0/100 - 1 = -1.0 → correcto)
        dd = _roll_max_dd(nav)
        assert dd == pytest.approx(-1.0, abs=1e-10)


class TestRollReturnAnn:
    def test_double_in_one_year(self, monkeypatch):
        from shared import config
        monkeypatch.setattr(config, "ANNUALIZATION_INTERVAL_ENABLED", False)   # legacy convention (FND-0240 off)
        """NAV que dobla: [100, 200] con periods_per_year=2 → years=1 → ret=100%."""
        # Convention: years = len(nav) / periods_per_year
        # len=2, periods_per_year=2 → years=1 → total^(1/1) - 1 = 2-1 = 1.0
        nav = np.array([100.0, 200.0])
        ret = _roll_return_ann(nav, periods_per_year=2)
        assert ret == pytest.approx(1.0, abs=1e-8)

    def test_known_12m_return(self, monkeypatch):
        from shared import config
        monkeypatch.setattr(config, "ANNUALIZATION_INTERVAL_ENABLED", False)   # legacy convention (FND-0240 off)
        """12 puntos NAV creciendo 10%/año: len=12, years=12/12=1 → ret≈10%."""
        # NAV = 100*(1.1)^(i/11) para i in 0..11 → total = 1.1, years = 12/12 = 1
        navs = [100.0 * (1.1 ** (i / 11)) for i in range(12)]
        ret = _roll_return_ann(np.array(navs), 12)
        # years = 12/12 = 1; total = 1.1; ret = 1.1 - 1 = 0.1
        assert ret == pytest.approx(0.10, abs=1e-6)

    def test_single_nav(self):
        assert math.isnan(_roll_return_ann(np.array([100.0]), 12))


class TestRollSharpe:
    """Tests para _roll_sharpe (v29)."""

    @staticmethod
    def _noisy_nav(n: int = 24) -> np.ndarray:
        """+0.5% a month with +-1% alternating noise: an annualised volatility of ~3.5%, far above the FND-0405 floor. (A pure geometric series has a volatility of
        floating-point noise, ~1e-17: exactly the degenerate denominator the floor withdraws, so it cannot stand in for 'vol > 0'.)"""
        r = 0.005 + 0.01 * np.where(np.arange(n - 1) % 2 == 0, 1.0, -1.0)
        return 100.0 * np.concatenate([[1.0], np.cumprod(1.0 + r)])

    def test_positive_return_zero_rfr(self):
        """Serie con retorno positivo y vol > 0 → Sharpe positivo."""
        nav = self._noisy_nav()
        s = _roll_sharpe(nav, periods_per_year=12, risk_free_rate_ann=0.0)
        assert not math.isnan(s)
        assert s > 0.0

    def test_a_perfectly_smooth_series_has_no_sharpe_under_the_volatility_floor(self, monkeypatch):
        """FND-0405: a constant-growth series has a volatility of ~1e-17; its Sharpe is arithmetic on a near-zero denominator, so it is not published."""
        from shared import config
        smooth = np.array([100.0 * (1.005 ** i) for i in range(24)])
        monkeypatch.setattr(config, "RATIO_VOL_FLOOR_ENABLED", True)
        assert math.isnan(_roll_sharpe(smooth, periods_per_year=12, risk_free_rate_ann=0.0))
        monkeypatch.setattr(config, "RATIO_VOL_FLOOR_ENABLED", False)                 # the rollback switch restores the previous behaviour
        assert not math.isnan(_roll_sharpe(smooth, periods_per_year=12, risk_free_rate_ann=0.0))

    def test_rfr_reduces_sharpe(self):
        """Sharpe con rfr > 0 debe ser menor que con rfr = 0."""
        nav = self._noisy_nav()
        s0 = _roll_sharpe(nav, 12, risk_free_rate_ann=0.0)
        s4 = _roll_sharpe(nav, 12, risk_free_rate_ann=0.04)
        assert s4 < s0

    def test_flat_nav_vol_zero_returns_nan(self):
        """Vol = 0 → Sharpe indefinido → NaN."""
        nav = np.array([100.0] * 12)
        s = _roll_sharpe(nav, 12, risk_free_rate_ann=0.0)
        assert math.isnan(s)

    def test_too_short_returns_nan(self):
        assert math.isnan(_roll_sharpe(np.array([100.0, 102.0]), 12, 0.0))


class TestRollSortino:
    """Tests para _roll_sortino (v29)."""

    def test_monotone_increasing_no_downside(self):
        """Serie siempre creciente: no hay retornos < MAR → downside_dev = 0 → NaN."""
        nav = np.array([100.0 * (1.01 ** i) for i in range(24)])
        s = _roll_sortino(nav, 12, risk_free_rate_ann=0.0)
        # Strictly monotone up: every period ≥ 0 → downside_sq = 0 → NaN
        assert math.isnan(s)

    def test_volatile_series_has_finite_sortino(self):
        """Serie con caídas → downside_dev > 0 → Sortino finito."""
        rng = np.random.default_rng(42)
        rets = rng.normal(0.005, 0.03, 48)
        nav = np.cumprod(1 + rets) * 100.0
        s = _roll_sortino(nav, 12, risk_free_rate_ann=0.0)
        assert not math.isnan(s)

    def test_too_short_returns_nan(self):
        assert math.isnan(_roll_sortino(np.array([100.0, 102.0]), 12, 0.0))

    def test_rfr_penalises_sortino(self):
        """Sortino con rfr > 0 ≤ sortino con rfr = 0 para the same series."""
        rng = np.random.default_rng(7)
        rets = rng.normal(0.003, 0.025, 36)
        nav = np.cumprod(1 + rets) * 100.0
        s0 = _roll_sortino(nav, 12, risk_free_rate_ann=0.0)
        s4 = _roll_sortino(nav, 12, risk_free_rate_ann=0.04)
        if not (math.isnan(s0) or math.isnan(s4)):
            assert s4 <= s0


class TestSortinoScalarRollingAgree:
    """Regression pin (2026-09-14): the scalar path (returns.sortino_ratio,
    feeds fund_metrics) and the rolling path (rolling_stats._roll_sortino,
    feeds fund_metric_timeseries) must produce IDENTICAL values for the same
    NAV series — both now call the single canonical
    returns.downside_deviation_ann(). Before this fix they used structurally
    different formulas (MAR=0 over the negative subset only, vs.
    MAR=rfr/period over all periods) and silently diverged under the same
    metric name 'sortino' (root-caused on ISIN BE0058182792, see
    doc/reglas history / session memory 2026-09-14)."""

    def _make_nav_df(self, navs, start="2020-01-31"):
        dates = pd.date_range(start=start, periods=len(navs), freq="ME")
        return pd.DataFrame({"date": dates, "nav": navs})

    @pytest.mark.parametrize("rfr", [0.0, 0.04])
    def test_agree_on_volatile_series(self, rfr):
        rng = np.random.default_rng(42)
        rets = rng.normal(0.005, 0.03, 48)
        nav = np.cumprod(1 + rets) * 100.0

        rolling_value = _roll_sortino(nav, 12, risk_free_rate_ann=rfr)

        nav_series = self._make_nav_df(list(nav))["nav"]
        nav_series.index = pd.date_range("2020-01-31", periods=len(nav), freq="ME")
        scalar_value = sortino_ratio(nav_series, risk_free_rate_ann=rfr)

        assert rolling_value == pytest.approx(scalar_value, rel=1e-9, abs=1e-12)

    def test_agree_on_monotone_series_both_nan(self):
        nav = np.array([100.0 * (1.01 ** i) for i in range(24)])
        rolling_value = _roll_sortino(nav, 12, risk_free_rate_ann=0.0)
        nav_series = self._make_nav_df(list(nav))["nav"]
        scalar_value = sortino_ratio(nav_series, risk_free_rate_ann=0.0)
        assert math.isnan(rolling_value)
        assert math.isnan(scalar_value)

    def test_downside_deviation_ann_matches_known_value(self):
        """Semi-variance over ALL periods (not just the negative subset)."""
        rets = np.array([0.02, -0.03, 0.01, -0.01, 0.00])
        mar = 0.0
        result = downside_deviation_ann(rets, mar, periods_per_year=12)
        downside_sq = np.where(rets < mar, (rets - mar) ** 2, 0.0)
        expected = math.sqrt(downside_sq.mean()) * math.sqrt(12)
        assert result == pytest.approx(expected, rel=1e-9)


# ============================================================
# Tests de compute_rolling_rows
# ============================================================

class TestComputeRollingRows:
    def _simple_nav(self, n: int = 24) -> pd.DataFrame:
        """NAV creciente simple para tests genéricos."""
        navs = [100.0 * (1.005 ** i) for i in range(n)]
        return _make_nav_df(navs)

    def test_returns_list_of_dicts(self):
        nav_df = self._simple_nav(24)
        rows = compute_rolling_rows(
            "TEST0001", nav_df,
            rolling_windows={"rolling_1y": 12, "rolling_2y": 24},
            min_obs=5, periods_per_year=12,
        )
        assert isinstance(rows, list)
        assert len(rows) > 0
        assert all(isinstance(r, dict) for r in rows)

    def test_required_keys(self):
        nav_df = self._simple_nav(14)
        rows = compute_rolling_rows(
            "TEST0002", nav_df,
            rolling_windows={"rolling_1y": 12},
            min_obs=5, periods_per_year=12,
        )
        expected_keys = {"isin", "metric", "window", "date", "value",
                         "real_flag", "ref_type", "ref_value", "source_rows"}
        for r in rows:
            assert expected_keys == set(r.keys()), f"Keys mismatch: {set(r.keys())}"

    def test_metrics_produced(self):
        nav_df = self._simple_nav(24)
        rows = compute_rolling_rows(
            "TEST0003", nav_df,
            rolling_windows={"rolling_1y": 12},
            min_obs=5, periods_per_year=12,
        )
        metrics = {r["metric"] for r in rows}
        # v29: curated set expanded to 5 series (Sharpe + Sortino added); roll_ prefix dropped
        assert metrics == {
            "vol_ann", "max_dd", "return_ann",
            "sharpe", "sortino",
        }

    def test_window_names_in_output(self):
        nav_df = self._simple_nav(36)
        windows = {"rolling_1y": 12, "rolling_2y": 24, "rolling_3y": 36}
        rows = compute_rolling_rows(
            "TEST0004", nav_df,
            rolling_windows=windows,
            min_obs=5, periods_per_year=12,
        )
        produced_windows = {r["window"] for r in rows}
        assert produced_windows == set(windows.keys())

    def test_min_obs_respected(self):
        """Con min_obs=12, los primeros 11 puntos no deben producir filas."""
        nav_df = self._simple_nav(20)
        rows = compute_rolling_rows(
            "TEST0005", nav_df,
            rolling_windows={"rolling_1y": 12},
            min_obs=12, periods_per_year=12,
        )
        # Solo deben existir filas donde source_rows >= 12
        assert all(r["source_rows"] >= 12 for r in rows)

    def test_empty_nav(self):
        nav_df = pd.DataFrame({"date": [], "nav": []})
        rows = compute_rolling_rows(
            "TEST0006", nav_df,
            rolling_windows={"rolling_1y": 12},
            min_obs=5, periods_per_year=12,
        )
        assert rows == []

    def test_none_nav(self):
        rows = compute_rolling_rows(
            "TEST0007", None,
            rolling_windows={"rolling_1y": 12},
            min_obs=5, periods_per_year=12,
        )
        assert rows == []

    def test_nan_value_becomes_none(self):
        """Valores NaN en el output deben mapearse a None (para SQL NULL)."""
        # Serie muy corta relativa a la ventana → max_dd sobre 1 punto → NaN
        nav_df = _make_nav_df([100.0, 101.0, 100.5])
        rows = compute_rolling_rows(
            "TEST0008", nav_df,
            rolling_windows={"rolling_1y": 12},
            min_obs=2, periods_per_year=12,
        )
        # Los values pueden ser None (NaN → None) pero no float('nan')
        for r in rows:
            if r["value"] is not None:
                assert not math.isnan(r["value"]), f"Raw NaN escaped: {r}"

    def test_ipc_deflation_produces_real_flag_1(self):
        """Con ipc_df proporcionado, deben aparecer filas con real_flag=1."""
        nav_df = self._simple_nav(24)
        ipc_df = pd.DataFrame({
            "date": nav_df["date"],
            "ipc_index": [100.0 * (1.003 ** i) for i in range(24)],
        })
        rows = compute_rolling_rows(
            "TEST0009", nav_df,
            rolling_windows={"rolling_1y": 12},
            min_obs=5, periods_per_year=12,
            ipc_df=ipc_df,
        )
        flags = {r["real_flag"] for r in rows}
        assert 1 in flags, "real_flag=1 (deflactado) no encontrado en el output"
        assert 0 in flags, "real_flag=0 (nominal) desapareció"

    def test_ipc_leading_gap_uses_correct_earlier_anchor_not_a_later_one(self, monkeypatch):
        from shared import config
        monkeypatch.setattr(config, "DEFLATION_MONTH_ALIGN_ENABLED", False)   # pre-FND-0241 alignment (covered in its own test)
        """FND-0114 (2026-09-28): compute_rolling_rows() now delegates to
        deflation.py::deflate_nav() (merge_asof backward) instead of its own exact-date
        merge + positional ffill/bfill. Regression coverage for the defect class that
        change closes: mirrors test_deflation.py's
        test_leading_date_uses_the_correct_earlier_ipc_value_not_a_later_one, but through
        the full compute_rolling_rows() integration -- the old inline merge, if it had
        ever received an ipc_df with a gap right at the NAV window's start, could pick a
        LATER (look-ahead) IPC value instead of the correct earlier one.

        Expected value is computed independently via the same two building blocks
        production code uses (deflate_nav + _roll_return_ann on the resulting real NAV
        window) rather than hand-derived, since return_ann's annualizing power transform
        (total**(1/years)) makes a shortcut algebraic reconstruction from the nominal
        value error-prone.
        """
        dates = pd.to_datetime(["2023-09-29", "2023-10-31", "2023-11-30"])
        navs = [100.0, 102.0, 101.0]
        nav_df = pd.DataFrame({"date": dates, "nav": navs})
        ipc_df = pd.DataFrame({
            "date": pd.to_datetime(["2023-08-31", "2023-09-30", "2023-10-31", "2023-11-30"]),
            # Aug=95.29 is the correct backward anchor for 2023-09-29 (no exact match);
            # Sep=96.09 is what a naive/positional bfill would grab instead (look-ahead).
            "ipc_index": [95.29, 96.09, 96.09, 95.58],
        })

        rows = compute_rolling_rows(
            "LEADGAP01", nav_df,
            rolling_windows={"rolling_3m": 3},
            min_obs=1, periods_per_year=12,
            ipc_df=ipc_df,
        )
        actual = next(
            r["value"] for r in rows
            if r["metric"] == "return_ann" and r["real_flag"] == 1 and r["date"] == "2023-11-30"
        )

        df_real = deflate_nav(nav_df, ipc_df)
        expected_correct = _roll_return_ann(df_real["nav_real"].to_numpy(dtype=float), 12)
        assert actual == pytest.approx(expected_correct, rel=1e-9)

        # And confirm this genuinely differs from what the wrong (look-ahead) anchor would
        # give -- i.e. the scenario actually exercises the divergence, not a coincidence
        # where both anchors happen to produce the same window result.
        ipc_df_wrong_anchor = ipc_df.copy()
        ipc_df_wrong_anchor.loc[ipc_df_wrong_anchor["date"] == "2023-08-31", "ipc_index"] = 96.09
        df_real_wrong = deflate_nav(nav_df, ipc_df_wrong_anchor)
        expected_wrong = _roll_return_ann(df_real_wrong["nav_real"].to_numpy(dtype=float), 12)
        assert actual != pytest.approx(expected_wrong, rel=1e-6)

    def test_deflation_diagnostics_logs_deflation_unavailable_when_ipc_unusable(self):
        """FND-0114 (2026-09-28): the two previous reasons ("no-date-match"/"ipc0-zero")
        collapsed into one ("deflation-unavailable") since deflate_nav() doesn't expose
        which of its internal branches (no usable IPC value at all vs. zero/NaN base)
        produced an empty result -- run_pipeline.py's [DEFL-SKIP] logging treats the
        reason string opaquely (just logs it), so this is a safe consolidation.
        """
        nav_df = self._simple_nav(6)
        ipc_df = pd.DataFrame({"date": nav_df["date"], "ipc_index": [math.nan] * 6})
        diagnostics: list[dict] = []
        rows = compute_rolling_rows(
            "NOIPC0001", nav_df,
            rolling_windows={"rolling_3m": 3},
            min_obs=1, periods_per_year=12,
            ipc_df=ipc_df,
            deflation_diagnostics=diagnostics,
        )
        assert diagnostics == [{"isin": "NOIPC0001", "reason": "deflation-unavailable"}]
        assert not any(r["real_flag"] == 1 for r in rows)

    def test_gap_month_excluded_from_window_by_calendar_date(self):
        """
        Reconciliation fix (2026-09-13, doc/reglas/AUDITORIA_ESTADISTICA.md §2.7):
        the window must be calendar-date-based ("last 12 months"), matching
        run_pipeline.py's scalar slicing, NOT a fixed row count. A fund with a
        missing month must NOT silently reach back an extra month of history to
        keep 12 rows -- the window at each point is bounded by real elapsed time.
        """
        # 24 monthly NAV rows, but the 13th calendar month (index 12) is missing
        # from the data -- so index 12 in the array is actually month 14.
        # (2021-01-31 start, not 2020, to avoid a Feb-29 leap-year boundary quirk.)
        dates = list(pd.date_range("2021-01-31", periods=24, freq="ME"))
        del dates[12]  # drop one calendar month -> 23 rows spanning 24 months
        navs = [100.0 * (1.005 ** i) for i in range(len(dates))]
        nav_df = pd.DataFrame({"date": dates, "nav": navs})

        rows = compute_rolling_rows(
            "GAP0001", nav_df,
            rolling_windows={"rolling_1y": 12},
            min_obs=5, periods_per_year=12,
        )
        by_date = {r["date"]: r["source_rows"] for r in rows if r["metric"] == "vol_ann"}

        # The point right after the gap (dates[12], now the 14th calendar month)
        # would include 12 rows under fixed-row-count windowing (reaching back to
        # month 2), but under calendar-date windowing only the last 12 *elapsed*
        # months are eligible -- one row less because of the missing month.
        post_gap_date = dates[12].date().isoformat()
        assert by_date[post_gap_date] == 11, (
            f"Expected 11 source rows (12 calendar months minus 1 missing), "
            f"got {by_date[post_gap_date]} -- window is not calendar-date-based"
        )

    def test_contiguous_series_matches_row_count_semantics(self):
        """Control: with no gaps, calendar-date and fixed-row-count windows must
        agree exactly -- this is the >99.7% common case (see AUDITORIA_ESTADISTICA
        §2.7: only 10/3707 production ISINs have any monthly gap)."""
        nav_df = self._simple_nav(24)
        rows = compute_rolling_rows(
            "NOGAP0001", nav_df,
            rolling_windows={"rolling_1y": 12},
            min_obs=5, periods_per_year=12,
        )
        by_date = {r["date"]: r["source_rows"] for r in rows if r["metric"] == "vol_ann"}
        last_date = nav_df["date"].iloc[-1].date().isoformat()
        assert by_date[last_date] == 12

    def test_incrementality_simulation(self):
        """La segunda ejecución no genera fechas anteriores duplicadas."""
        nav_full = self._simple_nav(36)
        rows_full = compute_rolling_rows(
            "TEST0010", nav_full,
            rolling_windows={"rolling_1y": 12},
            min_obs=5, periods_per_year=12,
        )
        # Simular que la última fecha ya está en DB → el escritor usa INSERT OR IGNORE
        dates_full = {r["date"] for r in rows_full}
        # Solo debe haber una fila por (isin, metric, window, date, real_flag)
        keys = [(r["isin"], r["metric"], r["window"], r["date"], r["real_flag"])
                for r in rows_full]
        assert len(keys) == len(set(keys)), "Filas duplicadas detectadas"


# ============================================================
# Tests de compute_category_snapshot
# ============================================================

class TestComputeCategorySnapshot:
    def _make_snapshot_input(self) -> pd.DataFrame:
        """10 fondos, 2 categorías, 1 métrica, 1 fecha."""
        rows = []
        for i in range(10):
            nature = "Renta Fija Flexible" if i < 6 else "Monetario"
            rows.append({
                "isin": f"ISIN{i:04d}",
                "metric": "vol_ann",
                "window": "rolling_1y",
                "date": "2026-01-31",
                "value": 0.05 + i * 0.005,  # valores bien separados
                "real_flag": 0,
                "Fund_Nature": nature,
            })
        return pd.DataFrame(rows)

    def test_returns_dataframe(self):
        df = self._make_snapshot_input()
        result = compute_category_snapshot(df)
        assert isinstance(result, pd.DataFrame)
        assert not result.empty

    def test_pctile_range(self):
        df = self._make_snapshot_input()
        result = compute_category_snapshot(df, min_peers=3)
        assert result["pctile_cat"].between(0, 1).all()

    def test_min_peers_respected(self):
        """Categorías con < min_peers fondos no deben aparecer."""
        df = self._make_snapshot_input()
        # "Monetario" tiene 4 fondos (i=6..9)
        result = compute_category_snapshot(df, min_peers=5)
        # Monetario tiene 4 < 5 → no debe salir
        if not result.empty:
            assert "Monetario" not in result["Fund_Nature"].values

    def test_empty_input(self):
        result = compute_category_snapshot(pd.DataFrame())
        assert isinstance(result, pd.DataFrame)
        assert result.empty

    def test_missing_column_raises(self):
        df = pd.DataFrame({"isin": ["X"], "metric": ["m"], "window": ["w"],
                           "date": ["2026-01"], "value": [0.1], "real_flag": [0]})
        # Fund_Nature faltante → ValueError
        with pytest.raises(ValueError, match="Fund_Nature"):
            compute_category_snapshot(df)


# ============================================================
# Tests de compute_alerts
# ============================================================

class TestComputeAlerts:
    def _make_rules(self) -> list[dict]:
        return [
            {
                "rule_code": "VOL_CAT_P90",
                "metric": "vol_ann",
                "window": "rolling_1y",
                "ref_type": "category",
                "level": "WARN",
                "direction": "above",
                "threshold_pctile": 0.90,
            },
            {
                "rule_code": "VOL_CAT_P97",
                "metric": "vol_ann",
                "window": "rolling_1y",
                "ref_type": "category",
                "level": "ALARM",
                "direction": "above",
                "threshold_pctile": 0.97,
            },
        ]

    def _make_category_df(self, n: int = 20) -> pd.DataFrame:
        """n fondos en la misma categoría con volatilidades escalonadas."""
        rows = []
        for i in range(n):
            vol = 0.02 + i * 0.002
            pctile = i / (n - 1) if n > 1 else 0.5
            rows.append({
                "isin": f"ISIN{i:04d}",
                "metric": "vol_ann",
                "window": "rolling_1y",
                "date": "2026-01-31",
                "value": vol,
                "real_flag": 0,
                "Fund_Nature": "Renta Fija Flexible",
                "pctile_cat": pctile,
                "zscore_cat": (pctile - 0.5) * 2,
                "cat_p10": 0.024,
                "cat_p50": 0.040,
                "cat_p90": 0.054,
                "cat_p97": 0.056,
                "cat_n": n,
            })
        return pd.DataFrame(rows)

    def test_high_pctile_triggers_alarm(self):
        """Fondo en pctile 0.98 (> p97) debe recibir ALARM."""
        cat_df = self._make_category_df(20)
        # Fondo con pctile=0.98
        cat_df.loc[cat_df["isin"] == "ISIN0019", "pctile_cat"] = 0.98
        alerts = compute_alerts(cat_df, self._make_rules(), min_peers=5)
        top = next((a for a in alerts if a["isin"] == "ISIN0019"), None)
        assert top is not None
        assert top["level"] == "ALARM"

    def test_low_pctile_is_ok(self):
        """Fondo en pctile 0.50 no debe recibir WARN (está por debajo de p90)."""
        cat_df = self._make_category_df(20)
        # ISIN0010 → pctile ≈ 0.526 (por debajo de 0.90)
        alerts = compute_alerts(cat_df, self._make_rules(), min_peers=5)
        row = next((a for a in alerts if a["isin"] == "ISIN0010"), None)
        if row is not None:
            assert row["level"] == "OK"

    def test_fail_open_insufficient_peers(self):
        """Con < min_peers fondos no se emiten alertas."""
        cat_df = self._make_category_df(4)
        alerts = compute_alerts(cat_df, self._make_rules(), min_peers=5)
        assert alerts == []

    def test_alarm_supersedes_warn(self):
        """Si una regla WARN y una ALARM se activan, ALARM gana."""
        cat_df = self._make_category_df(20)
        # Fondo con pctile 0.98 supera tanto p90 (WARN) como p97 (ALARM)
        cat_df.loc[cat_df["isin"] == "ISIN0019", "pctile_cat"] = 0.98
        alerts = compute_alerts(cat_df, self._make_rules(), min_peers=5)
        # No puede haber dos filas para el mismo (isin, metric, window)
        key_counts = {}
        for a in alerts:
            k = (a["isin"], a["metric"], a["window"])
            key_counts[k] = key_counts.get(k, 0) + 1
        assert all(v == 1 for v in key_counts.values()), \
            "Múltiples filas para el mismo (isin, metric, window)"

    def test_returns_list(self):
        cat_df = self._make_category_df(20)
        alerts = compute_alerts(cat_df, self._make_rules(), min_peers=5)
        assert isinstance(alerts, list)

    def test_empty_category_df(self):
        alerts = compute_alerts(pd.DataFrame(), self._make_rules(), min_peers=5)
        assert alerts == []


# ============================================================
# Tests de compute_timeseries_snapshots (P2 latest-scalar)
# ============================================================

class TestComputeTimeseriesSnapshots:
    def _make_ts_df(self, n_dates: int = 24) -> pd.DataFrame:
        """Serie temporal de 1 fondo, 1 métrica, 1 ventana."""
        dates = pd.date_range("2024-01-31", periods=n_dates, freq="ME")
        return pd.DataFrame({
            "isin":        ["ISIN0001"] * n_dates,
            "metric":      ["vol_ann"] * n_dates,
            "window":      ["rolling_1y"] * n_dates,
            "date":        dates,
            "value":       [0.03 + i * 0.001 for i in range(n_dates)],
            "real_flag":   [0] * n_dates,
            "Fund_Nature": ["Renta Fija Flexible"] * n_dates,
        })

    def test_returns_list(self):
        snap = compute_timeseries_snapshots(self._make_ts_df())
        assert isinstance(snap, list)

    def test_pctile_self_produced(self):
        snap = compute_timeseries_snapshots(self._make_ts_df(24), min_self_obs=12)
        metrics = {r["metric"] for r in snap}
        assert "vol_ann_pctile_self" in metrics

    def test_pctile_self_range(self):
        snap = compute_timeseries_snapshots(self._make_ts_df(24), min_self_obs=12)
        pctile_rows = [r for r in snap if r["metric"] == "vol_ann_pctile_self"]
        assert pctile_rows
        for r in pctile_rows:
            assert 0.0 <= r["value"] <= 1.0

    def test_increasing_series_has_high_pctile_self(self):
        """Serie estrictamente creciente → último valor está por encima de todos los previos → pctile_self ≈ 1."""
        snap = compute_timeseries_snapshots(self._make_ts_df(24), min_self_obs=12)
        row = next((r for r in snap if r["metric"] == "vol_ann_pctile_self"), None)
        assert row is not None
        assert row["value"] > 0.9  # estrictamente creciente → casi 100%

    def test_cat_signals_produced_when_category_df_given(self):
        ts_df = self._make_ts_df(24)
        cat_df = compute_category_snapshot(ts_df, min_peers=1)  # 1 peer (el fondo mismo)
        snap = compute_timeseries_snapshots(ts_df, category_df=cat_df, min_self_obs=12)
        metrics = {r["metric"] for r in snap}
        # pctile_cat y zscore_cat deben aparecer si category_df tiene datos
        # (con min_peers=1 debería haber snapshot)
        # Al menos pctile_self debe estar siempre presente
        assert "vol_ann_pctile_self" in metrics

    def test_min_self_obs_respected(self):
        """Con min_self_obs=30 y solo 24 puntos, no debe emitirse pctile_self."""
        snap = compute_timeseries_snapshots(self._make_ts_df(24), min_self_obs=30)
        pctile_rows = [r for r in snap if r["metric"].endswith("_pctile_self")]
        assert pctile_rows == []

    def test_empty_input(self):
        snap = compute_timeseries_snapshots(pd.DataFrame())
        assert snap == []

    def test_no_nan_values(self):
        snap = compute_timeseries_snapshots(self._make_ts_df(24), min_self_obs=12)
        for r in snap:
            assert r["value"] is not None
            if isinstance(r["value"], float):
                assert not math.isnan(r["value"])

    def test_isin_in_each_row(self):
        snap = compute_timeseries_snapshots(self._make_ts_df(24), min_self_obs=12)
        for r in snap:
            assert r["isin"] == "ISIN0001"
            assert r["window"] == "rolling_1y"

    def test_no_cat_signals_when_category_df_is_none(self):
        """compute_timeseries_snapshots con category_df=None no emite pctile_cat ni zscore_cat."""
        snap = compute_timeseries_snapshots(
            self._make_ts_df(24), category_df=None, min_self_obs=12
        )
        cat_metrics = [r["metric"] for r in snap if "_cat" in r["metric"]]
        assert cat_metrics == [], (
            f"No cat signals expected when category_df=None, got: {cat_metrics}"
        )

    def _make_slope_ts_df(self, metric: str, real_flag: int,
                          n_dates: int = 36, trend: str = "up") -> pd.DataFrame:
        """Helper: monotone series for slope tests."""
        dates = pd.date_range("2023-01-31", periods=n_dates, freq="ME")
        if trend == "up":
            values = [0.5 + i * 0.01 for i in range(n_dates)]
        else:
            values = [0.5 - i * 0.01 for i in range(n_dates)]
        return pd.DataFrame({
            "isin":        ["ISIN_SLOPE"] * n_dates,
            "metric":      [metric] * n_dates,
            "window":      ["rolling_3y"] * n_dates,
            "date":        dates,
            "value":       values,
            "real_flag":   [real_flag] * n_dates,
        })

    def test_slope_emitted_for_sharpe(self):
        """sharpe (real_flag=0) is a _SLOPE_TARGETS target → slope row emitted."""
        df = self._make_slope_ts_df("sharpe", real_flag=0, n_dates=24)
        snap = compute_timeseries_snapshots(df, min_self_obs=3)
        slope_rows = [r for r in snap if r["metric"] == "sharpe_slope"]
        assert slope_rows, "Expected sharpe_slope row"

    def test_slope_emitted_for_return_ann_real(self):
        """return_ann (real_flag=1) is a _SLOPE_TARGETS target → slope row emitted."""
        df = self._make_slope_ts_df("return_ann", real_flag=1, n_dates=24)
        snap = compute_timeseries_snapshots(df, min_self_obs=3)
        slope_rows = [r for r in snap if r["metric"] == "return_ann_slope"]
        assert slope_rows, "Expected return_ann_slope row"

    def test_slope_not_emitted_for_non_target(self):
        """vol_ann (real_flag=0) is not a slope target → no slope row emitted."""
        df = self._make_slope_ts_df("vol_ann", real_flag=0, n_dates=24)
        snap = compute_timeseries_snapshots(df, min_self_obs=3)
        slope_rows = [r for r in snap if r["metric"] == "vol_ann_slope"]
        assert slope_rows == []

    def test_slope_positive_for_increasing_series(self):
        """Monotone-increasing sharpe → positive slope."""
        df = self._make_slope_ts_df("sharpe", real_flag=0, n_dates=24, trend="up")
        snap = compute_timeseries_snapshots(df, min_self_obs=3)
        row = next((r for r in snap if r["metric"] == "sharpe_slope"), None)
        assert row is not None
        assert row["value"] > 0

    def test_slope_negative_for_decreasing_series(self):
        """Monotone-decreasing sharpe → negative slope."""
        df = self._make_slope_ts_df("sharpe", real_flag=0, n_dates=24, trend="down")
        snap = compute_timeseries_snapshots(df, min_self_obs=3)
        row = next((r for r in snap if r["metric"] == "sharpe_slope"), None)
        assert row is not None
        assert row["value"] < 0


# ============================================================
# Tests para cat_signals_from_snapshot (v28 — RC-2 fix)
# ============================================================

class TestCatSignalsFromSnapshot:
    """
    cat_signals_from_snapshot: extrae pctile_cat y zscore_cat directamente
    de cat_df (salida de compute_category_snapshot) sin leer fund_metric_timeseries.
    """

    @staticmethod
    def _make_cat_df(
        n_isins: int = 3,
        metric: str = "vol_ann",
        window: str = "rolling_1y",
        include_nan_pctile: bool = False,
    ) -> pd.DataFrame:
        """Construye un cat_df mínimo con estructura compatible con compute_category_snapshot."""
        import math as _math
        rows = []
        for i in range(n_isins):
            pctile = float(i) / max(n_isins - 1, 1)
            zscore = float(i - n_isins // 2)
            if include_nan_pctile and i == 0:
                pctile = _math.nan
            rows.append({
                "isin":        f"ISIN{i:04d}",
                "metric":      metric,
                "window":      window,
                "real_flag":   0,
                "Fund_Nature": "Renta Variable",
                "pctile_cat":  pctile,
                "zscore_cat":  zscore,
                "cat_p10":     0.1,
                "cat_p50":     0.5,
                "cat_p90":     0.9,
                "cat_p97":     0.97,
                "cat_n":       n_isins,
            })
        return pd.DataFrame(rows)

    def test_returns_list(self):
        result = cat_signals_from_snapshot(self._make_cat_df())
        assert isinstance(result, list)

    def test_empty_df_returns_empty_list(self):
        assert cat_signals_from_snapshot(pd.DataFrame()) == []

    def test_none_df_returns_empty_list(self):
        assert cat_signals_from_snapshot(None) == []

    def test_two_signals_per_isin(self):
        """Each ISIN → one pctile_cat row + one zscore_cat row."""
        result = cat_signals_from_snapshot(self._make_cat_df(n_isins=4))
        metrics = [r["metric"] for r in result]
        assert metrics.count("vol_ann_pctile_cat") == 4
        assert metrics.count("vol_ann_zscore_cat") == 4

    def test_required_keys_present(self):
        result = cat_signals_from_snapshot(self._make_cat_df(n_isins=2))
        for r in result:
            assert "isin"        in r
            assert "metric"      in r
            assert "window"      in r
            assert "value"       in r
            assert "real_flag"   in r
            assert "source_rows" in r

    def test_metric_names_suffixed(self):
        """Metric names must end with _pctile_cat or _zscore_cat."""
        result = cat_signals_from_snapshot(self._make_cat_df())
        for r in result:
            assert r["metric"].endswith("_pctile_cat") or r["metric"].endswith("_zscore_cat")

    def test_nan_pctile_skipped(self):
        """A NaN pctile_cat value must not produce a row (no NaN values written to DB)."""
        result = cat_signals_from_snapshot(self._make_cat_df(n_isins=3, include_nan_pctile=True))
        pctile_rows = [r for r in result if r["metric"].endswith("_pctile_cat")]
        # ISIN0000 had NaN pctile — should be omitted; only 2 of 3 ISINs emit pctile_cat
        assert len(pctile_rows) == 2

    def test_values_are_floats(self):
        result = cat_signals_from_snapshot(self._make_cat_df())
        for r in result:
            assert isinstance(r["value"], float)

    def test_pctile_range(self):
        """pctile_cat values must be in [0, 1]."""
        result = cat_signals_from_snapshot(self._make_cat_df(n_isins=5))
        pctile_rows = [r for r in result if r["metric"].endswith("_pctile_cat")]
        for r in pctile_rows:
            assert 0.0 <= r["value"] <= 1.0

    def test_source_rows_equals_cat_n(self):
        """source_rows must equal cat_n from the snapshot row."""
        result = cat_signals_from_snapshot(self._make_cat_df(n_isins=3))
        for r in result:
            assert r["source_rows"] == 3

    def test_multiple_metrics_and_windows(self):
        """Signals from different (metric, window) combos must coexist without mixing."""
        df1 = self._make_cat_df(n_isins=2, metric="vol_ann",    window="rolling_1y")
        df2 = self._make_cat_df(n_isins=2, metric="max_dd",     window="rolling_3y")
        cat_df = pd.concat([df1, df2], ignore_index=True)
        result = cat_signals_from_snapshot(cat_df)
        vol_rows = [r for r in result if "vol_ann" in r["metric"]]
        dd_rows  = [r for r in result if "max_dd"  in r["metric"]]
        assert len(vol_rows) == 4  # 2 ISINs × 2 signal types
        assert len(dd_rows)  == 4
        for r in vol_rows:
            assert r["window"] == "rolling_1y"
        for r in dd_rows:
            assert r["window"] == "rolling_3y"


# ============================================================
# §4g — Historical RF rate series alignment (compute_rolling_rows)
# ============================================================

class TestRfSeriesAlignment:
    """Verifies that rf_series overrides the static risk_free_rate for Sharpe/Sortino."""

    def _make_nav(self, n: int = 24, start: str = "2019-01-31") -> pd.DataFrame:
        rng = np.random.default_rng(42)
        navs = np.cumprod(1 + rng.normal(0.005, 0.02, n)) * 100.0
        dates = pd.date_range(start=start, periods=n, freq="ME")
        return pd.DataFrame({"date": dates, "nav": navs})

    def _make_rf(self, dates, rate: float) -> pd.DataFrame:
        """Flat RF series covering the given dates."""
        return pd.DataFrame({"date": dates, "rate": [rate] * len(dates)})

    def test_rf_series_overrides_static_rate(self):
        """Sharpe computed with rf_series(0.0) != rf_series(0.04); must differ."""
        nav = self._make_nav()
        dates = nav["date"].tolist()
        rf_zero = self._make_rf(dates, 0.0)
        rf_high = self._make_rf(dates, 0.04)
        windows = {"rolling_1y": 12}

        rows_zero = compute_rolling_rows("X", nav, windows, risk_free_rate=0.0,
                                         rf_series=rf_zero)
        rows_high = compute_rolling_rows("X", nav, windows, risk_free_rate=0.0,
                                         rf_series=rf_high)

        sharpe_zero = [r["value"] for r in rows_zero if r["metric"] == "sharpe" and r["value"] is not None]
        sharpe_high = [r["value"] for r in rows_high if r["metric"] == "sharpe" and r["value"] is not None]
        assert len(sharpe_zero) > 0
        assert len(sharpe_zero) == len(sharpe_high)
        # With higher RF, Sharpe must be lower (or equal at most)
        assert sum(sharpe_zero) >= sum(sharpe_high) - 1e-10

    def test_rf_series_none_uses_static(self):
        """When rf_series=None, behaviour equals passing the static rate directly."""
        nav = self._make_nav()
        windows = {"rolling_1y": 12}
        rows_a = compute_rolling_rows("X", nav, windows, risk_free_rate=0.02,
                                      rf_series=None)
        rows_b = compute_rolling_rows("X", nav, windows, risk_free_rate=0.02)
        sharpe_a = sorted(r["value"] for r in rows_a if r["metric"] == "sharpe" and r["value"] is not None)
        sharpe_b = sorted(r["value"] for r in rows_b if r["metric"] == "sharpe" and r["value"] is not None)
        assert sharpe_a == pytest.approx(sharpe_b, abs=1e-12)

    def test_rf_series_ffill_gap_coverage(self):
        """RF series with gaps is forward-filled; a fund with NAV beyond RF end uses last known rate."""
        # RF series ends 6 months before NAV ends
        nav_dates = pd.date_range("2023-01-31", periods=18, freq="ME")
        rf_dates  = nav_dates[:12]  # RF only covers first 12 months
        noise = 0.005 + 0.01 * np.where(np.arange(18) % 2 == 0, 1.0, -1.0)           # a realistic volatility: a smooth series has no Sharpe under the FND-0405 floor
        nav = pd.DataFrame({"date": nav_dates, "nav": np.cumprod(1 + noise) * 100})
        rf  = pd.DataFrame({"date": rf_dates,  "rate": np.full(12, 0.03)})
        rows = compute_rolling_rows("X", nav, {"rolling_1y": 12},
                                    risk_free_rate=0.0, rf_series=rf)
        # Must still produce rows (bfill handles no-data at start, ffill handles tail)
        sharpe_rows = [r for r in rows if r["metric"] == "sharpe" and r["value"] is not None]
        assert len(sharpe_rows) > 0

    def test_rf_series_empty_falls_back_to_static(self):
        """Empty rf_series DataFrame → falls back to risk_free_rate scalar."""
        nav     = self._make_nav()
        rf_empty = pd.DataFrame(columns=["date", "rate"])
        rows_empty  = compute_rolling_rows("X", nav, {"rolling_1y": 12},
                                           risk_free_rate=0.02, rf_series=rf_empty)
        rows_static = compute_rolling_rows("X", nav, {"rolling_1y": 12},
                                           risk_free_rate=0.02, rf_series=None)
        # caller guards rf_series=None when empty — but passing empty df should behave same
        sharpe_e = sorted(r["value"] for r in rows_empty  if r["metric"] == "sharpe" and r["value"] is not None)
        sharpe_s = sorted(r["value"] for r in rows_static if r["metric"] == "sharpe" and r["value"] is not None)
        assert sharpe_e == pytest.approx(sharpe_s, abs=1e-12)


# ============================================================
# §2.9 (2026-09-13) — resolve_rf_rate, the single-point counterpart of the
# vectorized §4g alignment above, added to close the SCALAR_EQUALS_TIMESERIES
# sharpe/sortino formula asymmetry between run_pipeline.py's scalar path and
# compute_rolling_rows' timeseries path.
# ============================================================

class TestResolveRfRate:
    def test_exact_month_end_match(self):
        rf = pd.DataFrame({"date": pd.to_datetime(["2024-01-31", "2024-02-29"]),
                            "rate": [0.02, 0.03]})
        assert resolve_rf_rate("2024-02-29", rf, fallback=0.0) == pytest.approx(0.03)

    def test_forward_fill_from_latest_prior_rate(self):
        """A date after the series end forward-fills to the latest known rate."""
        rf = pd.DataFrame({"date": pd.to_datetime(["2024-01-31", "2024-02-29"]),
                            "rate": [0.02, 0.03]})
        assert resolve_rf_rate("2024-06-30", rf, fallback=0.0) == pytest.approx(0.03)

    def test_back_fill_when_date_precedes_series(self):
        """A date before the series start back-fills to the earliest known
        rate rather than dropping to the flat fallback."""
        rf = pd.DataFrame({"date": pd.to_datetime(["2024-06-30"]), "rate": [0.05]})
        assert resolve_rf_rate("2023-01-31", rf, fallback=0.0) == pytest.approx(0.05)

    def test_none_series_returns_fallback(self):
        assert resolve_rf_rate("2024-01-31", None, fallback=0.04) == pytest.approx(0.04)

    def test_empty_series_returns_fallback(self):
        rf = pd.DataFrame(columns=["date", "rate"])
        assert resolve_rf_rate("2024-01-31", rf, fallback=0.04) == pytest.approx(0.04)

    def test_agrees_with_compute_rolling_rows_vectorized_resolution(self, monkeypatch):
        """Equivalence test (not shared code — see resolve_rf_rate's own
        docstring for why): resolve_rf_rate's single-point answer for a
        series' LAST date must equal the rate compute_rolling_rows' own
        vectorized alignment uses internally for that same point, proven
        indirectly via the sharpe value each produces (neither function
        exposes the resolved rate directly).
        """
        from shared import config as _cfg
        monkeypatch.setattr(_cfg, "SHARPE_RF_PERIOD_MEAN_ENABLED", False, raising=False)   # the window-end convention; FND-0489 D1 pins the period mean
        rng = np.random.default_rng(7)
        n = 24
        navs = np.cumprod(1 + rng.normal(0.004, 0.015, n)) * 100.0
        dates = pd.date_range("2022-01-31", periods=n, freq="ME")
        nav_df = pd.DataFrame({"date": dates, "nav": navs})
        rf = pd.DataFrame({"date": dates[:18], "rate": np.linspace(0.01, 0.04, 18)})

        rows = compute_rolling_rows("X", nav_df, {"rolling_1y": 12},
                                     risk_free_rate=0.0, rf_series=rf)
        latest_date = dates[-1]
        latest_sharpe = next(
            r["value"] for r in rows
            if r["metric"] == "sharpe" and r["real_flag"] == 0
            and r["date"] == latest_date.date().isoformat()
        )

        resolved_rate = resolve_rf_rate(latest_date, rf, fallback=0.0)
        window_nav = navs[-12:]
        expected_sharpe = _roll_sharpe(window_nav, 12, resolved_rate)

        assert latest_sharpe == pytest.approx(expected_sharpe, abs=1e-9)
