# proyecto2/src/readers/db_readers.py
# -*- coding: utf-8 -*-
"""
Lectores de BD para el pipeline P2.

Funciones de solo lectura que sirven DataFrames a run_pipeline
desde las tablas internas. No realizan llamadas externas.

  NAV
    load_nav(conn, isin)          -> DataFrame[date, nav]
    load_nav_class_currency(conn, isin) -> DataFrame[date, nav] (no EUR view; FND-0501)
    get_isins_with_nav(conn)      -> list[str]

  IPC
    load_ipc(conn, geography)     -> DataFrame[date, ipc_index]
    ipc_available(conn, geography) -> bool

Postgres migration (addendum, 2026-09-20, plan §Addendum Stage 1) — read before editing further.
Ported in place, per is_postgres_connection() branch, same convention as every other ported P#
module in this codebase (shared/db.py's module docstring explains why: a factory swap alone can't
work because psycopg3 doesn't accept `?` placeholders at all).

Two things worth knowing before touching this file again:
  - Unquoted mixed-case identifiers (ISIN, Fund_Nature, ...) need NO rewrite: Postgres folds every
    unquoted identifier to lowercase at parse time, which is exactly db/pg/rename_map.yaml's target
    spelling for every renamed column here. Verified empirically 2026-09-20 (`SELECT Fund_Nature
    FROM t` resolves against a real `fund_nature` column with zero error). So the real dialect
    differences below are only: `?`->`%s`, and the two SQLite-only date functions this file used
    (`julianday()`, bare `DATE()`) — see count_stale_nav_funds() and load_ts_cohort().
  - `fund_nav_monthly.date` / `fund_nav_daily.date` are genuine `date` columns on Postgres (not
    text) — `db/pg/10_bronze.sql`. `fund_metrics.load_ts` is `timestamptz`. Both let date arithmetic
    use native operators instead of `julianday()`/`DATE()`.
"""

import pandas as pd

from shared.eur_nav import apply_eur_view   # FND-0243
from shared.nav_month_end import align_nav_long   # FND-0300
from shared.nav_weekend_repeat import drop_weekend_repeats   # FND-0498


# ============================================================
# NAV
# ============================================================

def load_nav_class_currency(conn: "psycopg.Connection", isin: str) -> pd.DataFrame:
    """The stored monthly NAV of a fund in its class currency (fund_nav_monthly as is: no EUR view, no month-end label).

    DataFrame[date (datetime64), nav (float)] ascending; empty if the fund has no rows. load_nav builds on it; FND-0501
    step 4 validates it directly for a fund the EUR view excludes (load_nav returns that fund empty, so validate_nav
    never saw its series and a garbage series stayed data_status='OK')."""
    rows = conn.execute("""
        SELECT Date AS date, NAV AS nav
        FROM fund_nav_monthly
        WHERE ISIN = %s
        ORDER BY Date
    """, (isin,)).fetchall()
    if not rows:
        return pd.DataFrame(columns=["date", "nav"])
    df = pd.DataFrame(rows, columns=["date", "nav"])
    df["date"] = pd.to_datetime(df["date"])
    df["nav"]  = df["nav"].astype(float)
    return df


def load_nav(conn: "psycopg.Connection", isin: str) -> pd.DataFrame:
    """
    Carga la serie NAV mensual de un fondo desde fund_nav_monthly.

    Devuelve DataFrame con columnas:
        date (datetime64)  nav (float)

    Ordenado por fecha ascendente.
    Devuelve DataFrame vacío si el fondo no tiene datos.
    """
    df = load_nav_class_currency(conn, isin)
    if df.empty:
        return apply_eur_view(conn, isin, df)
    # FND-0243: EUR view of the class-currency NAV (identity while EUR_NAV_CONVERSION_ENABLED is off), converted at the real pricing date;
    # FND-0300: then the month-end label of each month-closing NAV (identity while NAV_MONTH_END_ALIGN_ENABLED is off)
    return align_nav_long(apply_eur_view(conn, isin, df))


