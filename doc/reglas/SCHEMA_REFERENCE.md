# SCHEMA REFERENCE — Base de Datos v22

**Base de datos:** `db/fondos.sqlite`  
**Schema SQL:** `db/schema_fondos.sql`  
**Versión:** v22 (2026-07-05); última revisión de valores: 2026-07-12  
**Propósito:** Referencia rápida de tablas y columnas (sin descripciones largas)

---

## Índice de tablas (machine-verified)

<!-- AUTO:BEGIN schema-reference-tables -->
| Table | Domain |
|-------|--------|
| `fund_master` | P1 |
| `fund_cost_schedule` | P1 |
| `fund_kiid_metadata` | P1 |
| `ingestion_log` | P1 |
| `fund_data_quality_issues` | P1 |
| `fund_families` | P1 |
| `series_macro` | P2 |
| `series_benchmark` | P2 |
| `series_inflation` | P2 |
| `fund_metrics` | P2 |
| `p2_pipeline_log` | P2 |
| `fund_scores` | P3 |
| `portfolio_scenarios` | P3 |
| `portfolio_weights` | P3 |
| `rotation_costs` | P3 |
| `nav_sources` | P2 |
| `fund_benchmarks` | P1 |
| `fund_nav_monthly` | P2 |
| `fund_nav_daily` | P2 |
| `fund_metric_timeseries` | P2 |
| `fund_metric_alerts` | P2 |
| `fund_metric_state` | P2 |
| `fund_cost_corrections` | P1 |
| `audit_statistic` | P1/P2 |
| `audit_finding` | P1/P2 |
<!-- AUTO:END schema-reference-tables -->

---

## Medallion Architecture — Bronze / Silver / Gold

The database follows a logical **Medallion Architecture** matching the physical table structure.
No data migration is required; this section names the layering that already exists.

| Layer | Tables | Description |
|-------|--------|-------------|
| **Bronze** (raw, append-only) | `fund_nav_monthly`, `fund_nav_daily`, `series_macro`, `series_benchmark`, `series_inflation`; `fund_kiid_metadata.Raw_KIID_Text` | Immutable source data. Never transformed in place. |
| **Silver** (validated / normalized) | `fund_master`, `fund_benchmarks`, `fund_cost_schedule`, `fund_families`, `fund_data_quality_issues` | Classified and consistency-checked records; rebuilt each pipeline cycle. |
| **Gold** (calculated indicators) | `fund_metrics`, `fund_metric_timeseries`, `fund_metric_alerts`, `fund_scores`, `portfolio_scenarios`, `portfolio_weights` | Derived outputs; fully recomputable from Bronze+Silver. Each Gold row carries `algorithm_version` (= `CALC_VERSION`) and `batch_id` (per-run id) for audit traceability (v26). |
| **State / control** (cross-cutting) | `fund_metric_state`, `p2_pipeline_log`, `ingestion_log`, `nav_sources` | Pipeline orchestration state; not domain data. |

