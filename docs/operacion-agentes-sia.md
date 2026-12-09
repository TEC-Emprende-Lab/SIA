# Operación de SIA para agentes autorizados

## Inicio de sesión de trabajo

1. Ejecutar `git status -sb` y `git ls-remote --heads origin main develop`. GitHub es `TEC-Emprende-Lab/SIA`; `gh api repos/TEC-Emprende-Lab/SIA` verifica la identidad. El checkout local de `develop` se adelantó sin reescribir historial a `aaa56de`. Para cambios de aplicación trabajar en una rama basada en `origin/develop`, preservando los cambios locales.
2. En este repo, `opencode mcp list` muestra `playwright`; `opencode.json` reemplaza solo ese servidor dentro de SIA. El lanzador `scripts/sia-playwright-mcp.py` inicia Playwright MCP `0.0.86` con Chrome **TEC Emprende Lab (`Profile 8`)**. El token rotado reside en Secret Service (`app.neuroboard.sia`, atributo `service=playwright-profile-8`). Chrome debe estar abierto con la extensión instalada y el llavero desbloqueado. Comprobar el rol con la respuesta de `/api/sia/me`, sin capturar cookies ni tokens. No elegir `Default`.
3. Ejecutar `scripts/sia-ops smoke` para alcance público y GitHub; `scripts/sia-ops status staging` y `scripts/sia-ops status production` para servicios internos. `status` usa una llave SSH local restringida: solo admite las dos consultas fijas, sin shell, forwarding ni acceso Docker directo. Comprueba salud, consultas de Equipo, revisión de esquema, Redis, Garage y una muestra agregada de logs. `scripts/sia-ops verify <ambiente>` añade el acceso institucional como Coordinadora.
4. `scripts/sia-ops tunnel` reutiliza o abre `http://localhost:18000` para Coolify. La sesión de Chrome institucional accede a Proyectos, Gmail y el panel de Clerk de Production. Las sesiones web siguen sus propias caducidades y MFA; no se copian a otros perfiles ni se exportan.

## Otros clientes y estaciones

- **Codex local:** desde la raíz de este proyecto de confianza, `codex mcp get sia_playwright` comprueba que leyó `.codex/config.toml`. En un hilo efímero de `codex app-server`, `browser_navigate` y `browser_evaluate` confirmaron `HTTP 200`, rol Coordinadora en staging. El servidor stdio carga el mismo llavero y el mismo Chrome que OpenCode. La disponibilidad del modelo de Codex es independiente de la conexión MCP.
- **Otros clientes MCP:** agregar un servidor stdio con comando `<raíz-del-repo>/scripts/sia-ops` y argumento `browser-mcp`. No pasar la credencial en argumentos, variables de configuración del cliente ni en el chat. Un agente con terminal también puede ejecutar todos los comandos siguientes sin instalar un cliente MCP.
- **Estación nueva:** requiere autorización de GitHub, claves SSH de los alcances necesarios y huellas del host verificadas, sesión del perfil institucional, entrada de Secret Service para la extensión y acceso a las identidades aprobadas. En Linux se necesitan Node/pnpm, Chrome, `/usr/bin/python3` con GI/Secret y Playwright de Python para producción; los respaldos locales requieren además Docker, GnuPG y utilidades de PostgreSQL. Una sesión local nueva reutiliza los accesos instalados; otro usuario o servidor debe recibir su propio acceso revocable.
- **Runner:** si ya está instalado en la raíz, `sia-ops` lo usa. En esta estación también reconoce el checkout anterior `~/.local/share/sia-qa`; `SIA_QA_DIR` permite señalar otra copia autorizada del mismo runner. Instalar sus dependencias con `pnpm install --frozen-lockfile` y `pnpm exec playwright install chromium` si la estación aún no las tiene.

## Comandos