def load_peer_returns(conn: "psycopg.Connection"):
    """FND-0392: the one-month return panel of the in-universe funds, by Fund_Nature (src.utils.peer_returns.PeerReturns), for the unshared-jump test of validators.

    One set-based read of fund_nav_monthly (the stored class-currency NAV: a peer's FX move is a few percent, the test looks for 50 %+ moves, so the EUR view would not change a verdict
    and would cost one query per fund). Keyed by the canonical period key inside build_peer_returns. Read-only."""
    from src.utils.peer_returns import build_peer_returns
    rows = conn.execute("""
        SELECT n.ISIN, f.Fund_Nature, n.Date, n.NAV
        FROM fund_nav_monthly n
        JOIN fund_master f ON f.ISIN = n.ISIN
        WHERE f.In_Current_Universe = 1 AND f.Fund_Nature IS NOT NULL AND n.NAV > 0
    """).fetchall()
    df = pd.DataFrame(rows, columns=["isin", "nature", "date", "nav"])
    if df.empty:
        return build_peer_returns(df)
    df["date"] = pd.to_datetime(df["date"])
    df["nav"] = df["nav"].astype(float)
    return build_peer_returns(df)


def count_isins_with_new_nav(
    conn: "psycopg.Connection",
    metric_version: str,
) -> tuple[int, int, int]:
    """
    Preflight check (P2-04): count ISINs that would NOT be hash-skipped.

    A fund needs recomputation when:
      (a) it has never been calculated (no fund_metric_state row), OR
      (b) nav_sources.last_nav_date > fund_metric_state.calculated_at
          (new NAV data since the last successful run).

    Note: CALC_VERSION / IPC changes are intentionally NOT detected here —
    use --force when bumping CALC_VERSION or after macro_discovery runs.

    Returns
    -------
    n_new_nav           ISINs with nav_sources.last_nav_date > calculated_at
    n_never_calculated  ISINs with no fund_metric_state row for metric_version
    n_universe          total ISINs in the fund_nav_monthly ∩ fund_master universe
    """
    ph = "%s"
    row = conn.execute(
        f"""
        SELECT
            COUNT(*) FILTER (WHERE fms.isin IS NULL)                       AS n_never,
            COUNT(*) FILTER (
                WHERE fms.isin IS NOT NULL
                  AND ns.last_nav_date IS NOT NULL
                  AND ns.last_nav_date > fms.calculated_at
            )                                                               AS n_new,
            COUNT(*)                                                        AS n_total
        FROM (
            SELECT DISTINCT n.ISIN
            FROM fund_nav_monthly n
            INNER JOIN fund_master m USING (ISIN)
        ) universe
        LEFT JOIN fund_metric_state fms
               ON universe.ISIN = fms.isin
              AND fms.metric_version = {ph}
        LEFT JOIN nav_sources ns ON universe.ISIN = ns.isin
        """,
        (metric_version,),
    ).fetchone()
    n_never, n_new, n_total = row
    return int(n_new or 0), int(n_never or 0), int(n_total or 0)


