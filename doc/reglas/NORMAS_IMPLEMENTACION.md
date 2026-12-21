# NORMAS DE IMPLEMENTACIÓN — Proyecto 1

**Propósito:** Estándares operativos de implementación y tiempo de ejecución para los módulos de P1.  
Responde a «¿cómo desarrollar, probar y registrar?».  
**Dominio:** Proceso previo · Logging · Convenciones DQ · Guía de clasificadores · Catálogo de regresiones  
**Lectura obligatoria** junto con `RESTRICCIONES_ARQUITECTURA.md` antes de modificar código P1.

---

## §1. Proceso previo a la codificación

Para cualquier BL que implique modificación de un atributo persistido o regla INTER,
**antes de escribir código** verificar:

- [ ] ¿Cuál es la distribución actual del atributo en BD? (query SQL + `value_counts`)
- [ ] ¿Cuántos fondos están afectados por el defecto? (query SQL exacta)
- [ ] ¿Cuál es la causa raíz, no el síntoma? (Principio #2 — `PRINCIPIOS_DISENO.md`)
- [ ] ¿Qué módulos emiten ese atributo? (`grep` en todos los `.py`)
- [ ] ¿Hay COALESCE sobre ese atributo en `fund_writer`?

Si alguna respuesta es "no sé", completar el diagnóstico antes de codificar.

---

## §2. Minimización de cambios

Preferir parches quirúrgicos (`str_replace`) sobre regeneración completa de archivos.
Cada cambio debe:

- Modificar las mínimas líneas posibles.
- Incluir referencia al BL-XX en el comentario del cambio.
- Preservar el resto del módulo intacto.

**Razón:** la regeneración completa es la principal causa de pérdida de imports auxiliares,
renumeración de líneas que rompe documentación, reescritura de regex con escape errors, y
tokens consumidos innecesariamente.

---

## §3. Guía de implementación: clasificadores e INTER rules

### §3.1 Para funciones `classify_fund` en cada bloque

1. Al asignar `Investment_Focus='Sector'`, establecer simultáneamente `Sector_Focus` usando
   la tabla de mapeo canónica en `MODELO_SEMANTICO.md` §5.
2. Al asignar `Investment_Focus='Thematic'`, no establecer `Sector_Focus`.
3. Cuando `Theme` es `'Inflation'` o `'Megatrends'`, usar siempre `Investment_Focus='Thematic'`.
4. Cuando `Family='Thematic Equity'`, nunca usar `Investment_Focus='Broad'`.

### §3.2 Para reglas INTER en `validate_all_semantic_consistency` (`classify_utils.py`)

- Reglas **auto-corregibles** (SC-B1, SC-B2, SC-B5, SC-B6, SC-D1, SC-D2, SC-E1, SC-F1, SC-F2):
  implementar como INTER rules que pueblan `corrected_record`.
- Reglas **no auto-corregibles** (SC-A1, SC-B3, SC-B4, SC-E2, SC-E3, SC-F3, SC-F4): emitir
  entrada DQ WARN sin modificar el registro.
- Prioridad de implementación: SC-B1/B2 (Inflation/Megatrends) → SC-B5 (Sector_Focus nulo en
  Thematic) → SC-B6 (Theme↔Sector_Focus alignment) → SC-C1/C2.

### §3.3 Qué NO hacer

No añadir reglas INTER ad-hoc para casos individuales de fondos. Cada regla debe derivarse del
modelo semántico (`MODELO_SEMANTICO.md`) y aplicarse genéricamente a todos los fondos.
Una regla que solo dispara para 1 fondo es o bien un bug de clasificador (corregir en el
clasificador) o un caso de wrong-KIID (corregir via `FORCE_REFRESH`).

---

## §4. Normativa de logging (v2 — vigente desde 30-abr-2026)

Esta sección surge del ciclo del 30-abr-2026, donde los warnings añadidos visibilizaron tres
bugs ocultos (Theme='Inflación', logging duplicado, regresión Fund_Nature=NULL) que hubieran
contaminado P3 silenciosamente.

### §4.1 Criterios obligatorios de emisión de log

Todo evento que cumpla CUALQUIERA de los siguientes criterios DEBE emitir log:

a) Una regla INTER detecta inconsistencia y aplica autocorrección.  
b) Una regla INTER detecta inconsistencia y NO puede corregir (residual con DQ=WARN).  
c) Un valor cae en autocorrección por defecto (fallback heurístico).  
d) Una decisión de clasificación se toma con confianza < umbral (≤3 atributos).  
e) Una validación de catálogo (`ALLOWED_VALUES_BY_COLUMN`) falla.  
f) Un atributo NOT NULL del schema recibe valor None tras procesamiento.  
g) Una operación de extracción (parser) devuelve None donde se esperaba valor.  
h) Un bloque clasificador retorna sin asignar Fund_Nature, Profile, Type, Strategy o Family.  
i) El UPSERT usa COALESCE preservando valor BD distinto al record entrante (cambio silente).

### §4.2 Niveles de severidad — convención obligatoria

| Nivel   | Cuándo se emite                                       | Acción del pipeline                                  |
|---------|-------------------------------------------------------|------------------------------------------------------|
| ERROR   | Datos críticos faltantes; el fondo no se persiste     | Logear; fondo queda con su estado anterior en BD     |
| WARNING | Inconsistencia detectada Y autocorregida; o residual  | Logear; persistir con valor corregido o flag DQ=WARN |
| INFO    | Inferencia exitosa por fallback; trazabilidad         | Logear; persistir con valor inferido                 |
| DEBUG   | Diagnóstico interno, no visible en producción         | Configurable por nivel                               |

**Criterio rápido:**
- ¿El fondo se persiste con datos coherentes? → WARNING (más DQ=WARN si aplica).
- ¿El fondo NO puede persistirse? → ERROR.
- ¿Incidencia informativa (fallback exitoso)? → INFO.

**Token canónico en `ingestion_log.status` (2026-07-19):**  
El valor de la columna `status` en `ingestion_log` para severidad WARNING es **`"WARN"`** (4 letras),
no `"WARNING"`. El RESUMEN al final de cada ciclo agrupa por `status` — emitir `"WARNING"` en lugar
de `"WARN"` produce un cubo independiente y rompe la agregación. Los tres sitios en `pipeline.py`
y `classify_utils.py` que emitían `"WARNING"` fueron normalizados a `"WARN"` en la sesión 19
(FIX-LOG-WARN-NORM, 2026-07-19). La tabla `fund_data_quality_issues.level` sigue usando `"WARN"` sin cambio.

### §4.3 Convención de tags

**Formato obligatorio** para reglas INTER documentadas en backlog:

```
[BL-XX] ISIN mensaje
```

**Ejemplos válidos:**
```
[BL-44] LU1133289592 Nature_efectivo=Monetario incompatible con SRRI_efectivo=3 → Restantes
[BL-62] LU0907915168 Family=Mixtos Type=Allocation inferidos léxicamente tras BL-44 → Restantes
[BL-44] LU0907915598 sin patrón léxico identificable; Family/Type=NULL; Data_Quality_Flag=WARN
```

**Para fallbacks sin BL específico:** prefijo descriptivo entre corchetes.
```
[NORM-Profile-SRRI] LU0907915168 Profile=Conservador SRRI=5 → Dinámico
[NORM-Theme-Default] LU0123456789 Theme no detectado en KIID → Core/General
```

**Para errores estructurales:** prefijo ERROR-CATEGORÍA.
```
[ERROR-NotNull] LU0171298564 Fund_Nature=None tras BL-62 fallback → INSERT rechazado
[ERROR-Persistence] LU2267099674 UPSERT failed: foreign key constraint
```

Tags sin guion (`[BL44]`, `[BL62]`) están desestimados.

### §4.4 Reglas anti-duplicación

**a)** Las funciones de validación master DEBEN ser puras (sin logging interno); el logging
   vive exclusivamente en el wrapper que las invoca.  
**b)** Si una regla puede dispararse desde múltiples puntos del pipeline, DEBE invocarse
   desde un único punto canónico (R-1 en `RESTRICCIONES_ARQUITECTURA.md`).  
**c)** Cualquier evento debe loguearse exactamente una vez por incidencia.  
**d)** Si una función puede invocarse desde múltiples wrappers que también logueen,
   ELLA debe ser pura; los wrappers son los responsables.

### §4.5 Resumen de ciclo obligatorio

Al final de cada ciclo, el pipeline DEBE emitir un resumen agregado por tag:

```
--- RESUMEN DE INCIDENCIAS DEL CICLO ---
[WARN] BL44_NATURE_SRRI_R4: N fondos
[INFO] BL47_SFDR_DEFAULT: N fondos
...
---
```

### §4.6 Métricas de monitorización (control SQL)

Cada regla INTER documentada en backlog DEBE tener:

a) **Control SQL "antes del fix"** — qué retorna en estado defectuoso.  
b) **Control SQL "después del fix esperado"** — qué retorna tras corrección.  
c) **Tag de log distintivo** para cuantificar disparos por ciclo.

Sin estos tres elementos, no se debe abrir un BL en backlog.

### §4.7 Cobertura mínima por módulo

| Módulo                    | Log mínimo obligatorio                                              |
|---------------------------|---------------------------------------------------------------------|
| `pipeline.py`             | Inicio/fin de bloque, BL disparos universales, resumen de ciclo     |
| `classify_utils.py`       | `apply_semantic_validation` (warnings), inferencias por fallback    |
| `fund_writer.py`        | UPSERT con flags forzados, normalizaciones EN→ES aplicadas          |
| `kiid_parser.py`          | Atributos NO detectados con patrones esperados (señal de regresión) |
| `fund_characterizer.py`   | Atributos enriquecidos por fallback (no por extracción directa)     |
| `benchmark_normalizer.py` | Benchmarks no reconocidos (señal de catálogo obsoleto)              |
| `fund_family_builder.py`  | Familias inconsistentes (Nature mixta), correcciones aplicadas      |
| `srri_v4_geometric.py`    | Detecciones VISUAL_ONLY donde el textual también está poblado       |
| `blocks/*.py`             | Clasificaciones con SRRI=None (Capa 3 fallback no funcional)        |
| `blocks/restantes.py`     | Detección por capa (cuál de las 3 disparó); confianza baja          |

