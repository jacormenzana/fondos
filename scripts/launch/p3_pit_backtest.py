# scripts/launch/p3_pit_backtest.py
# -*- coding: utf-8 -*-
"""
Point-in-time backtest of the P3 portfolio (FND-0159): scores the universe at every month-end with the
information available then, builds the portfolio with the live engine, evaluates 1/3/12-month forward returns
(costs, cash leg, IPC+M3 target, Sharpe) and writes an auditable set of artifacts. READ-ONLY on the database.

    C:\\Users\\jacor\\.conda\\envs\\des\\python.exe scripts\\launch\\p3_pit_backtest.py --dry-run
    C:\\Users\\jacor\\.conda\\envs\\des\\python.exe scripts\\launch\\p3_pit_backtest.py --sample-per-nature 4          (40-ISIN style sample)
    C:\\Users\\jacor\\.conda\\envs\\des\\python.exe scripts\\launch\\p3_pit_backtest.py                                (FULL universe, owner-run)

Artifacts (one directory per run, default C:\\data\\fondos\\reports\\pit_backtest\\<STAMP>):
    manifest.json            arguments, git commit (short and full sha), versions, lags, universe size, durations; the macro legs in effect
                             (FND-0479), code_hash (sha256 of proyecto3/src/**/*.py + shared/config.py, information only) and clean_tree
                             (uncommitted changes, tracked or untracked, under proyecto1/ proyecto2/ proyecto3/ shared/ scripts/ db/)
    timings.json             seconds per stage (risk/peers/momentum/short/scoring), cache hits, cache size
    summary.txt              Backtester.summary(): per-regime and global results, simulated series, target
    pit_backtest_table.csv/.parquet   one row per month-end (returns net of costs, benchmark, target, turnover)
    cost_sensitivity.csv     0/25/50 bps per side x 1/3/12 months (mean return, cost, excess, hit ratios)
    hysteresis_experiment.csv  one row per hysteresis band (0 = no incumbents): turnover, cost drag, chained-series
                             return/vol/Sharpe/drawdown, 12m excess (FND-0205); skipped with --hysteresis-grid ""
    manager_rule_experiment.csv  with --manager-rule-grid: one row per manager rule (FND-0490), at the flat cost and at the stated fees;
                             manager_rule_series.parquet and manager_rule_weights.parquet hold its monthly series and target weights
    series_stats.json        annual return / vol / Sharpe / max drawdown of the chained monthly series
    universe_by_date.csv     funds entering / stale / too young / scored / eligible at every date
    short_gate_coverage.csv  where the short-horizon gates were evaluable (fail-open view)
    scores_long.parquet      every PIT score (as_of, regime, isin, subportfolio, score_final, eligible, ...)
    scores_detail.parquet    with --keep-detail: every Layer-3 multiplier component and base metric per fund and date (FND-0193 ablation)
    inputs/*.parquet         snapshot of the DB-side inputs the run saw (NAV panel, attributes, deposit rate, FX flags, regime history,
                             IPC+M3 target): an analysis of the saved run reads these, not the database, so it reproduces the run exactly
Log: proyecto3\\log\\log_P3_pitBacktest_<STAMP>.log. Exit codes: 0 ok, 2 nothing to evaluate.
"""

import argparse
import hashlib
import json
import logging
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import pandas as pd

_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_ROOT))

from proyecto3.src.backtesting import Backtester
from proyecto3.src.backtest_report import PIT_REPORT_TX_COST_BPS   # the report charges the same (FND-0469)
from proyecto3.src.pit_backtest import COST_GRID_BPS, table_stats
from proyecto3.src.manager_rule import parse as parse_manager_rule
from proyecto3.src.pit_cache import CODE_VERSION
from proyecto3.src.portfolio_engine import DEFAULT_CONSTRAINTS
from proyecto3.src.pit_inputs import save_inputs_snapshot
from shared.config import (FUND_DATA_ELIGIBILITY_ENABLED, P3_FUND_NAV_MAX_AGE_DAYS, P3_FUND_NAV_MAX_GAP_RUN_MONTHS,
                           P3_FUND_NAV_MIN_COVERAGE, P3_WRONG_DOC_EXCLUSION_ENABLED, REGIME_PUBLICATION_LAG_MONTHS)
