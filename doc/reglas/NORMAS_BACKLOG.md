# NORMAS BACKLOG — Puntos de acción y relaciones entre ellos

**Propósito:** un único criterio para registrar, relacionar y cerrar puntos de acción (`gestion.backlog`), de modo que una
corrección diseñada para un ticket tenga en cuenta los demás tickets pendientes que toca (caso FND-0243 ↔ FND-0246: ambos leen la
cabecera del KIID y se diseñaron por separado). **Implementación:** `shared/backlog_client.py` (único camino a la BD `gestion`),
`shared/backlog_overlap.py` (similitud de texto), `scripts/gov/backlog/backlog_links.py` (descubrimiento, revisión, aplicación),
`scripts/gov/backlog/backlog_links_calibration.py` (puerta de calibración). **Almacén:** `db/pg_backlog/00_schema.sql` +
`db/pg_backlog/20_links.sql`. **Lectura obligatoria** antes de abrir, empezar o cerrar un ticket y antes de tocar quien reporta
incidencias automáticas.

---

## §1. Principio

Un ticket no vive solo. Antes de **abrir** uno se comprueba si ya existe; antes de **empezar** uno se listan los tickets a los que
afecta, por los que está afectado y cuyo alcance puede absorber; al **cerrar** se dice qué queda. Las relaciones se registran
como **eventos append-only** decididos por una persona, no como texto libre. Lo que se pueda calcular (señales, candidatas,
grupos) lo calcula la herramienta; la decisión es humana.

## §2. Datos, dominios y máquina de estados

Base `gestion`, esquema `backlog`, mismo servidor que P1/P2/P3 pero **otra base** que `fondos`. Conexión: `FONDOS_BACKLOG_PG_DSN`
(distinta de `FONDOS_PG_DSN`; `shared.config` carga el `.env` del repo). Tablas: `backlog.BACKLOG` (una fila por ticket),
`backlog.BACKLOG_LOGS` (historial append-only, FK `ON DELETE CASCADE`), `backlog.backlog_link_event` (§3).

Dominios categóricos, **todos con `CHECK` en BD** — nunca inventar un valor fuera de estas listas:

| Columna | Valores |
|---|---|
| `nature` | `BUG` `REQ` `CHG` `OPT` `INV` `DOC` `TSK` |
| `object_type` | `TAB` `VW` `SP` `UDF` `TVF` `JOB` `SCHEMA` `N/A` |
| `priority` | `HIGH` `MEDIUM` `LOW` |
| `status` | `OPEN` `TODO` `IN_PROGRESS` `READY_FOR_DEPLOY` `BLOCKED` `DEFERRED` `CLOSED` |
| `solution_type` | `CODE_FIX` `DATA_FIX` `WORKAROUND` `REJECTED` `DUPLICATED` `DOC_ONLY` `NULL` |

- **Sesión:** confirmar al empezar `[PROYECTO]_[YYYYMMDD]_[TIPO_SESION]_[TEMA_CORTO]` (`TIPO_SESION` ∈ `WKSH` `DEV` `REVB`
  `SYNC` `ANL`).
- **Id:** `FND-NNNN`, acuñado por `backlog.sp_open_ticket` (la forma manual heredada con `nextval` se retiró el 2026-10-28); nunca inventado.
- **Alta:** `shared.backlog_client.open_ticket()` (función `backlog.sp_open_ticket`): crea el ticket `OPEN` con reportero canónico, sesión en el formato de la norma,
  su primer log y su primer evento de estado en una sola llamada (`schema_name`/`object_name` = nombres físicos reales). Ya no existe forma heredada con `INSERT` en `BACKLOG` (retirada el 2026-10-28).
- **Flujo normativo:** `OPEN` → `TODO` → `IN_PROGRESS` (↔ `BLOCKED`) → `READY_FOR_DEPLOY` → `CLOSED`; se retrocede si falla QA. **`TODO` es un paso opcional** (Backlog v3.1): un ticket pasa de `OPEN` a `IN_PROGRESS` sin él, y el gancho de commit lo hace solo con un `Refs:`; `TODO` sirve para marcar «planificado» y es el destino automático de un `DEFERRED` cuya fecha llegó. Un `BLOCKED` cuyo bloqueo resulta inexistente vuelve a `TODO`
  (`BLOCKED` → `TODO` es un movimiento legal de la matriz desde la decisión del propietario del 2026-10-28; antes solo salía a `IN_PROGRESS`, `DEFERRED` o `CLOSED`).
  Empezar a trabajar o comentar pasa a `IN_PROGRESS`. **Nunca sobrescribir progreso previo:** cada avance es un `INSERT` en
  `BACKLOG_LOGS`; `update_ts` lo mantiene un trigger.
- **Cierre:** desarrollado y no desplegado → `READY_FOR_DEPLOY`. Terminado (desplegado, rechazado o duplicado) → `CLOSED` con
  `closure_ts` y `solution_type` obligatorios; en despliegue real, además `deployment_ts` y `release_version`.
- **Cierre de una entrega solo de documentos: `DOC_ONLY` (orden del propietario, 2026-11-28; control `T-DOC-ONLY`).** Para un ticket cuya entrega es un análisis o un documento. Nunca para código, SQL,
  scripts, configuración o datos. Condiciones, todas obligatorias (fail closed): actor `human:*`; ticket `READY_FOR_DEPLOY` (o `IN_PROGRESS`, que `close_release.py` mueve antes); una fila de log que
  empiece por `Owner sign-off`; al menos un commit que lo cite con `Refs:` / `Closes:`, y **todos** publicados en `origin/master` y con solo ficheros de documentación. No exige recibo de pruebas ni sondas
  (`NO_PROBES` / `STALE_PROBES` no aplican); los prerrequisitos, retenciones y avisos de revisión **sí** bloquean. No fija `deployment_ts`: no se despliega nada. Orden:
  `python scripts/gov/backlog/close_release.py --solution DOC_ONLY --release R<aaaa>.<mm>-<TAG> --tickets FND-nnnn --log "..."` (simulacro; `--apply` para cerrar). `CODE_FIX` sigue siendo el valor
  por defecto. Puerta en la base de datos: fase `doc_only` (`db/pg_backlog/99a_doc_only.sql`, `backlog.sp_close_doc_only`); `sp_transition`, el agente y el autopiloto rechazan `DOC_ONLY`.
- **Movimientos (Fase A):** `shared.backlog_client.transition()` (función `backlog.sp_transition`) es la única vía para cambiar estado, campos de cierre, versión de
  release y responsable; escribe el log (el comentario, literal) y el evento de estado (`backlog.status_event`) en una transacción. Reglas: solo los movimientos legales
  del flujo anterior (cualquier atajo exige `p_force` y un motivo de 40+ caracteres, y queda marcado; **reabrir un `CLOSED` ya no es un atajo**: es un evento normal, ver la fase `events` más abajo); un cierre de entrega (`CODE_FIX`,
  `DATA_FIX`, `WORKAROUND`) viene de `READY_FOR_DEPLOY` y exige etiqueta `R<aaaa>.<mm>-<TAG>` (el procedimiento fija `closure_ts` y `deployment_ts`); `WORKAROUND`
  cita su ticket de seguimiento o abre uno `OPT`; `REJECTED` cita el ticket que lo sustituye; `DUPLICATED` cita el que se conserva y registra el enlace `DUPLICATES`;
  `BLOCKED` nombra su bloqueo (un ticket, con su `DEPENDS_ON` garantizado, o una condición escrita) y `DEFERRED` su fecha o suceso de revisión (`backlog.wait_event`).
  `scripts/gov/backlog/close_release.py` (dry run primero) sigue siendo la vía de los cierres de release.
- **Identidad (FND-0330, D5):** todo actor es canónico: `human:<login>` · `agent:<modelo>` · `system:<nombre>`. **Es una sola identidad por proceso y viene del entorno (orden del propietario, 2026-10-28):** `FONDOS_ACTOR` es obligatoria, el cliente se niega a escribir (`ActorUnknown`, sin tocar la BD) cuando falta o no es canónica, un `actor=` explícito debe ser igual a ella,
  y nunca se deduce del usuario del sistema operativo (una sesión de agente corre bajo el login del propietario). Para una sesión de agente se declara en la clave `FONDOS_AGENT_ACTOR` del `.env` (ignorado por git; `shared.config` lo carga) y el cliente la usa SOLO si `CLAUDECODE=1` (el arnés lo fija; la terminal de una persona no), así que una orden del propietario nunca hereda la identidad del agente y `FONDOS_ACTOR`, si existe, manda; debe nombrar el modelo que EJECUTA (con `"model": "opusplan"` el modo de planificación, de solo lectura, usa Opus y toda orden ejecutada, es decir toda escritura, usa Sonnet); si se cambia el modelo de la configuración hay que cambiar la variable a la vez. El entorno garantiza presencia, formato y coherencia, no la verdad: el arnés no expone el modelo a los procesos hijos (limitación L3). Las pruebas fijan `FONDOS_ACTOR` y redirigen el registro local de reserva a un directorio temporal (`shared/testing/sandbox.py`: ninguna prueba deja huella en el repositorio, la sesión falla si la deja, y las cadenas de conexión del backlog en vivo se quitan del proceso de pruebas). **Escritura en vivo (orden del propietario, 2026-10-29):** una persona en una terminal REAL debe teclear una vez por proceso `I CONFIRM THIS IS NOT A SYNTHETIC TEST` (`backlog_client.confirm_live_write`); un proceso NO interactivo (la herramienta de un agente, un script, una tubería, un hook) recibe un **fallo duro con código de salida 1** y no escribe nada (`LiveWriteForbidden`): `close_release.py` (también su simulacro, que escribe y revierte y gasta identificadores), `backlog_step0.py --apply` y `backlog_links.py --apply-review --confirm` lo aplican antes de abrir ninguna conexión, y un test falla si un script nuevo escribe sin pasar por la compuerta. Excepciones, y sólo estas dos, por decisión del propietario (2026-10-29; `NON_INTERACTIVE_OPERATIONS`, lista blanca en la fábrica de conexiones): anotar un log en un ticket EXISTENTE con identidad `agent:`/`system:` (`append_log`, login `backlog_logger`, rutina `sp_append_log`) y la captura automática de incidencias (`report_incident`, login `backlog_incident`, rutina `sp_report_incident`, solo inserción). Las acota la base de datos, no el cliente: ninguno de los dos logins puede abrir, mover, enlazar ni editar nada. «Terminal real» es una consola: en Windows `isatty()` es verdadero para el dispositivo NUL (el stdin de una herramienta de shell), así que se comprueba además `GetConsoleMode`. Límite reconocido: es una guarda del cliente, no una frontera de seguridad: quien posea la cadena de conexión puede saltarla; la frontera real es que la identidad del agente no tenga permiso de escritura (FND-0354: un login de solo lectura).

**IAM (FND-0354, `db/pg_backlog/50_iam.sql`, fase `iam`; runbook `doc/operativos/BACKLOG_IAM_ROLLOUT.md`):** un login por identidad. `backlog_reader` (solo lectura: la única identidad que una sesión de agente conserva en `.env`), `backlog_logger` y `backlog_incident` (arriba) y un login por operador (`human:a.gomez_devops`, `human:j.cormenzana_data`, `human:j.cormenzana_owner`, `human:m.ruiz_qa`; `human:jacor` sigue como alias de la historia). `backlog.actor_login_event` (solo añade) liga login e identidad; `fn_actor_bound`, llamada por `fn_actor_authorized`, hace que un login ligado escriba SOLO como su identidad y que una identidad humana solo se acepte desde un login ligado a ella. Cada vinculación declara quién la hace: `sp_bind_login` exige la identidad humana canónica declarante (`p_declared_by`, guardada en `declared_by`; un login ligado solo puede declarar la suya) y `backlog.v_binding_audit` marca `SELF_BINDING`, `DECLARER_NOT_BOUND_TO_SET_BY`, `LEGACY_NO_DECLARER`, `OFF_HOURS` (fuera de la ventana operativa: por defecto lunes a viernes de 07:00 a 19:00, hora del servidor; la cambia el propietario con `sp_set_binding_window`) y `RECENT` (últimas 24 h; el pre-flight imprime una línea `[ATENCION]` por cada una reciente). Varios logins de una persona cuentan como UNA persona (`person` es un CHECK de la base de datos, no texto libre: exactamente `human:a.gomez`, `human:j.cormenzana` o `human:m.ruiz`, y la identidad ligada debe ser suya). Un agente nunca cuenta como operador. El login compartido `backlog_writer` se retira después, por el propietario: `backlog_phase_a_acceptance.py --verify retire` falla mientras algún login pueda abrir o mover tickets sin estar ligado, o mientras menos de TRES personas distintas ligadas hayan hecho transiciones reales (reserva A-2). Lo «criptográfico» es el certificado de cliente TLS de cada login (`pg_hba.conf`, DevOps); el cliente pasa `sslmode`, `sslcert`, `sslkey` y `sslrootcert` de la cadena de conexión sin tocarlos. Los nombres históricos de
  `BACKLOG_LOGS` no se reescriben: `backlog.actor_alias` los traduce (`python -m shared.backlog_client --check-actors` debe dar 0).
- **Autoridad de escritura de los agentes (Backlog v3 W2, FND-0357; decisión del propietario, 2026-10-31; DDL `97_autonomy.sql`, `migrate_backlog_v2.py --phase autonomy`).** La lista blanca
  `NON_INTERACTIVE_OPERATIONS` suma la operación `agent` (con `gate`, la del gancho, y las dos de 2026-10-29): una identidad `agent:<modelo>` abre y mueve tickets, registra enlaces y notas, crea
  grupos y condiciones de cierre **sin terminal**, con su propio login `backlog_agent` (cadena `FONDOS_BACKLOG_PG_DSN_AGENT` en el `.env` ignorado por git; **sin retroceso a otro login**: sin esa
  cadena, o con `BACKLOG_AGENT_WRITES_ENABLED = False`, todo sigue por la consola como antes). La frontera la pone la base de datos, no el cliente: `backlog_agent` solo ejecuta
  `sp_open_ticket`, `sp_agent_transition`, `sp_record_link`, `sp_append_log`, `sp_annotate_wait`, `sp_create_group`, `sp_group_member`, `sp_add_close_condition` y `sp_retire_close_condition`,
  y no puede escribir ninguna tabla ni llamar a `sp_transition`, a la compuerta, a las retenciones ni a la adjudicación. **`sp_agent_transition`** es `sp_transition` sin lo que un agente no
  puede hacer: ni `p_force` (así que ni movimiento ilegal, ni atajo, ni anulación de la compuerta), ni reabrir un ticket `CLOSED`, ni un **cierre de entrega** (`CODE_FIX`, `DATA_FIX`,
  `WORKAROUND`). Este último queda fuera a propósito: la compuerta de incidentes de auditoría (FND-0264) lee otra base de datos (`fondos`) y la base del backlog no puede imponerla, así que los
  cierres de entrega siguen en `close_release.py` (una persona) hasta que la W3 los lleve al autopiloto, que la lleva consigo (`shared/backlog_release.py`). `REJECTED`, `DUPLICATED` y el resto
  de movimientos legales sí los hace el agente. **`sp_record_link`:** `PROPOSED` libre; `CONFIRMED` exige evidencia escrita de 40+ caracteres; y un par cuyo último evento es una decisión de una
  **persona** (`CONFIRMED` o `REJECTED` de un `human:*`) no lo toca un agente: el enlace lo decide una persona y el propietario siempre puede rechazar después (solo añadir). Las transiciones del
  agente cuentan para la reserva A-2 (`v_shadow_stage`). Hallazgo corregido en el mismo cambio: `create_group`, `group_member`, `add_close_condition` y `retire_close_condition` escribían sin
  pasar por la compuerta de escritura en vivo de la orden del 2026-10-29 (les faltaba `write=True`); ahora la pasan.