### §4.8 Implementación incremental — orden de despliegue

**Ola 1** (Sprint A.1.b — completado): `pipeline.py`, `classify_utils.py`, `fund_writer.py`, `restantes.py`.  
**Ola 2** (Sprint A.2): `monetarios.py`, `rf_corto.py`, `rf_flexible.py`, `renta_variable.py`, `mixtos.py`, `alternativos.py`.  
**Ola 3** (Sprint A.3): `kiid_parser.py`, `benchmark_normalizer.py`, `srri_v4_geometric.py`, `fund_characterizer.py`.

---

### §4.9 Enrutado de logs (destino único)

Todo log se escribe en el `log/` de su proyecto o contexto; el registro canónico es `LOG_DIRS` en `shared/config.py`
(`get_log_dir(contexto)` crea el directorio bajo demanda; contexto desconocido → `KeyError`).

| Contexto | Directorio | Qué va aquí |
|---|---|---|
| `p1` | `proyecto1/log` | Launchers P1, auditoría P1/costes (`P1_audit`, `P1P2_auditStatistical costs`), diagnóstico de costes, prototipos DLA |
| `p2` | `proyecto2/log` | Launchers P2, `nav_discovery`, `macro_discovery`, auditoría P2 (`P2_audit`, `P1P2_auditStatistical p2`) |
| `p3` | `proyecto3/log` | Launchers P3, backtest PIT |
| `shared` | `shared/log` | Ficheros de reserva de `backlog_client` y `cycle_telemetry`, y todo log de código bajo `shared/` |
| `tests` | `tests/log` | Logs generados por la suite bajo `tests/` |
| host WSL/Docker (fuera del repo) | `c:\data\wsl\log\os` (`wsl_*`), `c:\data\wsl\log\docker\postgres` (`pg_*`) | Mantenimiento preventivo (`scripts/mnt/db`, `scripts/mnt/host`); `docker\metabase` y `docker\superset` reservados, sin escritor hoy |

Reglas: (1) un log nuevo registra su contexto aquí, nunca inventa un directorio ni escribe en la raíz del repo o en el cwd;
(2) los datos (CSV, JSONL de cosecha, informes) **no** son logs y siguen en `out/` o su carpeta de dominio; (3) el estado de
los launchers (`fondos_cycle.lock`, `*.state`, `env_driver_ok`, `env_blocked.log`, restauración de standby) vive en
`proyecto1/log` (NORMAS_BATCH) y no se enruta por el registro; (4) `log/` y `logs/` están en `.gitignore` — un directorio
nuevo se versiona con `.gitkeep` (`git add -f`); (5) los logs de host WSL/Docker se enrutan por familia de script en
`scripts/mnt/lib/common.sh` (`maint_log_dir`: prefijo `wsl_` / `pg_`; un prefijo no registrado aborta con RC 3);
`MAINT_LOG_DIR` en el entorno fuerza un único directorio (pruebas). Las tareas `Fondos maint *` (y las de backup PG) usan
inicio de sesión interactivo: solo corren con la sesión del operador abierta; una ventana perdida se lanza al siguiente inicio
(`StartWhenAvailable`), es un retraso, no una omisión. Guardas estáticas: `tests/test_log_paths.py`,
`tests/test_maintenance_log_routing.py`.

### §4.10 Retención de artefactos fuera del registro de logs (FND-0268)

Los datos y evidencias que §4.9 deja fuera de `log/` (regla 2) tienen ciclo de vida propio. Los parámetros viven en un solo sitio,
`RETENTION` en `scripts/gov/repo/artifact_retention.py` (informe de solo lectura: **nunca borra, mueve ni edita**); borrar es una decisión del operador
sobre la lista que el informe imprime (`--list`).

| Artefacto | Regla | Por qué |
|---|---|---|
| `harvest_raw_*.jsonl` (`proyecto1/harvest/` y los sueltos de `proyecto1/`) | Se conservan todos los de menos de 90 días; después, solo el **último de cada mes natural**; el más reciente nunca es candidato | Es la salida cruda de la cosecha (P1 spec: "raw output first"); el dato vive en `db_document_catalogue` y ningún código los relee |
| `factsheet_sync_report_*.json` (`proyecto1/log`, FND-0475) | La regla de la cosecha: todos los de menos de 90 días; después, el último de cada mes natural; el más reciente nunca es candidato | Informe por corrida de la sincronización de fichas; las condiciones y el estado viven en la base de datos |
| `bronze.fund_factsheet_text` (base de datos, FND-0475) | **Nunca se borra** mientras no pase de 1 GB (`DB_STORES[...]['review_bytes']`); el informe imprime su tamaño y avisa del umbral, y entonces decide el propietario | Es el linaje de las condiciones parseadas (una fila por versión del PDF); 2.942 filas = 35 MB el 2026-12-03 |
| `out/incident_*` | Candidata a los 180 días de la fecha del nombre de carpeta, salvo que contenga un fichero más reciente | Evidencia de incidentes; si su ticket sigue abierto, no se retira |
| `out/diag/*.csv` | `_tmp_*` a los 30 días; el resto a los 365 (por fecha de modificación) | Los `_tmp_*` son restos de depuración; los diagnósticos fechados sirven de comparación histórica |

Fuera de esta regla y **nunca borrados**: los PDF de KIID, `Raw_KIID_Text`, los informes oficiales de `out/reports/` y los artefactos de un backtest PIT con
veredicto registrado (`out/reports/pit_backtest`, `out/reports/pit_variants`). Los umbrales son una propuesta del 2026-10-24 y los cambia el propietario
editando `RETENTION` (la prueba `tests/test_artifact_retention.py` fija el comportamiento, no los números). Un artefacto nuevo fuera del registro de logs
declara aquí su regla y su entrada en `RETENTION`.

### §4.11 Códigos de la cosecha del catálogo (`p1_db_harvest.py`, FND-0328)

| Código | Nivel | Cuándo |
|---|---|---|
| `NORM-001` / `NORM-002` / `NORM-003` | WARNING | Un `codSus` que no es de las 7 clases del libro ni una clase **conocida no KIID** (`KNOWN_NON_KIID_CODSUS` = AIMA, CARA, FMDB, desde 2026-11-15). `NORM-002` cuenta filas **crudas** (antes de `ON CONFLICT DO NOTHING`, así que puede superar al recuento en BD: es una señal de «apareció algo nuevo», no un volumen) |
| (línea INFO) | INFO | Una línea por cosecha con las filas de BD de las clases conocidas (`known non-KIID codSus (not anomalies): AIMA=… CARA=… FMDB=…`) |
| `NORM-004` | WARNING | Una clase conocida con 0 filas en esta cosecha, o por debajo del 50 % (`KNOWN_CLASS_DROP_RATIO`) de la cosecha **inmediatamente anterior** (`MAX(harvest_ts) < la actual`, nunca por orden de inserción). Sin cosecha anterior (primera corrida o tabla vacía) solo se aplica la comprobación de 0 filas: no se calcula ningún porcentaje y la falta de base no genera aviso |

Una clase nueva se clasifica añadiéndola a `KNOWN_NON_KIID_CODSUS` (decisión de quien revisa `--report-codsus`), nunca silenciando el aviso. Pruebas: `proyecto1/tests/test_p1_db_harvest_known_classes.py`.

### §4.11b `BL66_HP_RETRACT` — retracción de `Hedging_Policy` 'Hedged' sin señal (`pipeline.py`, FND-0325)

Solo con `HEDGING_RETRACTION_ENABLED` ON (OFF por defecto). Decisión pura: `kiid_parser.decide_hedging_retraction`; el informe del ciclo
(`hedging_unsupported`) y la repetición `scripts/audit/p1/hedging_policy_replay.py` usan la misma función.

| Código | Nivel | Cuándo |
|---|---|---|
| `BL66_HP_RETRACT` | INFO | Un 'Hedged' guardado sin señal actual se retracta (`[BL-66] ISIN ... retracted`); el escritor sobrescribe (`'ow'`) con el valor final de las reglas (`Unhedged` o `NULL`) |
| `BL66_HP_RETRACT` | WARNING | El seguro ante fallos conserva el valor: error de lectura de la ficha, ficha sin texto legible o texto KIID < `HEDGING_RETRACT_MIN_KIID_CHARS` |

**FND-0325 S7 (`HEDGING_CLASS_TOKEN_ENABLED`, ON por orden del propietario del 2026-12-12, con S2 y S4):** la marca de cobertura de la propia clase en el nombre (`EURHDG`, `EURH`,
`EUR HD`, `USDH`, `(EURHDG)`: `classify_utils.detect_hedged_class_currency_from_name`, una sola divisa) fija `Hedged` ANTES del texto KIID, cuya redacción de
cobertura describe la cartera frente a su divisa base. Una sola definición (`kiid_parser.derive_hedging_policy`, traza `HEDGING_FROM_NAME_CLASS_TOKEN`) para
el parser, el informe del ciclo, M1 y la retracción; repetición de solo lectura: `scripts/audit/p1/asset_currency_replay.py` (pasada S2 + S4 + S7).

### §4.11c `ACY_RETRACT` — retracción de `Asset_Currency` tomada de la cola de clase (`pipeline.py`, FND-0325 S2)

Solo con `ASSET_CURRENCY_CLASS_TAIL_ENABLED` ON (ON desde el 2026-12-12, orden del propietario). Con el interruptor, el detector del nombre ignora un código ISO al que solo sigue la cola de la
clase (`classify_utils._acy_mask_class_tail`). Decisión pura de la retracción: `classify_utils.decide_asset_currency_retraction`. La repetición
`scripts/audit/p1/asset_currency_replay.py` usa las mismas funciones.

| Código | Nivel | Cuándo |
|---|---|---|
| `ACY_RETRACT` | INFO | Un `Asset_Currency` guardado que solo reproduce la cola de clase del nombre se retracta; el escritor sobrescribe (`'ow'`) valor y fuente con `NULL` |
| `ACY_RETRACT` | WARNING | El seguro ante fallos conserva el valor: texto KIID < `HEDGING_RETRACT_MIN_KIID_CHARS` |