def get_isins_with_nav(conn: "psycopg.Connection") -> list[str]:
    """Devuelve la lista de ISINs con al menos una fila en fund_nav_monthly
    Y con entrada en fund_master (P2-01 / BUG-SIGNAL-DIAG).

    Incluye fondos de oferta antigua (In_Current_Universe=0): las metricas P2
    se calculan para todos los fondos porque los huerfanos pueden seguir en
    cartera y necesitan seguimiento de rendimiento.

    El INNER JOIN a fund_master es defensivo: ISINs sin registro en fund_master
    carecen de Fund_Nature y serían silenciosamente descartados por dropna() en
    compute_category_snapshot(), desinflando los peer groups por debajo del
    umbral min_peers=5 y produciendo cero señales de categoria.  Los ISINs
    ausentes de fund_master son invariablemente datos de NAV cargados antes de
    que el fondo haya pasado por el pipeline P1; la correcta accion es excluir
    esos ISINs del universo P2 hasta que P1 los clasifique.

    Excluye fondos con nav_sources.data_status='STALE_FROZEN': fondos cuyo NAV
    esta permanentemente congelado (p.ej. liquidados sin fecha de cierre
    registrada) y cuya recomputacion metrica seria silenciosa perdida de CPU.
    (FND-0201: antes filtraba 'INACTIVE', un estado que el CHECK de
    control.nav_sources no admite, asi que la exclusion nunca actuaba.
    'INVALID_NAV' NO se excluye a proposito: esos fondos deben seguir en el
    universo para que la validacion de NAV los limpie, FND-0164.)
    Sus filas existentes en fund_metrics se conservan para seguimiento de
    posiciones en cartera. El COALESCE('OK') garantiza que ISINs sin fila en
    nav_sources (fondos con NAV pero sin descubrimiento previo) siguen incluidos.
    """
    rows = conn.execute(
        """SELECT DISTINCT n.ISIN
           FROM fund_nav_monthly n
           INNER JOIN fund_master m USING (ISIN)
           LEFT JOIN nav_sources s USING (ISIN)
           WHERE COALESCE(s.data_status, 'OK') <> 'STALE_FROZEN'
           ORDER BY n.ISIN"""
    ).fetchall()
    return [r[0] for r in rows]


def nav_universe_exclusions(conn: "psycopg.Connection") -> dict:
    """FND-0461: why ISINs of fund_nav_monthly are outside get_isins_with_nav, by cause (the two exclusions of that reader, disjoint):
    {"nav_all": ISINs with NAV, "no_master": without a fund_master row (P1 has not classified them), "stale_frozen": with a fund_master row
    and nav_sources.data_status = 'STALE_FROZEN' (excluded on purpose)}."""
    row = conn.execute(
        """SELECT COUNT(DISTINCT n.ISIN),
                  COUNT(DISTINCT n.ISIN) FILTER (WHERE m.ISIN IS NULL),
                  COUNT(DISTINCT n.ISIN) FILTER (WHERE m.ISIN IS NOT NULL AND s.data_status = 'STALE_FROZEN')
           FROM fund_nav_monthly n
           LEFT JOIN fund_master m USING (ISIN)
           LEFT JOIN nav_sources s USING (ISIN)"""
    ).fetchone()
    return {"nav_all": int(row[0] or 0), "no_master": int(row[1] or 0), "stale_frozen": int(row[2] or 0)}


def p2_01_check(exclusions: dict, n_universe: int) -> "tuple[bool, str]":
    """(is_warning, message) of the P2-01 universe check. Pure. A warning only for what needs action: ISINs without a fund_master row (run P1),
    or counts that do not reconcile (universe + both exclusions != ISINs with NAV). The STALE_FROZEN exclusion is by design and is reported as INFO
    (FND-0461: it was reported as 'missing from fund_master' on every run)."""
    nav_all, no_master, frozen = exclusions["nav_all"], exclusions["no_master"], exclusions["stale_frozen"]
    if n_universe + no_master + frozen != nav_all:
        return True, (f"[P2-01] los conteos no cuadran: universo {n_universe} + sin fund_master {no_master} + STALE_FROZEN {frozen} "
                      f"!= {nav_all} ISINs en fund_nav_monthly")
    if no_master:
        return True, (f"[P2-01] {no_master} ISINs en fund_nav_monthly sin entrada en fund_master (excluidos del universo P2). "
                      f"Ejecuta P1 para clasificar esos fondos.")
    return False, (f"[P2-01] ISIN match OK: {n_universe}/{nav_all} ISINs de fund_nav_monthly en el universo P2 "
                   f"({frozen} STALE_FROZEN excluidos a proposito, 0 sin fund_master).")