- **El autopiloto (Backlog v3 W3, FND-0358; decisión del propietario, 2026-10-31; el bloque W3 de `97_autonomy.sql`, misma fase `autonomy`).** Un ticket se mueve por **evidencia que el sistema registró**,
  no por una declaración. Los tipos de hecho de `ops_event` suman `MERGE` (una fusión en `master` que entrega el ticket: contiene un commit con `Closes: FND-nnnn`), `DEPLOY` (su DDL está aplicado) y
  `CYCLE` (corrió un ciclo tras la fusión). El login `backlog_autopilot` (sin contraseña: la fija el propietario; cadena `FONDOS_BACKLOG_PG_DSN_AUTOPILOT`, **sin retroceso a otro login**; operación
  `autopilot` de la lista blanca) solo ejecuta `sp_record_ops_event`, `sp_append_log` y `sp_auto_transition`, lee `fn_gate_blockers` y no escribe ninguna tabla. **`sp_auto_transition`** es su única
  forma de mover un ticket: fija el actor `system:autopilot`, nunca pasa `p_force` y acepta SOLO dos aristas, siempre citando un evento `MERGE` registrado para ese mismo ticket (sin él, rechaza):
  `IN_PROGRESS` → `READY_FOR_DEPLOY`, y `READY_FOR_DEPLOY` → `CLOSED` como `CODE_FIX` o `DATA_FIX` con etiqueta de release. Para cerrar, la base de datos vuelve a comprobar lo que puede: si la fusión
  toca `db/**` debe existir el `DEPLOY` del ticket; un `DATA_FIX` necesita un `CYCLE` posterior a la fusión y una condición de cierre activa. Las compuertas de la Fase B siguen aplicándose dentro. La
  compuerta de incidentes de auditoría (FND-0264) no puede imponerla la base de datos (lee `fondos`): la aplica el motor de reglas (`shared/backlog_autopilot.py`, puro, probado arista a arista) con la
  regla compartida de `shared/backlog_release.py`, la misma que usa `close_release.py`. `WORKAROUND`, `REJECTED`, `DUPLICATED` y reabrir **nunca** son automáticos. Un commit declara la entrega con
  los tráileres `Closes: FND-nnnn` (cuenta también como `Refs:`) y, solo si no es `CODE_FIX`, `Solution: DATA_FIX`; un valor desconocido no cierra nada. **El proceso** es
  `scripts/gov/backlog/backlog_autopilot.py` (identidad `system:autopilot`, un proceso, una identidad): lee los merges de `origin/master` de los últimos 45 días, toma como entrega cada merge cuya rama trae un
  commit con `Closes:`, registra un hecho `MERGE` por (merge, ticket) con el número de PR, los ficheros cambiados y el `Solution:`, reúne los veredictos de las compuertas (la de entrega de la Fase B, las
  condiciones de cierre de `rfd_matrix_probe.py`, la de incidentes de `fondos`, y, en modo de entrega local, el control `T-RECEIPT-SCOPE` de FND-0388 (`shared/delivery_receipt.closure_blockers`: un cierre `CODE_FIX` o `DATA_FIX` exige un recibo íntegro cuyo alcance cubra todas las rutas cambiadas y que ejecutó al menos una prueba, y una entrega solo de documentos no es un arreglo de código: espera, y `close_release.py` la rechaza); **lo que no se puede leer es un motivo para esperar, nunca un pase**) y aplica el motor. Sin `--apply` solo imprime. El
  **modo** (`BACKLOG_AUTOPILOT_MODE` en `shared/config.py`, un techo que `--mode` solo puede bajar): `OFF` imprime; `SHADOW` (el de salida) registra los hechos y escribe **una nota por decisión** en el
  ticket («movería X a Y, evidencia ...») sin mover nada (desde la fase `events` el modo es un evento de la base de datos, más abajo); `ON` hace además los movimientos mediante `auto_transition`, y un movimiento que la
  base de datos rechaza (una compuerta, un hecho que falta) pasa a ser una nota de espera, una sola vez. Solo escribe con su login (`FONDOS_BACKLOG_PG_DSN_AUTOPILOT`): sin él, o sin el DDL, `--apply` se
  niega con código 2 y no escribe nada; nunca cae a otro login ni pide terminal. **No fabrica `DEPLOY` ni `CYCLE`** (no puede dar fe de su propio cierre): un ticket cuyo merge toca `db/**` espera a que
  la migración del propietario registre el `DEPLOY`, y un `DATA_FIX` a que se registre un `CYCLE`. El gancho `reference-transaction` (`bash scripts/gov/repo/hooks/reference-transaction.sh`, lo instala el
  propietario porque se dispara con **cada** actualización de referencia del clon) lanza el proceso en segundo plano cuando un `fetch` mueve `refs/remotes/origin/master`; no bloquea nunca git.
  **El autopiloto ejecuta el código fusionado, siempre, sea cual sea el estado del árbol de trabajo (FND-0369, sustituido por FND-0379 el 2026-11-03):** escribe en el backlog vivo, así que no puede correr desde un árbol que puede estar en cualquier rama o con ediciones. El gancho instalado (fuera del árbol, de modo que ninguna rama puede cambiarlo) mantiene un **clon limpio** en `out/autopilot_clone`, deja en él `origin/master` (desprendido y forzado; `git clean` solo sobre `shared/` y `scripts/`) y ejecuta el autopiloto **desde allí**: el código es el fusionado por construcción, y lo que contenga el árbol de trabajo (otra rama, ediciones, ficheros sin seguimiento, el trabajo de otra sesión) es irrelevante; el árbol nunca se toca (ni se adelanta ni se fusiona). La copia lee el `.env` y escribe en el `out/` del árbol principal (`FONDOS_ENV_FILE`, `FONDOS_OUT_DIR`, `shared/out_dir.py`: el resumen semanal, la caché de la prueba de módulos, los recibos de pruebas y el estado del publicador). Un solo hilo a la vez (un directorio de bloqueo que caduca a los 30 minutos); un empuje que llega durante una ejecución lo recoge el siguiente turno de esa misma ejecución (hasta tres). **Toda orden git sobre el clon fija su directorio git y su árbol de trabajo:** un clon dañado se borra y se rehace en lugar de dejar que git suba hasta el repositorio principal, donde `checkout -f` destruiría trabajo sin confirmar (hay una prueba que lo exige). Si el clon no se puede crear o llevar a `origin/master`, el gancho deja una línea en `out/audit/backlog_autopilot_hook.log` y no arranca; si `origin/master` no tiene el autopiloto, lo dice y no arranca. Hay que reinstalar el gancho (`bash scripts/gov/repo/hooks/reference-transaction.sh`, una vez, lo hace el propietario porque se dispara con cada actualización de referencia del clon) para que un cambio de este fichero surta efecto.
- **Fase `events` (Backlog v3.1, directiva del propietario del 2026-11-01: quitar las tareas administrativas; `98_events.sql`, `migrate_backlog_v2.py --phase events`).** Principio: cada transición tiene un
  disparador automático y una persona aparece solo como **evento** (un ticket nuevo, una prioridad, una reapertura), nunca como aprobadora.
  - **Reabrir es un evento normal.** `backlog.sp_reopen(ticket, causa, motivo, actor, sesión)` lo puede registrar **cualquier actor** (reabrir es el sentido seguro: añade trabajo y no oculta nada; solo
    cerrar exige evidencia). No lleva `p_force`, no es una infracción (`V-FORCED` ya no cuenta las reaperturas) y `sp_transition` ya no lo exige. La causa queda en `backlog.reopen_event` (solo añadir):
    `REGRESSION`, `INCOMPLETE_FIX`, `COVERAGE_GAP`, `WRONG_ROOT_CAUSE`, `DOWNSTREAM_EFFECT`, `ENVIRONMENT`, `SCOPE_CHANGE`, `OTHER` (una reapertura por `sp_transition` directo queda como `OTHER`), junto con los campos
    de cierre que se limpiaron. **El mismo actor puede retirarla en la hora siguiente** (`sp_rescind_reopen`), siempre que el ticket no se haya movido: el cierre vuelve como estaba y la historia conserva los dos
    movimientos. Aún no se analiza nada: el dato queda para la fase de aprendizaje, que es posterior.
  - **Las retenciones del sistema se liberan solas.** `backlog.fn_auto_release_holds` libera las retenciones `V-COLLISION` y `V-HOOK-BYPASS` de un ticket cuando ya no queda ningún par de colisión suyo sin decidir
    (la ejecutan el autopiloto y los agentes); una retención de otro código, o puesta por una persona, sigue siendo de una persona (`sp_release_hold`).
  - **Los agentes deciden los pares de colisión** con evidencia escrita de 40+ caracteres (`sp_agent_adjudicate_overlap`; `OVERLAPS`, `RELATED`, `DEPENDS_ON` o `NONE`, nunca `REVERT`, que necesita una persona y el sha
    de un commit de reversión). El efecto es el mismo que el de la rutina de la persona porque ambas llaman a `fn_adjudicate_core` (90_collision.sql); un par ya decidido no se vuelve a decidir, así que una decisión
    previa de una persona nunca se pisa. El modo de la puerta de colisión se queda en `AUDIT` para siempre: `BLOCK` y el bloqueo en el `pre-push` quedan retirados.
  - **El modo del autopiloto es un evento** (`backlog.autopilot_mode_event`, `fn_autopilot_mode`, `sp_set_autopilot_mode`), no una edición de fichero: una persona fija cualquier modo; el autopiloto solo se mueve
    entre `SHADOW` y `ON` (nunca se apaga ni levanta un `OFF` que puso una persona). `BACKLOG_AUTOPILOT_MODE` queda como techo en `ON` y el modo efectivo de una ejecución es el **más bajo** de ese techo, de `--mode` y del
    modo de la base de datos (por defecto `SHADOW`); si ese modo no se puede leer (el DDL `events` no está aplicado) la ejecución se limita a `SHADOW`, de modo que un evento de modo ausente nunca enciende el autopiloto.
    **El modo sigue el historial del propio autopiloto, sin revisión humana** (`shared.backlog_autopilot.mode_change`, evaluado al final de cada `--apply` sin `--mode`): `SHADOW -> ON` tras 20 decisiones `SHADOW`
    «de actuar» (no esperas) anotadas desde el último evento de modo, ninguna seguida de una reapertura de su ticket y ningún cierre del autopiloto reabierto en 30 días; `ON -> SHADOW` cuando dos cierres suyos se
    reabren en 30 días. El recuento de decisiones empieza de cero en cada evento de modo, así que un autopiloto degradado no vuelve a encenderse hasta tener un historial limpio y fresco. `OFF` solo lo cambia una persona.
  - **Tres eventos sin disparador ahora lo tienen** (el motor puro de `shared/backlog_autopilot.py`, la ejecución en `scripts/gov/backlog/backlog_autopilot.py`; en `SHADOW` solo escriben una nota):
    - `CLOSED -> IN_PROGRESS` (**REOPEN**, causa `INCOMPLETE_FIX`): un merge **posterior al cierre** cuya rama trae un commit que cita el ticket (`Refs:` o `Closes:`, fecha de autor del último commit que lo cita) y
      cambia código o tests (no `doc/`, `docs/`, `out/`, `deployments/`, `backlog_gate/` ni `.md`/`.txt`/`.rst`) reabre el ticket. Solo un cierre de entrega (`CODE_FIX`, `DATA_FIX`, `WORKAROUND`); un `REJECTED` o `DUPLICATED` no se «entregó».
    - **Un rechazo de la entrega es duradero (FND-0368):** una entrega (el merge con `Closes:`) solo cuenta si es **posterior** al último momento en que el ticket volvió al trabajo desde `READY_FOR_DEPLOY` o `CLOSED`
      (`status_event` en vivo hacia `OPEN`, `TODO` o `IN_PROGRESS`; el merge lleva su fecha de autor). Sin esta regla el autopiloto volvía a mover y a cerrar un ticket rechazado con su propio merge antiguo, durante los 45 días que
      escanea; ahora hace falta un merge nuevo con `Closes:` para entregarlo de nuevo.
    - `BLOCKED -> IN_PROGRESS` (**UNBLOCK**, evidencia `BLOCKER`): el ticket del que depende (la última espera estructurada `BLOCKED`) está `CLOSED`. Un bloqueo por condición o texto libre no lo levanta el sistema.
    - `DEFERRED -> TODO` (**UNDEFER**, evidencia `REVISIT`): la fecha `revisit_by` de la última espera `DEFERRED` ya llegó. `sp_auto_transition` verifica las dos evidencias con sus propios registros, no con un hecho que alguien anotó.
    Cada ejecución con `--apply` en modo `ON` libera además las retenciones del sistema cuya causa desapareció (`fn_auto_release_holds`).

- **Modo de entrega local (FND-0375; decisión del propietario del 2026-11-02: GitHub fuera del ciclo diario, sin CI, las pruebas se ejecutan en local).** Con `BACKLOG_GITHUB_EVIDENCE_ENABLED = False` (`shared/config.py`), una **entrega** es también un commit
  **simple** del historial `--first-parent` de `master` cuyo mensaje diga `Closes: FND-nnnn`, con fecha de autor en o después de `BACKLOG_LOCAL_DELIVERY_SINCE`: su sha completo es la evidencia (hecho `MERGE`, etiqueta de release `R<aaaa>.<mm>-M<sha7>`) y sus ficheros son la
  unión de los de todos los commits desde el corte que citan el ticket (`Refs:` o `Closes:`), de modo que un cambio en `db/**` hecho antes sigue esperando su `DEPLOY`. Los merges se siguen leyendo. Un commit simple que cita un ticket `CLOSED` y cambia código lo reabre, igual que un merge
  (por eso el corte se fijó un segundo después del commit que sacó GitHub del ciclo, que cita el ticket cerrado FND-0336 solo para dejar constancia). **`tests_pass` significa entonces** que existe un **recibo local** (`scripts/gov/delivery/delivery_attest.py`, reglas puras en `shared/delivery_receipt.py`,
  fichero `out/audit/delivery_receipts.jsonl`) que nombra el sha completo de la entrega, cuyo digest sha-256 y cuyo árbol coinciden con los de git, y cuyas pruebas se ejecutaron de verdad y pasaron: código de salida 0, al menos una pasó, ninguna falló ni dio error y el alcance basta
  (`docs_only` si no cambió código, `area` si cambió código fuera de `shared/` y `proyecto*/`, `full` si cambió código de ellos). Sin recibo es «aún no»; un recibo que no pudo arrancar (contenedor caído, intérprete muerto) es «no verificable» y nunca un fallo de prueba. Las pruebas corren sobre una
  clon desechable del repositorio desprendido en el commit exacto (un repositorio git de verdad, porque algunas pruebas llaman a git: un `git archive` sin `.git` hizo fallar cinco en la ejecución base del 2026-11-02), nunca sobre el árbol de trabajo, en un contenedor Postgres desechable de puerto libre aleatorio: no tocan la base viva ni sus cadenas de conexión. Al cerrar, el autopiloto deja en el ticket una línea `closing evidence: ...` con el sha, el recuento y
  el digest. Una invocación mueve y cierra: tras mover un ticket a `READY_FOR_DEPLOY` mira una segunda vez (FND-0374), de modo que un repositorio quieto no espera al siguiente `fetch`. **Límite:** mismo usuario y fichero local: una guarda, no una frontera de seguridad. Volver a GitHub = poner el
  interruptor en `True`.
- **Publicación automática de `master` (FND-0376; directriz D-0: ningún `git push` manual recurrente).** `scripts/gov/delivery/auto_publish.py` empuja `master` a `origin` (nunca forzado) siempre que va por delante. Lo lanza, desprendido, el gancho `post-commit` que instala **una vez** el propietario
  (`bash scripts/gov/repo/hooks/post-commit.sh`: se dispara con cada commit del clon y nunca lo bloquea). Un commit con `Closes:` es una entrega y **espera a su recibo local** (`delivery_attest.py` lo publica al terminar); los demás salen al instante (esa es la copia fuera de la máquina). El empuje mueve
  `origin/master` y con él se dispara el gancho del autopiloto. **Un empuje fallido no espera al siguiente commit:** el propio proceso reintenta con espera creciente (1, 2, 5, 10 y luego cada 15 minutos, hasta 24 h), el vigilante de `owner_deploy.py` lo reintenta en cada pasada (sobrevive a un reinicio) y el
  siguiente commit también. Estado en `out/audit/auto_publish_state.json`. **Nunca en silencio:** tras 15 minutos de fallo (al instante si la historia divergió o falla la autenticación, que ningún reintento arregla y que nunca se fuerzan) abre un incidente con `report_incident` y el vigilante muestra una
  ventana; una entrega que espera su recibo 30 minutos da la misma alerta; el pre-flight imprime `UNPUBLISHED` cuando hay commits sin publicar desde hace 30 minutos o más. `python scripts/gov/delivery/auto_publish.py --now` publica una corrección urgente al instante, sin esperar recibo (no deja recibo: ningún
  ticket se cierra por sí solo con ella); `--status` muestra el estado.
- **El recibo `area` incluye siempre las pruebas de política (FND-0380).** Las pruebas que escanean TODO el árbol buscando una convención (cada componente que llama a `report_incident` necesita un caso de calibración, la puerta única del backlog, la puerta de escritura en vivo, el registro de escritores automáticos, rutas de log, `sqlite3`, relleno silencioso, clave de periodo, bóveda del propietario, normas de lanzadores, humo de puntos de entrada y el barrido `EXPLAIN` de SQL) no tienen módulo propio, así que el alcance `area` (que solo ejecuta las pruebas con el nombre de cada módulo cambiado) nunca las veía: un cambio confinado a `scripts/` o `tests/` habría salido con su defecto. `shared/delivery_receipt.py::POLICY_TESTS` es ese conjunto fijo (y `tests/test_delivery_receipt.py` falla si una prueba NUEVA escanea el árbol y no está en él ni clasificada en `NOT_POLICY` con motivo: nadie tiene que acordarse de añadirla) (unos 60 s en total con el contenedor Postgres); `delivery_attest.py` lo añade a TODA corrida `area` y el recibo lo registra en `files`. Una entrada `archivo::prueba` ejecuta solo esa prueba de un archivo que además tiene pruebas de módulo; una entrada obsoleta hace fallar `tests/test_delivery_receipt.py`. Criterio de aceptación, medido con un clon desechable: un script nuevo que reporta incidentes sin caso de calibración y con sus propias pruebas verdes **falla** su recibo `area` nombrando la prueba de política; un cambio limpio lo **pasa**. Un alcance `full` (obligatorio si cambia `shared/` o `proyecto*/`) ya incluía todo.
- **Selección por impacto (FND-0385; plan aceptado por el propietario el 2026-11-07): optimizar el tiempo de validación, nunca la garantía.** Un cambio de `shared/` o `proyecto*/` sigue siendo `full` (unos 27 min; la mediana de 20 recibos fue 1.600 s) salvo que los propios recibos demuestren que un análisis de dependencias selecciona todo lo que puede fallar. `shared/test_impact.py` es ese análisis (puro, sin git ni ficheros): grafo de imports, aristas por cadena (objetivos de `mock.patch`, nombres de ficheros), por lanzador (`.bat`/`.sh` → el `.py` que ejecutan) y por fichero de datos; los cargadores dinámicos se acotan por literal, por prefijo de f-string o por las cadenas del propio fichero, y un cargador que no se puede acotar depende de forma conservadora de todo su directorio (`NARROW_LOADERS` lo estrecha solo con una prueba que lo reverifica). **Cualquier duda amplía, nunca reduce:** F1 un fichero cambiado o de pruebas no se analiza · F2 cambia la infraestructura de pruebas o el propio selector · F3 el cambio es un nodo central (su cierre alcanza más del 50 % de las pruebas: hoy `config.py`, `owner_vault`, `out_dir` y el grupo `backlog_*`) · F4 un fichero de código cambiado al que no llega ninguna prueba · F5 la selección no es menos de la mitad (o no es más rápida) · F6 más de 20 ficheros de ejecución · F7 sin un recibo `full` verde en la ascendencia de HEAD, o a más de 5 commits de código / 24 h de él · F8 interruptor apagado. Siempre se añaden las pruebas de política, los escáneres del repositorio, las pruebas con subprocesos que un trazador no ve y las que importan algo que no se resuelve.
  **Modo derivado, nunca guardado** (`effective_mode`, función pura de los recibos; `DELIVERY_IMPACT_SELECTION_ENABLED` apaga todo y `DELIVERY_IMPACT_SELECTION_MODE` es solo un techo): **SHADOW** = se ejecuta el `full` de siempre y el recibo (versión 2, bajo el digest) registra qué habría ejecutado el selector y cualquier **escape** (una prueba que falla y que la selección no contenía); pasa a **ENFORCE** por sí solo cuando, para la versión del algoritmo, existe una línea de evidencia `impact_evidence` PASS (la escribe el arnés de evidencia) y una racha de al menos 10 recibos SHADOW en los que el selector decidió `impact`, repartidos en 7 días o más, sin un solo escape; **un escape lo devuelve a SHADOW** y la racha empieza de cero, igual que subir `ALGO_VERSION`. En ENFORCE el recibo es de alcance `impact` y `--verify` **recalcula** la decisión de ese commit: la rechaza si el selector hoy exige `full` o si el recibo no ejecutó alguna prueba que el selector exige. `--scope impact` se rechaza mientras el selector no se lo haya ganado. `available_tests()` solo ofrece las pruebas que el `full` recoge (nunca `upload/**`). `run_pg_tests.py --suite-files` ejecuta el mismo contenedor y las mismas cuatro corridas restringidas a la selección. **Regla de parada:** si el ahorro neto medido es inferior al 20 % del tiempo total de recibos, no hay promoción y el ticket se cierra como no rentable. Límite: igual que los recibos, es una guarda local, no una frontera de seguridad.

