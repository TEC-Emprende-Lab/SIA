"""Run only against a freshly migrated disposable socket PostgreSQL database."""

import asyncio
import os
import sys
import uuid
from pathlib import Path

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

API = Path(__file__).resolve().parents[2] / "apps/api"
sys.path.insert(0, str(API))
SOCKET = os.environ.get("SIA_TEST_PG_SOCKET")
pytestmark = pytest.mark.skipif(not SOCKET, reason="requires isolated PostgreSQL socket")


@pytest.mark.asyncio
async def test_recipient_grant_is_locked_until_assignment_transaction_finishes():
    from app.modules.expediente.service import _ensure_user_role

    engine = create_async_engine(
        f"postgresql+asyncpg://sia_test:synthetic_test_password@/sia_test?host={SOCKET}",
        poolclass=sa.pool.NullPool,
    )
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with engine.begin() as conn:
            assert await conn.scalar(sa.text("select current_database()")) == "sia_test"
            await conn.execute(
                sa.text(
                    "insert into users (id,email,role,created_at,updated_at) values ('rcpt','rcpt@example.invalid','Emprendedor',now(),now()) on conflict (id) do nothing"
                )
            )
            await conn.execute(
                sa.text(
                    "insert into user_role_grants values ('rcpt-grant','rcpt','Gestor',now(),null) on conflict (id) do update set revoked_at=null"
                )
            )
        async with sessions() as assigning, sessions() as revoking:
            await _ensure_user_role(assigning, "rcpt", "Gestor")

            async def revoke():
                await revoking.execute(
                    sa.text("update user_role_grants set revoked_at=now() where id='rcpt-grant'")
                )
                await revoking.commit()

            task = asyncio.create_task(revoke())
            try:
                with pytest.raises(TimeoutError):
                    await asyncio.wait_for(asyncio.shield(task), 0.3)
                await assigning.commit()
                await asyncio.wait_for(task, 3)
            finally:
                await assigning.rollback()
                if not task.done():
                    await asyncio.wait_for(task, 3)
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_channel_listing_holds_actor_grant_through_final_read():
    from app.models.user import User
    from app.modules.comunicacion.service import list_channels
    from app.security.deps import _request_user

    engine = create_async_engine(
        f"postgresql+asyncpg://sia_test:synthetic_test_password@/sia_test?host={SOCKET}",
        poolclass=sa.pool.NullPool,
    )
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    eid = str(uuid.uuid4())
    try:
        async with engine.begin() as conn:
            await conn.execute(
                sa.text(
                    "insert into users (id,email,role,created_at,updated_at) values ('actor','actor@example.invalid','Gestor',now(),now()) on conflict (id) do nothing"
                )
            )
            await conn.execute(
                sa.text(
                    "insert into user_role_grants values ('actor-grant','actor','Coordinadora',now(),null) on conflict (id) do update set revoked_at=null"
                )
            )
            await conn.execute(
                sa.text(
                    "insert into entrepreneurships (id,name,created_at,updated_at) values (:id,'Test',now(),now())"
                ),
                {"id": eid},
            )
        async with sessions() as reader, sessions() as revoker:
            actor = await _request_user(reader, await reader.get(User, "actor"), "Coordinadora")
            original = reader.scalars

            async def checked(statement, *args, **kwargs):
                if "ORDER BY channels.created_at" in str(statement):

                    async def revoke():
                        await revoker.execute(
                            sa.text(
                                "update user_role_grants set revoked_at=now() where id='actor-grant'"
                            )
                        )
                        await revoker.commit()

                    task = asyncio.create_task(revoke())
                    try:
                        with pytest.raises(TimeoutError):
                            await asyncio.wait_for(asyncio.shield(task), 0.3)
                        return await original(statement, *args, **kwargs)
                    finally:
                        await reader.rollback()
                        await asyncio.wait_for(task, 3)
                return await original(statement, *args, **kwargs)

            reader.scalars = checked
            await list_channels(reader, actor, eid, None, 0, 20)
    finally:
        await engine.dispose()
