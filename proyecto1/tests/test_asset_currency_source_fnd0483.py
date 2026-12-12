"""FND-0483 / FND-0325 S1: fund_master.Asset_Currency_Source -- the closed vocabulary, its derivation on the effective value, and the contract between the
code, the DDL, the migration file, the owner script and the source-policy registry. Pure (R-7): no pipeline or io import; the pipeline is read as text."""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[2]
for _p in (_ROOT, _ROOT / "proyecto1", _ROOT / "scripts" / "mig" / "fondos"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from shared import source_policy as sp  # noqa: E402
from core.classify_utils import ACY_SOURCES, derive_asset_currency_source  # noqa: E402

SILVER_DDL = _ROOT / "db" / "pg" / "20_silver.sql"
MIGRATION = _ROOT / "db" / "migrations" / "20261208_fund_master_asset_currency_source.sql"
PIPELINE = _ROOT / "proyecto1" / "core" / "pipeline.py"
_PAD = "x" * 250 + " "
USD_KIID = _PAD + "estos activos siempre estarán denominados en dólares estadounidenses."


def _check_list(text: str) -> set:
    m = re.search(r"CHECK \(asset_currency_source IS NULL OR asset_currency_source IN \(([^)]*)\)\)", text)
    assert m, "no CHECK list for asset_currency_source"
    return set(re.findall(r"'([a-z_]+)'", m.group(1)))


# ── derivation ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_no_value_has_no_source():
    assert derive_asset_currency_source(None, USD_KIID, "GLOBAL US DOLLAR BOND FUND A EUR ACC") is None
    assert derive_asset_currency_source("", USD_KIID, "X") is None


def test_kiid_text_is_credited_first():
    assert derive_asset_currency_source("USD", USD_KIID, "GLOBAL US DOLLAR BOND FUND A EUR ACC") == "kiid"


def test_name_is_credited_when_the_kiid_text_does_not_give_the_value():
    assert derive_asset_currency_source("USD", None, "GLOBAL US DOLLAR BOND FUND A EUR ACC") == "name"
    assert derive_asset_currency_source("GBP", USD_KIID, "STERLING CORPORATE BOND A ACC") == "name"


def test_a_value_no_signal_gives_now_is_unreproduced():
    assert derive_asset_currency_source("JPY", USD_KIID, "ACME EQUITY FUND A EUR ACC") == "unreproduced"
    assert derive_asset_currency_source("MCY", None, None) == "unreproduced"


def test_wrong_doc_wins_over_any_signal():
    assert derive_asset_currency_source("USD", USD_KIID, "GLOBAL US DOLLAR BOND FUND A EUR ACC", "WRONG_DOC") == "wrong_doc"


def test_the_derivation_never_returns_factsheet():
    """'factsheet' is written only by the S4 fallback, never derived: a derived source is always a primary signal, unreproduced or wrong_doc."""
    out = {derive_asset_currency_source(v, t, n, k) for v in ("USD", "GBP", "MCY") for t in (None, USD_KIID)
           for n in (None, "STERLING CORPORATE BOND A ACC") for k in (None, "OK", "WRONG_DOC")}
    assert out <= set(ACY_SOURCES) - {"factsheet"}


# ── one vocabulary everywhere ──────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_vocabulary_equals_the_ddl_the_migration_and_the_registry():
    assert _check_list(SILVER_DDL.read_text(encoding="utf-8")) == set(ACY_SOURCES)
    assert _check_list(MIGRATION.read_text(encoding="utf-8")) == set(ACY_SOURCES)
    assert set(sp.SOURCE_VALUE_STATE["asset_currency_source"]) == set(ACY_SOURCES)
    assert sp.SOURCE_VALUE_STATE["asset_currency_source"]["factsheet"] == sp.SECONDARY_HELD


def test_registry_carries_the_owner_rulings():
    p = sp.policy("Asset_Currency")
    assert p.semantics == "EFFECTIVE"                                  # owner 2026-12-08, log 3697
    assert p.source_column == "asset_currency_source"
    assert set(p.allowed_states) == {sp.NOT_DISCOVERED, sp.SECONDARY_HELD}   # rule 1: the factsheet only where the primary gives nothing
    assert p.m2_status == "enforced:ASSET_CURRENCY_FACTSHEET_ENABLED"  # S4 (option A): the factsheet fallback, ON by owner order 2026-12-12


# ── owner script ───────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_owner_script_reads_exactly_one_alter_from_the_registered_file():
    import migrate_fund_master_source_column as mig
    assert mig.MIGRATIONS["asset_currency_source"] == MIGRATION
    stmt = mig.ddl_statement(MIGRATION.read_text(encoding="utf-8"), "asset_currency_source")
    assert stmt.startswith("ALTER TABLE silver.fund_master ADD COLUMN IF NOT EXISTS asset_currency_source ") and stmt.count(";") == 1
    with pytest.raises(ValueError):
        mig.ddl_statement(MIGRATION.read_text(encoding="utf-8"), "hedging_policy_source")
    with pytest.raises(ValueError):
        mig.ddl_statement("ALTER TABLE silver.fund_master ADD COLUMN IF NOT EXISTS asset_currency_source text; DROP TABLE x;", "asset_currency_source")


def test_owner_script_is_registered_in_the_vault():
    from shared.owner_vault import OWNER_TOOLS, wanted_by
    assert "migrate_fund_master_source_column.py" in OWNER_TOOLS
    assert wanted_by("migrate_fund_master_source_column.py") == ("FONDOS_PG_DSN_OWNER",)


# ── pipeline wiring (read as text: R-7) ────────────────────────────────────────────────────────────────────────────────────────────────────
def test_pipeline_derives_the_source_on_the_effective_value_and_the_reader_allows_it():
    from core._db_utils import _EFF_FIELDS_WHITELIST
    text = PIPELINE.read_text(encoding="utf-8")
    assert re.search(r'fund_master_record\["Asset_Currency_Source"\] = .{0,90}derive_asset_currency_source\(\s*eff\.get\("Asset_Currency", fund_master_record\)', text)
    assert "Asset_Currency" in _EFF_FIELDS_WHITELIST                  # else eff.get raises KeyError for every fund of the pass (FND-0484 lesson)


def test_writer_names_the_column_only_through_the_presence_check():
    text = (_ROOT / "proyecto1" / "core" / "fund_writer.py").read_text(encoding="utf-8")
    i = text.index('spec.append(("Asset_Currency_Source"')
    assert 'optional_column_present(conn, "asset_currency_source"' in text[max(0, i - 400):i]
