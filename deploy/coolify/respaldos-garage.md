# Respaldos de Garage de SIA

Las unidades de usuario `sia-garage-backup@staging.timer` y
`sia-garage-backup@production.timer` corren cada lunes a partir de las 03:00
locales, con hasta 15 minutos de demora aleatoria. `Persistent=true` recupera
la ejecución omitida al reactivar el timer. Requieren estación disponible,
sesión de usuario de systemd, llavero desbloqueado y el acceso SSH ya autorizado
de SIA. Cada corrida registra el resultado en el journal de usuario.

Las copias se guardan fuera del VPS, en
`${XDG_DATA_HOME:-$HOME/.local/share}/sia/backups/garage/{staging,production}/`.
Los directorios de cada ambiente son `0700` y sus archivos `0600`. El script
`scripts/sia-backup-garage` obtiene los parámetros S3 dentro de la API
del ambiente, comprueba su ruta hacia Garage y solo invoca operaciones de
lectura. Las claves de cifrado AES-256 viven en Secret Service, en entradas
separadas por ambiente (`garage-backup-staging`, `garage-backup-production`).
El journal muestra conteos y sumas de verificación; las claves de objeto y el
contenido quedan únicamente dentro de la copia cifrada.

Desde la raíz del repositorio, en la estación con acceso autorizado:

```sh
systemctl --user link "$PWD/deploy/coolify/sia-garage-backup@.service" \
  "$PWD/deploy/coolify/sia-garage-backup@.timer"
systemctl --user daemon-reload
systemctl --user enable --now sia-garage-backup@staging.timer sia-garage-backup@production.timer
systemctl --user start sia-garage-backup@staging.service sia-garage-backup@production.service
systemctl --user list-timers 'sia-garage-backup@*'
journalctl --user -u 'sia-garage-backup@*.service' -n 20 --no-pager
```

La unidad presupone el checkout operativo en `~/Documentos/Emprende/TEAMS2`.
Es posible verificar de nuevo un archivo existente con:

```sh
/usr/bin/python3 scripts/sia-backup-garage verify production /ruta/copia.jsonl.gpg
```

La copia se conserva solo si el inventario permanece igual durante la descarga,
la autenticación de GPG es válida y todos los objetos recuperados en SQLite en
memoria coinciden con el manifiesto SHA-256. La prueba no requiere acceso a S3 ni
mantiene archivos temporales en claro. El archivo cifrado contiene JSON Lines
(`sia-garage/1`): encabezado, registros con clave original, metadatos y bytes en
Base64, y manifiesto final. La prueba no escribe en un bucket.

El procedimiento cubre objetos actuales sin versionado y metadatos HTTP de exportación;
si Garage devuelve HTTP 501 para etiquetas, registra cuántos objetos quedaron sin
etiquetas verificables. Un cambio de inventario, un bucket con versionado activo o
suspendido, o un tamaño superior a 10.000 objetos o 16 MiB hace fallar la corrida
sin conservar una copia incompleta. No elimina copias previas automáticamente.
La recuperación si se pierde la estación depende de una custodia institucional
independiente de los archivos y sus claves.
