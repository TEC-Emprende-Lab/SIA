# Retirada selectiva de fixtures SIA — Prototipado

SIA permite retirar el acceso de Gestor y Emprendedor revocando las asignaciones
por UUID. La revocación conserva cada asignación, su auditoría y todo el
expediente. La exclusión por UUID está activa en ambos ambientes: un caso en
staging y los tres casos inventariados en producción. Ver [publicación y rollback](../deploy/coolify/release-filtro-fixtures-sia.md).

## Excluir de las vistas operativas

`SIA_EXCLUDED_FIXTURE_PROJECT_IDS` es un arreglo JSON de UUID de proyectos
verificados. Usar solo los `project_ids` de un plan aprobado para el mismo
ambiente. Si falta la variable o se configura `[]`, se conserva el listado.

La API filtra esos expedientes antes de paginar y antes de componer la cartera
y el PDF general de Finanzas. El expediente e informes conservan los controles
de autorización al abrirlos por UUID. Las alertas históricas, documentos,
informes y asignaciones no se editan. La revocación y este filtro no equivalen
a una purga. Probar primero con los UUID de staging.

## Generar el plan

Con Docker local, la imagen `postgres:16-alpine` ya disponible y el llavero
desbloqueado (`service=postgres-backup`), ejecutar:

```sh
scripts/sia-plan-fixture-retirement \
  "$HOME/.config/sia/fixtures-prototipado-2026-12-09.jsonl" \
  sia-staging-AAAAMMDDThhmmssZ.pgdump.gpg
```

Sustituir el nombre por el de una **copia cifrada existente de staging** en
`${XDG_DATA_HOME:-$HOME/.local/share}/sia/backups/postgresql`. Debe contener todos
los registros del manifiesto en el estado que declara; una copia anterior al alta
de un expediente o a la aprobación de un informe se rechaza.

Para planificar con una copia local de **producción**, indicarlo expresamente:

```sh
scripts/sia-plan-fixture-retirement --environment production \
  "$HOME/.config/sia/fixtures-production-prototipado-2026-12-09.jsonl" \
  sia-production-AAAAMMDDThhmmssZ.pgdump.gpg
```

Todas las filas del manifiesto y el nombre de la copia deben corresponder al
mismo ambiente seleccionado. El comando restaura únicamente copias locales y
genera el mismo plan de solo lectura en los dos ambientes.

Atajo con el inventario local por ambiente:
`scripts/sia-ops retirement-plan production sia-production-AAAAMMDDThhmmssZ.pgdump.gpg`.

El modo predeterminado devuelve solo totales. Para guardar el detalle, añadir
`--output "$HOME/.config/sia/plan-retirada-2026-12-09.jsonl"`. El directorio
debe ser privado (`0700`) y estar fuera del repositorio, y el manifiesto tener
modo `0600`. La salida se crea con modo `0600`, junto al manifiesto y sin
sobrescribir archivos. Un fallo no genera un plan parcial.

El comando restaura en un PostgreSQL 16 descartable, con datos en `tmpfs`,
sin red ni puertos y sin descargar imágenes. El modo predeterminado solo
consulta la restauración. Al cerrar elimina el contenedor que creó. No necesita
credenciales de API, Clerk, Garage ni acceso a los servidores de SIA.

## Formato y controles de alcance

- Un objeto JSON por línea con `environment: "staging"` o `"production"`, `synthetic: true`,
  `type` e `id` (UUID canónico). Los tipos admitidos son `project`, `cycle`,
  `report-draft`, `report-approved`, `document` e `identity`. `name` es informativo; el selector es
  siempre el UUID. Es responsabilidad de quien cargó los datos inventariar solo
  fixtures propios: PostgreSQL no tiene una marca de procedencia sintética.
- Deben constar explícitamente todos los ciclos de cada proyecto y cada
  inscripción debe quedar cubierta por al menos un ciclo de Prototipado. Si
  figuran `projectId` y `enrollmentId` en un ciclo o `cycleId` en un informe, deben
  coincidir con la base. `report-approved` puede suceder a `report-draft` del
  mismo informe en el manifiesto; se comprueba el último estado declarado.
- `document` comprueba que el UUID pertenezca a una raíz declarada y que
  `projectId` coincida si está presente. `identity` usa el UUID interno de
  `users`, admite `role` como comprobación adicional y bloquea si tiene
  relaciones por FK con expedientes fuera del alcance.
- Se verifica Alembic `013` y la huella del catálogo de tablas, columnas,
  restricciones, índices, funciones, reglas y disparadores. Un cambio exige
  revisar las rutas de pertenencia antes de admitirlo. Se bloquean
  las FK que cruzan emprendimientos en ambos sentidos, incluso entre dos
  fixtures del mismo manifiesto, así como referencias de chat fuera de su ciclo
  o claves Garage compartidas con otro emprendimiento. El catálogo de canvas
  es compartido y queda fuera del plan.

