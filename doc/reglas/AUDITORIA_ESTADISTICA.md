# AUDITORÍA ESTADÍSTICA — Distribución de Atributos de Coste y Métricas P2

**Propósito:** Documento canónico de la auditoría estadística de distribuciones — evaluación del
modelo de 7 bloques, catálogo de indicadores, y especificación de un motor genérico que lo
automatice. Responde a «¿cómo se audita estadísticamente la calidad de un cálculo, no solo su
rango?».
**Dominio:** `auditStatisticalDataDistributionCostAttributes` (P1) ·
`auditStatisticalDataDistributionP2Metrics` (P2) · implementación en `shared/statistical_audit/`.
**Lectura obligatoria** antes de modificar cualquiera de los dos skills o el motor de auditoría
estadística.

**Estado (2026-09-13): Fases A–D completas** (§8), más el cierre de los huecos de alcance del
runner (PEER segmentation, los 2 pares de Bloque 2 sin cablear, `excess_return`/deflación para
Bloque 5) y la investigación completa de los dos hallazgos pendientes de la primera ejecución real
(§2.7). El motor está implementado en `shared/statistical_audit/` (11 funciones puras +
persistencia + 5 catálogos declarativos), ejecutable vía
`scripts/audit/stat/run_statistical_audit.py --domain costs|p2`, con persistencia real en
`audit_statistic`/`audit_finding` y comparación entre ejecuciones (`--compare-to`). Los tres
defectos de producción D1–D3 del motor de alertas (§2.5) están corregidos en código. Al cablear
`SCALAR_EQUALS_TIMESERIES` surgió un hallazgo mayor — un bug real de ingesta NAV que corrompía la
ventana de recuento-fijo-de-filas de `compute_rolling_rows()` — **corregido en código el mismo día,
en sesión de seguimiento autorizada explícitamente** (§2.7): `_write_nav_rows()` ya no acumula
filas por mes abierto. El saneado de las ~13.308 filas ya corrompidas en producción se **aplicó el
mismo día** (`scripts/mig/fix_nav_monthly_duplicate_months.py --apply`, autorización explícita del
usuario): 13.308 filas eliminadas, 0 pares `(ISIN, mes)` duplicados restantes (verificado con una
consulta de solo lectura independiente, no solo el resumen del propio script), `fund_nav_monthly`
queda en 661.279 filas totales, copia de seguridad previa en `db/fondos_backup_20260913.sqlite`.
La inconsistencia de ventana calendario-vs-recuento-de-filas entre `run_pipeline.py` y
`rolling_stats.py`, señalada inicialmente como fuera de alcance, se investigó, corrigió en código,
y **aplicó a los datos históricos ya persistidos** en la misma sesión (§2.7): afectaba solo a
10/3.707 ISINs (0,27%) con huecos mensuales preexistentes; `compute_rolling_rows()` ahora usa la
misma semántica de ventana por fecha calendario que `run_pipeline.py`, y sus ~20.620 filas de
`fund_metric_timeseries` ya corrompidas por la fórmula antigua fueron eliminadas y recalculadas
(3 de esos 10 ISINs quedan fuera por un defecto de escala no relacionado, ver §2.7). El saneado NAV
(13.308 filas) y el saneado de ventana (20.620 filas) están ambos aplicados y verificados — no
queda ningún recálculo pendiente por estos dos motivos. Lo que sigue abierto: función #12
(`reconcile_with_alerts`, bloqueada hasta confirmar que las alertas del motor reflejan ya los
fixes D1-D3), `periodic_return_variance`/`FROZEN_NAV_ZERO_VOL` (necesitaría releer NAV en bruto
dentro del motor), y el saneado de escala de los 3 ISINs vía `repair_nav_scale_20260719.py`, una
tarea aparte — ver el runner (`--help` o su docstring) para la lista exacta y actualizada de
huecos del motor, que se
imprime en cada ejecución.

---

## §1. Alcance y frontera con `pipelineP2Audit`

Las dos skills auditan **forma estadística**: momentos, vallas robustas de outliers, igualdad
cruzada entre métricas, concentración de moda/cero, plausibilidad de escala. La familia
`pipelineP1Audit` / `pipelineP2Audit` / `pipelineP1P2Audit` audita **fiabilidad operacional**:
cobertura NULL, staleness > 60 días, provenance/cohorte, delta de cobertura entre ejecuciones. Esta
frontera ya está bien trazada en ambas skills (`auditStatisticalDataDistributionP2Metrics.md` §1,
línea 11) y este documento no la modifica — la hereda.

Población auditada, verificada contra la base de datos en producción:

| Dominio | Tabla(s) | Filtro | Tamaño verificado |
|---|---|---|---|
| Coste (P1) | `fund_master` (11 columnas) + `fund_cost_schedule` (3 columnas) | `In_Current_Universe=1` | 2.930 fondos activos |
| Métricas (P2) | `fund_metrics` (escalar, 111 métricas) | idem, JOIN por ISIN | 1.588.052 filas, 486 grupos `(metric, horizon, real_flag, metric_version)` |
| Series (P2) | `fund_metric_timeseries` (5 métricas curadas × 5 ventanas × 2 signos) | idem | 31.705.170 filas |

---

## §2. Evaluación del modelo

### 2.1 Qué hace bien

El diseño de 7 bloques separa correctamente cuatro niveles de análisis — caracterización de
distribución (Bloques 1, 3), detección de individuos anómalos (Bloque 4), coherencia estructural
(Bloques 2, 5, 7) e integridad temporal (Bloque 6) — y esta separación debe conservarse.

Su mayor acierto es metodológico, no estadístico: **el Bloque 2 (igualdad cruzada) encuentra
defectos de binding que ningún control rango-a-rango puede ver.** La propia skill de coste cita un
hallazgo histórico de 663 fondos (`Exit_Fee_Pct == Management_Fee_Pct`) invisible en cualquier
tabla de distribución univariante — dos conceptos de coste distintos sosteniendo el mismo valor
solo puede ser un error de asignación de columna, nunca coincidencia. Esa es la contribución que
justifica el modelo completo.

La regla de snapshot transversal (§2 en ambas skills: operar sobre la última observación por
`(ISIN, metric, window, real_flag)`, nunca sobre historia mezclada) es correcta y evita conflactar
dispersión entre fondos con autocorrelación temporal dentro de un fondo — es una decisión ya
tomada correctamente en el motor de categorías existente
(`compute_category_snapshot`, `proyecto2/src/calculations/rolling_stats.py:279`), que agrupa por
fondo y toma la última fila (`.groupby([...]).last()`), no por fecha global máxima. Este patrón
debe reutilizarse literalmente, no reinventarse.

### 2.2 Debilidades — confirmadas contra el código y los datos en vivo, no solo teóricas

| # | Debilidad | Evidencia en este repositorio |
|---|---|---|
| W1 | Los nombres de métrica están hard-coded dentro del procedimiento, no en un catálogo separable de la lógica estadística | ambas skills listan pares/reglas inline en Markdown; cero código reutilizable |
| W2 | Población de Bloque 1/3/4 puede ser excesivamente agregada | `fund_metrics` mezcla 111 métricas en 486 grupos sin segmentación por `Fund_Nature`; el motor de categorías P2 ya segmenta así (`compute_category_snapshot`) pero el audit no lo reutiliza |
| W3 | Momentos (`skew`, `kurtosis`, `CV`) se calculan sin guardas | ver §2.3 — ejemplo real con `n=2.889` |
| W4 | Dos invariantes del Bloque 5 no son universales | `sortino ≥ sharpe` y `vol_ann>0 cuando return_ann≠0` — ver §2.4 |
| W5 | Sin dimensión run-to-run | ninguna skill compara la ejecución actual contra la anterior; una regresión que desplaza toda la población un 50% no dispara nada si cada valor individual sigue siendo plausible |
| W6 | Sin persistencia de hallazgos | cada ejecución es efímera; no hay tabla de findings, no hay comparación histórica (ver §6) |
| W7 | El motor operacional de alertas contra el que Bloque 4 reconcilia está roto en producción | ver §2.5 — 3 defectos verificados en vivo |

### 2.3 Ejemplo real — por qué los momentos necesitan `min_n` y guarda de escala

Verificado en `fund_metrics`, `metric='vol_ann'`, `horizon='since_inception'`, `real_flag=0`,
universo activo, `n=2.889`:

| Estadístico | Valor |
|---|---|
| p50 | 0.132 |
| p95 | 0.244 |
| max | **613.29** |
| skewness | 37.06 |
| kurtosis (Fisher) | 1394.97 |

Tres fondos (`LU2536454403`=613.29, `LU2536453348`=554.50, `LU2473381015`=123.48) — el 0.1% de la
población — bastan para inflar skewness/kurtosis del resto hasta hacerlos ilegibles. Ésta es
exactamente la firma de "contaminación de escala" que el Bloque 7 debe capturar (`> 5.0` es el
`_VOL_SANITY_CAP` ya definido en `proyecto2/src/calculations/srri.py:121`), y confirma que Bloques
3 y 7 no son redundantes: el Bloque 7 (bounds) filtra estos 3 casos antes de que Bloque 3
(momentos) los reciba. Calcular skewness/kurtosis **sin excluir primero las violaciones de bound
declaradas HARD/PLAUSIBILITY** es un error de secuenciación, no solo de guarda estadística.

### 2.4 Dos invariantes del Bloque 5 (coste y métricas) que no son universales

**`sortino ≥ sharpe`** — falso cuando el exceso de retorno es negativo: con `excess=-0.10`,
`vol=0.20`, `downside_dev=0.10` → `Sharpe=-0.50`, `Sortino=-1.00`, luego `Sortino < Sharpe` siendo
ambos cálculos correctos. La regla correcta, con idéntico numerador en ambos:
`excess_return > 0 → Sortino ≥ Sharpe`; `excess_return < 0 → Sortino ≤ Sharpe`.

*Corrección 2026-10-06 (FND-0234):* la mitad `< 0` tampoco era una invariante y la condición de signo
estaba mal formada. (1) El signo se calculaba como `return_ann − RISK_FREE_RATE_ANN` (4 %), pero P2
divide por el tipo libre de riesgo **alineado por fecha** (2,5 % en la mayoría de filas, 0,75 % en
`crisis_2022`): 4.332 de las 8.700 filas "infractoras" tenían en realidad numerador positivo. (2) Con
numerador negativo la desviación a la baja (semidesviación respecto al MAR sobre **todos** los
periodos) puede superar legítimamente a σ, porque `dd² ≤ σ² + (media − MAR)²`: las otras 4.368 filas
eran valores correctos (fondos muy por debajo del tipo libre de riesgo, p. ej. −40 % en `crisis_2008`).
Ahora: el signo es el del Sharpe almacenado (`sharpe > 0` ⇒ `Sortino ≥ Sharpe`, 0 violaciones en 23.000
filas) y `SORTINO_VS_SHARPE_DOWN` está retirada y sustituida por `SORTINO_DOWNSIDE_BOUND`:
`dd_implícita² ≤ vol² + 12·shortfall²`, con `shortfall = max(MAR − g, 0) + σ_m²/2` y el MAR recuperado
exactamente del par almacenado (`rf = return_ann − sharpe·vol`, sin suponer ningún tipo), calculado en
`shared/statistical_audit/ratio_bounds.py`. Validada contra las fórmulas reales de P2 con series
aleatorias (incl. ventanas de 12 puntos y fondos monetarios): 0 falsos positivos y detecta una
desviación a la baja corrompida; en vivo, 0 hallazgos. El exponente usa la más permisiva de las dos
convenciones de anualización (FND-0240: `annualized_return` cuenta puntos NAV, no intervalos), de modo
que la regla no cambia si esa convención se corrige.

**Anualización por fechas (FND-0253, `ANNUALIZATION_BY_DATES_ENABLED`, apagada por defecto).** Con la bandera activa los productores (P2,
`shared/annualization.py`) anualizan sobre el número de puntos de un NAV mensual *denso* equivalente al tramo primer..último mes natural
(idéntico al recuento de filas cuando no hay huecos) y la auditoría lo replica en `timeseries.scalar_window_cpi` /
`build_window_deflation_frame` (`_window_points`), de modo que `WINDOW_NOMINAL_IDENTITY` / `WINDOW_FISHER_IDENTITY` no reporten el cambio de
convención como un defecto. Solo se mueven los fondos con huecos internos de NAV; la prueba de seguridad es que una serie densa es idéntica
bit a bit con la bandera activa (`test_annualization_by_dates_fnd0253.py`, `test_pit_by_dates_fnd0253.py`).

*`SHARPE_EQUALS_SORTINO` (FND-0234, 2026-10-06):* las 25 coincidencias vivas no eran un defecto:
17 tenían un numerador ≈ 0 (`return_ann` a ≤ 0,1 pp del tipo libre de riesgo, ambos ratios ≈ 0, iguales
por aritmética) y 8 un numerador negativo, donde `dd/σ` cruza 1 de forma legítima
(`dd² = σ²(1−1/N) + (media−MAR)²`). Con numerador **positivo** `dd < σ` estrictamente, así que ahí sí
es la firma de "la desviación a la baja colapsó a la volatilidad total". La elegibilidad pasa a ser
"ambos ratios > `RATIO_ELIGIBILITY_FLOOR` (0,01)": 0 hallazgos en vivo, y un test con 4.500 series
aleatorias muestra que en datos correctos nunca hay igualdad con numerador positivo.

*`CAPTURE_UP_EQUALS_DOWN` (FND-0234, 2026-10-07):* las 10 coincidencias vivas **no** eran fondos
indexados (una primera lectura, equivocada, lo suponía): solo uno es un fondo índice; el resto son
fondos activos (Templeton Asian Growth, Pictet Japan, SISF Energy, JPM HY…). Sobre las 2.810 filas
`since_inception`, `|upside − downside| < t` se cumple en 0 / 0 / 1 / 5 / 10 / 55 / 131 filas para
`t` = 1e-9 / 1e-5 / 1e-4 / 5e-4 / 1e-3 / 5e-3 / 1e-2: una densidad suave (~10⁴ por unidad), es decir,
azar. Con la tolerancia de 0,001 se esperan ~10 coincidencias fortuitas, por encima de
`min_matches = 8`, y la regla saltaba siempre. Un denominador colapsado daría igualdad **a precisión
de float en muchos fondos a la vez** (0 filas por debajo de 1e-9). Se usa la tolerancia de identidad
`FLOAT_IDENTITY_TOLERANCE` (1e-4; ~1 coincidencia fortuita). Excluir los fondos con `capture_ratio`
≈ 1, que parecía lo natural, habría ocultado precisamente el defecto buscado: un denominador colapsado
deja `capture_ratio = up/down` exactamente en 1.

