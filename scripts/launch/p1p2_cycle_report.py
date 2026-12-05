#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
p1p2_cycle_report.py -- post-cycle diagnostic report of P1P2_runCycle.bat (read-only).

Why: the operational-reliability checks of a P1->P2 cycle (the SQL in the pipelineP1P2Audit skill) were
only ever run by hand, after the fact, so a cycle could end "OK" while leaving funds silently stale or a
P3-consumed metric with fewer funds than the cycle before. This runs them at the end of every cycle,
compares with the previous report and lists what needs a look, so the next analysis starts from
facts instead of from a log grep.

What it reports (active universe = fund_master.in_current_universe = 1):
  * universe size and its change, Fund_Nature mix, KIID status mix;
  * reliability: SRRI / Profile NULL, Data_Quality_Flag WARN / MISSING, WRONG_DOC funds whose
    flag is not WARN (their old values stay valid-looking for P2/P3), NATURE_LOW_CONFIDENCE this cycle;
  * data-quality issues detected this cycle, by check_code and level;
  * NAV: funds whose newest monthly NAV is older than NAV_STALE_DAYS (frozen funds counted apart),
    nav_sources status mix;
  * P2: real/nominal pairing gaps, coverage of every metric P3 reads (since_inception) and its change
    vs the previous report, rolling alerts by level;
  * hedging drift (FND-0244): active funds whose stored Hedging_Policy is not Hedged although the CURRENT parser
    derives HEDGED from their cached KIID text and name. It is caused by CODE changes, not by new KIIDs, so it looks
    at the whole active universe, with the same derivation a P1 pass persists (kiid_parser.derive_hedging_policy);
    expected to be 0 after a full P1 cycle. Streamed in server-side batches, timed (a breakdown is always printed; over
    HEDGING_DRIFT_SLOW_S a WARNING with it), skippable with --no-hedging-drift.

Output: text on stdout and P1_P2_cycle_report_<stamp>.json in --out-dir. The previous report is the
newest other P1_P2_cycle_report_*.json there. Read-only; exit 0 unless the database cannot be read.
A finding is only a line starting with `[ATENCION]` -- the report never decides to stop a cycle.

Usage:
    python scripts/launch/p1p2_cycle_report.py --stamp 20261004_153000 --since 2026-10-04
"""
from __future__ import annotations

import argparse
import json
import os
import logging
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
log = logging.getLogger("p1p2_cycle_report")
DEFAULT_OUT_DIR = ROOT / "proyecto1" / "log"
REPORT_GLOB = "P1_P2_cycle_report_*.json"

NAV_STALE_DAYS = 60              # prices older than this are "stale" (pipelineP1P2Audit, NAV-staleness gate)
# FND-0295/0296: a PARTIAL NAV load (752 of 3,739 funds without data on 2026-10-18) left ~20% of the funds a week behind the rest and nothing reported it:
# the NAV_STALE_DAYS line only sees > 60 days. A fund is "lagging" when its newest NAV is more than NAV_LAG_TOLERANCE_DAYS behind the reference date; the
# tolerance is the statistical audit's cross-section tolerance (snapshot.build_snapshot tolerance_days=5): a lagging fund is held out of every cross-sectional
# audit block and the promotion gate [GATE:DATA_COVERAGE] can then refuse a scenario that contains it.
NAV_LAG_TOLERANCE_DAYS = 5
NAV_LAG_ATTENTION_SHARE = 0.05   # report it when more than this share of the active funds lags
COVERAGE_DROP_PP = 2.0           # a P3-consumed metric losing more than this many points of coverage
TOP_N = 12                       # rows shown per ranked list
HEDGING_DRIFT_BATCH = 200        # rows per server-side cursor fetch (bounded memory: the texts are ~15 kB each)
# Time budget of the drift check. Measured 2026-10-08 on the live corpus: 13.8 s for 2,552 funds, ~98% of it in the KIID regexes (re-measured
# with a profiler: compiling them costs nothing), so ~14 s is the I/O + regex baseline, not a regression. Within the budget the run is a plain
# INFO line; only an overrun (a real degradation: a slower disk, a regex that backtracks, a corpus that doubled) is a WARNING.
HEDGING_DRIFT_SLOW_S = 20.0
HEDGING_DRIFT_LIST = 20          # ISINs kept in the JSON

RC_OK, RC_DB_UNREADABLE = 0, 1
_LEVEL_RANK = {"WARN": 0, "MISSING": 1, "INFERRED": 2}      # DQ levels, most actionable first; INFO last

# ── SQL (static literals: tests/test_sql_explain_sweep_pg.py EXPLAINs each against the real DDL) ──

Q_UNIVERSE = """
    SELECT COUNT(*) FILTER (WHERE in_current_universe = 1) AS active,
           COUNT(*) FILTER (WHERE in_current_universe = 0) AS inactive,
           COUNT(*) AS total
    FROM fund_master
"""

Q_NATURE = """
    SELECT fund_nature, COUNT(*) AS n
    FROM fund_master
    WHERE in_current_universe = 1
    GROUP BY fund_nature
    ORDER BY n DESC, fund_nature
"""

Q_KIID_STATUS = """
    SELECT COALESCE(km.kiid_status, '-') AS kiid_status, COUNT(*) AS n
    FROM fund_kiid_metadata km
    JOIN fund_master fm ON fm.isin = km.isin
    WHERE km.kiid_class = 1 AND fm.in_current_universe = 1
    GROUP BY COALESCE(km.kiid_status, '-')
    ORDER BY n DESC, kiid_status
"""

Q_RELIABILITY = """
    SELECT COUNT(*) FILTER (WHERE srri IS NULL) AS srri_null,
           COUNT(*) FILTER (WHERE profile IS NULL) AS profile_null,
           COUNT(*) FILTER (WHERE data_quality_flag = 'WARN') AS dqf_warn,
           COUNT(*) FILTER (WHERE data_quality_flag = 'MISSING') AS dqf_missing
    FROM fund_master
    WHERE in_current_universe = 1
"""

# WRONG_DOC skips publish_fund: the previous classification and costs persist and look valid.
Q_WRONG_DOC_STALE = """
    SELECT fm.isin, fm.fund_nature, COALESCE(fm.data_quality_flag, '-') AS flag
    FROM fund_master fm
    JOIN fund_kiid_metadata km ON km.isin = fm.isin AND km.kiid_class = 1
    WHERE km.kiid_status = 'WRONG_DOC'
      AND fm.in_current_universe = 1
      AND COALESCE(fm.data_quality_flag, '') <> 'WARN'
    ORDER BY fm.isin
"""

Q_LOW_CONFIDENCE = """
    SELECT COUNT(DISTINCT isin) AS n
    FROM ingestion_log
    WHERE step = 'NATURE_LOW_CONFIDENCE' AND created_at >= %s
"""

# FND-0422: the evidence the nature classifier was given. The dispatch row prints `msbench=` (Morningstar / KIID asset class) and `vol=` (realized-volatility band);
# `None` is legitimate for a fund without that evidence, so the line compares the share of None in the cycle's dispatches with the share of the universe that lacks it.
Q_EVIDENCE_DISPATCH = """
    SELECT COUNT(*) AS n,
           COUNT(*) FILTER (WHERE position(' vol=None ' in message) > 0) AS vol_none,
           COUNT(*) FILTER (WHERE position(' msbench=None ' in message) > 0) AS ms_none
    FROM ingestion_log
    WHERE step = 'OPT_B3_DISPATCH' AND created_at >= %s
"""

Q_EVIDENCE_AVAILABLE = """
    SELECT COUNT(*) AS n,
           COUNT(*) FILTER (WHERE EXISTS (SELECT 1 FROM fund_metrics m
                                          WHERE m.isin = fm.isin AND m.metric = 'srri_nav' AND m.horizon = 'since_inception'
                                            AND m.real_flag = 0 AND m.value IS NOT NULL)) AS with_vol,
           COUNT(*) FILTER (WHERE EXISTS (SELECT 1 FROM fund_benchmarks b
                                          WHERE b.isin = fm.isin AND b.source IN ('MORNINGSTAR', 'KIID')
                                            AND b.asset_class IN ('Equity', 'Fixed Income', 'Mixed'))) AS with_ms
    FROM fund_master fm
    WHERE fm.in_current_universe = 1
"""

Q_DQ_CYCLE = """
    SELECT check_code, level, COUNT(*) AS n
    FROM fund_data_quality_issues
    WHERE detected_at >= %s
    GROUP BY check_code, level
    ORDER BY n DESC, check_code, level
"""

Q_NAV_STALE = """
    SELECT n.isin, MAX(n.date) AS newest, COALESCE(MIN(ns.data_status), '-') AS data_status
    FROM fund_nav_monthly n
    JOIN fund_master fm ON fm.isin = n.isin
    LEFT JOIN nav_sources ns ON ns.isin = n.isin
    WHERE fm.in_current_universe = 1
    GROUP BY n.isin
    HAVING MAX(n.date) < %s
    ORDER BY newest, n.isin
"""

Q_NAV_NEWEST = """
    SELECT n.isin, MAX(n.date) AS newest
    FROM fund_nav_monthly n
    JOIN fund_master fm ON fm.isin = n.isin
    LEFT JOIN nav_sources ns ON ns.isin = n.isin
    WHERE fm.in_current_universe = 1
      AND COALESCE(ns.data_status, 'OK') <> 'STALE_FROZEN'
    GROUP BY n.isin
"""

Q_NAV_SOURCES = """
    SELECT COALESCE(status, '-') AS status, COALESCE(data_status, '-') AS data_status, COUNT(*) AS n
    FROM nav_sources
    GROUP BY COALESCE(status, '-'), COALESCE(data_status, '-')
    ORDER BY n DESC, status, data_status