**Key invariant (P#1 + Gold decoupling):** Gold tables can be truncated and rebuilt from Bronze+Silver
without touching source data. Bump `CALC_VERSION` in `run_pipeline.py` and run with `--force` to
trigger a full Gold recompute. All Gold rows produced by that run share the new `batch_id`.

**OLS cadence state (`fund_metric_state`):** `last_ols_quarter`, `last_ols_nav_count` and
`last_ols_calc_version` gate the macro OLS to a quarterly cadence. The gate is `CALC_VERSION`-aware:
OLS is skipped only when the quarter matches, `last_ols_calc_version = CALC_VERSION` and NAV grew by
fewer than 3 rows (NULL version = stale). A `CALC_VERSION` bump therefore recomputes the macro betas
without `--force`. P2 asserts the three columns at startup (`shared/schema_checks.py`).

---

## TABLA 1: fund_master

**Propósito:** Registro maestro de cada clase de fondo (1 fila = 1 ISIN)  
**Clave primaria:** `ISIN` (TEXT)  
**Total columnas:** 42

### Identificación (4 columnas)

| Columna | Tipo | Constraint |
|---------|------|------------|
| ISIN | TEXT | PRIMARY KEY |
| Fund_Name | TEXT | - |
| Management_Company | TEXT | - |
| Official_Fund_Name | TEXT | NULL = no descubierto (la cabecera del KIID no expone el nombre) |

`Official_Fund_Name` (FND-0246): nombre oficial del subfondo leído de la cabecera del KIID por `proyecto1/core/kiid_official_name.py`
(reglas genéricas, sin nombres de fondos), invariante entre las clases de un mismo fondo. Se escribe con COALESCE (P#1). Es la clave
de familia de clases (`fund_family_builder`) cuando `OFFICIAL_NAME_FAMILY_KEY_ENABLED` esté activo; si es NULL, la clave usa `Fund_Name`.
Migración: `db/migrations/20261024_fund_master_official_fund_name.sql` (la aplica el propietario).

### Clasificación P1 (12 columnas)

| Columna | Tipo | Valores típicos |
|---------|------|-----------------|
| Fund_Nature | TEXT | `Renta Variable` \| `Mixtos` \| `Renta Fija Flexible` \| `Renta Fija Corto Plazo` \| `Monetario` \| `Alternativo` \| `Restantes` \| `Estructurado` |
| Profile | TEXT | `Conservador` \| `Moderado` \| `Agresivo` (SRRI 1-4 / 3-5 / 5-7; ver INTER-3) |
| Type | TEXT | Clasificación interna por naturaleza (ej: `Bolsa Global`, `Renta Fija Europea`) |
| Strategy | TEXT | `Activo` \| `Indexado` \| `Pasivo` |
| Family | TEXT | `Equity Core` \| `Thematic Equity` \| `Fixed Income Flexible` \| `Mixed` \| `Money Market Fund` \| `Absolute Return` \| `Real Assets` \| ... (**EN**, migrado de ES en v20) |
| Style_Profile | TEXT | `Growth` \| `Value` \| `Blend` \| `Income` \| `Low Volatility` \| `Quality` \| `Momentum` \| `Strategic Allocation` \| `Not Applicable` |
| Geography | TEXT | `Global` \| `Europa` \| `EE.UU.` \| `Eurozona` \| `Asia` \| `Japón` \| `China` \| `Emergentes` \| `Norte de África` \| ... (**ES**) |
| Theme | TEXT | `Technology` \| `Healthcare` \| `Climate / Clean Energy` \| `Artificial Intelligence` \| `Gold` \| `Inflation` \| `Megatrends` \| ... (**EN**) |
| Geography_Source | TEXT | `kiid` \| `name` \| `mandate` \| `index` \| `default` \| `unreproduced` \| `wrong_doc`; NULL = sin `Geography` o sin derivar (FND-0441) |
| Is_ESG | INTEGER | `0` \| `1` |
| Exposure_Bias | TEXT | `Long Only` \| `Long/Short` \| `Market Neutral` \| `Net Short` \| `Not Applicable` |
| Benchmark_Type | TEXT | `Reference Index` \| `Target Index` \| `No Benchmark` |
| Subtype | TEXT | `ETF` \| `Index Fund` \| `Autocallable` \| `Global Macro` \| `Long/Short` \| ... |

`Geography_Source` (FND-0441): la señal que reproduce `Geography` (`classify_utils.derive_geography_source`), escrita con el mismo COALESCE que el valor. `default` = `Global` sin
ninguna señal; `unreproduced` = otro valor que ninguna señal reproduce. El informe mensual imprime "not determined" para `default` y `wrong_doc`.
Migración: `db/migrations/20261126_fund_master_geography_source.sql`.

`Credit_Quality_Source` (FND-0402 S4): la evidencia que produjo `Credit_Quality` (`classify_utils.CQ_SOURCES`). Se escribe con el valor, ambos o ninguno: una pasada que escribe
valor sobrescribe la fuente; sin valor, COALESCE conserva los dos. `default` = valor por naturaleza sin confirmar; `factsheet` = nivel de la ficha DB (memoria de la histéresis
y de la retención). Migración: `db/migrations/20261205_fund_master_credit_quality_source.sql` (el propietario, `scripts/mig/fondos/migrate_fund_master_credit_quality_source.py
--apply`); mientras no exista, el código no la nombra (`NORM-022`).

`Asset_Currency_Source` (FND-0483 / FND-0325 S1): la señal que reproduce `Asset_Currency` (`classify_utils.derive_asset_currency_source`), derivada sobre el valor efectivo de la
pasada y escrita con COALESCE, como `Geography_Source`. `kiid` / `name` = la señal que lo da hoy; `unreproduced` = un valor que ninguna señal da ahora; `factsheet` = el
respaldo de la ficha DB (FND-0325 S4, solo cuando la primaria no da nada); `wrong_doc` = el documento no es del fondo. Migración:
`db/migrations/20261208_fund_master_asset_currency_source.sql` (el propietario, `scripts/mig/fondos/migrate_fund_master_source_column.py --column asset_currency_source --apply`);
mientras no exista, el código no la nombra (`NORM-024`).

### Bloques heurísticos (2 columnas)

| Columna | Tipo | Propósito |
|---------|------|-----------|
| Heuristic_Block | TEXT | Nombre del bloque que clasificó (monetarios \| rf_corto \| ...) |
| Heuristic_Core | TEXT | Núcleo de la clasificación (trazabilidad) |

### SRRI y calidad de datos (3 columnas)

| Columna | Tipo | Valores |
|---------|------|---------|
| SRRI | INTEGER | 1-7 |
| SRRI_Quality_Flag | TEXT | HIGH \| MEDIUM_VISUAL \| LOW |
| Data_Quality_Flag | TEXT | OK \| INFERRED \| WARN \| MISSING (v22, FIX-DQ-1, 2026-07-05) — rollup determinista: el máximo de severidad (`shared.config.DATA_QUALITY_SEVERITY`) entre el nivel base derivado de SRRI_Quality_Flag y todos los issues acumulados durante el ciclo para ese ISIN. El detalle por issue vive en `fund_data_quality_issues` (tabla 5), no en esta columna. |

### Divisa y cobertura (3 columnas)

| Columna | Tipo | Nota |
|---------|------|------|
| Fund_Currency | TEXT | EUR \| USD \| GBP \| CHF \| ... |
| Portfolio_Currency | TEXT | (Obsoleto, no usar -- eliminada en v20) |
| Asset_Currency | TEXT | EUR \| USD \| GBP \| JPY \| CHF \| CNH \| ... (v21, 2026-07-05) — divisa de los activos/estrategia del fondo, inferida del nombre; NULL = fondo diversificado sin mandato de divisa única |
| Asset_Currency_Source | TEXT | `kiid` \| `name` \| `factsheet` \| `unreproduced` \| `wrong_doc`; NULL = sin `Asset_Currency` o sin derivar (FND-0483) |
| Hedging_Policy | TEXT | HEDGED \| UNHEDGED \| PARTIALLY_HEDGED |

### Política de inversión (3 columnas)

| Columna | Tipo | Valores |
|---------|------|---------|
| Replication_Method | TEXT | `Physical` \| `Synthetic` \| `Sampling` \| `Active` \| `Not Applicable` |
| Derivatives_Usage | TEXT | `None` \| `Hedging Only` \| `Investment` \| `Both` (MODIFY #12; legacy: `NO`→`None`, `LIMITED`→`Hedging Only`) |
| Benchmark_Declared | TEXT | Nombre del índice/benchmark declarado |

### Costes y condiciones

Unidades: las columnas de coste **no comparten unidad** (FND-0462). `Ongoing_Charge_Recurrent`, `Entry_Fee_Pct` y `Exit_Fee_Pct` van en **RATIO**; `Management_Fee_Pct`, `Entry_Fee_Pct_Max` y `Exit_Fee_Pct_Max` van en **porcentaje**. Compararlas exige convertir una de las dos (×100 o ÷100); los valores almacenados no se convierten.

| Columna | Tipo | Nota |
|---------|------|------|
| Ongoing_Charge_Recurrent | REAL | Gasto corriente **sin costes de transacción**, en **RATIO** (0,0075 = 0,75 %). Lo escribe un único escritor por pase, `cost_scale.resolve_ongoing_charge` (FND-0034): fila de gestión del PRIIPs / OCF del UCITS; nunca el ACI ni el coste de operación |
| Management_Fee_Pct | REAL | Fila de costes de gestión **del KID**, que en PRIIPs es el gasto corriente (= `100 × Ongoing_Charge_Recurrent` en 2.843 de 2.845 fondos activos; la comisión de gestión pura viene de la ficha DB, FND-0476: `MODELO_SEMANTICO.md` §9), en **porcentaje** (1,45 = 1,45 %; universo activo 2026-11-27: mediana 1,45, máximo 4,3), **no en ratio** como `Ongoing_Charge_Recurrent` |
| Accumulation_Policy | TEXT | `Accumulation` \| `Distribution` \| `Mixed` |
| Entry_Fee_Pct | REAL | Comisión de entrada **aplicada**, en **RATIO** (0,05 = 5 %), no en %. Par con `Entry_Fee_Pct_Max` (`shared/fee_state.py`); NULL = sin valor puntual (con techo: condicional) |
| Exit_Fee_Pct | REAL | Comisión de salida **aplicada**, en **RATIO** (0,01 = 1 %). Par con `Exit_Fee_Pct_Max` |
| Entry_Fee_Pct_Max / Exit_Fee_Pct_Max | REAL | Techo que declara el documento, en **porcentaje entero** (5,0 = 5 %; CHECK 0..25). `Entry_Fee_Pct * 100 <= Entry_Fee_Pct_Max` (regla de auditoría `ENTRY_FEE_LE_ITS_MAX`; la salida igual) |
| Fee_Known_Flag / Exit_Fee_Known_Flag | TEXT | Estado de la comisión de entrada / salida: **función de sus dos números**, no un dato almacenado (columna generada tras la migración de Package H; hasta entonces `Fee_Known_Flag` es una columna normal). Punto presente: `ZERO_CONFIRMED` si es 0, si no `EXTRACTED`; punto NULL con techo: `ZERO_CONFIRMED` si es 0, si no `ENTRY_CONDITIONAL` / `EXIT_CONDITIONAL`; ambos NULL: `NOT_FOUND`. `EXIT_INFERRED_ZERO` se retira (la inferencia estructural queda en `Inference_Trace`) |
| SFDR_Article | INTEGER | `6` \| `8` \| `9` \| NULL |
| Recommended_Holding_Period | TEXT | Período de tenencia recomendado (texto libre) |
| Leverage_Used | TEXT | `Yes` \| `No` |
| Liquidity_Profile | TEXT | `Daily` \| `Weekly` \| `Bi-Weekly` \| `Monthly` \| `Not Applicable` (legacy: `T1`→`Daily`) |
| Distribution_Frequency | TEXT | `Annual` \| `Semi-Annual` \| `Quarterly` \| `Monthly` (legacy: `BIANNUAL`→`Semi-Annual`) |

### Fund family (1 columna)

| Columna | Tipo | Constraint |
|---------|------|------------|
| fund_family_id | TEXT | FK → fund_families.family_id |

### Trazabilidad (2 columnas)

| Columna | Tipo | Nota |
|---------|------|------|
| Inference_Trace | TEXT | JSON con decisiones de clasificación |
| Updated_At | TEXT | ISO 8601 timestamp última actualización |

### Atributos v3 — fund_characterizer (columnas v16+)

| Columna | Tipo | Valores |
|---------|------|---------|
| Market_Cap_Focus | TEXT | `Large Cap` \| `Mid Cap` \| `Small Cap` \| `All Cap` \| `Not Applicable` |
| Sector_Focus | TEXT | `Technology & Innovation` \| `Healthcare & Life Sciences` \| `Energy & Resources` \| `Utilities & Environment` \| `Materials & Mining` \| `Financial Services` \| `Consumer` \| `Real Assets` (8 buckets GICS-aligned) |
| Investment_Universe | TEXT | `Global` \| `Regional` \| `Country` \| `Thematic` \| `Sector` \| `Liquidity` (legacy: `Liquidity`→`Global` para Monetario via INTER-13-LIQ) |
| Investment_Focus | TEXT | `Broad` \| `Sector` \| `Thematic` |
| Credit_Quality | TEXT | `Investment Grade` \| `High Yield` \| `Mixed` \| `Not Applicable` |
| Credit_Quality_Source | TEXT | `name` \| `default` \| `regulatory` \| `not_applicable` \| `kiid` \| `factsheet`; NULL = sin `Credit_Quality` o aún no escrita (FND-0402). Par CHECK: `Not Applicable` ⇔ `not_applicable` |
| Duration_Profile | TEXT | `Ultra-Short` \| `Short` \| `Intermediate` \| `Long` \| `Flexible` \| `Not Applicable` |
| MMF_Structure | TEXT | `CNAV` \| `LVNAV` \| `VNAV` \| `Standard MMF` \| `Not Applicable` (MMFR EU 2017/1131) |
| Hedging_Policy | TEXT | `Hedged` \| `Unhedged` \| `Partially Hedged` (legacy: `PARTIAL`→`Partially Hedged`) |
| Asset_Currency | TEXT | ISO-4217 (`EUR`/`USD`/…) \| `MCY` (multi-currency sentinel, PRINCIPIO_10) \| NULL |
| Development_Status | TEXT | `Developed` \| `Emerging` \| `Frontier` \| `Global/Mixed` (MSCI classification) |

### Condiciones de acceso que declara el KID (3 columnas, FND-0475 S3)

Las escribe `proyecto1/harvest/p1_factsheet_sync.py` con `proyecto1/core/kid_access_terms.py`, **nunca `pipeline.py`**. Migración: `scripts/mig/fondos/migrate_fund_master_kid_access_terms.py`.
`Not_Stated` = el texto del KID se leyó y no dice nada (P#10); NULL = nunca evaluado (sin texto).

| Columna | Tipo | Valores |
|---------|------|---------|
| investor_restriction | TEXT | `Institutional Only` \| `Professional Only` \| `Not_Stated` \| NULL. Se **registra e informa, nunca filtra** (`CLASS_ACCESS_RESTRICTION_FILTER_ENABLED` OFF) |
| kid_min_initial | DOUBLE | Mínimo de primera suscripción que declara el KID (≥ 0); NULL salvo que `kid_min_ccy` sea una unidad real |
| kid_min_ccy | TEXT | ISO-4217 \| `SHR` (número de participaciones) \| `Not_Stated` \| NULL |

### Condiciones de salida que declara el KID (3 columnas, FND-0495)

Las escribe `proyecto1/harvest/p1_factsheet_sync.py` (`sync_exit_terms`) con `proyecto1/core/kid_exit_terms.py`, como una unidad: el texto vigente sustituye a las tres.
Migración: `scripts/mig/fondos/migrate_fund_master_kid_exit_terms.py`. Las lee `shared/exit_terms.py` tras `P3_EXIT_TERMS_ENABLED` (ON desde 2026-12-13). `bd` = días hábiles.

| Columna | Tipo | Valores |
|---------|------|---------|
| kid_exit_basis | TEXT | `ELTIF` \| `No_Redemption` (sin reembolso, o solo tras un bloqueo) \| `Stated` (se leyó frecuencia o preaviso) \| `Not_Stated` \| NULL (nunca evaluado) |
| kid_dealing_interval_bd | INTEGER | Mayor intervalo entre fechas de negociación: 1 diario, 5 semanal, 10 cada dos semanas, 21 mensual; NULL = el KID no lo declara |
| kid_redemption_notice_bd | INTEGER | Mayor preaviso de reembolso; NULL = el KID no lo declara. La liquidación (T+n) no cuenta |

### Índices en fund_master

```sql
idx_fm_nature    ON (Fund_Nature)
idx_fm_block     ON (Heuristic_Block)
idx_fm_company   ON (Management_Company)
idx_fm_family    ON (fund_family_id)
```

---

## TABLA 2: fund_kiid_metadata

**Propósito:** Metadatos del documento KIID/DDF de cada fondo  
**Clave primaria:** `(ISIN, KIID_Class)` — Class=1 documento principal  
**Total columnas:** 17

### Clave (2 columnas)

| Columna | Tipo | Constraint |
|---------|------|------------|
| ISIN | TEXT | NOT NULL |
| KIID_Class | INTEGER | NOT NULL, DEFAULT 1 |

### Localización documento (2 columnas)

| Columna | Tipo | Nota |
|---------|------|------|
| KIID_URL | TEXT | URL del PDF KIID |
| KIID_PDF_Hash | TEXT | SHA256 del PDF |

### Estado del ciclo de descarga (1 columna)

| Columna | Tipo | Valores posibles |
|---------|------|------------------|
| KIID_Status | TEXT | CACHED \| OK \| FORCE_REFRESH \| WRONG_DOC \| NOT_FOUND |

**Valores KIID_Status:**
- `CACHED` — Texto en BD, sin descarga HTTP (<1s proceso)
- `OK` — Descarga correcta anterior (igual que CACHED para el pipeline)
- `FORCE_REFRESH` — Re-descarga obligatoria en próximo ciclo
- `WRONG_DOC` — PDF no corresponde al ISIN
- `NOT_FOUND` — URL no responde

### Contenido extraído (4 columnas)

| Columna | Tipo | Nota |
|---------|------|------|
| Language | TEXT | ES \| EN \| FR \| DE \| IT \| NULL (fused OCR) |
| Raw_KIID_Text | TEXT | Texto completo extraído del PDF |
| KIID_Published_Date | TEXT | Fecha de publicación del KIID |
| KIID_Downloaded_At | TEXT | Timestamp descarga (ISO 8601) |

### SRRI (4 columnas)

| Columna | Tipo | Valores |
|---------|------|---------|
| SRRI | INTEGER | 1-7 (valor consolidado) |
| SRRI_Visual | INTEGER | 1-7 (extracción visual) \| NULL |
| SRRI_Textual | INTEGER | 1-7 (extracción textual) \| NULL |
| SRRI_Validation_Status | TEXT | MATCH \| TEXT_ONLY \| VISUAL_ONLY \| CONFLICT \| NOT_AVAILABLE |

**Valores SRRI_Validation_Status:**
- `MATCH` — Visual = Textual (HIGH confidence)
- `TEXT_ONLY` — Solo extracción textual (MEDIUM confidence)
- `VISUAL_ONLY` — Solo extracción visual (MEDIUM_VISUAL confidence)
- `CONFLICT` — Visual ≠ Textual (LOW confidence)
- `NOT_AVAILABLE` — Ni visual ni textual disponible

### Telemetría de proceso (2 columnas, v16)

| Columna | Tipo | Nota |
|---------|------|------|
| Processing_Time_Ms | INTEGER | **ATENCIÓN:** Almacena segundos (no ms) — bug conocido P13 |
| Processing_Breakdown | TEXT | JSON con tiempos por fase |

### Índices en fund_kiid_metadata

```sql
idx_km_status    ON (KIID_Status)
idx_km_srri_val  ON (SRRI_Validation_Status)
idx_km_visual    ON (SRRI_Visual)
```

---

## TABLA 3: ingestion_log

**Propósito:** Registro de eventos del pipeline (errores, avisos, trazas)  
**Clave primaria:** `id` (AUTOINCREMENT)  
**Total columnas:** 6

| Columna | Tipo | Constraint | Nota |
|---------|------|------------|------|
| id | INTEGER | PRIMARY KEY AUTOINCREMENT | - |
| ISIN | TEXT | - | ISIN del fondo afectado |
| step | TEXT | - | Nombre del paso/bloque (ej: "monetarios", "SRRI_extraction") |
| status | TEXT | - | ERROR \| WARNING \| INFO |
| message | TEXT | - | Descripción del evento |
| created_at | TEXT | - | ISO 8601 timestamp |

**IMPORTANTE:** Columnas canónicas son `step` y `status` (no `block`/`level` — nombres históricos obsoletos)

### Índices en ingestion_log

```sql
idx_log_isin     ON (ISIN)
idx_log_status   ON (status)
```

---

## TABLA 4: fund_families

**Propósito:** Agrupación de clases de un mismo fondo  
**Módulo:** `fund_family_builder.py`  
**Clave primaria:** `family_id` (TEXT)  
**Total columnas:** 5

| Columna | Tipo | Nota |
|---------|------|------|
| family_id | TEXT | PRIMARY KEY (ej: FAM_001234) |
| family_name | TEXT | Nombre representativo de la familia |
| Fund_Nature | TEXT | Naturaleza consolidada de la familia |
| n_funds | INTEGER | Número de clases en la familia |
| Updated_At | TEXT | ISO 8601 timestamp |

**Reglas de consistencia:**
- Todas las clases de una familia deben tener la misma `Fund_Nature`
- Si hay inconsistencia, `fund_family_builder.py` aplica reglas de corrección:
  - Regla 1: Mayoría simple
  - Regla 2: SRRI más alto
  - Regla 3: Benchmarks más poblados
  - Regla 4 (v16): Nombre + SRRI para familias 50/50

---

## TABLA 5: fund_data_quality_issues (v22, FIX-DQ-1, 2026-07-05)

**Propósito:** Estado ACTUAL de issues de calidad de datos por fondo — complementa a `ingestion_log`
**Clave primaria:** `id` (AUTOINCREMENT); unicidad lógica por `(ISIN, check_code)`
**Total columnas:** 6

| Columna | Tipo | Constraint | Nota |
|---------|------|------------|------|
| id | INTEGER | PRIMARY KEY AUTOINCREMENT | - |
| ISIN | TEXT | NOT NULL | ISIN del fondo afectado |
| check_code | TEXT | NOT NULL | Código del chequeo (ej. `FUNDCCY_NAME_KIID_MISMATCH`, `HEDGCCY_NO_MISMATCH_INCONSISTENCY`) |
| level | TEXT | NOT NULL | OK \| INFERRED \| WARN \| MISSING — **mismo vocabulario que `fund_master.Data_Quality_Flag`**, NO el de `ingestion_log.status` (son dos vocabularios distintos, ver `shared.config.DATA_QUALITY_SEVERITY`) |
| message | TEXT | - | Descripción del issue |
| detected_at | TEXT | - | ISO 8601 timestamp del ciclo que lo detectó |

**Diferencia clave con `ingestion_log`:** `ingestion_log` es un histórico append-only de TODOS los eventos de TODOS los ciclos (nunca se borra). `fund_data_quality_issues` se **reconstruye por completo en cada ciclo** (`DELETE FROM ... WHERE ISIN=?` seguido de un INSERT por issue activo) — consultar esta tabla responde "¿qué está mal con el fondo X ahora mismo?" sin tener que filtrar el histórico completo ni deducir cuál es el evento más reciente por `(ISIN, step)`.

`fund_master.Data_Quality_Flag` es el rollup rápido para `WHERE Data_Quality_Flag != 'OK'`; esta tabla es el detalle consultable por issue. Ambos se calculan juntos, una sola vez por ISIN, en `_finalize_data_quality_issues()` (`proyecto1/core/pipeline.py`), justo antes de `publish_fund`.

### Índices en fund_data_quality_issues

```sql
idx_dqissues_isin       ON (ISIN)
idx_dqissues_isin_code  ON (ISIN, check_code)  -- UNIQUE
```

---

## TABLA 6: fund_benchmarks (v22, añadida 2026-03-28)

**Propósito:** Benchmark de mercado asociado a cada fondo; señal independiente para
el cluster de consistencia SC-H (`MODELO_SEMANTICO.md` §7 Cluster H).  
**Clave primaria:** `(ISIN, source)`  
**Total columnas:** 8

| Columna | Tipo | Descripción |
|---------|------|-------------|
| ISIN | TEXT | FK → fund_master.ISIN |
| source | TEXT | `MORNINGSTAR` o `KIID` — fuente del benchmark |
| asset_class | TEXT | Asset class canónica del benchmark (`'Equity'`, `'Fixed Income'`, `'Rate'`, `'Mixed'`, `'Money Market'`, `'Commodity'`) |
| benchmark_role | TEXT | `'asset_proxy'` (benchmark de rentabilidad) o `'hurdle_rate'` (referencia de superación — no implica clase de activo) |
| benchmark_name | TEXT | Nombre completo del benchmark (p.ej. `'MSCI World Net Return EUR'`) |
| confidence | TEXT | `HIGH` / `MEDIUM` / `LOW` — calidad de la extracción |
| updated_at | TEXT | ISO 8601 timestamp de la última actualización |
| notes | TEXT | Notas libres (método de extracción, variantes) |

**Prioridad de fuente para SC-H:** `MORNINGSTAR` > `KIID`. El pipeline batch-carga ambas filas y
usa la MORNINGSTAR; si no hay fila MORNINGSTAR para un ISIN, recae en KIID.

**Carga inicial:** `benchmark_loader --mode load` (2026-03-28, fuente: Morningstar SAL API).  
**Actualización incremental:** `benchmark_loader --mode update` — ejecutado en cada ciclo P1
como Paso 0b en `P1_discoverAllFunds.bat` (solo ISINs nuevos sin fila MORNINGSTAR, rápido).  
**Refresh periódico:** `P1_refreshBenchmarks.bat` con argumento `load` — recomendado cada 1-3
meses para mantener los nombres de benchmark actualizados (afecta la tokenización en SC-H2/H3).

**Nota de diseño:** las filas KIID se generan por el clasificador al parsear el KIID del fondo
y son semi-redundantes (misma fuente que el clasificador); los errores que SC-H detecta
típicamente proceden de la fila MORNINGSTAR, que es genuinamente independiente.

---

## TABLA 7: acceso a la clase en el distribuidor (FND-0475)

Decisión: `doc/analisis/P1/ANALISIS_CLASE_ACCESO_MINIMO.md`. Las tres tablas las escribe solo `proyecto1/harvest/p1_factsheet_sync.py` (paso 7 de
`P1_harvestFunds.bat`) desde la ficha mensual de DB (`codSus` `FMDB`); DDL en `db/pg/` entre marcas BEGIN/END, aplicado por el propietario con su migración
(dry run por defecto). Ninguna toca el universo ni `KIID_Status`.

### `silver.fund_distributor_terms` — condiciones por clase y fecha de documento

**Clave primaria:** `(isin, distributor, as_of)` (historia conservada; la vigente = `as_of` más reciente, `shared/class_access.load_latest_terms`).
Migración: `scripts/mig/fondos/migrate_fund_distributor_terms.py`. Lectura BI: `superset_ro` sí.

| Columna | Tipo | Nota |
|---------|------|------|
| isin, distributor | TEXT | `distributor` CHECK `DB` |
| as_of | DATE | Fecha impresa en la línea de título; si no, la de descarga (`as_of_source` = `printed` \| `download`) |
| min_initial / min_ccy | DOUBLE / TEXT | Mínimo de primera suscripción y su unidad (ISO-4217 o `SHR`). **NULL = desconocido** (guion, blanco o conflicto), nunca 0: solo un cero impreso es 0 |
| min_source | TEXT | `own_row` \| `header` \| `conflict` |
| hdr_min / row_min | DOUBLE | Evidencia: el valor de la cabecera y el de la fila propia, tal como se imprimen |
| entry_applied_pct | DOUBLE | Comisión de suscripción que aplica el distribuidor (solo informe) |
| class_code / name_stem | TEXT | Código de clase citado de la fila propia y raíz del nombre del subfondo: la **clave de hermanos** es la raíz de una fila con código citado; la gestora no forma parte de ella; una raíz sin código no enlaza |
| parse_status | TEXT | `ok` \| `min_unknown` \| `empty_text`. Una fila `empty_text` **nunca sustituye** a una fila guardada del mismo ISIN |
| doc_lang, doc_href | TEXT | `EN` \| `ES` (formatos de número y fecha); href del catálogo, literal |
| last_seen_at | TIMESTAMPTZ | Última descarga o re-parseo que vio el documento |

### `bronze.fund_factsheet_text` — almacén de documentos (S1b)

**Clave primaria:** `(isin, distributor, pdf_sha256)`: una fila por **versión** del PDF (direccionada por contenido; un PDF republicado con la misma fecha es
otra fila). Append-only. Migración: `scripts/mig/fondos/migrate_factsheet_document_store.py`. **No** concedida a `superset_ro` (BI fuera de bronze y control).

| Columna | Tipo | Nota |
|---------|------|------|
| as_of | DATE | Fecha impresa, la pone el parseo (NULL: ilegible) |
| downloaded_at | TIMESTAMPTZ | Hora de descarga (la `mtime` del fichero en el backfill) |
| doc_href, doc_lang, page_count | | Href del catálogo literal; `EN` \| `ES`; número de páginas |
| text_fast | JSONB | Texto plano PyMuPDF de **todas** las páginas, `["p0", "p1", ...]` (elige las páginas; de aquí lee `fmdb_fields` las estadísticas, las posiciones y las distribuciones, TABLA 8) |
| text_layout | JSONB | Texto con disposición de pdfplumber de las páginas elegidas, `{"0": ..., "2": ...}` (lo que lee `fmdb_parser`) |
| extractor_version | TEXT | Nuestra versión + la de PyMuPDF + la de pdfplumber (un cambio dispara la comprobación de deriva, `NORM-018`) |
| extracted_at | TIMESTAMPTZ | |

Retención: se conserva todo hasta 1 GB (`scripts/gov/repo/artifact_retention.py` imprime su tamaño; `NORMAS_IMPLEMENTACION.md` §4.10).

### `control.factsheet_sources` — estado de cada ficha (S1b)

**Clave primaria:** `(isin, distributor)`. El patrón de `KIID_Status` y `control.nav_sources`: la actualización se decide desde aquí
(`proyecto1/harvest/factsheet_text.plan_from_state`), nunca desde la fecha de un fichero. **No** concedida a `superset_ro`.

| Columna | Tipo | Nota |
|---------|------|------|
| status | TEXT | `OK` (versión actual extraída y guardada) \| `FORCE_REFRESH` (descargar en la siguiente corrida: ISIN que vuelve, o a mano) \| `EMPTY_TEXT` (la página de cabecera o la de la tabla de clases sin texto legible; la fila de condiciones se conserva) \| `NOT_FOUND` (la última descarga falló; se reintenta en cada corrida) \| `RETIRED` (salió del conjunto objetivo, `--retire-orphans`; su copia se archiva, nunca se borra) |
| doc_href | TEXT | Href del catálogo en la descarga (un cambio fuerza la descarga) |
| pdf_sha256 | CHAR(64) | La versión actual (la nombra en `bronze.fund_factsheet_text`) |
| last_downloaded_at / last_checked_at | TIMESTAMPTZ | La edad de `last_downloaded_at` frente a `FACTSHEET_REFRESH_DAYS` (30) decide la descarga periódica |
| fail_count / fail_reason | INT / TEXT | Fallos consecutivos de descarga; desde 3, aviso `NORM-017`, `repeated_failures` en el informe y la línea `class_access.factsheet_failing` de `class_access_health` |

---

## TABLA 8: otros campos de la ficha DB (FND-0476)

Decisión: `doc/analisis/P1/ANALISIS_CAMPOS_FICHA_DB.md`. Las tres tablas las escribe `p1_factsheet_sync.py` **en la transacción de la fila de condiciones** del mismo
documento y detrás del mismo canario (se retienen juntas), desde el texto guardado (`proyecto1/harvest/fmdb_fields.py`). Clave del documento `(isin, distributor, as_of)` =
la de su fila en `silver.fund_distributor_terms` (FK, `ON DELETE CASCADE`). Migración: `scripts/mig/fondos/migrate_factsheet_fields.py` (dry run por defecto); hasta
que exista, la sincronización escribe solo las condiciones (`NORM-020`); `--reparse-stored` la llena en segundos. Lectura BI: `superset_ro` sí. **Datos de la ficha,
nunca escritos en `fund_master`**: lo que el KIID ya da es solo par de auditoría (M1 por fondo de `proyecto1/core/source_m1.py` y `scripts/audit/p1/factsheet_fields_audit.py`; `NORM-021` retirado). NULL = no impreso o no leído;
un parseo vacío no escribe nada.

### `silver.fund_factsheet_profile` — cabecera, comisiones, patrimonio y estadísticas a 3 años (una fila por documento)

| Columna | Tipo | Nota |
|---------|------|------|
| pdf_sha256, parser_version | TEXT | Linaje: el texto guardado del que se leyó y la versión del parser (`fmdb_fields.PARSER_VERSION`); siempre se actualizan |
| share_type, inception_date, currency | TEXT / DATE / TEXT | `ACCUMULATION` \| `INCOME`, tal como se imprime (par: `Accumulation_Policy`); fecha de lanzamiento (NULL cuando DB imprime su marcador `01/01/1901`, P#10); divisa de la clase (par: `fund_currency`). Las fechas de la cabecera EN están en orden MM/DD/AAAA |
| horizon_years | DOUBLE | Horizonte en años (meses / 12) (par: `Recommended_Holding_Period`) |
| risk_level | SMALLINT | 1-7: el dígito impreso que no es el `3` de la plantilla, si no 3 (par: `SRRI`) |
| db_risk_profile, complexity | TEXT | Perfil de riesgo de DB; `YES` \| `NO` |
| mgmt_fee_pct | DOUBLE | Comisión de gestión **pura** de la clase, % (par: no supera `Management_Fee_Pct`, la fila de costes corrientes del KID) |
| ogc_pct, ogc_date, perf_fee_pct | DOUBLE / DATE / DOUBLE | Gastos corrientes, % y su fecha (par: `100 × Ongoing_Charge_Recurrent`, ±0,20 pp); comisión de éxito, % |
| aum_date, aum_fund_mill / _ccy, aum_class_mill / _ccy | DATE / DOUBLE / TEXT | Patrimonio del fondo y de la clase, millones y su divisa |
| volatility, sharpe, max_dd (+ `_bench`) | DOUBLE | 3 años, fondo y su índice; volatilidad y caída en %. Solo la volatilidad se audita contra P2 (`vol_ann` `rolling_3y`); Sharpe y caída nunca |
| correlation, beta, alpha, te, info_ratio | DOUBLE | Contra el índice; `beta` es un coeficiente (se imprime con `%`) |

Escritura por `COALESCE`: un valor que un parseo posterior no lee nunca borra el guardado (P#1).

### `silver.fund_factsheet_breakdown` — las cinco distribuciones (formato largo)

**Clave primaria:** `(isin, distributor, as_of, section, rank)`. `section`: `asset` \| `geography` \| `sector` \| `credit` \| `currency`; `rank` = orden impreso.
`label_raw` siempre; `label` normalizada (`classify_utils.normalize_factsheet_label`): un código numérico ISO de país se traduce, otro código (crédito `850`, `995`,
`997`, sin leyenda) queda NULL. `weight_pct` tal como se imprime: se muestran como mucho diez filas, **nunca se normaliza a 100**. `data_as_of` = el mes de "Data to".
Una sección solo se sustituye con un parseo que la leyó.

### `silver.fund_factsheet_holding` — las diez mayores posiciones

**Clave primaria:** `(isin, distributor, as_of, rank)`; `name`, `weight_pct`. Solo se guardan cuando los pesos cuadran con el total impreso (±0,05); un parseo sin
posiciones conserva las guardadas.

---

## TABLA 8: salidas del universo (FND-0500)

### `silver.fund_universe_exit` — cuándo y por qué un fondo salió del universo (o volvió)

**Clave primaria:** `exit_id` (identidad); única `(isin, event, event_date)`. **Solo inserción:** `fondos_app` tiene SELECT e INSERT, nunca UPDATE ni DELETE, así que un
fondo que vuelve recibe una fila `RETURN` y conserva su historia de salidas. Migración: `scripts/mig/fondos/migrate_fund_universe_exit.py` (dry run por defecto, la aplica
el propietario). Lectura BI: `superset_ro` sí. Vacía hasta que P1 la escriba; el DRAFT de enero no la lee.

| Columna | Tipo | Nota |
|---------|------|------|
| isin | VARCHAR(12) | |
| event | TEXT | `EXIT` \| `RETURN` |
| event_date | DATE | Día en que cambió la pertenencia (en una salida pasada reconstruida, la fecha del último NAV) |
| last_nav_date | DATE | Último NAV que tenía el fondo entonces; NULL = ninguno cargado |
| reason | TEXT | Lista cerrada del propietario (2026-12-15): `NAV_QUARANTINE` \| `REMOVED_FROM_MASTER` \| `WRONG_DOC` \| `MERGED` \| `LIQUIDATED` \| `UNKNOWN`. Obligatoria en `EXIT` (UNKNOWN vale; nunca se adivina), NULL en `RETURN` |
| evidence_source | TEXT | Dónde se leyó el motivo; `backfill` en una salida pasada |
| backfilled | BOOLEAN | Salida pasada fechada a posteriori, no vista cuando ocurrió |
| recorded_at | TIMESTAMPTZ | Cuándo se escribió la fila |

---

## TABLA 8: validez del NAV por clase (FND-0517)

### `silver.fund_nav_valid_from` — desde qué fecha el NAV de una clase es suyo (FND-0517)

**Clave primaria:** `isin` (FK a `silver.fund_master (isin)`, `ON DELETE RESTRICT`: no se borra un fondo con decisión registrada). Una fila por clase con decisión; sin fila, la serie bronze vale entera.
**Permisos:** `fondos_app` tiene `SELECT` / `INSERT` / `UPDATE` / `DELETE` sobre la tabla y **solo `SELECT`** sobre las dos vistas (los privilegios de escritura que darían los
privilegios por defecto del esquema se revocan explícitamente y la migración comprueba que no queda ninguno). Cada cambio de la tabla deja una fila en
`silver.fund_nav_valid_from_history`, en la misma transacción (S3).
Migración: `scripts/mig/fondos/migrate_nav_valid_from.py` (dry run por defecto). Escribe el paso P1 de S3 (`shared/nav_valid.decide`). Lectura BI: `superset_ro` sí.
El NAV de bronze nunca se borra ni se modifica: las vistas `silver.v_fund_nav_monthly_valid` / `silver.v_fund_nav_daily_valid` aplican las filas `CUT`
(`n.date >= valid_from`); con la tabla vacía devuelven todas las filas de bronze. Las leen los lectores de métricas vía `shared/nav_valid.nav_relation`
solo con `NAV_VALID_FROM_ENABLED`. Las vistas son `SELECT n.*`: su lista de columnas se fija al crearlas (una columna nueva de bronze exige recrearlas).

| Columna | Tipo | Nota |
|---------|------|------|
| isin | VARCHAR(12) | |
| state | TEXT | `CUT` \| `REVIEW` \| `FLAG`. Solo `CUT` recorta; `REVIEW` y `FLAG` nunca |
| basis | TEXT | `KIID_CLASS_LAUNCH` \| `FACTSHEET_CORROBORATED` \| `ISIN_VINTAGE_ONLY` \| `SOURCE_CONFLICT` \| `DATE_DISAGREES` \| `KIID_FACTSHEET_CONFLICT`. `KIID_FACTSHEET_CONFLICT` (la fecha de lanzamiento de la clase en el KIID es posterior al primer NAV mientras la fecha de la ficha coincide con él) es **solo `REVIEW`**: un CHECK lo impone y no recorta nada |
| valid_from | DATE | Primera fecha de NAV propia de la clase; obligatoria si y solo si `CUT`, y posterior a `first_nav` |
| first_nav | DATE | Primer NAV mensual en el momento de la decisión |
| documented_date | DATE | Fecha de lanzamiento de la ficha DB (`fund_factsheet_profile.inception_date`) |
| kiid_launch_date | DATE | Fecha de lanzamiento de la clase en el KIID (`proyecto1/core/kiid_class_launch.py`; mes o año = su primer día) |
| vintage_lo | NUMERIC(7,2) | Borde inferior de la antigüedad del ISIN (`shared/isin_vintage.py`), año decimal; solo LU |
| rule_version | TEXT | `shared/nav_valid.RULE_VERSION` |
| evidence | JSONB | Evidencia de la decisión (desfase en días, margen de antigüedad, ...) |
| decided_at / decided_by | TIMESTAMPTZ / TEXT | Cuándo y qué proceso decidió |

### `silver.fund_nav_valid_from_history` — historia de las decisiones de validez del NAV (FND-0517)

**Solo se añade** (el patrón de `silver.fund_universe_exit`, FND-0500): una fila por cada `INSERT`, `UPDATE` o `DELETE` que el escritor hace en `silver.fund_nav_valid_from`,
en la misma transacción. **Clave primaria:** `history_id` (`BIGINT GENERATED ALWAYS AS IDENTITY`). **Sin FK**: ni a la tabla actual (la historia sobrevive a un `DELETE` allí)
ni a `fund_master` (un FK `RESTRICT` retendría para siempre la fila de un fondo retirado y uno `CASCADE` borraría su historia; el FK `RESTRICT` de la tabla actual ya protege las decisiones vivas).
**Permisos:** `fondos_app` solo `SELECT` e `INSERT`; `UPDATE`, `DELETE` y `TRUNCATE` revocados explícitamente (los darían los privilegios por defecto del esquema) y comprobados por la migración.
Lectura BI: `superset_ro` y `fondos_ro` `SELECT`.

| Columna | Tipo | Nota |
|---------|------|------|
| history_id | BIGINT | Identidad |
| isin | VARCHAR(12) | Sin FK |
| action | TEXT | `INSERT` \| `UPDATE` \| `DELETE` |
| state, basis, valid_from, first_nav, documented_date, kiid_launch_date, vintage_lo, rule_version, evidence, decided_at, decided_by | | Copia completa de la decisión: la escrita (`INSERT` / `UPDATE`) o la retirada (`DELETE`); mismos CHECK que la tabla actual (incluido `KIID_FACTSHEET_CONFLICT` solo `REVIEW`) |
| prior_state / prior_basis / prior_valid_from / prior_rule_version | TEXT / TEXT / DATE / TEXT | La decisión reemplazada; presentes si y solo si `action = 'UPDATE'` (`prior_valid_from` presente si y solo si la anterior era `CUT`; una `prior_basis` `KIID_FACTSHEET_CONFLICT` exige `prior_state` `REVIEW`; la CHECK de coherencia nunca evalúa a NULL, así que no deja pasar una fila incoherente) |
| recorded_at / recorded_by | TIMESTAMPTZ / TEXT | Cuándo y qué proceso escribió la fila de historia |

## RELACIONES ENTRE TABLAS

```
fund_master (ISIN)
    ├─→ fund_kiid_metadata (ISIN, KIID_Class)
    ├─→ ingestion_log (ISIN)
    ├─→ fund_data_quality_issues (ISIN)
    ├─→ fund_benchmarks (ISIN)          [1:N por source]
    └─→ fund_families (fund_family_id)

fund_kiid_metadata
    └─→ fund_master (ISIN)

fund_families (family_id)
    └─→ fund_master (fund_family_id) [1:N]
```

---

## QUERIES DE VERIFICACIÓN RÁPIDA

### Verificar columnas v16 presentes
```sql
SELECT name FROM pragma_table_info('fund_master')
WHERE name IN ('Market_Cap_Focus','Sector_Focus','Currency_Hedged','Investment_Universe');
-- Debe devolver 4 filas
```

### Contar fondos por naturaleza
```sql
SELECT Fund_Nature, COUNT(*) AS n
FROM fund_master
GROUP BY Fund_Nature
ORDER BY n DESC;
```

### Verificar integridad ISIN (fund_master ↔ fund_kiid_metadata)
```sql
SELECT COUNT(*) AS orphan_kiid
FROM fund_kiid_metadata km
LEFT JOIN fund_master fm ON km.ISIN = fm.ISIN
WHERE fm.ISIN IS NULL;
-- Debe devolver 0
```

### Fondos sin familia asignada
```sql
SELECT COUNT(*) AS sin_familia
FROM fund_master
WHERE fund_family_id IS NULL;
```

### Distribución SRRI_Validation_Status
```sql
SELECT SRRI_Validation_Status, COUNT(*) AS n
FROM fund_kiid_metadata
WHERE KIID_Class = 1
GROUP BY SRRI_Validation_Status
ORDER BY n DESC;
```

---

---

## TABLAS P2 — Métricas cuantitativas

### TABLA P2-1: fund_nav_monthly

**Propósito:** Series mensuales de NAV por ISIN — último NAV de cada mes (fuente: Morningstar)  
**Clave primaria:** `(ISIN, Date)`  
**Módulo productor:** `proyecto2/src/discovery/nav_discovery.py`  
**Nota v24:** incorporada al schema canónico `schema_fondos.sql` (antes se creaba fuera).

| Columna | Tipo | Nota |
|---------|------|------|
| ISIN | TEXT PK | FK → fund_master |
| Date | DATE PK | Último día del mes |
| NAV | REAL | Valor liquidativo (total return index) |
| NAV_Currency | TEXT | Divisa (ej. EUR) |
| NAV_Type | TEXT | `NAV` por defecto |
| Is_Estimated | INTEGER | 0=real, 1=estimado |
| Data_Source | TEXT | `MORNINGSTAR` |
| Ingested_At | TIMESTAMP | Timestamp de ingesta |

### TABLA P2-1b: fund_nav_daily  *(NUEVA v24)*

**Propósito:** Serie diaria de NAV por ISIN, antes del resample a mensual. Usada para métricas de
horizonte corto (`rolling_1m`, `rolling_3m`, `rolling_6m`) con corrección de iliquidez
(AC-adjusted volatility). Métricas escritas con `metric_version='d1'` en `fund_metrics`.  
**Clave primaria:** `(ISIN, Date)`  
**Módulo productor:** `proyecto2/src/discovery/nav_discovery.py`  
**Módulo calculador:** `proyecto2/src/calculations/short_horizon.py`

| Columna | Tipo | Nota |
|---------|------|------|
| ISIN | TEXT PK | FK → fund_master |
| Date | DATE PK | Fecha de sesión |
| NAV | REAL | Valor liquidativo diario (total return index) |
| NAV_Currency | TEXT | Divisa |
| NAV_Type | TEXT | `TOTAL_RETURN_IDX` |
| Is_Estimated | INTEGER | 0=real, 1=estimado |
| Data_Source | TEXT | `MORNINGSTAR` |
| Ingested_At | TIMESTAMP | Timestamp de ingesta |

**Volumen esperado:** ~6–12M filas (~3,200 fondos × ~10 años × ~252 días/año).  
**Nota operacional:** backfill mediante `--mode load` en `nav_discovery.py` (proceso largo, ejecutar
off-peak). SQLite WAL + commit-por-lote evitan bloqueos concurrentes.

### TABLA P2-2: nav_sources

**Propósito:** Resultado del proceso de descubrimiento de fuentes NAV por ISIN  
**Clave primaria:** `ISIN`  
**Módulo:** `proyecto2/src/discovery/nav_discovery.py`

| Columna | Tipo | Valores / Nota |
|---------|------|----------------|
| isin | TEXT | PRIMARY KEY; FK → fund_master |
| source | TEXT | `MORNINGSTAR` \| `CNMV` \| `NOT_FOUND` |
| source_id | TEXT | ID interno: Morningstar ej. 'F0GBR04S23'; CNMV: código registro |
| first_nav_date | DATE | Fecha más antigua disponible en la fuente |
| last_nav_date | DATE | Fecha más reciente disponible |
| nav_count | INTEGER | Nº de NAV disponibles en la fuente |
| discovered_at | DATE | Fecha de primer descubrimiento |
| last_checked | DATE | Fecha de última verificación |
| status | TEXT | `OK` \| `NOT_FOUND` \| `ERROR` |
| data_status | TEXT | **v25 — máquina de estados NAV** (análoga a `KIID_Status` en P1): `OK` (normal) \| `FORCE_REFRESH` (re-descarga completa desde Morningstar) \| `RECALCULATE_MONTHLY` (resamplear diario→mensual sin red) \| `RECALCULATE_METRICS` (recalcular métricas P2 sin tocar NAV) \| `PENDING` (descubierto, aún no cargado). El pipeline consume y resetea el flag a `OK` tras cada operación. |

### TABLA P2-3: series_macro

**Propósito:** Indicadores macroeconómicos de contexto (BCE SDW, Eurostat, INE, Fed FRED)  
**Clave primaria:** `(date, indicator, geography)`

| Columna | Tipo | Valores / Nota |
|---------|------|----------------|
| date | DATE | Fecha del dato (mensual) |
| indicator | TEXT | Código normalizado — ver catálogo en `schema_fondos.sql` (`ipc_index`, `rate_policy`, `oil_wti`, `dxy`, `spread_hy`, `vix`, `term_spread`, `m2_yoy`, etc.) |
| geography | TEXT | `ES` \| `EU` \| `US` \| `JP` \| `CN` \| `GLOBAL` |
| value | REAL | Valor del indicador |
| unit | TEXT | `ratio` \| `index` \| `pct` \| `usd_bn` |
| source | TEXT | `BCE` \| `EUROSTAT` \| `INE` \| `FRED` \| `IMF` \| `CALC` |
| load_ts | TIMESTAMP | Timestamp de carga |

**Índices:** `idx_macro_indicator ON (indicator, geography)`, `idx_macro_date ON (date)`

### TABLA P2-3b: fund_metric_timeseries

**Propósito:** Series rolling de las 5 métricas curadas (`vol_ann`, `max_dd`, `return_ann`, `sharpe`,
`sortino`) por fondo/ventana/fecha. Particionada `PARTITION BY LIST (metric)`. Pivotada: la variante
nominal y la deflactada por IPC comparten fila en lugar de vivir en filas separadas por `real_flag`
(diseño previo, retirado — ver `gold.v_fund_metric_timeseries_long` para la forma larga, usada por
Superset y la auditoría estadística).
**Clave primaria:** `(isin, metric, window_label, date)`

| Columna | Tipo | Valores / Nota |
|---------|------|----------------|
| isin | TEXT | FK → fund_master |
| metric | TEXT | `vol_ann` \| `max_dd` \| `return_ann` \| `sharpe` \| `sortino` |
| window_label | TEXT | `rolling_1m` \| `rolling_3m` \| `rolling_6m` \| `rolling_1y` \| `rolling_2y` \| `rolling_3y` \| `rolling_5y` \| `rolling_10y` |
| date | DATE | Fecha de cálculo (fin de ventana) |
| value_nominal | REAL | Valor nominal |
| value_real | REAL | Valor deflactado por IPC; NULL si `has_real=false` (no calculado) o si el resultado fue NaN |
| has_real | BOOLEAN | Distingue "sin fila real" (`false`) de "fila real con valor NULL" (`true`, NaN) — hace el pivote sin pérdida |
| source_rows | INTEGER | Nº de NAV usados en el cálculo |
| algorithm_version | TEXT | `CALC_VERSION` del último run que modificó cualquiera de los dos lados |
| batch_id | TEXT | Id del run P2 que hizo la última escritura |

### TABLA P2-4: fund_metrics

**Propósito:** Todas las métricas calculadas por fondo (una fila por combinación métrica/horizonte)  
**Clave primaria:** `(isin, metric, horizon, real_flag, metric_version)`

| Columna | Tipo | Valores / Nota |
|---------|------|----------------|
| isin | TEXT | FK → fund_master |
| metric | TEXT | Nombre canónico — ver catálogo completo en `schema_fondos.sql` (`return_ann`, `sharpe`, `max_drawdown`, `beta_rate_eu`, `macro_r2`, `return_ann_expansion`, etc.) |
| horizon | TEXT | `since_inception` \| `rolling_10y` \| `rolling_5y` \| `rolling_3y` \| `rolling_1y` \| `ytd` \| `trailing_12m_closed` (FND-0492: `return_cum` between two closed month-ends 12 months apart, report only) \| `trailing_1m_closed` \| `trailing_3m_closed` \| `trailing_6m_closed` (the same over 1 / 3 / 6 months, with `TRAILING_WINDOW_CLOSED_MONTH_ENABLED`) \| `crisis_2008` \| `crisis_2011` \| `crisis_2020` \| `crisis_2022` |
| value | REAL | Valor de la métrica. NULL = no calculable; nunca 0 ni otro valor por defecto (dominio, muestra mínima y significado del NULL de cada métrica: `shared/p2_dq_gate.py`, `REGISTRY`). `srri_nav`: 1-7 o NULL |
| real_flag | INTEGER | `0` = nominal; `1` = deflactado por IPC |
| calculation_date | DATE | Fecha del cálculo |
| metric_version | TEXT | Versión del algoritmo (default `v1`) |
| benchmark_id | TEXT | NULL si métrica absoluta |
| source_rows | INTEGER | Nº de NAV usados en el cálculo |

### TABLA P2-5: p2_pipeline_log

**Propósito:** Trazabilidad operativa por ejecución del pipeline de cálculo P2  
**Clave primaria:** `id` (AUTOINCREMENT)

| Columna | Tipo | Valores |
|---------|------|---------|
| id | INTEGER | PRIMARY KEY AUTOINCREMENT |
| isin | TEXT | ISIN procesado |
| step | TEXT | `NAV_LOAD` \| `DEFLATE` \| `CALC_METRICS` \| `WRITE` |
| status | TEXT | `OK` \| `WARN` \| `ERROR` \| `SKIP` |
| horizon | TEXT | Horizonte de cálculo |
| metric_version | TEXT | Versión de la métrica |
| message | TEXT | Descripción del evento |
| created_at | TIMESTAMP | Timestamp |

---

## TABLAS P3 — Scoring y cartera

### TABLA P3-1: fund_scores

**Propósito:** Scoring compuesto pre-selección por bloque de cartera  
**Clave primaria:** `(isin, block, score_version)`

| Columna | Tipo | Valores / Nota |
|---------|------|----------------|
| isin | TEXT | FK → fund_master |
| block | TEXT | Sub-cartera: `Defensiva` \| `Equilibrada` \| `Dinámica` (o equivalente por naturaleza) |
| score_version | TEXT | Versión del algoritmo de scoring (default `v1`) |
| score_total | REAL | Score compuesto final |
| score_detail | TEXT | JSON con desglose por componente |
| eligible | INTEGER | `0` = no supera hard filters; `1` = supera hard filters |
| calculated_at | DATE | Fecha del cálculo |
| notes | TEXT | Observaciones opcionales |

### TABLA P3-2: portfolio_scenarios

**Propósito:** Escenarios de cartera construidos en P3  
**Clave primaria:** `scenario_id`

| Columna | Tipo | Valores / Nota |
|---------|------|----------------|
| scenario_id | TEXT | Ej. `'defensiva_2026Q1'` |
| profile | TEXT | `Defensiva` \| `Equilibrada` \| `Crecimiento` |
| macro_regime | TEXT | Régimen macro activo: `Expansion` \| `Recalentamiento` \| `Recalentamiento_Tardio` \| `Estanflacion` \| `Contraccion` \| `Shock_Energetico` \| `Crisis_Financiera` |
| created_at | DATE | Fecha de creación del escenario |
| notes | TEXT | Observaciones opcionales |

### TABLA P3-3: portfolio_weights

**Propósito:** Pesos por fondo en cada escenario de cartera  
**Clave primaria:** `(scenario_id, isin)`

| Columna | Tipo | Valores / Nota |
|---------|------|----------------|
| scenario_id | TEXT | FK → portfolio_scenarios |
| isin | TEXT | FK → fund_master |
| block | TEXT | Sub-cartera a la que pertenece el fondo en este escenario |
| weight | REAL | Peso en cartera [0, 1]; constraints: max 20% por fondo, max 30% por gestora, min 3% |
| role | TEXT | Descripción del rol en cartera (opcional) |
| notes | TEXT | Observaciones opcionales |

---

## NOTAS CRÍTICAS

### COALESCE en fund_writer.py

Columnas con COALESCE (preservan valor anterior si nuevo es NULL):
- `Raw_KIID_Text`
- `KIID_Downloaded_At`
- `SRRI_Textual`
- `Language`
- Todas las columnas extraídas del KIID

Columnas SIN COALESCE (sobreescriben siempre):
- `KIID_Status` (pero con lógica: nuevo=CACHED preserva previo si era OK)
- `SRRI_Visual` (regenerado cada ciclo)

### Bugs conocidos

| ID | Columna | Descripción | Estado |
|----|---------|-------------|--------|
| P13 | Processing_Time_Ms | Almacena segundos, no milisegundos | Pendiente renombrar |
| - | KIID_Downloaded_At | 478 fondos con NULL (herencia bug previo) | Autosanante con próximas descargas |

---

---

## NOTAS DE EVOLUCIÓN DE SCHEMA

| Versión | Fecha | Cambio principal |
|---------|-------|-----------------|
| v16 | 2026-03-31 | Añade columnas v3: Market_Cap_Focus, Sector_Focus, Currency_Hedged, Investment_Universe |
| v17 | ~2026-04 | Adds telemetría (Processing_Time_Ms, Processing_Breakdown) |
| v20 | ~2026-05 | Family migrada a inglés (RV Núcleo→Equity Core, etc.); Schema MODIFY #12: Derivatives_Usage binary→purpose-based |
| v21 | 2026-07-05 | Añade Asset_Currency; elimina Portfolio_Currency |
| v22 | 2026-07-05 | Añade fund_data_quality_issues; Data_Quality_Flag rollup determinista |
| (sin cambio de versión) | 2026-10-24 | Añade `fund_master.official_fund_name` (nullable; FND-0246), migración puntual del propietario |

---

**FIN SCHEMA REFERENCE**

*Última actualización: 2026-07-12*  
*Schema version: v22 (2026-07-05)*