def load_nav_daily(conn: "psycopg.Connection", isin: str) -> pd.DataFrame:
    """
    Carga la serie NAV diaria de un fondo desde fund_nav_daily (v24).

    Usada por proyecto2/src/calculations/short_horizon.py para métricas
    de horizonte corto (rolling_1m / rolling_3m / rolling_6m).

    Devuelve DataFrame con columnas:
        date (datetime64)  nav (float)

    Ordenado por fecha ascendente.
    Devuelve DataFrame vacío si el fondo no tiene datos diarios.
    """
    ph = "%s"
    rows = conn.execute(f"""
        SELECT Date AS date, NAV AS nav
        FROM fund_nav_daily
        WHERE ISIN = {ph}
        ORDER BY Date
    """, (isin,)).fetchall()

    if not rows:
        return apply_eur_view(conn, isin, pd.DataFrame(columns=["date", "nav"]))

    df = pd.DataFrame(rows, columns=["date", "nav"])
    df["date"] = pd.to_datetime(df["date"])
    df["nav"]  = df["nav"].astype(float)
    # FND-0498: a Saturday / Sunday row that only repeats the previous NAV is not a price (identity while NAV_DAILY_WEEKEND_REPEAT_DROP_ENABLED is off);
    # dropped on the class-currency NAV, before the EUR view (no weekend ECB rate either)
    df = drop_weekend_repeats(df).reset_index(drop=True)
    # FND-0243: EUR view of the class-currency NAV (identity while EUR_NAV_CONVERSION_ENABLED is off)
    return apply_eur_view(conn, isin, df)


def get_isins_with_nav_daily(conn: "psycopg.Connection") -> list[str]:
    """Devuelve la lista de ISINs con al menos una fila en fund_nav_daily
    Y con entrada en fund_master (simetrico con get_isins_with_nav, P2-01).

    Incluye fondos huerfanos: misma razon que get_isins_with_nav (seguimiento
    de posiciones existentes).
    """
    rows = conn.execute(
        """SELECT DISTINCT n.ISIN
           FROM fund_nav_daily n
           INNER JOIN fund_master m USING (ISIN)
           ORDER BY n.ISIN"""
    ).fetchall()
    return [r[0] for r in rows]


# ============================================================
# IPC
# ============================================================

def load_ipc(conn: "psycopg.Connection", geography: str = "ES") -> pd.DataFrame:
    """
    Carga el índice IPC mensual desde series_inflation.

    Parámetros:
        geography: código de geografía (ES / EU / US ...). Default: ES.

    Devuelve DataFrame con columnas:
        date (datetime64)  ipc_index (float)

    Fechas normalizadas a fin de mes para alinear con las fechas NAV.
    Devuelve DataFrame vacío si no hay datos para la geografía solicitada.
    """
    ph = "%s"
    rows = conn.execute(f"""
        SELECT date, ipc_index
        FROM series_inflation
        WHERE geography = {ph}
        ORDER BY date
    """, (geography,)).fetchall()

    if not rows:
        return pd.DataFrame(columns=["date", "ipc_index"])

    df = pd.DataFrame(rows, columns=["date", "ipc_index"])
    df["date"]      = pd.to_datetime(df["date"]) + pd.offsets.MonthEnd(0)
    df["ipc_index"] = df["ipc_index"].astype(float)
    return df


def ipc_available(conn: "psycopg.Connection", geography: str = "ES") -> bool:
    """Devuelve True si hay datos IPC para la geografía indicada."""
    ph = "%s"
    n = conn.execute(
        f"SELECT COUNT(*) FROM series_inflation WHERE geography = {ph}",
        (geography,)
    ).fetchone()[0]
    return n > 0