"""

# Every deflatable nominal metric must have its real pair; a single is a silent deflation gap.
Q_REAL_ORPHANS = """
    SELECT a.metric, COUNT(*) AS n
    FROM fund_metrics a
    JOIN fund_master fm ON fm.isin = a.isin
    WHERE fm.in_current_universe = 1
      AND a.real_flag = 0
      AND a.metric IN ('return_ann', 'sharpe', 'max_dd', 'vol_ann')
      AND NOT EXISTS (SELECT 1 FROM fund_metrics b
                      WHERE b.isin = a.isin AND b.metric = a.metric AND b.horizon = a.horizon
                        AND b.metric_version = a.metric_version AND b.real_flag = 1)
    GROUP BY a.metric
    ORDER BY a.metric
"""

# The metrics proyecto3/src/fund_scorer.py reads at since_inception (return_ann is read deflated).
Q_COVERAGE = """
    SELECT m.metric, COUNT(DISTINCT m.isin) AS n
    FROM fund_metrics m
    JOIN fund_master fm ON fm.isin = m.isin
    WHERE fm.in_current_universe = 1
      AND m.horizon = 'since_inception'
      AND m.value IS NOT NULL
      AND m.value <> 'NaN'::float8
      AND ((m.metric = 'return_ann' AND m.real_flag = 1)
        OR (m.metric IN ('sharpe', 'max_dd', 'alpha_persistence', 'capture_ratio', 'momentum_rank',
                         'fx_contribution_pct', 'srri_nav',
                         'crisis_stress_score_mdd', 'crisis_stress_score_ttr') AND m.real_flag = 0))
    GROUP BY m.metric
    ORDER BY m.metric
"""

# A CALC_VERSION-drift backfill that recomputed funds but ran the macro OLS for none: the quarterly OLS gate
# skipped everything and the macro betas stay on the old version (2026-10-05 RCA). RUN_SUMMARY rows from before
# FND-0208 carry no ols_funds= field and never match.
Q_OLS_ZERO_BACKFILL = """
    SELECT s.batch_id
    FROM p2_pipeline_log s
    WHERE s.step = 'RUN_SUMMARY'
      AND s.created_at >= %s
      AND s.message ~ 'ols_funds=0( |$)'
      AND EXISTS (SELECT 1 FROM p2_pipeline_log b
                  WHERE b.batch_id = s.batch_id AND b.step = 'BACKFILL_START'
                    AND starts_with(b.message, 'CALC_VERSION drift'))
    ORDER BY s.created_at
"""

# FND-0327: what the P2 steps of THIS cycle did. The window is a real instant (the launcher's stamp, made timezone-aware), not a date: a cycle that starts
# at 23:57 and runs P2 at 00:17 would otherwise be confused with an earlier cycle of the same date. Latest RUN_SUMMARY since the cycle started.
Q_P2_RUN_SUMMARY = """
    SELECT s.status, s.message, s.created_at
    FROM p2_pipeline_log s
    WHERE s.step = 'RUN_SUMMARY'
      AND s.created_at >= %s
    ORDER BY s.created_at DESC, s.id DESC
    LIMIT 1
"""

# Any P2 log row since the cycle started: tells a P1-only cycle (P2 never ran: nothing to report) from a P2 that started and left no RUN_SUMMARY (aborted).
Q_P2_ACTIVITY = """
    SELECT EXISTS (SELECT 1 FROM p2_pipeline_log WHERE created_at >= %s)
"""

Q_ALERTS = """
    SELECT a.level, COUNT(*) AS n
    FROM fund_metric_alerts a
    JOIN fund_master fm ON fm.isin = a.isin
    WHERE fm.in_current_universe = 1
    GROUP BY a.level
    ORDER BY a.level
"""

# FND-0243: active funds with NAV whose share-class currency is unknown. With EUR_NAV_CONVERSION_ENABLED they are EXCLUDED from
# EUR scoring (never assumed EUR); while it is off they are scored on their stored NAV as if it were EUR.
# FND-0323 S5 (owner rule 2026-10-25): ISINs with KIID_Status = WRONG_DOC are out of scope -- no valid document, so what only the KIID gives cannot be
# discovered for them -- and they are ineligible in P3 (P3_WRONG_DOC_EXCLUSION_ENABLED); listing them here raised a standing [ATENCION] nobody can act on.
Q_CLASS_CCY_UNKNOWN = """
    SELECT fm.isin
    FROM fund_master fm
    WHERE fm.in_current_universe = 1
      AND fm.fund_currency IS NULL
      AND EXISTS (SELECT 1 FROM fund_nav_monthly n WHERE n.isin = fm.isin)
      AND NOT EXISTS (SELECT 1 FROM fund_kiid_metadata k WHERE k.isin = fm.isin AND k.kiid_status = 'WRONG_DOC')
    ORDER BY fm.isin
"""

# FND-0244 hedging drift, toward Hedged: a fund NOT stored as Hedged that the parser now derives HEDGED (the texts are the heavy part: ~40 MB over the
# ~2,550 remaining active funds; streamed through a server-side cursor). The opposite direction -- a stored Hedged that no current signal supports, left
# by precision fixes because COALESCE never writes NULL (FND-0325) -- is the separate check hedging_unsupported below.
Q_HEDGING_CANDIDATES = """
    SELECT fm.isin, fm.fund_name, fm.hedging_policy, k.language, k.raw_kiid_text
    FROM fund_master fm
    JOIN fund_kiid_metadata k ON k.isin = fm.isin AND k.kiid_class = 1
    WHERE fm.in_current_universe = 1
      AND fm.hedging_policy IS DISTINCT FROM 'Hedged'
      AND k.raw_kiid_text IS NOT NULL
    ORDER BY fm.isin
