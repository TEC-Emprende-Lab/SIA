from contextlib import asynccontextmanager
from importlib import import_module

import pytest
from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import create_async_engine

from app.main import app


def test_healthcheck_reports_api_service() -> None:
    response = TestClient(app).get("/healthz")

    assert response.status_code == 200
    assert response.json()["service"] == "api"


async def test_readiness_rejects_unmigrated_database(monkeypatch):
    main = import_module("app.main")
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    monkeypatch.setattr(main, "engine", engine)
    try:
        async with app.router.lifespan_context(app):
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                assert (await client.get("/healthz")).status_code == 200
                response = await client.get("/readyz")
                assert response.status_code == 503
                assert response.json() == {"status": "degraded", "service": "api"}
            # Lifespan must not manufacture tables or stamp a migration.
            async with engine.connect() as connection:
                from sqlalchemy import text

                assert (
                    await connection.execute(
                        text("SELECT name FROM sqlite_master WHERE type='table'")
                    )
                ).all() == []
    finally:
        await engine.dispose()


@pytest.mark.parametrize("error", [ConnectionError, TimeoutError])
async def test_readiness_database_failure_is_503(monkeypatch, error):
    main = import_module("app.main")

    class UnavailableEngine:
        @asynccontextmanager
        async def connect(self):
            raise error("private database details")
            yield

    monkeypatch.setattr(main, "engine", UnavailableEngine())
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/readyz")
        assert response.status_code == 503
        assert "private" not in response.text
        assert (await client.get("/healthz")).status_code == 200


async def test_readiness_accepts_014_with_embedded_013_heads(monkeypatch):
    from sqlalchemy import text

    main = import_module("app.main")
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    monkeypatch.setattr(main, "engine", engine)
    try:
        async with engine.begin() as conn:
            await conn.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32))"))
            await conn.execute(text("INSERT INTO alembic_version VALUES ('014')"))
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.get("/readyz")
        assert response.status_code == 200
        async with engine.connect() as conn:
            assert (
                await conn.execute(text("SELECT version_num FROM alembic_version"))
            ).scalar() == "014"
    finally:
        await engine.dispose()


@pytest.mark.parametrize(
    ("db_revisions", "code_heads", "status"),
    [
        (["013"], ["013"], 200),
        (["014"], ["013"], 200),
        ([], ["013"], 503),
        (["012"], ["013"], 503),
        (["015"], ["013"], 503),
        (["013", "014"], ["013"], 503),
        (["014", "unexpected"], ["013"], 503),
        (["014"], ["013", "other"], 503),
        (["013"], ["014"], 503),
    ],
)
async def test_readiness_revision_allowlist(monkeypatch, db_revisions, code_heads, status):
    from sqlalchemy import text

    main = import_module("app.main")
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    monkeypatch.setattr(main, "engine", engine)

    class Scripts:
        def __init__(self, _path):
            pass

        def get_heads(self):
            return code_heads

    monkeypatch.setattr(main, "ScriptDirectory", Scripts)
    try:
        async with engine.begin() as conn:
            await conn.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32))"))
            for revision in db_revisions:
                await conn.execute(
                    text("INSERT INTO alembic_version VALUES (:revision)"), {"revision": revision}
                )
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            assert (await client.get("/readyz")).status_code == status
    finally:
        await engine.dispose()