### §4.12 Códigos de la sincronización de fichas DB (`p1_factsheet_sync.py`, FND-0475)

Decisión: `doc/analisis/P1/ANALISIS_CLASE_ACCESO_MINIMO.md`. Códigos de salida: 0 ok (avisos incluidos), 1 error, 2 uso / tabla ausente, 3 escritura de
condiciones retenida por el canario, 4 rechazada (demasiados huérfanos o demasiadas descargas no debidas por edad).

| Código | Nivel | Cuándo |
|---|---|---|
| `NORM-010` | WARNING | Falló la descarga de una ficha (`isin`, `reason`); el estado pasa a `NOT_FOUND` con `fail_count` + 1. Mismo código que la descarga de KIID (`p1_kiid_sync.py`) |
| `NORM-013` | WARNING | Canario: un documento difiere de `shared/class_access.CANARY`, un documento canario no se pudo comprobar (sin copia o fuera del objetivo), o una de las 12 filas **guardadas** difiere (se compara en cada corrida, también en dry run) |
| `NORM-014` | WARNING | Faltan las columnas de acceso del KID en `fund_master`; el paso se omite hasta que el propietario aplique `migrate_fund_master_kid_access_terms.py --apply` |
| `NORM-015` | WARNING | Falta el almacén de documentos (`bronze.fund_factsheet_text`, `control.factsheet_sources`): la actualización la decide la regla anterior (fila de condiciones + fecha del fichero) hasta que se aplique `migrate_factsheet_document_store.py --apply` |
| `NORM-016` | INFO | Descargas con el SHA de su último texto guardado: solo se mueven las fechas del estado, no se extrae nada |
| `NORM-017` | INFO / WARNING | INFO: el estado escrito en la corrida (transiciones, textos guardados, mismo SHA). WARNING: una ficha que falla 3 o más corridas seguidas (también `repeated_failures` en el informe y la línea `class_access.factsheet_failing` de `class_access_health`); sin escritor de backlog (FND-0370) |
| `NORM-018` | WARNING | Deriva del extractor: con `extractor_version` cambiado, una copia canaria cuyo SHA en disco es el guardado se re-extrae distinta de su texto guardado. Avisa, nunca bloquea |
| `NORM-019` | WARNING | Descarga masiva **autorizada** con `--allow-mass-download` (con el recuento) |
| `NORM-020` | WARNING | Faltan las tablas de campos de la ficha (`silver.fund_factsheet_profile`, `_breakdown`, `_holding`, FND-0476): se escriben solo las condiciones hasta que el propietario aplique `migrate_factsheet_fields.py --apply` |
| `NORM-022` | WARNING | Falta `fund_master.credit_quality_source` (FND-0402 S4): el escritor no la nombra y la retención / histéresis del nivel de la ficha no tienen memoria hasta que el propietario aplique `migrate_fund_master_credit_quality_source.py --apply`. Un aviso por proceso |
| `NORM-023` | WARNING | `GEO_FACTSHEET_TIER_ENABLED` está ON pero el CHECK de `fund_master.geography_source` aún no admite `factsheet`: el nivel de Geography de la ficha queda apagado en esa corrida (escribir el valor haría fallar cada fondo que toca) hasta que el propietario aplique el DDL. Un aviso por corrida |
| `NORM-024` | WARNING | Falta `fund_master.asset_currency_source` (FND-0483 / FND-0325 S1): el escritor no la nombra hasta que el propietario aplique `migrate_fund_master_source_column.py --column asset_currency_source --apply`. Un aviso por proceso (`shared.schema_checks.optional_column_present`) |
| `CQ_FACTSHEET` | INFO | El nivel de la ficha DB cambió `Credit_Quality` (regla 2, histéresis o regla 3; `HY_rated` y fecha de los datos en el mensaje). Solo con `CREDIT_QUALITY_FACTSHEET_ENABLED` |
| `CQ_FACTSHEET_RETAINED` / `CQ_FACTSHEET_RETAINED_STALE` | WARNING | Un `Credit_Quality` de fuente `factsheet` se conserva porque la edición falta, es inválida o su peso calificado < 50 % (`_STALE`: datos de más de `CQ_RETAINED_STALE_MONTHS`); nunca bloquea |
| `GEO_FACTSHEET` | INFO | El nivel de la ficha DB (FND-0442 Q2b) dio `Geography` a un fondo sin evidencia (`default`): región, Emergentes o Global, con las cuotas y la fecha de los datos en el mensaje; solo cuando cambia el par guardado. Solo con `GEO_FACTSHEET_TIER_ENABLED` |
| `GEO_FACTSHEET_RETAINED` / `GEO_FACTSHEET_RETAINED_STALE` | WARNING | Una `Geography` de fuente `factsheet` se conserva porque no hay dos ediciones utilizables que coincidan o ya no dan etiqueta (`_STALE`: datos de más de `GEO_FACTSHEET_RETAINED_STALE_MONTHS`); nunca vuelve a `default` en silencio, nunca bloquea |
| `ACY_FACTSHEET` | INFO | El respaldo de la ficha DB (FND-0325 S4) dio `Asset_Currency` a un fondo sin valor del KIID ni del nombre, leyendo el desglose de divisas de una clase NO cubierta de su familia (clase, divisa principal, cuota y fecha de los datos en el mensaje); solo cuando cambia el valor guardado. Solo con `ASSET_CURRENCY_FACTSHEET_ENABLED` |
| `ACY_FACTSHEET_RETAINED` | WARNING | Un `Asset_Currency` de fuente `factsheet` se conserva porque la clase no cubierta ya no tiene edición utilizable; nunca vuelve a NULL en silencio, nunca bloquea |
| `NORM-021` | — | **Retirado** (FND-0484, propietario 2026-12-07, log 3628; código reservado, no se reutiliza). Era el recuento agregado de la sincronización de la ficha contra el KIID de `fund_master`. Divisa, nivel de riesgo y OGC se juzgan por fondo con el M1 del pase de P1 (`FCY_` / `SRRI_` / `OGC_SRC_DIVERGENCE`); tipo de participación, horizonte y comisión pura no son atributos de selección y se miden a demanda con `scripts/audit/p1/factsheet_fields_audit.py` (misma regla `fmdb_fields.kid_pairs`) |
| `ERROR-004` | ERROR | Falta `silver.fund_distributor_terms`: RC 2, el propietario aplica `migrate_fund_distributor_terms.py --apply` |
| `ERROR-005` | ERROR | Retirada **rechazada**: con 100 copias o más, más del 10 % se archivarían (`MAX_ORPHAN_SHARE`; ¿cosecha truncada?): RC 4 |
| `ERROR-006` | ERROR | El canario **retiene** la escritura de condiciones (dos discrepancias, o cobertura < 98 % en ≥ 50 documentos): no se escribe nada, RC 3; el texto y el estado ya se guardaron, así que la siguiente corrida re-parsea desde la base de datos |
| `ERROR-007` | ERROR | Excepción no prevista en la sincronización (traza completa): RC 1 |
| `ERROR-008` | ERROR | `--reparse-stored` sin la tabla de condiciones o sin el almacén de documentos: RC 2, nombra la migración |
| `ERROR-009` | ERROR | Descarga **rechazada**: las descargas no debidas por edad (sin estado, `FORCE_REFRESH`, href cambiado) pasan del 10 % de los objetivos (`factsheet_text.MASS_DOWNLOAD_SHARE`), sin `--allow-mass-download`: RC 4. No aplica al primer llenado (estado vacío y sin copias) |

Pruebas: `proyecto1/tests/test_factsheet_text.py`, `proyecto1/tests/test_factsheet_sync.py` y `test_factsheet_sync_pg.py` (las `*_pg` con `run_pg_tests.py`).

### §4.13 Divergencias entre fuentes (`*_SRC_DIVERGENCE`, FND-0482)

Norma canónica: `doc/reglas/NORMAS_FUENTES_EVIDENCIA.md` §4 (catálogo cerrado, derivado de `shared/source_policy.DIVERGENCE_CODES`; el test compara las tres listas).
Nivel **`INFO`** siempre: `INFO` no tiene rango en `DATA_QUALITY_SEVERITY`, así que una divergencia nunca eleva `Data_Quality_Flag` (que el constructor de
familias usa para arbitrar `Fund_Nature`). Se persiste el valor primario; la fila de `fund_data_quality_issues` es el estado actual y una edición convergente
escribe `<PREFIJO>_SRC_CONVERGED` (INFO) en `ingestion_log`.