**`vol_ann > 0` cuando `return_ann ≠ 0`** — no es una imposibilidad matemática: una serie con
retorno periódico idéntico y distinto de cero produce `vol_ann=0` sin que la serie esté congelada.
La comprobación correcta ata volatilidad cero a **varianza de retornos periódicos**, no a
`return_ann`: `vol_ann==0 AND periodic_return_variance > ε → inconsistencia`.

**`return_ann_real ≤ return_ann_nominal` (`DEFLATION_ORDER`)** — solo vale en una ventana con
inflación positiva. La regla se condicionaba al YoY **de hoy** (+4,55 %), de modo que los 21 fondos
lanzados en primavera de 2008, cuya ventana `crisis_2008` termina en la caída del IPC de 2009
(−1,1 % … −0,06 % anualizado), daban un ALARM por un `real > nominal` correcto (FND-0234, 2026-10-06).
Ahora la elegibilidad es `window_cpi_ann > IPC_ELIGIBILITY_FLOOR`: la variación de IPC **de la propia
ventana de cada fila** (`timeseries.scalar_window_cpi`, que localiza la ventana con la misma
convención que `deflate_nav` y `build_window_deflation_frame`). Verificado con datos vivos: la ventana
así calculada reproduce el par real/nominal almacenado (identidad de Fisher) en 22.437 de 22.440
filas, y las 21 violaciones desaparecen; una inversión real sobre una ventana inflacionaria sigue
dando ALARM (test). `REAL_EQUALS_NOMINAL` usa la misma elegibilidad por fila.

**`REAL_EQUALS_NOMINAL` ya no se evalúa para `worst_month`, `max_dd` ni `sortino`** (FND-0234,
2026-10-07; `_POINT_OR_SATURATING_METRICS` en el runner). Medido en vivo (pares nominal/real con IPC de
ventana > 0,1 %): 1.212 / 236 / 31 coincidencias dentro de la tolerancia (1e-3), todas con deflactación
correcta. Para métricas **puntuales o de camino** (`worst_month`, `max_dd`) la diferencia real/nominal es
≈ |valor| × IPC del único mes (o episodio pico-valle) que las define: 0,1 × 0,2 % = 2e-4 < 1e-3, haga lo que
haga la ventana. `sortino` **satura** en ventanas muy por debajo del MAR (`crisis_2008`/`crisis_2022`,
retornos −5…−50 %): vale ≈ −1,2…−2 y apenas reacciona a un desplazamiento de IPC. El valor almacenado no
permite decidir, así que la regla no tiene poder y se retira para esas tres (como `vol_ann`, FND-0174);
sigue activa donde la brecha la fija el IPC de la ventana (`return_ann`, `sharpe`, `ret_vol_simple`), y la
corrección de la deflactación sigue cubierta por `DEFLATION_ORDER` y la identidad de Fisher.

**`REAL_EQUALS_NOMINAL_sharpe` ya no se evalúa en horizontes `crisis_*`** (FND-0252, 2026-10-11;
`_drop_crisis_ratio_rows`). El Sharpe es un cociente de dos magnitudes que el deflactor mueve a la vez: real ≈ nominal
ocurre con la deflactación aplicada. Medido en vivo (28.522 pares almacenados): las 13 filas que disparaban la regla eran
todas `crisis_2008`/`crisis_2022`, con retorno real 0,5–6,7 pp por debajo del nominal y volatilidad distinta, y el recuento de
|real − nominal| crece proporcionalmente a la tolerancia (5 / 18 / 39 / 156 / 564 / 2.051 bajo 1e-4 … 1e-1) sin pico en cero.
Fuera de crisis la regla conserva su poder, y un deflactor no aplicado en una ventana de crisis lo siguen detectando
`REAL_EQUALS_NOMINAL_return_ann`, `DEFLATION_ORDER` y `WINDOW_FISHER_IDENTITY`.
Efecto colateral del análisis (defecto real, otro AP): 506 pares de `worst_month` son idénticos a 1e-9
porque `deflate_nav` alinea con `merge_asof(backward)` contra un IPC fechado a fin de mes natural, y un
NAV de fin de mes hábil (29,1 % de las fechas) toma el IPC del mes anterior.

### 2.5 Defectos verificados en el motor de alertas operacional (`fund_metric_alerts`) — CORREGIDOS 2026-09-13

El Bloque 4 de la skill P2 exige "reconciliar contra `fund_metric_alerts`" para reportar solo
hallazgos incrementales. Verificado en producción, el motor que genera esa tabla tenía tres
defectos que invalidaban esa reconciliación tal como estaba especificada:

| # | Defecto | Evidencia en vivo (medida antes del fix) | Fix |
|---|---|---|---|
| D1 | `fund_metric_alerts.value` es NULL en el 100% de las filas | `14.674 / 14.674` filas con `value IS NULL` — `compute_alerts` (`rolling_stats.py:440`) lee `row.get("value")` pero `compute_category_snapshot` nunca emitía esa columna | `compute_category_snapshot` ahora añade `"value": v` a cada registro emitido |
| D2 | `reference_value` es NULL exactamente en las 612 filas ALARM | `235` de `DD_CAT_P03` + `377` de `RET_CAT_P05` — el motor construye `cat_p03`/`cat_p05` (`rolling_stats.py:434,438`) pero el snapshot solo emitía `cat_p10/p50/p90/p97` | `compute_category_snapshot` ahora calcula y emite también `cat_p03`/`cat_p05` |
| D3 | 2 de las 6 reglas de `ALERT_RULES` nunca disparan | `VOL_CAT_P90`/`VOL_CAT_P97` apuntaban a `window='rolling_6m'`, que tiene **0 filas** en `fund_metric_timeseries` (solo existen `rolling_1y/2y/3y/5y/10y`) | `ALERT_RULES` (`shared/config.py`) retargeteado a `window='rolling_1y'` — la ventana curada más corta que este motor puede ver; un alerta real sobre `rolling_6m` necesitaría una función separada que lea `fund_metrics` (metric_version `'d1'`), fuera de alcance de este fix |

Corregido en `proyecto2/src/calculations/rolling_stats.py` y `shared/config.py`
(commit pendiente de este mensaje de sesión), con 5 tests de regresión en
`proyecto2/tests/calculations/test_alert_engine_fix_20260913.py`. **Importante:** la tabla
`fund_metric_alerts` en producción sigue conteniendo las filas antiguas (rotas) escritas por el
código previo hasta que se ejecute un ciclo P2 real (`P2_calculateIndicators.bat` o
`run_pipeline.py`) — el fix cambia el código, no reescribe retroactivamente filas ya persistidas.
Por eso la función #12 (`reconcile_with_alerts`) sigue sin cablearse en el runner: reconciliar
contra la tabla actual reconciliaría contra datos aún obsoletos.

### 2.7 Investigación de los dos hallazgos pendientes (2026-09-13) — ambos resueltos

Los dos resultados marcados "necesitan investigación" en la primera ejecución real (§2.6 original,
ahora superado) han sido investigados hasta causa raíz. Ninguno de los dos era el defecto que
parecía a primera vista — cada uno reveló un error distinto en **el propio motor de auditoría**,
no en los datos:

**`VOL_ANN_EQUALS_SRRI_VOL` (100% de coincidencia) — el par nunca debió existir.**
`proyecto2/src/calculations/returns.py:annualized_volatility()` y
`srri.py:compute_srri()` calculan literalmente la misma fórmula
(`returns.std(ddof=1) * sqrt(12)`) sobre la misma serie NAV para `vol_ann(since_inception,
nominal)` y `srri_volatility`. Son idénticos **por construcción**, no por un bug compartido — el
par jamás habría podido detectar un defecto de binding tal como estaba especificado. Eliminado de
`catalog_pairs.py`; test de regresión
`test_statistical_audit_catalogs.py::test_vol_ann_srri_vol_formulas_are_identical_by_design` fija
la identidad para que una futura divergencia real (si algún día lo es) se note.

**`ANNUAL_EQUALS_TOTAL_AT_1Y` (87% de violación) — tolerancia demasiado estricta, mezclaba dos
fenómenos distintos.** Con datos reales: de 2.042 filas a horizonte 1 año, 1.778 (87%) tenían una
diferencia `< 0.06` puntos porcentuales entre `Annual_Impact_Pct` (redondeado a 1 decimal en el
KID, convención PRIIPs de "Reducción en el Rendimiento") y `Total_Costs_Pct` (precisión de 2
decimales) — ruido de redondeo, no un defecto. Las 264 filas restantes muestran diferencias de
hasta 20 puntos porcentuales, y corresponden a un subconjunto real y distinto: 447 fondos donde
`Total_Costs_Pct`/`Total_Costs_EUR` es **idéntico en todos los horizontes** de un mismo fondo
(matemáticamente imposible para un KID genuino — el coste acumulado a 5 años no puede ser igual al
coste acumulado a 1 año). Tolerancia corregida a `0.06` (justificada en el formato de publicación
regulatorio del KID, no una heurística de proximidad arbitraria) en `ANNUAL_EQUALS_TOTAL_AT_1Y` y
`ANNUAL_LE_ACCUMULATED`; verificado en vivo: 1.784→264 y 1.092→239 violaciones respectivamente.
**El defecto de 264/447 fondos permanece abierto** — es un hallazgo genuino de extracción de coste
(P1), no de este motor; requiere su propia investigación con las skills de coste
(`costP1AuditPipelineAndDiagCost`), fuera de alcance aquí.

**Banda de un año (FND-0278, decisión del propietario 2026-10-17).** A horizonte 1 el KID publica `Annual_Impact_Pct` y `Total_Costs_Pct` sobre bases ligeramente distintas (ACI con
un decimal; plantilla antigua que asume el rendimiento moderado del primer año en vez de 0 %), de modo que el par puede diferir más de 0,06 pp sin defecto de extracción. Medido sobre
2.076 filas de un año (198 fuera de 0,06 pp): 164 tienen anual/total en [0,956; 1,160], ninguna en [0,77; 0,95) ni en [1,20; 2,50), y las otras 34 (0,03 a 118) son errores de
extracción. `ANNUAL_EQUALS_TOTAL_AT_1Y` acepta además `KID_ONE_YEAR_RATIO_MIN..MAX` = 0,9 a 1,25 (`tolerances.py`) y `ANNUAL_LE_ACCUMULATED` acepta a horizonte 1 hasta MAX veces el
total; más allá de un año la relación sigue siendo estricta. La banda estrecha clasifica los datos de hoy igual que una de 0,8 a 2,0 pero no tolera una duplicación futura.

