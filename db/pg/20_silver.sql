-- =============================================================================
-- 20_silver.sql — Silver layer: classified, consistency-checked records
-- =============================================================================
-- Introspected directly from the live db/fondos.sqlite. Column renames per db/pg/rename_map.yaml.
-- =============================================================================

-- -----------------------------------------------------------------------------
-- silver.fund_master — the dimension everything joins to. 3,726 rows / ~3MB.
-- ALL secondary indexes dropped (§P2 index plan) — a seq scan on 3,726 rows is ~0.4ms and is what
-- the planner picks anyway for anything selecting >5% of the table. In SQLite these indexes served
-- a weaker join planner; in PG they are pure UPDATE tax. fillfactor=85 + no secondary indexes is
-- what makes HOT updates effective on this table, which is rewritten every P1 cycle.
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS silver.fund_master (
    isin                        varchar(12) PRIMARY KEY,
    fund_name                   text NOT NULL,
    management_company          text,
    fund_nature                 text NOT NULL,
    profile                     text,
    vehicle_structure            text,
    family                      text,
    style_profile                text,
    geography                   text,
    theme                       text,
    exposure_bias                text,
    heuristic_block              text NOT NULL,
    heuristic_core                smallint NOT NULL CHECK (heuristic_core IN (0,1)),
    srri                         smallint,
    fund_currency                 varchar(3),
    hedging_policy                text,
    replication_method            text,
    derivatives_usage             text,
    benchmark_declared            text,
    inference_trace               text,       -- stays TEXT: human-read audit trace, never queried structurally
    srri_quality_flag             text
        CHECK (srri_quality_flag IN ('HIGH','MEDIUM_VISUAL','MEDIUM_TEXT','LOW_CONFLICT','NONE')),
    data_quality_flag             text,
    created_at                    timestamptz DEFAULT now(),
    updated_at                    timestamptz,
    ongoing_charge_recurrent      double precision,   -- decimal ratio (0.0075==0.75%), NOT integer pct — see below
    fund_family_id                text,
    strategy                     text,
    benchmark_type                text,
    accumulation_policy            text,
    entry_fee_pct                 double precision,
    exit_fee_pct                  double precision,
    sfdr_article                  smallint,           -- values 6/8/9 (note: config.py treats as string — app-layer only)
    recommended_holding_period    smallint,           -- years
    leverage_used                 text,
    liquidity_profile             text,
    distribution_frequency        text,
    market_cap_focus              text,
    sector_focus                  text,
    investment_universe           text,
    investment_focus              text,
    credit_quality                text,
    -- Package H (FND-0408): both fee states are DERIVED from their numbers (shared/fee_state.py; db/migrations/20261114_fund_master_derived_fee_flags.sql), never written.
    fee_known_flag                 text GENERATED ALWAYS AS (
        CASE WHEN entry_fee_pct IS NOT NULL AND entry_fee_pct >= 0 AND entry_fee_pct <> 'NaN'::float8 THEN (CASE WHEN entry_fee_pct = 0 THEN 'ZERO_CONFIRMED' ELSE 'EXTRACTED' END) WHEN entry_fee_pct_max IS NOT NULL AND entry_fee_pct_max >= 0 AND entry_fee_pct_max <> 'NaN'::float8 THEN (CASE WHEN entry_fee_pct_max = 0 THEN 'ZERO_CONFIRMED' ELSE 'ENTRY_CONDITIONAL' END) ELSE 'NOT_FOUND' END
    ) STORED,
    exit_fee_known_flag            text GENERATED ALWAYS AS (
        CASE WHEN exit_fee_pct IS NOT NULL AND exit_fee_pct >= 0 AND exit_fee_pct <> 'NaN'::float8 THEN (CASE WHEN exit_fee_pct = 0 THEN 'ZERO_CONFIRMED' ELSE 'EXTRACTED' END) WHEN exit_fee_pct_max IS NOT NULL AND exit_fee_pct_max >= 0 AND exit_fee_pct_max <> 'NaN'::float8 THEN (CASE WHEN exit_fee_pct_max = 0 THEN 'ZERO_CONFIRMED' ELSE 'EXIT_CONDITIONAL' END) ELSE 'NOT_FOUND' END
    ) STORED,
    kid_format                    text CHECK (kid_format IN ('UCITS_KIID','PRIIPS_KID','UNKNOWN')),
    kid_currency                   varchar(3),
    cost_extraction_quality        text
        CHECK (cost_extraction_quality IN ('HIGH','MEDIUM_CROSS','MEDIUM_EUR','MEDIUM_PCT','LOW','NONE')),
    cost_rhp_years                 double precision CHECK (cost_rhp_years IS NULL OR (cost_rhp_years > 0 AND cost_rhp_years <= 50)),
    entry_fee_pct_max              double precision CHECK (entry_fee_pct_max IS NULL OR (entry_fee_pct_max >= 0 AND entry_fee_pct_max <= 25)),
    exit_fee_pct_max               double precision CHECK (exit_fee_pct_max IS NULL OR (exit_fee_pct_max >= 0 AND exit_fee_pct_max <= 25)),
    management_fee_pct             double precision CHECK (management_fee_pct IS NULL OR (management_fee_pct >= 0 AND management_fee_pct <= 10)),
    transaction_cost_pct           double precision CHECK (transaction_cost_pct IS NULL OR (transaction_cost_pct >= 0 AND transaction_cost_pct <= 5)),
    performance_fee_pct            double precision CHECK (performance_fee_pct IS NULL OR (performance_fee_pct >= 0 AND performance_fee_pct <= 30)),
    aci_1y                        double precision CHECK (aci_1y IS NULL OR (aci_1y >= 0 AND aci_1y <= 50)),
    aci_rhp                       double precision CHECK (aci_rhp IS NULL OR (aci_rhp >= 0 AND aci_rhp <= 25)),
    development_status             text,
    duration_profile               text,
    mmf_structure                  text,
    alt_strategy                   text,
    payoff_profile                 text,
    asset_currency                 varchar(3),
    in_current_universe            smallint NOT NULL DEFAULT 1 CHECK (in_current_universe IN (0,1)),
    performance_fee_basis          text CHECK (performance_fee_basis IS NULL OR performance_fee_basis IN
                                   ('NONE','RATE_ON_OUTPERFORMANCE','PCT_OF_ASSETS','UNDETERMINED')),
    official_fund_name             text,    -- FND-0246: official sub-fund name read from the KIID head (proyecto1/core/kiid_official_name.py),
                                            -- class-invariant; NULL = not discovered (head carries no name) -> the family key falls back to fund_name.
                                            -- Migration for a live database: db/migrations/20261024_fund_master_official_fund_name.sql
    geography_source               text     -- FND-0441: the signal that reproduces `geography` (classify_utils.derive_geography_source); NULL = no value or not derived.
        CHECK (geography_source IS NULL OR geography_source IN ('kiid','name','mandate','index','default','unreproduced','wrong_doc')),
                                            -- Migration for a live database: db/migrations/20261126_fund_master_geography_source.sql
    credit_quality_source          text     -- FND-0402 S4: the evidence that produced `credit_quality` (classify_utils.CQ_SOURCES), written with it (both or neither); NULL = no value or not written yet.
        CHECK (credit_quality_source IS NULL OR credit_quality_source IN ('name','default','regulatory','not_applicable','kiid','factsheet')),
    asset_currency_source          text     -- FND-0483 / FND-0325 S1: the signal that reproduces `asset_currency` (classify_utils.derive_asset_currency_source; 'factsheet' = the DB
                                            -- factsheet fallback); NULL = no value or not derived yet. Migration for a live database: db/migrations/20261208_fund_master_asset_currency_source.sql
        CHECK (asset_currency_source IS NULL OR asset_currency_source IN ('kiid','name','factsheet','unreproduced','wrong_doc')),
    CONSTRAINT fund_master_credit_quality_source_pair
        CHECK (credit_quality_source IS NULL OR credit_quality IS NULL OR ((credit_quality = 'Not Applicable') = (credit_quality_source = 'not_applicable')))
                                            -- Migration for a live database: db/migrations/20261205_fund_master_credit_quality_source.sql
    -- fund_family_id's FK to silver.fund_families is added below, AFTER that table exists —
    -- PostgreSQL requires the referenced table to exist at CREATE time, unlike SQLite's more
    -- permissive forward-reference tolerance. Declaring it inline here (as the source SQLite DDL
    -- does) would fail a from-empty `psql -f` apply of this file.
) WITH (fillfactor = 85);

