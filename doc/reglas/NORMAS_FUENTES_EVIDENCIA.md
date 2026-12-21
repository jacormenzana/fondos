# NORMAS_FUENTES_EVIDENCIA — Jerarquía de fuentes, evidencia documental y divergencias

**Canónico para:** qué fuente puede fijar el valor de un atributo de un fondo, en qué estado de evidencia, y qué produce un desacuerdo entre fuentes.
**Espejo máquina:** `shared/source_policy.py` (registro por atributo). `tests/test_source_policy.py` mantiene iguales este documento y el registro, y además
recorre `proyecto1/` y `shared/` para exigir que todo uso en producción de una fuente no KIID esté declarado, y el SQL de la selección para exigir que toda
columna de `fund_master` que lee tenga política o exención razonada (§8).
**Origen:** requisito del propietario (2026-12-06) y plan aprobado de FND-0482 (contrato del marco de evidencia de fichas). Tickets: FND-0482, FND-0483, FND-0484 (contrastes de la selección).

---

## §0. Ámbito, rango y lectura obligatoria

**Rango.** D-0 → P#1–P#11 → esta norma → R-1..R-8. `MODELO_SEMANTICO.md` sigue siendo canónico para **qué significa** un valor; esta norma lo es para
**quién puede fijarlo**. Ninguna de las dos repite a la otra: se citan.

**Lectura obligatoria** antes de tocar: extracción de documentos, clasificación de atributos, reconciliación entre fuentes, controles de calidad (DQ),
auditorías estadísticas y procesos de gobierno del dato. Un cambio que añada o mueva el uso de una fuente no KIID sigue la lista de §8.

**Fuera de ámbito** (un puntero cada uno):
- pertenencia al universo (cuarentena por NAV): `AGENTS.md`, "Second bounded P1 ← P2 read";
- costes (arbitraje PRIIPs / UCITS): `proyecto1/core/cost_arbitration.py` y `AUDITORIA_ESTADISTICA.md`;
- hechos que el KIID no contiene por naturaleza: las condiciones de comercialización de DB (mínimo de inversión en DB, comisiones aplicadas por DB). Su
  única fuente es la ficha DB (`silver.fund_distributor_terms`, FND-0475) y P3 los usa tras `P3_CLASS_ACCESS_ENABLED`. No hay jerarquía que aplicar.

---

## §1. Catálogo de fuentes y modos de uso

| Fuente (registro) | Autoridad | Qué describe | Cadencia | Almacén y linaje |
|---|---|---|---|---|
| `kiid_text` | **primaria** | el mandato declarado | por versión del KIID | `bronze.fund_kiid_metadata.raw_kiid_text`; el PDF nunca se borra |
| `fund_name` | primaria (impresa en el mismo documento) | señales del mandato en el nombre oficial | con el catálogo / KIID | `silver.fund_master` (`fund_name`, `official_fund_name`) |
| `kiid_benchmark` | primaria (impresa en el KIID) | el índice declarado | por versión del KIID | `fund_master.benchmark_declared`; fila `source='KIID'` de `fund_benchmarks` |
| `factsheet_db` | **secundaria** | la **exposición observada** (cartera, divisas, ratings) y las condiciones de DB | mensual (FMDB) | `silver.fund_factsheet_profile` / `_breakdown` / `_holding`, texto en `bronze.fund_factsheet_text` (una fila por SHA del PDF), estado en `control.factsheet_sources` |
| `morningstar` | secundaria | la asignación del fondo según Morningstar | con la carga de benchmarks | fila `source='MORNINGSTAR'` de `fund_benchmarks` |
| `p2_realized` | secundaria (lectura acotada P1 ← P2) | el comportamiento realizado (banda de volatilidad) | cada corrida de P2 | `fund_metrics.srri_nav` |
| `default`, `regulatory` | **no es evidencia** | un valor puesto por una regla (por naturaleza o por norma regulatoria) | cada pase | la columna `*_source` lo dice |

La ficha de la gestora (`FGES`) no se descarga: solo sirve para validar a mano.

**Semántica del atributo** (`semantics` del registro). `DECLARED`: el atributo describe el mandato declarado, así que el KIID responde mejor.
`EFFECTIVE`: describe la exposición efectiva, así que una fuente de exposición puede responder mejor y esa diferencia se registra como excepción con
decisión del propietario (§6). `UNDECIDED`: el propietario aún no lo ha decidido; mientras tanto no hay escritura secundaria.

**Dos modos de uso de una fuente secundaria, desacoplados:**
- **M1, validación cruzada.** Activo cuando el valor primario está `EVIDENCED`. Compara y, si la diferencia supera la materialidad del atributo, registra una
  divergencia (§4). **Nunca escribe el atributo.**
- **M2, clasificación secundaria.** Activo solo en los estados que la política del atributo admite (`allowed_states`) y solo si la fuente es usable (§3).
  Escribe el valor con su propia fuente en la columna `*_source`.

---

## §2. Estados de evidencia (definición formal de "falta de evidencia")