| Código | Nivel | Cuándo |
|---|---|---|
| `CQ_SRC_DIVERGENCE` (FND-0484, tras `FACTSHEET_M1_CQ_ENABLED`, ON desde 2026-12-06) | INFO | El par evidenciado (`kiid` / `name`) de `Credit_Quality` y la lectura de la edición utilizable de la ficha (nivel de FND-0402 sin memoria) difieren al menos un paso en IG < Mixed < High Yield; mensaje: los dos valores, las dos fuentes, `as_of`, regla |
| `GEO_SRC_DIVERGENCE` (FND-0484, tras `FACTSHEET_M1_GEO_ENABLED`, ON desde 2026-12-07) | INFO | Un par `Geography` / `Development_Status` no emergente, evidenciado por una señal primaria, cuya última edición de la ficha tiene una cuota emergente igual o superior al T_em de su grupo de naturaleza (`FACTSHEET_M1_GEO_T_EM_BY_GROUP`). Nunca escribe el valor |
| `FCY_SRC_DIVERGENCE` (FND-0484, tras `FACTSHEET_M1_FX_ENABLED`, ON desde 2026-12-06) | INFO | `Fund_Currency` evidenciada por el KIID / nombre difiere de la divisa de la clase en la ficha (`currency`), exacta. Sustituyó al recuento agregado NORM-021 (retirado 2026-12-07) |
| `HDG_SRC_DIVERGENCE` (FND-0484, mismo interruptor) | INFO | `Hedging_Policy` evidenciada `Unhedged` frente a la marca de cobertura presente en todas las filas propias de la clase en la ficha (una marca ausente o ambigua no compara) |
| `ACY_SRC_DIVERGENCE` (FND-0484, mismo interruptor; sin calibrar: no emite) | INFO | `Asset_Currency` evidenciada frente al desglose de divisas (1 − cuota de la divisa declarada; `MCY`: la mayor cuota) |
| `SRRI_SRC_DIVERGENCE` (FND-0484, tras `FACTSHEET_M1_SRRI_ENABLED`, ON desde 2026-12-06) | INFO | El SRRI extraído en el pase (MATCH / TEXT_ONLY / VISUAL_ONLY) difiere **2 o más pasos** del `risk_level` de la ficha (un paso: línea `SRRI_SRC_CONVERGED`, sin fila DQ); solo con un KID PRIIPs (misma escala) |
| `OGC_SRC_DIVERGENCE` (FND-0484, tras `FACTSHEET_M1_OGC_ENABLED`, ON desde 2026-12-06) | INFO | El gasto corriente resuelto en el pase difiere del `ogc_pct` de la ficha en más de **0,10** (distancia relativa abs(a − b) / max(a, b)); solo con un KID PRIIPs y con una fuente distinta de `none` |
| `NAT_SRC_DIVERGENCE` (FND-0484, tras `FACTSHEET_M1_NATURE_ENABLED`, ON desde 2026-12-06) | INFO | La parte de los activos con clase del desglose de la ficha que contradice la `Fund_Nature` final supera **0,75**; solo Renta Variable, RF y Monetario, y solo cuando el voto documental del clasificador da esa naturaleza. Nunca escribe la naturaleza |
| `FEE_SRC_DIVERGENCE` (FND-0484, tras `FACTSHEET_M1_FEE_ENABLED`, ON desde 2026-12-06) | INFO | La comisión de entrada aplicada por DB supera la máxima del KID extraída en el pase; solo con un KID PRIIPs |
| `SECT_SRC_DIVERGENCE` (FND-0484, tras `FACTSHEET_M1_SECTOR_ENABLED`, ON desde 2026-12-06) | INFO | Un sector GICS fuera de los que cubre el `Sector_Focus` declarado supera **0,9** en el desglose de la ficha; solo Renta Variable. Nunca escribe el foco |
| `IFOC_SRC_DIVERGENCE` (FND-0484, tras `FACTSHEET_M1_IFOCUS_ENABLED`, ON desde 2026-12-06) | INFO | Un fondo declarado `Investment_Focus` = `Broad` tiene un sector GICS por encima de **0,9** en el desglose de la ficha; solo Renta Variable; excepción `EXC-IFOC-BROAD`. Nunca escribe el foco |
| `ACC_SRC_DIVERGENCE` (FND-0484, tras `FACTSHEET_M1_ACCESS_ENABLED`, ON desde 2026-12-06) | INFO | La inversión mínima inicial del texto KID y la de la última ficha DB, en la misma unidad, difieren por encima de **0,5** (brecha relativa). Nunca escribe un valor |

Historia de una comparación M1 (emitida): una línea `SOURCE_M1` (INFO) en `ingestion_log` por fondo y código, `[<CÓDIGO>]` si diverge o `[<PREFIJO>_SRC_CONVERGED]` si converge, seguida del registro `clave=valor` (valores en JSON; claves y lector `parse_record` en `shared/factsheet_evidence/divergence.py`; `NORMAS_FUENTES_EVIDENCIA.md` §4). `ingestion_log` es la historia de las divergencias de fuente (propietario, 2026-12-06): sin DDL en `control.audit_finding`.

## §5. Convenciones de codificación DQ (`check_code`)

Los códigos en `fund_data_quality_issues.check_code` siguen estas convenciones.

### §5.1 Prefijos estándar

| Prefijo | Origen | Ejemplos |
|---------|--------|---------|
| `SEM_` | Reglas semánticas (`validate_all_semantic_consistency`) | `SEM_MMFSTRUCTURE_NATURE`, `SEM_STYLEPROFILE_NATURE` |
| `BL` | Reglas de bloque específicas del pipeline | `BL44_SRRI_ANOMALY`, `BL47_SFDR_DEFAULT` |
| `KIID_` | Issues del documento KIID | `KIID_WRONG_DOC`, `KIID_WRONG_DOC_RETRY` |
| `FUNDCCY_` | Issues de divisa del fondo | `FUNDCCY_NAME_KIID_MISMATCH` |

### §5.2 Generación de `check_code` desde nombre de regla

La función canónica `_rule_to_code(rule: str) -> str` en `classify_utils.py`:

```python
def _rule_to_code(rule: str) -> str:
    return "SEM_" + rule.upper().replace("-","_").replace(":","_").replace(" ","_")[:50]
```

Ejemplos: `"MMFStructure-Nature"` → `"SEM_MMFSTRUCTURE_NATURE"`;
`"StyleProfile-Nature"` → `"SEM_STYLEPROFILE_NATURE"`.

### §5.3 Formato de 4-tupla para `_dq_issues`

El helper `semantic_validation_to_dq_tuples(result: dict) -> list[tuple]` en `classify_utils.py`
convierte el resultado de `validate_all_semantic_consistency` a la lista de 4-tuplas
`(check_code, dq_level, log_status, message)` que consume `_finalize_data_quality_issues` en
`pipeline.py`:

- `critical_errors[i]` → `("SEM_<RULE>", "WARN", "WARNING", msg)`
- `warnings[i]`        → `("SEM_<RULE>", "INFO", "INFO", msg)`

---

## §5b. Modelo operativo P2: run rutinario vs. backfill (v26)

El pipeline P2 opera en dos modos distintos que deben mantenerse separados.

### Modo rutinario (mensual)

Condición: ningún `--force` y `CALC_VERSION` sin cambios respecto a las filas ya almacenadas en `fund_metrics`.

- El mecanismo de fingerprint (`fund_metric_state.input_hash`) salta automáticamente los fondos sin cambios en NAV/IPC.
- Solo se reescriben las filas Gold de fondos con datos nuevos.
- No se emite marcador especial en `p2_pipeline_log`.

### Modo backfill (recalculo completo)

Condición: se cumple **cualquiera** de los dos criterios siguientes.

| Criterio | Causa habitual |
|----------|---------------|
| Flag `--force` en la invocación | Corrección de datos en fuente (NAV, macro), debugging |
| `CALC_VERSION` en código ≠ `algorithm_version` en la última fila de `fund_metrics` | Cambio de lógica de cálculo (bump de `CALC_VERSION`) |

**Al detectarse un backfill:**
1. Se escribe una fila `BACKFILL_START` en `p2_pipeline_log` con el motivo y el `batch_id` del run.
2. El pipeline ejecuta el recalculo completo ignorando la caché de fingerprint.
3. Al finalizar, se escribe una fila `BACKFILL_END` con el recuento de fondos recomputed.

**Regla de governance:** los backfills deben ser eventos controlados y atribuibles. Nunca lanzar `--force` en producción sin registrar el motivo en el historial de cambios (commit message o backlog). Un `CALC_VERSION` bump sin un commit que lo documente es un error de proceso.

**Versiones por familia (FND-0236, `FAMILY_VERSIONING_ENABLED`):** `CALC_VERSION` es la época *global* (cambio que afecta a todas las familias). Un cambio que afecta a una sola de las nueve familias de métricas (`risk, macro, momentum, capture, persistence, fx, regime, rolling, short`) se registra en `FAMILY_CALC_OVERRIDES` (`proyecto2/src/utils/family_versions.py`) y **no** incrementa `CALC_VERSION`: solo esa familia se recalcula. El token de una familia es `CALC_VERSION` (+ `.override` si lo tiene) y es el `algorithm_version` de sus filas; las puertas que comparan versiones (p. ej. `beta_shift_audit.expected_version`) esperan el token de la familia, no el `CALC_VERSION` desnudo. Un flag del bundle P2 pertenece a una familia o a varias (`FLAG_FAMILIES`); un test exige que todo flag de `P2_BUNDLE_FLAGS` esté mapeado. Con el interruptor apagado el comportamiento es el de siempre.

**Convención de anualización (FND-0240, `ANNUALIZATION_INTERVAL_ENABLED`, apagado):** `shared/annualization.years_spanned` es la única definición de "años que abarca una serie de N observaciones": N/12 (convención almacenada: cuenta puntos NAV) o (N−1)/12 con el interruptor (cuenta intervalos, como ya hace `annualized_return_from_returns`). La usan `returns.annualized_return`, `rolling_stats._roll_return_ann` y los espejos de la auditoría (`build_window_deflation_frame`, `scalar_window_cpi`), de modo que productor y auditoría no pueden discrepar. Afecta a las familias `risk` y `rolling` (mapeo en `FLAG_FAMILIES`): activarlo recalcula solo esas dos y **solo debe activarse junto con ese recálculo**, porque hasta entonces los valores almacenados siguen la convención antigua y las identidades nominal/Fisher de la auditoría reportarían la diferencia. Impacto medido el 2026-10-06: +0,5 pp en `rolling_1y`, −1,2 pp en las ventanas de crisis, +0,04 pp desde el inicio y ningún cambio en la cartera P3.

**Alineación mensual del IPC (FND-0241, `DEFLATION_MONTH_ALIGN_ENABLED`, apagado):** el IPC ES se fecha en el fin de mes natural (`load_ipc`) y un NAV mensual en el último día hábil; `deflate_nav` busca con `merge_asof(backward)`, así que el 29 % de los NAV (fin de mes en sábado/domingo) tomaba el IPC del mes **anterior** y su retorno real mensual era idéntico al nominal. `shared/deflation_alignment.cpi_lookup_dates` es la única definición: con el interruptor, cada NAV mensual busca el IPC de su propio fin de mes. La usan `deflate_nav` (consistency, risk_metrics, rolling_stats) y el espejo de la auditoría (`timeseries.nav_with_ipc`). Las series **diarias** (`short_horizon`) pasan `align_month_end=False`: alinear daría a cada día el IPC de su mes. Afecta a `risk` y `rolling` (`FLAG_FAMILIES`) y **solo debe activarse junto con ese recálculo**. Impacto medido el 2026-10-07 sobre 2.866 fondos: Spearman ≥ 0,999 en `return_ann`/vol/max_dd/worst_month reales, solapamiento del decil superior 99,7 % (retorno) y 97,6 % (max_dd); `worst_month` real cambia hasta 2,2 pp.