COMMENT ON COLUMN silver.fund_master.ongoing_charge_recurrent IS
  'DECIMAL RATIO (0.0075 == 0.75%), while every *_pct / aci_* column on this table is INTEGER '
  'PERCENT. 81 funds were once found 100x off by conflating the two scales — do not unify them.';

-- FND-0475 S3: the access terms the KID states (proyecto1/core/kid_access_terms.py), written by proyecto1/harvest/p1_factsheet_sync.py, never by pipeline.py.
-- 'Not_Stated' = the KID text was read and states nothing (P#10); NULL = never evaluated (no text). kid_min_initial is NULL unless kid_min_ccy is a real unit
-- (an ISO currency, or 'SHR' for a share count). investor_restriction is RECORDED and REPORTED, never filtered on (CLASS_ACCESS_RESTRICTION_FILTER_ENABLED OFF).
-- For a live database the block between the BEGIN/END markers is run by scripts/mig/fondos/migrate_fund_master_kid_access_terms.py --apply (owner role,
-- dry run by default); the markers are read by that script, keep them. On a fresh database the same ALTER adds the columns after the CREATE above.
-- BEGIN fund_master_kid_access_terms
ALTER TABLE silver.fund_master
    ADD COLUMN IF NOT EXISTS investor_restriction text
        CHECK (investor_restriction IS NULL OR investor_restriction IN ('Institutional Only','Professional Only','Not_Stated')),
    ADD COLUMN IF NOT EXISTS kid_min_initial double precision
        CHECK (kid_min_initial IS NULL OR kid_min_initial >= 0),
    ADD COLUMN IF NOT EXISTS kid_min_ccy text
        CHECK (kid_min_ccy IS NULL OR kid_min_ccy = 'Not_Stated' OR kid_min_ccy ~ '^[A-Z]{3}$');
-- END fund_master_kid_access_terms

-- FND-0495: the exit terms a KID states (proyecto1/core/kid_exit_terms.py), one unit written together; intervals and notice in business days.
-- BEGIN fund_master_kid_exit_terms
ALTER TABLE silver.fund_master
    ADD COLUMN IF NOT EXISTS kid_exit_basis text
        CHECK (kid_exit_basis IS NULL OR kid_exit_basis IN ('ELTIF','No_Redemption','Stated','Not_Stated')),
    ADD COLUMN IF NOT EXISTS kid_dealing_interval_bd integer
        CHECK (kid_dealing_interval_bd IS NULL OR kid_dealing_interval_bd >= 1),
    ADD COLUMN IF NOT EXISTS kid_redemption_notice_bd integer
        CHECK (kid_redemption_notice_bd IS NULL OR kid_redemption_notice_bd >= 0);
-- END fund_master_kid_exit_terms

-- -----------------------------------------------------------------------------
-- silver.fund_families — 3,193 rows
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS silver.fund_families (
    family_id     text PRIMARY KEY,
    family_name   text,
    fund_nature   text,
    n_funds       integer,
    updated_at    timestamptz
);

-- Deferred FKs, added idempotently — unlike CREATE TABLE/INDEX elsewhere in this DDL,
-- `ALTER TABLE ADD CONSTRAINT` has no `IF NOT EXISTS` form in PostgreSQL, so a bare version of
-- this block breaks re-applying the file a second time ("constraint already exists" —
-- confirmed against a live server 2026-09-19, on the very first re-apply attempt). Guarded via
-- pg_constraint checks instead, matching the idempotency the rest of this file already has.
--
-- fund_master's FK to fund_families: deferred to here because both tables must exist first (see
-- the comment in the fund_master CREATE TABLE above).
--
-- bronze.fund_nav_daily / fund_nav_monthly's FK to fund_master: deferred here because
-- 10_bronze.sql runs BEFORE this file, so silver.fund_master doesn't exist yet at that point.
-- Added VALID directly (not NOT VALID / deferred-to-seed-time like gold.fund_metric_timeseries's
-- FK) — the SQLite source already has and enforces this FK (foreign_keys=ON the whole time), so
-- there's no reason to expect orphans here; the seed loader's orphan pre-scan/quarantine for
-- these two tables is defensive insurance, not a response to a known problem. Found missing
-- entirely (never added to 10_bronze.sql at all) while hands-on verifying the DDL against a real
-- server, 2026-09-19 — the original SQLite schema has it, so this closes a real gap, not just an
-- ordering fix.
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fund_master_family_fk') THEN
    ALTER TABLE silver.fund_master
      ADD CONSTRAINT fund_master_family_fk FOREIGN KEY (fund_family_id) REFERENCES silver.fund_families (family_id);
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fund_nav_daily_isin_fk') THEN
    ALTER TABLE bronze.fund_nav_daily
      ADD CONSTRAINT fund_nav_daily_isin_fk FOREIGN KEY (isin) REFERENCES silver.fund_master (isin) ON DELETE CASCADE;
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fund_nav_monthly_isin_fk') THEN
    ALTER TABLE bronze.fund_nav_monthly
      ADD CONSTRAINT fund_nav_monthly_isin_fk FOREIGN KEY (isin) REFERENCES silver.fund_master (isin) ON DELETE CASCADE;
  END IF;