| Estado | Significado | ¿Se guarda? |
|---|---|---|
| `EVIDENCED` | una señal primaria reproduce el valor | sí |
| `DEFAULT` | el valor lo puso una regla (por naturaleza, por defecto): **no es evidencia** | sí |
| `INDETERMINATE` | se leyó la fuente primaria y sus señales se contradicen o no dicen nada específico | **no**: es un estado **en memoria** de un pase; antes de persistir se convierte en `default` o en NULL |
| `NOT_DISCOVERED` | NULL (P#10: "no descubierto") | sí (NULL) |
| `UNREPRODUCED` | un valor guardado que ninguna señal actual reproduce (reglas antiguas) | sí |
| `SECONDARY_HELD` | un valor guardado que escribió una fuente secundaria (M2) | sí |
| `WRONG_DOC` | el documento no es del fondo | sí |

- Un centinela de P#10 (`Global`, `MCY`, `Broad`) es `EVIDENCED` solo si lo produjo una señal; si lo puso una regla es `DEFAULT`.
- **Regla de construcción:** M2 no actúa nunca en `EVIDENCED` ni en `WRONG_DOC`. Actúa en `UNREPRODUCED` solo donde la política lo lista.
- **Transición de `SECONDARY_HELD`:** el valor se retiene sin revertir en silencio mientras la fuente primaria no esté `EVIDENCED`. Cuando un KIID aporta
  evidencia, el valor primario sustituye al secundario en el mismo pase, con su propia fuente; esa sustitución no es una divergencia. M1 corre después en el
  mismo pase y registra divergencia solo si la edición utilizable de la ficha discrepa del nuevo valor primario.

**Equivalencia exacta con las columnas existentes** (`SOURCE_VALUE_STATE` en el registro; el test la compara con las listas `CHECK` de `db/pg/20_silver.sql`):

| Columna | Literal → estado |
|---|---|
| `geography_source` | `kiid`, `name`, `mandate`, `index` → `EVIDENCED`; `default` → `DEFAULT`; `unreproduced` → `UNREPRODUCED`; `wrong_doc` → `WRONG_DOC`; NULL → `NOT_DISCOVERED`. El literal `factsheet` (→ `SECONDARY_HELD`) llegará con la DDL de FND-0442 |
| `credit_quality_source` | `kiid`, `name` → `EVIDENCED`; `regulatory`, `not_applicable` → `EVIDENCED` (estructural: ninguna secundaria actúa); `default` → `DEFAULT`; `factsheet` → `SECONDARY_HELD`; NULL → `NOT_DISCOVERED` |

---

## §3. Jerarquía y regla general (principios 1 y 2)

1. **La fuente primaria manda.** El KIID/KID, con lo que imprime (texto, nombre oficial, benchmark), es la fuente autorizada de todo atributo que cubre.
2. **Una fuente secundaria nunca sobrescribe un valor `EVIDENCED`**, salvo una excepción registrada con decisión del propietario (§6, §7).
3. **Cuándo actúa una secundaria (M2):** solo en un estado admitido por la política del atributo (`DEFAULT`, `NOT_DISCOVERED`, `INDETERMINATE`,
   `SECONDARY_HELD` para reevaluar su propio valor) y solo si es **usable**. El orden de evaluación es el de la plantilla de FND-0482
   (`shared/factsheet_evidence/tier.py`; `Credit_Quality` es su configuración `credit_quality_tier`, N = 1):
   validez de la edición → `min_consecutive_editions` → frescura → retención sin reversión silenciosa → umbral con histéresis → si nada aplica, el valor primario.
4. **Precedencia entre secundarias:** el orden de `secondary_sources` de la política. Actúa la primera candidata usable en un estado admitido.
5. **Atributo nuevo:** se añade como configuración y calibración sobre el marco de FND-0482, **nunca como una capa nueva a medida**. Las piezas:
   - la configuración del nivel es un `TierSpec`;
   - la verdad de referencia usa muestras selladas y estratificadas (`ground_truth.py`): retención primero, apertura con el marcador de
     congelación y suelo de `n_changed` con reposición desde la reserva;
   - la réplica es fiel a COALESCE, con un CSV por combinación de interruptores (`replay.py`).
6. **Sin columna `*_source` no hay M2** (§5).

**Geography, escrito explícitamente:**
- M1 (FND-0484, tras `FACTSHEET_M1_GEO_ENABLED`, ON desde 2026-12-07 por orden del propietario) juzga el eje de desarrollo: un par no emergente (`Global` / `Europe` / `North America` / `Japan` con `Global/Mixed` o `Developed`) que una señal primaria del pase reproduce (`geography_source` `kiid` / `name` / `mandate` / `index`) registra `GEO_SRC_DIVERGENCE` (INFO) si la cuota emergente de la última edición utilizable alcanza el T_em de su grupo de naturaleza (`FACTSHEET_M1_GEO_T_EM_BY_GROUP`: renta variable 0,344, bonos 0,9816, mixtos sin umbral = silencio; calibración FND-0442, log 3642); distancia cuota / T_em, materialidad 1,0. Un par emergente, Asia-Pacífico u otra región se abstienen (dirección sin calibrar). Nunca toca el valor (propietario, FND-0442 log 3643).
- M2 actúa solo en `NOT_DISCOVERED`, `INDETERMINATE` o `DEFAULT` (hoy 393 fondos `default` en el universo), con `min_consecutive_editions = 2` y un límite de
  frescura. Con una sola edición es sombra: evidencia que no escribe. La escritura secundaria guarda `geography_source = 'factsheet'`.

---

## §4. Divergencias entre fuentes (principio 3)

**Regla.** Si las dos fuentes aportan valor y difieren más allá de la materialidad del atributo, **se persiste el valor primario** y la divergencia se registra.

**Catálogo cerrado de códigos** (derivado del registro, `DIVERGENCE_CODES`; también en `NORMAS_IMPLEMENTACION.md` §4.13):

| Código | Nivel | Atributo | Estado |
|---|---|---|---|
| `CQ_SRC_DIVERGENCE` | INFO | `Credit_Quality` | construido (FND-0484, sobre el nivel portado de FND-0402), tras `FACTSHEET_M1_CQ_ENABLED` (ON desde 2026-12-06, orden del propietario); materialidad `exact` en pasos IG < Mixed < High Yield (calibrada: 3 de 92) |
| `GEO_SRC_DIVERGENCE` | INFO | `Geography` | construido (FND-0484), tras `FACTSHEET_M1_GEO_ENABLED` (ON desde 2026-12-07, orden del propietario); un par no emergente evidenciado cuya última edición de la ficha tiene una cuota emergente igual o superior al T_em de su grupo de naturaleza (distancia cuota / T_em, materialidad 1,0); mixtos y los pares emergentes se abstienen |
| `FCY_SRC_DIVERGENCE` | INFO | `Fund_Currency` | construido (FND-0484, `proyecto1/core/source_m1.py`), tras `FACTSHEET_M1_FX_ENABLED` (ON desde 2026-12-06, orden del propietario); materialidad `exact` (calibrada: 5 de 2.937, `doc/audit/SOURCE_M1_FND-0484.md`) |
| `HDG_SRC_DIVERGENCE` | INFO | `Hedging_Policy` | construido, mismo interruptor; materialidad `exact` sobre la marca de cobertura de la propia clase presente (calibrada: 14 de 195) |
| `ACY_SRC_DIVERGENCE` | INFO | `Asset_Currency` | construido, mismo interruptor; materialidad **sin calibrar** (no emite): el primario del nombre devuelve la divisa de la clase (registro de FND-0484) |
| `SRRI_SRC_DIVERGENCE` | INFO | `SRRI` | construido (FND-0484), tras `FACTSHEET_M1_SRRI_ENABLED` (ON desde 2026-12-06, orden del propietario); materialidad **2 o más pasos** del SRI (un paso es ruido de desfase entre ediciones mensuales), solo con un KID PRIIPs (la ficha imprime el SRI; un SRRI UCITS es otra escala) y con el SRRI extraído en el pase (CONFLICT se abstiene); medido: 7 de 2.626 |
| `OGC_SRC_DIVERGENCE` | INFO | `Ongoing_Charge` | construido (FND-0484), tras `FACTSHEET_M1_OGC_ENABLED` (ON desde 2026-12-06, orden del propietario); distancia relativa abs(a − b) / max(a, b) entre el ratio del pase (`cost_scale.resolve_ongoing_charge`, fuente distinta de `none`) y `ogc_pct` / 100 de la ficha; solo con un KID PRIIPs (un OCF UCITS es un documento anterior); materialidad **0,10** (orden del propietario); medido: 54 de 2.835 |
| `NAT_SRC_DIVERGENCE` | INFO | `Fund_Nature` | construido (FND-0484), tras `FACTSHEET_M1_NATURE_ENABLED` (ON desde 2026-12-06, orden del propietario); la parte de los activos con clase del desglose de la ficha (renta variable, bonos, liquidez) que contradice la naturaleza (1 − cuota de renta variable para Renta Variable; la cuota para RF y Monetario); Mixtos, Alternativo, Estructurado y Restantes se abstienen; solo cuando el voto documental del clasificador da la naturaleza final; materialidad **0,75** (orden del propietario); medido: 17 de 2.094. Nunca escribe la naturaleza |
| `FEE_SRC_DIVERGENCE` | INFO | `One_Off_Fees` | construido (FND-0484), tras `FACTSHEET_M1_FEE_ENABLED` (ON desde 2026-12-06, orden del propietario); la comisión de entrada aplicada por DB (`fund_distributor_terms.entry_applied_pct`) supera la máxima del KID, en puntos porcentuales (cobrar menos nunca diverge); solo con un KID PRIIPs y con la máxima extraída en el pase; materialidad 0; medido: 1 de 2.157 |
| `SECT_SRC_DIVERGENCE` | INFO | `Sector_Focus` | construido (FND-0484), tras `FACTSHEET_M1_SECTOR_ENABLED` (ON desde 2026-12-06, orden del propietario); la mayor cuota, entre los sectores GICS del desglose de la ficha, de un sector FUERA de los que cubre el foco declarado; solo Renta Variable y solo cuando la cadena documental (`fund_characterizer.documentary_focus`) da el valor final; materialidad **0,9** (orden del propietario); medido: 18 de 312 |
| `IFOC_SRC_DIVERGENCE` | INFO | `Investment_Focus` | construido (FND-0484), tras `FACTSHEET_M1_IFOCUS_ENABLED` (ON desde 2026-12-06, orden del propietario); la mayor cuota de un sector GICS en el desglose de la ficha de un fondo declarado `Broad`; solo Renta Variable; `Broad` es el valor por defecto sin tema, juzgado solo por la excepción `EXC-IFOC-BROAD`; `Sector` / `Thematic` se abstienen (los juzga `SECT_SRC_DIVERGENCE`); materialidad **0,9** (decisión del propietario, log 3610) |
| `ACC_SRC_DIVERGENCE` | INFO | `Class_Access_KID` | construido (FND-0484), tras `FACTSHEET_M1_ACCESS_ENABLED` (ON desde 2026-12-06, orden del propietario); brecha relativa abs(a − b) / max(a, b) entre la inversión mínima inicial que declara el texto KID del pase (`kid_access_terms`) y el `min_initial` de la última ficha DB, solo con la misma unidad (divisa ISO o participaciones); dos hechos distintos, comparados, nunca fusionados; la restricción de inversor no tiene contraparte DB; materialidad **0,5** (orden del propietario); medido: 8 de 257 |

- Las demás políticas de §7 no tienen código todavía: se añadirá cuando exista su emisor (FND-0484), nunca antes. Un código construido con la
  materialidad sin calibrar (`planned:`) no emite aunque su interruptor esté ON (`source_policy.m1_may_emit`).
- `asset_class` del benchmark: un desacuerdo KIID frente a Morningstar **no es un defecto** (decisión del propietario 2026-09-26); no hay código, las reglas
  SC-H ponderan ambas señales.

**Nivel `INFO`, nunca `WARN`.** Toda incidencia DQ eleva `Data_Quality_Flag` a su nivel máximo (`DATA_QUALITY_SEVERITY`: `WARN` = 2, `INFO` no tiene rango)
y `fund_family_builder` usa un `Data_Quality_Flag` `WARN` para arbitrar el `Fund_Nature` de una familia, que llega a los grupos de pares y límites de P3.
Una divergencia a `WARN` movería la selección por un camino oculto. Pasar un código a `WARN` es una decisión del propietario tras medir el recuento y el
efecto en el constructor de familias.

**Materialidad.** Mandato declarado no es exposición: un fondo "Europa" con un 10 % en EE. UU. no es un defecto. Cada código tiene un umbral calibrado por
el módulo `calibrate` de FND-0482. Mientras no esté calibrado, el código está planificado y no se emite.

**Ciclo de vida.**
- `silver.fund_data_quality_issues` es estado **actual**, reconstruido en cada ciclo (borrado e inserción por ISIN, barrido de filas antiguas): la fila
  `(isin, código)` dice que la divergencia existe **ahora**. Su mensaje lleva los dos valores, las dos fuentes, el `as_of` de la edición, la regla y la versión
  del extractor.
- Una nueva edición divergente reescribe la fila actual. Una edición convergente no deja fila (contrato de la tabla) y escribe una línea
  `<PREFIJO>_SRC_CONVERGED` en `ingestion_log`.
- **Historia, sin DDL: `ingestion_log`** (decisión del propietario 2026-12-06, FND-0484 registro 3586). Por ciclo, una línea por fondo y código con paso
  `SOURCE_M1`, nivel INFO, en esa tabla solo de inserción. `control.audit_finding` **no** guarda divergencias de fuente: su `domain` tiene un CHECK y
  `value` / `reference_value` son numéricos, así que un par categórico no cabe sin DDL.
- **Formato del registro (trazabilidad auditada):** el mensaje es un registro estructurado `[<CÓDIGO>] clave=valor ...`. Las claves son fijas y van en
  este orden: `v isin attribute outcome primary primary_source secondary secondary_source as_of distance materiality rule extractor`. Cada valor va en
  JSON: texto entre comillas, número sin comillas y `null` si falta. El mensaje DQ es el mismo registro, precedido de `[<ISIN>] `.
  `shared/factsheet_evidence/divergence.parse_record` lee cualquier línea de vuelta a un diccionario, y rechaza una línea incompleta o de versión
  desconocida. Un cambio de claves sube `v`.
- "Resuelta" se deriva de esa historia; **nada de la historia se borra**.
- El informe muestra la fuente junto al valor.

**Acciones automáticas prohibidas:**
- escribir un valor de la ficha sobre un valor `EVIDENCED` (fuera de una excepción registrada);
- corregir con SQL a mano (P#7);
- revertir en silencio un valor `SECONDARY_HELD`;
- borrar historia de `ingestion_log` o de `control.audit_finding`;
- usar una divergencia en P3 sin ticket propio y evidencia PIT;
- derivar `Fund_Nature` de la ficha;
- una escritura M2 en un atributo sin columna `*_source`.

---

## §5. Trazabilidad (principio 4)

Toda decisión debe poder reconstruirse a partir de seis elementos. Cobertura a 2026-12-06:

| Elemento | `Credit_Quality` | `Geography` | `Hedging_Policy` | `Asset_Currency` | `Fund_Nature` |
|---|---|---|---|---|---|
| Fuente usada | `credit_quality_source` | `geography_source` | falta (FND-0483) | `asset_currency_source` (FND-0483, columna aplicada 2026-12-08) | falta (FND-0483) |
| Evidencia documental | texto KIID / edición de la ficha | texto KIID / nombre / mandato / índice | texto KIID / nombre | texto KIID / nombre; ficha de una clase no cubierta de la familia (FND-0325 S4, activo desde 2026-12-12) | texto KIID / nombre / benchmark |
| Fecha de la evidencia | KIID: `fund_kiid_metadata`; ficha: `as_of` / `data_as_of` de la edición | KIID | KIID; ficha `as_of` en el log `BL66_HP_RETRACT` | KIID | KIID; `srri_nav` por corrida de P2 |
| Regla que clasificó | mensaje DQ `CQ_FACTSHEET*` / `ingestion_log` | `ingestion_log` | `BL66_HP_RETRACT` | `ingestion_log`; mensaje DQ `ACY_FACTSHEET*` | `NATURE_*` en `ingestion_log` |
| Confianza | no se guarda (FND-0482) | no se guarda (FND-0482) | no se guarda | no se guarda | `NATURE_LOW_CONFIDENCE` |
| Divergencias | `CQ_SRC_DIVERGENCE` (ON) | `GEO_SRC_DIVERGENCE` (ON) | `HDG_SRC_DIVERGENCE` (ON) | `ACY_SRC_DIVERGENCE` (construido, sin calibrar) | sin código |

Línea base del 2026-12-06 (universo, 2.942 fondos):
- `geography_source`: `kiid` 1.602, `name` 608, `default` 393, `mandate` 309, `index` 15, `unreproduced` 8, `wrong_doc` 5, NULL 2.
- `credit_quality_source`: `not_applicable` 2.070, `default` 695, `name` 95, `regulatory` 60, `kiid` 17; hay 5 valores sin fuente.

**Regla operativa sin columna `*_source`:**
1. El estado de evidencia se calcula **en memoria, en el mismo pase**, reevaluando las señales primarias de ese pase (texto KIID, nombre, benchmark KIID) antes
   de que actúe ninguna secundaria. Nunca se infiere del valor guardado.
2. **M2 está prohibido** hasta que exista la columna (FND-0483): la retención y la "no reversión silenciosa" necesitan saber que un valor guardado vino de
   una secundaria. M1 (solo divergencia) está permitido.
3. El test lo impone: una política con M2 activo o latente debe nombrar una columna `*_source` que exista en `20_silver.sql`.

**Atributos derivados.** Un atributo calculado a partir de otro hereda el estado de evidencia de su padre (`derived_attributes` del registro). Ejemplo:
`Investment_Universe` y `Development_Status` dependen de `Geography` (INTER-20, INTER-10); un relleno secundario de `Geography` hace secundarios también a
sus derivados.

---

## §6. Configuración por atributo (principio 5)

Cada atributo es una `SourcePolicy` en `shared/source_policy.py`, sin tocar el núcleo del marco:
- `semantics`;
- `primary`;
- `secondary_sources` (ordenadas);
- `allowed_states`;
- `source_column`;
- `m1_status` / `m2_status`;
- `divergence_code` / `divergence_level` / `materiality`;
- `derived_attributes`;
- `conflict_rule`;
- `code_sources`: las funciones **de decisión**, puras, nunca un envoltorio de una consulta SQL; el test lo comprueba;
- `feeders` / `loaders`: las funciones que leen la fuente y se la pasan a la decisión;
- `controls`: los interruptores de configuración y las reglas de auditoría de la política.

**Estados:**
- `enforced`;
- `enforced:<SWITCH>` (vivo, interruptor ON);
- `dormant:<SWITCH>` (construido, interruptor OFF);
- `planned:FND-nnnn`;
- `forbidden`;
- `not_a_defect`.

El test comprueba que el interruptor de un estado conmutado está como dice el estado. Cambiar el interruptor sin cambiar el estado en el mismo commit falla.

**Funciones auxiliares:**
- `secondary_may_act(atributo, estado, fuente_candidata, switches=...)` gobierna **solo** el flujo ordinario de M2. Con el interruptor omitido, un M2
  conmutado está OFF (falla segura).
- `active_exceptions(atributo, switches)` devuelve las excepciones vivas. El marco las evalúa aparte de M2 y deja registrado en el log cuál actuó.

**Excepción nueva:** solo con una decisión del propietario (fecha y ticket o log) escrita en §7, en el mismo commit que su entrada `SourceException`.

---

## §7. Tablas de políticas y excepciones (iguales al registro)

**Políticas** (columnas comparadas por el test: semántica, columna de fuente, M1, M2, código, columnas de `fund_master`):

| Atributo | Semántica | Primaria | Secundarias (orden) | M2 admitido en | Columna de fuente | M1 | M2 | Código de divergencia | Derivados | Columnas `fund_master` |
|---|---|---|---|---|---|---|---|---|---|---|
| `Credit_Quality` | EFFECTIVE | KIID, nombre | ficha | DEFAULT, NOT_DISCOVERED, INDETERMINATE, SECONDARY_HELD | `credit_quality_source` | enforced:FACTSHEET_M1_CQ_ENABLED | enforced:CREDIT_QUALITY_FACTSHEET_ENABLED | `CQ_SRC_DIVERGENCE` | — | `credit_quality` |
| `Geography` | DECLARED | KIID, nombre, benchmark KIID | ficha | DEFAULT, NOT_DISCOVERED, INDETERMINATE, SECONDARY_HELD | `geography_source` | enforced:FACTSHEET_M1_GEO_ENABLED | dormant:GEO_FACTSHEET_TIER_ENABLED | `GEO_SRC_DIVERGENCE` | Investment_Universe, Development_Status | `geography` |
| `Hedging_Policy` | DECLARED | KIID, nombre | ficha | — | — | enforced:FACTSHEET_M1_FX_ENABLED | planned:FND-0483 | `HDG_SRC_DIVERGENCE` | — | `hedging_policy` |
| `Asset_Currency` | EFFECTIVE | KIID, nombre | ficha | NOT_DISCOVERED, SECONDARY_HELD | `asset_currency_source` | enforced:FACTSHEET_M1_FX_ENABLED | enforced:ASSET_CURRENCY_FACTSHEET_ENABLED | `ACY_SRC_DIVERGENCE` | — | `asset_currency` |
| `Fund_Nature` | DECLARED | KIID, nombre, benchmark KIID | Morningstar, P2 realizado, ficha | — | — | enforced:FACTSHEET_M1_NATURE_ENABLED | forbidden | `NAT_SRC_DIVERGENCE` | — | `fund_nature` |
| `Benchmark_Asset_Class` | EFFECTIVE | benchmark KIID | Morningstar | — | — | not_a_defect | forbidden | — | — | — |
| `NAV_Valid_From` | DECLARED | KIID | ficha (`inception_date`, solo vía `EXC-NAVVF-LU-VINTAGE`) | — | — | planned:FND-0517 | planned:FND-0517 | — | — | — |
| `Fund_Currency` | DECLARED | KIID, nombre | ficha (`currency`) | — | — | enforced:FACTSHEET_M1_FX_ENABLED | forbidden | `FCY_SRC_DIVERGENCE` | — | `fund_currency` |
| `SRRI` | DECLARED | KIID | ficha (`risk_level`) | — | — | enforced:FACTSHEET_M1_SRRI_ENABLED | forbidden | `SRRI_SRC_DIVERGENCE` | — | `srri` |
| `Ongoing_Charge` | DECLARED | KIID | ficha (`ogc_pct`) | — | — | enforced:FACTSHEET_M1_OGC_ENABLED | forbidden | `OGC_SRC_DIVERGENCE` | — | `ongoing_charge_recurrent` |
| `One_Off_Fees` | DECLARED | KIID | ficha (condiciones DB: `entry_applied_pct`) | — | — | enforced:FACTSHEET_M1_FEE_ENABLED | forbidden | `FEE_SRC_DIVERGENCE` | — | `entry_fee_pct`, `exit_fee_pct` |
| `Investment_Focus` | DECLARED | KIID, nombre | ficha (desglose sectorial) | — | — | enforced:FACTSHEET_M1_IFOCUS_ENABLED | forbidden | `IFOC_SRC_DIVERGENCE` | — | `investment_focus` |
| `Sector_Focus` | DECLARED | KIID, nombre | ficha (desglose sectorial) | — | — | enforced:FACTSHEET_M1_SECTOR_ENABLED | forbidden | `SECT_SRC_DIVERGENCE` | — | `sector_focus` |
| `Class_Access_KID` | DECLARED | KIID | ficha (condiciones DB: `min_initial`) | — | — | enforced:FACTSHEET_M1_ACCESS_ENABLED | forbidden | `ACC_SRC_DIVERGENCE` | — | `investor_restriction`, `kid_min_initial`, `kid_min_ccy` |

Las siete últimas son hechos que el KID fija para la clase (`One_Off_Fees` y `Class_Access_KID` agrupan columnas de un mismo hecho). Su M2 está prohibido:
el KID es el documento regulatorio de la clase, y la ficha publica otro hecho (lo que DB cobra o exige) o la misma cifra con otra fecha. Abrirlo exige una
decisión del propietario (§6).

`NAV_Valid_From` (FND-0517) no es una columna de `fund_master`: es la fecha desde la que el NAV de una clase es suyo (`silver.fund_nav_valid_from`). Decide la fecha de lanzamiento de la clase que declara el KIID (`kiid_class_launch`); sin ella, la fecha de la ficha solo actúa por `EXC-NAVVF-LU-VINTAGE`.
Los estados REVIEW y FLAG nunca cortan; el NAV de bronze nunca se borra.

**Columnas de la selección exentas** (columnas comparadas por el test: la columna; el motivo es obligatorio):

| Columna | Motivo |
|---|---|
| `isin` | clave de identidad |
| `fund_name` | identidad y presentación; el nombre oficial es en sí una señal primaria (§1), no un atributo clasificado |
| `management_company` | la gestora la fija la carga de la lista maestra / catálogo (pipeline), no se extrae del KIID; la ficha no guarda gestora |
| `fund_family_id` | agrupación construida a partir de las clases (`fund_family_builder`), no un hecho con fuente |
| `srri_quality_flag` | marca de cómo se validó el SRRI; el SRRI tiene su política |
| `in_current_universe` | pertenencia al universo (lista maestra, cuarentena NAV): fuera del ámbito de esta norma (§0) |
| `data_quality_flag` | la salida DQ de P1, no un hecho del fondo |
| `created_at` | marca técnica de la fila |
| `benchmark_type` | sin contrapartida en la ficha DB; solo lo lee el estudio PIT `pit_p35a_prep` |
| `style_profile` | sin contrapartida en la ficha DB; solo lo lee el estudio PIT `pit_p35a_prep` |
| `strategy` | solo lo lee el bloque de avisos del informe (`report_warnings`, solo aviso: nunca selecciona, ordena ni bloquea); su infra-recuento de indexados es FND-0494 |
| `kid_exit_basis` | condición de salida que declara el KID (`kid_exit_terms.py`, FND-0495); la ficha DB no publica frecuencia de negociación, preaviso ni bloqueo con que compararla |
| `kid_dealing_interval_bd` | condición de salida que declara el KID (`kid_exit_terms.py`, FND-0495); la ficha DB no publica frecuencia de negociación, preaviso ni bloqueo con que compararla |
| `kid_redemption_notice_bd` | condición de salida que declara el KID (`kid_exit_terms.py`, FND-0495); la ficha DB no publica frecuencia de negociación, preaviso ni bloqueo con que compararla |

**Excepciones registradas** (columnas comparadas por el test: atributo y estado):

| Id | Atributo | Estado | Regla | Decisión del propietario |
|---|---|---|---|---|
| `EXC-CQ-PRUDENTIAL` | Credit_Quality | enforced:CREDIT_QUALITY_FACTSHEET_ENABLED | la ficha sube a `High Yield` un `Investment Grade` o `Mixed` derivado del nombre (HY_rated ≥ T_hy, con histéresis); un High Yield de nombre o KIID nunca baja | 2026-12-05, FND-0402: `Credit_Quality` = exposición efectiva, prudencial (filtro duro High Yield de Defensiva) |
| `EXC-HDG-KEEP` | Hedging_Policy | enforced:HEDGING_RETRACTION_ENABLED | la marca de cobertura de la propia clase en la ficha **conserva** un `Hedged` guardado que ninguna señal KIID / nombre / caracterizador reproduce; nunca crea ni cambia un valor | orden del 2026-12-05, FND-0325 (commit 404aad0; logs 3488-3489) |
| `EXC-IFOC-BROAD` | Investment_Focus | enforced:FACTSHEET_M1_IFOCUS_ENABLED | M1 juzga el `Broad` por defecto (sin tema detectado; un `DEFAULT`, que la sección 5 deja sin juzgar) contra la mayor cuota de un sector GICS de la ficha; solo una fila INFO, nunca escribe el foco | 2026-12-06, FND-0484 log 3610 (juzgar `Broad` a 0,9; medido: unos 30 fondos RV `Broad` por encima de 0,9 en un sector) |
| `EXC-NAT-ARB1` | Fund_Nature | enforced | un voto KIID que ninguna otra señal respalda cede ante dos señales independientes (nombre / benchmark KIID / `asset_class` de Morningstar) que coinciden en otra naturaleza, salvo que la volatilidad realizada encaje peor | FND-0288 (ARB-1), medido sobre todo el universo antes de adoptarlo |
| `EXC-NAT-SRRI-NAV` | Fund_Nature | enforced | P1 lee la banda de volatilidad realizada de P2 (`srri_nav`) para vetar o arbitrar `Fund_Nature`, nunca para derivarla; sin NAV, clasificación solo ex ante | aceptada 2026-07-17 (`AGENTS.md`, excepción acotada P1 ← P2; ámbito de P#6) |
| `EXC-BM-MORNINGSTAR` | Benchmark_Asset_Class | enforced | con las dos filas de `fund_benchmarks`, prevalece el `asset_class` de Morningstar (salvo que sea NULL) | 2026-09-26 (`MODELO_SEMANTICO.md` §7: las dos etiquetas responden a preguntas distintas) |
| `EXC-NAVVF-LU-VINTAGE` | NAV_Valid_From | planned:FND-0517 | sin fecha de lanzamiento de la clase en el KIID, la fecha de la ficha DB fija la fecha de validez del NAV solo donde la antigüedad del ISIN LU la corrobora (precisión fuera de muestra 89,6 %, bajo el listón del 90 % para una segunda señal) y no la supera en más de 2 años; otros prefijos: sin corte | 2026-12-21, decisiones S0 de FND-0517 (punto 1: LU aceptado al 89,6 % como excepción explícita; punto 2: FR rechazado) |

---

## §8. Cumplimiento, P3 / PIT y métrica de salida

**Al añadir o mover el uso de una fuente no KIID:**
1. Leer esta norma y la política del atributo en `shared/source_policy.py`.
2. Si decide un atributo: añadir la función de decisión a `code_sources` y sus lectores a `feeders` / `loaders`. Si solo ingiere, persiste, audita o informa:
   añadir una entrada razonada a `INGESTION_ALLOWLIST` de `tests/test_source_policy.py`.
3. Un interruptor o regla de auditoría de la familia de la ficha va en `controls` o en `CONTROL_ALLOWLIST`.
4. Si contradice §3, no se registra por cuenta propia: se informa al propietario, y solo una decisión suya crea una excepción.
5. Un código DQ nuevo o un cambio de nivel: rastrear antes a sus consumidores (`Data_Quality_Flag`, constructor de familias, informe mensual).

**Regla de la selección (obligatoria; propietario 2026-12-06, FND-0484).** Toda columna de `fund_master` que lea el camino de selección (P3: `proyecto3/src/`,
`scripts/launch/p3_*.py` y los módulos de `shared/` que importan) tiene **una** de estas dos cosas:
- una política de §7 que la gobierna (`columns`, su columna de fuente o un derivado) con un M1 contra la ficha DB de su mismo dominio o semántica:
  `enforced`, `dormant:<SWITCH>` (construido, interruptor OFF) o `planned:FND-nnnn` con ticket abierto; un M1 `not_a_defect` o `forbidden` no vale
  para una columna de selección;
- una exención razonada en `SELECTION_EXEMPT` (tabla de §7), cuando no es un atributo con fuente (identidad, pertenencia, marcas técnicas) o la ficha no
  tiene contrapartida.

Una lectura nueva sin ninguna de las dos hace fallar el test, igual que una exención que la selección ya no lee. El M1 de la selección se despliega en
FND-0484, tras cerrar FND-0442, por impacto en la selección: trío FX (`Fund_Currency`, `Hedging_Policy`, `Asset_Currency`) → `Credit_Quality` →
`Fund_Nature` → `SRRI`, gastos y comisiones. Todas las filas son `INFO` y se emiten solo con su umbral de materialidad calibrado empíricamente. NORM-021 (el
recuento agregado KIID frente a ficha de `p1_factsheet_sync`) está retirado (propietario, 2026-12-07): los pares de atributos gobernados tienen filas de
divergencia `INFO` por fondo; los no gobernados (tipo de participación, horizonte, comisión pura) se miden a demanda con `scripts/audit/p1/factsheet_fields_audit.py`.

**Qué comprueba el test** (`tests/test_source_policy.py`):
- el escáner: todo uso de una fuente no KIID en `proyecto1/` y `shared/` está declarado. Incluye las constantes SQL de módulo y los llamantes de un
  `loader`, a un salto;
- el escáner de la selección: las columnas de `fund_master` (leídas de `20_silver.sql`) que nombra todo SQL literal del camino de selección que lee
  `fund_master` están gobernadas o exentas. Lee SQL literal (incluidas f-strings y concatenaciones): una consulta montada con el nombre de la tabla en una
  variable no se ve, así que se escribe con el nombre literal;
- las declaraciones nombran funciones que existen;
- las funciones de decisión son puras;
- el estado de cada interruptor;
- las listas `CHECK` de las columnas `*_source`;
- el nivel `INFO` y que `INFO` sigue sin rango;
- la igualdad de este documento con el registro.

**Cláusula P3 / PIT.** El backtest PIT usa los atributos estáticos de hoy en todas las fechas, una anticipación documentada (`pit_inputs.py`). Un relleno
secundario es exposición observada el mes pasado aplicada a todo el pasado, así que agranda esa anticipación. Un estudio PIT que use un atributo con valores
M2 debe:
- informar de la proporción de valores rellenados por la secundaria;
- correr el marco de sensibilidad con el interruptor OFF;
- extender esa sensibilidad a todos sus `derived_attributes`, informando aparte del efecto en la elegibilidad de `Investment_Universe`.

Un uso de una divergencia en P3 necesita su propio ticket y evidencia PIT (lección de FND-0479).

**Métrica de salida de esta norma:**
- 0 usos no declarados de fuentes no KIID (el test del escáner);
- toda política con M2 activo o latente tiene columna `*_source`;
- 0 columnas de selección sin política ni exención (el test de la selección).
