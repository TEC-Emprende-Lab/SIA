import os
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db.base import Base

DATABASE_URL = "sqlite+aiosqlite:///:memory:"

engine = create_async_engine(DATABASE_URL)
test_session = async_sessionmaker(engine, expire_on_commit=False)


@pytest.fixture(autouse=True)
async def setup_db():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)


@pytest.fixture
async def db() -> AsyncSession:
    async with test_session() as session:
        yield session


@pytest.fixture
async def isolated_migration_engine():
    """Own the test database lifetime; never downgrade irreversible revisions.

    PostgreSQL is allowed only through the explicitly supplied private socket;
    each test owns and removes only its randomly named schema.
    """
    resources = []

    async def create(url):
        parsed = make_url(url)
        if parsed.drivername == "sqlite+aiosqlite" and parsed.database in (None, ":memory:"):
            engine = create_async_engine(url)
            resources.append((engine, None, None))
            return engine
        socket = os.getenv("SIA_TEST_PG_SOCKET")
        if (
            parsed.drivername != "postgresql+asyncpg"
            or not socket
            or parsed.host is not None
            or parsed.query.get("host") != socket
            or not Path(socket, ".s.PGSQL.5432").is_socket()
        ):
            raise ValueError(
                "Migration fixtures require in-memory SQLite or the private test PostgreSQL socket"
            )
        schema = "sia_test_" + uuid4().hex
        admin = create_async_engine(url)
        engine = create_async_engine(url, connect_args={"server_settings": {"search_path": schema}})
        resources.append((engine, admin, schema))
        async with admin.begin() as conn:
            await conn.execute(text(f'CREATE SCHEMA "{schema}"'))
        return engine

    try:
        yield create
    finally:
        for engine, admin, schema in reversed(resources):
            await engine.dispose()
            if admin is not None:
                try:
                    async with admin.begin() as conn:
                        await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
                finally:
                    await admin.dispose()