END $$;

-- -----------------------------------------------------------------------------
-- silver.fund_benchmarks — 5,341 rows
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS silver.fund_benchmarks (
    isin              varchar(12) NOT NULL,
    source            text        NOT NULL,   -- KIID / MORNINGSTAR / MANUAL
    benchmark_raw     text,
    benchmark_id      text,
    benchmark_name    text,
    provider          text,
    asset_class       text,
    confidence        text,
    extracted_at      timestamptz DEFAULT now(),
    benchmark_role    text        DEFAULT 'asset_proxy',

    CONSTRAINT fund_benchmarks_pkey PRIMARY KEY (isin, source)
);

CREATE INDEX IF NOT EXISTS idx_fb_isin ON silver.fund_benchmarks (isin);
CREATE INDEX IF NOT EXISTS idx_fb_id ON silver.fund_benchmarks (benchmark_id);
CREATE INDEX IF NOT EXISTS idx_fb_provider ON silver.fund_benchmarks (provider);

-- -----------------------------------------------------------------------------
-- silver.fund_cost_schedule — 6,715 rows
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS silver.fund_cost_schedule (
    isin                varchar(12)      NOT NULL,
    horizon_years        double precision NOT NULL CHECK (horizon_years > 0 AND horizon_years <= 50),
    is_rhp               smallint         NOT NULL DEFAULT 0 CHECK (is_rhp IN (0,1)),
    total_costs_eur       double precision,
    total_costs_pct       double precision,
    annual_impact_pct     double precision,
    source                text             NOT NULL
        CHECK (source IN ('PRIIPS_COSTS_OVER_TIME', 'UCITS_DERIVED', 'MANUAL',
                           'PRIIPS_COMPOSITION', 'PRIIPS_TEXT')),
        -- 5 values per shared/config.py COST_SCHEDULE_SOURCE_VALUES — the live SQLite CHECK only
        -- had 3 (a documented drift; this DDL closes the gap rather than porting it forward)
    created_at            timestamptz      NOT NULL DEFAULT now(),
    updated_at             timestamptz      NOT NULL DEFAULT now(),

    CONSTRAINT fund_cost_schedule_pkey PRIMARY KEY (isin, horizon_years)
);

