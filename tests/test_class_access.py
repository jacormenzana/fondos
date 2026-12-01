# -*- coding: utf-8 -*-
"""FND-0475 S2: the parse canary of shared/class_access.py and the DDL block the migration reads (pure: no database)."""
import importlib.util
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from shared import class_access as ca  # noqa: E402

_spec = importlib.util.spec_from_file_location("migrate_fund_distributor_terms", _ROOT / "scripts" / "mig" / "fondos" / "migrate_fund_distributor_terms.py")
mig = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mig)


def _ok(min_initial, ccy, src):
    return {"parse_status": "ok" if min_initial is not None else "min_unknown", "min_initial": min_initial, "min_ccy": ccy, "min_source": src}


def _all_canary_ok() -> dict:
    return {isin: _ok(*exp) for isin, exp in ca.CANARY.items()}


def _filler(n: int) -> dict:
    return {f"LU{i:010d}": _ok(0.0, "EUR", "own_row") for i in range(n)}


def test_canary_holds_the_twelve_checked_classes():
    assert len(ca.CANARY) == 12
    assert ca.CANARY["LU2098119287"] == (None, None, "conflict")
    assert ca.CANARY["LU1811365029"] == (5_000.0, "USD", "own_row")      # DB's printed value, a known data error kept on purpose


def test_all_match_is_ok():
    parsed = {**_all_canary_ok(), **_filler(988)}
    r = ca.canary_check(parsed, n_attempted=len(parsed))
    assert r["verdict"] == "ok" and r["mismatches"] == {} and r["not_checked"] == []
    assert r["coverage"] == 1.0 and r["coverage_gated"]             # the Tikehau conflict is a successful read: covered


def test_a_canary_only_run_is_ok_and_coverage_is_not_gated():
    r = ca.canary_check(_all_canary_ok(), n_attempted=12)
    assert r["verdict"] == "ok" and not r["coverage_gated"]
    small = {**_all_canary_ok(), "LU9999999999": {"parse_status": "min_unknown", "min_source": None}}
    assert ca.canary_check(small, n_attempted=14)["verdict"] == "ok"   # 13 of 14 covered, below the gate's minimum size


def test_covered_means_a_minimum_statement_was_found():
    assert ca.is_covered({"min_source": "conflict"}) and ca.is_covered({"min_source": "header"})
    assert not ca.is_covered({"min_source": None, "parse_status": "min_unknown"}) and not ca.is_covered(None)


def test_one_mismatch_warns_two_withhold():
    parsed = {**_all_canary_ok(), **_filler(988)}
    parsed["LU0690375182"] = _ok(20_000.0, "EUR", "own_row")
    r = ca.canary_check(parsed, len(parsed))
    assert r["verdict"] == "warn" and set(r["mismatches"]) == {"LU0690375182"}
    assert "min_initial" in r["mismatches"]["LU0690375182"]
    parsed["LU2098119287"] = _ok(100.0, "EUR", "own_row")          # a conflict read as a value is a mismatch too
    assert ca.canary_check(parsed, len(parsed))["verdict"] == "withhold"


def test_currency_and_source_are_compared():
    assert "min_ccy" in ca.canary_mismatch("IE00B8N0MW85", _ok(1_000.0, "EUR", "own_row"))
    assert "min_source" in ca.canary_mismatch("LU1663960265", _ok(0.0, "EUR", "header"))
    assert ca.canary_mismatch("LU2098119287", {"min_initial": None, "min_ccy": "EUR", "min_source": "conflict"}) is None   # ccy not compared
    assert ca.canary_mismatch("LU1663960265", _ok(0.0000001, "EUR", "own_row")) is None   # float tolerance
    assert ca.canary_mismatch("LU1663960265", None) == "not parsed"


def test_low_coverage_withholds_even_with_a_clean_canary():
    parsed = {**_all_canary_ok(), **_filler(88)}
    r = ca.canary_check(parsed, n_attempted=200)                   # 100 covered of 200 attempted
    assert r["verdict"] == "withhold" and r["coverage"] < ca.CANARY_MIN_COVERAGE
    assert ca.canary_check({}, 0)["verdict"] == "withhold"          # nothing parsed is never ok


def test_absent_canary_isin_is_not_checked_not_a_mismatch():
    parsed = {**_all_canary_ok(), **_filler(988)}
    del parsed["LU0474963815"]
    r = ca.canary_check(parsed, len(parsed))
    assert r["verdict"] == "ok" and r["not_checked"] == ["LU0474963815"]


def test_migration_reads_one_block_from_the_silver_ddl():
    block = mig.ddl_block(mig.DDL_FILE.read_text(encoding="utf-8"))
    assert block.startswith("CREATE TABLE IF NOT EXISTS silver.fund_distributor_terms (")
    assert "PRIMARY KEY (isin, distributor, as_of)" in block
    for grantee in ("fondos_app", "superset_ro", "fondos_ro"):
        assert grantee in block
    assert "-- BEGIN" not in block and "-- END" not in block


def test_migration_refuses_a_missing_or_repeated_block():
    with pytest.raises(ValueError):
        mig.ddl_block("CREATE TABLE x (a int);")
    one = "-- BEGIN fund_distributor_terms\nCREATE TABLE IF NOT EXISTS silver.fund_distributor_terms (a int);\n-- END fund_distributor_terms\n"
    assert mig.ddl_block(one)
    with pytest.raises(ValueError):
        mig.ddl_block(one + one)
    with pytest.raises(ValueError):
        mig.ddl_block("-- BEGIN fund_distributor_terms\nSELECT 1;\n-- END fund_distributor_terms\n")