- `scripts/sia-ops smoke`: salud pública de ambos dominios y lectura de GitHub.
- `scripts/sia-ops status AMBIENTE`: servicios internos, Equipo, Alembic, Redis, Garage y resumen de logs, por SSH restringido.
- `scripts/sia-ops session AMBIENTE` / `verify AMBIENTE`: sesión de Coordinadora en `Profile 8`; `verify` incluye diagnóstico SSH.
- `scripts/sia-ops role AMBIENTE ROL [--open]`: verificá una cuenta o abrí una ventana independiente del rol.
- `scripts/sia-ops roles AMBIENTE`: comprobá tres roles con sus expedientes inventariados, sin recargar datos.
- `scripts/sia-ops tunnel`: acceso local a la interfaz de Coolify; `admin` es la consola privilegiada.
- `scripts/sia-ops backup AMBIENTE` / `retirement-plan AMBIENTE COPIA`: copia cifrada o simulación de retirada por UUID, respectivamente.
- `scripts/sia-ops retirement-plan AMBIENTE COPIA --rehearse --garage-backup ARCHIVO --archive ARCHIVO`: ensayo de eliminación y preservación en restauración sin red; la transacción siempre se revierte. Ver las rutas y límites en [Retirada selectiva](limpieza-fixtures-sia.md).
- `scripts/sia-ops browser-mcp`: servidor stdio para el navegador institucional.

## Identidades por ambiente

- **Staging:** Coordinadora, Gestor y Emprendedor sintéticos de Clerk Development. Los identificadores exactos se leen del archivo privado indicado abajo. Para administración del entorno y emisión de invitaciones, la Coordinadora institucional entra por `Profile 8`.
- **Producción:** Coordinadora institucional por Google y `Profile 8`; Gestor y Emprendedor sintéticos, cada uno con su alias, contraseña y estado de navegador en su propia entrada de Secret Service. El OTP, cuando se requiere, se recoge solo del correo dirigido al alias correspondiente. No se comparten los datos de autenticación ni se confunden estas cuentas con usuarios institucionales de operación.

## Servicios y acceso