from shared.db import get_connection
from shared.eur_nav import assert_release_coupling   # FND-0243 D4

DEFAULT_OUT_ROOT = _ROOT / "out" / "reports" / "pit_backtest"      # inside the project (git-ignored out/), no longer c:\data
# FND-0490 log 3790: the four variants the owner asked to compare, after today's rule
MANAGER_RULE_GRID = "legacy,none,count:5,count:4,house_nature:1,house_nature:2,weight:0.12,weight:0.15,count:3,count:2"
# The P3 model switches a run may override with --switch (FND-0438). Each one is read from shared.config when the inputs load or the scorer runs, and each one
# enters the score cache key by itself (a column of the attribute frame, or pit_run.fee_aware_key_parts), so an overridden run never reuses other scores.
RUN_SWITCHES = ("P3_CLASS_ACCESS_ENABLED", "P3_FEE_AWARE_CLASS_ENABLED", "P3_EXIT_TERMS_ENABLED")
DEFAULT_CACHE_DIR = _ROOT / "proyecto3" / "cache" / "pit"
LOG_DIR = _ROOT / "proyecto3" / "log"
EXIT_NOTHING_TO_EVALUATE = 2
logger = logging.getLogger("p3_pit_backtest")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Point-in-time backtest of the P3 portfolio (read-only on the DB).")
    p.add_argument("--start", default="2005-01-31", help="first month-end to evaluate (default 2005-01-31)")
    p.add_argument("--end", default=None, help="last month-end (default: last month with a regime label)")
    scope = p.add_mutually_exclusive_group()
    scope.add_argument("--isin-file", help="text file, one ISIN per line ('#' comments allowed)")
    scope.add_argument("--isins", help="comma-separated ISIN list")
    scope.add_argument("--sample-per-nature", type=int, metavar="N",
                       help="N funds per Fund_Nature by md5(isin), In_Current_Universe=1 (4 -> the ~32-40 fund sample)")
    p.add_argument("--bps-main", type=float, default=PIT_REPORT_TX_COST_BPS, help="cost per side (bp) for the main table (default 25)")
    p.add_argument("--grid-bps", default=",".join(str(int(b)) for b in COST_GRID_BPS),
                   help="cost sensitivity grid in bp per side (default 0,25,50)")
    p.add_argument("--entry-sides", type=int, choices=(1, 2), default=1,
                   help="1 = cost once per window at entry (approved convention); 2 = round trip")
    p.add_argument("--hysteresis-band", type=float, default=0.0,
                   help="score bonus for last month's holdings in the MAIN table (0 = every month a fresh selection; 0.05 = +5%%)")
    p.add_argument("--hysteresis-grid", default="0,0.05,0.10,0.20,0.40",
                   help='bands compared in hysteresis_experiment.csv (default "0,0.05,0.10,0.20,0.40"; "" = skip)')
    p.add_argument("--manager-rule", default=None, metavar="RULE",
                   help="manager rule of the run (proyecto3/src/manager_rule.py): legacy | none | count:N | house_nature:N | weight:X; default = "
                        "shared.config.P3_MANAGER_RULE. It acts after the scores, so it is in no score cache key; the manifest records it")
    p.add_argument("--manager-rule-grid", default="", metavar="RULE,RULE",
                   help=f'rules compared in manager_rule_experiment.csv (FND-0490; default none; the owner-ordered set: "{MANAGER_RULE_GRID}")')
    p.add_argument("--max-stale-days", type=int, default=P3_FUND_NAV_MAX_AGE_DAYS,
                   help=f"max age of a NAV observation (default {P3_FUND_NAV_MAX_AGE_DAYS} = the live build-time stale-NAV bound, "
                        f"P3_FUND_NAV_MAX_AGE_DAYS; FND-0254: it was a PIT-only 45)")
    p.add_argument("--macro-variant", choices=("none", "control", "iterative_hy"), default="none",
                   help="FND-0224 scorer group B in the backtest: none = PIT v1 (macro multipliers neutral); control = PIT macro "
                        "betas with the production regression; iterative_hy = iterative VIF candidate. Not none: also writes "
                        "macro_coverage.csv and crisis_variants.csv (sign/scale variants of the crisis multiplier)")
    p.add_argument("--macro-legs", choices=("on", "off"), default=None,
                   help="FND-0479 (doc/decisiones/PREREG_FND-0479.md): the within-nature macro legs for THIS run (default: the switch "
                        "MACRO_LEGS_CALIBRATED_ENABLED, OFF). A CLI choice, not config, so the OFF and ON runs share one code state. "
                        "on needs --macro-variant (the betas). Part of the score cache key when on; recorded in manifest.json")
    p.add_argument("--macro-families", default=None, metavar="crisis|inflation|crisis,inflation",
                   help="families of the macro legs when they are on (default: MACRO_LEGS_ACTIVE_FAMILIES)")
    p.add_argument("--macro-workers", type=int, default=1,
                   help="processes for the macro regressions (about 1 h single-process for the full universe; results identical)")
    p.add_argument("--flag", action="append", default=[], metavar="NAME=0|1",
                   help="override one P2 bundle flag for THIS run only (e.g. CAPTURE_MONTH_END_ENABLED=0): lets you attribute an effect "
                        "to one fix without editing shared/config.py. Repeatable; allowed names: shared.config.P2_BUNDLE_FLAGS. The "
                        "effective flag state is recorded in manifest.json")
    p.add_argument("--switch", action="append", default=[], metavar="NAME=0|1",
                   help="override one P3 model switch for THIS run only, without editing shared/config.py (the January 2027 comparison, FND-0438). "
                        f"Repeatable; allowed names: {', '.join(RUN_SWITCHES)}. The effective state is recorded in manifest.json")
    p.add_argument("--attribute-overlay", metavar="JSON",
                   help="SENSITIVITY study only: replace today's fund_master attributes IN MEMORY with {isin: {column: value}} from this file "
                        "(e.g. out/audit/fnd0402_credit/s5/pit_overlay.json, the Credit_Quality of an OFF switch). Never a baseline; the file, "
                        "its sha256 and the counts are recorded in manifest.json")
    p.add_argument("--current-universe-only", action="store_true",
                   help="exclude In_Current_Universe=0 funds (default: retired funds ARE in the PIT universe)")
    p.add_argument("--cache-dir", default=str(DEFAULT_CACHE_DIR), help="parquet cache directory")
    p.add_argument("--no-cache", action="store_true", help="neither read nor write the parquet cache")
    p.add_argument("--out-dir", default=None, help="artifact directory (default <reports>/pit_backtest/<STAMP>)")
    p.add_argument("--no-scores", action="store_true", help="do not write scores_long.parquet")
    p.add_argument("--snap-nav-month-end", action="store_true",
                   help="FND-0193 alignment gate (run R4): move every monthly NAV date to the calendar month-end before scoring, so funds that "
                        "report on the last business day and funds that report on the month-end share one row per month")
    p.add_argument("--keep-detail", action="store_true",
                   help="also write scores_detail.parquet (every Layer-3 multiplier component per fund and date; FND-0193 ablation). "
                        "Bypasses the scores cache (the scoring stage runs cold, about 6 min more)")
    p.add_argument("--dry-run", action="store_true", help="print the plan and exit; computes and writes nothing")
    return p


