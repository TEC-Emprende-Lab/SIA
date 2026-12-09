# Publicación del filtro de fixtures de SIA

El cambio `8a0650fff05061dd02c4b61a97277c416446cda6` filtra por UUID el listado de
emprendimientos y la cartera de Finanzas (JSON y PDF). Las consultas directas
mantienen la autorización existente. No requiere migraciones.

## Imagen y configuración

- Recurso: **API SIA** de cada ambiente, en el proyecto SIA de Coolify.
- Imagen: `127.0.0.1:5005/sia-staging-api:8a0650f`, digest
  `sha256:c885ea8df705ea202d5aa092122d2b8d6437406dc5a4cacfd0197be3f7147485`.
  Se construyó sobre la imagen activa previa, sustituyendo únicamente los tres
  módulos de ejecución cambiados en el commit. Se cotejaron los módulos de la
  imagen anterior con el padre del commit.
- Variable: `SIA_EXCLUDED_FIXTURE_PROJECT_IDS`, un array JSON. En Coolify se
  configura como variable de ejecución, sin marcar *Available during build*.
  Agregar solo los `id` de las entradas `type=project`, `synthetic=true` y del
  ambiente correspondiente en el inventario privado de SIA. Coolify puede crear
  automáticamente una copia en *Preview*; eliminar esa copia para limitar el
  cambio al ambiente configurado.

## Verificación y rollback

En *Configuration → General*, guardar la etiqueta de imagen de la API y pulsar
*Redeploy*. Esperar *Finished* en *Deployment Logs* antes del smoke; durante el
reemplazo pueden responder ambos contenedores. Confirmar la salud y el digest
activo. Con la sesión institucional, verificar las respuestas de
`/api/sia/entrepreneurships`, `/api/sia/finanzas/overview` y
`/api/sia/finanzas/report.pdf`, y comprobar el acceso directo a los expedientes
y al resumen financiero de sus ciclos inventariados. El PDF general registra
una exportación en auditoría.

Para rollback, quitar la variable del recurso de API (incluida su copia
*Preview* si existe), guardar la etiqueta anterior y pulsar *Redeploy*. La
etiqueta previa de staging es `e53ef3a`; en producción es
`sha256-6ac04807276af8ed2b9be422d7bcc607ba577e43839488554dc84b0f59604861`
en el mismo repositorio de imágenes. Ambas identifican el digest
`sha256:6ac04807276af8ed2b9be422d7bcc607ba577e43839488554dc84b0f59604861`.
Comprobar salud y que los UUID vuelven al listado y a la cartera. Restaurar la
vista agregada sin retroceder la imagen también es posible quitando la variable
y redesplegando; hacerlo en producción volvería a incluir los casos sintéticos.

El runner de roles usa el detalle BFF por UUID si el expediente no está en su
página del listado. Esa rama comprueba la API y no abre la ficha en la UI.

## Puesta en servicio

En staging se excluyó un UUID: los otros dos casos permanecieron en el
listado, la cartera y el PDF; los tres conservaron el acceso directo.
Staging mantiene ese único UUID para comprobar el comportamiento sin quitar
todo el conjunto de ensayo de sus vistas operativas.

Después se publicó la misma imagen en producción y se configuraron los tres
UUID sintéticos de ese ambiente. Los tres quedaron fuera del listado, la
cartera y el PDF general; el detalle y los resúmenes por ciclo respondieron
para la Coordinadora institucional. No se revocaron asignaciones ni se modificó
el historial de los expedientes.