"""


# ── collection ────────────────────────────────────────────────────────────────────────────────────
# Every statement is passed to execute() as its Q_* constant, never through a wrapper: the SQL sweep
# (tests/test_sql_explain_sweep_pg.py) can only EXPLAIN a statement it can see as a literal at the call.

def _eur_view_on() -> bool:
    sys.path.insert(0, str(ROOT))
    from shared import config
    return bool(config.EUR_NAV_CONVERSION_ENABLED)


def collect(conn, since: date, today: date) -> dict:
    """The raw facts of one cycle as a JSON-serialisable dict. Read-only."""
    active, inactive, total = conn.execute(Q_UNIVERSE).fetchall()[0]
    rel = conn.execute(Q_RELIABILITY).fetchall()[0]
    wrong_doc = [{"isin": r[0], "fund_nature": r[1], "flag": r[2]}
                 for r in conn.execute(Q_WRONG_DOC_STALE).fetchall()]
    nav_stale = [{"isin": r[0], "newest": str(r[1]), "data_status": r[2]}
                 for r in conn.execute(Q_NAV_STALE, (today - timedelta(days=NAV_STALE_DAYS),)).fetchall()]
    dq = [{"check_code": r[0], "level": r[1], "n": int(r[2])}
          for r in conn.execute(Q_DQ_CYCLE, (since,)).fetchall()]
    return {
        "since": str(since),
        "today": str(today),
        "universe": {"active": int(active), "inactive": int(inactive), "total": int(total)},
        "nature": {r[0]: int(r[1]) for r in conn.execute(Q_NATURE).fetchall()},
        "kiid_status": {r[0]: int(r[1]) for r in conn.execute(Q_KIID_STATUS).fetchall()},
        "reliability": {"srri_null": int(rel[0]), "profile_null": int(rel[1]),
                        "dqf_warn": int(rel[2]), "dqf_missing": int(rel[3])},
        "wrong_doc_stale": wrong_doc,
        "low_confidence_nature": int(conn.execute(Q_LOW_CONFIDENCE, (since,)).fetchall()[0][0]),
        "dq_cycle": dq,
        "nav_stale": nav_stale,
        "nav_sources": {f"{r[0]}/{r[1]}": int(r[2]) for r in conn.execute(Q_NAV_SOURCES).fetchall()},
        "real_orphans": {r[0]: int(r[1]) for r in conn.execute(Q_REAL_ORPHANS).fetchall()},
        "coverage": {r[0]: int(r[1]) for r in conn.execute(Q_COVERAGE).fetchall()},
        "alerts": {r[0]: int(r[1]) for r in conn.execute(Q_ALERTS).fetchall()},
        "ols_zero_backfills": [r[0] for r in conn.execute(Q_OLS_ZERO_BACKFILL, (since,)).fetchall()],
        "class_ccy_unknown": [r[0] for r in conn.execute(Q_CLASS_CCY_UNKNOWN).fetchall()],
        "eur_view_on": _eur_view_on(),
    }


# ── P2 outcome of the cycle (FND-0327) ────────────────────────────────────────────────────────────

CYCLE_TZ = "Europe/Madrid"       # the zone of the launcher's stamp (local wall-clock time of the machine that runs the cycle)


def _cycle_tz():
    """The stamp's zone. Falls back to the machine's own zone when the tz database is missing (Windows without `tzdata`): never a naive datetime."""
    try:
        return ZoneInfo(CYCLE_TZ)
    except Exception:                                    # noqa: BLE001 -- ZoneInfoNotFoundError / OSError: only the zone lookup is guarded
        return datetime.now().astimezone().tzinfo


def cycle_start_from_stamp(stamp, since: date) -> tuple:
    """(aware start of the cycle, True when it came from the stamp). `stamp` is the launcher's %Y%m%d_%H%M%S in local time. With no stamp (a manual run) or one that
    cannot be parsed the start is midnight of `since`, in the same zone, and the flag is False. The datetime is always timezone-aware, so PostgreSQL compares real
    instants whatever the session TimeZone is. Pure."""
    tz = _cycle_tz()
    if stamp:
        try:
            return datetime.strptime(stamp, "%Y%m%d_%H%M%S").replace(tzinfo=tz), True
        except ValueError:
            pass
    return datetime.combine(since, datetime.min.time()).replace(tzinfo=tz), False


def classify_p2_outcome(row, started: bool) -> dict:
    """The P2 outcome from the cycle's latest RUN_SUMMARY row `(status, message, created_at)` (None when there is none) and whether any P2 log row exists since the
    cycle started. States: `recomputed` (processed > 0), `cache_only` (processed == 0: every fund was served from the fingerprint cache), `unparsed` (a RUN_SUMMARY that
    shared.cycle_telemetry_ingest cannot read: visible, never skipped) and `not_run` (no RUN_SUMMARY; `started` says whether P2 left any trace, i.e. aborted, or never
    ran in this cycle, e.g. a P1-only cycle). Pure."""
    if row is None:
        return {"state": "not_run", "started": bool(started)}
    status, message, at = row
    sys.path.insert(0, str(ROOT))
    from shared.cycle_telemetry_ingest import parse_run_summary
    values, problems = parse_run_summary(message)
    out = {"status": status, "at": at.isoformat() if hasattr(at, "isoformat") else str(at)}
    if values is None:
        return {**out, "state": "unparsed", "problems": problems}
    return {**out, "state": "cache_only" if values["processed"] == 0 else "recomputed",
            "processed": int(values["processed"]), "skipped": int(values["skipped"]), "written": int(values["written"]),
            "errors": int(values["errors"]), "warnings": int(values["warnings"])}


def collect_p2_outcome(conn, cycle_start: datetime, from_stamp: bool) -> dict:
    """Fail-soft like the other diagnostics: a problem becomes an `error` entry in the report. Read-only."""
    try:
        row = conn.execute(Q_P2_RUN_SUMMARY, (cycle_start,)).fetchone()
        started = bool(conn.execute(Q_P2_ACTIVITY, (cycle_start,)).fetchone()[0]) if row is None else True
        return {**classify_p2_outcome(tuple(row) if row is not None else None, started),
                "cycle_start": cycle_start.isoformat(), "window_from_stamp": bool(from_stamp)}
    except Exception as exc:                             # noqa: BLE001 -- the diagnostics never change the cycle
        try:
            conn.rollback()
        except Exception:                                # noqa: BLE001
            pass
        return {"error": f"{type(exc).__name__}: {exc}"}


def p2_outcome_line(p2: dict) -> str:
    """The one line of the report. Pure."""
    state = p2.get("state")
    if p2.get("error"):
        return f"P2 del ciclo: no disponible ({p2['error']})"
    if state == "recomputed":
        return (f"P2 del ciclo: {p2['processed']} fondos recalculados, {p2['skipped']} servidos de cache, {p2['written']} filas escritas, "
                f"{p2['errors']} errores, {p2['warnings']} avisos")
    if state == "cache_only":
        return f"P2 del ciclo: ningun fondo recalculado (todo en cache: {p2['skipped']} omitidos, {p2['written']} filas escritas)"
    if state == "unparsed":
        return f"P2 del ciclo: RUN_SUMMARY ilegible ({'; '.join(p2.get('problems') or [])})"
    note = "" if p2.get("window_from_stamp", True) else " (ventana = medianoche de --since: no hay --stamp del ciclo)"
    if p2.get("started"):
        return f"P2 del ciclo: empezo pero no dejo RUN_SUMMARY desde {p2.get('cycle_start', '?')}{note}"
    return f"P2 del ciclo: no corrio (sin actividad en p2_pipeline_log desde {p2.get('cycle_start', '?')}){note}"


def p2_outcome_attention(p2) -> list:
    """[ATENCION] sentences: P2 started and left no RUN_SUMMARY (aborted), an unreadable RUN_SUMMARY, or errors. A cycle in which P2 never ran (P1 only) is not one. Pure."""
    if not p2 or p2.get("error"):
        return []
    if p2.get("state") == "not_run" and p2.get("started"):
        return ["P2 empezo en este ciclo pero no escribio RUN_SUMMARY: la ejecucion se interrumpio (revisar el log de P2_calculateIndicators)"]
    if p2.get("state") == "unparsed":
        return [f"RUN_SUMMARY de P2 ilegible ({'; '.join(p2.get('problems') or [])}): el resultado de P2 no se puede resumir"]
    if p2.get("state") in ("recomputed", "cache_only") and p2.get("errors"):
        return [f"P2 termino con {p2['errors']} errores (RUN_SUMMARY errors=)"]
    return []


# ── evidence given to the nature classifier (FND-0422) ────────────────────────────────────────────

EVIDENCE_MIN_DISPATCHES = 50     # fewer dispatches than this (a targeted pass) say nothing about the evidence loads
EVIDENCE_TOLERANCE = 0.10        # healthy passes differ from the stored availability by about 1-2 points (11-13: 1.3% vol, 12% msbench against the same gap)


def nature_evidence_verdict(dispatch: tuple, available: tuple, tolerance: float = EVIDENCE_TOLERANCE, min_rows: int = EVIDENCE_MIN_DISPATCHES) -> dict:
    """`dispatch` = (dispatches, with vol=None, with msbench=None) of the cycle; `available` = (in-universe funds, with a stored srri_nav, with a Morningstar / KIID asset class).
    A source is `missing` when the share of None in the dispatches exceeds the share of funds that lack it in the database by more than `tolerance`: the batch load of that evidence
    failed (a swallowed exception), not the funds. Pure."""
    n, vol_none, ms_none = (int(x) for x in dispatch)
    total, with_vol, with_ms = (int(x) for x in available)
    out = {"dispatches": n, "universe": total, "state": "ok", "missing": []}
    if n < min_rows or total <= 0:
        return {**out, "state": "too_few"}
    for name, none_n, have in (("vol", vol_none, with_vol), ("msbench", ms_none, with_ms)):
        seen, expected = none_n / n, 1 - have / total
        out[f"{name}_none_pct"], out[f"{name}_expected_none_pct"] = round(100 * seen, 1), round(100 * expected, 1)
        if seen - expected > tolerance:
            out["missing"].append(name)
    if out["missing"]:
        out["state"] = "missing"
    return out


def collect_nature_evidence(conn, since: date) -> dict:
    """Fail-soft like the other diagnostics: a problem becomes an `error` entry in the report. Read-only."""
    try:
        dispatch = tuple(conn.execute(Q_EVIDENCE_DISPATCH, (since,)).fetchone())
        available = tuple(conn.execute(Q_EVIDENCE_AVAILABLE).fetchone())
        return nature_evidence_verdict(dispatch, available)
    except Exception as exc:                             # noqa: BLE001 -- the diagnostics never change the cycle
        try:
            conn.rollback()
        except Exception:                                # noqa: BLE001
            pass
        return {"error": f"{type(exc).__name__}: {exc}"}


def nature_evidence_line(ev: dict) -> str:
    """The one line of the report. Pure."""
    if ev.get("error"):
        return f"Evidencia del clasificador de naturaleza: no disponible ({ev['error']})"
    if ev.get("state") == "too_few":
        return f"Evidencia del clasificador de naturaleza: {ev['dispatches']} despachos en el ciclo (pocos para medir)"
    parts = ", ".join(f"{n} None {ev[f'{n}_none_pct']}% (esperado {ev[f'{n}_expected_none_pct']}%)" for n in ("vol", "msbench"))
    return f"Evidencia del clasificador de naturaleza ({ev['dispatches']} despachos): {parts}"


def nature_evidence_attention(ev) -> list:
    """[ATENCION] sentence when a batch load of evidence did not reach the classifier. Pure."""
    if not ev or ev.get("error") or ev.get("state") != "missing":
        return []
    names = {"vol": "banda de volatilidad realizada (fund_metrics srri_nav)", "msbench": "clase de activo Morningstar / KIID (fund_benchmarks)"}
    return [f"el clasificador de naturaleza no recibio {' ni '.join(names[m] for m in ev['missing'])} en la proporcion que existe en la base: "
            "la carga por lotes del inicio de run_block fallo y se trago la excepcion (buscar '[WARN] SC-H' / '[WARN] OPT-B3' en el log de P1); "
            "las naturalezas escritas en este ciclo no usaron esa evidencia"]


# ── hedging drift (FND-0244) ──────────────────────────────────────────────────────────────────────

def scan_hedging_drift(batches, derive, clock=time.perf_counter, slow_s: float = HEDGING_DRIFT_SLOW_S) -> dict:
    """Pure over its inputs. `batches` yields lists of rows (isin, fund_name, stored policy, language, kiid text); `derive(text, language,
    name)` returns the policy a P1 pass would persist. Counts the funds whose stored policy is not Hedged while `derive` says HEDGED, and
    times the three phases separately: waiting for rows (fetch), the detectors (detect) and the comparison (compare)."""
    secs = {"fetch": 0.0, "detect": 0.0, "compare": 0.0}
    drift, scanned = [], 0
    it = iter(batches)
    while True:
        t0 = clock()
        batch = next(it, None)
        secs["fetch"] += clock() - t0
        if batch is None:
            break
        t0 = clock()
        derived = [derive(text, lang, name) for _isin, name, _stored, lang, text in batch]
        secs["detect"] += clock() - t0
        t0 = clock()
        for (isin, _name, stored, _lang, _text), policy in zip(batch, derived):
            if policy == "HEDGED" and (stored or "").upper() != "HEDGED":
                drift.append(isin)
        secs["compare"] += clock() - t0
        scanned += len(batch)
    total = sum(secs.values())
    return {"skipped": False, "scanned": scanned, "count": len(drift), "isins": drift[:HEDGING_DRIFT_LIST],
            "seconds": {**{k: round(v, 3) for k, v in secs.items()}, "total": round(total, 3)}, "slow": total > slow_s}


Q_HEDGING_STORED_HEDGED = """
    SELECT fm.isin, fm.fund_name, fm.hedging_policy, k.language, k.kiid_status, k.raw_kiid_text
    FROM fund_master fm
    JOIN fund_kiid_metadata k ON k.isin = fm.isin AND k.kiid_class = 1
    WHERE fm.in_current_universe = 1
      AND fm.hedging_policy = 'Hedged'
    ORDER BY fm.isin