def load_rf_rate(
    conn: "psycopg.Connection",
    indicator: str = "rate_deposit",
    geography: str = "EU",
) -> pd.DataFrame:
    """
    Carga la tasa libre de riesgo mensual histórica desde series_macro.

    Usa por defecto rate_deposit/EU (tipo de depósito BCE, proxy del €STR).
    La serie cubre 2000-presente con resolución mensual y refleja los tipos
    reales de cada periodo (incluidos tipos negativos 2014-2022).

    Parámetros:
        indicator : nombre del indicador en series_macro (default: rate_deposit)
        geography : código de geografía                  (default: EU)

    Devuelve DataFrame con columnas:
        date  (datetime64, normalizado a fin de mes)
        rate  (float, decimal — e.g. 0.04 = 4.0%; -0.003 = -0.3%)

    Devuelve DataFrame vacío si no hay datos en la BD.
    """
    ph = "%s"
    rows = conn.execute(
        f"SELECT date, value FROM series_macro "
        f"WHERE indicator = {ph} AND geography = {ph} ORDER BY date",
        (indicator, geography),
    ).fetchall()

    if not rows:
        return pd.DataFrame(columns=["date", "rate"])

    df = pd.DataFrame(rows, columns=["date", "rate"])
    df["date"] = pd.to_datetime(df["date"]) + pd.offsets.MonthEnd(0)
    df["rate"] = df["rate"].astype(float) / 100.0  # % → decimal
    return df


# ============================================================
# P1 Fund Attributes (P1→P2 integration interface)
# ============================================================

def load_fund_attributes(conn: "psycopg.Connection") -> pd.DataFrame:
    """
    Carga los atributos de clasificación P1 relevantes para el pipeline P2.

    Formaliza la dependencia P2→P1: los módulos de cálculo que necesitan
    atributos del fondo (Fund_Nature para benchmarks de categoría,
    Hedging_Policy/Asset_Currency para currency_factor, Geography/Credit_Quality
    para macro_sensitivity) deben obtenerlos de aquí, no inline.

    Incluye fondos de cualquier In_Current_Universe: P2 calcula métricas
    para todos los fondos con NAV, incluyendo huérfanos en cartera.

    Returns
    -------
    DataFrame indexado por ISIN con columnas:
        Fund_Nature, Strategy, Geography, Development_Status,
        Credit_Quality, Duration_Profile, Investment_Focus,
        Hedging_Policy, Asset_Currency, Fund_Currency,
        Leverage_Used, Sfdr_Article, In_Current_Universe
    """
    _cols = ["ISIN", "Fund_Nature", "Strategy", "Geography", "Development_Status",
             "Credit_Quality", "Duration_Profile", "Investment_Focus", "Hedging_Policy",
             "Asset_Currency", "Fund_Currency", "Leverage_Used", "Sfdr_Article",
             "In_Current_Universe"]
    # fetchall() + manual DataFrame, not pd.read_sql(sql, conn): pandas only formally supports a
    # SQLAlchemy engine/connection or a sqlite3 DBAPI2 connection for the `con` argument — a raw
    # psycopg3 Connection works (verified live 2026-09-20) but emits a UserWarning on every call.
    # Matches every other function in this file, which already builds its DataFrame this way.
    rows = conn.execute(f"SELECT {', '.join(_cols)} FROM fund_master").fetchall()
    df = pd.DataFrame(rows, columns=_cols)
    df = df.set_index("ISIN")
    return df


# ============================================================
# Observability / reliability-signal helpers
# ============================================================