**Mínimo de observaciones a la baja del Sortino (FND-0242, `SORTINO_MIN_DOWNSIDE_COUNT_ENABLED`, apagado):** la desviación a la baja es la raíz de la **media** de k shortfalls al cuadrado (los demás meses aportan 0), con error estándar relativo ≈ 0,7/√k (35 % con k = 4, 25 % con k = 8). La guarda de magnitud `returns._MIN_DOWNSIDE_DEV_ANN` (FND-0075) es un acantilado: un fondo con 4 meses a la baja y desviación 0,00101 conservaba un Sortino de 12,95 mientras sus clases hermanas (0,0009) daban NaN, y ese único valor llevaba la curtosis de `PEER:Monetario` de 0,8 a 36,8. Con el interruptor, `shared/sortino_reliability.downside_count_reliable` exige `k >= max(SORTINO_MIN_DOWNSIDE_OBS=3, ceil(SORTINO_MIN_DOWNSIDE_SHARE=0,15 · n))` (escalado a la ventana: un k fijo ≥ 5 eliminaría el 34 % de `rolling_1y`). Medido el 2026-10-07 sobre las 22.311 ventanas con Sortino: elimina el 0,7 % (2,2 % de `rolling_1y`, 11 % de Monetario) y los eliminados tienen |Sortino| mediano 4,3 frente a 0,8. Solo en la ruta escalar (`sortino_ratio`) y la rolling (`_roll_sortino`); la ruta por régimen (`sortino_ratio_from_returns`, con su propio mínimo local `REGIME_MIN_OBS_SORTINO_DOWNSIDE`) no cambia porque P3 lee sus percentiles. Afecta a `risk` y `rolling`; **solo activar junto con el recálculo**.

**Contribución FX vista por el inversor EUR (FND-0235, `FX_CONTRIBUTION_EUR_VIEW_ENABLED`, apagado):** `load_fx_eur_divisa` devuelve unidades de divisa extranjera por 1 EUR; su variación logarítmica es positiva cuando el euro **se aprecia**, que es una **pérdida** para quien tiene el activo extranjero. La métrica almacenada usa ese valor como contribución (signo opuesto al del inversor EUR; verificado: correlación mediana −0,23 entre el retorno del fondo y esa variación en las 23 clases EUR con activos USD, +0,23 en las clases USD) y lo divide por el retorno **en la divisa de la clase**: 579 de los 711 fondos con la métrica son clases no EUR, cuyo NAV ya está en divisa extranjera, así que la razón mezcla dos bases monetarias; además la razón explota con retornos bajos (clamp ±5, escribe un 0,0 falso si el total ≈ 0). Con el interruptor, `currency_factor._compute_eur_view`: la divisa de exposición es `Asset_Currency` (EUR ⇒ sin exposición aunque la clase sea USD; vacío/MCY ⇒ divisa de la clase), `fx_contribution_ann` es la contribución firmada en pp anuales (−variación de la divisa del activo), el total se convierte a EUR para clases no EUR, y `fx_contribution_pct` es la razón contra ese total en EUR y **no se escribe** si |total| < `FX_RATIO_MIN_TOTAL_ANN` (1 %). El scorer (`fund_scorer`) aplica `MULT_FX_MALUS` si `|fx_contribution_ann| > FX_CONTRIBUTION_PP_LIMIT` (2 pp/año ≈ un tercio del objetivo IPC+M3; sobre 630 fondos expuestos marca 24 frente a 38 de la regla de la razón, 10 en común) y deja de leer la razón. Medido el 2026-10-07 sobre los scores del 2026-10-05: ningún cambio en el top-10 de ningún bloque (28 filas elegibles penalizadas frente a 33; los fondos monetarios USD de JPM siguen penalizados, ahora por la razón correcta). Afecta a la familia `fx`; **activar junto con su recálculo y antes del siguiente P3**. **Candado programático en P3:** con el interruptor activo, `data_freshness.check_universe_freshness` añade `fx_view_canary` (lo evalúan `p3_build_portfolio.py` y `p3_freshness_check.py`; `--allow-stale` lo anula como al resto): recalcula el valor EUR-view de una muestra determinista de fondos expuestos y lo compara con el `fx_contribution_ann` almacenado. La métrica legacy tiene signo opuesto, así que en los fondos con |fx| ≥ 1 pp/año una fila legacy difiere ≥ 2 pp (tolerancia 0,3 pp para NAV nuevos); exige ≥ 90 % de coincidencias y ≥ 8 canarios (si no hay canarios suficientes falla: un estado no verificable no es un estado verificado). Una comprobación de presencia no puede hacerlo porque las filas legacy llevan el mismo nombre de métrica. Probado contra la base viva con el interruptor simulado: 0/17 canarios coinciden (cociente mediano almacenado/recalculado −0,99) → P3 se negaría a puntuar.

**Trazabilidad:** tras un backfill, todas las filas de `fund_metrics` reescritas llevan el nuevo `algorithm_version` (= `CALC_VERSION` actualizado) y el `batch_id` del run de backfill. Las filas de `fund_metric_timeseries` conservan el `algorithm_version` y `batch_id` del run que las insertó originalmente (`INSERT OR IGNORE`), preservando la procedencia histórica.

---

## §5c. Telemetría de ciclos (FND-0239)

**Qué es:** `shared/cycle_telemetry.py` + las tablas `control.cycle_*` y la vista `control.v_cycle_exec` (bloque `cycle_telemetry` de `db/pg/35_control.sql`; el dueño lo aplica con `scripts/mig/fondos/migrate_cycle_telemetry.py`, simulacro por defecto, `--apply` en una sola transacción). Registra por ciclo y por intento de paso: duración, rc, estado, línea base y ratio; métricas escalares tipadas; ejecuciones de auditoría; y *flags* enlazados al backlog. Es la fuente programática de "estado del pipeline" (p. ej. para candados entre módulos), en lugar de leer logs.

**Reglas de diseño (obligatorias para quien lo use):**
- **Aislamiento de fallos.** Toda función pública captura `Exception` (nunca `BaseException`: Ctrl-C / `SystemExit` deben seguir matando un ciclo colgado), conecta con `connect_timeout=3` y `statement_timeout=3000`, abre una conexión corta por evento, no retiene transacción entre pasos y no reintenta. Un fallo de escritura va a `shared/log/cycle_telemetry_fallback.jsonl` (§4.9). **Nunca cambia el RC de un launcher** (NORMAS_BATCH).
- **Opt-in.** Sin `FONDOS_CYCLE_ID` todas las llamadas devuelven `False` sin tocar nada.
- **Eventos idempotentes.** Cada escritura es un upsert por PK; `begin_cycle()` reproduce primero el fichero de respaldo (en orden, rotándolo a `.done` si todo se aplica; si falla, deja el resto). PREFLIGHT solo informa de los bytes pendientes.
- **Líneas base en la ingesta, no en las vistas.** `baseline` = mediana de los ≤ 5 valores OK anteriores; sin juicio por ratio hasta tener ≥ 3 (*warm-up*); los techos absolutos (`cycle_step_def.hard_max_s`, sembrados a 2× el máximo observado) actúan desde el primer ciclo y como respaldo permanente. Umbrales y techos son **datos** (UPDATE, no despliegue).
- **Enlace al backlog en el momento de escribir:** `ap_status` = estado real, `NOT_FOUND` (el backlog respondió y no existe) o `LOOKUP_FAILED` (caída/timeout: **nunca** se cuenta como huérfano; `refresh_unverified_flags()` lo reintenta). `flags_orphan` cuenta solo `ap_id IS NULL`, `CLOSED` o `NOT_FOUND`.
- La vista pre-agrega cada fuente por ciclo antes de unir (sin producto pasos × flags; hay prueba).

**Estado (2026-10-07):** etapa 1 (DDL, migración, módulo, pruebas) y etapa 2 (ganchos) construidas; ninguna activa. **Ganchos:** `lib/common.bat :telemetry SUBCMD [args]` (hasta 9 argumentos; siempre RC 0, salida descartada; llamarla DESPUÉS de capturar el RC del paso) llama a `shared/cycle_telemetry.py`, que como línea de órdenes también devuelve siempre 0 (`begin`, `end`, `step-begin`, `step-end`, `metric`, `flag`, `pending`; la hora de inicio del paso viaja en un fichero de estado junto al respaldo). `P1P2_runCycle.bat` abre el ciclo tras el preflight y registra los pasos 1-4 y los auxiliares (`HARVEST`, `BETA_SNAPSHOT`, `BETA_COMPARE`, `P3_FRESHNESS`, `CYCLE_REPORT`) y el cierre con su estado y paso fallido; si ya existe `FONDOS_CYCLE_ID` (orquestador) solo añade pasos. **Doble opt-in:** `FONDOS_TELEMETRY=1` en el entorno del lanzador **y** el DDL aplicado. Un fallo de conexión o de escritura va al fichero de respaldo; **que las tablas no existan (SQLSTATE 42P01 / 3F000) es ausencia de configuración, no una caída: no se escribe respaldo** (sin deuda local mientras el DDL no esté aplicado). Pruebas extremo a extremo con el lanzador real contra herramientas simuladas: telemetría apagada no escribe nada; encendida registra el ciclo y los cuatro pasos en orden con la hora de inicio; un paso fallido queda `FAILED` con su RC y el RC del lanzador es idéntico al de la ejecución sin telemetría; una herramienta de telemetría rota (RC 9) no puede hacer fallar el ciclo. **Pendiente tras la etapa 3 (abajo):** reetiquetado de `attention_items()` y *backfill* histórico. Plan completo en `~/.claude/plans/sorted-plotting-key.md`.