def read_isin_file(path: str) -> list:
    out = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            out.append(line)
    return out


def resolve_isins(conn, args) -> "list | None":
    """None = whole universe."""
    if args.isin_file:
        return read_isin_file(args.isin_file)
    if args.isins:
        return [s.strip() for s in args.isins.split(",") if s.strip()]
    if args.sample_per_nature:
        rows = conn.execute("""
            SELECT isin FROM (
                SELECT fm.isin, ROW_NUMBER() OVER (PARTITION BY fm.fund_nature ORDER BY md5(fm.isin)) AS rn
                FROM fund_master fm
                JOIN (SELECT DISTINCT isin FROM fund_nav_monthly) n ON n.isin = fm.isin
                WHERE fm.in_current_universe = 1
            ) t WHERE rn <= %s ORDER BY isin
        """, (args.sample_per_nature,)).fetchall()
        return [r[0] for r in rows]
    return None


# FND-0479 (PREREG section 6, parity): the code paths whose uncommitted changes make a run's code state unknown; .claude/, root *.md and doc/
# are outside them on purpose (another session's settings, notes and documents do not change what a run computes).
CLEAN_TREE_PATHS = ("proyecto1/", "proyecto2/", "proyecto3/", "shared/", "scripts/", "db/")
CODE_HASH_GLOBS = (("proyecto3/src", "**/*.py"), ("shared", "config.py"))