CREATE INDEX IF NOT EXISTS idx_cost_schedule_isin ON silver.fund_cost_schedule (isin);
CREATE INDEX IF NOT EXISTS idx_cost_schedule_rhp ON silver.fund_cost_schedule (isin) WHERE is_rhp = 1;
  -- partial index — PG's strength, ports verbatim from SQLite (§P2 index plan)

-- -----------------------------------------------------------------------------
-- silver.fund_cost_corrections — 6,077 rows, audit table: no cost datum is ever lost
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS silver.fund_cost_corrections (
    isin           varchar(12)      NOT NULL,
    column_name    text             NOT NULL,   -- e.g. 'aci_rhp'
    old_value      text,            -- preserved (NULL if there was none). NOT double precision:
    new_value      text,            -- this is a GENERIC audit trail for ANY column correction,
                                     -- not only numeric cost columns — confirmed against the live
                                     -- server 2026-09-19: 1/6,077 rows corrects `Performance_Fee_Basis`
                                     -- (a categorical column), holding 'RATE_ON_OUTPERFORMANCE'/'NONE'
                                     -- as literal text. SQLite itself stores this column loosely-typed
                                     -- for exactly this reason; `text` preserves that faithfully — the
                                     -- 6,076 numeric rows still cast cleanly downstream
                                     -- (`old_value::double precision`) when that's what's needed.
    reason         text             NOT NULL,   -- fix code, e.g. 'F3-PROJECTION-NO-ANCHOR'
    evidence       text,
    corrected_at   timestamptz      NOT NULL DEFAULT now(),

    CONSTRAINT fund_cost_corrections_pkey PRIMARY KEY (isin, column_name, corrected_at)
);

CREATE INDEX IF NOT EXISTS idx_fcc_isin ON silver.fund_cost_corrections (isin);
CREATE INDEX IF NOT EXISTS idx_fcc_column ON silver.fund_cost_corrections (column_name);
CREATE INDEX IF NOT EXISTS idx_fcc_reason ON silver.fund_cost_corrections (reason);

-- -----------------------------------------------------------------------------
-- silver.fund_data_quality_issues — 4,011 rows, current-state table (DELETE+re-INSERT per cycle)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS silver.fund_data_quality_issues (
    id            bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    isin          varchar(12) NOT NULL,
    check_code    text        NOT NULL,
    level         text        NOT NULL,
    message       text,
    detected_at   timestamptz
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_dqissues_isin_code ON silver.fund_data_quality_issues (isin, check_code);
CREATE INDEX IF NOT EXISTS idx_dqissues_isin ON silver.fund_data_quality_issues (isin);
-- Genuinely new (§P2 index plan): "what's wrong right now" dashboard, partial index ~5% of the table
CREATE INDEX IF NOT EXISTS idx_dqissues_open ON silver.fund_data_quality_issues (isin, check_code)
  WHERE level IN ('WARN','MISSING');

-- -----------------------------------------------------------------------------
-- silver.kiid_lifecycle — 3,728 rows, one row per lifecycle period per ISIN
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS silver.kiid_lifecycle (
    isin         text        NOT NULL,   -- NOT varchar(12) like every other isin column in this
                                          -- schema: confirmed against the live server 2026-09-19,
                                          -- 2/3,728 rows hold a corrupted value with a suffix
                                          -- appended ('IE00B45H7020_20260522',
                                          -- 'LU2598446222 - copia') — real P1-side data quality
                                          -- issue in the harvest/retirement bookkeeping (appears to
                                          -- disambiguate a PK collision by mangling isin itself
                                          -- rather than using a proper key), not something this
                                          -- migration should silently truncate or drop. Flagged as
                                          -- a P1 root-cause bug to fix upstream; this column stays
                                          -- wide enough to hold whatever P1 currently produces.
    start_date   date        NOT NULL,
    end_date     date,
    status       text        NOT NULL DEFAULT 'commercializing',
    href         text,
    retire_dir   text,
    retire_scope text,                   -- how much of the fund's documentation left the Deutsche
                                          -- Bank catalogue: 'FULL' = ISIN has no document at all in
                                          -- the latest harvest; 'PARTIAL' = other documents remain
                                          -- but the KIID row is gone. NULL while commercializing.

    CONSTRAINT kiid_lifecycle_pkey PRIMARY KEY (isin, start_date),
    CONSTRAINT kiid_lifecycle_retire_scope_chk
        CHECK (retire_scope IS NULL OR retire_scope IN ('FULL','PARTIAL'))
);

CREATE INDEX IF NOT EXISTS ix_lc_isin ON silver.kiid_lifecycle (isin);
CREATE INDEX IF NOT EXISTS ix_lc_status ON silver.kiid_lifecycle (status);

-- -----------------------------------------------------------------------------
-- silver.fund_distributor_terms — FND-0475: a distributor's access terms per share class, one row per document date (history kept).
-- Written by proyecto1/harvest/p1_factsheet_sync.py from DB's monthly factsheet (catalogue codSus FMDB, parsed by harvest/fmdb_parser.py);
-- read through shared/class_access.load_latest_terms (latest as_of per ISIN). NULL min_initial = unknown (a hyphen, a blank or a conflict),
-- never 0: only a printed zero is 0. Decision record: doc/analisis/P1/ANALISIS_CLASE_ACCESO_MINIMO.md.
-- For a live database the block between the BEGIN/END markers is run by scripts/mig/fondos/migrate_fund_distributor_terms.py --apply
-- (owner role, dry run by default); the markers are read by that script, keep them.
-- -----------------------------------------------------------------------------
-- BEGIN fund_distributor_terms
CREATE TABLE IF NOT EXISTS silver.fund_distributor_terms (
    isin               varchar(12)      NOT NULL,
    distributor        text             NOT NULL CHECK (distributor IN ('DB')),
    as_of              date             NOT NULL,   -- the document date printed on the title line, else the download date (as_of_source)
    as_of_source       text             NOT NULL CHECK (as_of_source IN ('printed','download')),
    min_initial        double precision CHECK (min_initial IS NULL OR min_initial >= 0),
    min_ccy            text             CHECK (min_ccy IS NULL OR min_ccy ~ '^[A-Z]{3}$'),   -- an ISO currency, or 'SHR' (a share count)
    min_source         text             CHECK (min_source IS NULL OR min_source IN ('own_row','header','conflict')),
    hdr_min            double precision,            -- the header's INITIAL value, as printed (evidence)
    row_min            double precision,            -- the class table's own-row value, as printed (evidence)
    entry_applied_pct  double precision,            -- the subscription fee the distributor applies (report only)
    class_code         text,                        -- the quoted class code of the own row ('T', 'I', ...)
    name_stem          text,                        -- the sub-fund part of the own row's name (the sibling key, with the manager)
    parse_status       text             NOT NULL CHECK (parse_status IN ('ok','min_unknown','empty_text')),
    doc_lang           text             CHECK (doc_lang IS NULL OR doc_lang IN ('EN','ES')),   -- number and date formats depend on it
    doc_href           text,                        -- the catalogue href, verbatim
    last_seen_at       timestamptz      NOT NULL DEFAULT now(),   -- the last download or re-parse that saw this document: drives the refresh

    CONSTRAINT fund_distributor_terms_pkey PRIMARY KEY (isin, distributor, as_of)
);
CREATE INDEX IF NOT EXISTS ix_fdt_latest ON silver.fund_distributor_terms (distributor, isin, as_of DESC);
GRANT SELECT, INSERT, UPDATE, DELETE ON silver.fund_distributor_terms TO fondos_app;
GRANT SELECT ON silver.fund_distributor_terms TO superset_ro;
DO $$ BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'fondos_ro') THEN
        EXECUTE 'GRANT SELECT ON silver.fund_distributor_terms TO fondos_ro';
    END IF;