"""


def scan_hedging_unsupported(rows, decide) -> dict:
    """Pure over its inputs (FND-0325). `rows` = (isin, name, stored, language, kiid_status, text); `decide(row)` returns (retract, reason) -- the
    pipeline's own decision (kiid_parser.decide_hedging_retraction). Counts the stored Hedged that no current signal supports, and those the
    fail-safe keeps (short text, factsheet error or empty, ambiguous own rows)."""
    unsupported, failsafe, scanned = [], 0, 0
    for row in rows:
        scanned += 1
        retract, why = decide(row)
        if retract:
            unsupported.append(row[0])
        elif why.startswith(("short_kiid_text", "factsheet_error", "factsheet_empty", "factsheet_ambiguous", "wrong_doc")):
            failsafe += 1
    return {"skipped": False, "scanned": scanned, "count": len(unsupported), "isins": unsupported[:HEDGING_DRIFT_LIST], "kept_failsafe": failsafe}


def collect_hedging_unsupported(conn) -> dict:
    """Fail-soft, read-only: the stored Hedged that the FND-0325 retraction would clear, whatever the switch says (a fact for the owner)."""
    try:
        sys.path.insert(0, str(ROOT))
        sys.path.insert(0, str(ROOT / "proyecto1"))
        from core.kiid_parser import decide_hedging_retraction, _hedging_retraction_on
        from core.fund_characterizer import detect_currency_hedged
        from proyecto1.harvest.p1_factsheet_sync import factsheet_hedge_evidence
        from shared.db import fail_soft_block
        rows = conn.execute(Q_HEDGING_STORED_HEDGED).fetchall()

        def _load(isin):
            with fail_soft_block(conn):
                return factsheet_hedge_evidence(conn, isin)

        def decide(row):
            isin, name, stored, lang, status, text = row
            ch = detect_currency_hedged((name or "").lower(), text)
            retract, why, _fs = decide_hedging_retraction(stored, text, status, lang, name, ch, lambda: _load(isin), enabled=True)
            return retract, why
        res = scan_hedging_unsupported(rows, decide)
        res["retraction_enabled"] = _hedging_retraction_on()
    except Exception as exc:
        return {"skipped": False, "error": f"{type(exc).__name__}: {str(exc)[:160]}"}
    log.info("hedging_unsupported: %d stored Hedged without a current signal of %d (fail-safe kept %d)%s",
             res["count"], res["scanned"], res["kept_failsafe"], (": " + ", ".join(res["isins"])) if res["isins"] else "")
    return res


def _hedging_batches(conn, size: int = HEDGING_DRIFT_BATCH):
    """Server-side cursor: only `size` texts are ever in memory, whatever the size of the universe."""
    with conn.cursor(name="hedging_drift") as cur:
        cur.execute(Q_HEDGING_CANDIDATES)
        while True:
            rows = cur.fetchmany(size)
            if not rows:
                return
            yield rows


def collect_hedging_drift(conn) -> dict:
    """Fail-soft: the diagnostics never change the cycle, so any problem becomes an `error` entry in the report, not an exception."""
    try:
        sys.path.insert(0, str(ROOT))
        sys.path.insert(0, str(ROOT / "proyecto1"))          # P1 modules import each other as `core.*`
        from core.kiid_parser import derive_hedging_policy
        res = scan_hedging_drift(_hedging_batches(conn), lambda text, lang, name: derive_hedging_policy(text, lang, name)[0])
    except Exception as exc:
        return {"skipped": False, "error": f"{type(exc).__name__}: {str(exc)[:160]}"}
    s = res["seconds"]
    if res["slow"]:
        log.warning("hedging_drift slow: total=%.1fs (limit %.0fs) fetch=%.1fs detect=%.1fs compare=%.1fs scanned=%d",
                    s["total"], HEDGING_DRIFT_SLOW_S, s["fetch"], s["detect"], s["compare"], res["scanned"])
    else:                                  # within the budget: the facts, as a neutral diagnostic
        log.info("hedging_drift: %d funds drift of %d scanned in %.1fs (fetch=%.1fs detect=%.1fs compare=%.1fs)%s",
                 res["count"], res["scanned"], s["total"], s["fetch"], s["detect"], s["compare"],
                 (": " + ", ".join(res["isins"])) if res["isins"] else "")
    return res


# ── analysis (pure: no database, R-7) ─────────────────────────────────────────────────────────────

def collect_backlog_links() -> dict:
    """Relationship state of the action-point backlog (scripts/gov/backlog/backlog_links.py; NORMAS_BACKLOG.md). Never raises: the backlog
    is a different database, and its being down must not cost the cycle report."""
    try:
        sys.path.insert(0, str(ROOT / "scripts" / "audit" / "p2"))
        sys.path.insert(0, str(ROOT / "scripts" / "gov" / "backlog"))
        import backlog_links
        return backlog_links.cycle_summary()
    except Exception as exc:
        return {"error": f"{type(exc).__name__}: {exc}"}


def collect_backlog_violations() -> dict:
    """Violation count and top 3 codes of the backlog (Phase D, FND-0335: backlog.v_backlog_violations). Never raises, like collect_backlog_links."""
    try:
        sys.path.insert(0, str(ROOT))
        from shared import backlog_client
        return backlog_client.violation_summary(top=3)
    except Exception as exc:
        return {"error": f"{type(exc).__name__}: {exc}"}


def collect_collision_queue() -> dict:
    """The collision gate's undecided pairs (Backlog v2 Phase C slice 3, FND-0334; NORMAS_BACKLOG.md 4.6): {'applied': False} until the owner applies `--phase collision`, else
    {'applied': True, 'pairs': [{a, b, age_hours, level}]} oldest first. Read-only; never raises (the backlog is another database: its outage must not cost the report)."""
    try:
        sys.path.insert(0, str(ROOT))
        from shared import backlog_client
        if not backlog_client.collision_store_present():
            return {"applied": False}
        rows = backlog_client.gate_queue()
        return {"applied": True, "pairs": [{"a": r["a"], "b": r["b"], "age_hours": float(r["age_hours"]), "level": r["level"]} for r in rows]}
    except Exception as exc:                                      # noqa: BLE001
        return {"error": f"{type(exc).__name__}: {exc}"}


def collision_alerta_line(cq: dict) -> str:
    """The [ALERTA] line that heads the report when a collision pair has been undecided for 96 hours or more (nothing relaxes when the queue ages), else ''. Pure."""
    old = [p for p in (cq or {}).get("pairs", []) if p.get("level") == "ALERTA"]
    if not old:
        return ""
    return f"[ALERTA] {len(old)} pareja(s) de colision sin decidir desde hace 96 h o mas (la mas antigua {old[0]['a']} / {old[0]['b']}, {old[0]['age_hours']:.0f} h): gate_adjudicate.py --list"


# ── closing conditions that hold (FND-0423) ───────────────────────────────────────────────────────

DEFAULT_CONDITION_KIND = "tests_pass"      # the condition every ticket in flight gets by default: the autopilot closes such a ticket on its own delivery, so it is not a finding of this sweep


def select_closable(rows: list, spec: dict, statuses: dict) -> dict:
    """The tickets that are not closed and whose every closing condition holds, from `rows` = [(ticket, verdict, results)] of rfd_matrix_probe.evaluate over the conditions `spec` = {ticket: [(kind, *args)]}.
    A ticket whose only conditions are the default `tests_pass` is left out (the autopilot's); one with a manual condition waits for its person (`manual`); one that fails or cannot be read is not listed.
    Returns {'closable': [{ticket, status, kinds, evidence}], 'manual': [tickets], 'blocked': n, 'evaluated': n}. Pure."""
    closable, manual, blocked = [], [], 0
    for tid, v, results in rows:
        kinds = sorted({p[0] for p in spec.get(tid, [])})
        status = statuses.get(tid)
        if status is None or status == "CLOSED":
            continue
        if v == "BLOCKED":
            blocked += 1
        elif v == "MANUAL":
            manual.append(tid)
        elif v == "READY" and set(kinds) - {DEFAULT_CONDITION_KIND}:
            closable.append({"ticket": tid, "status": status, "kinds": kinds, "evidence": [d for ok, d in results if ok][:4]})
    return {"closable": sorted(closable, key=lambda c: c["ticket"]), "manual": sorted(manual), "blocked": blocked, "evaluated": len(rows)}


def collect_closable_on_evidence() -> dict:
    """Runs the closing conditions of the open tickets that carry one beyond the default and lists the ones that all hold ("closable on evidence"). Read-only: it moves nothing, closing stays an event (a `Closes:`
    delivery, the owner's close_release.py, or an agent's REJECTED / DUPLICATED). {'applied': False} until the owner applies the sync phase; {'error': ...} on any failure (the backlog is another database and a
    probe may need the fondos one: neither may cost the report)."""
    try:
        sys.path.insert(0, str(ROOT))
        sys.path.insert(0, str(ROOT / "scripts" / "gov" / "backlog"))
        import shared.config  # noqa: F401  (loads .env)
        from shared import backlog_client
        import rfd_matrix_probe
        stored = backlog_client.close_conditions()
        if stored is None:
            return {"applied": False}
        statuses = {t["action_point_id"]: t["status"] for t in backlog_client.list_tickets(open_only=True)}
        spec = {tid: probes for tid, probes in stored.items() if tid in statuses and any(p[0] != DEFAULT_CONDITION_KIND for p in probes)}
        out = select_closable(rfd_matrix_probe.evaluate(spec), spec, statuses) if spec else {"closable": [], "manual": [], "blocked": 0, "evaluated": 0}
        return {"applied": True, **out}
    except Exception as exc:                                      # noqa: BLE001
        return {"error": f"{type(exc).__name__}: {exc}"}


def closable_line(c: dict) -> str:
    """The one line of the report. Pure."""
    if c.get("error"):
        return f"Tickets cerrables por evidencia: no disponible ({c['error']})"
    if not c.get("applied"):
        return "Tickets cerrables por evidencia: condiciones de cierre sin aplicar (migrate_backlog_v2.py --phase sync)"
    ids = ", ".join(f"{x['ticket']} ({x['status']})" for x in c["closable"][:TOP_N]) or "ninguno"
    return (f"Tickets cerrables por evidencia: {len(c['closable'])} de {c['evaluated']} evaluados ({ids}); {len(c['manual'])} esperan una condicion manual, "
            f"{c['blocked']} con alguna condicion sin cumplir")


def closable_attention(c) -> list:
    """[ATENCION] sentence when open tickets have every closing condition satisfied. Informational: closing is still an event. Pure."""
    if not c or c.get("error") or not c.get("applied") or not c.get("closable"):
        return []
    ids = ", ".join(x["ticket"] for x in c["closable"][:TOP_N])
    return [f"{len(c['closable'])} ticket(s) abiertos con TODAS sus condiciones de cierre cumplidas ({ids}): cerrarlos es un evento (entrega con `Closes:`, close_release.py del propietario, o REJECTED / DUPLICATED)"]


def collect_stale_reads(conn) -> dict:
    """V-STALE-READ (FND-0332): the ticket statuses stored with the flags of the latest telemetry cycle that were read before the ticket last
    moved. {'applied': False} until the owner adds control.cycle_flag.ap_status_read_ts. Read-only; never raises."""
    try:
        sys.path.insert(0, str(ROOT))
        from shared import backlog_client
        from shared.cycle_telemetry import stale_reads
        has_col = conn.execute("SELECT EXISTS (SELECT 1 FROM pg_attribute WHERE attrelid = to_regclass('control.cycle_flag') "
                               "AND attname = 'ap_status_read_ts' AND NOT attisdropped)").fetchone()[0]
        if not has_col:
            return {"applied": False}
        cols = ("ap_id", "ap_status", "ap_status_read_ts")
        rows = conn.execute("SELECT ap_id, ap_status, ap_status_read_ts FROM control.cycle_flag WHERE ap_id IS NOT NULL AND cycle_id = "
                            "(SELECT cycle_id FROM control.cycle_run ORDER BY started_at DESC LIMIT 1)").fetchall()
        flags = [dict(zip(cols, r)) for r in rows]
        out = stale_reads(flags, backlog_client.latest_status_events(sorted({f["ap_id"] for f in flags})))
        for s in out["stale"]:                                    # the report is written as JSON
            s["read_ts"], s["event_ts"] = s["read_ts"].isoformat(), s["event_ts"].isoformat()
        out["applied"] = True
        return out
    except Exception as exc:                                      # noqa: BLE001 -- the backlog is another database: its outage must not cost the report
        try:
            conn.rollback()
        except Exception:                                         # noqa: BLE001
            pass
        return {"error": f"{type(exc).__name__}: {exc}"}


def collect_deploy_watcher() -> dict:
    """FND-0465: is the deploy watcher (publication of master, pending backlog DDL) running? Read-only; never raises."""
    try:
        sys.path.insert(0, str(ROOT))
        from shared.watcher_state import watcher_status
        return watcher_status()
    except Exception as exc:                                      # noqa: BLE001 -- the check never costs the report
        return {"error": f"{type(exc).__name__}: {str(exc)[:160]}"}


def deploy_watcher_lines(out: dict | None) -> list:
    """The [ATENCION] sentence of a watcher that is down; nothing when it runs. Pure."""
    if not out:
        return []
    if out.get("error"):
        return [f"vigilante de despliegue: no se pudo comprobar ({out['error']})"]
    if out.get("running"):
        return []
    return [f"vigilante de despliegue DOWN ({out.get('detail', '')}): master no se publica solo y el DDL pendiente del backlog no se aplica; "
            "arrancarlo: python scripts/gov/backlog/owner_deploy.py watch (tambien arranca al iniciar sesion)"]


def collect_cycle_flags(conn, cycle_id: str | None) -> dict:
    """FND-0239: the telemetry warnings of the cycle being reported (`cycle_id` = FONDOS_CYCLE_ID; without it, the latest recorded cycle).
    This report runs BEFORE telemetry closes the cycle, so the stored flags are joined with the same catalogue rules evaluated here, read-only
    (one implementation, P#11). Read-only; never raises (an unreadable source becomes an `error` key, not a failed report)."""
    try:
        sys.path.insert(0, str(ROOT))
        from shared import cycle_telemetry_flags as ctf
        if not cycle_id:
            row = conn.execute("SELECT cycle_id FROM control.cycle_run ORDER BY started_at DESC LIMIT 1").fetchone()
            cycle_id = row[0] if row else None
        if not cycle_id:
            return {"cycle_id": None, "flags": []}
        rows = conn.execute("SELECT flag_code, severity, scope, detail, ap_id FROM control.cycle_flag WHERE cycle_id = %s", (cycle_id,)).fetchall()
        keys = ("flag_code", "severity", "scope", "detail", "ap_id")
        flags = [dict(zip(keys, r)) for r in rows]
        seen = {(f["flag_code"], f["scope"]) for f in flags}
        for code, severity, scope, detail, _evidence in ctf.evaluate(ctf.load_facts(conn, cycle_id), "OK"):
            if (code, scope) not in seen:
                flags.append({"flag_code": code, "severity": severity, "scope": scope, "detail": detail, "ap_id": None})
        return {"cycle_id": cycle_id, "flags": flags}
    except Exception as exc:                                      # noqa: BLE001 -- telemetry never costs the report
        try:
            conn.rollback()
        except Exception:                                         # noqa: BLE001
            pass
        return {"error": f"{type(exc).__name__}: {str(exc)[:160]}"}


def cycle_flag_lines(out: dict) -> list:
    """The [ATENCION] sentences of the telemetry warnings: HIGH first, then WARN; INFO is not an attention item. Pure."""
    if not out:
        return []
    if out.get("error"):
        return [f"telemetria de ciclo: los avisos no se pudieron leer ({out['error']})"]
    rank = {"HIGH": 0, "WARN": 1}
    shown = sorted((f for f in out.get("flags", []) if f["severity"] in rank), key=lambda f: (rank[f["severity"]], f["flag_code"], f["scope"]))
    return [f"telemetria {f['flag_code']} [{f['severity']}]{' ' + f['scope'] if f['scope'] else ''}: {f['detail']} "
            f"({'ticket ' + f['ap_id'] if f['ap_id'] else 'sin ticket'})" for f in shown]


def collect_governance(conn, today: date | None = None) -> dict:
    """Data-governance facts of the cycle (FND-0251): accepted audit residuals about to lapse (or whose AP is already CLOSED) and the
    reasoned overrides the PRODUCTION scenario was promoted with. Read-only; never raises (an unreadable source becomes an `error` key,
    not a failed report)."""
    out: dict = {"residual_attention": [], "production_overrides": {}}
    try:
        sys.path.insert(0, str(ROOT))
        from shared.config import AUDIT_RESIDUAL_EXPIRY_WARN_DAYS
        from shared.backlog_client import get_action_point_status
        from shared.statistical_audit.accepted_residuals import attention_lines
        for domain in ("p2_metrics", "cost_attributes"):
            out["residual_attention"] += [f"[{domain}] {line}" for line in
                                          attention_lines(conn, domain, AUDIT_RESIDUAL_EXPIRY_WARN_DAYS, today,
                                                          ap_status=get_action_point_status)]
        from shared import config as _cfg_ex                      # FND-0394: verified-genuine exemptions about to expire / in their grace build / lapsed
        from shared.data_exemption import attention_lines as exemption_lines, load_build_dates
        out["residual_attention"] += [f"[data_suspect] {line}" for line in
                                      exemption_lines(_cfg_ex.DATA_SUSPECT_EXEMPTIONS, today or date.today(), load_build_dates(conn), _cfg_ex.DATA_SUSPECT_EXEMPTION_WARN_DAYS)]
        from shared.data_hold import attention_lines as hold_lines   # FND-0402 S0a: data holds about to expire or lapsed while still listed
        out["residual_attention"] += [f"[data_hold] {line}" for line in
                                      hold_lines(_cfg_ex.P3_DATA_HOLDS, today or date.today(), _cfg_ex.P3_DATA_HOLD_WARN_DAYS)]
    except Exception as exc:                                      # noqa: BLE001
        out["error"] = f"{type(exc).__name__}: {exc}"
    try:
        from proyecto3.src import scenario_lifecycle as lc
        prod = lc.production_scenario_id(conn)
        if prod:
            row = conn.execute("SELECT message FROM ingestion_log WHERE step = %s AND message LIKE %s "
                               "ORDER BY created_at DESC LIMIT 1", (lc.STEP_PROMOTED, f"scenario {prod} promoted%")).fetchone()
            message = row[0] if row else ""
            out["production_overrides"] = {"scenario": prod,
                                           "overrides": [p.strip() for p in message.split("; ") if p.strip().startswith("[OVERRIDE:")]}
    except Exception as exc:                                      # noqa: BLE001
        try:
            conn.rollback()
        except Exception:                                         # noqa: BLE001
            pass
        out.setdefault("error", f"{type(exc).__name__}: {exc}")
    return out


def nav_lag_summary(newest: dict, tolerance_days: int = NAV_LAG_TOLERANCE_DAYS) -> dict:
    """How many funds are behind the rest. `newest` = {isin: newest monthly NAV date}. The REFERENCE is the 90th-percentile date, not the maximum:
    a handful of future- or weekend-stamped points must not make every other fund look late. A fund lags when reference - newest > tolerance_days."""
    if not newest:
        return {"funds": 0, "reference": None, "lagging": 0, "share": 0.0, "examples": []}
    dates = sorted(newest.values())
    reference = dates[int(0.9 * (len(dates) - 1))]
    lagging = sorted((i for i, d in newest.items() if (reference - d).days > tolerance_days), key=lambda i: (newest[i], i))
    return {"funds": len(newest), "reference": str(reference), "lagging": len(lagging), "share": len(lagging) / len(newest),
            "oldest": str(newest[lagging[0]]) if lagging else None, "examples": lagging[:5]}


def collect_nav_lag(conn) -> dict:
    """NAV lag of the active universe (nav_lag_summary). Read-only; never raises (an unreadable source becomes an `error` key)."""
    try:
        return nav_lag_summary({r[0]: r[1] for r in conn.execute(Q_NAV_NEWEST).fetchall()})
    except Exception as exc:                                  # noqa: BLE001
        try:
            conn.rollback()
        except Exception:                                     # noqa: BLE001
            pass
        return {"error": f"{type(exc).__name__}: {exc}"}


def collect_sovereign_stress(conn) -> dict:
    """State of the sovereign-stress rules over the 10y government yields in series_macro (shared/sovereign_stress.py, FND-0294 step 5).
    MONITOR-ONLY and read-only; never raises (an unreadable source becomes an `error` key). `lines` are the [ATENCION] items, `status` the report line."""
    try:
        sys.path.insert(0, str(ROOT))
        from shared import sovereign_stress as ss
        rows = conn.execute("SELECT date, geography, value FROM series_macro WHERE indicator = %s", (ss.YIELD_INDICATOR,)).fetchall()
        y = ss.yields_from_rows(rows)
        res = ss.monitor(y)
        out = {"state": res["state"], "month": res["month"], "rules": res["rules"], "readings": res["readings"], "missing": res["missing"],
               "headroom": res.get("headroom", {}), "lagging": res.get("lagging", {}), "unreachable": res.get("unreachable", []),
               "status": ss.status_line(res), "lines": ss.attention_lines(res)}
        if res["state"] == "OK":                              # FND-0317: context readings (no thresholds); a failure here never hides the monitor
            try:
                ipc = ss.ipc_from_rows(conn.execute("SELECT date, geography, value FROM series_macro WHERE indicator = %s", ("ipc_index",)).fetchall())
                debt = ss.debt_from_rows(conn.execute("SELECT date, geography, value FROM series_macro WHERE indicator = %s", ("debt_gdp_pct",)).fetchall())
                ctx = ss.context_readings(y, ipc, debt, res["month"])
                out["context"] = ss.context_line(ctx)
                out["context_data"] = {"real_yield": ctx["real_yield"], "debt_gdp": {g: list(v) for g, v in ctx["debt_gdp"].items()}}
            except Exception as exc:                          # noqa: BLE001
                try:
                    conn.rollback()
                except Exception:                             # noqa: BLE001
                    pass
                out["context_error"] = f"{type(exc).__name__}: {exc}"
        return out
    except Exception as exc:                                  # noqa: BLE001
        try:
            conn.rollback()
        except Exception:                                     # noqa: BLE001
            pass
        return {"error": f"{type(exc).__name__}: {exc}"}


def collect_macro_freshness(conn, today: date) -> dict:
    """Per-series staleness of series_macro against each series' own limit (shared/macro_freshness.py, FND-0256) and the leg-by-leg state of the
    composite regime inputs (ipc_yoy_avg). Read-only, informational; never raises (an unreadable source becomes an `error` key)."""
    try:
        sys.path.insert(0, str(ROOT))
        from shared import macro_freshness as mf
        rows = conn.execute("SELECT indicator, geography, MAX(date) FROM series_macro GROUP BY indicator, geography").fetchall()
        statuses = mf.assess({(r[0], r[1]): r[2] for r in rows}, today)
        composites = mf.composite_legs(statuses)
        return {"series": len(statuses), "stale": [f"{s.indicator}/{s.geography}" for s in statuses if s.stale],
                "composites": {k: v["state"] for k, v in composites.items()}, "lines": mf.attention_lines(statuses, composites)}
    except Exception as exc:                                  # noqa: BLE001
        try:
            conn.rollback()
        except Exception:                                     # noqa: BLE001
            pass
        return {"error": f"{type(exc).__name__}: {exc}"}


def collect_period_key_contract(conn) -> dict:
    """R-9's data contract (FND-0300): which stamp convention each stored series actually carries.

    R-9 tells a calculation to convert every stamp to the canonical period key at its boundary; this is the check that the
    assumption underneath it still holds -- that we know what each table is stamped with. It catches a source that quietly
    changes convention (the macro OLS defect's precondition) and a `(isin, month)` duplicate, which turns any period-key join
    into a silent row collapse. The verdicts come from `shared/period_key_contract.py`, shared with
    `scripts/audit/p2/period_key_invariance.py --contract-only`, so the cycle report and the standing audit cannot disagree.
    Read-only, informational; never raises (an unreadable source becomes an `error` key)."""
    try:
        sys.path.insert(0, str(ROOT))
        sys.path.insert(0, str(ROOT / "scripts" / "audit" / "p2"))
        sys.path.insert(0, str(ROOT / "scripts" / "gov" / "backlog"))       # scripts/gov/backlog is not a package (same as backlog_links above)
        import period_key_invariance
        return period_key_invariance.contract_check(conn)
    except Exception as exc:                                  # noqa: BLE001
        try:
            conn.rollback()
        except Exception:                                     # noqa: BLE001
            pass
        return {"error": f"{type(exc).__name__}: {exc}"}


def coverage_pct(report: dict) -> dict:
    """Share (0-100) of the active universe that has each P3-consumed metric."""
    active = report.get("universe", {}).get("active", 0)
    if not active:
        return {}
    return {m: 100.0 * n / active for m, n in report.get("coverage", {}).items()}


def _delta(cur: dict, prev: dict | None) -> dict:
    """{key: cur - prev} over the keys present in either; empty without a previous report."""
    if not prev:
        return {}
    return {k: cur.get(k, 0) - prev.get(k, 0) for k in set(cur) | set(prev) if cur.get(k, 0) != prev.get(k, 0)}


def attention_items(report: dict, previous: dict | None) -> list:
    """What deserves a look, as sentences. Informational: nothing here stops a cycle."""
    items = []
    u = report["universe"]
    if previous:
        d = u["active"] - previous.get("universe", {}).get("active", u["active"])
        if d:
            items.append(f"universo activo {d:+d} fondos desde el informe anterior ({previous.get('stamp', '?')})")
    if report["wrong_doc_stale"]:
        items.append(f"{len(report['wrong_doc_stale'])} fondos WRONG_DOC con Data_Quality_Flag distinto de WARN "
                     "(clasificacion y costes antiguos con apariencia de vigentes para P2/P3)")
    stale = [r for r in report["nav_stale"] if r["data_status"] != "STALE_FROZEN"]
    if stale:
        items.append(f"{len(stale)} fondos activos con NAV mensual de mas de {NAV_STALE_DAYS} dias sin estar "
                     "marcados STALE_FROZEN: el proveedor no publica NAV nuevo y aun no han pasado los dias del congelado automatico; "
                     "decidir en P1 si siguen en el universo (fund_master.In_Current_Universe); nav_discovery --mode update solo vuelve a consultar")
    orphans = sum(report["real_orphans"].values())
    if orphans:
        items.append(f"{orphans} metricas nominales sin su par real (hueco silencioso de deflacion): "
                     + ", ".join(f"{m}={n}" for m, n in report["real_orphans"].items()))
    items += p2_outcome_attention(report.get("p2_outcome"))  # absent in reports written before FND-0327
    items += nature_evidence_attention(report.get("nature_evidence"))  # absent in reports written before FND-0422
    items += closable_attention(report.get("closable_on_evidence"))   # absent in reports written before FND-0423
    zero_ols = report.get("ols_zero_backfills", [])          # absent in reports written before this check
    if zero_ols:
        items.append(f"{len(zero_ols)} ejecucion(es) P2 con backfill por CALC_VERSION terminaron con ols_funds=0 "
                     f"({', '.join(zero_ols)}): el OLS macro no se recalculo y las betas macro siguen en la version "
                     "anterior; la puerta de betas (beta_shift_audit) fallara")
    unk = report.get("class_ccy_unknown", [])               # absent in reports written before this check (FND-0243)
    if unk:
        fate = ("EXCLUIDOS del scoring EUR (EUR_NAV_CONVERSION_ENABLED)" if report.get("eur_view_on") else
                "puntuados hoy como si su NAV fuera EUR; quedaran EXCLUIDOS al activar EUR_NAV_CONVERSION_ENABLED")
        items.append(f"{len(unk)} fondos activos con NAV y sin divisa de clase (Fund_Currency NULL): {fate} "
                     f"(p. ej. {', '.join(unk[:5])}); resolver en P1 (FND-0243)")
    hd = report.get("hedging_drift") or {}                  # absent in reports written before this check
    if hd.get("count"):
        items.append(f"{hd['count']} fondos activos con Hedging_Policy distinta de Hedged que el parser actual deriva como HEDGED "
                     f"(p. ej. {', '.join(hd.get('isins', [])[:5])}): deriva por cambio de codigo, no por KIID nuevo; "
                     "un ciclo P1 completo los corrige (COALESCE). Esperado tras el ciclo: 0")
    if hd.get("error"):
        items.append(f"no se pudo calcular la deriva de Hedging_Policy: {hd['error']}")
    hu = report.get("hedging_unsupported") or {}            # absent in reports written before FND-0325
    if hu.get("count"):
        items.append(f"{hu['count']} fondos activos guardados como Hedged sin ninguna senal actual (texto KIID, nombre, caracterizador, ficha DB) "
                     f"(p. ej. {', '.join(hu.get('isins', [])[:5])}): COALESCE no los borra; "
                     + ("el proximo pase P1 los retracta (FND-0325). Esperado tras el ciclo: 0" if hu.get("retraction_enabled")
                        else "se retractan al activar HEDGING_RETRACTION_ENABLED (FND-0325, orden del propietario)"))
    if hu.get("error"):
        items.append(f"no se pudo calcular Hedging_Policy sin senal: {hu['error']}")
    bl = report.get("backlog_links") or {}                  # absent in reports written before this check
    if bl.get("blocked_in_progress"):
        items.append(f"{len(bl['blocked_in_progress'])} tickets en curso con un prerequisito DEPENDS_ON sin cerrar "
                     f"({', '.join(bl['blocked_in_progress'][:6])}): backlog_links.py --for <id>")
    sr = report.get("stale_reads") or {}                    # absent in reports written before this check (FND-0332)
    if sr.get("stale"):
        ex = ", ".join(f"{s['ap_id']} guardado {s['stored']}, ahora {s['current']}" for s in sr["stale"][:3])
        items.append(f"V-STALE-READ: {len(sr['stale'])} estado(s) de ticket guardados con los flags del ciclo se leyeron antes del ultimo "
                     f"cambio del ticket ({ex}); decidir con el estado actual del backlog, no con la copia")
    cq = report.get("collision_queue") or {}                # absent in reports written before this check (FND-0334)
    aten = [p for p in cq.get("pairs", []) if p["level"] in ("ATENCION", "ALERTA")]
    if aten:
        items.append(f"{len(aten)} pareja(s) de colision sin decidir desde hace 48 h o mas (la mas antigua {aten[0]['a']} / {aten[0]['b']}, "
                     f"{aten[0]['age_hours']:.0f} h): el propietario las decide con gate_adjudicate.py --list")
    gov = report.get("governance") or {}                    # absent in reports written before this check (FND-0251)
    for line in gov.get("residual_attention", []):
        items.append(line)
    po = gov.get("production_overrides") or {}
    if po.get("overrides"):
        items.append(f"el escenario PRODUCCION {po['scenario']} se promovio con {len(po['overrides'])} override(s) de datos que siguen "
                     f"vigentes hasta que otro lo sustituya: {' | '.join(po['overrides'])[:300]}")
    if gov.get("error"):
        items.append(f"no se pudo evaluar la gobernanza de datos (residuales / overrides): {gov['error']}")
    nl = report.get("nav_lag") or {}                        # absent in reports written before this check (FND-0295/0296)
    if nl.get("error"):
        items.append(f"no se pudo evaluar el desfase de NAV: {nl['error']}")
    elif nl.get("funds") and nl["share"] > NAV_LAG_ATTENTION_SHARE:
        items.append(f"{nl['lagging']} de {nl['funds']} fondos activos ({100 * nl['share']:.0f}%) tienen su ultimo NAV mas de {NAV_LAG_TOLERANCE_DAYS} dias por "
                     f"detras de la fecha de referencia {nl['reference']} (el mas antiguo {nl['oldest']}; p. ej. {', '.join(nl['examples'][:3])}): carga NAV parcial. "
                     "La auditoria los excluye de los bloques transversales y la puerta [GATE:DATA_COVERAGE] puede rechazar una cartera que los contenga. "
                     "Revisar 'Fondos sin datos' en el log de la carga y relanzar solo la carga (nav_discovery --mode load)")
    mfr = report.get("macro_freshness") or {}               # absent in reports written before this check (FND-0256)
    items += mfr.get("lines", [])
    if mfr.get("error"):
        items.append(f"no se pudo evaluar la frescura de las series macro: {mfr['error']}")
    sst = report.get("sovereign_stress") or {}              # absent in reports written before this check (FND-0294)
    items += sst.get("lines", [])
    if sst.get("error"):
        items.append(f"no se pudo evaluar el monitor de estres soberano (FND-0294): {sst['error']}")
    pkey = report.get("period_key_contract") or {}          # absent in reports written before this check (FND-0300, R-9)
    items += pkey.get("attention", [])
    if pkey.get("error"):
        items.append(f"no se pudo evaluar el contrato de sellos de fecha (R-9): {pkey['error']}")
    # A slow run is NOT an attention item: it is a constant of the corpus (measured 2026-10-08: ~14 s, all in the KIID regexes), so an item would
    # repeat every cycle. It is a WARNING in the log and a marker on the report line; the check stays active (--no-hedging-drift skips it).
    if previous:
        cur_pct, prev_pct = coverage_pct(report), coverage_pct(previous)
        for m in sorted(cur_pct):
            if m in prev_pct and prev_pct[m] - cur_pct[m] > COVERAGE_DROP_PP:
                items.append(f"cobertura de {m} cae {prev_pct[m] - cur_pct[m]:.1f} pp "
                             f"({prev_pct[m]:.1f}% -> {cur_pct[m]:.1f}%): metrica que lee P3")
        for m in sorted(set(prev_pct) - set(cur_pct)):
            items.append(f"{m} ya no tiene ningun fondo con valor (antes {prev_pct[m]:.1f}%): metrica que lee P3")
    items.extend(cycle_flag_lines(report.get("cycle_flags")))
    items.extend(deploy_watcher_lines(report.get("deploy_watcher")))
    return items


def find_previous(out_dir: Path, current_name: str) -> Path | None:
    """Newest report in out_dir other than the one being written (names sort chronologically)."""
    others = sorted(p for p in out_dir.glob(REPORT_GLOB) if p.name != current_name)
    return others[-1] if others else None


def load_report(path: Path | None) -> dict | None:
    if path is None:
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _kv(title: str, cur: dict, prev: dict | None, top: int = TOP_N) -> list:
    delta = _delta(cur, prev.get(title) if prev else None) if prev else {}
    out = []
    for k, n in sorted(cur.items(), key=lambda kv: (-kv[1], kv[0]))[:top]:
        d = f"  ({delta[k]:+d})" if k in delta else ""
        out.append(f"    {k:<34} {n:>7}{d}")
    return out


def render_text(report: dict, previous: dict | None, items: list) -> str:
    u, rel = report["universe"], report["reliability"]
    L = ["=" * 60,
         f" P1+P2 -- informe de ciclo  {report.get('stamp', '')}",
         f" ciclo desde {report['since']}; comparado con: {previous.get('stamp', '?') if previous else 'nada (primer informe)'}",
         "=" * 60,
         f"Universo: activos={u['active']} inactivos={u['inactive']} total={u['total']}",
         "Fund_Nature (activos):"] + _kv("nature", report["nature"], previous)
    L += ["KIID_Status (activos, KIID_Class=1):"] + _kv("kiid_status", report["kiid_status"], previous)
    L += [f"Fiabilidad: SRRI nulo={rel['srri_null']}  Profile nulo={rel['profile_null']}  "
          f"DQ flag WARN={rel['dqf_warn']} MISSING={rel['dqf_missing']}  "
          f"Fund_Nature con confianza baja este ciclo={report['low_confidence_nature']}"]
    wd = report["wrong_doc_stale"]
    L += [f"WRONG_DOC con flag != WARN: {len(wd)}"] + [f"    {r['isin']}  {r['fund_nature']}  flag={r['flag']}" for r in wd[:TOP_N]]
    dq = sorted(report["dq_cycle"], key=lambda r: (_LEVEL_RANK.get(r["level"], 9), -r["n"], r["check_code"]))
    L += [f"Incidencias DQ detectadas desde {report['since']}: {sum(r['n'] for r in dq)} en {len(dq)} grupos"]
    L += [f"    {r['level']:<9} {r['check_code']:<40} {r['n']:>6}" for r in dq[:TOP_N]]
    ns = report["nav_stale"]
    frozen = sum(1 for r in ns if r["data_status"] == "STALE_FROZEN")
    L += [f"NAV mensual > {NAV_STALE_DAYS} dias: {len(ns)} fondos activos ({frozen} STALE_FROZEN)"]
    L += [f"    {r['isin']}  ultimo NAV {r['newest']}  data_status={r['data_status']}"
          for r in [r for r in ns if r["data_status"] != "STALE_FROZEN"][:TOP_N]]
    L += ["nav_sources (status/data_status):"] + _kv("nav_sources", report["nav_sources"], previous)
    L += [f"Pares real/nominal incompletos: {sum(report['real_orphans'].values())}"
          + (" (" + ", ".join(f"{m}={n}" for m, n in report["real_orphans"].items()) + ")" if report["real_orphans"] else "")]
    pct, ppct = coverage_pct(report), coverage_pct(previous) if previous else {}
    L += ["Cobertura de las metricas que lee P3 (since_inception, % del universo activo):"]
    for m in sorted(pct):
        d = f"  ({pct[m] - ppct[m]:+.1f} pp)" if m in ppct and abs(pct[m] - ppct[m]) >= 0.05 else ""
        L += [f"    {m:<28} {report['coverage'][m]:>6}  {pct[m]:6.1f}%{d}"]
    unk = report.get("class_ccy_unknown")
    if unk is not None:
        L += [f"Divisa de clase desconocida (activos con NAV): {len(unk)}"] + ([f"    {', '.join(unk[:TOP_N])}"] if unk else [])
    L += ["Alertas rolling (activos): " + (", ".join(f"{k}={v}" for k, v in report["alerts"].items()) or "ninguna")]
    if report.get("p2_outcome"):                                # absent in reports written before FND-0327
        L += [p2_outcome_line(report["p2_outcome"])]
    if report.get("nature_evidence"):                           # absent in reports written before FND-0422
        L += [nature_evidence_line(report["nature_evidence"])]
    if report.get("closable_on_evidence"):                      # absent in reports written before FND-0423
        L += [closable_line(report["closable_on_evidence"])]
    hd = report.get("hedging_drift")
    if hd:
        if hd.get("skipped"):
            L += ["Deriva de Hedging_Policy: omitida (--no-hedging-drift)"]
        elif hd.get("error"):
            L += [f"Deriva de Hedging_Policy: no disponible ({hd['error']})"]
        else:
            s = hd["seconds"]
            L += [f"Deriva de Hedging_Policy: {hd['count']} fondos de {hd['scanned']} revisados "
                  f"(fetch={s['fetch']:.1f}s detect={s['detect']:.1f}s compare={s['compare']:.1f}s total={s['total']:.1f}s)"
                  + (f" [WARN lento: limite {HEDGING_DRIFT_SLOW_S:.0f}s]" if hd.get("slow") else "")]
            if hd.get("isins"):                  # neutral diagnostic: which funds (the first HEDGING_DRIFT_LIST)
                L += ["    " + ", ".join(hd["isins"])]
    hu = report.get("hedging_unsupported")
    if hu and not hu.get("skipped"):
        if hu.get("error"):
            L += [f"Hedging_Policy 'Hedged' sin senal: no disponible ({hu['error']})"]
        else:
            L += [f"Hedging_Policy 'Hedged' sin senal: {hu['count']} de {hu['scanned']} revisados (fail-safe conserva {hu['kept_failsafe']}; "
                  f"retraccion {'ON' if hu.get('retraction_enabled') else 'OFF'})"]
    nl = report.get("nav_lag")
    if nl and not nl.get("error") and nl.get("funds"):
        L += [f"Desfase de NAV: {nl['lagging']} de {nl['funds']} fondos activos ({100 * nl['share']:.1f}%) mas de {NAV_LAG_TOLERANCE_DAYS} dias por detras de "
              f"la referencia {nl['reference']}"]
    mfr = report.get("macro_freshness")
    if mfr and not mfr.get("error"):
        L += [f"Frescura macro: {mfr['series']} series, {len(mfr['stale'])} caducadas"
              + (f" ({', '.join(mfr['stale'][:6])})" if mfr["stale"] else "")
              + "; entradas de regimen: " + ", ".join(f"{k}={v}" for k, v in mfr["composites"].items())]
    sst = report.get("sovereign_stress")
    if sst and not sst.get("error"):
        L += [sst["status"]]
        if sst.get("context"):
            L += [sst["context"]]                             # FND-0317: readings only, never an [ATENCION] item
    pk = report.get("period_key_contract")
    if pk:
        if pk.get("error"):
            L += [f"Contrato de sellos de fecha (R-9): no disponible ({pk['error']})"]
        else:
            nav, macro = pk["nav"], pk["macro"]
            L += [f"Contrato de sellos de fecha (R-9): NAV mensual {100 * nav['off_month_end_share']:.1f}% fuera del fin de mes "
                  f"({100 * nav['off_month_end_drift']:+.1f} pp), {nav['duplicate_months']} meses con dos fechas, "
                  f"{nav['isin_month_duplicates']} duplicados (isin, mes); series_macro "
                  f"{sum(1 for m in macro if m['state'] == 'unexpected')} inesperadas y "
                  f"{sum(1 for m in macro if m['state'] == 'unknown')} sin declarar de {len(macro)}"]
    bl = report.get("backlog_links")
    if bl:
        if bl.get("error"):
            L += [f"Relaciones del backlog: no disponible ({bl['error']})"]
        elif not bl.get("store_applied"):
            L += [f"Relaciones del backlog: almacen sin aplicar; {bl['candidates_unreviewed']} candidatas sin revisar "
                  f"({bl['candidates_stated']} citadas en texto), {bl['clusters']} grupos entre {bl['open']} tickets abiertos"]
        else:
            L += [f"Relaciones del backlog: {bl['links_confirmed']} confirmadas, {bl['open_depends_on']} DEPENDS_ON entre abiertos, "
                  f"{bl['candidates_unreviewed']} candidatas sin revisar ({bl['candidates_stated']} citadas en texto), "
                  f"{bl['clusters']} grupos (mayor {bl['largest_cluster']})"]
    bv = report.get("backlog_violations")
    if bv:
        if bv.get("error"):
            L += [f"Violaciones del backlog: no disponible ({bv['error']})"]
        elif not bv.get("applied"):
            L += ["Violaciones del backlog: fase D sin aplicar (migrate_backlog_v2.py --phase groups)"]
        else:
            top = ", ".join(f"{r['code']} x{r['n']}" for r in bv["top"]) or "ninguna"
            L += [f"Violaciones del backlog: {bv['total']} (principales: {top})"]
    sr = report.get("stale_reads")
    if sr:
        if sr.get("error"):
            L += [f"Lecturas de estado del backlog: no disponible ({sr['error']})"]
        elif not sr.get("applied"):
            L += ["Lecturas de estado del backlog: sin hora de lectura (migrate_cycle_flag_read_ts.py sin aplicar)"]
        else:
            L += [f"Lecturas de estado del backlog: {len(sr['stale'])} de {sr['checked']} leidas antes del ultimo cambio del ticket "
                  f"(V-STALE-READ); {sr['no_read_ts']} sin hora de lectura, {sr['gone']} tickets inexistentes"]
    cq = report.get("collision_queue")
    if cq:
        if cq.get("error"):
            L += [f"Cola de colisiones: no disponible ({cq['error']})"]
        elif not cq.get("applied"):
            L += ["Cola de colisiones: tramo 3 sin aplicar (migrate_backlog_v2.py --phase collision)"]
        else:
            n = cq["pairs"]
            L += [f"Cola de colisiones: {len(n)} pareja(s) sin decidir ({sum(1 for p in n if p['level'] == 'ATENCION')} de 48 h o mas, "
                  f"{sum(1 for p in n if p['level'] == 'ALERTA')} de 96 h o mas)"]
    L += ["-" * 60]
    L += [f"[ATENCION] {i}" for i in items] if items else ["Sin puntos de atencion."]
    alerta = collision_alerta_line(cq or {})
    return "\n".join(([alerta] if alerta else []) + L)                 # an [ALERTA] is the FIRST line of the report


# ── CLI ───────────────────────────────────────────────────────────────────────────────────────────

def main(argv: list | None = None) -> int:
    if not logging.getLogger().handlers:             # make the INFO diagnostics and the overrun WARNING visible in the launcher's log
        logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--stamp", default=None,
                    help="id of this report (names the JSON file) and, from the launcher, the start of the cycle (local %%Y%%m%%d_%%H%%M%%S): the P2 outcome "
                         "is read from the runs since that instant; default: now (a manual run then reads P2 since midnight of --since)")
    ap.add_argument("--since", default=None,
                    help="YYYY-MM-DD, start of the cycle (DQ issues and low-confidence rows are counted from "
                         "it); default: today")
    ap.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR))
    ap.add_argument("--no-hedging-drift", dest="hedging_drift", action="store_false",
                    help="skip the Hedging_Policy drift check (it streams ~40 MB of cached KIID text; on by default)")
    args = ap.parse_args(argv)

    today = date.today()
    try:
        since = date.fromisoformat(args.since) if args.since else today
    except ValueError:
        print(f"[ERROR] --since expects YYYY-MM-DD, got {args.since!r}")
        return 4
    cycle_start, window_from_stamp = cycle_start_from_stamp(args.stamp, since)     # FND-0327: only an explicit stamp is a cycle start
    args.stamp = args.stamp or datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = Path(args.out_dir)
    json_name = f"P1_P2_cycle_report_{args.stamp}.json"

    try:
        sys.path.insert(0, str(ROOT))
        from shared.db import get_connection
        conn = get_connection()
        try:
            report = collect(conn, since, today)
            report["p2_outcome"] = collect_p2_outcome(conn, cycle_start, window_from_stamp)
            report["nature_evidence"] = collect_nature_evidence(conn, since)
            report["hedging_drift"] = collect_hedging_drift(conn) if args.hedging_drift else {"skipped": True}
            report["hedging_unsupported"] = collect_hedging_unsupported(conn) if args.hedging_drift else {"skipped": True}
            report["backlog_links"] = collect_backlog_links()
            report["backlog_violations"] = collect_backlog_violations()
            report["stale_reads"] = collect_stale_reads(conn)
            report["collision_queue"] = collect_collision_queue()
            report["closable_on_evidence"] = collect_closable_on_evidence()
            report["governance"] = collect_governance(conn, today)
            report["macro_freshness"] = collect_macro_freshness(conn, today)
            report["sovereign_stress"] = collect_sovereign_stress(conn)
            report["period_key_contract"] = collect_period_key_contract(conn)
            report["nav_lag"] = collect_nav_lag(conn)
            report["cycle_flags"] = collect_cycle_flags(conn, os.environ.get("FONDOS_CYCLE_ID"))
            report["deploy_watcher"] = collect_deploy_watcher()
        finally:
            conn.close()
    except Exception as exc:
        print(f"[ERROR] cycle report skipped: {type(exc).__name__}: {exc}")
        return RC_DB_UNREADABLE

    report["stamp"] = args.stamp
    previous = load_report(find_previous(out_dir, json_name))
    print(render_text(report, previous, attention_items(report, previous)))
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / json_name).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"\nInforme: {out_dir / json_name}")
    except OSError as exc:
        print(f"[WARN] no se pudo guardar el JSON del informe ({exc}); la comparacion del proximo ciclo no tendra base")
    return RC_OK


if __name__ == "__main__":
    sys.exit(main())