def _git(*args) -> str:
    return subprocess.run(["git", *args], cwd=_ROOT, capture_output=True, text=True, timeout=30, check=True).stdout


def git_sha_full() -> "str | None":
    try:
        return _git("rev-parse", "HEAD").strip() or None
    except Exception:
        return None


def clean_tree_record() -> dict:
    """{'clean': bool | None, 'paths': [...], 'dirty': [porcelain lines]} for CLEAN_TREE_PATHS, tracked AND untracked (ignored files are not
    changes: caches, logs). clean None = git could not be read (the gate treats it as not clean)."""
    try:
        lines = [ln for ln in _git("status", "--porcelain", "--untracked-files=all", "--", *CLEAN_TREE_PATHS).splitlines() if ln.strip()]
    except Exception as exc:
        return {"clean": None, "paths": list(CLEAN_TREE_PATHS), "dirty": [], "error": str(exc)}
    return {"clean": not lines, "paths": list(CLEAN_TREE_PATHS), "dirty": lines}


def code_hash(root: Path = _ROOT) -> str:
    """sha256 over the bytes of proyecto3/src/**/*.py and shared/config.py (sorted relative paths): information only, the git sha is the identity."""
    h = hashlib.sha256()
    for base, pattern in CODE_HASH_GLOBS:
        for f in sorted((root / base).glob(pattern)):
            if "__pycache__" in f.parts:
                continue
            h.update(f.relative_to(root).as_posix().encode("utf-8") + b"\0" + f.read_bytes() + b"\0")
    return h.hexdigest()


def resolve_macro_legs(args) -> dict:
    """The macro legs this run applies (FND-0479): {'cli', 'enabled', 'families', 'signature'}. on without --macro-variant, or an unknown
    family, stops the run (a typo or a missing input must never run another experiment)."""
    import shared.config as cfg
    from proyecto3.src.macro_legs import resolve_families, signature
    enabled = cfg.MACRO_LEGS_CALIBRATED_ENABLED if args.macro_legs is None else args.macro_legs == "on"
    fams = None if args.macro_families is None else tuple(f.strip() for f in args.macro_families.split(",") if f.strip())
    try:
        fams = resolve_families(fams)
    except ValueError as exc:
        raise SystemExit(f"--macro-families: {exc}")
    if enabled and args.macro_variant == "none":
        raise SystemExit("--macro-legs on needs the betas: add --macro-variant iterative_hy (PREREG_FND-0479 section 3)")
    return {"cli": args.macro_legs, "enabled": bool(enabled), "families": list(fams) if enabled else None,
            "signature": signature(fams) if enabled else None}