END $$;
-- END fund_distributor_terms

-- -----------------------------------------------------------------------------
-- silver.fund_factsheet_profile / _breakdown / _holding — FND-0476: the other fields of DB's monthly factsheet, one set per document
-- (the key of its fund_distributor_terms row: isin, distributor, as_of). Written by proyecto1/harvest/p1_factsheet_sync.py in the transaction
-- of the terms row, behind the same canary, from the stored text (parsed by harvest/fmdb_fields.py, PARSER_VERSION in parser_version).
-- Factsheet data, never written into fund_master: the KIID duplicates (currency, share type, horizon, OGC, risk level) are audit pairs only;
-- mgmt_fee_pct is the class's pure management fee (fund_master.Management_Fee_Pct is the KID's ongoing-cost row); beta is a coefficient
-- (printed with a % sign); Sharpe and drawdown are DB's 3-year figures, never compared with P2 (owner decisions 2026-12-03).
-- NULL = not printed or not read. An empty parse writes nothing; a breakdown section or the top 10 is replaced only by a parse that read it.
-- Breakdowns print at most ten rows: never normalised to 100. label = the normalised label (classify_utils.normalize_factsheet_label), NULL for
-- a code with no known meaning (credit 850 / 995 / 997); label_raw is always kept. Decision record: doc/analisis/P1/ANALISIS_CAMPOS_FICHA_DB.md.
-- For a live database the three blocks are run by scripts/mig/fondos/migrate_factsheet_fields.py --apply (owner role, dry run by default).
-- -----------------------------------------------------------------------------
-- BEGIN fund_factsheet_profile
CREATE TABLE IF NOT EXISTS silver.fund_factsheet_profile (
    isin               varchar(12)      NOT NULL,
    distributor        text             NOT NULL CHECK (distributor IN ('DB')),
    as_of              date             NOT NULL,   -- the as_of of the terms row read from the same document
    pdf_sha256         text             CHECK (pdf_sha256 IS NULL OR pdf_sha256 ~ '^[0-9a-f]{64}$'),   -- the stored text it was parsed from
    parser_version     text             NOT NULL,
    share_type         text,                        -- ACCUMULATION / INCOME, as printed (audit pair: Accumulation_Policy)
    inception_date     date,
    currency           text             CHECK (currency IS NULL OR currency ~ '^[A-Z]{3}$'),     -- audit pair: fund_currency
    horizon_years      double precision CHECK (horizon_years IS NULL OR horizon_years > 0),     -- audit pair: Recommended_Holding_Period
    risk_level         smallint         CHECK (risk_level IS NULL OR risk_level BETWEEN 1 AND 7),   -- audit pair: SRRI
    db_risk_profile    text,
    complexity         text             CHECK (complexity IS NULL OR complexity IN ('YES','NO')),
    mgmt_fee_pct       double precision,            -- pure management fee, % (audit pair: Management_Fee_Pct, the KID cost row, should be >=)
    ogc_pct            double precision,            -- % (audit pair: 100 x Ongoing_Charge_Recurrent)
    ogc_date           date,
    perf_fee_pct       double precision,
    aum_date           date,
    aum_fund_mill      double precision,
    aum_fund_ccy       text             CHECK (aum_fund_ccy IS NULL OR aum_fund_ccy ~ '^[A-Z]{3}$'),
    aum_class_mill     double precision,
    aum_class_ccy      text             CHECK (aum_class_ccy IS NULL OR aum_class_ccy ~ '^[A-Z]{3}$'),
    volatility         double precision,            -- 3 years, %, fund (audit pair: P2 vol_ann rolling_3y, scripts/audit/p1/factsheet_fields_audit.py)
    volatility_bench   double precision,
    sharpe             double precision,
    sharpe_bench       double precision,
    max_dd             double precision,            -- %, negative
    max_dd_bench       double precision,
    correlation        double precision,
    beta               double precision,            -- a coefficient
    alpha              double precision,
    te                 double precision,
    info_ratio         double precision,
    last_seen_at       timestamptz      NOT NULL DEFAULT now(),

    CONSTRAINT fund_factsheet_profile_pkey PRIMARY KEY (isin, distributor, as_of),
    CONSTRAINT fund_factsheet_profile_terms_fk FOREIGN KEY (isin, distributor, as_of)
        REFERENCES silver.fund_distributor_terms (isin, distributor, as_of) ON DELETE CASCADE
);
GRANT SELECT, INSERT, UPDATE, DELETE ON silver.fund_factsheet_profile TO fondos_app;
GRANT SELECT ON silver.fund_factsheet_profile TO superset_ro;
DO $$ BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'fondos_ro') THEN
        EXECUTE 'GRANT SELECT ON silver.fund_factsheet_profile TO fondos_ro';
    END IF;
