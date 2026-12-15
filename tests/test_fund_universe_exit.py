# -*- coding: utf-8 -*-
"""FND-0500: the DDL block and the migration script of silver.fund_universe_exit (no database; the real-Postgres part is tests/test_fund_universe_exit_pg.py)."""
import importlib.util
import re
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

_spec = importlib.util.spec_from_file_location("migrate_fund_universe_exit", _ROOT / "scripts" / "mig" / "fondos" / "migrate_fund_universe_exit.py")
mig = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mig)

BLOCK = mig.ddl_block(mig.DDL_FILE.read_text(encoding="utf-8"))


def test_the_block_creates_the_table_once_without_its_markers():
    assert BLOCK.startswith("CREATE TABLE IF NOT EXISTS silver.fund_universe_exit (")
    assert "-- BEGIN" not in BLOCK and "-- END" not in BLOCK
    for grantee in ("fondos_app", "superset_ro", "fondos_ro"):
        assert grantee in BLOCK


def test_the_reason_list_is_the_owners_closed_list_in_the_ddl_and_the_script():
    m = re.search(r"reason\s+text\s+CHECK \(reason IN \(([^)]*)\)\)", BLOCK)
    assert m, "no CHECK list for reason"
    assert tuple(x.strip().strip("'") for x in m.group(1).split(",")) == mig.REASONS
    assert mig.REASONS == ("NAV_QUARANTINE", "REMOVED_FROM_MASTER", "WRONG_DOC", "MERGED", "LIQUIDATED", "UNKNOWN")   # ruling 2026-12-15


def test_the_table_holds_every_field_the_ticket_asks_for():
    for col in ("isin", "event", "event_date", "last_nav_date", "reason", "evidence_source", "backfilled", "recorded_at"):
        assert re.search(rf"^\s+{col}\s", BLOCK, re.M), col
    assert "UNIQUE (isin, event, event_date)" in BLOCK                       # a re-run of the same day writes nothing new


def test_the_pipeline_role_is_append_only():
    assert "GRANT SELECT, INSERT ON silver.fund_universe_exit TO fondos_app;" in BLOCK
    assert "REVOKE UPDATE, DELETE, TRUNCATE ON silver.fund_universe_exit FROM fondos_app;" in BLOCK
    assert mig.GRANTEES["fondos_app"] == ("SELECT", "INSERT") and set(mig.FORBIDDEN["fondos_app"]) == {"UPDATE", "DELETE", "TRUNCATE"}


def test_the_block_parser_refuses_a_missing_or_repeated_block():
    with pytest.raises(ValueError):
        mig.ddl_block("CREATE TABLE x (a int);")
    one = "-- BEGIN fund_universe_exit\nCREATE TABLE IF NOT EXISTS silver.fund_universe_exit (a int);\n-- END fund_universe_exit\n"
    assert mig.ddl_block(one)
    with pytest.raises(ValueError):
        mig.ddl_block(one + one)


def test_the_owner_runs_it_with_no_typed_password():
    from shared.owner_vault import wanted_by
    assert wanted_by("migrate_fund_universe_exit.py") == ("FONDOS_PG_DSN_OWNER",)