## Interpretar la salida

- `retirement-plan` fija la copia y el alcance. `assignment-revocation` identifica
  las asignaciones aún vigentes con su ruta de revocación nativa. Esta operación,
  pese a usar HTTP `DELETE`, marca `revoked_at` y registra actor, fecha y valores
  antes/después; no borra la fila. El plan incluye concesiones al emprendimiento
  y al ciclo porque cualquiera puede otorgar acceso. Para una retirada futura
  autorizada, Coordinadora debe cotejar cada UUID con las asignaciones vigentes
  en **Equipo** antes de revocarlo; una copia solo acredita el estado en su
  fecha de captura. No se proponen bajas de usuarios ni de invitaciones.
- `identity-retained` registra el UUID interno y el rol de una identidad
  declarada y validada; la cuenta, sus invitaciones y su historial se conservan.
- `garage-key` guarda las claves originales exactas que la base referencia en
  `documents.storage_key` y `technical_reports.pdf_storage_key`, junto con sus
  UUID de origen. No enumera el bucket, no prueba existencia física ni descubre
  objetos huérfanos. Las claves solo aparecen en el JSONL privado y no se usan
  para borrar objetos.

## Ensayar la eliminación sobre una restauración aislada

Usar las copias cifradas recientes de PostgreSQL y Garage del mismo ambiente,
tomadas después de las últimas escrituras de los fixtures y de generarse los
PDF. Conservar las copias originales. Para producción se usa el inventario y los
nombres de ese ambiente, con `--environment production`.

```sh
scripts/sia-plan-fixture-retirement --rehearse \
  "$HOME/.config/sia/fixtures-prototipado-2026-12-09.jsonl" \
  sia-staging-AAAAMMDDThhmmssZ.pgdump.gpg \
  --garage-backup sia-staging-AAAAMMDDThhmmssffffffZ.jsonl.gpg \
  --archive "$HOME/.config/sia/preservacion-staging.jsonl.gpg"
```

El ensayo exige el respaldo de Garage de
`${XDG_DATA_HOME:-$HOME/.local/share}/sia/backups/garage/AMBIENTE` y su secreto
local `garage-backup-AMBIENTE`. Comprueba la integridad de todo ese respaldo y
que cada clave del expediente se pueda recuperar; valida tamaño de documentos y
cabecera de PDF. Rechaza informes aprobados sin PDF, referencias UUID cruzadas
en datos o instantáneas del expediente y trabajos vinculados pendientes o
reclamados. También rechaza coincidencias con ejecución financiera, registro
FUNDATEC o conciliación. Esa comprobación no acredita por sí sola que una compra
es sintética: antes de declarar una raíz en el manifiesto se debe comprobar su
procedencia y que no contenga contabilidad real.

Antes del `DELETE`, genera y recupera un paquete privado cifrado con AES256. El
JSONL `sia-fixture-retirement/1` contiene los hashes de ambas copias, manifiesto
por UUID, huella de esquema, filas completas por tabla/UUID/raíz, filas de
`audit_logs` y `job_queue` vinculadas por UUID, y los bytes y metadatos de los
objetos con su SHA-256. Conserva los eventos financieros sintéticos, decisiones de
validación, versiones aprobadas con sus fuentes y evidencias en el paquete.
El objeto en Garage nunca se escribe ni se elimina. El paquete solo se publica
tras verificar el ensayo y su `ROLLBACK`. Se puede abrir localmente con GPG
usando el secreto `garage-backup-AMBIENTE`, sin escribir texto plano al disco.
Cada campo `row` guarda el JSON original como texto; consultar el paquete por
`tbl`, `id` o `root` y decodificar `row` para leer la fila. Para resolver actores,
catálogos compartidos o referencias ajenas al archivo selectivo se necesita
restaurar la copia completa de PostgreSQL. Custodiar el paquete y ambas copias
con el mismo acceso restringido que el expediente; no enviar datos al chat o a
Git. Las copias de PostgreSQL y Garage se toman por separado: cotejar las claves
y sus bytes no garantiza una instantánea atómica de ambos servicios.