**Etapa 3 (construida, sin activar):** cobertura completa antes de activar. *Ganchos:* `P1P2P3_runCycle.bat` (dueño del ciclo; el `P1P2_runCycle.bat` anidado solo añade pasos) registra `BETA_GATE`, `P3_BUILD` y `P3_REPORT`; `P2P3_runCycle.bat` registra `BETA_SNAPSHOT`, `P2_CALC`, `BETA_COMPARE`, `P3_BUILD`, `P3_REPORT`; `P3_buildPortfolio.bat` y `P3_generateReport.bat` abren su propio ciclo solo si nadie más lo es; `P1P2_runCycle.bat` registra `AUDIT_BASE` y `AUDIT_FINAL` y sus cuentas (`audit-run`: `cycle_audit_run` leído de `control.audit_finding` por `run_id`, con nuevos / resueltos / sin cambio contra el baseline). *Contadores de P2 sin tocar `run_pipeline`:* `shared/cycle_telemetry_ingest.py` (`ingest-p2`) lee `RUN_SUMMARY` / `BACKFILL_*` de `control.p2_pipeline_log` en la ventana del paso `P2_CALC` y escribe `cycle_metric`. **Sin no-op silencioso por deriva de formato:** el analizador es estricto (`run_id=` y todas las claves de `RUN_SUMMARY_REQUIRED` numéricas; las claves extra se toleran); una fila ilegible o con clave ausente produce un WARNING estructurado y un flag `INGEST_FORMAT_DRIFT` (WARN), y la ingesta sigue sin detener el pipeline. Un test de CONTRATO lee `run_pipeline.py` y falla si el `RUN_SUMMARY` pierde una clave exigida. **Una muerte brusca de P2 no es silencio:** paso `P2_CALC` terminado sin ningún `RUN_SUMMARY`, o `BACKFILL_START` sin `BACKFILL_END` → `INGEST_CRASH_DETECTED` (HIGH), distinto de la deriva. *Catálogo de flags* (`shared/cycle_telemetry_flags.py`, reglas puras; `evaluate-flags` corre al cerrar el ciclo, antes de `end`): `STEP_SLOW`, `DIAG_FAILED_CYCLE_OK`, `FAMILY_REFRESH_PENDING`, `FAMILY_VERSION_STALE`; los emite la ingesta `BACKFILL_NO_WORK`, `RUN_ERROR_ZERO_WORK`, `INGEST_FORMAT_DRIFT`, `INGEST_CRASH_DETECTED`; los emite `shared/gate_bypass.py` `P3_STALE_BYPASS`. **Activación (regla dura):** ningún fichero, valor por defecto de launcher ni configuración que mantenga el asistente fija `FONDOS_TELEMETRY=1`. Orden: instrumentación completa → suites verdes (`test_batch_launchers_e2e.py` incluida) → el PROPIETARIO ejecuta `scripts/mig/fondos/migrate_cycle_telemetry.py` (simulacro y luego `--apply`) y lo confirma → solo entonces el propietario fija la variable. Hasta esa confirmación esta etapa queda *construida, pendiente de confirmación del DDL por el propietario*.

## §5d. Familias de clases de acción (FND-0244)

**La clave de familia** es `(gestora, nombre normalizado)` (`fund_family_builder._normalize_name`): quita sufijos de clase desde el FINAL hasta que ninguno coincide. Los nombres del catálogo están **cortados a ~30 caracteres**, así que un sufijo no reconocido al final bloquea todos los anteriores. Medido sobre 3.762 nombres: 725 fondos (19 %) acababan en `AC` (Acc truncado) y formaban cada uno una familia de un solo fondo (2.849 de 3.228 familias eran unitarias). El vocabulario incluye ahora `AC`, `IN`, `HDG`/`HED`, el marcador de cobertura pegado a cualquier divisa (`EURH`, `GBPH`, `USDHDG`), códigos de clase que acaban en H (`BH`, `ZH`, `PH`, `AH`, `BDH`, `BGDH`, `ZDH`, `PDH`) y códigos de gestora con soporte medido (`LC LD FC FD NC SC TFC TFD`). **Guarda de acrónimo:** una racha de ≥ 3 letras sueltas (`NEUBERGER S D E M D A`) es el acrónimo del propio fondo y no se quita; dos letras sueltas (`F N`, `T A`) y letra+dígito (`A2`, `D4`) siguen siendo códigos de clase. Resultado: 3.228 → 2.881 familias, 0 familias existentes partidas. **Residuo medido:** 451 pares de raíces de la misma gestora difieren solo por abreviaturas que varían entre clases del mismo fondo (BGF Global Allocation figura con seis grafías); una fusión difusa por nombre sería ruidosa. Lo resuelve la clave del nombre oficial (FND-0246, párrafo siguiente).