**Tabla de eventos de la máquina de estados (cada arista legal de `fn_transition_legal`, más la reapertura).** `RULE` = el sistema hace el movimiento cuando existe la evidencia; `EVENT` = lo registra un
actor (persona, agente o gancho). Ninguna arista es una aprobación: nadie firma una transición, así que no existe una cola para ellas. `tests/test_backlog_edges.py` mantiene esta tabla igual al DDL, al
motor de reglas (`shared/backlog_autopilot.py`, `EDGES`) y a este texto; el texto de las columnas está en inglés porque se genera desde el código.

<!-- EDGES:BEGIN -->
| From | To | Made by | Trigger |
|---|---|---|---|
| OPEN | TODO | EVENT | planned by whoever picks the ticket up |
| OPEN | IN_PROGRESS | RULE | a commit with `Refs:` on the ticket (commit-msg hook, as system:gate) |
| OPEN | DEFERRED | EVENT | deferred with a revisit date or event |
| OPEN | CLOSED | EVENT | closed with its solution (REJECTED / DUPLICATED cite the follow-up ticket) |
| TODO | OPEN | EVENT | returned to the pool |
| TODO | IN_PROGRESS | RULE | a commit with `Refs:` on the ticket (commit-msg hook, as system:gate) |
| TODO | DEFERRED | EVENT | deferred with a revisit date or event |
| TODO | CLOSED | EVENT | closed with its solution (REJECTED / DUPLICATED cite the follow-up ticket) |
| IN_PROGRESS | TODO | EVENT | put back by whoever holds it |
| IN_PROGRESS | BLOCKED | EVENT | blocked on a ticket (structured) or a named condition |
| IN_PROGRESS | READY_FOR_DEPLOY | RULE | a delivery on master that carries `Closes:` for the ticket: a merge, or a plain commit while GitHub evidence is off (MERGE fact) |
| IN_PROGRESS | DEFERRED | EVENT | deferred with a revisit date or event |
| IN_PROGRESS | CLOSED | EVENT | closed with its solution (a delivery closes through READY_FOR_DEPLOY) |
| BLOCKED | IN_PROGRESS | RULE | the ticket it is blocked on is CLOSED (UNBLOCK) |
| BLOCKED | TODO | EVENT | put back by whoever holds it |
| BLOCKED | DEFERRED | EVENT | deferred with a revisit date or event |
| BLOCKED | CLOSED | EVENT | closed with its solution |
| READY_FOR_DEPLOY | IN_PROGRESS | EVENT | the delivery was not complete: back to work |
| READY_FOR_DEPLOY | CLOSED | RULE | every closing condition holds and, for db/** changes, the DEPLOY fact exists (CLOSE) |
| DEFERRED | OPEN | EVENT | returned to the pool |
| DEFERRED | TODO | RULE | the revisit date has been reached (UNDEFER) |
| DEFERRED | IN_PROGRESS | EVENT | taken up before its revisit date |
| DEFERRED | CLOSED | EVENT | closed with its solution |
| CLOSED | OPEN | EVENT | reopened with a cause (any actor; the reopening is the rejection of the delivery) |
| CLOSED | TODO | EVENT | reopened with a cause (any actor; the reopening is the rejection of the delivery) |
| CLOSED | IN_PROGRESS | RULE | a later merge or plain commit cites the ticket and changes code or tests (REOPEN, cause INCOMPLETE_FIX); any actor may also record it |
<!-- EDGES:END -->

  - **El hecho `DEPLOY` no se puede falsificar.** Lo registra solo el login acotado `backlog_facts` (sin contraseña: la fija el propietario; su cadena va al vault del propietario) mediante `sp_record_fact`
    (actor `system:deploy`), y un disparador de `ops_event` rechaza una fila `DEPLOY` de cualquier otro login que no sea superusuario (una migración o un relleno). Es lo que permite al autopiloto cerrar por sí solo
    los tickets cuyo merge toca `db/`.
- **Fase `modules` (Backlog v3 W4b, FND-0360; `99_modules.sql`, `migrate_backlog_v2.py --phase modules`): qué módulos toca cada ticket, derivado.** Registro **derivado y nunca mantenido a mano** (decisión del propietario del
  2026-10-31, que sustituye el rechazo del antiguo «C2» `ticket_object`). `backlog.ticket_module_event` (solo añadir): `(ticket, módulo, símbolo opcional, rol, fuente, actor, evidencia, retractado)`. **Rol:** `TARGET` (su lógica va a
  cambiar; lo declara un agente o una persona), `TOUCHED` (un commit que cita el ticket cambió el fichero; se deriva de git, porque los hechos `COMMIT` solo guardan el asunto), `CITED` (el texto o el `object_name` lo mencionan: solo
  una **propuesta**, nunca forma un cluster; el 2026-11-01 el 70 de 81 tickets abiertos citaban un fichero y los más citados eran herramientas y registros como `backlog_links.py` o `AGENTS.md`). `v_ticket_module` es el conjunto vigente
  (la última fila de cada clave salvo que sea una retractación). `sp_record_module` es la única puerta: idempotente, los hechos derivados (`COMMIT`, `TEXT`, `OBJECT_NAME`) solo los escribe un actor `system:*`, `DECLARED` solo un agente
  o una persona, y **una propuesta que un agente o una persona retractó no la vuelve a escribir la derivación** (un rechazo se mantiene). Reglas puras en `shared/backlog_modules.py`: el módulo es un fichero rastreado; un test es el módulo
  que prueba (`tests/test_x.py` -> el único `x.py`); los registros, la documentación y la configuración (`AGENTS.md`, `doc/`, `shared/config.py`, `migrate_backlog_v2.py`, `.github/`, `*.md`, `*.yml`...) no cuentan. El corredor
  `scripts/gov/backlog/backlog_modules.py` lo ejecuta el autopiloto al final de cada `--apply` (nadie lo lanza) y es idempotente. **No es una puerta:** ninguna transición exige un `TARGET` (el plan original lo pedía con `p_force` como escape;
  un `p_force` es un permiso humano, justo lo que esta serie eliminó), y nadie aprueba una pertenencia. `group_tag.kind` admite `MODULE`.
  **Clusters (W4b, tramo 2; reglas puras en `shared/backlog_clusters.py`, sin DDL nuevo):** el autopiloto mantiene un grupo `MOD.<ruta>` por cada conjunto de tickets abiertos que cambian el mismo módulo, con `sp_create_group` / `sp_group_member`.
  *Arista* entre dos tickets: una señal por módulo compartido, la más fuerte es su puntuación (mismo símbolo `TARGET` 1,0; `TARGET` ambos 0,8; `TARGET` y `TOUCHED` 0,7; `TOUCHED` ambos 0,6; umbral `EDGE_MIN` 0,6); `CITED` nunca crea una
  arista. *Commit de barrido (decisión del propietario, 2026-11-01):* un hecho `TOUCHED` cuya mejor evidencia es un commit que cambió **más de 5 módulos** (`SWEEP_MODULES`) no crea aristas: un commit
  que lo atraviesa todo no dice nada de un módulo concreto. Se mide en módulos distintos, no en ficheros (los documentos y los registros no cuentan), y la evidencia de cada módulo es el commit **más enfocado** que lo tocó
  (`commit <sha>, <n> módulos`); la amplitud se relee de git en cada ejecución, de modo que un hecho registrado antes nunca decide con un dato viejo, y una evidencia sin amplitud cuenta como enfocada. `TARGET` (declarado) no se
  descuenta. Calibrado en vivo: sin la regla 73 % de precisión en 11 pares decididos, con ella 79 % en 14 (recall 11 % → 15 %), y desaparece el enlace FND-0034 / FND-0308, que descansaba en un commit de barrido. *Concentrador:* un módulo que tienen más del 15 % de los tickets **y** más de 5 tickets no une a nadie salvo por un símbolo común. *Cluster:* componente conexa de las aristas; el tope es **8 tickets ABIERTOS** (los cerrados
  no cuentan: un cluster puede tener 50 cerrados). Si lo supera se corta la arista **puente** que lo parte sola (la que deja la parte mayor más pequeña) o, sin puente, las aristas más débiles de una en una hasta la primera
  partición (nunca se hace añicos); un componente cuyas aristas descansan todas en **un único módulo** no se corta, es un *hotspot* (`audit_incident.py`). *Identidad:* un cluster hereda el grupo que ya tiene más de sus tickets abiertos
  (empate: el id menor), un grupo se hereda una sola vez, nunca se renombra y a quien nadie hereda no se le quita a nadie. Un ticket que se cierra **sigue siendo miembro** (el grupo llega a `READY_TO_CLOSE`); solo se quita un ticket
  abierto que ya no comparte módulo, y **una baja hecha por un agente o una persona se mantiene** (la derivación no la deshace). Cada alta lleva su razón («comparte X con FND-n»).
  **Unidad del grupo (FND-0381, directriz del propietario 2026-11-03; `BACKLOG_CLUSTER_UNIT`, `MODULE` | `COMPONENT`, `shared/config.py`):** el grupo es **un módulo** (`derive_by_module`): reúne los tickets que lo cambian y dos tickets quedan agrupados solo si **comparten directamente** un módulo con una arista ≥ `EDGE_MIN`; un ticket está en tantos grupos como módulos comparte y cada grupo se llama como su módulo (`MOD.<ruta>`, para siempre, sin herencia por solape: los grupos se solapan por diseño). Las señales (barrido, concentrador, `CITED`) y el *hotspot* (más de 8 tickets ABIERTOS) son los de arriba. La unidad anterior, la componente conexa, **encadena** (A comparte con B, B con C, y A queda con C; la mayor llegó a 70 tickets): medida sobre las 132 decisiones registradas dio 64 % de precisión en 22 pares frente a **78 % en 37 pares** de la arista directa (recall 39 % frente a 19 %). Vuelta atrás: `"COMPONENT"` (las altas ya escritas son historia y se quedan). *Tope de escritura (medidas del propietario, FND-0370):* antes de escribir, el plan se mide (`guard`: volumen, escrituras por ticket, cuota del ticket más cargado, repetidas) contra `GROUP_CAPS` (150 por ejecución, 6 por ticket, 25 % del total, 0 repetidas); un plan que los supera se **rechaza entero**, no se recorta, y la ejecución lo dice. La primera carga viva escribiría 74 eventos (19 grupos, el ticket más cargado 4).
  **Interruptor `BACKLOG_MODULE_CLUSTERS_MODE` (`OFF` | `AUTO` | `ON`, `shared/config.py`; regla vinculante del propietario, 2026-11-01):** en `AUTO` (valor por defecto) los clusters solo se escriben mientras **demuestran su
  precisión** frente a las decisiones ya registradas: al menos 20 pares decididos dentro de los clusters, precisión ≥ 70 % (positivos = `OVERLAPS` confirmados, negativos = `OVERLAPS` rechazados). La **precisión es la única barra**
  (es lo que evita falsos «compañeros de módulo»); el recall y la base de solo texto se informan pero no deciden, porque los `OVERLAPS` confirmados se hallaron a partir del texto y esa comparación favorece al texto
  (decisión del propietario, 2026-11-01). Con una muestra pequeña **no se escribe nada**; no hay validación manual: el sistema se enciende solo cuando los datos lo demuestran (medido como mucho una vez al día, caché en `out/backlog_modules/proof.json`) y deja de
  formar pertenencias nuevas si la precisión cae bajo el umbral con muestra suficiente. `python scripts/gov/backlog/backlog_modules.py --clusters` lista los clusters (solo lectura) y `--measure` imprime precisión, recall, los 10 mayores y la
  **simulación de T0** (cuántos pares de colisión más habría detectado la regla con estos hechos, y cuántos ya están decididos); no cambia ninguna regla de la puerta de colisión. **T0 no se toca** hasta que el propio `--measure` lo permita (`t0_ready`): entre los pares que los hechos añaden a la regla de
  texto y que ya están decididos (mínimo 20), al menos el 70 % deben ser `OVERLAPS` confirmados; los pares sin decidir son desconocidos, no errores, y una puerta que dispara sobre ellos solo añadiría ruido.
- **Notas de impacto e invalidación de pruebas (Backlog v3 W4, FND-0359; `shared/backlog_impact.py`, `scripts/gov/backlog/backlog_impact.py`, fase `probes` `99_probes.sql`):** un merge que cita tickets (`Refs:` / `Closes:`) pone en aviso, con **una nota** cada uno, a los tickets
  **abiertos** que no cita y que puede afectar (`[impact] merge <sha> ... re-check whether this ticket is resolved or regressed`, clave `IMPACT:<sha12>`, añadida como `system:autopilot` al final de cada `--apply`; nadie la lanza).
  *Señales*, de más a menos fuerte: enlace confirmado `IMPACTS` / `OVERLAPS` con un ticket que el merge cita; `TARGET` declarado; el texto del ticket cita un módulo cambiado (la regla de la puerta de colisión, con su concentrador de
  5 tickets); `TOUCHED`. Los hechos `TARGET` / `TOUCHED` solo cuentan mientras los clusters hayan demostrado su precisión (el mismo listón que los grupos `MODULE`): una señal sin demostrar no hace ruido.
  **Una nota sola no obliga a nada, así que además invalida (decisión del propietario, 2026-11-01).** Si el ticket está `IN_PROGRESS` o `READY_FOR_DEPLOY`, el mismo paso escribe un hecho `INVALIDATED` en `backlog.probe_event` (una vez por
  ticket y merge, sin el tope de las notas: la invalidación llega a TODO ticket afectado). Un ticket **con condiciones de cierre** (`close_condition`) queda `STALE` y la **puerta de entrega** (`fn_gate_blockers` -> `fn_probe_blockers`,
  el gancho que reemplaza al esqueleto de `40_relations_v2.sql`) le pone el bloqueo `STALE_PROBES` a su cierre como entrega (`CODE_FIX` / `DATA_FIX` / `WORKAROUND`): no se cierra hasta que el autopiloto **vuelva a ejecutar sus
  condiciones y pasen DESPUÉS de la invalidación** (hecho `RUN`, solo `system:*`; una condición manual no cuenta como pasada; «después» es el orden de los ids, que no empata). Reutiliza los modos de la puerta (OFF / AUDIT / ENFORCE),
  su única excepción (`p_force` con 40+ caracteres, que un agente nunca puede usar) y su rastro (`gate_audit_event`); el autopiloto ve el bloqueo como un motivo para esperar. Lo hace sin ninguna acción de una persona: reejecuta las
  condiciones en cada pasada y registra el resultado ANTES de leer la puerta, de modo que un ticket cuyas pruebas pasan se cierra en la misma pasada. **Un test que falta es un fallo, no un pase (decisión del propietario, 2026-11-01):** un ticket **sin ninguna condición de cierre** no puede cerrarse como entrega
  (`CODE_FIX` / `DATA_FIX` / `WORKAROUND`): la puerta le pone el bloqueo `NO_PROBES`, con la indicación de cómo definirla, y llega a `CLOSED` en cuanto alguien (la persona o el agente que lo abre o lo trabaja) añade una
  (`backlog_client.add_close_condition`). No es una cola de aprobación: lo resuelve quien crea el ticket, con una línea, y un ticket cuyas condiciones pasan se cierra solo. Un `REJECTED` o `DUPLICATED` no es una entrega y no lo necesita,
  ni lo necesita el paso a `READY_FOR_DEPLOY` (la prueba es la evidencia del cierre). A 2026-11-01 ningún ticket tenía condiciones, y **la misma migración que despliega la puerta da a todo ticket `IN_PROGRESS` o `READY_FOR_DEPLOY` la condición por defecto `tests_pass`**
  (una sola vez, en la misma transacción: la puerta no puede desplegarse sin ella; actor `system:migration`; un ticket que ya tuvo una condición propia, activa o retirada, no se toca; uno que empieza después define la suya). Se sustituye por
  otra más específica retirando la de por defecto (`backlog_client.retire_close_condition`) y añadiendo la mejor.
  **Condiciones que describen la afirmación del ticket (FND-0423, 2026-11-15).** `tests_pass` prueba la suite, no la afirmación de un ticket de datos. Hay dos tipos más para decirla: `audit_isins_clear` (`[dominio, ISIN, ...]`: la última corrida terminada de la auditoría
  estadística no persiste ninguna violación de esos fondos; **un fondo fuera de la instantánea (`SNAPSHOT_HELD_OUT`, un fondo parado) no es una violación pero tampoco está evaluado: es «no se puede decir» (MANUAL), nunca un pase ni el fallo permanente que era**) y `db_check`
  (`[comprobación, *parámetros]` de un registro **cerrado** en `rfd_matrix_probe.py`: `table_rows` = filas de una tabla con nombre frente a un operador de la lista blanca, `ingestion_events` = filas de `ingestion_log` de un paso y estado en los últimos N días, `p2_run_summary` = un `RUN_SUMMARY` con al menos N fondos
  procesados (una prueba POSITIVA de un log) `audit_rule_clear` = la última corrida terminada no persiste violación de UNA regla para esos fondos; ahí un fondo fuera de la instantánea no estorba; y `family_class_collisions`, sin parámetros = ningún par de una misma gestora que la regla de duplicados de la promoción trate como un solo fondo con `fund_family_id` distinto, salvo las parejas de subfondos distintos de `FAMILY_COLLISION_ALLOWLIST`, que solo esta comprobación lee, FND-0444). El SQL de cada comprobación es un literal fijo del módulo: la condición solo lleva el nombre y los parámetros, que se validan
  (`validate_db_check`) antes de ejecutar nada y se enlazan, nunca se interpolan. Una comprobación nueva es un cambio de código con su prueba; un tipo nuevo ensancha el `CHECK` de `close_condition.probe_kind` en `db/pg_backlog/99_probes.sql` (DDL que aplica el vigilante del propietario). **Regla de apertura:** un ticket de datos se abre con una condición que se pueda
  comprobar por máquina, o con una línea en su primer log que diga por qué no la hay; sin ella queda solo con la de por defecto (`tests_pass`) y el barrido de abajo no lo ve: una causa que desaparece sin entrega solo la nota una persona.
  **El barrido posterior al ciclo (FND-0423):** el informe de ciclo (`scripts/launch/p1p2_cycle_report.py`, `collect_closable_on_evidence`) ejecuta, en solo lectura, las condiciones de los tickets abiertos que tienen alguna distinta de la de por defecto y lista, como `[ATENCION]`, los que las cumplen **todas** («cerrables por evidencia»). No mueve nada: cerrar sigue
  siendo un evento (una entrega con `Closes:`, el `close_release.py` del propietario, o un `REJECTED` / `DUPLICATED` del agente). Un ticket con solo `tests_pass` no sale en el barrido (es del autopiloto).
  **`tests_pass` (CI en verde, `shared/backlog_ci.py`, `scripts/gov/backlog/rfd_matrix_probe.py`):** lee, sin ningún secreto y sin leer ninguna variable de la bóveda (el repositorio es público y el autopiloto es un proceso de sesión: `tests/test_owner_vault.py` lo impone; la lectura sin autenticar admite 60 peticiones por hora y, agotada, es «no verificable» hasta que se libera), las ejecuciones de
  comprobación del cambio que entrega el ticket: el **segundo padre** del merge (la cabeza del pull request; el merge en sí no tiene ejecuciones) o el `sha` que la condición nombre. Es verde solo si hay ejecuciones, **todas las
  comprobaciones que la rama exige** (se leen de la protección de la propia rama, no se escriben aquí) han corrido y pasado, y ninguna otra ha fallado, se ha cancelado o sigue en marcha. Sin cambio entregador todavía es «aún no»
  (falso); GitHub ilegible, límite de la API, página incompleta o lista de exigidas ilegible es «no verificable» (ni pasa ni cierra) y el autopiloto lo vuelve a preguntar en su pasada siguiente. El autopiloto le da el último merge de
  cada ticket como evidencia y, con las demás condiciones pasadas, cierra el ticket **sin que nadie intervenga**. **Límites que hay que conocer:** (1) un ticket que no se entrega con un merge que lleve `Closes:` no tiene hecho de
  entrega y el autopiloto no lo cierra por mucho que sus pruebas pasen (p. ej. FND-0322, un commit directo anterior a la protección de la rama, al que además le falta la comprobación `backlog-gate`); (2) «CI en verde» es la prueba
  por defecto, no la específica: no mide, por ejemplo, un ahorro del 3 % (el criterio propio de FND-0322). Una condición `manual` cumple `NO_PROBES` pero nunca pasa sola, de modo que ese ticket lo cierra una persona. No es un `review_flag` (que habría que acusar a mano). *Guarda de fatiga:* un merge que cambia más de 12 módulos no anota nada; como máximo 5 tickets por merge, 1 de ellos sobre la señal más débil; **una nota por ticket y ejecución** (los varios merges que lo afectan se juntan en una sola nota que lleva la clave de cada uno) y
  **como mucho una cada 24 horas por ticket**; 25 tickets por ejecución; un merge de más de 2 días no se anota nunca (la primera ejecución no inunda con historia) y una repetición no escribe nada. La primera ejecución en vivo
  (simulada, solo lectura) habría escrito 9 notas, una por ticket, y no las 32 de «una por merge»: un ticket que cita las herramientas del backlog (p. ej. FND-0331) habría recibido 11. Repetición sobre los últimos 45 días (hoy y con los hechos activos): mediana 1 nota por merge (2), p90 3 (4), máximo 4 (5). Interruptor `BACKLOG_IMPACT_NOTES_ENABLED`;
  `python scripts/gov/backlog/backlog_impact.py --replay` imprime la distribución (solo lectura). **No se construye** la propuesta automática de grupos `TRAIN` por co-cambio del plan original: los clusters `MOD.*` ya son esa señal.
- **Estado de aplicación de la Fase A (FND-0331):** el propietario aplica el DDL por pasos, cada uno con simulacro y acuerdo expreso. **A-1** (`30_transitions.sql`,
  `migrate_backlog_v2.py --phase transitions`) es aditivo: crea el rol `backlog_owner` (sin superusuario ni login) como propietario de las rutinas privilegiadas
  (`SECURITY DEFINER`, `search_path` fijado), las tablas de auditoría y el disparador de la etapa de sombra, que **registra sin bloquear** (V-00) toda escritura directa en
  una columna gobernada. **A-2** (`31_revoke_raw_update.sql`, `--phase revoke`) retira al escritor el `INSERT` y el `UPDATE` directos, y el script **se niega** a aplicarlo
  salvo que haya 50 transiciones consecutivas no sistémicas sin V-00 (`backlog.v_shadow_stage`). A-1 está aplicado y las formas heredadas de escritura directa se retiraron del código (orden del propietario, 2026-10-28):
  sin A-1 las funciones de escritura del cliente y `close_release.py` fallan en voz alta y no escriben nada; `report_incident` deja la incidencia en el registro local de reserva.
- **Excepciones de escritura directa tras A-2 (D3, enumeradas y justificadas):** **E1** `INSERT` en `BACKLOG_LOGS` (notas de progreso, solo añadir; el autor debe ser
  canónico o tener alias); **E2** `INSERT` en `backlog_link_event` (solo añadir, con FK y `CHECK`; la Fase B lo lleva a una rutina; mismo control de autor); **E3**
  `UPDATE` de `title`, `nature`, `schema_name`, `object_type`, `object_name`, `priority`, `session_id` y `scenario_description` (atributos descriptivos y de triaje; `update_ts`
  registra que cambió algo pero no qué: laguna de auditoría conocida). Todo lo demás pasa por rutinas.
- **Identidad: humanos solo por el rol del propietario; agentes con su modelo (FND-0337, decisión del propietario 2026-10-27).** Un actor `human:*` solo se acepta desde una
  conexión cuyo *login* es `backlog_human` (o miembro suyo; un superusuario pasa): lo exigen `sp_open_ticket` y `sp_transition` (y por ellas `sp_close_release`) mediante
  `backlog.fn_actor_authorized`, que mira `session_user` y no `current_user` (un `SET ROLE` no convierte una sesión del escritor compartido en la del propietario), y, tras A-2,
  el disparador de autor de logs y eventos de enlace. La identidad genérica `agent:claude` (a la que resuelven `claude`, `claude-code`, `CLAUDE_SESSION`...) se rechaza en toda
  escritura nueva: un agente nombra su modelo. Asignar trabajo a una persona sigue permitido (no es escribir *como* ella). El rol se crea con el paso 32
  (`migrate_backlog_v2.py --phase human`) **sin contraseña**: la fija el propietario en su propia sesión y su cadena de conexión (`FONDOS_BACKLOG_PG_DSN_HUMAN`) vive fuera de
  `.env` y del entorno que heredan los agentes; el cliente la usa solo para actores humanos y falla en voz alta si falta (`HumanDsnMissing`), sin volver al escritor compartido.
  Mientras el rol no exista, las identidades humanas no se imponen (nada se rompe antes de aplicarlo). Los agentes siguen siendo declarativos entre sí.
- **Historial de cambios descriptivos (FND-0338, decisión del propietario 2026-10-27):** `backlog.field_change_event` (solo añadir, propiedad de `backlog_owner`) registra, mediante
  un disparador, cada cambio de las ocho columnas de la excepción E3 (valor anterior y nuevo, actor declarado, login, aplicación). El actor lo declara el cliente por transacción
  (`backlog.actor`; `backlog_client.update_attributes()` lo hace); una declaración no canónica o no permitida desde esa conexión se registra como actor `NULL`, de modo que la
  proporción de cambios sin atribuir se mide (`v_field_change_attribution`). Paso 33 (`--phase history`). La limitación E3 solo se da por resuelta cuando hay cambios reales
  registrados y esa proporción se ha medido y anotado en el ticket.
- **Compuerta de entrega, banderas de revisión y retenciones (FND-0333, Fase B; autorizada por el propietario el 2026-10-28; DDL `40_relations_v2.sql`, `--phase relations`).**
  `READY_FOR_DEPLOY` y los cierres de entrega (`CODE_FIX`, `DATA_FIX`, `WORKAROUND`) se evalúan contra los prerrequisitos `DEPENDS_ON` **confirmados** aún abiertos, las retenciones abiertas y las
  banderas de revisión sin reconocer. `REJECTED` y `DUPLICATED` **nunca** pasan por la compuerta. **Despliegue por fases (decisión del propietario, 2026-10-28):** la compuerta tiene un **modo**
  (`backlog.gate_switch`, solo añadir; el despliegue siembra `AUDIT`): en `AUDIT` cada movimiento evaluado se **registra** (`backlog.gate_audit_event`, `v_gate_audit_violation`; el evento de estado
  lleva `detail.gate_audit`) y **no se rechaza nada**; en `ENFORCE` un bloqueo rechaza el movimiento (el error lista los bloqueos) salvo `p_force` con motivo de 40+ caracteres, que queda en el
  evento de estado (`forced`, `detail.gate_override`) y se cuenta (`V-FORCED`); `OFF` no evalúa. **Solo un actor humano** (el rol del propietario) cambia el modo con `backlog.sp_set_gate`, y
  `ENFORCE` se rechaza hasta que la ventana de auditoría esté limpia (`v_gate_audit_window.clear`): 48 horas o más en `AUDIT`, ninguna violación registrada en las últimas 48 horas y movimientos
  evaluados en esas 48 horas sobre **al menos cinco tickets distintos** (decisión del propietario, 2026-10-28: un solo movimiento trivial no prueba la lógica bajo carga real); volver a `AUDIT` abre
  una ventana nueva. **Anulación ejecutiva (FND-0350, especificación aprobada por el propietario el 2026-10-28):** `backlog_client.set_gate('ENFORCE', motivo, executive_override=True)` (función `backlog.sp_set_gate` con `p_executive_override`) omite SOLO la condición de la ventana: únicamente para `ENFORCE`, únicamente un actor humano por el rol del propietario (un agente no puede pasarla nunca: la ejecuta el propietario en su sesión), con un motivo de 80+ caracteres que cite la directiva escrita; la fila queda marcada (`gate_switch.override`), `v_gate_override_event` las lista (código `V-GATE-OVERRIDE`, se cuenta y nunca bloquea) y el pre-flight lo muestra. Ya no hace falta ninguna inserción directa en `gate_switch` (un test de repositorio lo vigila). Una **bandera** (`backlog.review_flag`) se levanta en el
  otro extremo de un enlace `IMPACTS`, o de un `OVERLAPS` que lleve `absorbs`, cuando un ticket llega a `READY_FOR_DEPLOY` o se cierra; se reconoce con `backlog_client.ack_review()`.
  Una **retención** (`backlog.hold_event`) la levanta cualquiera (`raise_hold`) y **solo un humano la libera** (`release_hold`). `SUPERSEDES` solo sugiere cerrar el ticket sustituido
  (`v_supersede_suggestion`). **`deployment_ts` es hora del sistema** (limitación L1 de `doc/especificacion/LIMITACIONES_CONOCIDAS_BACKLOG_V2.md`): las rutinas lo sellan con la hora del cierre y **no existe ninguna rutina que lo corrija** (la única corrección, la de FND-0193, es el evento de estado 353; el propietario retiró la rutina el 2026-10-28). Un `UPDATE` suelto es una escritura directa (V-00) y reinicia el contador del paso A-2. `open_ticket()` propone como `PROPOSED RELATED` (origen `SOURCE`) los `FND-nnnn` citados en el texto. **Además propone en la misma llamada (FND-0378, plan paso 2.8a):** una vez confirmado el ticket, una llamada sin conexión inyectada calcula los tickets abiertos más cercanos por texto (el mismo orden que `backlog_links.py --new`: un rango, no un veredicto), los módulos que cita el texto (`shared/backlog_modules.py`) y los tickets abiertos que cambian esos módulos; los devuelve en el resultado (`.neighbours`, `.modules`, `.same_module`, `.proposal_note`) y, para un actor `agent:` o `system:`, los deja en **una** línea de log del ticket nuevo. Es información: **no se registra ningún enlace** (el orden por texto no tiene un umbral que separe vecinos de no vecinos), nadie aprueba nada y un fallo al calcularlo nunca falla la apertura (`proposals=False` lo apaga). Los grupos `MOD.*` siguen formándose solos cuando los clusters demuestran su precisión. El paso 0 (`scripts/mig/backlog/backlog_step0.py` y su manifiesto) lo
  ejecuta el propietario tras desplegar la fase: añadir-solo, idempotente, sin revertir ningún cierre ni enlace.
- **Cierre de tickets vinculados a un defecto de auditoría (FND-0264):** un ticket enlazado a un incidente de `control.audit_incident` no se cierra hasta que el incidente esté `CERTIFIED` (re-auditoría posterior y completa) o `ACCEPTED` (residuales vigentes). `scripts/gov/backlog/close_release.py` (envoltorio de `sp_close_release`) lo aplica; ver `GOBIERNO_CONTROLES.md` §9.
- **Captura automática** (`report_incident()`, `capture_exceptions()`, `install_excepthook()`): ante una excepción sin tratar abre
  un ticket `OPEN`/`BUG`/`HIGH`/`SYSTEM_AUTODETECT` o, si ya hay uno abierto con el mismo `(project_code, object_name)` en 24 h,
  añade una nota de reincidencia. Es no-op (nunca lanza ni enmascara la excepción original) si `FONDOS_BACKLOG_PG_DSN` no está
  definida. Política de solapamiento: §7.
- **Analítica:** `backlog.vw_backlog_kpis` (lead time, despliegue, desgloses) y `backlog.sp_close_release(p_release_version)`
  (cierra en bloque los `READY_FOR_DEPLOY` de una release, fija `deployment_ts`, deja log).

## §3. Relaciones entre tickets

Un enlace va **de → a** (una dirección por par), con uno de los tipos de la tabla:

| Tipo | Significa |
|---|---|
| `DEPENDS_ON` | `from` no puede terminarse/validarse antes que `to` |
| `RELEASE_WITH` | ambos deben activarse en la misma release |
| `OVERLAPS` | mismo objeto de código, columna, interruptor o señal: un cambio en uno cambia el otro (`absorbs` dice qué alcance) |
| `DUPLICATES` | `from` duplica a `to` (`to` es el que se conserva) |
| `SPLIT_FROM` | `from` se separó de `to` |
| `RELATED` | solo contexto |
| `IMPACTS` | un cambio en `from` cambia `to` (Fase B: levanta una bandera de revisión en `to` cuando `from` llega a `READY_FOR_DEPLOY` o se cierra) |
| `SUPERSEDES` | `from` sustituye a `to` (Fase B: solo sugiere cerrar `to`) |

**Almacén:** una tabla **append-only** `backlog.backlog_link_event` — cada propuesta, confirmación, rechazo o recalificación es
una fila nueva (quién, cuándo, evidencia, `absorbs`); nada se actualiza ni se borra. Estados de evento: `PROPOSED`, `CONFIRMED`,
`REJECTED`. El estado **vigente** de un par es su último evento: vista `backlog.v_backlog_link`
(`ORDER BY event_ts DESC, event_id DESC`, desempate determinista — salvaguarda S-3). `backlog.v_open_link_graph` lista los
enlaces confirmados que tocan algún ticket abierto y marca `blocked_by_open` (un `DEPENDS_ON` cuyo prerrequisito sigue abierto).
Hasta la Fase B no hay trigger que bloquee cambios de estado: pasar de `BLOCKED` a `IN_PROGRESS` es una decisión deliberada, la herramienta solo avisa. **Desde la Fase B** (§2, compuerta de entrega) un
`DEPENDS_ON` confirmado y abierto sí impide `READY_FOR_DEPLOY` y los cierres de entrega (con `p_force` y motivo como única salida contada); el resto de cambios de estado sigue sin bloqueo. Un
`DEPENDS_ON` nuevo (`PROPOSED` o `CONFIRMED`) que cerraría un ciclo se rechaza al registrarlo. La tabla gana la columna `origin` (diccionario abajo). Un enlace se
retira con un evento `REJECTED` nuevo (nunca se edita): así se hizo con `FND-0333 → FND-0331` el 2026-10-28, porque la Fase B necesita el paso A-1 (vivo y aceptado) y no el A-2.

El DDL **lo aplica el propietario** (`python scripts/mig/backlog/migrate_backlog_links.py --apply`; simulacro por defecto). Hasta
entonces las herramientas funcionan en solo lectura y avisan «almacén sin aplicar».

**Diccionario de datos: `backlog.backlog_link_event.origin`** (columna nueva de la Fase B; valores fijados por un `CHECK`, por `backlog_client.LINK_ORIGINS` y por esta tabla — un test exige que
los tres coincidan; ningún consumidor existente lee la columna ni la vista `v_backlog_link` la expone):

| Valor | Cómo nació el evento |
|---|---|
| `REVIEW` | la revisión fuera de línea de `backlog_links.py` (valor por defecto: todo evento anterior a la Fase B) |
| `GATE` | registrado por una compuerta (reservado para la Fase C) |
| `STEP0` | las correcciones históricas de `scripts/mig/backlog/backlog_step0.py` |
| `SOURCE` | propuesto por `backlog_client.open_ticket()` a partir de los `FND-nnnn` citados en el texto de un ticket nuevo (siempre `PROPOSED` / `RELATED`) |

## §4. Procedimiento

| Momento | Qué se hace | Herramienta |
|---|---|---|
| **Antes de abrir** un ticket | Mirar los 3 tickets abiertos más cercanos al texto. Es un **ranking, no un veredicto**: añadir al existente o abrir uno enlazado | `backlog_links.py --new "<texto>"` |
| **Al empezar** un ticket | Listar vecinos y candidatas; **sale con 1** mientras un `DEPENDS_ON` confirmado tenga el prerrequisito abierto. Escribir en el primer log `afecta / afectado por / puede absorber` y, en el plan, qué alcance relacionado se absorbe, cuál se deja deliberadamente y la interfaz que el otro debe respetar | `backlog_links.py --for FND-nnnn` |
| **Al empezar** un ticket de código o de datos | **Definir su condición de cierre** (una prueba de aceptación que una máquina pueda evaluar). Sin ella la puerta de entrega bloquea el cierre (`NO_PROBES`, §2): un test que falta es un fallo, no un pase | `backlog_client.add_close_condition(ap, kind, args, reason)` |
| **Durante** el trabajo | Un hallazgo fuera de alcance se anota en el log del ticket relacionado existente; no se abre ticket nuevo ni se descarta | — |
| **Al cerrar** | El log dice qué queda (alcance absorbido cumplido, o lo que pasa al otro ticket) y sigue la higiene de §4.1 | — |
| **Cada sesión de revisión** | Barrido: `--all`, revisar candidatas por lotes, aplicar | §6 |
| **Cada ciclo P1+P2** | Una línea en el informe de ciclo (`Relaciones del backlog`) y un `[ATENCION]` si hay tickets en curso con prerrequisito `DEPENDS_ON` abierto; otra (`Violaciones del backlog`) con el total y los 3 códigos principales de §4.2, y otra (`Lecturas de estado del backlog`) con las copias de estado leídas antes del último cambio del ticket (§4.3) | `p1p2_cycle_report.py` |

### §4.1. Higiene del registro (origen: FND-0323)

Un ticket deja de ser fiable cuando su texto, su estado o sus cifras divergen del sistema. Reglas de procedimiento:

1. **Condición de cierre → entrada de salida.** Cuando un log declara una condición de cierre («cerrar tras el próximo ciclo con deriva
   0», «sigue abierto hasta que el pase P1 escriba los 14»), la entrada que la cumple se escribe **en la misma sesión que la
   observa**, con el recuento y su fecha. Todo recuento en un log lleva **fecha y población**.
2. **Estado sincronizado.** Un `BLOCKED` por instrucción del propietario nombra la condición que lo levanta; al cumplirse (p. ej.
   la liberación) el estado se mueve en esa sesión. Los tickets `RELEASE_WITH` o acoplados en código se cierran como **una sola
   acción** (con la fase D, un grupo `TRAIN`, §4.2). Una decisión pendiente del propietario se registra como grupo `DECISION` (§4.2;
   sustituye a la etiqueta de texto «DECISION PENDIENTE» mientras la fase D no esté aplicada), para que la revisión periódica la liste.
3. **Premisa vigente.** En cada liberación o promoción se listan los tickets abiertos que citan los interruptores o parámetros
   cambiados (la señal S3 de §6 ya extrae ese vocabulario); cada uno recibe un log «premisa cambiada» (con qué hay que volver a
   medir) o se cierra como obsoleto (`REJECTED`) citando el ticket que lo supera.
4. **Relaciones declaradas en el código.** Si un comentario o un módulo dice que un ticket protege o depende de otro, el enlace se
   registra en la siguiente revisión (§6); `--review-out` solo propone lo que ve en el texto de los tickets.
5. **Población declarada.** Todo recuento nombra su población. Por defecto el alcance **excluye** los ISIN con
   `KIID_Status = WRONG_DOC` (regla del propietario, 2026-10-25: sin documento válido no se descubren los atributos que salen del
   KIID) y los retirados, salvo que el ticket trate precisamente de ellos.
6. **Cifras reproducibles.** La evidencia numérica nombra su definición (consulta, patrón, fuente de datos) o la ruta del script que
   la produce; sin ella la cifra no se puede volver a medir ni comparar.
7. **Cierre y referencias.** Al cerrar se busca el id del ticket y sus interruptores en comentarios de código y documentos; cada
   hallazgo se actualiza o se lista en el log de cierre.

Estado de aplicación: son reglas de procedimiento y las comprueba quien abre, empieza o cierra el ticket. Herramientas (FND-0323), todas
**bajo demanda y de solo lectura**, elegidas por medición y no integradas en ningún ciclo: `scripts/gov/backlog/backlog_hygiene.py
--premise-sweep` (regla 3; encuentra los tickets que citan un identificador cambiado, **no** los que no citan ninguno) y
`--stale-status` (regla 2; señal débil: encuentra lo que nadie toca, no lo que ya está hecho); y el filtro de población (regla 5) en la
línea «sin divisa de clase» del informe de ciclo. **No existe** detección automática de decisiones pendientes: un marcador de texto
libre acertó en torno a 1-2 de 5 y sería ruido; la etiqueta estructurada «DECISION PENDIENTE» de la regla 2 es la vía, y se
automatizará solo si aparecen entradas que lo justifiquen. El barrido de premisas no se ejecuta solo en cada liberación: lo lanza quien
libera.

Reglas que la fase D (§4.2) ya comprueba con un código de `backlog.v_backlog_violations`: regla 2, `BLOCKED` sin bloqueador estructurado
(`V-BLOCKED-NO-BLOCKER`), `DEFERRED` sin revisión (`V-DEFERRED-NO-REVISIT`) o con la fecha de revisión vencida (`V-REVISIT-EXPIRED`);
la apertura retroactiva de §4 «Antes de abrir» (`V-FAST`). Las reglas 1 y 3 a 7 siguen siendo de procedimiento.

### §4.2. Grupos, violaciones y métricas (fase D, FND-0335)

DDL `db/pg_backlog/60_groups_violations.sql`, aplicado por el propietario con `scripts/mig/backlog/migrate_backlog_v2.py --phase groups` (simulación
por defecto; reversión `--down`, que conserva los grupos). Especificación: `PROPUESTA_BACKLOG_V2.md` §6.5 y §7.

- **Grupos.** `backlog.group_tag` con `kind` ∈ {`TRAIN`, `THEME`, `DECISION`} y altas y bajas solo de inserción (`group_member`), siempre
  por `shared.backlog_client.create_group()` / `group_member()`. `v_group_status` da `EMPTY`, `OPEN` o `READY_TO_CLOSE` (todos los
  miembros `CLOSED`: una persona decide lo que sigue; nada se cierra solo). Al aplicar la fase, los enlaces `RELEASE_WITH` confirmados
  pasan **una vez** a grupos `TRAIN-<id menor>` (el tipo de enlace se mantiene); una baja hecha después no se deshace al reaplicar.
- **Violaciones.** `v_backlog_violations`, una fila por violación: `V-00`, `V-FORCED`, `V-FAST` (`CODE_FIX`/`DATA_FIX` creado y cerrado
  en menos de 1 h, por las columnas registradas, así que cuenta la historia), `V-BLOCKED-NO-BLOCKER`, `V-DEFERRED-NO-REVISIT`,
  `V-REVISIT-EXPIRED` (se lista; nada transita solo), `V-WORKAROUND-NO-OPT` (sin seguimiento registrado por `sp_transition` ni enlace
  a un ticket `OPT`), `V-DUP-NO-LINK`, `V-HOLD-OPEN` (retención abierta más de 48 h: `ATENCION`; más de 96 h: `ALERTA`). Los códigos
  de la fase C (`V-RETRO`, `V-WORK-ON-CLOSED`, `V-HOOK-BYPASS`, `V-GATE-*`) se añaden con ella y `V-STALE-READ` vive en `fondos`
  (FND-0332); `tests/test_backlog_violation_catalogue.py` falla si un código del catálogo no está en ninguna de las dos listas.
- **Métricas lean.** `v_backlog_lean_metrics`, en horas: plazo total (`creation_ts` → `closure_ts`, vale para la historia); tiempo de
  ciclo (primer `IN_PROGRESS` → último cierre) y espera en `READY_FOR_DEPLOY`, solo con eventos `LIVE`: un ticket sin ellos da NULL, no
  una cifra inventada con el `BACKFILL`.
- **Cierre de impacto.** `v_impact_closure`: desde cada ticket, los tickets **abiertos** a los que llega un cambio por enlaces
  confirmados, hasta 5 niveles. `IMPACTS` va de origen a destino; `DEPENDS_ON` del prerrequisito al dependiente; `OVERLAPS` y
  `RELEASE_WITH` en ambos sentidos; `RELATED`, `SPLIT_FROM`, `DUPLICATES` y `SUPERSEDES` no propagan.

### §4.3. Lectura del estado en el momento de decidir (FND-0332)

El estado de un ticket se lee **en el punto de decisión** (promoción P3, residuales aceptados, informe de ciclo:
`shared.backlog_client.get_action_point_status()`); `gestion` no guarda copias para nadie. Toda copia guardada en `fondos` lleva **la hora
en que se leyó**: `control.cycle_flag.ap_status_read_ts` (bloque `cycle_flag_read_ts` de `db/pg/35_control.sql`, aplicado por el
propietario con `scripts/mig/fondos/migrate_cycle_flag_read_ts.py`; NULL si la lectura falló o la fila es anterior). El informe de ciclo compara
cada copia del último ciclo con el último evento de estado del ticket (`backlog_client.latest_status_events()`): una copia leída antes
de que el ticket se moviera es `V-STALE-READ` (línea `Lecturas de estado del backlog` y un `[ATENCION]` con los tickets); un evento
`BACKFILL` no cuenta como movimiento. La reacción al cierre ya existe: un residual aceptado bajo un ticket `CLOSED` sale como
`[ATENCION]` (`accepted_residuals.attention_lines`). No hace falta ningún proceso periódico.

### §4.4. Sincronización con el sistema: commits, condiciones de cierre y estado (fase C, tramo 1, FND-0334)

DDL `db/pg_backlog/70_sync.sql`, aplicado por el propietario con `migrate_backlog_v2.py --phase sync` (necesita la fase D; la reversión
conserva `ops_event` y `close_condition`). Especificación: `PROPUESTA_BACKLOG_V2.md` §6.4.8.

- **Hechos operativos.** `scripts/gov/backlog/backlog_sync.py` lee `git log origin/master` y registra en `backlog.ops_event` un evento `COMMIT` por
  (commit, ticket), con la hora de autor, como `system:sync`. Es idempotente (recorre toda la historia cada vez; no hay marca de agua que
  perder). Simulación por defecto; `--apply` escribe. El id se cita de dos formas: el tráiler `Refs: FND-nnnn` (origen `REFS`: «este
  commit es trabajo en el ticket») o el asunto (origen `SUBJECT`: una mención, que no distingue trabajo de referencia). Los ids que no
  existen en el backlog (el hueco FND-0339..FND-0349) y los tokens mal formados (`fnd0193`, `FND_0193`) se informan y se omiten.
- **Avance automático** (interruptor `BACKLOG_AUTO_FORWARD_ENABLED`, activado). Solo para un commit registrado **por primera vez** cuyo
  tráiler `Refs:` cita un ticket en `OPEN` o `TODO`: pasa a `IN_PROGRESS` como `system:sync`, con el commit como evidencia. Nunca desde
  `BLOCKED` ni `DEFERRED`, nunca hacia atrás, nunca por una mención en el asunto y nunca otra vez por un commit ya registrado: un ticket
  que una persona devolvió a `TODO` se queda donde lo puso. Los cierres siguen siendo manuales. Con el interruptor apagado se registran
  los hechos y las violaciones y no se mueve nada.
- **Violaciones** (`v_violations_c`, unidas a `v_backlog_violations`): `V-RETRO` (el primer commit que cita el ticket es anterior a su
  `creation_ts`: el trabajo se hizo antes de que el ticket existiera) y `V-WORK-ON-CLOSED` (un commit que cita un ticket `CLOSED`, posterior
  a su cierre; si se reabre, deja de contar).
- **Condiciones de cierre.** `backlog.close_condition` (alta y baja solo de inserción) sustituye al diccionario `SPEC` de
  `rfd_matrix_probe.py`: añadir un ticket a la matriz ya no es un cambio de código (`backlog_client.add_close_condition()` /
  `retire_close_condition()`). `rfd_matrix_probe.py --seed` copia `SPEC` una vez (solo tickets aún en `READY_FOR_DEPLOY`); `--close-ready` lista
  los tickets cuyas sondas pasan todas (cerrar sigue siendo una decisión). Hasta aplicar la fase, la sonda usa `SPEC`.
- **Flujo de estado.** `v_status_feed`: cada evento de estado con su hora, para los consumidores de `fondos` (lectura desde una marca:
  `event_id > n`).
- **Pendiente de los tramos 3 y 4:** la regla de colisión con adjudicación y modos, la atestación firmada y el CI. El gancho `commit-msg`
  (tramo 2) está en §4.5.

### §4.5. El gancho `commit-msg` y la detección de elusión (fase C, tramo 2, FND-0334)

DDL `db/pg_backlog/80_hook.sql`, aplicado por el propietario con `migrate_backlog_v2.py --phase hook` (necesita el tramo 1 y la fase B; la
reversión conserva `gate_check` y `hook_bypass` y **no libera** ningún bloqueo). Especificación: `PROPUESTA_BACKLOG_V2.md` §6.4.1 y §6.4.6.
Lectura común del mensaje (gancho y sincronización): `shared/backlog_gate.py`.

- **Instalación.** `bash scripts/gov/repo/hooks/commit-msg.sh`, una vez por clon (mismo patrón que `pre-commit.sh`). Instala `commit-msg`, que
  ejecuta `scripts/gov/backlog/commit_msg_gate.py`, y `pre-rebase`, que se niega a reorganizar `master`. Un `git commit --no-verify` se salta ambos.
  El instalador puede ejecutarse desde Windows (Git Bash) o desde WSL: ambos escriben en el mismo `.git/hooks`. **Pero el gancho usa el intérprete del
  `git` que hace el commit:** con Git de Windows encuentra `%USERPROFILE%\.conda\envs\des\python.exe`; con el `git` de WSL cae en el `python3` de la
  distribución, que no tiene los paquetes del proyecto, y el commit sale con `Backlog-Gate: offline` (sin penalización; `backlog_sync.py` lo ve como pendiente).
  Para obtener un nonce, hacer el commit con Git de Windows.
- **Qué hace el gancho**, solo en un commit cuyo asunto o tráiler `Refs:` cita un ticket (los demás no tocan la base de datos):
  (1) un token mal formado (`fnd0193`, `FND_0193`, `FND-193`) **rechaza el commit** —es un error de escritura que se corrige solo— y un id
  que no existe en el backlog se avisa; (2) comprobación de colisión: hueco hasta el tramo 3; (3) un tráiler `Refs:` sobre un ticket en
  `OPEN`/`TODO` lo pasa a `IN_PROGRESS` como `system:gate` (interruptor `BACKLOG_AUTO_FORWARD_ENABLED`; nunca desde `BLOCKED`/`DEFERRED`,
  nunca por una mención en el asunto); (4) escribe una fila en `backlog.gate_check` (`sp_gate_check`) y añade el tráiler
  `Backlog-Gate: <nonce>`, con el nonce ligado al árbol preparado (`git write-tree`); un tráiler anterior (un `--amend`) se sustituye.
- **Nunca bloquea, salvo el punto 1** (y la trazabilidad estricta, si el propietario la activa: ver abajo). Base no alcanzable, más de 3 s o cualquier error: el commit sale con `Backlog-Gate: offline` y
  `backlog_sync.py` hace después el movimiento y la comprobación, sin penalización.
- **El gancho es no interactivo y escribe con su propio acceso acotado** (autorización del propietario, 2026-10-31, excepción a la orden del
  2026-10-29, en los mismos términos que `agent_log` e `incident`: la operación permitida es `gate`). Corta la entrada estándar (nada pide
  nunca una confirmación) y solo escribe por el rol `backlog_gate`, que **ejecuta tres rutinas y nada más**: `fn_gate_statuses` (estado de los
  tickets citados), `sp_gate_forward` (`OPEN`/`TODO` → `IN_PROGRESS` como `system:gate` mediante `sp_transition`; cualquier otro estado queda
  como está y el actor está fijado) y `sp_gate_check`. No tiene permiso sobre ninguna tabla, ni sobre `sp_transition`, bloqueos o aperturas.
  Lo crea el DDL de la fase `hook` **sin contraseña** y sin pertenecer a `backlog_writer`; el propietario fija la contraseña en su sesión
  (`ALTER ROLE backlog_gate PASSWORD '...'`) y pone la cadena de conexión en `FONDOS_BACKLOG_PG_DSN_GATE` (`.env`, ignorado por git). **Sin
  esa variable no hay escritura viva y nunca se cae al acceso general:** el commit sale con `Backlog-Gate: offline` y `backlog_sync.py
  --apply` hace el movimiento. `offline` solo ocurre, pues, si el acceso no está provisionado, la base no responde o se agota el
  presupuesto de 3 s; no es el camino por defecto. Riesgo aceptado: cualquier sesión que lea `.env` puede usar ese acceso, cuyo alcance es
  mover un ticket abierto a en curso como `system:gate` y escribir nonces.
- **Trazabilidad estricta** (interruptor `BACKLOG_REQUIRE_TICKET_ENABLED`, **desactivado** por decisión del propietario, 2026-10-31).
  Activado, el gancho **rechaza** también el commit cuyo asunto y tráiler `Refs:` no citan ningún `FND-nnnn`. **Quedan exentos y no necesitan
  ticket:** los commits de fusión (`Merge ...` o con una fusión en curso), los de reversión (`Revert ...`), los de tipo `chore` (asunto
  `chore:` o `chore(ámbito):`) y cualquier commit en una rama `chore/`. Con el interruptor apagado solo se rechaza un token mal formado.
- **Detección de elusión** (`backlog_sync.py`). Cada commit posterior a `BACKLOG_HOOK_EPOCH` que cita un ticket se juzga por su tráiler:
  *comprobado* (el nonce está en `gate_check` y su árbol es el del commit), *pendiente* (`offline`, sin penalización) o **elusión**
  (`TRAILER_MISSING`, `UNKNOWN_NONCE`, `TREE_MISMATCH`: `--no-verify`, otro clon, un tráiler falsificado). Los commits de fusión están
  exentos. Una elusión nueva se registra en `backlog.hook_bypass` (violación `V-HOOK-BYPASS`, vista `v_violations_c2`) y levanta un
  **bloqueo** (`hold_event`, código `V-HOOK-BYPASS`) sobre el ticket citado, una sola vez por commit y ticket; en un ticket `CLOSED` se
  registra sin bloqueo (ya lo cubre `V-WORK-ON-CLOSED`). El bloqueo lo libera una persona (`sp_release_hold`).
- **Armado.** `BACKLOG_HOOK_EPOCH` (ISO con desfase, p. ej. `2026-11-02T09:00:00+01:00`) vacío = **no armado**: la sincronización solo informa
  de los tráilers que ve y no registra ni bloquea nada. Lo arma el propietario cuando el gancho está instalado y la fase `hook` aplicada;
  la historia anterior nunca se juzga. Un reordenamiento (`rebase`) que cambie el árbol de un commit lo hace parecer una elusión
  (`TREE_MISMATCH`): límite aceptado por la especificación; el propietario lo resuelve con la liberación del bloqueo.

### §4.6. La regla de colisión, la adjudicación y los modos (fase C, tramo 3, FND-0334)

DDL `db/pg_backlog/90_collision.sql`, aplicado por el propietario con `migrate_backlog_v2.py --phase collision` (necesita el tramo 2; la reversión conserva
`gate_state`, `gate_collision` y `gate_adjudication`, y los enlaces y bloqueos que el gancho ya creó). Especificación: `PROPUESTA_BACKLOG_V2.md` §6.4.2 a §6.4.5.

- **Apagado por defecto.** El techo es `BACKLOG_COLLISION_GATE_MODE` en `shared/config.py` (`OFF`, `AUDIT`, `BLOCK`). Con `OFF` el gancho ni siquiera pregunta a la base.
  El modo efectivo es el **menor** entre el techo y el último evento de `backlog.gate_state`; sin evento, el techo y el nivel `T0`.
- **La regla** (`fn_collision_pairs`). **T0:** el commit toca un fichero de código (no `.md` ni `.txt`) cuya ruta completa aparece en el texto o los logs de **otro** ticket
  `IN_PROGRESS`; los ficheros citados por 5 o más tickets abiertos se ignoran; se omiten las parejas con un enlace `CONFIRMED` y las ya adjudicadas. **T1:** T0 y al menos 2
  ficheros compartidos. La búsqueda ignora mayúsculas. «Coincidencia a nivel de función» no es un nivel.
- **Qué hace el gancho `commit-msg`** (paso 2 de §4.5, tras obtener el nonce para que la evidencia lo nombre): `sp_gate_collision` registra cada pareja nueva como un evento
  `OVERLAPS` `PROPOSED` con `origin = 'GATE'` (orden canónico: el id menor primero), apunta una fila en `gate_collision` y **avisa por stderr; nunca bloquea el commit**. Una
  pareja es *no decidida* mientras su último evento sea esa propuesta. En `BLOCK` levanta además un bloqueo (`V-COLLISION`) sobre el ticket que hace el commit, una sola vez;
  en `AUDIT` no hay bloqueo. Un fallo de la regla nunca cuesta el nonce.
- **Adjudicación** (`sp_adjudicate_overlap(a, b, decisión, absorbs, razón, actor)`). Solo la ejecuta el rol `backlog_adjudicator` (o un miembro): se comprueba `session_user`,
  no un parámetro, porque una rutina `SECURITY DEFINER` corre como su propietario. **El rol y su cadena de conexión los crea el propietario y viven fuera de `.env`**
  (`FONDOS_BACKLOG_PG_DSN_ADJUDICATOR`, que se teclea en su terminal); hasta entonces nadie adjudica, que es el estado seguro. El actor es una identidad `human:<login>`.
  Decisiones: `OVERLAPS` (enlace `CONFIRMED`, con `absorbs`), `RELATED` y `DEPENDS_ON` (se rechaza la propuesta y se confirma ese enlace), `NONE` (se rechaza) y `REVERT` (como
  `OVERLAPS`; la razón debe llevar el sha de 40 caracteres del revert). Cada decisión escribe un log en ambos tickets, queda en `gate_adjudication` y libera los bloqueos
  `V-COLLISION` del ticket que se queda sin parejas no decididas. Una pareja decidida no se vuelve a proponer. La herramienta es `scripts/gov/backlog/gate_adjudicate.py`
  (`--list`, `--queue-out` / `--apply-decisions` con un CSV, `--decide`; simulacro por defecto en el CSV).
- **Cola.** `v_gate_queue`: parejas no decididas con su edad; 48 h `[ATENCION]` y 96 h `[ALERTA]`. El pre-vuelo (`preflight_check.py`) imprime el `[ALERTA]` como **primera línea**
  y sale con código 2; nada se relaja porque la cola envejezca.
- **Modos** (`sp_set_collision_mode`, solo añade): una persona fija cualquier modo; **`BLOCK` solo tras 14 días de `AUDIT` y con una proporción de commits que introducen una
  pareja de 10 % o menos** (`fn_gate_share(3)`, medida en `gate_collision`), comprobado por la base; `system:calibrator` solo puede retirar la puerta (`OFF`) o apretar `T0` a
  `T1` en el modo vigente: nunca baja `BLOCK` a `AUDIT`, nunca afloja. Rehabilitar es un evento de una persona con razón. El propietario lo hace con
  `scripts/gov/backlog/gate_mode.py` (`--show` lee el reloj de la auditoría y lo que aún le falta a `BLOCK`; `--set MODO --reason ...` apunta el evento, con identidad `human:*`, el acceso
  solo del propietario y la confirmación escrita). Poner la puerta en marcha exige **las dos cosas**: subir el techo en `shared/config.py` (cambio revisado) y ese evento.
- **Qué acceso usa cada pieza** (fijado por `tests/test_backlog_gate_rbac.py`): los dos ganchos usan **solo** el acceso acotado `backlog_gate` (`FONDOS_BACKLOG_PG_DSN_GATE`, sin
  volver al general) y solo estas funciones del cliente: `gate_statuses`, `gate_forward`, `gate_check`, `gate_collision`, `collision_state(scoped=True)` y `gate_undecided(scoped=True)`;
  `gate_adjudicate.py` escribe solo con `backlog_adjudicator`; el calibrador (`system:calibrator`) y `gate_mode.py` escriben solo `sp_set_collision_mode`, el calibrador por el acceso
  compartido (no hay otro acotado) y siempre con una persona delante, `gate_mode.py` por el acceso solo del propietario; ninguno usa el de adjudicación.
- **`pre-push`** (`scripts/gov/backlog/pre_push_gate.py`, lo instala `commit-msg.sh`). En `BLOCK` se niega a publicar commits cuyos tickets tengan una pareja no decidida y escribe los
  shas y las parejas exactas; en `AUDIT` avisa; con la puerta apagada no hace nada. Se borra una rama sin problema. Base inaccesible o error del script: el push pasa con un
  aviso (la atestación del tramo 4 repite la comprobación).
- **Un fallo de un gancho nunca bloquea.** Los dos ganchos solo convierten en rechazo el estado de salida **3** del script; una caída (sintaxis, importación) deja pasar. Quien
  ya instaló el gancho debe **volver a ejecutar `bash scripts/gov/repo/hooks/commit-msg.sh`** para tener esta versión.
- **Decisiones de diseño que se apartan de la letra de la especificación**, todas hacia lo más seguro: el apretado `T0 → T1` y la retirada se apuntan como eventos de
  `gate_state` (no de `ops_event`, cuyo `ticket` es obligatorio); un ticket solo recibe el bloqueo en `BLOCK` (en `AUDIT` «no se bloquea nada»); una pareja ya adjudicada
  `NONE` no se vuelve a proponer.
- **Calibrador y retirada** (`scripts/gov/backlog/gate_calibrator.py`; simulacro por defecto, `--apply` pide la confirmación escrita; identidad del proceso `system:calibrator`). Solo
  **aprieta** y retira: (1) *apretado*: desde el día 10 de `AUDIT`, si la proporción de commits de los últimos 3 días que introdujeron una pareja nueva supera el 10 %, pasa
  `T0 → T1`, una sola vez; (2) *retirada*: las ventanas empiezan en el último evento de `gate_state` (inicio de la auditoría, un apretado, una rehabilitación) y necesitan 14
  días; un veredicto exige al menos **15 parejas adjudicadas y 10 OVERLAPS confirmados nuevos** (la ventana se alarga hasta 42 días; pasado eso informa «datos insuficientes» y
  **no retira nada**); con muestra, una *precisión* (parejas decididas `OVERLAPS`, `DEPENDS_ON` o `REVERT` sobre las adjudicadas) por debajo del 30 % o un *suelo de cobertura*
  por debajo del 5 % ponen la puerta en `OFF`, con los números como evidencia y un `[ALERTA]` en la primera línea; vale en `AUDIT` y en `BLOCK`. **Suelo de cobertura:** de los
  `OVERLAPS` que una persona confirma por otra vía (no por la propia puerta: sería circular), qué parte había propuesto ya la puerta. La retirada se evalúa antes que el apretado.
  Nunca baja `BLOCK` a `AUDIT` ni afloja un nivel; reactivar es un evento de una persona con razón. Sale con código 3 cuando decide una retirada.
- **Verificación de `REVERT` y línea del informe de ciclo.** `backlog_sync.py` comprueba cada pareja adjudicada `REVERT`: el sha de 40 caracteres de la razón debe estar en la historia
  inspeccionada y ser un revert (su asunto empieza por `Revert` o dice `This reverts commit`); si no, imprime una línea `[ATENCION] REVERT adjudication ... is not verified` (sin sha,
  sha ausente o que no es un revert). Solo informa: no registra ni bloquea nada. El informe de ciclo (`p1p2_cycle_report.py`) lleva la línea «Cola de colisiones», un punto de atención a
  las 48 h y un `[ALERTA]` como **primera línea** a las 96 h.
- **Pendiente del tramo 3:** conectar la tabla CSV de `backlog_links.py --apply-review` (hoy la herramienta propia `gate_adjudicate.py` lleva su CSV).

### §4.7. Atestación firmada, CI y protección de la rama (fase C, tramo 4, FND-0334)

DDL `db/pg_backlog/95_attest.sql`, aplicado por el propietario con `migrate_backlog_v2.py --phase attest` (necesita el tramo 2; la reversión conserva
`gate_protection_event`). Especificación: `PROPUESTA_BACKLOG_V2.md` §6.4.6 y §6.4.7. El flujo de publicación completo, de principio a fin:

**Backlog v3, W1 (decisión del propietario, 2026-10-31): la publicación es automática y la atestación es consultiva.** (a) Un push a una rama `feat/**`, `fix/**`, `chore/**` o `docs/**`
dispara `.github/workflows/auto-pr.yml`: abre el pull request contra `master` si no hay uno abierto y activa la fusión automática, de modo que GitHub fusiona cuando pasan las comprobaciones
obligatorias de la protección (que no cambia). El propietario conserva el veto: cierra el pull request o desactiva la fusión automática. Un pull request que modifica `.github/workflows/**`
no puede fusionarse con el `GITHUB_TOKEN` integrado: recibe la etiqueta `needs-owner` y **no** se activa la fusión automática. Las ramas `publish/**` no se tratan aquí. Ajustes únicos del
repositorio (acción O-V3-2, pasos en `ACTION_PLAN_BACKLOG_V3.md`): permitir que Actions cree pull requests, permitir la fusión automática y borrar las ramas fusionadas. (b) `backlog-gate` ejecuta `verify_attestation.py --advisory`:
una atestación ausente, un commit no cubierto, un hash de árbol distinto o una pareja sin decidir son **avisos** (`::warning::`), no fallos, y nadie firma en cada push; una firma que **no
verifica** sigue fallando. `backlog-gate` no es una comprobación obligatoria de `master` (`github_protect_master.py --with-backlog-gate` queda obsoleto). La garantía descansa en la detección
dentro de una sincronización y en la retención (*hold*) del ticket (`PROPUESTA` §10.1: «detectado y retenido», nunca «aplicado»). Las viñetas siguientes describen el mecanismo firmado, que
sigue disponible cuando el propietario lo ejecuta a mano (`--attest`).

- **Atestación** (`backlog_sync.py --attest --key <clave privada>`, la ejecuta el propietario al publicar). Escribe `backlog_gate/attestation.json` para los commits de
  `origin/master..HEAD` y lo firma con `ssh-keygen -Y sign -n backlog-gate` (`backlog_gate/attestation.json.sig`). Por cada commit que cita un ticket: sha, hash del árbol, nonce y las
  parejas de colisión de sus tickets, decididas o no. **Solo identificadores: ni títulos ni texto** (el remoto es GitHub). Solo lee la base de datos. **La clave privada nunca está en el
  repositorio ni en `.env`**: el script se niega si está dentro del árbol. El commit de la atestación (todos sus cambios bajo `backlog_gate/`) queda fuera del rango: se commitean los dos
  ficheros juntos y se publica.
- **CI** (`.github/workflows/backlog-gate.yml`, tarea `backlog-gate`, que es el contexto que debe exigir la rama). `scripts/gov/backlog/verify_attestation.py` falla si un commit del rango que
  cita un ticket falta en la atestación o su hash de árbol o su nonce difieren, si alguna pareja está sin decidir, o si la firma no verifica. **Verifica con el `allowed_signers` de la BASE del
  rango**, así un cambio no puede traer su propia clave. Mientras ese fichero no liste ninguna clave la puerta **no se aplica** y el trabajo pasa con un aviso `NOT ENFORCED` (nunca un verde
  silencioso). Límite declarado: la CI prueba que la clave del propietario firmó una declaración; no puede comprobar la base de datos.
- **Protección de la rama.** Una Action sobre un push no puede bloquearlo: solo bloquea si `master` está protegida y `backlog-gate` es una comprobación **obligatoria** (acción del
  propietario O-5; con ella se publica con una rama `publish/<fecha>`, se espera al verde y se avanza `master`). `backlog_sync.py` lo lee de la API de GitHub con un token de **solo lectura**
  de grano fino que se guarda **fuera del repositorio** (`BACKLOG_GATE_GITHUB_TOKEN`, que se teclea en su terminal, nunca en `.env`); el repositorio y la rama son
  `BACKLOG_GATE_GITHUB_REPO` y `BACKLOG_GATE_GITHUB_BRANCH`. Tres lecturas: `PROTECTED`; `UNPROTECTED` (`V-GATE-UNPROTECTED` y un `[ALERTA]`); `UNVERIFIED` (sin token, la API no responde,
  permiso insuficiente o una respuesta que no permite decidir: `V-GATE-UNVERIFIED`, de modo que un token ausente nunca pasa en silencio). La configuración local de git no ve la protección
  remota y no es una fuente. **El token es opcional mientras el repositorio sea público:** sin token se lee el objeto público de la rama
  (`GET /repos/{repo}/branches/{rama}`, que lista las comprobaciones obligatorias y su nivel de aplicación) y la respuesta es igual de concluyente; solo si tampoco se puede leer
  (sin red, o repositorio privado sin token) la lectura es `UNVERIFIED`. Con token se usa antes el punto de administración. Un nivel de aplicación `off` no cuenta como obligatoria. Con `--apply` la lectura se apunta en `gate_protection_event` (solo si cambia o tiene más de 24 h).
- **Eventos del propietario** (`scripts/gov/backlog/gate_protection.py`, con identidad `human:*` y el acceso solo del propietario): `--verified "razón"` (ha mirado él mismo los ajustes del
  repositorio) despeja `V-GATE-UNVERIFIED` durante **30 días**, pero nunca `V-GATE-UNPROTECTED`; `--emergency "razón"` registra un push de emergencia (`V-GATE-EMERGENCY`, que queda en el
  historial). Protocolo de emergencia (`PROPUESTA` §6.4.7): el propietario como administrador salta la regla, registra el evento el mismo día y **en 48 h** genera una clave nueva, commitea
  su parte pública en `.github/backlog_gate_allowed_signers`, firma una atestación de recuperación del rango y relanza la comprobación con `workflow_dispatch` (campo `base`). La pérdida o la
  rotación de la clave siguen el mismo camino.
- **Acciones del propietario, en orden:** (1) generar la clave (`ssh-keygen -t ed25519 -C backlog-gate-owner`, con frase de paso, fuera del repositorio); (2) commitear la línea pública
  `backlog-gate-owner namespaces="backlog-gate" ssh-ed25519 AAAA...` en `.github/backlog_gate_allowed_signers` con un cambio revisado (vale para el rango SIGUIENTE); (3) crear el token de
  solo lectura y exportarlo solo en su terminal; (4) tras el primer push con CI verde, añadir `backlog-gate` a las comprobaciones obligatorias de `master`
  (`scripts/gov/delivery/github_protect_master.py` describe y verifica el resto de la regla); (5) aplicar `--phase attest`.

### §4.8. Verificación de aceptación de la fase C (FND-0334)

`python scripts/mig/backlog/backlog_phase_c_acceptance.py --verify hook|collision|attest|all` comprueba, **solo con lectura**, que lo que el propietario aplicó es exactamente lo diseñado, y deja
la evidencia en `out/audit/fnd0334_acceptance_<fase>_<UTC>.txt` (sale con 0 si todo pasa, 1 si algo falla, 2 si no hay conexión). Úsese tras cada `--phase hook|collision|attest --apply`.
Para cada fase: existen las tablas, vistas y rutinas (las listas son las de `migrate_backlog_v2.py`: una sola fuente); cada tabla es de `backlog_owner` y lleva el disparador de solo-añadir
**habilitado** (uno deshabilitado es un fallo); cada rutina privilegiada es `SECURITY DEFINER`, de `backlog_owner`, con `search_path` fijo y no ejecutable por `PUBLIC`. Los accesos acotados
son acotados: `backlog_gate` puede entrar, no es superusuario, no crea roles ni bases, tiene su límite de conexiones y de tiempo, no pertenece a otro rol, **no tiene ningún privilegio sobre
ninguna tabla o vista de todo el esquema `backlog`** y ejecuta exactamente sus rutinas y ninguna de las privilegiadas; `backlog_adjudicator` (el rol lo crea el propietario, no esta
herramienta) no es superusuario, ejecuta solo la adjudicación y la lectura de las parejas sin decidir, y no escribe en ninguna tabla; el acceso compartido lee y no escribe directamente,
puede fijar un modo y **no** adjudicar. Una fase sin aplicar falla sus comprobaciones de existencia: nunca pasa en silencio. La contraseña de un rol no es legible sin ser superusuario: que
el propietario la fijó lo demuestra que `gate_mode.py` o `gate_adjudicate.py` se conecten.

### §4.9. Escritores automáticos: registro, simulacro que mide y prueba con datos reales (FND-0370; requisitos del propietario, 2026-11-03)

Un **escritor automático** es un proceso que escribe en el backlog con una identidad `system:<nombre>` (el autopiloto, la puerta del commit-msg, el vigilante de despliegue...). Dos requisitos, en palabras del propietario: (1) el simulacro de un escritor
**no puede limitarse a comprobar que el proceso termina**: debe revisar también las **duplicaciones**, el **volumen** de operaciones de escritura y la **concentración de cambios por ticket**; (2) **ningún escritor automático nuevo puede modificar el backlog hasta que se haya
demostrado, con pruebas reproducibles sobre datos reales, que funciona correctamente y que sus mecanismos de protección están operativos.**

- **El registro** (`shared/backlog_writers.py`, `REGISTRY`): cada escritor con su identidad, lo que escribe (`LOG`, `LINK`, `TRANSITION`, `FACT`, `MODULE`, `PROBE`, `GROUP`, `TICKET`), su **interruptor** en `shared/config.py`, sus **topes** (`Caps`: escrituras por ejecución, por ticket,
  cuota del ticket más cargado, duplicaciones = 0), los ficheros que forman su código y su módulo de entrada. Los escritores que ya estaban vivos el 2026-11-03 (autopiloto, puerta, sync, deploy, autodetect, calibrador, replay y los históricos backfill, migration, owner-waiver) están
  `GRANDFATHERED`: figuran, no se les pide prueba. **Todo lo demás es nuevo por construcción:** `tests/test_backlog_writers.py` recorre el código buscando cada literal `system:<nombre>` y falla si alguno no está registrado, de modo que un escritor no puede llegar sin entrada.
- **Un escritor nuevo nace `REGISTERED` y APAGADO** (su interruptor en `False` / `"OFF"`; la comprobación estática lo exige) y **no escribe nada** hasta tener una prueba `PASS` registrada para el **resumen actual** (sha-256) de sus ficheros: cualquier cambio de su código la invalida. La puerta es
  `backlog_writers.assert_may_write`, llamada por `backlog_client` antes de toda escritura contra una conexión real (`_session(write=True)` con la identidad que declara el proceso, `append_log` y `record_link_events` con la que reciben): un `system:*` no registrado o sin prueba vigente recibe
  `WriterRefused` sin haber escrito nada; una persona o un agente no se juzgan aquí; una conexión inyectada (las suites herméticas) tampoco. Es una guarda del proceso que llama al cliente, no una frontera de seguridad (el mismo límite que el vault).
- **El módulo de entrada** de un escritor ofrece `plan(bc, ahora)` (qué escribiría: solo lee), `apply(bc, plan, *, caps, enabled)` (escribe por el cliente y devuelve exactamente lo que escribió; con `enabled=False` no escribe; se detiene en los topes) y, opcionalmente, `protections(bc)` (comprobaciones de
  sus propias protecciones, por ejemplo «nunca pisa la decisión de una persona»). `bc` es el cliente atado a una conexión (`BoundClient`), así que la misma entrada corre contra el backlog vivo **solo en lectura** y contra una base desechable.
- **`python scripts/gov/backlog/writer_proof.py --writer NOMBRE`** hace la prueba entera. (a) **Simulacro con datos reales** (`--dry-run-only` lo deja ahí): el plan sobre el backlog vivo en una transacción de solo lectura, **medido**: duplicaciones, volumen y concentración por ticket frente a los topes; un
  incumplimiento falla. (b) **Prueba sobre una base desechable cargada desde una instantánea real** (de solo lectura; el mismo mecanismo que los escenarios de staging, FND-0351; `shared/backlog_scratch.py` rechaza cualquier destino vivo antes de nada): el escritor corre DE VERDAD allí y se comprueba que
  su **interruptor apagado no escribe nada**, que los **topes lo detienen**, que lo que declara haber hecho **es lo que la base contó**, que escribe **solo los tipos que declara**, que sus escrituras reales respetan los topes y **que una segunda ejecución no escribe nada** (idempotente); un plan con menos de dos
  escrituras no prueba nada y falla. El resultado (escritor, resumen del código, resumen de la instantánea, medidas, veredicto y motivos) se añade a `out/audit/writer_proofs.jsonl`; es reproducible con `--snapshot` y el mismo código. `--list` muestra el estado de cada escritor; `--verify NOMBRE`, si está PROBADO para el código actual.
- **El propio arnés está probado** (`tests/test_backlog_writer_proof_pg.py`, sobre un Postgres desechable con el DDL real): un escritor de muestra bueno pasa, y cada uno de siete malos (ignora el interruptor, ignora los topes, no es idempotente, escribe notas distintas en cada ejecución, concentra en un ticket, duplica,
  escribe un tipo no declarado) falla por la razón correcta.
- **Para añadir un escritor:** (1) darle entrada en el registro como `REGISTERED` con topes, interruptor apagado, ficheros y entrada; (2) escribir su `plan`/`apply`; (3) `writer_proof.py --writer NOMBRE` hasta `PASS`; (4) solo entonces encender su interruptor (un evento del propietario, `shared/config.py`). El primero que pasa por aquí es el del ciclo de vida de relaciones
  y grupos (FND-0381).
- **Valores por defecto de los interruptores de los escritores automáticos (FND-0370, punto d).** La tabla de abajo es la que lee `tests/test_backlog_switch_defaults.py`: cada interruptor de un escritor del registro, y los que gobiernan lo que el autopiloto escribe, figura con
  el valor que lleva en `shared/config.py`. Cambiar el valor en uno sin cambiarlo en el otro hace fallar la prueba; un escritor `REGISTERED` (nuevo) solo puede figurar apagado (`False` / `"OFF"`). Encender un interruptor es un evento del propietario y se registra aquí en el mismo commit.

  | Interruptor | Valor por defecto | Gobierna |
  |---|---|---|
  | `BACKLOG_AUTOPILOT_MODE` | `"ON"` | el autopiloto (techo; `--mode` solo puede bajarlo) |
  | `BACKLOG_AUTO_FORWARD_ENABLED` | `True` | la puerta commit-msg: OPEN/TODO -> IN_PROGRESS con `Refs:` |
  | `BACKLOG_AUTO_DEPLOY_MODE` | `"AUTO"` | el vigilante de despliegue del DDL pendiente |
  | `BACKLOG_INCIDENT_AUTO_APPEND_ENABLED` | `False` | `report_incident`: anexar a una incidencia existente |
  | `BACKLOG_IMPACT_NOTES_ENABLED` | `True` | las notas `[impact]` del autopiloto |
  | `BACKLOG_MODULE_CLUSTERS_MODE` | `"AUTO"` | los grupos `MOD.<ruta>` del autopiloto |
  | `BACKLOG_AUTO_REVOKE_ENABLED` | `True` | la revocación automática de una aceptación al cerrarse su causa |

## §5. Protocolo de absorción de alcance

Cuando un enlace `OVERLAPS` lleva nota `absorbs`, el ticket que absorbe **debe**:

1. copiar **literalmente** en su log de arranque los criterios de aceptación absorbidos del otro ticket;
2. citar el ticket absorbido en el plan indicando qué se cubre y qué no;
3. al cerrar, dejar en el log del absorbido qué quedó cubierto y qué queda pendiente.

Sin esto, un requisito se pierde en silencio cuando el ticket absorbido se cierra como cubierto.

## §6. Descubrimiento y revisión (`scripts/gov/backlog/backlog_links.py`)

**Señales** (una pareja puede llevar varias; ninguna decide sola): **S1** mención explícita de un `FND-nnnn` en título/descripción/
logs (+ pista de tipo por las palabras que la rodean; «split out to FND-x» invierte la dirección); **S2** huella de ficheros
(commits que nombran el ticket + rutas citadas, solape ponderado por IDF); **S3** vocabulario del repo (interruptores `*_ENABLED`,
tablas/columnas DDL, módulos y funciones; se reconstruye en cada ejecución — medido 1,8 s en total, sin caché); **S4** coseno
TF-IDF de título+descripción+logs (`shared/backlog_overlap.py`, solo stdlib: no se añaden dependencias al entorno `des`).

**Candidatas:** parejas con un extremo **pendiente** (dos cerrados no se revisan), sin enlace previo en ningún estado (un par
`REJECTED` no se repropone), con S1 o con señales corroboradas; las no explícitas se limitan a **5 por ticket pendiente**. Los
umbrales son constantes del código (`T_S2`, `T_S3`, `T_S4`…), calibradas con `--evaluate` sobre datos vivos; cambiarlas es una
revisión de código.

**`--evaluate`** informa: *recall* de cada señal S2–S4 sobre las parejas explícitas S1 (no es precisión: una mención no siempre es
dependencia) y *precisión* de las propuestas ya decididas (n/d hasta que se aplique una revisión). `--new` es solo ranking: sobre
36 tickets abiertos con vecino declarado el vecino cae en el top 3 en el 72 %, pero las puntuaciones de vecinos y no vecinos
se solapan, así que ningún umbral puede ser puerta.

**Revisión** (`--review-out` → `out/reports/backlog_links/review_<YYYYMMDD_HHMMSS>.{md,csv}`; nunca sobrescribe): se rellena la
columna `decision` con `confirm`, `reject` o `retype:<TIPO>` (vacío = omitir; `absorbs` y `note` opcionales). Se aplica con
`--apply-review FILE.csv` (simulacro) y `--confirm` (inserta eventos). Reglas:

- **S-1 caducidad:** el fichero guarda estado y `update_ts` de ambos tickets al generarse. Antes de insertar se consulta el
  backlog vivo: una fila cuyo ticket ya no existe o **cambió de estado** (p. ej. se cerró) se **omite** con aviso. Un ticket ya
  cerrado al generar sigue siendo válido (los destinos de `SPLIT_FROM`/`DUPLICATES` suelen estarlo).
- **D-2 higiene:** un fichero ya archivado se rechaza; tras aplicar con éxito se mueve a `archived/`.
- **D-3 forzado:** `--force-row FROM:TO:TIPO` (repetible) mantiene una fila marcada; queda en la evidencia del evento
  (`FORCED despite: …`) y exige **una línea con el motivo** en el log de backlog de la sesión (quién, fila, por qué no se
  regeneró). `--all` informa el % de decididos forzados para que el forzado sistemático sea visible.

`--mermaid [--with-candidates]` escribe `out/reports/backlog_links/<stamp>.md` (el informe de ciclo es texto plano, Mermaid no
se renderiza ahí).

## §7. Política de solapamiento de incidencias automáticas (`report_incident`)

Interruptor `BACKLOG_INCIDENT_AUTO_APPEND_ENABLED` (**False** por defecto; umbrales `BACKLOG_INCIDENT_HIGH_COSINE`,
`BACKLOG_INCIDENT_MEDIUM_COSINE` en `shared/config.py`). Con él activo, antes de abrir ticket se compara la incidencia con los
abiertos (`shared/backlog_overlap.classify_incident`):

- **HIGH** (salvaguarda S-2): mismo `object_name` **y** similitud ≥ `HIGH_COSINE` **y** mismos códigos de salida si ambos los
  declaran (`RC=2` ≠ `RC=101`: son defectos distintos aunque el texto casi coincida) → se **añade** al ticket con una nota que dice
  por qué.
- **MEDIUM:** se abre el ticket nuevo y su primer log solo **sugiere** el relacionado («Possibly related (NOT merged)»).
- **NONE:** comportamiento de siempre.

**Puerta de activación (D-1)** — `python scripts/gov/backlog/backlog_links_calibration.py --gate` debe dar **cero falsas fusiones** en
(a) la reproducción histórica (cada ticket tratado como incidencia nueva contra los abiertos en su `creation_ts`; positivos =
cerrados como `DUPLICATED` con destino citado + `DUPLICATES` confirmados) y (b) el fixture sintético
`tests/fixtures/backlog_incident_cases.json` (mismo módulo/otro defecto, mismo defecto/otra redacción, RC de lanzadores,
tracebacks truncados). El historial solo tiene 1 ticket `SYSTEM_AUTODETECT` y 0 reincidencias, por eso (a) sola no valida nada y
(b) es obligatorio. Adjuntar el informe al log del ticket que active el interruptor.

**Hallazgo de la calibración (2026-10-11):** la regla «el escenario nombra un ticket abierto → HIGH» hizo **53 falsas fusiones**
sobre los 218 tickets históricos (se citan tickets relacionados constantemente: una cita no es un duplicado). Ahora una mención es
solo **MEDIUM**. Con las reglas vigentes: 0 HIGH en el histórico y 9/9 casos del fixture correctos.

## §8. Lista de verificación antes de commit

Cambio en un componente que reporta incidencias (`report_incident(` / `capture_exceptions(` / `install_excepthook(`) o en su
formato de error/log:

- [ ] su `object_name` (o el prefijo constante del f-string) figura en `object_name_prefixes` del fixture y tiene al menos un caso
  duro; **lo hace cumplir** `tests/test_backlog_overlap.py::test_every_incident_reporter_has_a_fixture_case` (AST sobre
  `shared/`, `proyecto*/`, `scripts/`), no solo esta lista;
- [ ] `python scripts/gov/backlog/backlog_links_calibration.py --gate` en verde;
- [ ] si cambia `LINK_TYPES`/`LINK_STATUSES`: el `CHECK` de `20_links.sql` y `backlog_client` se mantienen iguales (lo verifica
  `tests/test_backlog_links_client.py`).

Cambio en `backlog_links.py`: tests puros (`tests/test_backlog_links_signals.py`) y `--evaluate` sobre datos vivos informado en el
log del ticket; el SQL de `gestion` vive **solo** en `shared/backlog_client.py` (el barrido EXPLAIN lo exime con motivo
`DESIGN`).

Al cerrar o actualizar un ticket (§4.1):

- [ ] la entrada que cumple su condición de cierre está escrita y lleva fecha y población;
- [ ] el estado refleja la realidad (nada `BLOCKED` tras la liberación que lo levantaba; los `RELEASE_WITH` cerrados juntos);
- [ ] las cifras citadas nombran su definición o su script, y excluyen `WRONG_DOC` salvo que el ticket trate de ellos;
- [ ] el id y los interruptores del ticket se han buscado en código y documentos, y lo encontrado está actualizado o listado.

## §9. Operación

| Qué | Comando |
|---|---|
| Aplicar el almacén (propietario) | `python scripts/mig/backlog/migrate_backlog_links.py` (simulacro) · `--apply` |
| Barrido general | `python scripts/gov/backlog/backlog_links.py --all` |
| Antes de abrir / al empezar | `--new "<texto>"` · `--for FND-nnnn` |
| Revisión | `--review-out` → rellenar CSV → `--apply-review F.csv` → `--confirm` |
| Gráfico | `--mermaid [--with-candidates]` |
| Higiene del registro (§4.1) | `python scripts/gov/backlog/backlog_hygiene.py --premise-sweep "<rev>^..<rev>"` · `--stale-status [--days N]` |
| Puerta de la política automática | `python scripts/gov/backlog/backlog_links_calibration.py --gate` |
| Verificar el estado y la puerta sin tocar el vivo (§9.1) | `python scripts/gov/backlog/backlog_staging.py` · `--scenario a2_revoke` · `--synthetic` |
| ¿El vivo tiene todo el DDL de master? (§9.1, solo lectura) | `python scripts/gov/backlog/backlog_drift.py` |

Salidas en `out/reports/backlog_links/` (ignorado por git). Tests: puros (`test_backlog_links_*.py`, `test_backlog_overlap.py`,
`test_backlog_links_calibration.py`) y herméticos PG (`python scripts/gov/delivery/run_pg_tests.py -- tests/test_backlog_links_ddl_pg.py
tests/test_backlog_links_client_pg.py tests/test_backlog_incident_overlap_pg.py`).

### §9.1. Regla de pruebas: nada sintético contra el backlog vivo (FND-0351)

**Regla (mandato del propietario, 2026-10-28):** está **prohibido** probar con datos sintéticos que consumen ids de producción (secuencias de tickets, logs y eventos). Toda verificación de la
máquina de estados o de la lógica de la puerta se hace en un **contenedor de preparación aislado** cargado con una instantánea del backlog, nunca en el vivo. Leer el vivo en solo lectura (una
exportación) sigue permitido. Esto incluye las transacciones con retroceso que consumieron `FND-0339` a `FND-0349` (ver abajo).

- **Un solo comando:** `python scripts/gov/backlog/backlog_staging.py` exporta una instantánea nueva (solo lectura), levanta el contenedor desechable de `run_pg_tests.py`, aplica el DDL real de las fases
  elegidas (`--phases`, por defecto `transitions,relations`), ejecuta los escenarios y lo destruye. **Demuestra** que no dejó rastro: lee los valores de las secuencias vivas antes y después y deben
  ser idénticos (`live sequences after the run: UNCHANGED`). `--synthetic` o `--snapshot FILE` no tocan el vivo en absoluto.
- **Escenarios** (`tests/test_backlog_staging_pg.py`): `gate_clean`, `gate_blocked`, `gate_forced` (el camino excepcional con motivo de 40+ caracteres, contado), `gate_audit_window` (en AUDIT no se
  rechaza nada y se registra lo que habría bloqueado), `a2_revoke` (el paso pendiente `--phase revoke` ensayado sobre la población real: cerrado con menos de 50 transiciones reales, abierto con 50,
  y tras la revocación el acceso compartido ya no actualiza las columnas gobernadas mientras las rutinas siguen funcionando) y `replay` (la historia real por la puerta real; requiere instantánea real).
- **Guarda programática** (`shared/backlog_scratch.py`, `assert_scratch(conn, who=...)`): todo guion que altere estado para simular carga o reproducir historia la llama **antes de su primera
  sentencia**. Se niega salvo que la conexión **no** sea un objetivo vivo del entorno (host, puerto y nombre de `FONDOS_BACKLOG_PG_DSN`, `..._HUMAN`, `FONDOS_PG_DSN` y el DSN del propietario, con los
  alias de localhost iguales), **no** esté en el mismo **servidor** (host y puerto) que un objetivo vivo, y su nombre esté en una lista exacta (`fondos_test`, `backlog_staging_*`). La identificación es
  positiva: el backlog vivo se llama `gestion`, así que «el nombre no es producción» no sirve. La idea de proteger por convención sobre los títulos de los tickets queda **rechazada**: una convención se
  olvida y un error tipográfico la salta.
- **Deriva entre master y el vivo (solo lectura):** `python scripts/gov/backlog/backlog_drift.py` aplica las fases de `migrate_backlog_v2.py` (en el orden en que las recibió el vivo; sin `iam` ni `revoke`) al contenedor
  desechable, toma una huella (md5 de cada rutina y vista, columnas de cada relación del esquema `backlog`) y la compara con el catálogo vivo, que solo lee. Por cada diferencia nombra la fase que define el
  objeto, es decir, el comando que el propietario debe ejecutar (primero en seco). Códigos: 0 sin deriva, 1 deriva, 2 no se pudo leer el vivo o construir master. Una fase fusionada y no aplicada (caso FND-0350)
  no la detecta nada más en el repositorio. Conviene ejecutarlo tras cada fusión que toque `db/pg_backlog/`.
- **Qué no sustituye:** un guion en preparación prueba la lógica; solo el uso vivo prueba la realidad operativa, por eso la aceptación de A-2 conserva su solape VIVO de tres operadores reales (FND-0354).

**Huecos en la numeración (2026-10-28):** los ids `FND-0339` a `FND-0349` los consumieron dos pruebas sintéticas de la compuerta ejecutadas dentro de transacciones revertidas; la secuencia `seq_backlog_fnd` no es transaccional, así que no existen tickets, logs ni eventos de esas pruebas: no es información perdida (detalle: `doc/especificacion/LIMITACIONES_CONOCIDAS_BACKLOG_V2.md`, L7). Desde esa fecha están prohibidas las pruebas sintéticas contra el backlog en vivo: se verifican en un contenedor de preparación con una copia de producción (FND-0351).

### §9.2. El vault del propietario: cadenas solo del propietario, sin escribirlas ni borrarlas (2026-11-01)

**Problema.** Las cadenas que dan DDL o escritura con el rol del propietario (`FONDOS_PG_DSN_OWNER`, `FONDOS_BACKLOG_PG_DSN_HUMAN`, `FONDOS_BACKLOG_PG_DSN_ADJUDICATOR`, `GITHUB_ADMIN_TOKEN`,
`BACKLOG_GATE_GITHUB_TOKEN`) no pueden estar en `.env`: lo carga cada sesión de agente (orden del propietario, 2026-10-29). Escribirlas y borrarlas en cada terminal es ineficiente (decisión del
propietario, 2026-11-01: «debe ser transparente y automático»).

**Solución.** `shared/owner_vault.py` y `scripts/gov/backlog/owner_vault.py`:
- **Alta, una sola vez por cadena:** `python scripts/gov/backlog/owner_vault.py set FONDOS_PG_DSN_OWNER` (entrada oculta, dos veces; exige una consola real). Se guarda cifrada con DPAPI de Windows para el usuario
  actual en `%LOCALAPPDATA%\fondos\owner_vault.json`, **fuera del repositorio**. `list` muestra solo nombres, `check` comprueba que cada valor se descifra, `remove` borra una.
- **Uso, sin ningún paso del operador:** una herramienta del propietario (la lista `OWNER_TOOLS`: las migraciones, `close_release.py`, `backlog_v3_bootstrap.py`, `gate_adjudicate.py`, `gate_mode.py`,
  `github_protect_master.py`, el estado de ciclo de los lanzadores...) recibe **solo sus variables**, en **su propio proceso**, cuando una persona la ejecuta en una **consola real** (la misma
  definición que la guarda de escritura en vivo). Al terminar el proceso desaparecen: no hay nada que borrar. Escribe en stderr los NOMBRES inyectados, nunca un valor.
- **Sin consola** (la herramienta de shell de un agente, un script, una tubería, una tarea programada) no se inyecta nada y la herramienta dice que la variable no está definida. Bajo pytest nunca.
- **Completitud:** `tests/test_owner_vault.py` falla si un script de `scripts/` lee una variable del vault y no figura en `OWNER_TOOLS`. Las cadenas `FONDOS_BACKLOG_PG_DSN_AGENT` y `_AUTOPILOT` son de
  alcance limitado, **sí** van en `.env` y no son del vault.
- **El preflight avisa** (`CAUTION`, solo los nombres) si el `.env` contiene alguna variable del vault: así se detecta una cadena que se ha colado en el fichero que cargan los agentes.

**Límite reconocido, dicho sin adornos.** Es una **guarda, no una frontera de seguridad**: las sesiones de agente corren con el mismo usuario de Windows y DPAPI descifra para ese usuario, de modo que un
código escrito a propósito para leer el fichero y llamar a `CryptUnprotectData` lo conseguiría. Lo que impide es el uso accidental o automático (el comando normal de un agente ya no alcanza una cadena
del propietario) y saca todos los secretos de los ficheros y entornos que cargan las sesiones. La frontera real sería una cuenta de Windows aparte (descartada el 2026-10-30 por desproporcionada). Una
herramienta del propietario que llame a una función de escritura sigue pasando además por la guarda de escritura en vivo (§2).

### §9.3. Despliegue del DDL pendiente sin consola: con un clic (`ASK`) o solo (`AUTO`) (2026-11-01)

**Objetivo (propietario, 2026-11-01):** reducir las tareas administrativas y evitar la consola. El vault (§9.2) quitó teclear la cadena; esto quita ejecutar la migración.

**`scripts/gov/backlog/owner_deploy.py`.** Un vigilante local, en la sesión de Windows del propietario (`install-startup` deja un lanzador en su carpeta Inicio, sin permisos de administrador; `remove-startup` lo
quita): cada 10 minutos hace `git fetch` y compara `origin/master` con el último commit desplegado (`init` lo fija una vez, tras comprobar con la herramienta de deriva que el vivo coincide con master). Si
cambió el DDL de `db/pg_backlog`, calcula **qué fases** están pendientes (cada fase se corresponde con sus ficheros de DDL, en el orden de aplicación; un cambio solo de la herramienta, de la documentación o de
un script de reversión no es DDL que aplicar) y **abre una ventana** con los commits, las fases y **el diff del DDL**: lo que se aprueba se ejecuta con el rol del propietario y llegó por una fusión
automática, así que un clic sobre una pregunta sin contenido sería un sello de goma.
- **Aplicar ahora:** exporta `origin/master` a una carpeta temporal (nunca el árbol de trabajo), ejecuta cada fase con `migrate_backlog_v2.py --phase X --apply` **en orden** tomando la cadena del
  propietario del vault y poniéndola **solo en el entorno de ese proceso hijo** (nunca en el vigilante ni en el hijo de la verificación), y al final ejecuta la herramienta de deriva: **solo `no drift`
  cuenta como éxito** y solo entonces se recuerda el commit. Cada fase es una transacción: un fallo no deja nada a medias y no se intenta la siguiente. Se guarda un recibo sin secretos en
  `%LOCALAPPDATA%\fondos\deploy_receipts`. **Recordármelo en 4 h** y **Ignorar esta versión** hacen lo que dicen (una versión posterior vuelve a preguntar).
- **No se ofrece** `revoke` (A-2) ni `iam`: requieren decisión del propietario.
- **La ventana es el modo `ASK` y el respaldo.** La línea de órdenes no tiene ningún conmutador de aprobación automática (lo comprueba un test): lo único que evita la ventana es el modo `AUTO` de
  `shared/config.py` (abajo). Sin la cadena en el vault no se ejecuta nada y el mensaje dice cómo guardarla.

**Modo `AUTO` (Backlog v3.1, decisión del propietario del 2026-11-01: «sin consola, sin clic»; `BACKLOG_AUTO_DEPLOY_MODE` = `AUTO` | `ASK`, por defecto `AUTO`, un valor desconocido se lee como `ASK`).** Una versión
pendiente se aplica **sin ventana**, detrás de puertas automáticas, todas ya existentes o verificables:
1. **Puerta local de DDL (FND-0377; sustituye a la CI de GitHub, fuera del ciclo desde el 2026-11-02, decisión G8 del propietario: «lo automático es el imperativo, con los controles implementados»).** Antes de tocar el backlog vivo, y antes del punto de restauración, el vigilante ejecuta las pruebas
   herméticas del backlog (`tests/test_backlog_*_pg.py` y `tests/test_owner_deploy_pg.py`: migración, reversión y aceptación) sobre un **clon limpio del commit** que va a aplicar, en un contenedor Postgres desechable, sin ninguna cadena de conexión (`scripts/gov/delivery/run_pg_tests.py`), y las juzga con la
   misma regla que los recibos locales (`shared/delivery_receipt.py`: tienen que haberse ejecutado de verdad y haber pasado). Si **fallan**, no se aplica nada, se abre una incidencia y la versión se ofrece en la ventana; si la puerta **no puede ejecutarse** (contenedor caído, WSL parado, intérprete que no arranca) no se aplica nada
   y se abre la ventana, que dice por qué, como con un punto de restauración que no se puede crear. Se comprueba **después** de la cadena del vault (no gasta una ejecución de pruebas si falta). El mismo control protege el `revoke`. El recibo JSON de cada despliegue guarda el veredicto de la puerta y **el diff del DDL
   aplicado** («presentar el cambio»), y el aviso final muestra el veredicto. `ASK` sigue siendo el respaldo y el modo de la ventana (nunca pasa por la puerta: la decisión es de una persona sobre un diff visible).
2. **Punto de restauración** (`pg_create_restore_point('backlog_deploy_<sha>_<hora>')`, en un proceso hijo con la cadena del propietario). Si no se puede crear **no se aplica nada** y se abre la ventana, que dice por qué.
3. **Una transacción por fase**, en orden, y la herramienta de deriva debe decir `no drift`.
4. **Reversión automática.** Si una fase falla, o la deriva sigue ahí tras aplicar, se deshacen las fases aplicadas en esa ejecución (`--down --apply`, la más reciente primero; se detiene en la primera reversión
   que falla y el resultado dice lo que se deshizo). Si la herramienta de deriva **no pudo leer** el vivo, no se revierte (no se puede juzgar mal aplicado): queda como «sin verificar» y la versión no se recuerda.
5. **Incidente.** Un fallo abre (o amplía) un ticket de incidente con `report_incident` y la versión se ofrece en la ventana a partir de entonces (`auto_failed` en el estado): no se reintenta sola.
Un éxito es un aviso que se cierra solo (20 s) y un recibo; no hay nada que pulsar. **Hechos `DEPLOY`:** tras un éxito verificado se registran, para cada ticket citado por los commits que tocaron el DDL desde el último
despliegue, con el login acotado `backlog_facts` (`FONDOS_BACKLOG_PG_DSN_FACTS`, en el vault; el vigilante la lee con `vault.get` y la pone en su entorno solo durante esas llamadas): `sp_record_fact` solo
admite `DEPLOY` y un disparador de `ops_event` rechaza cualquier otro login. Con ellos el autopiloto cierra por sí solo los tickets cuyo merge toca `db/`; sin la cadena en el vault esos tickets esperan, y el
resultado lo dice. **Riesgo aceptado:** un DDL válido pero equivocado que las pruebas no detectan (no hay ensayo sobre una copia de producción) llega al vivo; el respaldo es el punto de restauración y `ASK` es el
interruptor para volver atrás. `iam` sigue fuera de esta vía.
**El vigilante no se queda ciego ante una fase nueva.** Qué fases están pendientes lo decide con las listas `PHASES` y `PHASES_IN_ORDER` **tal como las escribe `master`** (se leen del texto fuente con `git show` y el árbol sintáctico: no se importa ni ejecuta nada de `master`), no con las que importó al arrancar:
el primer despliegue de `modules` (2026-11-01) no se veía porque el vigilante, arrancado antes, tenía en memoria la lista antigua. Además **se relanza solo** cuando cambia en disco cualquiera de los ficheros que ejecuta (`WATCH_CODE`: él mismo, las
herramientas de migración y deriva, `shared/config.py`, el vault, el cliente), de modo que un cambio de interruptor o de regla tampoco espera a que alguien lo reinicie; un `--once` nunca se relanza.
**`revoke` (A-2) por el vigilante, activado por decisión del propietario del 2026-11-01** (`BACKLOG_AUTO_REVOKE_ENABLED`, FND-0363; poner `False` lo desactiva): cambia la postura de seguridad del backlog. Con el interruptor en `True`, el vigilante en `AUTO`
aplica `revoke` **solo** (con las mismas puertas: punto de restauración, deriva, reversión automática, incidente) cuando se cumplen a la vez: la etapa en sombra muestra 50 transiciones de no sistema desde la última escritura directa (la
herramienta de migración lo rechaza antes de eso), el resto del DDL de `master` ya está desplegado (para que la comprobación de deriva juzgue solo a `revoke`) y el privilegio de escritura directa sigue vivo. Un intento fallido se registra
(`revoke_failed`) y no se repite solo. **Resumen semanal de solo lectura** (`scripts/gov/backlog/backlog_digest.py`, lo escribe el autopiloto una vez por semana ISO en `out/backlog_digest/`): cuántas transiciones hizo una persona de las de la semana
(la medida de la carga administrativa), reaperturas por causa, el registro del autopiloto y lo que merece una mirada; no pide nada.

**Límite reconocido:** igual que §9.2, es una guarda y no una frontera: código ejecutado con el mismo usuario de Windows podría leer el vault y lanzar la migración sin pasar por la ventana. Lo que garantiza
es que ningún flujo normal (un agente, una tubería, una fusión automática) aplica DDL sin que una persona lo haya visto y aprobado.