PostgreSQL `013` impide borrar historial de seguimiento, comunicación y
Finanzas; por ejemplo, `finance_history_guard()` rechaza el `DELETE` de
`finance_events`. El ensayo verifica ese rechazo y, solo en la restauración,
suspende por nombre los disparadores históricos revisados de las tablas
afectadas. Las 85 FK siguen aplicándose, incluidas las compuestas y las que
cruzan rutas de pertenencia. Se borra de hijos a padres por las claves exactas
del paquete; se reactivan los disparadores y se comparan las filas completas
esperadas y observadas de las 39 tablas en ambos sentidos. `audit_logs`, la
cola, las identidades, los catálogos y los demás expedientes deben quedar
idénticos. Cualquier diferencia o error aborta. La transacción siempre se
revierte y el comando vuelve a comprobar catálogo e historial del alcance.
Docker debe confirmar que el contenedor es el recién creado, sin red, puertos
ni montajes persistentes. PostgreSQL debe confirmar que está en `sia_restore`
por socket y sin TCP. El comando no admite DSN, SQL externo ni `COMMIT`.

**Límite operativo:** el paquete y el ensayo demuestran la separación por UUID
en las copias verificadas. En SIA el historial todavía se consulta mediante las
filas originales y sus relaciones; la aplicación no lee el paquete. Tampoco se
inventarían objetos huérfanos, enlaces externos ni referencias sin UUID
reconocible. Sigue `TBD` la consulta institucional del archivo tras una
retirada física y quién custodiaría sus copias y claves. El procedimiento no
habilita la purga de bases o buckets activos.

Relación con [US-PRO-001 a US-PRO-004](02-prototipado/historias-de-usuario.md):
se mantiene el aislamiento por expediente y se conservan evidencias, decisiones
auditadas, ejecución presupuestaria y fuentes de informes.

## Verificación del 2026-12-09

Se restauraron las copias locales más recientes y se ensayó el `DELETE` de
tres proyectos y tres ciclos por ambiente, siempre con `ROLLBACK`:

- **Staging:** PostgreSQL `20:47:17 UTC`, Garage `20:47:22 UTC`. Se preservaron
  72 filas de 18 tablas, 92 filas históricas vinculadas y cuatro objetos.
- **Producción:** PostgreSQL `20:50:40 UTC`, Garage `20:53:09 UTC`. Se preservaron
  64 filas de 18 tablas, 90 filas históricas vinculadas y cuatro objetos.

También se ensayó un solo expediente por ambiente y se verificó que todos los
demás registros siguieran idénticos. Los paquetes cifrados quedaron junto a los
inventarios, con modo `0600`. Se comprobó la recuperación de sus hashes y los
SHA-256 de los objetos. Se rechazó la copia Garage antigua de producción, que
carecía de las cuatro claves, y la mezcla de ambientes. Mediante cambios de
prueba hechos solo en una copia aislada se comprobó el bloqueo con un esquema
distinto, una referencia UUID cruzada en la composición de un informe, un PDF
ausente, una tarea pendiente, una compra ejecutada y una fila del paquete que no
coincidía con la copia. Salud y rol Coordinadora se verificaron en los dos
ambientes; ningún expediente, objeto, acceso ni registro se modificó allí.

### Comprobaciones anteriores del plan y la revocación

Con copias posteriores a la carga, el plan validó los tres expedientes y tres
ciclos en cada ambiente. Inventarió cuatro referencias de Garage en cada
ambiente y seis asignaciones de staging. En producción esa primera copia
todavía no contenía asignaciones de Gestor o Emprendedor. No se ejecutaron
borrados ni revocaciones en esas bases activas.

La copia de PostgreSQL de staging de las 20:29 UTC permitió validar el
manifiesto completo: Bruma, ReVeta y Nácar; tres ciclos, seis asignaciones
vigentes, dos documentos y dos informes aprobados con claves de PDF. Se
comprobó el modo `0600` del archivo de salida. Se cotejaron las claves de ambos
PDF con el respaldo cifrado de Garage de las 20:33 UTC y se verificaron sus
cabeceras PDF y su integridad SHA-256.

En la restauración aislada se comprobó la selección de un solo proyecto, el
rechazo de ciclos omitidos o de un proyecto declarado incorrectamente, y el
bloqueo ante un informe enlazado a un ciclo de otro expediente en ambos sentidos
y ante una FK desconocida. Se verificaron `document` e `identity`, incluido el
rechazo de sus vínculos fuera de alcance. La ruta de planificación de
producción aceptó una copia local del ambiente, bloqueó las raíces ausentes y
rechazó la mezcla de ambientes. El manifiesto de producción se validó
posteriormente con las copias de las 20:50:40 y 20:53:09 UTC.

Se ejecutaron los manejadores nativos de revocación solo contra la restauración
aislada, por socket Unix. Se revocaron las seis asignaciones, se comprobaron
`403` para los participantes y `409` al repetir una revocación, y se conservó la
visibilidad de Coordinadora. La auditoría anterior quedó intacta, se añadieron
seis eventos y se conservaron ambos informes aprobados. No se ejecutaron
revocaciones ni borrados en ambientes activos.