def load_ts_cohort(
    conn: "psycopg.Connection",
    metric_version: str,
    run_start_iso: str,
) -> list[tuple[str, int]]:
    """Groups fund_metrics rows by DATE(load_ts) for ISINs processed this run.

    Used by run_pipeline.py to emit the [RUN COHORT] log line and by the
    pipelineP2Audit / pipelineP1P2Audit skills for the load_ts cohort check.

    Parameters
    ----------
    metric_version : e.g. 'v1' — filters fund_metric_state rows.
    run_start_iso  : 'YYYY-MM-DD' of the run-start calendar day (the date at
                     the moment run() was invoked).  Overnight P2 runs begin
                     ~21:00 and finish ~02:40, so they stamp ``calculated_at``
                     on two consecutive calendar days.  Using a lower-bound
                     (``>=``) instead of equality ensures all funds touched by
                     the same run are counted regardless of when they finished.
                     Funds from earlier runs (``calculated_at < run_start_iso``)
                     are correctly excluded.

    Returns
    -------
    List of (ts_date_str, count) tuples ordered by ts_date ascending.
    Empty list if no rows (run produced no output, or DB empty).

    Two-timestamp model: load_ts = per-value change stamp (data lineage);
    calculated_at = per-fund run stamp (orchestration). See run_pipeline
    module docstring for the full classification rule (EXPECTED vs ANOMALY).
    """
    ph = "%s"
    # SQLite's DATE(x) extracts the date part of a text/datetime value; Postgres has no 1-arg
    # DATE() function — fund_metrics.load_ts is `timestamptz` there, so ::date does the same job.
    ts_date_expr = "fm.load_ts::date"
    rows = conn.execute(
        f"""
        SELECT {ts_date_expr} AS ts_date, COUNT(*) AS cnt
        FROM fund_metrics fm
        WHERE fm.isin IN (
            SELECT isin FROM fund_metric_state
            WHERE metric_version = {ph} AND calculated_at >= {ph}
        )
        GROUP BY {ts_date_expr}
        ORDER BY ts_date
        """,
        (metric_version, run_start_iso),
    ).fetchall()
    return [(str(r[0]), int(r[1])) for r in rows]


def count_stale_nav_funds(
    conn: "psycopg.Connection",
    metric_version: str,
    run_start_iso: str,
    max_age_days: int = 60,
    as_of_iso: str | None = None,
) -> int:
    """Count funds recomputed this run whose newest NAV is older than max_age_days.

    Fresh metrics computed on stale price data are silent accuracy risk.
    The typical cause is nav_discovery not having run recently enough;
    cross-reference nav_sources.data_status for the affected ISINs.

    Parameters
    ----------
    metric_version : e.g. 'v1'.
    run_start_iso  : 'YYYY-MM-DD' of the run-start calendar day.  Used as a
                     lower bound (``>=``) on ``calculated_at`` so that overnight
                     runs whose stamps span two calendar days are counted in full.
    max_age_days   : threshold in calendar days (default 60 ≈ 2 months).
    as_of_iso      : 'YYYY-MM-DD' anchor for the NAV-age calculation
                     (``julianday(as_of_iso) - julianday(newest_nav) > max_age_days``).
                     Defaults to ``run_start_iso`` when omitted, which preserves
                     the original single-date behaviour for callers that do not
                     need the two-date separation.  Pass ``date.today().isoformat()``
                     from the pipeline so the age is measured against the real
                     wall-clock end-of-run date, not the run-start date.

    Returns
    -------
    Integer count of stale-NAV ISINs (0 = all up to date).
    """
    _as_of = as_of_iso if as_of_iso is not None else run_start_iso
    ph = "%s"
    # SQLite has no native date subtraction; julianday(a) - julianday(b) is its idiom for "days
    # between". Postgres date - date already yields an integer day count directly — no julianday
    # equivalent needed, and nav_latest.max_nav_date is a genuine `date` column there (10_bronze.sql).
    age_expr = (f"({ph}::date - nav_latest.max_nav_date)")
    row = conn.execute(
        f"""
        SELECT COUNT(DISTINCT fms.isin)
        FROM fund_metric_state fms
        JOIN (
            SELECT ISIN, MAX(Date) AS max_nav_date
            FROM fund_nav_monthly
            GROUP BY ISIN
        ) nav_latest ON fms.isin = nav_latest.ISIN
        WHERE fms.metric_version = {ph}
          AND fms.calculated_at  >= {ph}
          AND {age_expr} > {ph}
        """,
        (metric_version, run_start_iso, _as_of, max_age_days),
    ).fetchone()
    return int(row[0] or 0)


