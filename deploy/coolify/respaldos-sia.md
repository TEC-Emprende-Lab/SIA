# Respaldos y recuperación de SIA

## Capas y alcance

- **Estación de trabajo, fuera del VPS:** se mantienen las copias y cuatro
  temporizadores de usuario semanales. PostgreSQL corre el domingo y
  [Garage](respaldos-garage.md) el lunes. Requieren la estación disponible,
  el llavero desbloqueado y acceso SSH. Los archivos originales permanecen
  en `${XDG_DATA_HOME:-$HOME/.local/share}/sia/backups/{postgresql,garage}`.
- **VPS, independiente de la estación:** `sia-vps-backup@staging.timer` y
  `sia-vps-backup@production.timer` corren diariamente a las 04:30 UTC,
  con hasta 30 minutos de demora aleatoria. `Persistent=true` recupera
  una ejecución omitida cuando vuelve el VPS. Ambas copias permanecen en
  `/var/lib/sia-backup/{staging,production}/<fecha UTC>/` como
  `postgresql.pgdump.gpg`, `garage.jsonl.gpg` y `SHA256SUMS`.

Las dos fuentes se exportan por lectura, en flujo directo a GnuPG. El VPS
contiene únicamente la llave pública del destinatario SIA
`3876E40FA666418837DA63F8EB87FB31ED33206B`, en
`/etc/sia-backup/gnupg`. No se generan archivos intermedios en claro. La
llave privada reside en la estación bajo
`${XDG_DATA_HOME:-$HOME/.local/share}/sia/vps-backup-key`; su frase de
paso está en el llavero local `app.neuroboard.sia`, entrada
`service=vps-backup-recipient`. Conservar esta llave si se rota el destinatario:
las copias anteriores dependen de ella.

La corrida publica un directorio solo si ambos flujos terminan correctamente.
Cada archivo cifrado puede ocupar hasta 512 MiB; el servicio se detiene antes
de empezar si su directorio supera 4 GiB ocupados o el volumen tiene menos
de 10 GiB libres. No hay purga automática ni alertas externas; los fallos
quedan en el journal. Una rotación o cambio de límite requiere una decisión
de retención y capacidad. Los jobs tienen acceso administrativo al socket
Docker para localizar y leer las fuentes de SIA.

Los archivos de instalación son `sia-vps-backup@.service` y
`sia-vps-backup@.timer` en este directorio (`/etc/systemd/system/` en el VPS),
y `sia-backup-vps`, `sia-export-postgres` y `sia-backup-garage` desde `scripts/`
(`/usr/local/libexec/sia-backup/` en el VPS, modo `0750`, propietario root).
El servicio lee la huella exacta en `/etc/sia-backup/recipient`. Si se
reinstala, importar al llavero del VPS únicamente el resultado de
`gpg --homedir "$keyhome" --export "$huella"` desde la estación, y comprobar
que `gpg --homedir /etc/sia-backup/gnupg --list-secret-keys` no lista llaves.
Tras `systemctl daemon-reload`, probar ambas instancias del servicio antes
de activarlas con `systemctl enable --now sia-vps-backup@staging.timer
sia-vps-backup@production.timer`.

PostgreSQL es un respaldo lógico de la base, sin roles, propietarios,
ACL, WAL o recuperación a un punto en el tiempo. Garage cubre objetos
vigentes y metadatos de objeto compatibles hasta 10.000 objetos y 16 MiB
por ambiente; falla ante versionado activo o suspendido, cambios de inventario
detectados o exceso de los límites. No incluye configuración del bucket,
credenciales ni permisos de Garage. Los dos flujos son consecutivos y
no constituyen una instantánea transaccional entre PostgreSQL y Garage.

### Etiquetas de Garage

Los dos ambientes usan Garage `v2.4.1`. Su
[matriz de compatibilidad](https://github.com/deuxfleurs-org/garage/blob/v2.4.1/doc/book/reference-manual/s3-compatibility.md)
marca `GetObjectTagging` y `PutObjectTagging` como no implementados. Las
lecturas devolvieron HTTP 501 en ambos ambientes; cada objeto afectado queda
como `tags: null` y se cuenta en `tags_unavailable`. Esto indica que las
etiquetas son desconocidas, no que el objeto carezca de ellas. Los metadatos
HTTP y personalizados recuperados son independientes de las etiquetas.
La aplicación SIA no invoca las operaciones de etiquetado.

## Estado y recuperación aislada

Consultar en la consola administrativa existente del VPS:

```sh
systemctl list-timers 'sia-vps-backup@*'
systemctl show sia-vps-backup@staging.service sia-vps-backup@production.service \
  -p Id -p Result -p ExecMainStatus
journalctl -u 'sia-vps-backup@*.service' -n 30 --no-pager
```

Para una corrida inmediata, ejecutar `systemctl start
sia-vps-backup@staging.service` o `systemctl start
sia-vps-backup@production.service`; el journal entrega la ruta publicada.
Para descargar solo un directorio publicado, desde la estación autorizada
usar el SSH existente y sustituir `SELLO_UTC` por esa fecha:

```bash
umask 077
env=staging
stamp=SELLO_UTC
localdir="${XDG_DATA_HOME:-$HOME/.local/share}/sia/backups/vps/$env/$stamp"
mkdir -p -- "$(dirname -- "$localdir")"
mkdir -- "$localdir"
scp -i "$HOME/.ssh/contabo_emprendelab" \
  -o IdentitiesOnly=yes -o StrictHostKeyChecking=yes -o BatchMode=yes \
  "root@85.239.246.184:/var/lib/sia-backup/$env/$stamp/"{postgresql.pgdump.gpg,garage.jsonl.gpg,SHA256SUMS} \
  "$localdir/"
bash scripts/sia-verify-vps-backup "$env" "$localdir"
```

El verificador coteja las sumas de transporte, descifra y comprueba la integridad
de GnuPG. Garage se recupera en SQLite en memoria y verifica cada SHA-256 y
el manifiesto, sin enviar objetos a S3. PostgreSQL se restaura en PostgreSQL 16
temporal con `tmpfs`, sin red ni puertos, y comprueba la revisión de Alembic y
el número de tablas. El código de salida debe ser cero. Para volver a probar
las copias semanales de la estación, usar `scripts/sia-backup-postgres verify
NOMBRE.pgdump.gpg` y los comandos de [Garage](respaldos-garage.md).

### Recuperación verificada el 9 de diciembre de 2026

- **Staging `20261209T202307660295741Z`:** PostgreSQL recuperado con Alembic
  `013` y 39 tablas públicas; Garage recuperado con 3 objetos (1.908 bytes),
  3 sin etiquetas verificables.
- **Producción `20261209T202305755639295Z`:** PostgreSQL recuperado con
  Alembic `013` y 39 tablas públicas; Garage recuperado con 1 objeto (25 bytes),
  1 sin etiquetas verificables.

Los cuatro archivos se verificaron desde la estación. En el VPS, GnuPG
rechazó el descifrado de cada uno por ausencia de llave privada. Se conservaron
y verificaron también las copias semanales que ya estaban en la estación.

## Límite de recuperación ante desastre

La capa diaria comparte disco y servidor con SIA; no protege contra pérdida
del VPS. Si la estación no está disponible, el VPS sigue cifrando, pero no
puede recuperar las copias. Sigue pendiente un destino externo independiente
siempre activo y la custodia institucional recuperable de llaves. La prueba
de Garage valida extracción e integridad, no reimportación a un bucket S3.