END $$;
-- END fund_factsheet_profile

-- BEGIN fund_factsheet_breakdown
CREATE TABLE IF NOT EXISTS silver.fund_factsheet_breakdown (
    isin               varchar(12)      NOT NULL,
    distributor        text             NOT NULL CHECK (distributor IN ('DB')),
    as_of              date             NOT NULL,
    section            text             NOT NULL CHECK (section IN ('asset','geography','sector','credit','currency')),
    rank               smallint         NOT NULL CHECK (rank BETWEEN 1 AND 50),   -- the printed order
    label_raw          text             NOT NULL,
    label              text,                        -- normalised; NULL for an unknown code
    weight_pct         double precision,
    data_as_of         date,                        -- "Data to MM/YYYY": the first day of that month

    CONSTRAINT fund_factsheet_breakdown_pkey PRIMARY KEY (isin, distributor, as_of, section, rank),
    CONSTRAINT fund_factsheet_breakdown_terms_fk FOREIGN KEY (isin, distributor, as_of)
        REFERENCES silver.fund_distributor_terms (isin, distributor, as_of) ON DELETE CASCADE
);
GRANT SELECT, INSERT, UPDATE, DELETE ON silver.fund_factsheet_breakdown TO fondos_app;
GRANT SELECT ON silver.fund_factsheet_breakdown TO superset_ro;
DO $$ BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'fondos_ro') THEN
        EXECUTE 'GRANT SELECT ON silver.fund_factsheet_breakdown TO fondos_ro';
    END IF;
END $$;
-- END fund_factsheet_breakdown

-- BEGIN fund_factsheet_holding
CREATE TABLE IF NOT EXISTS silver.fund_factsheet_holding (
    isin               varchar(12)      NOT NULL,
    distributor        text             NOT NULL CHECK (distributor IN ('DB')),
    as_of              date             NOT NULL,
    rank               smallint         NOT NULL CHECK (rank BETWEEN 1 AND 10),
    name               text             NOT NULL,
    weight_pct         double precision,            -- stored only when the ten weights reconcile with the printed total

    CONSTRAINT fund_factsheet_holding_pkey PRIMARY KEY (isin, distributor, as_of, rank),
    CONSTRAINT fund_factsheet_holding_terms_fk FOREIGN KEY (isin, distributor, as_of)
        REFERENCES silver.fund_distributor_terms (isin, distributor, as_of) ON DELETE CASCADE
);
GRANT SELECT, INSERT, UPDATE, DELETE ON silver.fund_factsheet_holding TO fondos_app;
GRANT SELECT ON silver.fund_factsheet_holding TO superset_ro;
DO $$ BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'fondos_ro') THEN
        EXECUTE 'GRANT SELECT ON silver.fund_factsheet_holding TO fondos_ro';
    END IF;
END $$;
-- END fund_factsheet_holding