def coverage_snapshot(
    conn: "psycopg.Connection",
    metrics: list[str],
    horizon: str = "since_inception",
) -> list[tuple[str, int]]:
    """Return distinct non-NULL ISIN count per metric for the given horizon.

    Provides the run-over-run coverage baseline for P3-consumed metrics.
    A drop of more than ~2 % versus the prior run signals a possible upstream
    NAV loss or calc regression and should be triaged immediately.

    Parameters
    ----------
    metrics : list of metric names to check (e.g. _P3_CONSUMED_METRICS).
    horizon : horizon filter (default 'since_inception').

    Returns
    -------
    List of (metric, count) in the same order as `metrics`.
    """
    ph = "%s"
    result = []
    for metric in metrics:
        row = conn.execute(
            f"""
            SELECT COUNT(DISTINCT isin)
            FROM fund_metrics
            WHERE metric = {ph} AND horizon = {ph} AND value IS NOT NULL
            """,
            (metric, horizon),
        ).fetchone()
        result.append((metric, int(row[0] or 0)))
    return result


# The 5 curated rolling metrics compute_rolling_rows() (rolling_stats.py) computes for every window.
# Single source of truth (P#11/R-1) for "which metrics need a category (pctile_cat/zscore_cat)
# refresh" — load_latest_rolling_metrics_for_category_snapshot() below is the only caller.
CATEGORY_SNAPSHOT_METRICS = ("vol_ann", "max_dd", "return_ann", "sharpe", "sortino")


def load_latest_rolling_metrics_for_category_snapshot(
    conn: "psycopg.Connection",
) -> list[tuple]:
    """Latest (isin, metric, window, date, value, real_flag, Fund_Nature) row per
    (isin, metric, window, real_flag) in fund_metric_timeseries, for all of CATEGORY_SNAPSHOT_METRICS.

    FND-0093 (2026-09-27): the fallback path in run_pipeline.py's rolling-category-refresh (used on
    hash-skip-dominated runs, where most funds are cached and only a few get recomputed, so the
    cross-sectional snapshot is rebuilt from the DB instead of the in-memory roll_rows) only queried
    3 of the 5 curated metrics -- sharpe/sortino category rows silently went stale. Extracted into its
    own function so the metric list has one place to be correct, and so it is directly testable
    (the query it replaces was inlined inside a large per-fund loop).

    Returns raw rows (not a DataFrame): the caller already builds one with its own column list.

    The IN-list below is a literal, not built from CATEGORY_SNAPSHOT_METRICS: a `.join()`-assembled
    fragment is opaque to the EXPLAIN sweep's static resolver (tests/_sql_sites.py can trace a plain
    `?`/`{ph}` substitution or a module-level literal, not a generator expression), so it would
    escape EXPLAIN entirely -- the exact failure mode this fix closes for the query it replaces.
    test_category_snapshot_metrics_is_the_5_curated_metrics (db_readers test file) keeps the two
    lists from drifting apart instead.
    """
    # v27 pivot: real_flag no longer lives on fund_metric_timeseries itself (it was pivoted into
    # value_nominal/value_real) — v_fund_metric_timeseries_long reconstructs the pre-pivot long
    # (real_flag) shape this query still needs, losslessly (has_real gates the real row, not
    # value IS NOT NULL, so a real row with a NULL value is preserved).
    rows = conn.execute("""
        SELECT t.isin, t.metric, t.window_label AS window, t.date,
               t.value, t.real_flag, m.Fund_Nature
        FROM v_fund_metric_timeseries_long t
        JOIN (
            SELECT isin, metric, window_label, real_flag, MAX(date) AS mx
            FROM v_fund_metric_timeseries_long
            WHERE metric IN ('vol_ann','max_dd','return_ann','sharpe','sortino')
            GROUP BY isin, metric, window_label, real_flag
        ) latest
          ON  t.isin         = latest.isin
          AND t.metric       = latest.metric
          AND t.window_label = latest.window_label
          AND t.real_flag    = latest.real_flag
          AND t.date         = latest.mx
        LEFT JOIN fund_master m ON t.isin = m.ISIN
        WHERE t.metric IN ('vol_ann','max_dd','return_ann','sharpe','sortino')
    """).fetchall()
    return rows
