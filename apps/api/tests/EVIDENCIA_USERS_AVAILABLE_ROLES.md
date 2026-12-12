# Evidencia: roles disponibles en GET /users

- Prueba HTTP: `tests/test_users_available_roles_http.py` con SQLite en memoria y tokens sintéticos. Verifica rol persistido, concesión activa, revocación, deduplicación, orden por fecha e ID, límite de consultas, autorización Coordinadora y respuesta de `/users/me`.
- TDD: antes del cambio, la prueba falló con `KeyError: 'available_roles'`; después: `1 passed`.
- Suite API (variables `SIA_TEST_PG_SOCKET`, `COMUNICACION_TEST_DATABASE_URL`, `FINANZAS_TEST_DATABASE_URL`, `QUEUE_TEST_DATABASE_URL` e `INFORMES_TEST_DATABASE_URL` sin definir): `185 passed, 17 skipped, 2 warnings`. Las pruebas omitidas incluyen casos que requieren PostgreSQL; las advertencias son de deprecación de Starlette/AnyIO.
- Ruff sobre los cuatro archivos afectados: `All checks passed!`; mypy sobre los tres módulos de aplicación: `Success: no issues found in 3 source files`.
- La ejecución inicial con la configuración heredada de PostgreSQL falló porque el socket privado de pruebas no existía. No se conectó a sistemas reales ni se hizo despliegue. Esta evidencia no sustituye una prueba en PostgreSQL aislado.