-- -----------------------------------------------------------------------------
-- silver.fund_universe_exit — FND-0500: when and why a fund left the universe (or came back). Append-only: the pipeline
-- role may INSERT and SELECT only, so a fund that returns gets a RETURN row and keeps its EXIT history (never an UPDATE or a
-- DELETE). reason: the owner's closed list (ruling 2026-12-15, FND-0438 log 3926); UNKNOWN is valid and a reason is never
-- guessed. backfilled = a past exit dated afterwards from its last NAV date, not seen when it happened. One row per
-- (isin, event, event_date): a re-run of the same day writes nothing new. Applied by the owner with
-- scripts/mig/fondos/migrate_fund_universe_exit.py (dry run by default); written by P1 later (the writer is not part of the table).
-- -----------------------------------------------------------------------------
-- BEGIN fund_universe_exit
CREATE TABLE IF NOT EXISTS silver.fund_universe_exit (
    exit_id          bigint      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    isin             varchar(12) NOT NULL,
    event            text        NOT NULL CHECK (event IN ('EXIT','RETURN')),
    event_date       date        NOT NULL,             -- the day membership changed (or, backfilled, the last NAV date)
    last_nav_date    date,                             -- the newest NAV the fund had then; NULL = none loaded
    reason           text        CHECK (reason IN ('NAV_QUARANTINE','REMOVED_FROM_MASTER','WRONG_DOC','MERGED','LIQUIDATED','UNKNOWN')),
    evidence_source  text        NOT NULL,             -- where the reason was read (a table, a document, the master list); 'backfill' for a dated past exit
    backfilled       boolean     NOT NULL DEFAULT false,
    recorded_at      timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT fund_universe_exit_reason_ck CHECK ((event = 'EXIT') = (reason IS NOT NULL)),   -- an exit always has a reason (UNKNOWN included); a return has none
    CONSTRAINT fund_universe_exit_once UNIQUE (isin, event, event_date)
);
CREATE INDEX IF NOT EXISTS ix_fue_isin ON silver.fund_universe_exit (isin, event_date DESC);
GRANT SELECT, INSERT ON silver.fund_universe_exit TO fondos_app;
REVOKE UPDATE, DELETE, TRUNCATE ON silver.fund_universe_exit FROM fondos_app;   -- the schema's default privileges grant them (00_roles_schemas.sql)
GRANT SELECT ON silver.fund_universe_exit TO superset_ro;
DO $$ BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'fondos_ro') THEN
        EXECUTE 'GRANT SELECT ON silver.fund_universe_exit TO fondos_ro';
    END IF;
END $$;
-- END fund_universe_exit

-- -----------------------------------------------------------------------------
-- Superset label view — plain VIEW, not a matview (3,726 rows; materializing adds a refresh
-- dependency for no gain). See plan §P4 "Views ported".
-- -----------------------------------------------------------------------------
CREATE OR REPLACE VIEW silver.v_fund_master_label AS
SELECT isin, fund_name, management_company, fund_nature, heuristic_block,
       geography, credit_quality, in_current_universe
FROM   silver.fund_master;

GRANT SELECT ON silver.v_fund_master_label TO superset_ro;