def _git_commit() -> str:
    try:
        r = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=_ROOT, capture_output=True, text=True, timeout=10)
        dirty = subprocess.run(["git", "status", "--porcelain"], cwd=_ROOT, capture_output=True, text=True, timeout=10).stdout.strip()
        return r.stdout.strip() + (" (+uncommitted changes)" if dirty else "")
    except Exception:
        return "unknown"


# FND-0251 / FND-0254: what a PIT run does NOT model, said in the artifacts themselves so a PIT-vs-live divergence is never misread.
# Stale NAV (the universe rule, max_stale_days = the live bound) and NAV continuity (shared.nav_continuity, evaluated from the rows observable
# at each date) ARE modelled since FND-0254; accepted audit residuals are not, on purpose: they are today's governance decisions.
NOT_MODELLED_NOTICE = ("accepted audit residuals of the live build-time data eligibility (FUND_DATA_ELIGIBILITY_ENABLED) are NOT modelled in "
                       "this point-in-time run: they are today's governance decisions, applying them in the past would be look-ahead "
                       "(FND-0254); stale NAV and NAV continuity ARE modelled when the switch is ON")
# FND-0323 D1: KIID_Status has no history, so with P3_WRONG_DOC_EXCLUSION_ENABLED ON today's WRONG_DOC status is applied at EVERY date.
WRONG_DOC_NOTICE = ("P3_WRONG_DOC_EXCLUSION_ENABLED is ON: funds whose KIID_Status is WRONG_DOC today are ineligible at every date of this run "
                    "(the status has no history; same documented look-ahead as every static attribute of the PIT universe, FND-0323)")


# FND-0438: the buying terms, the fees and the KID exit terms have no history either.
TODAY_TERMS_NOTICE = ("ON in this run: {}. They apply TODAY's distributor terms, fees and KID exit terms at every date (no history: a documented "
                      "look-ahead). A retired fund has no distributor or exit terms and is never excluded by them, so the pool tilts towards retired funds")


def _scorer_cfg() -> "str | None":
    try:
        from proyecto3.src.scorer_config import SCORER_CONFIG_HASH
        return SCORER_CONFIG_HASH
    except Exception:
        return None


def write_artifacts(out_dir: Path, table: pd.DataFrame, grid: pd.DataFrame, bt, summary: str, manifest: dict,
                    save_scores: bool = True, hysteresis: "pd.DataFrame | None" = None,
                    crisis_variants: "pd.DataFrame | None" = None, manager_rules: "pd.DataFrame | None" = None,
                    manager_detail: "dict | None" = None) -> dict:
    """Write every artifact; returns {name: path}. Missing optional pieces (short coverage) are skipped."""
    out_dir.mkdir(parents=True, exist_ok=True)
    run = bt.last_pit_run
    written = {}

    def _put(name, writer):
        path = out_dir / name
        writer(path)
        written[name] = str(path)

    _put("summary.txt", lambda p: p.write_text(f"NOTE: {NOT_MODELLED_NOTICE}\n\n{summary}", encoding="utf-8"))
    _put("pit_backtest_table.csv", lambda p: table.to_csv(p, float_format="%.8g"))
    _put("pit_backtest_table.parquet", lambda p: table.to_parquet(p))
    _put("cost_sensitivity.csv", lambda p: grid.to_csv(p, index=False, float_format="%.8g"))
    if hysteresis is not None:
        _put("hysteresis_experiment.csv", lambda p: hysteresis.to_csv(p, index=False, float_format="%.8g"))
    if manager_rules is not None:
        _put("manager_rule_experiment.csv", lambda p: manager_rules.to_csv(p, index=False, float_format="%.8g"))
    for name, frame in (manager_detail or {}).items():
        _put(f"manager_rule_{name}.parquet", lambda p, frame=frame: frame.to_parquet(p))
    if crisis_variants is not None:
        _put("crisis_variants.csv", lambda p: crisis_variants.to_csv(p, index=False, float_format="%.6g"))
    if run.macro is not None:
        _put("macro_coverage.csv", lambda p: pd.DataFrame(
            {m: f.notna().mean(axis=1) for m, f in run.macro.items()}).to_csv(p, float_format="%.4f"))
    _put("series_stats.json", lambda p: p.write_text(json.dumps(table_stats(table), indent=2, default=str), encoding="utf-8"))
    _put("universe_by_date.csv", lambda p: run.universe.to_csv(p))
    if run.short_coverage is not None:
        _put("short_gate_coverage.csv", lambda p: run.short_coverage.to_csv(p))
    if save_scores and len(run.scores):
        if run.detail is not None and len(run.detail):     # --keep-detail: every Layer-3 component, already flattened and cached by block (FND-0193)
            _put("scores_detail.parquet", lambda p: run.detail.to_parquet(p))
        _put("scores_long.parquet", lambda p: run.scores.to_parquet(p))
    ctx = getattr(bt, "last_pit_context", None)
    if ctx is not None:                                   # FND-0193: the run's DB-side inputs, frozen next to its scores
        _put("inputs", lambda p: save_inputs_snapshot(out_dir, ctx["inputs"], ctx["hist"], ctx.get("target")))
    _put("timings.json", lambda p: p.write_text(json.dumps(
        {"seconds": run.timings, "cache_hits": run.cache_hits}, indent=2, default=str), encoding="utf-8"))
    manifest = {**manifest, "artifacts": sorted(written) + ["manifest.json"]}
    _put("manifest.json", lambda p: p.write_text(json.dumps(manifest, indent=2, default=str), encoding="utf-8"))
    return written


