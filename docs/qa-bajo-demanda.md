# QA bajo demanda

Las verificaciones se ejecutan directamente con Playwright Test. Playwright MCP sirve para
explorar fallas; no interviene en las corridas repetibles. Los comandos no despliegan cambios.

```bash
pnpm install --frozen-lockfile
pnpm exec playwright install chromium
pnpm qa:smoke
SIA_QA_TARGET=production pnpm qa:smoke
```

El smoke de ambos entornos verifica la portada, el formulario de acceso, salud de la Web y
que la API vía Web exige sesión. Es público y de solo lectura.

## Prototipado en staging

Configurar `SIA_TEST_COORDINATOR_EMAIL`, `SIA_TEST_MANAGER_EMAIL` y
`SIA_TEST_ENTREPRENEUR_EMAIL` fuera del repositorio. Las cuentas deben ser tres identidades
sintéticas distintas de Clerk Development (`+clerk_test`), con un rol SIA existente o una
invitación vigente del rol correcto. Coordinación de staging emite las invitaciones por el
flujo normal de SIA. Se usa el código fijo de prueba de Clerk Development; no se usan
contraseñas, claves administrativas ni identidades de producción. Esto comprueba la sesión
Clerk y la identidad SIA, pero no automatiza el OAuth de Google.

```bash
node --env-file="$HOME/.config/sia/staging-browser.env" \
  node_modules/@playwright/test/cli.js test --project=staging
```

Si las variables ya están exportadas, basta `pnpm qa:e2e`. El escenario valida las tres
identidades antes de crear dos expedientes sintéticos, con un nombre único por corrida.
Usa la interfaz para comprobar navegación al expediente autorizado y las rutas Web
`/api/sia` para crear los registros y verificar sus respuestas reales. Cubre acceso y
Equipo, avance y cronograma (US-PRO-001), devolución/validación con auditoría (US-PRO-002),
consulta financiera (parte de US-PRO-003), e informe trazable y PDF real (US-PRO-004). No
certifica compras ni todo el programa. Los expedientes e historial sintético se conservan;
la prueba revoca únicamente sus asignaciones en `finally`. Evitar ejecuciones locales
concurrentes con el mismo juego de cuentas. No apunta a producción.

La estación autorizada puede reutilizar los expedientes ya inventariados sin escribir:
`SIA_FIXTURE_VERIFY=1 SIA_FIXTURE_MANIFEST=/ruta/privada/inventario.jsonl pnpm qa:e2e`.
El archivo debe ser privado, pertenecer al operador y declarar `staging`. El modo
inventario con escritura se reserva para la carga inicial y sus reanudaciones, no
para pruebas de lectura habituales.

## GitHub y diagnóstico

Una vez incluido el workflow en la rama por defecto, ejecutar **Actions → QA bajo demanda**.
El smoke no necesita secretos; el E2E requiere las tres variables indicadas como secretos
de Actions. GitHub registra el SHA del código de pruebas, no el SHA servido por Coolify;
contrastar ambos cuando se use el reporte como evidencia de salida.

El reporte local se guarda en `qa/artifacts/report/`. Actions conserva el reporte del smoke
público durante siete días; para el E2E autenticado muestra solo los pasos y resultados
del runner, con `request_id` cuando la respuesta lo incluye. Solo el smoke conserva capturas
y trazas en fallas: una traza autenticada podría contener cookies o URLs firmadas.
Los reportes y estados de sesión no se versionan.
