"""Function #11 (AUDITORIA_ESTADISTICA.md §4): check_timeseries_integrity.

Gap detection is deliberately opt-in via an externally supplied
expected_dates index/mapping rather than "next month = this month + 1" —
that would fabricate false gaps from the source calendar's own irregularities
(AUDITORIA_ESTADISTICA.md §3, reinforcing the reviewed spec's own point on
expected_date_index). A monotonicity check on data already sorted for
grouping would be tautological, so it is not implemented here — duplicates
and gaps are the only two integrity signals this generic function can assert
without seeing the true source calendar.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping, Sequence

import pandas as pd

from shared.annualization import by_dates_enabled, years_spanned
from shared.deflation_alignment import cpi_lookup_dates
from shared.period_key import PARTIAL_TAIL_DAYS


@dataclass
class TimeseriesIntegrityResult:
    n_series: int
    duplicates: pd.DataFrame
    gaps: pd.DataFrame


def check_timeseries_integrity(
    df: pd.DataFrame,
    entity_keys: Sequence[str],
    date_column: str,
    expected_dates: "pd.DatetimeIndex | Mapping[tuple, pd.DatetimeIndex] | None" = None,
) -> TimeseriesIntegrityResult:
    entity_keys = list(entity_keys)

    if df.empty:
        return TimeseriesIntegrityResult(0, df.copy(), pd.DataFrame(columns=entity_keys + [date_column]))

    n_series = df.drop_duplicates(subset=entity_keys).shape[0]

    dup_mask = df.duplicated(subset=entity_keys + [date_column], keep=False)
    duplicates = df.loc[dup_mask]

    gap_rows = []
    if expected_dates is not None:
        for key, group in df.groupby(entity_keys, dropna=False):
            key_tuple = key if isinstance(key, tuple) else (key,)
            actual = pd.DatetimeIndex(pd.to_datetime(group[date_column]))
            exp = expected_dates.get(key_tuple) if isinstance(expected_dates, Mapping) else expected_dates
            if exp is None:
                continue
            missing = pd.DatetimeIndex(exp).difference(actual)
            if len(missing):
                gap_df = pd.DataFrame({date_column: missing})
                for k, v in zip(entity_keys, key_tuple):
                    gap_df[k] = v
                gap_rows.append(gap_df)

    gaps = (
        pd.concat(gap_rows, ignore_index=True)
        if gap_rows
        else pd.DataFrame(columns=entity_keys + [date_column])
    )

    return TimeseriesIntegrityResult(n_series, duplicates, gaps)


def nav_with_ipc(nav_dates: pd.DataFrame, ipc: pd.DataFrame) -> pd.DataFrame:
    """Each fund's NAV rows with the CPI index deflate_nav() would attach to them, and their position (`pos`) in the
    fund's own series. Shared by build_window_deflation_frame and scalar_window_cpi so both reproduce the same contract.

    nav_dates: isin, date, nav (fund_nav_monthly, unfiltered). ipc: date, ipc_index (raw series_inflation rows, one
    geography). Reproduces deflate_nav(): ipc dates moved to month end (db_readers.load_ipc), merge_asof(backward), then
    bfill() only the genuinely-uncovered leading gap per ISIN.
    """
    ipc = ipc[["date", "ipc_index"]].copy()
    ipc["date"] = pd.to_datetime(ipc["date"]) + pd.offsets.MonthEnd(0)  # matches db_readers.load_ipc()
    ipc["ipc_index"] = ipc["ipc_index"].astype(float)
    ipc = ipc.sort_values("date")

    nav = nav_dates[["isin", "date", "nav"]].copy()
    nav["date"] = pd.to_datetime(nav["date"])
    nav["nav"] = nav["nav"].astype(float)
    nav = nav.sort_values("date")
    # FND-0241: the same month-end lookup deflate_nav uses (shared/deflation_alignment.py), so producer and audit agree.
    nav["_cpi_key"] = cpi_lookup_dates(nav["date"]).to_numpy()
    nav = nav.sort_values("_cpi_key")
    nav = pd.merge_asof(nav, ipc.rename(columns={"date": "_ipc_date"}), left_on="_cpi_key", right_on="_ipc_date",
                        direction="backward").drop(columns=["_cpi_key", "_ipc_date"])
    nav = nav.sort_values(["isin", "date"]).reset_index(drop=True)
    # Contract under test (deflate_nav): a NAV date before the fund's own IPC-aligned coverage
    # takes the earliest known IPC value instead of being dropped or given a later one.
    # audit: bfill-ok -- reproduces the production deflation contract, not silent imputation.
    nav["ipc_index"] = nav.groupby("isin")["ipc_index"].bfill()
    nav["pos"] = nav.groupby("isin").cumcount()
    return nav


def _window_points(n_obs: pd.Series, date_start: pd.Series, date_end: pd.Series) -> pd.Series:
    """The `n` the producers feed to years_spanned() for each window. Row count (the stored convention) unless
    ANNUALIZATION_BY_DATES_ENABLED (FND-0253): then the dense-equivalent number of points of the first..last calendar month,
    i.e. shared.annualization.dense_equivalent_points -- identical to n_obs for a window without gaps. Undecidable dates fall back
    to n_obs (the row is then judged exactly as before)."""
    n = n_obs.astype(float)
    if not by_dates_enabled():
        return n
    ds, de = pd.to_datetime(date_start), pd.to_datetime(date_end)
    eff = ((de.dt.year - ds.dt.year) * 12 + (de.dt.month - ds.dt.month) + 1).astype(float)
    return eff.where(eff >= 2, n)


def scalar_window_cpi(
    rows: pd.DataFrame, nav_dates: pd.DataFrame, ipc: pd.DataFrame,
    window_ends: "Mapping[str, str | None] | None" = None, periods_per_year: int = 12,
    closed_month_horizons: Sequence[str] = (),
) -> pd.DataFrame:
    """The CPI change over the window each stored scalar metric row was computed on (FND-0234 / DEFLATION_ORDER).

    rows:        isin, horizon, metric_version, n_obs -- one row per stored fund_metrics (isin, horizon, version);
                 n_obs is the metric's source_rows (NAV points in its window).
    window_ends: {horizon: 'YYYY-MM-DD' | None} -- the last date a horizon's window can reach (the crisis windows'
                 end dates). A horizon missing from the mapping, or mapped to None, ends at the fund's last NAV
                 (since_inception and the rolling windows).
    closed_month_horizons: horizons whose window ends at the fund's newest CLOSED month (TRAILING_WINDOW_CLOSED_MONTH_ENABLED, FND-0438 2b), not at its last NAV.

    The window is located the way build_window_deflation_frame locates it: its last NAV is the fund's last NAV on or
    before the horizon's end, and its first NAV is n_obs - 1 positions earlier. Returns `rows` plus window_cpi_ann
    (annualised CPI change over that window; NaN = undecidable: the window cannot be located or has no CPI), so a rule
    can be gated on "was there inflation OVER THIS WINDOW" instead of today's CPI -- a fund whose window sits in a
    deflationary stretch (e.g. a fund launched in spring 2008, window ending March 2009) legitimately has real > nominal.
    Also window_cpi_cum, the same change NOT annualised, for a cumulative metric (return_cum over ytd, FND-0467).
    """
    nav = nav_with_ipc(nav_dates, ipc)
    out = rows.copy()
    last_pos = nav.groupby("isin")["pos"].max().rename("last_pos")
    out = out.merge(last_pos, on="isin", how="left")
    out["end_pos"] = out["last_pos"]
    for horizon, end in (window_ends or {}).items():
        if end is None:
            continue
        upto = nav[nav["date"] <= pd.Timestamp(end)].groupby("isin")["pos"].max()
        mask = out["horizon"] == horizon
        out.loc[mask, "end_pos"] = out.loc[mask, "isin"].map(upto)
    if len(closed_month_horizons):
        month_end = nav["date"] + pd.offsets.MonthEnd(0)
        closed_pos = nav[(month_end - nav["date"]).dt.days <= PARTIAL_TAIL_DAYS].groupby("isin")["pos"].max()
        mask = out["horizon"].isin(list(closed_month_horizons))
        out.loc[mask, "end_pos"] = out.loc[mask, "isin"].map(closed_pos)
    out["end_pos"] = out["end_pos"].astype("Int64")
    out["start_pos"] = (out["end_pos"] - (out["n_obs"].astype("Int64") - 1)).astype("Int64")

    ends = nav[["isin", "pos", "ipc_index", "date"]].rename(columns={"pos": "end_pos", "ipc_index": "ipc_end", "date": "_date_end"})
    starts = nav[["isin", "pos", "ipc_index", "date"]].rename(columns={"pos": "start_pos", "ipc_index": "ipc_start", "date": "_date_start"})
    for frame in (ends, starts):
        frame[frame.columns[1]] = frame[frame.columns[1]].astype("Int64")
    out = out.merge(ends, on=["isin", "end_pos"], how="left").merge(starts, on=["isin", "start_pos"], how="left")

    # the producers' convention: FND-0240 interval switch through years_spanned, FND-0253 dates when its switch is on
    years = years_spanned(_window_points(out["n_obs"], out["_date_start"], out["_date_end"]), periods_per_year)
    out["window_cpi_ann"] = (out["ipc_end"] / out["ipc_start"]) ** (1 / years) - 1
    out["window_cpi_cum"] = out["ipc_end"] / out["ipc_start"] - 1
    return out.drop(columns=["last_pos", "end_pos", "start_pos", "ipc_end", "ipc_start", "_date_end", "_date_start"])


def build_window_deflation_frame(
    ts: pd.DataFrame, nav_dates: pd.DataFrame, ipc: pd.DataFrame, periods_per_year: int = 12,
) -> pd.DataFrame:
    """Per (isin, date, window_label) row: stored nominal/real return_ann plus the deflator
    implied by them and the one expected from CPI -- the frame WINDOW_NOMINAL_IDENTITY,
    WINDOW_DEFLATION_STRICT and WINDOW_FISHER_IDENTITY (catalog_invariants.py, FND-0114) evaluate
    on.

    ts:        isin, date, window_label, w_return_nominal, w_return_real, w_n_obs -- one row per
               stored fund_metric_timeseries return_ann point that has BOTH real_flag variants.
    nav_dates: isin, date, nav -- the exact row set proyecto2's load_nav() feeds the pipeline
               (fund_nav_monthly, unfiltered).
    ipc:       date, ipc_index -- raw series_inflation rows for one geography (ES today).

    Reproduces deflation.py::deflate_nav()'s exact contract (merge_asof(direction='backward'),
    then bfill() only the genuinely-uncovered leading gap, per-ISIN) so the frame is checking the
    calculation AGAINST its own spec, not against a different one. Locates each window's start
    NAV by position (end_pos - (n_obs - 1)) in each fund's own NAV series -- correct even when
    run_pipeline.py's --from-date/--to-date clips a contiguous prefix off the front, because a
    contiguous clip only shifts which positions exist, never their relative offsets.

    Rows whose window start/end cannot be located in nav_dates (end date not itself a NAV date,
    or n_obs would reach before the series start) get NaN deflators and are therefore left out of
    n_applicable by check_invariant -- undecidable, never "violating" (P#1/R-4).
    """
    nav = nav_with_ipc(nav_dates, ipc)

    out = ts.copy()
    out["date"] = pd.to_datetime(out["date"])
    out = out.merge(
        nav.rename(columns={"pos": "end_pos", "ipc_index": "ipc_end", "nav": "nav_end"}),
        on=["isin", "date"], how="left",
    )
    out["end_pos"] = out["end_pos"].astype("Int64")
    out["start_pos"] = (out["end_pos"] - (out["w_n_obs"] - 1)).astype("Int64")

    start = nav[["isin", "pos", "ipc_index", "nav", "date"]].rename(
        columns={"pos": "start_pos", "ipc_index": "ipc_start", "nav": "nav_start", "date": "_date_start"}
    )
    start["start_pos"] = start["start_pos"].astype("Int64")
    out = out.merge(start, on=["isin", "start_pos"], how="left")

    # the producers' convention: FND-0240 interval switch through years_spanned, FND-0253 dates when its switch is on
    years = years_spanned(_window_points(out["w_n_obs"], out["_date_start"], out["date"]), periods_per_year)
    # Guard rail (not FND-0114 itself): stored nominal return_ann must still match today's
    # fund_nav_monthly, else the row is stale vs a rewritten NAV history, not a deflation defect
    # -- WINDOW_NOMINAL_IDENTITY reports that separately and gates the two deflation rules.
    out["w_nominal_gap"] = (
        (1 + out["w_return_nominal"]) ** years / (out["nav_end"] / out["nav_start"]) - 1
    ).abs()
    out["w_deflator_expected"] = out["ipc_end"] / out["ipc_start"]
    out["w_deflator_implied"] = (
        (1 + out["w_return_nominal"]) / (1 + out["w_return_real"])
    ) ** years
    out["w_cpi_ann"] = out["w_deflator_expected"] ** (1 / years) - 1
    return out.drop(columns=["_date_start"])