-- -----------------------------------------------------------------------------
-- silver.fund_nav_valid_from — FND-0517: from which date a share class's NAV is its own, with its append-only history and the two
-- views that apply the CUT rows (bronze NAV is never deleted). Applied by the owner with scripts/mig/fondos/migrate_nav_valid_from.py
-- (dry run by default); written by P1 in S3; read only behind NAV_VALID_FROM_ENABLED.
-- -----------------------------------------------------------------------------
-- BEGIN fund_nav_valid_from
-- From which date a share class's NAV is its own (FND-0517). One row per class with a decision; no row = no decision (the raw series stands).
-- Written by the P1 step of S3 (shared/nav_valid.decide); bronze NAV is never deleted or updated: the two views below apply the CUT rows.
-- KIID_FACTSHEET_CONFLICT: the KIID's class launch date is later than the first NAV while the factsheet date matches the first NAV; REVIEW only, it cuts nothing.
CREATE TABLE IF NOT EXISTS silver.fund_nav_valid_from (
    isin             varchar(12)  PRIMARY KEY REFERENCES silver.fund_master (isin) ON DELETE RESTRICT,
    state            text         NOT NULL CHECK (state IN ('CUT', 'REVIEW', 'FLAG')),
    basis            text         NOT NULL CHECK (basis IN ('KIID_CLASS_LAUNCH', 'FACTSHEET_CORROBORATED', 'ISIN_VINTAGE_ONLY', 'SOURCE_CONFLICT', 'DATE_DISAGREES',
                                                        'KIID_FACTSHEET_CONFLICT')),
    valid_from       date,                         -- CUT only: the first NAV date that is the class's own
    first_nav        date         NOT NULL,        -- the first monthly NAV row at decision time
    documented_date  date,                         -- the DB factsheet launch date (silver.fund_factsheet_profile.inception_date)
    kiid_launch_date date,                         -- the class-level KIID launch date (proyecto1/core/kiid_class_launch.py)
    vintage_lo       numeric(7,2),                 -- the ISIN vintage lower edge (shared/isin_vintage.py), decimal year
    rule_version     text         NOT NULL,        -- shared/nav_valid.RULE_VERSION
    evidence         jsonb        NOT NULL DEFAULT '{}'::jsonb,
    decided_at       timestamptz  NOT NULL DEFAULT now(),
    decided_by       text         NOT NULL,
    CONSTRAINT fund_nav_valid_from_cut_has_date CHECK ((state = 'CUT') = (valid_from IS NOT NULL)),
    CONSTRAINT fund_nav_valid_from_after_first CHECK (valid_from IS NULL OR valid_from > first_nav),
    CONSTRAINT fund_nav_valid_from_conflict_is_review CHECK (basis <> 'KIID_FACTSHEET_CONFLICT' OR state = 'REVIEW')
);
-- silver.fund_nav_valid_from_history: append-only (the silver.fund_universe_exit pattern, FND-0500). One row per change the writer makes to the
-- current table, in the same transaction: INSERT and UPDATE rows hold the decision as written, a DELETE row the decision as removed; an UPDATE row also
-- names the decision it replaced (prior_*). The pipeline role may INSERT and SELECT only. No FK: to the current table, because the history must outlive
-- a DELETE there; to fund_master, because a RESTRICT FK would keep a removed fund's row forever and a CASCADE one would erase its history (the current
-- table's RESTRICT FK already guards live decisions).
CREATE TABLE IF NOT EXISTS silver.fund_nav_valid_from_history (
    history_id       bigint       GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    isin             varchar(12)  NOT NULL,
    action           text         NOT NULL CHECK (action IN ('INSERT', 'UPDATE', 'DELETE')),
    state            text         NOT NULL CHECK (state IN ('CUT', 'REVIEW', 'FLAG')),
    basis            text         NOT NULL CHECK (basis IN ('KIID_CLASS_LAUNCH', 'FACTSHEET_CORROBORATED', 'ISIN_VINTAGE_ONLY', 'SOURCE_CONFLICT', 'DATE_DISAGREES',
                                                        'KIID_FACTSHEET_CONFLICT')),
    valid_from       date,
    first_nav        date         NOT NULL,
    documented_date  date,
    kiid_launch_date date,
    vintage_lo       numeric(7,2),
    rule_version     text         NOT NULL,
    evidence         jsonb        NOT NULL DEFAULT '{}'::jsonb,
    decided_at       timestamptz  NOT NULL,        -- the snapshot's decided_at in the current table
    decided_by       text         NOT NULL,
    prior_state      text         CHECK (prior_state IN ('CUT', 'REVIEW', 'FLAG')),
    prior_basis      text         CHECK (prior_basis IN ('KIID_CLASS_LAUNCH', 'FACTSHEET_CORROBORATED', 'ISIN_VINTAGE_ONLY', 'SOURCE_CONFLICT', 'DATE_DISAGREES',
                                                        'KIID_FACTSHEET_CONFLICT')),
    prior_valid_from date,
    prior_rule_version text,
    recorded_at      timestamptz  NOT NULL DEFAULT now(),
    recorded_by      text         NOT NULL,
    CONSTRAINT fund_nav_valid_from_history_cut_has_date CHECK ((state = 'CUT') = (valid_from IS NOT NULL)),
    CONSTRAINT fund_nav_valid_from_history_after_first CHECK (valid_from IS NULL OR valid_from > first_nav),
    CONSTRAINT fund_nav_valid_from_history_conflict_is_review CHECK (basis <> 'KIID_FACTSHEET_CONFLICT' OR state = 'REVIEW'),
    CONSTRAINT fund_nav_valid_from_history_prior_on_update CHECK (
        (action = 'UPDATE') = (prior_state IS NOT NULL) AND (prior_state IS NULL) = (prior_basis IS NULL)
        AND (prior_state IS NULL) = (prior_rule_version IS NULL) AND (prior_valid_from IS NOT NULL) = (prior_state IS NOT DISTINCT FROM 'CUT')
        AND (prior_basis IS DISTINCT FROM 'KIID_FACTSHEET_CONFLICT' OR prior_state = 'REVIEW'))
);
CREATE INDEX IF NOT EXISTS ix_fnvfh_isin ON silver.fund_nav_valid_from_history (isin, recorded_at DESC);
CREATE OR REPLACE VIEW silver.v_fund_nav_monthly_valid AS
    SELECT n.* FROM bronze.fund_nav_monthly n
    LEFT JOIN silver.fund_nav_valid_from v ON v.isin = n.isin AND v.state = 'CUT'
    WHERE v.valid_from IS NULL OR n.date >= v.valid_from;
CREATE OR REPLACE VIEW silver.v_fund_nav_daily_valid AS
    SELECT n.* FROM bronze.fund_nav_daily n
    LEFT JOIN silver.fund_nav_valid_from v ON v.isin = n.isin AND v.state = 'CUT'
    WHERE v.valid_from IS NULL OR n.date >= v.valid_from;
-- DELETE: the writer removes a decision the current rule no longer makes (a derived decision table, never NAV); every removal leaves a history row
GRANT SELECT, INSERT, UPDATE, DELETE ON silver.fund_nav_valid_from TO fondos_app;
GRANT SELECT, INSERT ON silver.fund_nav_valid_from_history TO fondos_app;
REVOKE UPDATE, DELETE, TRUNCATE ON silver.fund_nav_valid_from_history FROM fondos_app;   -- append-only; the schema's default privileges grant them (00_roles_schemas.sql)
GRANT SELECT ON silver.v_fund_nav_monthly_valid, silver.v_fund_nav_daily_valid TO fondos_app;
-- the schema's default privileges (00_roles_schemas.sql) give fondos_app write privileges on every new relation, views included: SELECT only on the views
REVOKE INSERT, UPDATE, DELETE ON silver.v_fund_nav_monthly_valid, silver.v_fund_nav_daily_valid FROM fondos_app;
GRANT SELECT ON silver.fund_nav_valid_from, silver.fund_nav_valid_from_history, silver.v_fund_nav_monthly_valid, silver.v_fund_nav_daily_valid TO superset_ro;
DO $$ BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'fondos_ro') THEN
        EXECUTE 'GRANT SELECT ON silver.fund_nav_valid_from, silver.fund_nav_valid_from_history, silver.v_fund_nav_monthly_valid, silver.v_fund_nav_daily_valid TO fondos_ro';
    END IF;
END $$;
-- END fund_nav_valid_from