- **Web:** `https://sia.dev.neuroboard.app` y `https://sia.neuroboard.app`. `/api/health` es público; `/api/sia/me` informa la identidad y el rol.
- **Servidor:** `vmi3680276`. Usar el observador para diagnóstico habitual en ambos ambientes. `scripts/sia-ops admin` abre la consola de administración existente con la llave local de Contabo; es acceso privilegiado, no se concede a todos los agentes.
- **Coolify:** ubicar los recursos en los entornos `staging` y `production` de SIA. Historial y logs de despliegue desde el panel; logs de ejecución mediante `docker logs --since 10m --tail 100 <contenedor>` con acceso administrativo. Empezar por el recurso, ambiente y ventana correctos. No copiar logs completos ni URLs firmadas a tickets o al chat.
- **Datos:** cada API usa su PostgreSQL, Redis y bucket Garage propios. Consultas operativas: usar una conexión a la base efectiva de la API con `default_transaction_read_only=on` y `statement_timeout`; consultar de preferencia agregados o los UUID del inventario sintético. Para Redis preferir `PING` o métricas antes de inspeccionar colas; para Garage, `HeadBucket` o descarga autorizada por la Web. No exportar credenciales de ejecución.
- **Clerk y correo:** staging usa Clerk Development; la instancia de [Clerk Production](https://dashboard.clerk.com/apps/app_3JPvj3hbWG60ozE34dVurdZCDeC/instances/ins_3KKbgDPAS89bVqpMJdKdlhzztOP) corresponde a producción. El panel permite elegir Development. Gmail está en el mismo perfil institucional, en una sesión separada. Un alias `+n` no es una cuenta Google independiente. Mantener Google OAuth como método oficial; los códigos de prueba de Clerk Development se limitan a las identidades sintéticas ya aprovisionadas en staging.
- **Verificar roles de producción:** `scripts/sia-ops roles production` verifica los tres roles contra el expediente sintético inventariado. Para una sola identidad, usar `scripts/sia-ops role production Gestor --open`. Las invitaciones se entregaron a dos alias del Gmail institucional. Al fallar el formulario de alta, se aprovisionaron ambas identidades mediante la API administrativa de Clerk. Las contraseñas y el estado de navegador se guardan en entradas separadas de Secret Service (`production-role-gestor` y `production-role-emprendedor`). Device Trust sigue activo; se comprobó que el inicio nuevo pide el código de correo y que ambos roles autenticaron con él. Si una sesión expira, el lanzador repite la verificación solo para el alias sintético correspondiente.

`scripts/sia-ops roles production --assign` asigna las identidades verificadas
únicamente a Bruma Sensorial después de comprobar el inventario. Las
asignaciones se ejecutaron y las cuentas y roles quedaron inventariados.
Repetir sin `--assign` comprueba sesiones, Equipo, PDF y el rechazo del otro
ciclo sin escribir datos de negocio. Si el expediente está excluido del listado,
usa la consulta directa autorizada. Se verificó desde una terminal nueva.
`scripts/sia-ops roles production --exercise` ejecuta además la devolución,
corrección y aprobación de un objetivo y la devolución de una compra de Bruma.
Solo se admite en una ventana de ensayos autorizada: el comando se bloquea
si aparecen usuarios adicionales que podrían recibir alertas. No ejecuta pagos.
`--accept` abre Google Chrome en un perfil temporal por rol y espera hasta cinco
minutos si se requiere volver a abrir el enlace. En ambos navegadores Clerk
inició, pero el formulario y el desafío no llegaron a renderizarse. No
deshabilitar protecciones para repetir el alta.

## Roles y datos de staging

Las tres identidades sintéticas de staging quedaron admitidas mediante invitaciones nativas de SIA: **Coordinadora**, **Gestor** y **Emprendedor**. Ejecutar `scripts/sia-ops roles staging` para verificar las mismas cuentas y el expediente existente sin volver a cargar datos, o `scripts/sia-ops role staging Gestor --open` para abrir una ventana independiente con un rol. El runner de `~/.local/share/sia-qa` usa identificadores locales en `~/.config/sia/staging-browser.env` (modo `0600`) y abre un contexto Chromium por rol, sin traza ni `storageState`.

El inventario privado de staging `~/.config/sia/fixtures-prototipado-2026-12-09.jsonl` incluye **Bruma Sensorial**, **ReVeta Circular** y **Nácar Costero**. Consultar los UUID para distinguir, correlacionar y retirar los casos de ensayo. SIA solo admite nombre en el alta del emprendimiento: la descripción operativa se conserva en objetivos, entregables y minutas. Para la retirada ver [Limpieza de fixtures](limpieza-fixtures-sia.md).

Los casos **US-PRO-001/002/003/004/007** comprobaron tres contextos, un ciclo ajeno (`403`), Equipo, cronograma, descarga de evidencia, corrección del objetivo y devolución, corrección y validación simulada de una compra. El worker de staging generó y almacenó los PDF de Bruma y Nácar a partir de informes sintéticos, con fuentes trazables y descarga firmada. Se verificó el rechazo sin firma y, para Bruma, sin sesión. Los archivos verificados están en `~/.local/share/sia/verified-pdf`. Los informes del proceso institucional siguen requiriendo revisión humana; las observaciones de las fixtures identifican la simulación.

En producción se cargaron **Bruma Sensorial (100 %)**, **ReVeta Circular (50 %)** y **Nácar Costero (0 %)** mediante las rutas de SIA. Cada caso tiene actividades, presupuesto, compra, reunión, minuta, documento y evidencia. El worker generó el PDF de Bruma (2 097 bytes); se extrajeron el objetivo y las fuentes y se comprobó rechazo sin firma. Se completó el ejercicio de corrección y aprobación con los tres roles. Los documentos sintéticos y sus UUID se comprobaron mediante los respaldos y el plan de retirada.

## Respaldos y recuperación de PostgreSQL

En este equipo, las unidades de usuario `sia-postgres-backup@staging.timer` y `sia-postgres-backup@production.timer` hacen copias semanales al disco local, fuera del VPS. Ambas unidades se ejecutaron con código `0`. Requieren equipo encendido, llavero desbloqueado y SSH disponible. Consultar su estado con:

```sh
systemctl --user list-timers 'sia-postgres-backup@*'
journalctl --user -u sia-postgres-backup@staging.service -n 10 --no-pager
scripts/sia-backup-postgres staging
scripts/sia-backup-postgres verify NOMBRE_DE_LA_COPIA.pgdump.gpg
```

Los archivos `*.pgdump.gpg` están bajo `${XDG_DATA_HOME:-$HOME/.local/share}/sia/backups/postgresql`, modo privado. La clave AES256 se obtiene del llavero local (`service=postgres-backup`). La verificación restaura en PostgreSQL 16 temporal, en `tmpfs`, sin red ni puertos, y elimina solo ese contenedor al salir. Se restauró una copia cifrada de cada ambiente: **Alembic `013`, 39 tablas**. La copia lógica no restaura propietarios, ACL ni archivos de Garage. Para desastre del equipo local sigue pendiente custodia institucional recuperable de la clave y un destino administrado independiente.

## Respaldos de Garage

Los temporizadores `sia-garage-backup@staging.timer` y `sia-garage-backup@production.timer` están activos y ambas unidades se ejecutaron con código `0`. Las copias cifradas quedan bajo `${XDG_DATA_HOME:-$HOME/.local/share}/sia/backups/garage`. Se recuperaron y verificaron mediante SHA-256 los objetos y sus metadatos compatibles en un destino aislado: dos objetos de staging y uno de producción. Garage devolvió `501` para etiquetas y no se escribieron objetos en ningún bucket activo. Ver [comandos y alcance de recuperación](../deploy/coolify/respaldos-garage.md).

El VPS también genera **copias diarias cifradas** de PostgreSQL y Garage para ambos ambientes aunque la estación esté apagada. El VPS solo tiene la llave pública. Se recuperaron los cuatro archivos desde la estación en destinos aislados. Las etiquetas no están implementadas en Garage `v2.4.1` y se registran como desconocidas; SIA no usa la API de etiquetas. Conservar también las copias externas existentes de la estación. Ver [servicios, límites y recuperación del VPS](../deploy/coolify/respaldos-sia.md).

`scripts/sia-ops backup staging` y `scripts/sia-ops backup production` crean una
copia cifrada local de ambos servicios. `scripts/sia-ops retirement-plan
AMBIENTE COPIA` valida el inventario del ambiente sobre una restauración aislada.

## Publicación y límites actuales

- Staging es el entorno de validación. Usar la secuencia de [Coolify](../deploy/coolify/README.md) y [migraciones](operacion-api.md). Verificar digest, `/readyz`, OpenAPI, el smoke y el flujo de tres roles antes de pedir promoción. El registro de imágenes y la operación de publicación siguen requiriendo el acceso vigente de administración.
- Producción: con autorización y recuperación verificada de **PostgreSQL y Garage**, publicar **API compatible primero, Web después**. El 9 de diciembre Coolify terminó la API a las 20:24 UTC y la Web `fcee3d2` a las 20:26 UTC. La API activa coincide con staging (`sha256:6ac04807276af8ed2b9be422d7bcc607ba577e43839488554dc84b0f59604861` como ID de imagen local); `/healthz`, `/readyz` y las dos consultas de Equipo respondieron. La Web anterior fue `6eae158`; conservar su imagen y la imagen histórica de Finanzas para retroceso, en orden Web → API. No aplicar migraciones ni cambiar credenciales entre ambientes cuando el esquema ya coincide.
- Producción admite una carga sintética excepcional en una ventana autorizada; su inventario privado es `~/.config/sia/fixtures-production-prototipado-2026-12-09.jsonl`. `SIA_EXCLUDED_FIXTURE_PROJECT_IDS` excluye los tres casos de producción del listado y la cartera, incluido el PDF general. Staging conserva dos casos en el listado y excluye uno para validar el filtro. Consultar [publicación y rollback](../deploy/coolify/release-filtro-fixtures-sia.md). El acceso directo conserva los permisos originales y el ensayo de retirada no modifica datos activos.
- Consultar [la auditoría de accesos](auditoria-accesos-sia-2026-12-09.md) como evidencia inicial. Los secretos y artefactos autenticados permanecen fuera de Git. Las identidades de prueba, la llave del observador, los permisos de navegador y el llavero son locales a esta máquina; provisionar individualmente a otros operadores en lugar de copiar la sesión institucional.