**Clave por nombre oficial (FND-0246, `OFFICIAL_NAME_FAMILY_KEY_ENABLED`, ENCENDIDO desde 2026-10-25 por decisión del propietario).** El nombre oficial del subfondo figura en la cabecera del KIID y es invariante entre clases, pero **no abre el texto**: los textos almacenados son la extracción del catálogo en español y empiezan por el texto legal de los PRIIPs. `proyecto1/core/kiid_official_name.py` lo lee con reglas estructurales genéricas (sin nombres de fondos, P#5) en los primeros 2.600 caracteres (R-6): etiqueta (`Producto`, `Denominación del producto`, `Nombre del fondo`, `Product`...), `ISIN_TRAIL`, cláusula de subfondo, `CODE_HEAD`, `CLASS_OF` e `ISIN_HEAD`; solo corta una cola de clase tras un marcador explícito y **conserva las palabras de divisa** (Pictet Short-Term Money Market USD / CHF / JPY son subfondos distintos y la clave de catálogo, que quita la divisa final, los fusionaba). Se persiste en `fund_master.official_fund_name` (COALESCE; NULL = no descubierto). Medido (2.952 textos activos): cobertura 84,5 %, 390 de 416 familias con ≥ 2 nombres concuerdan (93,8 %), 0 colisiones de divisa; ~234 textos no traen el nombre en su cabecera (UBS, PIMCO, Morgan Stanley, Vontobel) y conservan la clave de catálogo. `fund_family_builder.compute_family_groups` es la única definición de la clave: **apagado** = clave de catálogo, idéntica a la de siempre y sin leer la columna; **encendido** = `(gestora, clave del nombre oficial)`, y una clase sin nombre se une al grupo oficial de su propia raíz solo si esa raíz da exactamente UN grupo oficial de la misma gestora (si da cero o varios conserva su clave de catálogo: una extracción ausente nunca parte ni fusiona una familia por sí sola). **Antes de encender**, `scripts/audit/p1/family_key_switch_diff.py` (solo lectura) muestra fusiones, separaciones, familias activas con naturalezas distintas (las tocaría la regla 4 y `family_refresh_pending` frenaría P3), el efecto en `deduplicate_by_family` y en la cartera PRODUCTION. Medido 2026-10-24: familias 2.880 → 2.100; clases secundarias eliminadas por la deduplicación de P3 1.412 → 2.849; 410 fusiones y 26 separaciones; familias activas con naturalezas distintas 3 → 11; la cartera PRODUCTION contiene 3 familias con más de un fondo bajo la clave nueva (0 con la actual). Orden de activación (propietario): migración y pase P1 hechos, leer la diferencia, fijar el interruptor, `P1_discoverAllFunds.bat` (constructor + `--family-nature-refresh`), `verify_family_refresh.py` sin HARD (RC 0 o 2), borrador de P3. Retroceso: interruptor a `False` y reconstruir las familias. **Lo que hizo falta antes de encenderlo** (la reproducción de solo lectura de `correct_family_inconsistencies` sobre las familias nuevas dejaba 5 familias activas con dos naturalezas, y `verify_family_refresh.py` habría salido con RC 1): FND-0310 (las palabras sueltas "short" ya no son señal de heterogeneidad estructural: "short" es duración en 51 nombres, solo 1 es long/short y ya lo cubre "long short"), FND-0311 (la frase inglesa "does not have any capital guarantee" ya no vota Estructurado: 5 votos cambian en 3.763 textos; y la regla 4 acepta naturalezas NO adyacentes en una familia activa cuando todas sus clases comparten el mismo nombre oficial y la clase de referencia llega a confianza 0,80, `_NON_ADJACENT_SAME_FUND_MIN_CONF`; con la clave de catálogo nada cambia). Backtest PIT pareado apagado/encendido sobre el universo completo (260 meses): Sharpe 0,599 → 0,602, drawdown máximo −15,4 % → −14,9 %, rotación +0,7 pp: neutro fuera de muestra.

**Una familia = un fondo = una naturaleza.** Las reglas 1-3 de `_resolve_family_nature` miran solo banderas de calidad. La **regla 4** (`resolve_family_nature_by_reference`) decide la familia UNA vez con el clasificador único (`resolve_nature_evidence`, P#11): clase de referencia = la clase en EUR (semántica de inversor EUR, FND-0243), luego una cuyo KIID dé voto ex-ante, luego mayor historial NAV, luego ISIN; se usan su nombre, su KIID y su banda de volatilidad realizada, y las señales de benchmark / Morningstar se completan con las de las clases hermanas. Solo para naturalezas **adyacentes** (nunca RV frente a Monetario: apuntaría a una familia falsa), nunca con `Restantes`, y el ganador debe ser una naturaleza que la familia ya tiene. **Naturalezas no adyacentes:** solo se arbitran si la familia **no tiene ningún miembro activo** (un fondo retirado no alimenta ninguna salida, así que armonizarlo solo quita ruido); se decide igualmente por la evidencia de la clase de referencia, nunca por una naturaleza por defecto (un "todo a Mixtos" reclasificaría por decreto, p. ej. Alternativo → Mixtos sin evidencia). Una familia activa con naturalezas no adyacentes sigue sin tocar y con AVISO. El AVISO de consistencia post-corrección mira solo miembros activos; las familias inconsistentes solo por fondos retirados se cuentan en una línea aparte. Simulado en vivo: Allianz Best Styles AT → Mixtos, CG GLB ALLOC → Mixtos, Muzinich Short Duration HY → Renta Fija Corto Plazo. `_KNOWN_HETEROGENEOUS_STEMS` (supresión del AVISO) se indexa por raíz normalizada, nunca por `fund_family_id` (el builder reasigna los `FAM_xxxxxx` en cada ejecución).

**Hedging_Policy.** (1) `kiid_parser.ES_UNHEDGED` casaba `no está cubierta` dentro del texto estándar PRIIPs del régimen de compensación ("dicha pérdida no está cubierta por ningún régimen de compensación…") y, evaluado antes que `ES_HEDGED`, marcaba UNHEDGED clases cuyo texto dice "clase con cobertura cambiaria": 14 fondos; ahora se excluye ese texto y el parser coincide con el detector canónico en todos. El upsert usa `COALESCE`, así que los ~394 fondos que dejan de recibir un UNHEDGED falso conservan su valor almacenado. (2) Los códigos de clase que acaban en H son señal de nombre: UNA definición (`classify_utils.HEDGED_CLASS_CODE_RE`) que usa la ruta que SÍ se persiste (`kiid_parser`, traza `HEDGING_FROM_NAME_CLASSCODE`) y el caracterizador (`Currency_Hedged` ya no se persiste desde v20, así que una señal solo ahí no llega a la BD): 28 fondos pasan a Hedged por esta vía, sin ningún contradicho. **Deriva visible:** `p1p2_cycle_report.py` imprime `Deriva de Hedging_Policy` (activo por defecto; `--no-hedging-drift` la omite): fondos activos con política almacenada distinta de Hedged que el parser ACTUAL deriva como HEDGED, con la misma función que persiste un pase P1 (`kiid_parser.derive_hedging_policy`: el texto KIID decide primero, el nombre después). La deriva la causan cambios de CÓDIGO, no KIID nuevos, así que mira todo el universo activo (no solo los fondos cuyo KIID cambió); lee los textos con cursor de servidor en lotes de 200 y desglosa fetch/detect/compare. Medido 2026-10-08: ~14 s (todo en las regex del KIID, no en compilarlas) para 2.552 fondos. **Presupuesto de 20 s** (`HEDGING_DRIFT_SLOW_S`): dentro de él es una línea INFO con el tiempo, el desglose y los fondos que derivan; solo superarlo es WARNING en el log y marca `[WARN lento]` en la línea (una degradación real: disco más lento, una regex que retrocede, un corpus que se duplicó). Nunca es punto de atención. Esperado tras un ciclo P1 completo: 0 (el COALESCE sobrescribe con el HEDGED no nulo).

**Refresco de atributos derivados (`--family-nature-refresh`).** La regla 4 reescribe SOLO `Fund_Nature`; perfil, estilo, calidad crediticia, duración, `heuristic_core`… conservan lo calculado con la naturaleza anterior, y un pase P1 normal revertiría primero la naturaleza por la evidencia propia del fondo. `run_block.py --family-nature-refresh --master-db` (implica `--nature-first`; incompatible con `--block`, `--list-isin`, `--sample`) recalcula solo los fondos ACTIVOS pendientes (`shared/family_refresh.py`: último `FAMILY_NATURE_CORRECTION` sin `FAMILY_REFRESH_DONE` posterior, comparado por `id`; excluye retirados y `WRONG_DOC`), conservando la naturaleza persistida de la familia (`apply_family_nature`), con texto en caché y sin descargas. La fila `FAMILY_REFRESH_DONE` se escribe **dentro de la misma transacción** que el upsert del fondo (`publish_fund(extra_log=...)`, escritura estricta): o se refresca y se marca, o ninguna de las dos cosas; no hay rollback de lote (cada fondo es independiente e idempotente: una interrupción en el fondo 7 no deshace los 6 anteriores y la siguiente ejecución reselecciona lo pendiente). `P1_discoverAllFunds.bat` lo ejecuta tras `fund_family_builder`. Una ejecución parcial no purga `fund_data_quality_issues` (la limpieza de filas obsoletas exige universo completo). **Puerta de P3:** `family_refresh_pending` (`data_freshness.family_refresh_check`) deja la cartera en STALE mientras quede algún activo pendiente; `--allow-stale` queda **auditado** (`shared/gate_bypass.py`): una fila `P3_STALE_BYPASS` (ALARM) en `ingestion_log` por check saltado y por fondo pendiente, antes de puntuar nada; si no se puede registrar, el override se rechaza. Cuando el propietario aplica `scripts/mig/fondos/migrate_audit_finding_p3_gate.py` (amplía el CHECK de `audit_finding.domain` con `p3_gate` y crea `control.v_p3_gate_bypass`), se escriben también filas en `audit_finding` sin cambiar código; el flag HIGH va a `control.cycle_flag` solo con telemetría activa. **Cierre:** `scripts/audit/p1/verify_family_refresh.py` (solo lectura; 0 limpio, 1 pendientes o familia activa multinaturaleza, 2 divergencias informativas volcadas por completo).

**Traspaso operativo (despliegue de este cambio).** Hasta que se ejecuta el refresco, la puerta de P3 queda en STALE por diseño (`family_refresh_pending`); el despliegue NO está completo hasta entonces. Secuencia, ejecutada por el propietario (son escrituras en producción; nadie la lanza por él ni la encola): (1) WSL vivo y `python -c "import psycopg"`; (2) `cd proyecto1` y `python run_block.py --family-nature-refresh --master-db` (solo caché, sin descargas; también lo hace `P1_discoverAllFunds.bat` tras el constructor de familias); (3) `python scripts/audit/p1/verify_family_refresh.py`: la primera línea debe decir `family_refresh_pending: 0 active funds` y el RC ser 0 o 2 (1 = parar: hay pendientes o una familia activa con dos naturalezas); (4) `scripts/launch/P3_buildPortfolio.bat --dry-run` ya no debe citar `family_refresh_pending`. Reparación puntual del incidente del 2026-10-08 (37 filas de `fund_master` reescritas por la ruta heredada por bloques): ver `FND-0239` en el backlog y `out/incident_20261008/README.txt`; va ANTES del paso (2).

## §6. Smoke test y catálogo de regresiones

### §6.1 Smoke test post-implementación

Antes de declarar un BL completado, ejecutar smoke test sobre 5–10 ISINs canónicos del defecto.
Si el ciclo regular no se puede ejecutar, simular el flujo en SQLite en memoria con datos
sintéticos (como se hizo en BL-53/54 fix arquitectónico).

El smoke test detecta el defecto COALESCE en menos de 30 segundos; ejecutarlo evita ciclos
completos infructuosos.

### §6.2 Coordinación LLM Opus / Sonnet

Si la sesión usa flujo Opus → Sonnet:

**Opus** (planificador) entrega un plan con:
- BL afectados con prioridad.
- Para cada BL: causa raíz, especificación de código (no solo descriptiva), módulo y línea aproximada.
- Lista de tests funcionales a producir.
- Restricciones aplicables citadas por número (R-X de `RESTRICCIONES_ARQUITECTURA.md`).
- Plan de migración SQL si aplica (R-2).

**Sonnet** (codificador) recibe el plan + documentos relevantes y debe:
- Leer `RESTRICCIONES_ARQUITECTURA.md` antes de tocar código.
- Reportar tensiones con restricciones antes de codificar.
- Validar AST tras cada edit (R-8).
- Producir tests (R-7).

### §6.3 Catálogo de regresiones históricas

| Ciclo | BL | Síntoma | Causa raíz | Restricción |
|-------|----|---------| -----------|-------------|
| 23/04 | BL-49 v1 | Currency_Hedged NULL persistente (728 fondos) | `detect_currency_hedged` no leía KIID | R-3 |
| 23/04 | BL-50 | Universe poblado, Geography NULL (110) | Sin inferencia direccional Universe→Geography | — |
| 23/04 | BL-52 | Universe='Country' con Geography=región (12) | Sin auto-corrección Country↔Regional | — |
| 23/04 | BL-53 | Sector_Focus en inglés (20) | Mapa Theme→Sector duplicado en 2 módulos | R-1 |
| 25/04 | BL-49 v2 | 7 fondos Hedged → Unhedged | (a) `_HEDGED` sin variantes EURH; (b) `\b` falla en EURHDG; (c) default sin `_ch_bd` | R-4, R-5 |
| 25/04 | BL-53/54 v2 | 20 fondos siguen en inglés tras Sonnet | COALESCE preserva valor stale; Sonnet añadió mapa duplicado en fund_writer | R-1, R-2 |
| 25/04 | BL-55 v1 | Inferencia Exit_Fee=0 captura solo 3/670 | Ventana global, no acotada al contexto | R-6 |

---

## §7. Guardas estáticas de dialecto (SQLite → Postgres) y protocolo de allowlists

Origen: el 2026-09-26 `P1P2_runCycle.bat` abortó en el primer ciclo posterior al cutover porque
`benchmark_loader.run_gap_analysis()` seleccionaba una columna no agregada con `GROUP BY` (SQLite lo
tolera, Postgres lanza `GroupingError`). Estaba en un tramo diagnóstico que solo se ejecuta tras una
carga real, así que ningún ensayo lo había ejecutado nunca. Un regex no puede decidir si SQL es
válido; el parser de Postgres sí, sin ejecutar nada (`EXPLAIN` planifica, no corre).

| Guarda | Fichero | Qué impide |
|--------|---------|-----------|
| Barrido EXPLAIN | `tests/test_sql_explain_sweep_pg.py` (+ `tests/_sql_sites.py`) | Toda sentencia que el código de producción ejecuta y que resuelve estáticamente se EXPLAINea contra el DDL real de `db/pg/`. Detecta `GroupingError`, función/columna/tabla inexistente, sintaxis. Las sentencias no resolubles (listas de columnas dinámicas) se fijan en un baseline de conjunto exacto y se EXPLAINean parcialmente con el fragmento dinámico sustituido por `NULL`. |
| SQL solo-SQLite acotado | ídem | `PRAGMA`, `INSERT OR REPLACE`, `datetime('now')`, `julianday`… solo dentro de funciones que bifurcan por dialecto. |
| INSERT idempotente | ídem | Todo `INSERT` en la ruta Postgres lleva `ON CONFLICT`, o es `DELETE`+`INSERT` de la misma tabla en la misma función, o su tabla figura como append-only. Es lo que hace seguro `P1P2_runCycle.bat --from N` (re-ejecuta el paso N completo). |
| `with conn:` | `tests/test_dialect_coverage.py` | En psycopg3 `with conn:` hace commit **y cierra** la conexión; usar `shared.db.db_transaction(conn)`. |
| Error SQL tragado | ídem | Un `except Exception` que traga una sentencia fallida sin `raise` ni `rollback()` deja abortada toda la transacción Postgres (`InFailedSqlTransaction` en cada sentencia posterior, lejos de la causa). Usar `fail_soft_block(conn)`, `execute_fail_soft()` o `conn.rollback()`. |

**Protocolo de allowlists** (`tests/_allowlist.py`). Cada entrada es `{clave: motivo}` y el motivo debe
citar un ticket del backlog (`FND-0123 …`) o empezar por `DESIGN:` seguido de una explicación real
(≥ 20 caracteres). Reglas: (1) una clave obsoleta (su destino ya no existe) **hace fallar** la suite;
(2) el mensaje de fallo imprime la línea exacta a añadir; (3) la evidencia de una exención va en el
mensaje de commit y se señala al operador para su revisión; (4) solo es exento un manejador cuya
conexión no puede ser Postgres (p. ej. una rama SQLite), nunca porque «normalmente funciona»;
(5) un hallazgo real se corrige en su módulo (P#7), no se exime. Añadir una exención es una decisión,
no un hábito.

**Reglas de precisión al escribir SQL portable:** `MIN()`/`MAX()` (o incluir la columna en el
`GROUP BY`) para toda columna no agregada; placeholders `%s` con la variante SQLite bajo
`is_postgres_connection(conn)`; el nombre de columna `window` es `window_label` en Postgres.
`get_connection()` registra un loader `numeric → float` para que `AVG()`/`SUM()` devuelvan `float`
como SQLite (el DDL vivo no tiene columnas NUMERIC).

## §8. Registro de kill-switches (generado)

Interruptores `*_ENABLED` de `shared/config.py` en orden de código. El bloque se regenera con `scripts/gov/repo/sync_agents_md.py` (`--write`); no se edita a mano. Un cambio de valor por defecto es un commit revisado, nunca un ajuste en caliente.

<!-- AUTO:BEGIN kill-switches-line -->
- `shared/config.py` — all constants: `SCHEMA_VERSION` (`"v27"`), `DOMAIN_VALUES`, `ATTRIBUTE_CATALOG`, kill-switches (`PRIIPS_COST_EXTRACTION_ENABLED`, `SHORT_HORIZON_SCORING_ENABLED`, `ROLLING_STATS_ENABLED`, `ROLLING_PCTILE_P3_ENABLED`, `MACRO_LEGS_CALIBRATED_ENABLED`, `MACRO_LEGS_SHADOW_ENABLED`, `PORTFOLIO_HYSTERESIS_ENABLED`, `P3_HYSTERESIS_SHADOW_ENABLED`, `P3_FEE_PENALTY_SHADOW_ENABLED`, `P3_BASELINE_SHADOW_ENABLED`, `P3_SHADOW_COMPARISON_DISPLAY_ENABLED`, `P3_FEE_AWARE_CLASS_ENABLED`, `GEO_MANDATE_FALLBACK_ENABLED`, `GEO_KIID_BENCHMARK_GUARD_ENABLED`, `GEO_FACTSHEET_TIER_ENABLED`, `P3_L1_PEER_FILTER_ENABLED`, `P3_L2_OVEREXTENSION_ENABLED`, `P3_L3_RECOVERY_MODULATION_ENABLED`, `P3_L4_FEE_PENALTY_ENABLED`, `P3_L5_NATURE_SCALE_ENABLED`, `P3_L6_CHASE_CONTROL_ENABLED`, `P3_SELECTION_HEALTH_ENABLED`, `ROTATION_COST_GATE_ENABLED`, `BENCHMARK_DECOMP_ENABLED`, `BENCHMARK_ROLE_ENABLED`, `INTER18_RECONCILIATION_ENABLED`, `DLA2_ARBITRATION_ENABLED`, `P3_MACRO_LEG_CHECK_ENABLED`, `PROMOTION_AUDIT_IDENTITY_GATE_ENABLED`, `FX_EXPOSURE_CONSTRAINT_ENABLED`, `FUND_DATA_ELIGIBILITY_ENABLED`, `P3_WRONG_DOC_EXCLUSION_ENABLED`, `P3_DATA_HOLD_ENABLED`, `P3_REPORT_SEAL_GATE_ENABLED`, `CREDIT_QUALITY_FACTSHEET_ENABLED`, `FACTSHEET_M1_FX_ENABLED`, `FACTSHEET_M1_CQ_ENABLED`, `FACTSHEET_M1_SRRI_ENABLED`, `FACTSHEET_M1_OGC_ENABLED`, `FACTSHEET_M1_NATURE_ENABLED`, `FACTSHEET_M1_FEE_ENABLED`, `FACTSHEET_M1_SECTOR_ENABLED`, `FACTSHEET_M1_IFOCUS_ENABLED`, `FACTSHEET_M1_ACCESS_ENABLED`, `FACTSHEET_M1_GEO_ENABLED`, `UNIVERSE_NAV_QUARANTINE_ENABLED`, `FACTSHEET_SYNC_ENABLED`, `P3_CLASS_ACCESS_ENABLED`, `CLASS_ACCESS_RESTRICTION_FILTER_ENABLED`, `P3_EXIT_TERMS_ENABLED`, `COST_RECOMPUTE_AUTO_ENABLED`, `ATTRIBUTE_GROUP_WRITE_ENABLED`, `ALARM_WATCH_GATE_ENABLED`, `DUPLICATE_FUND_GATE_ENABLED`, `DUPLICATE_FUND_IDENTICAL_NAV_ENABLED`, `P3_BUILDER_DUPLICATE_FUND_ENABLED`, `AUDIT_COMPLETENESS_CONTRACT_ENABLED`, `AUDIT_EXCEPTION_EVENTS_ENABLED`, `AUDIT_CANARIES_ENABLED`, `GOVERNANCE_ORCHESTRATOR_ENABLED`, `AUDIT_INCIDENT_LOOP_ENABLED`, `CODE_INTEGRITY_GATE_ENABLED`, `COST_DOMAIN_GATE_ENABLED`, `NAV_STALE_FLAT_ENABLED`, `NAV_CURRENCY_RELABEL_ENABLED`, `NAV_MONTHLY_FROM_DAILY_ENABLED`, `NAV_MONTHLY_DAILY_CHECK_ENABLED`, `NAV_VALIDATE_CCY_EXCLUDED_ENABLED`, `NAV_VALID_FROM_ENABLED`, `DATA_SUSPECT_ENABLED`, `RF_OPEN_ENDED_ARTICLE_GUARD_ENABLED`, `CREDIT_QUALITY_HIGHYIELD_TOKEN_ENABLED`, `KID_FORMAT_EN_UCITS_COST_SIGNALS_ENABLED`, `KIID_DEALING_FREQUENCY_ENABLED`, `DERIVATIVES_USAGE_PURPOSE_TEXT_ENABLED`, `HEDGING_RETRACTION_ENABLED`, `HEDGING_CLASS_TOKEN_ENABLED`, `ASSET_CURRENCY_CLASS_TAIL_ENABLED`, `ASSET_CURRENCY_FACTSHEET_ENABLED`, `ASSET_CURRENCY_FACTSHEET_COHERENCE_ENABLED`, `ASSET_CURRENCY_FACTSHEET_NULL_POLICY_ENABLED`, `P1_DQ_SIGNAL_DETAIL_ROWS_ENABLED`, `P3_REPORT_P1_QUALITY_ENABLED`, `REPORT_RECONCILIATION_ENABLED`, `ROLLING_WINDOW_COVERAGE_ENABLED`, `ROLLING_UNCOVERED_PRUNE_ENABLED`, `P2_STALE_ROW_SWEEP_ENABLED`, `YTD_METRIC_ENABLED`, `CLOSED_MONTH_12M_ENABLED`, `TRAILING_WINDOW_CLOSED_MONTH_ENABLED`, `NAV_DAILY_WEEKEND_REPEAT_DROP_ENABLED`, `MACRO_VIF_ITERATIVE_ENABLED`, `MACRO_FACTOR_CLEAN_ENABLED`, `PERSISTENCE_FIRST_LAST_NAV_ENABLED`, `CAPTURE_MONTH_END_ENABLED`, `PEER_PANEL_CACHE_ENABLED`, `ANNUALIZATION_INTERVAL_ENABLED`, `ANNUALIZATION_BY_DATES_ENABLED`, `NAV_MONTH_END_ALIGN_ENABLED`, `DEFLATION_MONTH_ALIGN_ENABLED`, `SORTINO_MIN_DOWNSIDE_COUNT_ENABLED`, `FX_CONTRIBUTION_EUR_VIEW_ENABLED`, `EUR_NAV_CONVERSION_ENABLED`, `FAMILY_VERSIONING_ENABLED`, `BACKLOG_INCIDENT_AUTO_APPEND_ENABLED`, `OFFICIAL_NAME_FAMILY_KEY_ENABLED`, `BACKLOG_AUTO_FORWARD_ENABLED`, `BACKLOG_AGENT_WRITES_ENABLED`, `BACKLOG_IMPACT_NOTES_ENABLED`, `BACKLOG_AUTO_REVOKE_ENABLED`, `BACKLOG_GITHUB_EVIDENCE_ENABLED`, `DELIVERY_IMPACT_SELECTION_ENABLED`, `DELIVERY_SHARDED_RUN_ENABLED`, `BACKLOG_REQUIRE_TICKET_ENABLED`, `RATIO_VOL_FLOOR_ENABLED`, `SHARPE_RF_PERIOD_MEAN_ENABLED`)
<!-- AUTO:END kill-switches-line -->

---

**FIN NORMAS DE IMPLEMENTACIÓN**

*Creado 2026-07-12. Absorbe: §3 (P-1/P-4) de `RESTRICCIONES_ARQUITECTURA.md` v1.0,*
*§7 de `PRINCIPIOS_DISENO.md` (v2 logging), §6 de `SEMANTIC_MODEL_CLASSIFICATION.md`,*
*§5 de `RESTRICCIONES_ARQUITECTURA.md`.*
