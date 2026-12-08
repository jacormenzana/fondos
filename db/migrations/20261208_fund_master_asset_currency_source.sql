-- ============================================================================
-- 20261208_fund_master_asset_currency_source.sql — one-shot migration (P#7)
--
-- FND-0483 (asset_currency_source only; hedging_policy_source and fund_nature_source stay open there) / FND-0325 S1: a stored Asset_Currency says which
-- evidence produced it, so the DB factsheet fallback (FND-0325 S4, behind its own switch) can tell its own value ('factsheet', SECONDARY_HELD) from a KIID or
-- name value, and act only where the primary gives nothing. Additive: a nullable column with a closed vocabulary (classify_utils.ACY_SOURCES). NULL = no value,
-- or not derived yet (the next P1 pass derives the source of every fund it processes). Written by the P1 pipeline (fund_writer), COALESCE, like geography_source.
--
-- Run as the owner role through scripts/mig/fondos/migrate_fund_master_source_column.py --column asset_currency_source (dry run by default, --apply). Idempotent.
-- The code ships first and works without the column (it is never named until it exists: [NORM-024]).
-- ============================================================================

ALTER TABLE silver.fund_master ADD COLUMN IF NOT EXISTS asset_currency_source text
    CHECK (asset_currency_source IS NULL OR asset_currency_source IN ('kiid','name','factsheet','unreproduced','wrong_doc'));
