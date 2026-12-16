# tests/test_nav_discovery_currency_relabel_fnd0501_pg.py
# -*- coding: utf-8 -*-
"""FND-0501: nav_discovery ends every NAV run by relabelling the stale nav_currency labels (shared/nav_currency_label.sync_labels, switch
NAV_CURRENCY_RELABEL_ENABLED), on a database of its own, so the commit and the CLI's own connection are real: after the hook,
scripts/mig/fondos/relabel_nav_currency.py --check exits 0. Run: python scripts/gov/delivery/run_pg_tests.py -- -k currency_relabel"""
import importlib.util
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from shared import config  # noqa: E402
from shared import nav_currency_label as ncl  # noqa: E402
from proyecto2.src.discovery import nav_discovery as nd  # noqa: E402

_spec = importlib.util.spec_from_file_location("relabel_nav_currency_cli", _ROOT / "scripts" / "mig" / "fondos" / "relabel_nav_currency.py")
cli = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cli)

MOVED = "IE0000000011"   # P1 moved the class currency EUR -> USD; the run then wrote USD rows on top of the old EUR copies
STEP = "IE0000000012"    # same story, but the price jumps 12 % where the label changes: held, never touched
DAYS = [date(2026, 9, 21) + timedelta(days=k) for k in range(10)]


def _seed(c, isin, step=0.0):
    c.execute("INSERT INTO fund_master (isin, fund_name, fund_nature, heuristic_block, heuristic_core, in_current_universe, fund_currency) "
              "VALUES (%s, %s, 'Mixtos', 'mixtos', 1, 1, 'USD')", (isin, isin))
    for k, d in enumerate(DAYS):
        c.execute("INSERT INTO fund_nav_daily (isin, date, nav, nav_currency) VALUES (%s, %s, %s, %s)",
                  (isin, d, 50.0 + 0.05 * k + (step if k >= 5 else 0.0), "EUR" if k < 5 else "USD"))
    c.execute("INSERT INTO fund_nav_monthly (isin, date, nav, nav_currency) VALUES (%s, '2026-08-31', 50.0, 'EUR'), (%s, '2026-09-30', 50.4, 'USD')",
              (isin, isin))


def _labels(c, isin):
    return [r[0] for r in c.execute("SELECT nav_currency FROM fund_nav_daily WHERE isin = %s ORDER BY date", (isin,)).fetchall()] + \
           [r[0] for r in c.execute("SELECT nav_currency FROM fund_nav_monthly WHERE isin = %s ORDER BY date", (isin,)).fetchall()]


def _navs(c):
    return c.execute("SELECT isin, date, nav, ingested_at FROM fund_nav_daily ORDER BY 1, 2").fetchall() + \
           c.execute("SELECT isin, date, nav, ingested_at FROM fund_nav_monthly ORDER BY 1, 2").fetchall()


@pytest.fixture()
def db(pg_fresh_db, monkeypatch):
    monkeypatch.setattr(config, "NAV_CURRENCY_RELABEL_ENABLED", True)
    _seed(pg_fresh_db, MOVED)
    return pg_fresh_db


def test_the_run_end_hook_relabels_and_the_cli_check_then_exits_0(db, capsys):
    assert cli.main(["--check"]) == 3
    navs = _navs(db)
    res = nd._sync_currency_labels(db, dry_run=False)
    assert res["error"] is None and res["planned"] == {MOVED: "USD"} and res["held"] == {}
    assert res["relabelled"] == {"bronze.fund_nav_monthly": 1, "bronze.fund_nav_daily": 5}
    assert set(_labels(db, MOVED)) == {"USD"} and _navs(db) == navs           # only the label moved: values and ingested_at untouched
    assert "[NORM-NAVCCY] relabelled 1 fund(s), 6 row(s); held 0" in capsys.readouterr().out
    assert cli.main(["--check"]) == 0
    assert nd._sync_currency_labels(db, dry_run=False)["relabelled"] == {t: 0 for t in ncl.TABLES}   # a second run changes nothing


def test_a_fund_with_an_fx_sized_step_is_held_and_the_check_stays_red(db, capsys):
    _seed(db, STEP, step=6.0)
    res = nd._sync_currency_labels(db, dry_run=False)
    assert list(res["planned"]) == [MOVED] and list(res["held"]) == [STEP]
    assert _labels(db, STEP) == ["EUR"] * 5 + ["USD"] * 5 + ["EUR", "USD"]
    assert f"[NORM-NAVCCY] WARNING {STEP} held: a 12.1% step" in capsys.readouterr().out
    assert cli.main(["--check"]) == 3


def test_dry_run_and_the_switch_off_change_nothing(db, monkeypatch):
    before = _labels(db, MOVED)
    res = nd._sync_currency_labels(db, dry_run=True)
    assert res["planned"] == {MOVED: "USD"} and res["relabelled"] == {t: 0 for t in ncl.TABLES} and _labels(db, MOVED) == before
    monkeypatch.setattr(config, "NAV_CURRENCY_RELABEL_ENABLED", False)
    assert nd._sync_currency_labels(db, dry_run=False) == {} and _labels(db, MOVED) == before


def test_a_failure_is_reported_and_never_fails_the_nav_run(db, monkeypatch, capsys):
    def boom(conn):
        raise RuntimeError("relabel exploded")
    monkeypatch.setattr(ncl, "plan", boom)
    res = nd._sync_currency_labels(db, dry_run=False)
    assert res["error"] == "RuntimeError: relabel exploded"
    assert "[NORM-NAVCCY] WARNING relabel failed, rolled back" in capsys.readouterr().out
    assert set(_labels(db, MOVED)) == {"EUR", "USD"}


def test_the_hook_runs_after_every_writing_mode_only():
    src = Path(nd.__file__).read_text(encoding="utf-8")
    assert 'if args.mode in ("load", "update", "recalculate-monthly"):\n        _sync_currency_labels(conn, dry_run=args.dry_run)' in src
