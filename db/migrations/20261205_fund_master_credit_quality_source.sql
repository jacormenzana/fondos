-- ============================================================================
-- 20261205_fund_master_credit_quality_source.sql — one-shot migration (P#7)
--
-- FND-0402 plan v3.2 S4: a stored Credit_Quality says which evidence produced it, so the factsheet tier can keep its hysteresis and retention memory and a
-- 'factsheet' High Yield can be told from a name / KIID mandate. Additive: a nullable column with a closed vocabulary (classify_utils.CQ_SOURCES), plus the
-- pair rule 'Not Applicable' <=> 'not_applicable'. NULL = no value, or not written yet (the next P1 pass writes the source of every fund it processes).
-- Written by the P1 pipeline (fund_writer) together with Credit_Quality: both or neither.
--
-- Run as the owner role through scripts/mig/fondos/migrate_fund_master_credit_quality_source.py (dry run by default, --apply). Idempotent.
-- The code ships first and works without the column (it is never named until it exists: [NORM-022]).
-- ============================================================================

ALTER TABLE silver.fund_master ADD COLUMN IF NOT EXISTS credit_quality_source text
    CHECK (credit_quality_source IS NULL OR credit_quality_source IN ('name','default','regulatory','not_applicable','kiid','factsheet')),
    ADD CONSTRAINT fund_master_credit_quality_source_pair
    CHECK (credit_quality_source IS NULL OR credit_quality IS NULL OR ((credit_quality = 'Not Applicable') = (credit_quality_source = 'not_applicable')));