def _setup_logging(stamp: str) -> Path:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    path = LOG_DIR / f"log_P3_pitBacktest_{stamp}.log"
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    for h in list(root.handlers):
        root.removeHandler(h)
    for h in (logging.FileHandler(path, encoding="utf-8"), logging.StreamHandler()):
        h.setFormatter(fmt)
        root.addHandler(h)
    return path


def _apply_overrides(specs, allowed, option: str, what: str, cfg) -> dict:
    """Apply "NAME=0|1" overrides to the `allowed` booleans of shared.config for this process; returns the EFFECTIVE state of all of them. Unknown names or
    values are rejected (a typo must not silently run the wrong experiment)."""
    if cfg is None:
        import shared.config as cfg
    for spec in specs or []:
        name, sep, raw = spec.partition("=")
        name = name.strip()
        if name not in allowed:
            raise SystemExit(f"{option} {spec!r}: {name!r} is not {what}; choose one of {list(allowed)}")
        if raw.strip().lower() not in ("0", "1", "true", "false"):
            raise SystemExit(f"{option} {spec!r}: the value must be 0/1 (or true/false)")
        setattr(cfg, name, raw.strip().lower() in ("1", "true"))
    return {n: bool(getattr(cfg, n)) for n in allowed}


def apply_flag_overrides(specs, cfg=None) -> dict:
    """--flag: the P2 bundle flags of shared.config."""
    import shared.config as _cfg
    return _apply_overrides(specs, (cfg or _cfg).P2_BUNDLE_FLAGS, "--flag", "a P2 bundle flag", cfg)


def apply_switch_overrides(specs, cfg=None) -> dict:
    """--switch: the P3 model switches of RUN_SWITCHES."""
    return _apply_overrides(specs, RUN_SWITCHES, "--switch", "a P3 switch this run may override", cfg)


