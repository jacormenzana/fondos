# tests/test_relabel_nav_currency_fnd0501_pg.py
# -*- coding: utf-8 -*-
"""FND-0501: the one-shot relabel of stale nav_currency labels on the real DDL (scripts/mig/fondos/relabel_nav_currency.py).
Run: python scripts/gov/delivery/run_pg_tests.py -- -k relabel_nav_currency"""
import importlib.util
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

_spec = importlib.util.spec_from_file_location("relabel_nav_currency", _ROOT / "scripts" / "mig" / "fondos" / "relabel_nav_currency.py")
mig = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mig)

SWITCH = "IE0000000001"      # USD class, older rows carry the old EUR copy, continuous prices: relabel
GAP = "IE0000000002"         # EUR class with a stretch of NULL labels in the middle, continuous: relabel
STEP = "IE0000000003"        # USD class whose price jumps 12 % where the label changes: held
FLAT = "IE0000000004"        # USD class, every row labelled EUR: no change point to test, held
UNKNOWN = "IE0000000005"     # class currency NULL: never listed
STALE_NEW = "IE0000000006"   # class currency GBP but the newest row says USD: held
CLEAN = "IE0000000007"       # labels already right: never listed
DAYS = [date(2026, 9, 21) + timedelta(days=k) for k in range(10)]
MONTHS = [date(2026, 7, 31), date(2026, 8, 31), date(2026, 9, 30)]


def _labels(first, rest, n, cut):
    return [first] * cut + [rest] * (n - cut)


@pytest.fixture()
def store(pg_app_conn):
    c = pg_app_conn
    ccy = {SWITCH: "USD", GAP: "EUR", STEP: "USD", FLAT: "USD", UNKNOWN: None, STALE_NEW: "GBP", CLEAN: "EUR"}
    for isin, cur in ccy.items():
        c.execute("INSERT INTO fund_master (isin, fund_name, fund_nature, heuristic_block, heuristic_core, in_current_universe, fund_currency) "
                  "VALUES (%s, %s, 'Mixtos', 'mixtos', 1, 1, %s)", (isin, isin, cur))
    daily = {SWITCH: _labels("EUR", "USD", 10, 5), GAP: ["EUR"] * 4 + [None] * 3 + ["EUR"] * 3, STEP: _labels("EUR", "USD", 10, 5),
             FLAT: ["EUR"] * 10, UNKNOWN: ["EUR"] * 10, STALE_NEW: _labels("EUR", "USD", 10, 5), CLEAN: ["EUR"] * 10}
    for isin, labels in daily.items():
        for k, (d, lab) in enumerate(zip(DAYS, labels)):
            nav = 100.0 + 0.1 * k + (12.0 if isin == STEP and k >= 5 else 0.0)
            c.execute("INSERT INTO fund_nav_daily (isin, date, nav, nav_currency, ingested_at) VALUES (%s, %s, %s, %s, '2026-09-01')", (isin, d, nav, lab))
        month_labels = {GAP: ["EUR", None, "EUR"], CLEAN: ["EUR"] * 3}.get(isin, [labels[0], labels[0], labels[-1]])
        for d, lab in zip(MONTHS, month_labels):
            c.execute("INSERT INTO fund_nav_monthly (isin, date, nav, nav_currency, ingested_at) VALUES (%s, %s, 100.0, %s, '2026-09-01')", (isin, d, lab))
    return c


def _rows(c, table):
    return [tuple(r.values()) if isinstance(r, dict) else tuple(r)
            for r in c.execute(f"SELECT isin, date, nav, nav_currency, ingested_at FROM {table} ORDER BY 1, 2").fetchall()]


def test_the_plan_relabels_only_funds_whose_daily_series_proves_one_currency(store):
    p = mig.plan(store)
    assert sorted(p["relabel"]) == [SWITCH, GAP]
    assert p["relabel"][SWITCH] == {"to": "USD", "universe": 1, "monthly": 2, "daily": 5, "max_step": pytest.approx(0.1 / 100.4)}
    assert p["relabel"][GAP]["monthly"] == 1 and p["relabel"][GAP]["daily"] == 3
    assert sorted(p["held"]) == [STEP, FLAT, STALE_NEW]
    assert "step at a label change" in p["held"][STEP]["reason"]
    assert p["held"][FLAT]["reason"] == "no label change in the daily series to test"
    assert p["held"][STALE_NEW]["reason"] == "newest daily row labelled USD, class currency GBP"
    assert UNKNOWN not in p["relabel"] and UNKNOWN not in p["held"] and CLEAN not in p["held"]


def test_apply_changes_only_the_label_of_the_candidates_and_a_second_run_changes_nothing(store):
    before = {t: _rows(store, t) for t in mig.TABLES}
    done = mig.apply(store, mig.plan(store))
    assert done == {"bronze.fund_nav_monthly": 3, "bronze.fund_nav_daily": 8}
    for t in mig.TABLES:
        after = _rows(store, t)
        assert len(after) == len(before[t])
        for b, a in zip(before[t], after):
            assert a[:3] == b[:3] and a[4] == b[4]                         # isin, date, nav and ingested_at untouched
            if a[0] in (SWITCH, GAP):
                assert a[3] == ("USD" if a[0] == SWITCH else "EUR")
            else:
                assert a[3] == b[3]                                         # held, unknown and clean funds keep their labels
    p = mig.plan(store)
    assert p["relabel"] == {} and sorted(p["held"]) == [STEP, FLAT, STALE_NEW]
    assert mig.apply(store, p) == {"bronze.fund_nav_monthly": 0, "bronze.fund_nav_daily": 0}


def test_apply_refuses_when_the_rows_moved_since_the_plan(store):
    p = mig.plan(store)
    store.execute("UPDATE fund_nav_daily SET nav_currency = 'USD' WHERE isin = %s AND date = %s", (SWITCH, DAYS[0]))
    with pytest.raises(RuntimeError, match="concurrent writer"):
        mig.apply(store, p)


def test_the_report_names_every_fund_and_its_reason(store):
    text = mig._report(mig.plan(store))
    assert "RELABEL: 2 fund(s), 3 monthly + 8 daily row(s), 2 in the universe" in text
    assert f"{FLAT} -> USD" in text and "HELD: no label change" in text