**Hallazgo mayor surgido al cablear `SCALAR_EQUALS_TIMESERIES` — bug real de ingesta NAV,
CORREGIDO 2026-09-13 (sesión de seguimiento, autorizada explícitamente).** Al cablear esta
comprobación (§4 #8, antes sin implementar) contra los 25 pares (metric, window) reales, la
divergencia entre el escalar de `fund_metrics` y la última fila de `fund_metric_timeseries` resultó
**casi universal** (p.ej. `sharpe|rolling_5y`: 5.768/5.768 fondos, 100%). Investigado hasta el
código y **re-verificado independientemente en la sesión de corrección** (no se dio por buena la
memoria de la sesión anterior sin comprobar contra el código actual):

- Ambas rutas de escritura leen la misma tabla (`fund_nav_monthly` vía `load_nav()`) — no es un
  problema de fuente distinta.
- `run_pipeline.py` recorta por fecha de calendario con una tasa libre de riesgo estática, mientras
  `compute_rolling_rows()` (`rolling_stats.py`) usa una ventana de **recuento fijo de filas** (12
  últimas) con una tasa libre de riesgo alineada por fecha — inconsistencia de diseño real,
  **deliberadamente fuera de alcance** de este fix (toca cálculo de métricas, no ingesta).
- **Causa raíz de la divergencia casi universal:** `_write_nav_rows()` (`nav_discovery.py:678-693`)
  hacía `INSERT OR IGNORE` sobre la PK real `(ISIN, Date)`, pero la clave semántica de una fila
  mensual es `(ISIN, YYYY-MM)`. Cada ejecución de ingesta durante un mes aún abierto insertaba una
  fila de fecha nueva en vez de sustituir la provisional anterior del mismo mes — y por ser
  `OR IGNORE` (no `OR REPLACE`), un mes ya **cerrado** podía quedar fijado para siempre en su
  primer valor provisional. Cuantificado en producción antes del fix: **6.876 pares (ISIN, mes)**
  con filas duplicadas, **13.308 filas sobrantes**, 99% concentradas en los 2 meses más recientes.

**Corrección aplicada:** `_write_nav_rows()` ahora hace `DELETE FROM fund_nav_monthly WHERE
ISIN=? AND substr(Date,1,7)=?` por cada `(ISIN, YYYY-MM)` que va a escribir, antes del INSERT —
mismo patrón ya usado por `_overwrite_nav_rows_monthly()` (`nav_discovery.py:744-761`, alcance
ISIN completo, usado en `RECALCULATE_MONTHLY`) pero acotado a los meses realmente escritos. Los 3
call-sites (`run_update`, `run_load` secuencial y paralelo) se benefician automáticamente sin
cambios propios. 8 tests de regresión nuevos en
`proyecto2/tests/discovery/test_nav_monthly_write_20260913.py` (incluye el caso "mes cerrado
fijado en valor provisional", más grave que el caso simple de mes abierto).

**Saneado de datos ya corrompidos — construido y APLICADO contra producción el mismo día**
(decisión explícita del usuario, tras backup): `scripts/mig/fix_nav_monthly_duplicate_months.py`,
dry-run por defecto, `--apply` para escribir. Secuencia seguida: backup completo de
`db/fondos.sqlite` a `db/fondos_backup_20260913.sqlite` (12,2GB); dry-run inmediatamente antes de
aplicar para confirmar que la línea base no había cambiado (seguía en 6.876 pares/13.308 filas);
`--apply`; verificación independiente con una consulta de solo lectura (no solo el resumen impreso
por el propio script) de que 0 pares `(ISIN, mes)` quedan duplicados — `fund_nav_monthly` queda en
661.279 filas totales. Suite completa P1 (1336 tests) + P2 (279 tests) re-ejecutada sin
regresiones tras el cambio de datos. Un ciclo P2 normal recalculará solo los ISINs afectados (el
fingerprint de entrada ya cambió; no hace falta tocar `CALC_VERSION`) — ese recálculo no se ha
disparado todavía, es la única acción de seguimiento pendiente.

**Reconciliación de la ventana calendario-vs-recuento-de-filas (2026-09-13) — RESUELTA.** La
inconsistencia señalada arriba entre `run_pipeline.py` (ventana por fecha calendario) y
`rolling_stats.py::compute_rolling_rows()` (ventana por recuento fijo de filas, `w` filas) se
investigó y cerró en la misma sesión de seguimiento. Antes de tocar código se cuantificó el
alcance real contra la BD en producción: de 3.707 ISINs con histórico NAV mensual, solo **10
(0,27%)** tienen algún mes calendario ausente en toda su historia (el resto, 3.697, tiene una fila
por mes sin huecos) — así que la inconsistencia solo puede producir un valor distinto de "rolling
1y" en esos 10 fondos, todos con huecos ya conocidos y preexistentes (30-70% de meses ausentes en
su historia, no un caso nuevo). Con esta población tan acotada, se decidió converger
`compute_rolling_rows()` a la misma semántica que ya usa `run_pipeline.py` (más correcta: "1 año" =
últimos 12 meses de calendario, no "últimas 12 filas disponibles" cuando faltan meses) en vez de
mantener las dos convenciones. **Corrección aplicada:** el bucle de ventanas en
`compute_rolling_rows()` (`rolling_stats.py`) sustituyó el recorte por índice fijo
(`start = i - w + 1`) por el mismo predicado que `run_pipeline.py` ya usaba para las métricas
escalares — `date > (fecha_del_punto - DateOffset(months=w))` — implementado con un puntero
deslizante de doble índice (`O(n)` por ventana, sin degradar rendimiento). Para el 99,7% de los
ISINs sin huecos el resultado es matemáticamente idéntico (verificado: los 70 tests preexistentes
de `test_rolling_stats.py` pasan sin cambios); para los 10 ISINs con huecos, un punto justo después
de un mes ausente ahora refleja correctamente una observación menos en su ventana de 12 meses, en
vez de estirarse hacia atrás un mes calendario extra para completar 12 filas. 2 tests de regresión
nuevos (`test_gap_month_excluded_from_window_by_calendar_date`,
`test_contiguous_series_matches_row_count_semantics`) fijan ambos comportamientos. Suite completa
P1 (1336) + P2 (281, incluye los 2 nuevos) verde.

**Aplicación a los datos históricos ya persistidos — también resuelta el mismo día, con una
lección arquitectónica importante.** El primer intento (`run_pipeline.py --isin <los 10> --force`)
reportó éxito (`status=OK`, `total_written=1118`) pero **no corrigió ni una sola fila** de
`fund_metric_timeseries`: verificado por `batch_id`, 0 de las ~20.620 filas existentes de esos 10
ISINs se reescribieron. Causa: `_write_timeseries()` usa `INSERT OR IGNORE` sobre
`(isin, metric, window, date, real_flag)` — deliberadamente *append-only* para no re-escribir 16,6M
filas en cada ciclo P2 incremental. Como el NAV de estos fondos no cambió (solo la fórmula), cada
fecha ya tenía una fila, así que el valor recalculado correctamente en memoria se descartó
silenciosamente. **Esto es sistémico, no específico de este bug:** ni un `--force` ni un futuro
`CALC_VERSION` bump corrigen retroactivamente una fila de `fund_metric_timeseries` ya persistida —
solo fechas nuevas hacia adelante. Ver
`feedback_timeseries_insert_or_ignore_blocks_recompute` en memoria para el detalle completo.

Secuencia correcta aplicada (mismo patrón que el saneado NAV): backup
(`db/fondos_backup_pre_windowfix_20260913.sqlite`) → `DELETE FROM fund_metric_timeseries WHERE
ISIN IN (<los 10>)` (20.620 filas, verificado 0 restantes) → re-ejecución de `run_pipeline.py
--isin <los 10> --force`. Verificado después: los 7 ISINs no afectados por el defecto de escala
(ver abajo) muestran el 100% de sus filas con el `batch_id` de hoy. Caso más extremo verificado
(`LU1663960000`, 69 meses ausentes de 102): `rolling_1y`/`rolling_2y` ahora producen
**correctamente cero filas** (este fondo nunca tiene suficientes observaciones dentro de una
ventana real de 12/24 meses) en vez de fabricar un valor estirándose años hacia atrás bajo la
lógica antigua; `rolling_3y`/`5y`/`10y` siguen calculando con normalidad. **3 ISINs quedan fuera de
esta corrección por diseño** (`LU2536454403`, `LU2536453348`, `LU2473381015`): `validate_nav()` los
rechaza antes de llegar al cálculo rolling por un defecto de mezcla de escalas ya conocido y no
relacionado ("saltos >8x") — su remedio es `repair_nav_scale_20260719.py`, una tarea aparte, no
abordada aquí.

### 2.8 Auditoría de tolerancias y detector de duplicación cross-horizon (2026-09-13)

**Auditoría de las 4 reglas con tolerancia `0.0001` sin auditar** (`OC_NOT_CONTAMINATED`,
`REAL_EQUALS_NOMINAL`, `SHARPE_EQUALS_SORTINO`, `SCALAR_EQUALS_TIMESERIES`), motivada por el
precedente de `ANNUAL_EQUALS_TOTAL_AT_1Y` (§2.7): medido un barrido de tolerancia
(0.0001/0.001/0.01/0.06) contra la BD en vivo antes de tocar ningún valor. Las tolerancias
auditadas se centralizaron en `shared/statistical_audit/tolerances.py` (constantes nombradas,
cierra la brecha P#11/R-1 donde `catalog_invariants.py` ya citaba un nombre
`ROUNDING_TOLERANCE_PP` que no existía como constante real). Tres clases distintas, nunca
conflacionadas:

- **Publicación regulada** (`KID_ROUNDING_TOLERANCE_PP=0.06`) — sin cambios, ya descrito en §2.7. Desde 2026-10-17 también gobierna `MGMT_LE_TOTAL` y `TXN_LE_TOTAL` (FND-0280/0285): los componentes son porcentajes ANUALES con 2 decimales y `ACI_RHP` el impacto sobre el período de mantenimiento con 1; además la regla solo se evalúa con `Cost_RHP_Years >= 1` (con un período de «1 día a 3 meses» el coste del período es una fracción del anual y un total 0 es correcto: medido, 36 de los 42 fondos con total 0 y un componente positivo tienen RHP < 1 año o sin dato; el resto, RHP ≥ 1 año, sigue marcado: defecto real de extracción).
- **Unidad publicada del ACI** (`ACI_PUBLISHED_UNIT_PP=0.10`, FND-0276/0277, 2026-10-17) — `ACI_1Y` y `ACI_RHP` se publican con UN decimal (±0,05 cada uno), así que su orden y su igualdad solo son decidibles a 0,10 pp. `ACI_AMORTISATION_ORDER` tolera una unidad (`ACI_ORDER_TOLERANCE_PP`; medido: 135→71 violadores, 59 a exactamente 0,1; los 71 restantes difieren ≥0,2 pp y siguen marcados). `ACI_MUST_AMORTISE` solo se evalúa si `Entry_Fee_Pct*100*(1-1/Cost_RHP_Years)` alcanza una unidad (`ACI_AMORTISATION_VISIBLE_PP`) y el texto del KID no imprime el par igual (`ACI_Equal_Pair_Printed`). **Corregido el 2026-11-13 (paquete B, orden del propietario):** `Entry_Fee_Pct` es un RATIO (0,05 = 5 %), no puntos porcentuales; la regla lo comparaba con puntos y NUNCA podía disparar (el barrido de FND-0276 leyó «≤0,0525 %» donde eran comisiones de hasta el 5,25 %). Con la unidad corregida marcó 3 fondos (LU1139789298, LU1251922891, LU1770914999) cuyos KID imprimen «1,7 % 1,7 %» y dicen que la comisión de entrada del 5 % es del distribuidor y no está en los costes mostrados: falsos positivos, por eso la misma evidencia de texto que `ACI_AMORTISATION_ORDER`. Hoy 0 violadores. `ANNUAL_LE_ACCUMULATED` / `ANNUAL_EQUALS_TOTAL_AT_1Y` NO cambian: la hipótesis «la identidad solo vale con rendimiento 0 % el primer año» no se sostiene (violación 9,6 % con la frase de 0 % frente a 11,9 % sin ella; LU1683489089 declara el 0 % y viola por 0,33 pp).
- **`ACI_RHP` frente a los componentes** (`ACI_RHP_VS_COMPONENTS`, `ACI_COMPONENTS_TOLERANCE_PP` = media unidad publicada, paquete B / FND-0034, decisión del propietario 2026-11-13) — ninguna regla veía un `ACI_RHP` almacenado que el KID contradice: 20 fondos guardaban la cifra de 1 año o un porcentaje de escenario (6,66 por 1,66 impreso; 11,88 por 2,4) y uno la línea de gestión (1,04 por 1,3). Banda: gestión + coste de transacción (`ACI_Components_Low`) hasta ese valor más el cargo de entrada y salida repartido en el período, multiplicado por `ENTRY_CHARGE_SPREAD_MAX_FACTOR` = 1,75 (`ACI_Components_High`; `shared/cost_rounding.aci_components_band`: UNA definición; la comisión de entrada `Entry_Fee_Pct` es un RATIO, `*_Fee_Pct_Max` un porcentaje entero). Se evalúa solo con componentes conocidos, sin comisión de rendimiento (su importe no se almacena), `Cost_RHP_Years >= 1` (por debajo, el KID imprime el coste del PERÍODO, no un anual) y cuando el texto del KID NO imprime el par almacenado (`ACI_Pair_Printed`, `text_evidence`, independiente del extractor). Un hueco de exactamente media unidad queda dentro (1,25 se imprime 1,3). Medido el 2026-11-13 sobre lo almacenado: 40 violadores; 13 son los fondos que el extractor corrige y 27 son incoherencias del propio documento o defectos de otro atributo (comisión de entrada no capturada) que se aceptan por causa. Límite conocido: no ve un valor almacenado que coincide con los componentes pero no con el KID (12 de los 25 fondos corregidos): para eso está la réplica antiguo-contra-nuevo del extractor sobre todo el universo.
- **Identidad de coma flotante** (`FLOAT_IDENTITY_TOLERANCE=0.0001`) — `OC_NOT_CONTAMINATED`
  (89→89→93→190 violaciones en el barrido) y `SHARPE_EQUALS_SORTINO` (173→401→2.092→8.575
  coincidencias de 43.766 elegibles) crecen de forma monótona y sin meseta al ampliar la
  tolerancia — el patrón opuesto al de `ANNUAL_EQUALS_TOTAL_AT_1Y` (caída-y-meseta, evidencia de
  una rejilla de redondeo real). Confirma que son pruebas de identidad, no de proximidad:
  `0.0001` ya era el valor correcto, no un default sin auditar. Mismo tratamiento aplicado, sin
  cambio de valor, a `SORTINO_VS_SHARPE_UP/DOWN`, `DEFLATION_ORDER` y `MONTH_SHARE_OVERFLOW`
  (mismo literal `0.0001`/`1.0001`, ahora referenciando la constante nombrada).
- **Magnitud derivada** (`IPC_ELIGIBILITY_FLOOR=0.001`) — `REAL_EQUALS_NOMINAL` solo tiene sentido
  cuando el IPC del periodo es lo bastante grande para que la deflación separe visiblemente
  `return_ann_real` de `return_ann_nominal`; `_ipc_eligibility()` ya usaba un suelo de IPC de
  `0.001` para la elegibilidad. Atar la tolerancia de comparación al mismo suelo (en vez de un
  epsilon sin relación) es la opción DRY (P#11): barrido en vivo (ipc_yoy=3,90%) mostró 26→348→
  3.317→16.121 coincidencias de 22.367 filas elegibles sin meseta natural por encima del propio
  suelo de elegibilidad, así que ese suelo es el único ancla justificable sin abrir una
  investigación dedicada aparte.

**`SCALAR_EQUALS_TIMESERIES` — auditada, encontrada sin solución de constante única, y root-caused
en la sesión de seguimiento (ver §2.9).** Un barrido más fino por métrica (`vol_ann`, `sharpe`,
`max_dd`, `return_ann`) mostró que la divergencia no converge a un suelo absoluto compartido: a
tolerancia=0.10, `sharpe/rolling_1y` sigue divergiendo en el 82,3% de las filas (diferencia
mediana=0,366) mientras `vol_ann/rolling_5y` baja al 0,4%. Un barrido de **tolerancia relativa**
(estilo `numpy.isclose`, ver §2.9) confirmó que tampoco funciona: incluso al 30% relativo, el
82,3%/97,7%/93,4% de `sharpe`/`sortino`/`return_ann` seguía divergiendo — la señal no era ruido de
escala, era un sesgo sistemático real. La investigación de causa raíz (§2.9) encontró dos causas
genuinas distintas (no una tolerancia mal calibrada): staleness de datos entre las dos tablas, y
una asimetría real de fórmula en el tipo libre de riesgo de Sharpe/Sortino. La segunda **se
corrigió en código** (`run_pipeline.py`, `CALC_VERSION` incrementado); la primera requiere el
recálculo P2 completo ya pendiente. La tolerancia de la regla permanece sin tocar (`0.0001`) —
corregir la causa raíz, no ensanchar el número, es la resolución correcta aquí.

**Detector de duplicación cross-horizon (`Total_Costs_Pct`/`Total_Costs_EUR`, defecto citado en
§2.7) — implementado.** `check_invariant` (función #9) es por-fila: no puede expresar "todas las
filas de este ISIN llevan el mismo valor", que es exactamente el defecto. Nueva función genérica
#17 `check_group_constancy(frame, rule)` (`shared/statistical_audit/group_checks.py`) — por grupo
(`group_column`), señala cuando `value_column` es no-nulo en ≥`min_group_size` filas y todos esos
valores no-nulos son idénticos; un grupo con menos filas no-nulas que `min_group_size` es
indecidible (excluido, no "aprobado" — misma disciplina P#1/R-4 de `check_invariant`). Catálogo
`catalog_group_checks.py` declara `TOTAL_COSTS_PCT_CONSTANT_ACROSS_HORIZONS` y
`TOTAL_COSTS_EUR_CONSTANT_ACROSS_HORIZONS` (agrupando por `ISIN` sobre `fund_cost_schedule`,
`min_group_size=2`); cableado en el runner (`_run_group_checks`, Bloque 5). **Solo detección** —
la reparación es una re-extracción acotada sobre texto KIID cacheado
(`--recompute-costs`, ver `reference_cost_recompute_cached` en memoria), fuera de alcance aquí.

**Reconciliación de la cifra de fondos afectados — RESUELTA en su mayor parte (2026-09-13).**
Medido en vivo (universo `In_Current_Universe=1`, `min_group_size=2`): **254** ISINs con
`Total_Costs_Pct` idéntico en todos los horizontes, **328** con `Total_Costs_EUR` idéntico (unión
de ambos: **328** — el subconjunto marcado por `Total_Costs_Pct` está contenido en el marcado por
`Total_Costs_EUR`). Esto es menor que la cifra de **447 fondos** citada en §2.7 al describir el
hallazgo original (ninguna consulta/script respalda esa cifra — confirmado por `grep` sobre todo
el repo, existe solo en prosa).

Diagnóstico dedicado (`scripts/diag/diag_cost_duplication_reconcile.py`, solo lectura, sin
escrituras; retirado el 2026-09-26 con el resto del tooling SQLite — recuperable en el historial de git) prueba dos hipótesis por relajación sucesiva de alcance, con diferencia de conjuntos
(no solo recuento) en cada paso:

| Alcance | ISINs marcados | Nuevos vs. anterior |
|---|---|---|
| Universo activo (`In_Current_Universe=1`) — el propio alcance del motor | **328** | — |
| + sin filtro de universo (activos + inactivos/retirados) | **415** | +87 (100% con `In_Current_Universe=0`; 0 huérfanos reales — cada ISIN de `fund_cost_schedule` tiene fila en `fund_master`) | 
| + sin join a `fund_master` (`fund_cost_schedule` crudo) | **415** | +0 |

Los **87** ISINs que se suman al retirar el filtro de universo son, sin excepción, fondos
`In_Current_Universe=0` (inactivos/retirados) — exactamente el tipo de exclusión que
`build_population()` impone **por diseño** en todo este motor (`UniverseFilterMissingError` si
falta el filtro; §4 función #1). Cero son huérfanos verdaderos (ausentes de `fund_master`). Esto
explica el 73% de la brecha original (447−328=119; 87/119). Quedan **32** ISINs sin explicar
(415 vs. 447) — sin un script/consulta original que reproducir, la hipótesis más plausible es una
diferencia de definición en la medición ad-hoc original (p.ej. "al menos un par de horizontes
idéntico" en vez de "todos los horizontes no-nulos idénticos"), no un error de datos; no se
persigue más allá de esto dado el bajo valor marginal de igualar exactamente una cifra informal no
reproducible.

**Cifra de referencia a partir de ahora: 328** (universo activo, el mismo alcance que usa el resto
de este catálogo) es la cifra operativa para dimensionar cualquier reparación futura sobre el
universo accionable por el clasificador; **415** (activos + inactivos) es la cifra si se decide
incluir fondos retirados en un informe separado. **264** sigue siendo, sin cambios, el recuento de
filas residuales de `ANNUAL_EQUALS_TOTAL_AT_1Y` tras la corrección de tolerancia (§2.7) — una cifra
distinta, no el mismo hallazgo.

### 2.9 Root-cause de SCALAR_EQUALS_TIMESERIES (2026-09-13) — dos causas reales, una corregida

Una tolerancia relativa (`|escalar − serie| ≤ atol + rtol·|serie|`, estilo `numpy.isclose`) fue la
primera hipótesis para resolver la divergencia casi universal de esta regla (§2.8). Barrido en vivo
sobre los 25 pares `(metric, window)` reales, `rtol` ∈ {0,05, 0,10, 0,15, 0,20, 0,30}, `atol=0,001`:

| rtol | Filas divergentes / 144.270 totales |
|---|---|
| 0,05 | 104.826 (72,7%) |
| 0,10 | 95.102 (65,9%) |
| 0,15 | 85.359 (59,2%) |
| 0,20 | 76.920 (53,3%) |
| 0,30 | 63.136 (43,8%) |

Sin meseta ni convergencia razonable — `sharpe`/`sortino`/`return_ann` seguían 50-97% divergentes
incluso al 30% relativo. Una tolerancia (absoluta o relativa) no era la herramienta correcta:
asignar cualquier ε aquí habría enmascarado el problema real, no resuelto.

**Investigación directa (misma sesión).** Para el ISIN `LU1873132101` (`return_ann`/`rolling_1y`/
nominal, fecha fin 2026-08-21): se recalculó el mismo slicing de ventana por dos rutas
independientes (estilo `run_pipeline.py`: `nav_df[nav_df["date"] > cutoff]`; estilo
`compute_rolling_rows`: puntero deslizante de dos índices) sobre el NAV real en vivo — **ambas
dieron el mismo resultado exacto** (0,030833...), confirmando que el algoritmo de ventana y la
fórmula de `_roll_return_ann`/`annualized_return` son matemáticamente idénticos; no hay bug de
fórmula para `return_ann`. Pero **ni el valor persistido en `fund_metrics`** (0,023494) **ni el de
`fund_metric_timeseries`** (0,018340) **coincide con ese recálculo fresco** — ni entre sí.
Conclusión: ambas tablas reflejan NAV de instantes distintos entre sí y distintos del NAV actual —
**staleness de datos**, no un defecto de fórmula, es la causa dominante para `return_ann`/`vol_ann`/
`max_dd`. Consistente con lo ya registrado en esta misma sesión: el recálculo P2 completo tras el
saneado NAV y el fix de windowing (§2.7) seguía pendiente de dispararse.

**Segunda causa, real y de código, específica de `sharpe`/`sortino` — CORREGIDA.**
`run_pipeline.py:580` (ruta escalar, `_process_horizon` → `compute_risk_metrics`) llamaba con
`RISK_FREE_RATE_ANN` **plana y estática**. `run_pipeline.py:1296-1303` (ruta timeseries,
`compute_rolling_rows`) ya pasaba `rf_series=rf_rate_df` — la curva histórica de tipo libre de
riesgo alineada por fecha (§4g, `load_rf_rate()`, proxy tipo depósito BCE/€STR), cuyo propio
docstring dice explícitamente que "elimina la distorsión histórica del Sharpe/Sortino con tipo
plano". Esta asimetría es una **inconsistencia de fórmula real** entre los dos write-paths — no
staleness — y explica por qué `sharpe`/`sortino` divergían más y de forma más persistente que
`return_ann`/`vol_ann`/`max_dd` (que no dependen del tipo libre de riesgo).

**Corrección aplicada** (P#7 — fix en el módulo correcto): nueva función genérica
`resolve_rf_rate(date, rf_series, fallback)` en `proyecto2/src/calculations/rolling_stats.py` —
homólogo de un solo punto de la resolución vectorizada `§4g` ya existente dentro de
`compute_rolling_rows` (mismo ffill/bfill, mismo fallback a `RISK_FREE_RATE_ANN` cuando no hay
serie). `_process_horizon` (`run_pipeline.py`) ahora resuelve el tipo alineado a la fecha fin de
cada horizonte y lo pasa a `compute_risk_metrics` en vez de la constante plana; los 3 call-sites
(`since_inception`, ventanas de crisis, ventanas rolling) actualizados. `CALC_VERSION` incrementado
a `"20260913"` (v32) para forzar recálculo completo — el mecanismo de detección de deriva de
versión en `run.py` (líneas 748-761) dispara backfill automáticamente sin necesitar `--force`. 6
tests nuevos en `test_rolling_stats.py` (incluye un test de equivalencia entre `resolve_rf_rate` y
la resolución vectorizada interna de `compute_rolling_rows`, probado indirectamente vía el valor de
`sharpe` que cada una produce, ya que ninguna función expone el tipo resuelto directamente). Suite
completa P2 (287 tests, +6) y P1 (1349 tests) verdes tras el cambio.

**Pendiente de verificación tras el recálculo P2 completo** (fuera de esta sesión — operación de
producción de larga duración, el usuario la dispara por su cuenta y reporta el resultado):
re-ejecutar `run_statistical_audit.py --domain p2` y comparar los 25 hallazgos
`SCALAR_EQUALS_TIMESERIES_*` contra la línea base de esta sesión (5.702/5.766 `vol_ann/rolling_1y`,
5.763/5.766 `sharpe/rolling_1y`, etc., §2.8). La causa de staleness debería colapsar la divergencia
de `return_ann`/`vol_ann`/`max_dd` cerca de cero; la de `sharpe`/`sortino` debería colapsar aún más
al sumarse la corrección de tipo libre de riesgo. **Trampa conocida a vigilar:** `fund_metric_timeseries`
es append-only (`INSERT OR IGNORE`) — un ISIN cuyo NAV no tenga una fecha nueva este ciclo no
obtendrá una fila nueva con la fórmula corregida; su fila "más reciente" seguirá siendo la antigua
hasta que llegue un NAV nuevo o se haga un rebuild dirigido (mismo patrón que el fix de windowing,
§2.7) — si tras el recálculo persiste divergencia en un subconjunto acotado de ISINs, esa es la
explicación más probable, a diagnosticar antes de reabrir la pregunta de tolerancia.

Cada indicador se describe por: qué mide, para qué sirve, su modo de fallo, y la población sobre
la que es legítimo calcularlo.

| Indicador | Qué mide | Para qué sirve | Guarda obligatoria |
|---|---|---|---|
| `n` / `n_total` / `n_valid` | Tamaño de la población con dato | Denominador de todo lo demás; sin `n_expected` no es interpretable | reportar siempre junto a `n_expected` (universo activo conocido: 2.930) |
| `null%` | Proporción sin valor calculado | Detecta caída de cobertura — **NULL ≠ error** (P#1/R-4: VIF, min-obs, régimen ausente son NULL correctos) | comparar contra `null%` de la ejecución anterior, no contra un umbral absoluto |
| `min` | Extremo inferior | Signo incorrecto, escalado, transformación errónea | — |
| `p50` (mediana) | Centro robusto | Insensible a colas — preferible a `mean` en distribuciones asimétricas | — |
| `p95` | Umbral de cola | Desplazamientos de cola sin depender del máximo absoluto | — |
| `max` | Extremo superior | Un único valor imposible revela ×100, /100, error de anualización o de binding — ver ejemplo real §2.3 | contrastar siempre contra el bound de plausibilidad del Bloque 7 antes de aceptarlo |
| `zero%` | Proporción exactamente cero | Variables sparse, defaults, procesos no ejecutados | `zero% > 70%` excluye la columna/métrica de MAD robust-z (MAD=0 → todo no-cero reporta como outlier) |
| `mode` / `mode%` (→ **dominant_value_pct**) | Concentración en un valor | `mode% > 40%` sugiere template/hardcode/bleed | para variables continuas, el modo exacto (`0.143628` ≠ `0.143629`) es inútil; usar tolerancia de redondeo declarada por métrica, no igualdad exacta |
| `mean` | Centro de masas | Solo informativo junto a `p50`; `mean >> median` indica cola derecha | no interpretar aislado en distribuciones muy asimétricas |
| `sd` | Dispersión transversal | Heterogeneidad **entre fondos**, no volatilidad financiera — `sd(vol_ann)` mide cuánto difieren las volatilidades entre sí | — |
| `CV` (`sd/mean`) | Dispersión relativa | Comparar dispersión entre escalas distintas | **inválido cuando `abs(mean) < ε_metric`** (returns/alpha/beta/Sharpe cruzan cero con frecuencia); devolver `CV=NA, CV_status=MEAN_NEAR_ZERO` en ese caso, nunca un número sin sentido |
| `skewness` | Asimetría | `\|skew\|>3` dispara revisión | requiere `n ≥ min_n` (30–50); con `n<20` es estadísticamente inestable — ver §2.3 |
| `kurtosis` | Intensidad de colas | `>10` (convención **Fisher, exceso**, normal=0 — la que usa `pandas.kurt()`) señala contaminación | mismo `min_n`; excluir familias de régimen (pocos `n_obs` por diseño) |
| IQR fence (`Q1−1.5·IQR`, `Q3+1.5·IQR`) | Outliers no paramétricos | Robusto, no requiere normalidad | en distribuciones legítimamente asimétricas (`return`, `drawdown`, `capture`, `beta`) marca muchos valores correctos — usar como señal de revisión, no de exclusión automática |
| MAD robust-z (`0.6745·(x−mediana)/MAD`) | Outliers robustos | `\|z\|>3.5`; extremo `>5` | cuando `MAD=0` (población concentrada), no omitir en silencio — devolver `OUTLIER_METHOD_UNAVAILABLE, reason=MAD_ZERO` |
| Igualdad cruzada (Bloque 2 / cost Bloque 2) | Dos métricas/columnas distintas sosteniendo el mismo valor | Firma de binding — ver hallazgo real de 663 fondos citado en la skill de coste | nunca `abs(a-b)<ε` sola: exige **predicado de elegibilidad** (p.ej. `IPC>0` antes de comparar nominal-vs-real) AND `n≥min_matches` |
| Invariante estructural (Bloque 5) | Relación aritméticamente imposible | Señal más fuerte que un outlier estadístico | separar `HARD_INVARIANT` (imposible) de `PLAUSIBILITY_BOUND` (extraordinario pero posible) — nunca mismo severity |
| Bound de plausibilidad (Bloque 7) | Rango económicamente razonable | Trigger de revisión, nunca auto-clamp | carve-out por prefijo `crisis_` (config-driven vía `CRISIS_WINDOWS`), nunca año hard-coded |

---

## §4. Catálogo de funciones genéricas

El nombre de la métrica **nunca** aparece dentro de una función estadística — solo en los
catálogos declarativos de §5. Ubicación propuesta: `shared/statistical_audit/` (P#11 — compartido
entre el dominio de coste, P1, y el de métricas, P2).

| # | Función | Entrada → Salida | Población aplicable | Nota de reutilización |
|---|---|---|---|---|
| 1 | `build_population(spec)` | especificación de tabla/filtro → frame homogéneo | cualquiera | aplica siempre `In_Current_Universe=1` |
| 2 | `build_snapshot(series, group_keys, tolerance_days)` | serie temporal → `(snapshot_df, held_out_df, max_date, date_spread)` | `fund_metric_timeseries`; identidad para escalares ya-latest | reutiliza el contrato `.groupby(...).last()` de `compute_category_snapshot` (`rolling_stats.py:320-324`) — **no reimplementar** |
| 3 | `profile_coverage(vector)` | vector → `n_total, n_valid, n_null, null_pct, coverage_pct` | todas | — |
| 4 | `profile_location(vector)` | vector → `min, p05, p25, p50, p75, p95, max` | continuas | p25/p75 se calculan aquí una sola vez y se reutilizan en `detect_outliers` (IQR) — no recalcular |
| 5 | `profile_moments(vector, cfg)` | vector + config → `mean, sd, cv, cv_status, skew, kurtosis` | continuas | aplica `min_n`, guarda de `CV`, convención Fisher fija; usar `pandas.Series.skew()/.kurt()` — no introducir `scipy` (instalado pero sin uso en el repo; no añadir la primera dependencia sin necesidad) |
| 6 | `profile_mass_points(vector, cfg)` | vector + config → `zero_pct, dominant_value, dominant_pct, mass_class` | todas | generaliza `mode` — soporta `equality_tolerance`/`rounding_digits` por métrica |
| 7 | `detect_outliers(vector, method, cfg)` | vector + `IQR`\|`MAD_Z` → filas con evidencia (`isin, value, q1, q3, mad, robust_z, severity`) o `unavailable_reason` | continuas no degeneradas | motivo explícito (`MAD_ZERO`, `ZERO_INFLATED`, `N_TOO_SMALL`) en vez de omisión silenciosa |
| 8 | `compare_pairs(left, right, rule)` | dos vectores alineados + regla declarativa → conteo de igualdad, deltas | pares declarados en catálogo | regla = `eligibility AND comparison(tolerance) AND min_matches` — nunca solo `abs(a-b)<ε` |
| 9 | `check_invariant(frame, rule)` | frame + expresión (`when` opcional) → violaciones | cualquiera | evaluador restringido sobre columnas nombradas; soporta `sortino >= sharpe - tolerance WHEN excess_return > 0` |
| 10 | `check_bounds(vector, bound_spec)` | vector + bound → breaches tipados | métricas con bound declarado | `bound_type ∈ {HARD_INVARIANT, PLAUSIBILITY}`; carve-out por prefijo `crisis_` |
| 11 | `check_timeseries_integrity(series)` | serie por `(isin, metric, window, real_flag)` → duplicados, huecos, provenance | `fund_metric_timeseries` | huecos contra `expected_date_index` derivado del calendario real de origen — no `mes_siguiente == mes_anterior+1` |
| 12 | `annotate_with_alerts(findings, alerts)` (§6.6; hasta 2026-11-28 `reconcile_with_alerts`, que suprimía) | hallazgos + alertas vigentes → los mismos hallazgos, anotados | P2 | D1–D3 (§2.5) corregidos en código 2026-09-13; **implementada y cableada 2026-09-28** (`shared/statistical_audit/reconcile.py`, llamada al final de `run_p2_audit`) — con una comprobación de frescura (`_alerts_are_stale`, latest `detected_at` vs latest `fund_metrics.calculation_date`) que sustituye la espera al "próximo ciclo P2 real" por un chequeo automático en cada ejecución |
| 13 | `compare_runs(current_profile, previous_profile)` | dos perfiles almacenados → `Δn, Δcoverage, Δmedian, Δp95, Δsd, Δzero%, Δskew, Δkurtosis` | todas | implementada (`shared/statistical_audit/compare_runs.py`); cableada en el runner vía `--compare-to <run_id>`; el "octavo bloque" que faltaba en ambas skills. **Extendida 2026-09-28:** `COVERAGE_CLIFF` (>2% caída de `n_valid`) ahora se computa a partir del mismo resultado y se emite como hallazgo `BLOCK1`, no solo como línea impresa |
| 14 | `assert_recompute_happened(isins, prior_state)` | ISINs + estado previo → booleano | P2 | codifica en función el Method Control #3 de la skill (`fund_metric_state.input_hash` debe cambiar). **Implementada 2026-09-28** (`shared/statistical_audit/recompute_gate.py`, `capture_state`/`assert_recompute_happened`) con CLI `--state-snapshot`/`--verify-recompute` en el runner — solo lectura sobre `control.fund_metric_state`, dominio P2 |
| 15 | `emit_statistics(facts)` / `emit_findings(evaluations)` | hechos / evaluaciones de regla → filas en BD | todas | separa **hecho estadístico** de **evaluación de regla** — ver §6 |
| 16 | `preserve_and_write(isin, column, old, new, reason, evidence)` | valores → escritura + preservación | solo coste | **resuelve la brecha J de §7** — hoy `fund_cost_corrections` no tiene ningún escritor en código |
| 17 | `check_group_constancy(frame, rule)` | frame + `(group_column, value_column, min_group_size)` → grupos donde el valor es idéntico en todas sus filas | cualquiera con una clave de agrupación repetida (hoy: coste por `ISIN`/`Horizon_Years`, §2.8) | extensión de Bloque 5 para defectos **entre filas** que `check_invariant` (función #9, por-fila) no puede expresar; misma disciplina de exclusión de NULL que #9 |

---

## §5. Catálogos declarativos

Cuatro catálogos Python (diccionarios, no YAML — ver §7, hallazgo N), mismo idioma que
`ALERT_RULES` en `shared/config.py:370` y el registro `GENERATORS` de
`scripts/gov/repo/sync_agents_md.py`:

- **`catalog_metrics.py`** — una entrada por métrica P2: familia, tipo estadístico
  (continua-positiva / continua-con-signo / acotada-[0,1] / discreta-ordinal / conteo / serie
  temporal), qué perfiles aplican (§4 #3–7), segmentaciones (`GLOBAL`, `PEER` por `Fund_Nature`
  reutilizando `compute_category_snapshot`), `min_n`, épsilon de `CV`.
- **`catalog_cost_columns.py`** — una entrada por columna de coste: **escala y unidad** (ratio
  decimal vs porcentaje entero — el "trampa de escala" citado en la skill de coste), bounds con
  `bound_type`. Es el artefacto de mayor valor de esta fase: hoy la escala vive dispersa en un
  docstring (`cost_scale.py`), una constante (`OC_RATIO_MAX`), un diccionario **local a una
  función** (`_COST_PCT_LIMITS`, `pipeline.py:2972`), los `CHECK` de la DDL, y una tabla de
  `SCHEMA_REFERENCE.md` que los contradice (línea 126, "TER en %" vs convención ratio de
  `cost_scale.py`). Este catálogo se convierte en el import canónico único (P#11/R-1); los
  cuatro sitios anteriores se apuntan a él, no se duplican.
- **`catalog_pairs.py`** — pares de Bloque 2 (ambos dominios): `pair, eligibility, comparison,
  tolerance, min_matches, severity, diagnosis`.
- **`catalog_invariants.py`** — invariantes de Bloque 5 (ambos dominios), con la corrección de
  §2.4 aplicada: `expression`, `when` opcional, `bound_type`.
  **Fuente externa (FND-0476, 2026-12-03):** `FACTSHEET_VOL_AGREES` compara `vol_ann` rolling_3y nominal con la volatilidad a 3 años que imprime la ficha de DB
  (`silver.fund_factsheet_profile`), solo en clases EUR (P2 mide en EUR, la ficha en la divisa de la clase); viola cuando difieren más de 2 pp **y** un factor 2
  (`tolerances.py`, clase 4: 29 de 2.199 clases EUR). `PLAUSIBILITY` = MAJOR: se lista para revisión, nunca bloquea ni abre incidente. El runner añade la columna
  siempre (`_with_factsheet_volatility`), así que una tabla ausente es un skip `NOT_APPLICABLE` (check `FACTSHEET_VOLATILITY`, opcional), nunca un `MISSING` que dejaría la corrida INCOMPLETE.
  **Contraste entre fuentes (FND-0482):** una regla que compare una fuente no KIID con el valor primario sigue `NORMAS_FUENTES_EVIDENCIA.md` §4: materialidad
  calibrada, historia en `control.audit_finding` (`value` = primario, `reference_value` = secundario, `evidence` = fuentes y `as_of`), nunca corrige un valor;
  su severidad de auditoría es la suya (aquí MAJOR), y la fila DQ de P1 que pueda emitir va siempre a nivel `INFO`. `FACTSHEET_VOL_AGREES` está declarada en
  `CONTROL_ALLOWLIST` de `tests/test_source_policy.py`.

---

## §6. Modelo de hallazgos

`fund_data_quality_issues` **no sirve** como destino: `UNIQUE(ISIN, check_code)` permite una sola
fila por código y fondo, la tabla se reconstruye por DELETE+INSERT en cada ciclo de pipeline
(`pipeline.py:516`), y está indexada por ISIN mientras la mayoría de hallazgos de Bloque 1/3 son a
nivel de población, no de fondo. Se proponen dos tablas nuevas, append-only, indexadas por
`run_id`, añadidas a `db/schema_fondos.sql`:

- **`audit_statistic`** — el **hecho** estadístico: población, segmento, claves de grupo, nombre
  del estadístico, valor, `n`. Ejemplo: `metric=vol_ann, horizon=since_inception, stat=skewness,
  value=37.06, n=2889`.
- **`audit_finding`** — la **evaluación de regla** sobre ese hecho: bloque, `rule_id`, clase
  (`HARD_INVARIANT`/`PLAUSIBILITY`/`STATISTICAL_ANOMALY`), severidad, valor, referencia, umbral,
  distancia, ISIN (nullable — NULL para hallazgos de población), evidencia, candidato a causa
  raíz.

Separar ambas tablas permite reevaluar umbrales sin recalcular distribuciones, y convierte
`compare_runs` (§4 #13) en una consulta sobre `audit_statistic`, no en un mecanismo aparte.

**Aplicabilidad por regla (FND-0392, D1).** Cada invariante que se evalúa deja en `audit_statistic` dos filas, también cuando no encuentra nada: población `INVARIANT`,
`group_key` = `rule_id`, estadísticos `n_applicable` (filas que la regla pudo juzgar) y `n_violating`, con `n` = `n_applicable`; `TIMESERIES_DUPLICATE` deja el total de series examinadas
y de series con duplicados. Una regla que no pudo correr (faltan columnas, tabla vacía) no deja fila: consta en `skips` de la cabecera (§6.4). `compare_runs` solo lee los estadísticos de
perfil (`DRIFT_STATS`), así que estas filas no entran en el informe de deriva. Lector: `shared/statistical_audit/applicability.load_applicability_history`. Motivo: `n_applicable` solo
existía en la evidencia de un hallazgo que violaba; al salir del universo los 6 fondos de FND-0250 no había forma de saber si el detector seguía evaluando filas reales (medido a
posteriori en la evidencia: `WINDOW_FISHER_IDENTITY` evaluó 2.466.681 filas el 2026-11-04 y 2.465.360 el 2026-11-08, es decir −1.321 filas netas, −0,05 %; las 40 filas que violaban eran de esos 6 fondos y ya no violan).

**Caída de aplicabilidad (FND-0393, D1, segunda mitad).** Una ejecución FULL compara las filas que cada regla juzgó con la mediana de sus últimas 5 ejecuciones FULL almacenadas (`applicability.applicability_drops`); una regla que juzgó
más de un 50 % menos probablemente perdió su entrada, y su silencio ya no es evidencia. Sin al menos 3 valores históricos, o con mediana 0, la regla no se juzga (una regla nueva no alarma); una regla ausente de la ejecución es un `skip`
de la cabecera, no una caída. Interruptor `AUDIT_APPLICABILITY_DROP_MODE` (`shared/config.py`): `OFF` no calcula; `SHADOW` (así sale) imprime las caídas y las guarda en el manifiesto (`applicability_drops`; `[]` = comprobado, sin caídas),
sin hallazgo ni cambio de estado; `ON` añade un hallazgo `APPLICABILITY_DROP` (BLOCK1, WARN) por caída. El paso de SHADOW a ON se decide con los manifiestos de ejecuciones FULL reales. Los canarios (`AUDIT_CANARIES_ENABLED`) son la otra mitad.

Ambas tablas llevan `catalog_version` (2026-09-25): hash de contenido (SHA-1, 12 hex) de
`catalog_*.py` + `tolerances.py`, calculado por `catalog_version.compute_catalog_version()` en cada
`--persist`. Permite atribuir un hallazgo al conjunto exacto de reglas/umbrales que lo produjo.
`NULL` = fila anterior al versionado (no se fabrica una versión retroactiva). Es un hash y no una
cadena manual (como `CALC_VERSION`) para que no pueda olvidarse de incrementar. Cambiar un umbral
o un catálogo cambia el hash; comparar dos `run_id` con `catalog_version` distinta explica una
deriva que no viene de los datos.

### 6.1 Residuales aceptados (FND-0234(e))

Una violación de invariante que el pipeline aún no sabe reparar (p. ej. los fondos cuya comisión de gestión extraída coincide con
el `ACI_RHP`, de modo que `Ongoing_Charge_Recurrent` no tiene ningún candidato limpio, FND-0034) producía el mismo ALARM en cada
auditoría. `control.audit_accepted_finding` permite **aceptar** un `(domain, rule_id, isin)` con el AP
que lo arregla (`ap_id`), un motivo y una **caducidad obligatoria** (por defecto 90 días, que es también el máximo desde FND-0251: una necesidad mayor es una renovación, no
una exención más larga; las aceptaciones anteriores conservan su caducidad):

- Un hallazgo cuyos ISIN infractores están **todos** aceptados pasa a `INFO` / clase
  `ACCEPTED_RESIDUAL`: se sigue informando y persistiendo (no se oculta nada) y `--mode check` ya no
  bloquea por él.
- Un hallazgo con **algún ISIN no aceptado** conserva su severidad y se restringe a los ISIN nuevos
  (`distance` = cuántos son nuevos): solo alertan las violaciones nuevas.
- Una aceptación caducada deja de contar, así que un residual olvidado vuelve solo.
- Solo se pueden aceptar hallazgos que llevan `violating_isins` (invariantes, constancia de grupo y
  los ALARM de integridad del calendario de costes). Las estadísticas de población (Bloques 1-3) no.
- La clave es la pertenencia al conjunto, no un valor: una violación que empeora en un ISIN ya
  aceptado no se detecta (la caducidad lo acota).

**Uso en la promoción de carteras (FND-0251).** La puerta de datos de `p3_promote_scenario.py` aplica el mismo predicado que
`--mode check` (`shared/statistical_audit/gating.py::is_blocking`: `HARD_INVARIANT`, `BLOCK2`, `TIMESERIES_DUPLICATE`) pero
**por alcance**: lo evalúa contra los fondos de `portfolio_weights` en el momento de promover, sobre la última auditoría *persistida*:

| Hallazgo | Fondo en la cartera | Solo en el universo |
|---|---|---|
| Defecto duro | bloquea (`[GATE:DATA_SCENARIO]`); override con motivo **y** `--ap FND-nnnn` | bloquea (`[GATE:DATA_UNIVERSE]`) salvo residual aceptado vigente |
| Anomalía estadística (`OUTLIER_MAD_Z`...) | se lista por fondo, no bloquea | solo la auditoría |
| Residual aceptado vigente sobre un fondo de la cartera | bloquea (`[GATE:RESIDUAL_SCENARIO]`): un residual se tolera en el universo, nunca en una cartera | — |

Además: `[GATE:AUDIT_STALE]` (sin override) si no hay auditoría persistida o es anterior a la construcción del DRAFT, y
`[GATE:DATA_COVERAGE]` si algún fondo de la cartera quedó fuera de los bloques transversales (`SNAPSHOT_HELD_OUT`, ahora con su
`audit_finding_isin`), salió del universo auditado o la cobertura es DESCONOCIDA (el detalle persistido no cuadra con su recuento: se
repite la auditoría con `--persist`; nunca se infiere por fondo). La caducidad se avisa `AUDIT_RESIDUAL_EXPIRY_WARN_DAYS` días antes en
el informe de la auditoría, la promoción y el informe de ciclo (`expiring_soon`, `attention_lines`), junto con los residuales cuyo AP ya
está CLOSED. Un hallazgo íntegramente aceptado se persiste con la `rule_class` que tenía (severidad `INFO`): `ACCEPTED_RESIDUAL` solo
existe en memoria porque el `CHECK` de `control.audit_finding` no la admite.

Alta y renovación (decisión en dos pasos, FND-0263 / D6): `python scripts/audit/stat/accept_audit_residual.py --domain costs --rule
<RULE> --ap FND-xxxx --reason "..." [--renew] --apply` registra un `GRANT` (o `RENEW`) **pendiente**; `--approve <event_id> --apply`,
como orden aparte, lo activa; `--revoke <event_id> --cause OWNER|AP_CLOSED|RESOLVED --reason "..." [--isin ...] --apply` lo retira;
`--history --domain costs` muestra el registro. Sin `--apply` nada se escribe. Cada decisión es un evento de
`control.audit_exception_event` (append-only) y `control.audit_accepted_finding` se refresca desde ese historial en la misma
transacción (política completa: `GOBIERNO_CONTROLES.md` §5). Crear las tablas: `scripts/mig/fondos/migrate_audit_accepted_finding.py --apply`
y `scripts/mig/fondos/migrate_audit_governance.py --apply` (propietario; la segunda vuelca los residuales vigentes como `GRANT` + `APPROVE`).
Sin la tabla de residuales la auditoría funciona igual y lo registra como comprobación `ACCEPTED_RESIDUALS` ausente (§6.4).

Corrección asociada: los marcos de costes nombran la columna `ISIN` y la búsqueda de ISIN
infractores era en minúsculas, así que todos los ALARM de costes decían "0 ISINs"; ahora se busca sin
distinguir mayúsculas.

### 6.1.1 Aceptación permanente de un defecto del documento (decisión del propietario, 2026-11-06)

Un residual cuya causa es lo que el EMISOR imprimió (`PUBLISHER_DEFECT`: un KID cuyas cifras se contradicen, p. ej. un coste de gestión del 3,27 % frente a un impacto anual del
3,1 % a 5 años, o una fila "Incidencia anual" que en realidad es el rendimiento tras costes) o un diseño que el extractor no sabe leer (`EXTRACTION_LIMIT`, un fondo con un diseño
propio) **no mejora con el tiempo**: la caducidad de 90 días solo crea una tarea de renovación. Por eso `accept_audit_residual.py --domain costs --class PUBLISHER_DEFECT|EXTRACTION_LIMIT`
concede una aceptación **permanente** (sin caducidad de calendario; `STANDING_UNTIL`) ligada a su **evidencia**: el motivo lleva la huella (`md5` del `raw_kiid_text` almacenado, 12
caracteres) de cada ISIN, y `accepted_residuals.load_accepted` la vuelve a derivar en CADA lectura (auditoría, scorer, puerta de promoción, certificación de incidentes):

- el KID almacenado es el sobre el que decidió el propietario → la aceptación sigue en pie, sin renovarla nunca;
- el emisor publica un KID nuevo (la huella cambia) → la aceptación caduca sola, el hallazgo vuelve a ser ALARM y `attention_lines` lo dice ("aceptacion permanente ... CADUCADA");
- la violación desaparece → no hay nada que aceptar.

La decisión del propietario sigue siendo un acto único en dos pasos (alta y aprobación); lo que desaparece es la tarea recurrente. Solo el dominio `costs` (la evidencia es el texto del KID).
No hace falta DDL: la clase y las huellas viajan en `reason`.

**Residuales de diseño del propio documento — `ACI_AMORTISATION_ORDER` (FND-0276).** La regla supone que el impacto anual cae con el horizonte porque la comisión de entrada se
amortiza. Un KID sin comisión de entrada puede imprimir un par que SUBE ("0,8 % 0,9 % cada año"): el dato almacenado es fiel al documento. La regla solo se aplica donde el texto
almacenado **no** imprime exactamente el par `<ACI_1Y>% <ACI_RHP>%` junto a una expresión de impacto anual (columna derivada `ACI_Rise_Printed`, calculada solo para los fondos cuyo par sube,
con `shared/statistical_audit/text_evidence.py`, **independiente del extractor** para que la auditoría no se avale con las funciones que audita). Un par que sube y que el documento NO
imprime sigue siendo ALARM.

**Redondeo de la publicación — `OC_NOT_CONTAMINATED` (FND-0034, decisión del propietario 2026-11-08).** El ACI se imprime con UN decimal; la fila de gestión y la de operación llevan dos. Un fondo
cuyo ACI es gestión + operación (sin comisiones de entrada, salida ni de éxito) imprime el gasto corriente cuando la operación es menor que media unidad (gestión 0,30 + operación 0,04 = 0,34,
impreso "0,3"): la igualdad OC = ACI es el redondeo del editor, no la copia de FND-0034. La regla no se aplica a esos fondos (columna derivada `OC_ACI_Rounding_Explained`, calculada por el
lanzador con `shared/cost_rounding.aci_rounding_explained`, la MISMA definición que usa P1 para aceptar el OC). Medido el 2026-11-08 sobre 70 infractores: 39 explicados, 31 siguen siendo ALARM
(operación >= 0,05, comisión de entrada, o sin operación registrada). Además P1 guarda el ACI exacto de dos decimales (gestión + operación, 0,3 impreso -> 0,34) cuando el guardado iguala el OC
por ese redondeo (`oc_resolution.refine_fund_aci`, en cada pase, también CACHED; traza `[NORM-ACI-REFINE]` en `ingestion_log`).

### 6.2 ISIN de cada hallazgo y deriva de infractores (FND-0234(d))

`audit_finding` guarda **una fila agregada** por invariante o regla de grupo ("88/2809 filas
violan", `isin` NULL); saber *qué fondos* obligaba a repetir la auditoría (~4 min). Con
`--persist` ahora se escribe `control.audit_finding_isin` (`run_id, domain, rule_id, group_key,
isin`, PK sobre las cinco y FK a `fund_master` con borrado en cascada): una fila por infractor de
cada hallazgo que lleva `violating_isins`. `clear_run` borra el detalle del mismo `run_id`, así que
volver a persistir un `run_id` lo sustituye. Crear la tabla: `scripts/mig/fondos/migrate_audit_finding_isin.py
--apply` (propietario). Sin la tabla `--persist` funciona igual y avisa de que no guardó el detalle.

**Linaje de datos por infractor (FND-0275).** Con las columnas `algorithm_versions` y `batch_ids` (`text[]`, nulas; `scripts/mig/fondos/migrate_audit_finding_lineage.py --apply`, propietario) cada fila guarda los valores distintos de `fund_metrics.algorithm_version` y `batch_id` que el ISIN llevaba al persistir (solo `p2_metrics`; el dominio de costes no tiene sello y queda en NULL; `[]` = el ISIN no tenía fila sellada). Sirve para distinguir un infractor que cambió porque se recalcularon sus métricas de uno que cambió con los mismos datos (deriva y RCA-E). Lectura: `persistence.load_finding_lineage`. Sin las columnas `--persist` escribe la fila anterior, sin error.

Con `--compare-to`, además de la deriva de estadísticas, el informe imprime la **deriva de
infractores** por regla (`+n nuevos, −m resueltos, k sin cambio`, `compare_runs.compare_violators`).
Solo es posible si la ejecución de referencia tiene detalle de ISIN; si no, lo dice y la siguiente
ejecución con `--persist` pasa a ser la referencia.

*"Colisión de `group_key`" — resultó ser de presentación, no de datos.* `compare_runs` ya clavaba
por `(population, group_key, stat_name)`; el informe de deriva imprimía solo `group_key`, de modo
que la misma clave (`sortino|since_inception|0|v1`) aparecía dos veces —una por población, `GLOBAL` y
`PEER:<naturaleza>`— con cifras distintas. Ahora `drift_label` añade ` @ <población>` a las que no
son `GLOBAL`. Las claves de cuatro partes provienen de `fund_metrics` y las de tres del snapshot de
`fund_metric_timeseries` (`sharpe|rolling_5y|0|v1` frente a `sharpe|rolling_5y|0`): son claves
distintas, no una colisión.

### 6.3 Causa raíz mecánica: RCA-E (FND-0251)

`shared/statistical_audit/rca.py` antepone `RCA-E:` a `root_cause_candidate` de un hallazgo **solo** cuando *todos* sus
ISIN infractores están en un estado mecánico y verificable:

- NAV mensual más antiguo que `P3_FUND_NAV_MAX_AGE_DAYS`, o
- métricas en un `algorithm_version` anterior al más reciente de `fund_metrics` (el fondo quedó fuera del último recálculo).

Todo lo demás queda **sin clasificar** para revisión humana. No existe, y no debe añadirse sin validación fuera de muestra, una
etiqueta automática de causa de mercado (RCA-M) ni de ingeniería (RCA-I): un MAD-z no distingue un episodio de mercado de un
defecto. El prefijo no cambia severidad, clase ni ninguna puerta, y no usa `nav_sources.status` (vale `OK` para los fondos
congelados, FND-0041). El informe de la auditoría imprime cuántos hallazgos etiquetó.

### 6.4 Contrato de completitud y cabecera de corrida (FND-0261)

Antes, una comprobación que no podía ejecutarse era una línea impresa (`Skipped`) y la corrida salía con 0: una columna, una serie de
referencia o una tabla ausente degradaba la auditoría a un pase. Ahora cada omisión pasa por `AuditRun.skip(check, kind, texto)`
(`shared/statistical_audit/completeness.py`; `CHECKS` registra cada clave y si es obligatoria):

| Clase | Significa | Cómo se resuelve |
|---|---|---|
| `MISSING` | falta o no se puede leer una entrada que la comprobación necesita (columna, IPC de España, `audit_accepted_finding`) | siempre `MISSING` |
| `EMPTY` | la población no tiene filas para la comprobación | `MISSING` si la comprobación es obligatoria y la corrida es FULL; `LEGIT_EMPTY` en una muestra (`--isin`) |
| `NOT_APPLICABLE` | omitida por diseño (segmento de pares < `MIN_PEERS`, método de outliers sin datos, alertas desfasadas, fondos retenidos por el snapshot: eso es `DATA_COVERAGE` en la promoción) | no cuenta |

Estado de la corrida (`run_status`): `INCOMPLETE` si queda algún `MISSING`; si no, `FAIL` con un defecto (`gating.is_blocking`),
`PASS_WITH_WARNINGS` con un elemento de revisión WARN/ALARM, `PASS` en otro caso. Se imprime siempre (`Completeness: ...`; con el
interruptor apagado es una línea en sombra que no cambia el código de salida).

`--persist` escribe ahora en **una sola transacción** (`persistence.persist_run`) las filas de la corrida (`audit_statistic`,
`audit_finding`, `audit_finding_isin`) y su cabecera `control.audit_run` (`scope` FULL/SAMPLE, `status`, `skips`, `catalog_version`,
sha de git y árbol limpio, `config_hash` de los interruptores `*_ENABLED` y límites `MAX_*`): una corrida está entera o no está; antes
cada tabla confirmaba por separado y una caída dejaba una corrida parcial legible como real. La cabecera no lleva recuentos de severidad
ni de deriva: esos viven en `control.cycle_audit_run` (telemetría, FND-0239), que se une por `run_id`.

**Linaje de las métricas en el manifiesto (FND-0306).** Una corrida `p2_metrics` guarda en `manifest.metrics_lineage` la huella de las métricas almacenadas que juzgó
(`shared/governance/lineage.py`: resumen determinista de (fondo, `algorithm_version`, `batch_id`, nº de filas) de `fund_metrics`, universo completo; el recuento de filas es
necesario porque los borrados no re-sellan las demás filas del fondo). El DRAFT guarda la misma huella, de universo y de escenario, en la clave de notas `metrics_lineage`. Es solo información:
un fallo de lectura se anota como `metrics_lineage_error`, y una cabecera o un DRAFT sin la huella se lee `UNKNOWN`, nunca como aprobado. La puerta que las compara es la fase siguiente (en sombra).

Con `AUDIT_COMPLETENESS_CONTRACT_ENABLED` (**encendido desde 2026-10-12**, tras la sombra sobre los datos vivos: corridas FULL de p2 y
costes con 0 comprobaciones obligatorias ausentes y paridad de la puerta apagado/encendido): una corrida `INCOMPLETE` sale con **código 2** (en ambos modos; los lanzadores de
ciclo lo tratan como `[WARN]`, nunca como fallo del ciclo), y la puerta de promoción toma su evidencia de `control.audit_run` (última
cabecera FULL y no `INCOMPLETE`; una corrida FAIL cuenta, decisión D4) en lugar del último `run_id` de `audit_finding`. Orden del
propietario: `scripts/mig/fondos/migrate_audit_run.py --apply` → una `--domain p2 --persist` completa (primera cabecera) → revisar los estados
de un ciclo en sombra → encender el interruptor (controles `G-COMPLETENESS` y `G-EVIDENCE-RUN` pasan a `enforced` en ese commit).

### 6.5 Modelo de criticidad (FND-0262)

`shared/statistical_audit/criticality.py` es el único lugar que decide qué hallazgo es un **defecto**. Tres niveles, cada uno con una
consecuencia y la evidencia que debe llevar:

| Nivel | Qué es | Consecuencia | Evidencia exigida |
|---|---|---|---|
| `CRITICAL` | un valor erróneo o corrupto que un consumidor lee | rechaza la promoción si toca un fondo de la cartera; `--mode check` sale con 1; solo se tolera como residual aceptado (ticket + caducidad) | `violating_isins` (un defecto que no se puede ubicar se supone dentro de toda cartera) |
| `MAJOR` | un valor fuera de su rango plausible, no imposible (`PLAUSIBILITY`) | se lista para revisión; nunca bloquea | el valor o recuento y la cota |
| `MINOR` | anomalía estadística o contexto (outliers, forma, concentración, cobertura) | información; nunca bloquea | el estadístico que lo disparó |

`CRITICAL` = clase `HARD_INVARIANT`, la regla `TIMESERIES_DUPLICATE` y el bloque `BLOCK2` **del dominio p2** (identidades: real vs
nominal, escalar vs serie, Sharpe vs Sortino, captura). El mismo bloque no significa lo mismo en costes: allí `BLOCK2` son los pares
`X__EQUALS__Y` de dos componentes de coste, detectores de coincidencia **de población** (una fila por par, sin ISIN, p. ej. «19/1858 filas
elegibles dentro de tolerancia»): sugieren una copia, pero dos comisiones iguales son legítimas → `MINOR`. Tratarlos como defectos hacía
que la puerta de costes rechazara toda cartera en toda corrida pasada (FND-0265, reproducción 60/60). `gating.is_blocking` recibe ahora el
dominio; sus tres conjuntos heredados son vistas del modelo.

Comprobaciones: `scripts/audit/stat/criticality_diff.py [--all]` compara, sobre las corridas persistidas, el predicado heredado con el del modelo
(2026-10-16: 17 corridas p2 sin ningún cambio; en las de costes solo dejan de bloquear los 7 pares de coincidencia; código 1 ante cualquier
otro cambio). `proyecto1/tests/test_statistical_audit_criticality.py` exige un caso positivo y uno negativo por cada regla `CRITICAL`
(invariantes evaluados por el motor real, reglas de grupo, cotas duras, pares de identidad p2, escalar-vs-serie, duplicados de serie) y que
todo emisor capaz de producir un `CRITICAL` nombre sus ISIN (`TIMESERIES_DUPLICATE`, `BOUND_*` duros y `BETA_ORPHAN_BATCH` no lo hacían;
`TIMESERIES_GAP` tampoco, y por eso FND-0173 no podía triarse).

Regla nueva `ALGORITHM_VERSION_UNIFORMITY` (`BLOCK6`, `MAJOR`, decisión D4): al menos `P3_MIN_UNIFORM_METRICS_SHARE` de los fondos activos
con sus métricas en un mismo `CALC_VERSION`; la misma regla y umbral que la puerta de frescura de P3 (`data_freshness.uniformity_check`).
Es comprobación obligatoria del contrato de completitud y no se evalúa en una muestra `--isin`.

**Tolerancias (decisión D5, 2026-10-16).** Toda tolerancia es una constante con nombre y comentario de justificación en `tolerances.py`
(`test_every_named_tolerance_has_a_comment_directly_above_it`); ninguna `PairRule` lleva un literal (`COST_PAIR_TOLERANCE_PP` = media unidad
del 2.º decimal publicado; `SCALAR_TIMESERIES_TOLERANCE` = identidad en coma flotante). `SCALAR_EQUALS_TIMESERIES` quedó **resuelta**: tras la
recompuesta completa de FND-0253, en las 25 combinaciones (`vol_ann`, `max_dd`, `return_ann`, `sharpe`, `sortino` × `rolling_1y..10y`;
5.612-5.738 fondos cada una) la mayor divergencia absoluta entre el escalar y la última fila de la serie es 1,4·10⁻¹² y **ningún** fondo
diverge más de 10⁻⁶ ni con tolerancias relativas de 0,1 % a 5 %. Las divergencias de septiembre (50-97 % de las filas) venían de NAV
desfasado entre las dos tablas y de la asimetría de tasa libre de riesgo, ya corregidas en su causa (§2.9). Ninguna familia de métricas
necesita tolerancia relativa: una mayor solo ocultaría un snapshot obsoleto, que es lo que la regla detecta.

**`TIMESERIES_GAP` (FND-0173), triaje 2026-10-16** sobre la población completa: 7 fondos con huecos en `fund_metric_timeseries`, el hallazgo
nombra ya sus ISIN. Cinco (`LU2330520862`, `LU2331123724`, `LU2331315981`, `LU2334589889`, `LU2337294180`) tienen el mismo hueco en
`fund_nav_monthly`: dato de origen (cobertura de NAV del 36-38 %, huecos de hasta 5 meses). Dos (`IE00BJ7BP819`, `LU1663960000`) tienen meses
con NAV pero sin métrica móvil: la ventana de 12 meses con pocas observaciones no alcanza `min_obs`, consecuencia del mismo NAV disperso
(el segundo es el fondo de FND-0253). Ninguno está en la cartera PRODUCTION y los tres con más huecos ya salen de la construcción por
`nav_gap` (`FUND_DATA_ELIGIBILITY_ENABLED`). Veredicto: huecos **legítimos y ya contenidos**, no un defecto del cálculo.

**Estado de la puerta de costes (`COST_DOMAIN_GATE_ENABLED`), 2026-10-16.** Con el modelo, el dominio de costes ya no rechaza por los pares
de coincidencia. Lo que queda es real: en la cartera PRODUCTION, **10 de 30 fondos** tienen algún defecto `CRITICAL` de costes (constancia de
`Total_Costs` entre horizontes 5, `ANNUAL_LE_ACCUMULATED` 3, `ANNUAL_EQUALS_TOTAL_AT_1Y` 2, y 1 en `ACI_AMORTISATION_ORDER`,
`ACI_MUST_AMORTISE`, `MGMT_LE_TOTAL`, `TXN_LE_TOTAL`); en el universo 905 fondos fuera de cartera. La puerta de costes mira solo los fondos
de la cartera (como la de p2 `DATA_SCENARIO`), no el universo. Para encenderla hay que corregir la extracción de esos fondos o aceptarlos
como residual (`accept_audit_residual.py --domain costs`, ticket + caducidad); alternativa de diseño: excluirlos en la construcción como
ya se hace con los residuales de p2.

---

### 6.6 Evidencia de promoción y trazabilidad (FND-0467, 2026-11-28)

- **Una sola foto de solo lectura.** La fase de detección lee una instantánea `REPEATABLE READ READ ONLY` (el servidor rechaza cualquier
  escritura); las lecturas cuyo fallo se tolera van en un `SAVEPOINT` (un `rollback()` terminaría la foto); el manifiesto se construye
  dentro de ella.
- **Universo.** Los bloques sobre `fund_metric_timeseries` miran solo los fondos de la cartera comercial (`In_Current_Universe = 1`): la
  tabla conserva las series de los fondos que salieron.
- **Alertas: se anota, no se suprime** (decisión del propietario). La función #12 es `annotate_with_alerts`: un hallazgo por fondo que el
  motor de alertas también levantó (WARN o ALARM, mismo fondo, métrica, ventana, serie nominal, no anterior al cálculo de esa métrica) lleva
  `[also_alerted:NIVEL]` en su evidencia. La regla anterior descartaba cualquier hallazgo del fondo y la métrica ante cualquier fila de
  alerta, incluidas las `OK`.
- **Canarios** para todo detector que puede bloquear: invariantes, identidades de BLOCK2, cotas duras, linaje de betas, reglas de grupo y
  las tres reglas duras del calendario de costes.
- **Aplicabilidad** de las reglas con un número entero por (corrida, regla); las dos capas de cota van como `BOUND_HARD_*` /
  `BOUND_PLAUSIBILITY_*`. Una regla bloqueante que probó 0 filas se avisa (no hace INCOMPLETE).
- **`REAL_EQUALS_NOMINAL_return_cum` evalúa filas.** Probaba 0 en cada corrida: `return_cum` solo existe en `ytd`, horizonte sin
  `return_ann`, y la ventana se localizaba solo desde `return_ann`. Ahora `ytd` se localiza con los `source_rows` de su propia métrica
  (`_OWN_WINDOW_HORIZONS`; nunca un horizonte diario) y, por ser acumulada, la fila es elegible solo si la brecha que produce una
  deflactación correcta, (1 + nominal) · IPC acumulado / (1 + IPC acumulado), es al menos el doble de la tolerancia: con el IPC de la
  ventana como único criterio, una ventana corta de enero-marzo, común a todo el universo, habría dado un hallazgo bloqueante falso.
  En vivo (2026-11-29): 2.897 pares, brecha mínima 0,029, ninguno dentro de la tolerancia. El canario prueba también esta vía.
- **Suelo de `SCALAR_EQUALS_TIMESERIES`** (decisión E1): el hallazgo sigue exigiendo 8 fondos divergentes; toda divergencia menor se
  imprime y queda en el manifiesto. El suelo pasa a 1 (un commit puntual) tras 3 corridas FULL seguidas sin ninguna ("ready for floor 1").
  Motivo: un defecto duro sin cubrir en cualquier fondo rechaza toda promoción sin anulación posible.
- **Grupos desaparecidos** respecto a la línea base: un único hallazgo `COVERAGE_CLIFF` / `DROPPED_GROUPS` (no bloquea); en una corrida de
  muestra no se calcula caída de cobertura.
- **Comparar dos versiones del runner:** `scripts/audit/stat/audit_differential.py` (misma foto exportada; el informe no lista BLOCK4 y los
  datos se mueven entre corridas, así que comparar dos informes no prueba nada).

---

## §7. Correcciones a las especificaciones actuales de las dos skills

| # | Hallazgo | Skill afectada | Corrección exacta |
|---|---|---|---|
| A | `fund_metric_alerts.value` NULL en 100% de filas | P2 | **corregido 2026-09-13** en `rolling_stats.py` (§2.5); Bloque 4 **reconcilia contra la tabla en vivo desde 2026-09-28** (§4 #12), con comprobación de frescura en cada ejecución en vez de esperar a un ciclo P2 concreto |
| B | `reference_value` NULL en exactamente las 612 filas ALARM | P2 | **corregido 2026-09-13** en `rolling_stats.py` (§2.5) |
| C | `VOL_CAT_P90`/`VOL_CAT_P97` nunca disparan (`rolling_6m` sin filas) | P2 | **corregido 2026-09-13**: `ALERT_RULES` retargeteado a `rolling_1y` (§2.5) |
| D | La skill P2 incluye `rolling_1m/3m/6m` en el alcance de `fund_metric_timeseries` | P2 §2 | **corregido 2026-09-28** en la skill; esas ventanas cortas viven en `fund_metrics` (`metric_version='d1'`, `SHORT_WINDOWS`), no en la serie curada. El runner deriva `_SCALAR_TIMESERIES_WINDOWS` de `shared.config.ROLLING_WINDOWS` (sin claves `1m/3m/6m` hoy), así que se autocorrige si eso cambia |
| E | "~16.6M filas" en `fund_metric_timeseries` | P2 §2, `AGENTS.md` | actualizar a **31.705.170** (verificado) |
| F | "Reutilizar `compute_alerts` ... de `shared/config.py`" | P2 §Bloque 4 | `compute_alerts` está en `rolling_stats.py:370`; solo `ALERT_RULES` vive en `config.py` |
| G | Cita `MIN_OBS_REGIME`, `_VOL_SANITY_CAP` como constantes importables | P2 | son literales locales de función, duplicados entre P2 y P3 — registrar como deuda P#11/R-1 antes de que el motor los importe; no asumir que existen en `shared/config.py` |
| H | Carve-out de crisis lista `crisis_2020` | P2 §Bloque 7 | `crisis_2020` no tiene filas en `fund_metrics`; el carve-out sigue siendo correcto por prefijo (config-driven), pero el ejemplo en prosa es engañoso |
| I | Cita `reference_cost_recompute_cached` como si fuera un documento del repo | Coste §6 | es un fichero de memoria de Claude, no un artefacto del repositorio — la skill no es autocontenida; sustituir por la instrucción explícita (`--recompute-costs`, cache-only, sin descargas) |
| J | `fund_cost_corrections` tiene 6.077 filas pero **cero escritores en código** | Coste §1, §6 | la contract de preservación es hoy solo una promesa de prompt; implementar `preserve_and_write` (§4 #16) como único punto de escritura antes de construir cualquier automatización sobre este dominio |
| K | Sin catálogo de escala/unidad legible por máquina | Coste §7, Bloque 7 | resuelto por `catalog_cost_columns.py` (§5) |
| L | Convenciones de nombre incompatibles ya presentes en `fund_cost_corrections.Column_Name` | Coste | verificado: coexisten `schedule.Total_Costs_EUR@1.0y` y `fund_cost_schedule.Total_Costs_Pct@h=1` en la misma columna — normalizar antes de que cualquier lector automatizado consuma la tabla |
| M | Dos invariantes de Bloque 5 no universales (`sortino≥sharpe`, `vol_ann>0 si return≠0`) | ambas | corregidos en §2.4 y en `catalog_invariants.py`; **reflejado en la skill P2 2026-09-28** (las dos filas de la tabla Bloque 5 ahora citan `SORTINO_VS_SHARPE_UP/DOWN` y `FROZEN_NAV_ZERO_VOL` explícitamente) |
| N | Recomendación externa de usar YAML para los catálogos | — | rechazada: `environment.yml` no incluye PyYAML y el CI actual (`agents-sync.yml`) no instala ninguna dependencia; usar diccionarios Python, el idioma ya establecido por `ALERT_RULES` |

---

## §8. Fases de implementación

1. **Fase A — corrección de specs** ✅ 2026-09-13: aplicados A–I y N a los dos ficheros
   `.claude/skills/auditStatisticalDataDistribution*.md`.
2. **Fase B — catálogos + funciones puras** ✅ 2026-09-13 (§4 #1–11, §5): implementado en
   `shared/statistical_audit/`; 65 tests R-7 (frames sintéticos, sin import de
   `pipeline.py`/`core.io`) en `proyecto1/tests/test_statistical_audit_*.py`.
3. **Fase C — persistencia + runner** ✅ 2026-09-13: tablas `audit_statistic`/`audit_finding`
   creadas en `db/schema_fondos.sql` y aplicadas a la BD en producción; `fund_cost_corrections`
   promovida a schema canónico; `preserve_and_write` (§4 #16) implementado, cerrando la brecha J;
   runner `scripts/audit/stat/run_statistical_audit.py --domain costs|p2 --mode report|check [--persist]
   [--compare-to <run_id>]`; launcher `scripts/launch/P1P2_auditStatistical.bat`. Primera ejecución
   real persistida: dominio coste 402 stats / 2.621 findings, dominio P2 12.251 stats / 48.922
   findings. Dos resultados requieren investigación antes de tratarse como defecto confirmado
   (Method Control "decidir qué operando está mal antes de corregir"): `VOL_ANN_EQUALS_SRRI_VOL`
   coincide en el 100% de filas elegibles (19.577/19.577); `ANNUAL_EQUALS_TOTAL_AT_1Y` viola en el
   87% (1.784/2.042) — una tasa así de alta en una regla que debería ser tautológica sugiere
   revisar primero la definición de la regla, no 1.784 fondos rotos.
4. **Fase D — comparación entre ejecuciones + corrección de raíz D1–D3** ✅ 2026-09-13:
   `compare_runs` (§4 #13) implementado en `shared/statistical_audit/compare_runs.py` y cableado
   en el runner vía `--compare-to`; verificado contra la BD real (0 deltas entre dos ejecuciones
   consecutivas sobre datos sin cambios — confirma que el motor es determinista). D1–D3 (§2.5)
   corregidos en `rolling_stats.py`/`shared/config.py`, con 5 tests de regresión en
   `proyecto2/tests/calculations/test_alert_engine_fix_20260913.py`. **Pendiente:** la tabla
   `fund_metric_alerts` en producción conserva las filas antiguas hasta el próximo ciclo P2 real;
   función #12 (`reconcile_with_alerts`) queda especificada pero no implementada, a la espera de
   ese recompute para tener una base fiable contra la que reconciliar.

5. **Fase E — cierre de brechas skill↔runner + sincronía de documentación** ✅ 2026-09-28
   (sesión de alineación runner/skills, plan `generate-the-related-action-silly-cake.md`, tickets
   `FND-0118`–`FND-0135`). Tres oleadas:
   - **Filtro `--isin`** (prerrequisito): toda la validación de este trabajo corre sobre una
     muestra real de ISINs en vivo, nunca sobre la población completa.
   - **Gaps de bajo riesgo:** bound de `capture_ratio` (Bloque 7, antes ausente pese a estar en
     ambas skills); rebaja de severidad para `PATHOLOGICAL_SHAPE` en familias de régimen
     (`PATHOLOGICAL_SHAPE_EXPECTED`, INFO); `REAL_EQUALS_NOMINAL` generalizado de `return_ann`
     a cualquier métrica con ambos `real_flag` — una prueba en vivo sobre 3 ISINs reales detectó
     una clase real de falso positivo (`drawdown_duration`, `pct_*_months`, `*_zscore_cat` son
     invariantes por construcción bajo un deflactor uniforme, misma razón que retiró
     `VOL_ANN_EQUALS_SRRI_VOL`) — corregido con `_deflation_meaningful()` antes de mergear;
     `COVERAGE_CLIFF` (§4 #13) como hallazgo automático, no solo impresión.
   - **Funciones nuevas del runner (§4 #12, #14) + Bloque 6 completo:** Bloque 6 de coste
     (`_run_cost_schedule_integrity`, 5 comprobaciones — era pura especificación); Bloque 6 de P2
     (consistencia de `batch_id` de `beta_*`, provenance de `fund_metric_timeseries`); gate de
     staleness del snapshot (`build_snapshot`, función #2, ya existía y estaba testeada pero sin
     usar); distribuciones propias de `fund_metric_timeseries` como población `TIMESERIES` — al
     implementar esto se encontró y corrigió un bug real: la compuerta de `_block1` para no
     duplicar hallazgos de `PEER` (`if population != "GLOBAL": return`) habría suprimido también,
     en silencio, todos los hallazgos de la población `TIMESERIES`; corregida a
     `if population.startswith("PEER:"): return`, verificado en vivo (70 hallazgos reales que
     antes eran invisibles); `reconcile_with_alerts` (§4 #12) cableado; `assert_recompute_happened`
     (§4 #14) implementado con CLI `--state-snapshot`/`--verify-recompute`.
   - **Sincronía de documentación:** `catalog_retired.py` (registro `RETIRED_RULES`, saca del
     comentario de código a un registro consultable las correcciones ya aplicadas que las skills
     aún describían en su forma anterior); `--list-catalog` en el runner (todas las reglas activas
     + retiradas, sin conexión a BD); `scripts/audit/stat/check_audit_skill_sync.py` (comprobación
     asesora, nunca bloqueante — el hallazgo real al construirla: ninguna skill cita los
     `rule_id` del catálogo textualmente, las describen en prosa/expresión matemática, así que un
     chequeo de coincidencia literal sería puro ruido; en su lugar hace una comprobación de
     autoconsistencia de `RETIRED_RULES` más un recuento comparativo catálogo↔tabla-markdown para
     revisión humana); las dos skills y este documento actualizados.
   - 60+ tests nuevos/actualizados (`proyecto1/tests/test_statistical_audit_*.py`); cada cambio
     verificado en vivo contra datos reales (muestras de 3 y 40 ISIN, ambos dominios) antes de
     darse por cerrado — dos defectos reales solo aparecieron así, no en los tests unitarios (el
     falso positivo de `REAL_EQUALS_NOMINAL` y el bug de la compuerta de población).

**Principio que se mantiene íntegro de ambas skills originales:** el resultado estadístico es
evidencia, nunca autoriza por sí solo una corrección. La corrección se hace sobre el módulo de
cálculo o escritura, y se valida mediante recómputo reproducible (Method Control #3 de ambas
skills, codificado en §4 #14).

6. **Fase F — detectores de la clase FND-0114 (Bloque 5 + Bloque 6)** ✅ 2026-09-29 (ticket
   `FND-0137`, commit `46be939`). Origen: FND-0114 (`rolling_stats.py` deflactaba con un ancla de
   rebase sesgada por look-ahead — 275/2.953 ISIN afectados) tenía código corregido pero ningún
   invariante del motor podía haberlo detectado. Una regla literal "real==nominal en t=0" (la
   propuesta inicial) se descartó tras investigar: `deflate_nav()` rebasa el deflactor a
   exactamente 1 en la primera fecha NAV bajo CUALQUIER ancla, correcta o defectuosa — la regla
   pasaría por construcción.
   - **Bloque 5 — 3 reglas nuevas en `P2_INVARIANTS`**, evaluadas sobre un frame nuevo por
     ventana (`build_window_deflation_frame()`, `shared/statistical_audit/timeseries.py`, puro,
     testeable sin BD): `WINDOW_NOMINAL_IDENTITY` (PLAUSIBILITY — el `return_ann` nominal
     almacenado debe coincidir con `fund_nav_monthly` actual; protege contra un reescritura de
     histórico NAV posterior al cálculo, para que no se confunda con un defecto de deflación);
     `WINDOW_DEFLATION_STRICT` (HARD_INVARIANT — real < nominal cuando el CPI de esa ventana
     concreta sube, no un escalar YoY único como en `DEFLATION_ORDER`); `WINDOW_FISHER_IDENTITY`
     (HARD_INVARIANT — el deflactor IMPLÍCITO en el par nominal/real almacenado debe igualar
     `ipc_fin/ipc_inicio` bajo el contrato exacto de `deflate_nav()` — esta es la regla que sí
     detecta FND-0114, probado reproduciendo literalmente el código defectuoso pre-`a483f49` en
     un test). Gate de rendimiento medido ANTES de escribir el frame: población completa × 5
     ventanas, 7,3s (límite 120s) — sin necesidad de prefiltro SQL.
   - **Bloque 6 — Reference Boundary Audit + Orphaned Asset Identification**: `MACRO_SOURCE_BOUNDARY`
     (INFO, cobertura MIN/MAX de cada fuente `series_inflation`/`series_macro`, informativo, no
     defecto); `CPI_COVERAGE_LEADING_GAP`/`CPI_COVERAGE_TRAILING_GAP` (INFO — ISIN cuyo historial
     NAV empieza antes o termina después de la cobertura de CPI ES; la degradación ya está
     verificada fila a fila por `WINDOW_FISHER_IDENTITY`, este hallazgo es contexto de cobertura,
     no una segunda comprobación de corrección).
   - **Validación en vivo:** muestra 40-ISIN (20 de los 275 FND-0114 + 20 control) — el lote
     FND-0114 dio 0 violaciones (el dueño ejecutó el recómputo de los 275 ISIN durante la misma
     sesión; verificado independientemente sobre la población completa: 0/31.100 filas aplicables
     violan `WINDOW_FISHER_IDENTITY`, cerrando FND-0114); el lote de control marcó hallazgos
     legítimos de staleness pre-`a483f49` (`algorithm_version` anterior al bump de `CALC_VERSION`),
     confirmado por `w_nominal_gap≈1e-15` en cada violación (descarta un defecto del propio
     detector). `CPI_COVERAGE_LEADING_GAP` marcó 20/40 y `CPI_COVERAGE_TRAILING_GAP` 40/40 en la
     misma muestra, como se esperaba.
   - **Sección C — escáner AST de anti-patrones** (`tests/test_silent_fill_scan.py`, commit
     `be0d48b`): guarda estática, mismo patrón que `tests/test_dialect_coverage.py` (funciones
     puras `find_*()` sobre `ast.walk()`, allowlist `{clave: motivo}` con motivo obligatorio
     `FND-####`/`DESIGN:`, auto-tests sobre código bueno/malo). Marca toda llamada
     `.bfill()`/`.ffill()`/`.fillna()` de pandas en `proyecto1/2/3` y `shared/` sin revisión
     (`.bfill()` es el mecanismo exacto de FND-0114). Se acotó la directiva original: NO se
     escanean `COALESCE`/`LEFT JOIN` en SQL (P#1 hace obligatorio `COALESCE(excluded.x, x)`), y
     no hay exención por "envuelto en logging" (una línea de log junto a un bfill con look-ahead
     no habría detectado FND-0114). Alcance deliberadamente igual al de `test_dialect_coverage.py`:
     no cubre `scripts/`. Su primera ejecución destapó `FND-0138` (`short_horizon.py` duplica la
     deflación) y `FND-0139` (`_rf_aligned` de `rolling_stats.py`).
   - **Sección D — reconciliación shadow clean-room** (`scripts/audit/p2/shadow_reconciliation.py`,
     commit `6ce303d`): recálculo independiente (sin importar `proyecto2.src.calculations`) de
     las 5 métricas curadas since_inception nominales (`return_ann`, `vol_ann`, `max_dd`,
     `sharpe`, `sortino`) desde `fund_nav_monthly`, comparado celda a celda con `fund_metrics`.
     Comparte solo `shared.db.get_connection()` y `RISK_FREE_RATE_ANN` como fallback. El tipo
     libre de riesgo se resuelve por fecha desde `series_macro/rate_deposit/EU` (en %, `/100`),
     igual que producción — la primera pasada con el 4 % plano mostró una "divergencia"
     sistemática que era solo esa diferencia de entrada (asimetría ya documentada en §2.9).
     Rechaza ejecutarse sin `--isin`, `--stratified-sample` (máx. 60) o `--population` (solo
     dueño). Validación en vivo: 40 ISIN × 5 métricas = 200/200 coincidencias.