def main(argv=None, conn=None) -> int:
    args = build_parser().parse_args(argv)
    flag_state = apply_flag_overrides(args.flag)
    switch_state = apply_switch_overrides(args.switch)
    legs = resolve_macro_legs(args)                 # FND-0479: checked before any connection
    assert_release_coupling()   # FND-0243 D4: checked AFTER --flag overrides, before any connection
    rule_grid = tuple(x.strip() for x in args.manager_rule_grid.split(",") if x.strip())
    for text in (*rule_grid, *([args.manager_rule] if args.manager_rule else [])):
        parse_manager_rule(text)                    # FND-0490: a typo stops here, before any connection
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_path = _setup_logging(stamp)
    logger.info("P2 bundle flags in effect: %s", flag_state)
    logger.info("P3 model switches in effect: %s%s", switch_state, f" (overridden for this run: {args.switch})" if args.switch else "")
    out_dir = Path(args.out_dir) if args.out_dir else DEFAULT_OUT_ROOT / stamp
    grid_bps = tuple(float(x) for x in args.grid_bps.split(",") if x.strip())
    hyst_bands = tuple(float(x) for x in args.hysteresis_grid.split(",") if x.strip())
    conn = conn or get_connection()

    isins = resolve_isins(conn, args)
    n_universe = len(isins) if isins is not None else conn.execute(
        "SELECT COUNT(DISTINCT isin) FROM fund_nav_monthly").fetchone()[0]
    scope = "FULL UNIVERSE" if isins is None else f"{len(isins)} ISINs"
    logger.info("P3 PIT backtest | %s | %s .. %s | %.0f bp main, grid %s, entry_sides=%d | cache %s | out %s",
                scope, args.start, args.end or "last regime month", args.bps_main, grid_bps, args.entry_sides,
                "OFF" if args.no_cache else args.cache_dir, out_dir)
    if isins is None:
        logger.info("FULL universe: ~%d funds with monthly NAV. Expected ~20-25 min cold, <1 min with a warm cache "
                    "(estimate from a 32-fund sample; owner-run).", n_universe)
    if args.dry_run:
        logger.info("--dry-run: nothing computed, nothing written (log: %s)", log_path)
        return 0

    overlay, overlay_meta = None, None
    if args.attribute_overlay:
        import hashlib
        raw = Path(args.attribute_overlay).read_bytes()
        overlay = json.loads(raw.decode("utf-8"))
        overlay_meta = {"file": str(args.attribute_overlay), "sha256": hashlib.sha256(raw).hexdigest(), "isins": len(overlay),
                        "notice": "SENSITIVITY STUDY: attributes replaced in memory; not a baseline"}
        logger.info("attribute overlay %s: %d ISINs (sha256 %s) -- sensitivity study, not a baseline", args.attribute_overlay, len(overlay), overlay_meta["sha256"][:12])

    t0 = time.perf_counter()
    bt = Backtester.for_pit(conn)
    table = bt.run_pit(start_date=args.start, end_date=args.end, isins=isins, cache_dir=args.cache_dir,
                       use_cache=not args.no_cache, max_stale_days=args.max_stale_days,
                       current_universe_only=args.current_universe_only, tx_cost_bps=args.bps_main,
                       entry_sides=args.entry_sides, hysteresis_band=args.hysteresis_band,
                       macro_variant=None if args.macro_variant == "none" else args.macro_variant,
                       macro_workers=args.macro_workers, keep_detail=args.keep_detail,
                       snap_nav_month_end=args.snap_nav_month_end, attribute_overlay=overlay,
                       macro_legs=legs["enabled"], macro_families=tuple(legs["families"]) if legs["enabled"] else None,
                       manager_rule=args.manager_rule)
    if table is None or table.empty:
        logger.error("nothing to evaluate (no regime history or empty date range)")
        return EXIT_NOTHING_TO_EVALUATE
    grid = bt.pit_cost_sensitivity(bps=grid_bps, entry_sides=args.entry_sides)
    hysteresis = bt.pit_hysteresis_experiment(bands=hyst_bands) if hyst_bands else None
    manager_detail: dict = {}
    manager_rules = bt.pit_manager_rule_experiment(rule_grid, detail=manager_detail) if rule_grid else None
    crisis_variants = bt.pit_crisis_variants() if args.macro_variant != "none" else None
    summary = bt.summary(table)
    elapsed = time.perf_counter() - t0

    manifest = {
        "started": stamp, "elapsed_seconds": round(elapsed, 1), "git_commit": _git_commit(), "git_sha_full": git_sha_full(), "scope": scope,
        "macro_legs": legs, "code_hash": code_hash(), "clean_tree": clean_tree_record(), "scorer_cfg": _scorer_cfg(),   # FND-0479
        "cache_keys": dict(getattr(bt.last_pit_run, "cache_keys", None) or {}),     # FND-0479: which cached risk / macro panels this run used
        "n_isins_requested": None if isins is None else len(isins), "n_funds_with_nav": int(n_universe),
        "manager_rule": args.manager_rule or DEFAULT_CONSTRAINTS.manager_rule, "manager_rule_grid": list(rule_grid),      # FND-0490
        "p3_switches": {"effective": switch_state, "overridden": list(args.switch)},                                       # FND-0438
        "args": vars(args), "p2_bundle_flags": flag_state, "cache_code_version": CODE_VERSION,
        "regime_publication_lags_months": REGIME_PUBLICATION_LAG_MONTHS,
        "dates": [str(table.index.min().date()), str(table.index.max().date()), int(len(table))],
        "python": sys.version.split()[0], "pandas": pd.__version__, "log": str(log_path),
        "not_modelled": [NOT_MODELLED_NOTICE] + ([WRONG_DOC_NOTICE] if P3_WRONG_DOC_EXCLUSION_ENABLED else [])
                        + ([TODAY_TERMS_NOTICE.format(", ".join(n for n, on in switch_state.items() if on))] if any(switch_state.values()) else []),
        "wrong_doc_exclusion": {"enabled": bool(P3_WRONG_DOC_EXCLUSION_ENABLED)},
        "attribute_overlay": (None if overlay_meta is None else {**overlay_meta, **getattr(bt, "last_attribute_overlay", {})}),   # FND-0402 S5      # FND-0323 D1: the rule this run applied
        # FND-0254: the build-time eligibility settings this run applied (the live rule when the switch is ON), auditable from the artifact
        "data_eligibility": {"enabled": bool(FUND_DATA_ELIGIBILITY_ENABLED), "stale_nav_days": int(args.max_stale_days),
                             "live_stale_nav_days": int(P3_FUND_NAV_MAX_AGE_DAYS),
                             "nav_continuity": ({"min_coverage": P3_FUND_NAV_MIN_COVERAGE, "max_gap_run_months": P3_FUND_NAV_MAX_GAP_RUN_MONTHS}
                                                if FUND_DATA_ELIGIBILITY_ENABLED else None)},
    }
    written = write_artifacts(out_dir, table, grid, bt, summary, manifest, save_scores=not args.no_scores,
                              hysteresis=hysteresis, crisis_variants=crisis_variants, manager_rules=manager_rules, manager_detail=manager_detail)
    if manager_rules is not None:
        logger.info("manager rule sensitivity (FND-0490, net at %.0f bp per side; the owner chooses):\n%s", args.bps_main,
                    manager_rules.round(4).to_string(index=False))
    if crisis_variants is not None:
        logger.info("crisis multiplier variants (FND-0225):\n%s", crisis_variants.round(4).to_string(index=False))
    if hysteresis is not None:
        logger.info("hysteresis experiment (turnover / Sharpe by band):\n%s",
                    hysteresis[["hysteresis_band", "mean_turnover", "annual_cost_drag", "ann_return", "sharpe",
                                "max_drawdown", "mean_excess_12m"]].round(4).to_string(index=False))
    print(summary)
    logger.info("done in %.1f s | stages %s | artifacts in %s", elapsed,
                {k: round(v, 1) for k, v in bt.last_pit_run.timings.items()}, out_dir)
    for name in sorted(written):
        logger.info("  %s", written[name])
    return 0


if __name__ == "__main__":
    from shared.backlog_client import capture_exceptions
    _rc = 0
    with capture_exceptions(object_name="p3_pit_backtest.py", object_type="JOB"):
        _rc = main()
    sys.exit(_rc)
