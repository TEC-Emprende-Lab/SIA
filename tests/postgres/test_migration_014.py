"""Integration test: only a disposable Unix-socket PostgreSQL database.

Run from apps/api with SIA_TEST_PG_SOCKET=<private socket directory> and
../../tests/postgres/test_migration_014.py. Requires an empty sia_test database,
user sia_test, and the synthetic password below. Never point at a real database.
"""
import asyncio
import os
from pathlib import Path
import subprocess
import sys

import pytest
import sqlalchemy as sa
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker

API = Path(__file__).resolve().parents[2] / "apps/api"
sys.path.insert(0, str(API))
SOCKET = os.environ.get("SIA_TEST_PG_SOCKET")
pytestmark = pytest.mark.skipif(not SOCKET, reason="requires disposable PostgreSQL socket")


def test_013_014_and_blocked_downgrade():
    assert SOCKET and Path(SOCKET, ".s.PGSQL.5432").exists()
    url = f"postgresql+asyncpg://sia_test:synthetic_test_password@/sia_test?host={SOCKET}"
    env = {**os.environ, "SIA_DATABASE_URL": url}
    engine = create_async_engine(url, poolclass=sa.pool.NullPool)
    sessions = async_sessionmaker(engine, expire_on_commit=False)

    def migrate(*args):
        subprocess.run([sys.executable, "-m", "alembic", *args], cwd=API, env=env, check=True)

    async def seed():
        async with engine.begin() as c:
            assert (await c.scalar(sa.text("select current_database()"))) == "sia_test"
            assert (await c.scalar(sa.text("select version_num from alembic_version"))) == "013"
            assert (await c.scalar(sa.text("select count(*) from users"))) == 0
            await c.execute(sa.text("insert into users (id,clerk_user_id,email,role,created_at,updated_at) values ('legacy','legacy-clerk','legacy@example.invalid','Gestor',now(),now())"))

    async def validate():
        from app.models.user import User
        from app.security.deps import _request_user
        from app.audit.service import write_audit
        async with sessions() as s:
            user = await s.get(User, "legacy")
            assert (await _request_user(s, user, None)).available_roles == ("Gestor",)
            assert await s.scalar(sa.text("select count(*) from user_role_grants")) == 0
            await s.execute(sa.text("insert into user_role_grants values ('g1','legacy','Coordinadora',now(),null)"))
            await s.commit()
        # Existing app 013 reads users.role and remains blind to the grant.
        async with engine.connect() as c:
            assert await c.scalar(sa.text("select role from users where id='legacy'")) == "Gestor"
        async with sessions() as inflight, sessions() as revoker:
            user = await inflight.get(User, "legacy")
            authorized = await _request_user(inflight, user, "Coordinadora")
            assert authorized.role == "Coordinadora"
            async def revoke():
                await revoker.execute(sa.text("update user_role_grants set revoked_at=now() where id='g1'"))
                await revoker.commit()
            task = asyncio.create_task(revoke())
            try:
                # Revocation must wait until the authorized transaction finishes.
                with pytest.raises(TimeoutError):
                    await asyncio.wait_for(asyncio.shield(task), 0.3)
                await write_audit(inflight, "legacy", "test_after_revoke", "test", "entity")
                await inflight.commit()
                await asyncio.wait_for(task, 3)
            finally:
                if not task.done():
                    await inflight.rollback()
                    await task
        async with sessions() as s:
            user = await s.get(User, "legacy")
            with pytest.raises(HTTPException) as exc:
                await _request_user(s, user, "Coordinadora")
            assert exc.value.status_code == 403
            row = (await s.execute(sa.text("select actor_id, action, \"after\" from audit_logs where action='test_after_revoke'"))).one()
            assert row.actor_id == "legacy"
            print(f"OBSERVED revocation waited for authorized transaction; audit after={row[2]!r}")
            with pytest.raises(sa.exc.IntegrityError):
                async with s.begin_nested():
                    await s.execute(sa.text("insert into user_role_grants values ('g4','legacy','Admin',now(),null)"))
            await s.rollback()

        async def insert_grant(grant_id):
            try:
                async with sessions.begin() as session:
                    await session.execute(sa.text("insert into user_role_grants values (:id,'legacy','Coordinadora',now(),null)"), {"id": grant_id})
                return "committed"
            except sa.exc.IntegrityError:
                return "duplicate rejected"
        outcomes = await asyncio.gather(insert_grant("g2"), insert_grant("g3"))
        assert sorted(outcomes) == ["committed", "duplicate rejected"]
        print(f"OBSERVED concurrent grants: {outcomes}")

        # Reverse ordering: an uncommitted revocation owns the row first.
        # Authentication must wait, recheck the predicate, and reject after commit.
        async with sessions() as revoker, sessions() as requester:
            await revoker.execute(sa.text("update user_role_grants set revoked_at=now() where user_id='legacy' and role='Coordinadora' and revoked_at is null"))
            user = await requester.get(User, "legacy")
            task = asyncio.create_task(_request_user(requester, user, "Coordinadora"))
            try:
                with pytest.raises(TimeoutError):
                    await asyncio.wait_for(asyncio.shield(task), 0.3)
                await revoker.commit()
                with pytest.raises(HTTPException) as exc:
                    await asyncio.wait_for(task, 3)
                assert exc.value.status_code == 403
            finally:
                if not task.done():
                    await revoker.rollback()
                    await task
        async with engine.begin() as c:
            await c.execute(sa.text("update user_role_grants set revoked_at=null where id in ('g2','g3')"))
            # The legacy role remains authorized independently of a matching grant.
            await c.execute(sa.text("insert into user_role_grants values ('legacy-grant','legacy','Gestor',now(),now())"))
        async with sessions() as s:
            user = await s.get(User, "legacy")
            assert (await _request_user(s, user, "Gestor")).role == "Gestor"
        async with engine.begin() as c:
            await c.execute(sa.text("delete from user_role_grants where id='legacy-grant'"))

    async def after_down():
        async with engine.connect() as c:
            assert await c.scalar(sa.text("select version_num from alembic_version")) == "014"
            assert await c.scalar(sa.text("select count(*) from user_role_grants where revoked_at is null")) == 1
            assert await c.scalar(sa.text("select count(*) from user_role_grants where revoked_at is not null")) == 1
            assert await c.scalar(sa.text("select role from users where id='legacy'")) == "Gestor"
            assert await c.scalar(sa.text("select count(*) from audit_logs where action='test_after_revoke'")) == 1
            print("OBSERVED blocked downgrade preserves active and revoked grants, revision, role and audit")

    try:
        asyncio.run(seed())
        migrate("upgrade", "014")
        asyncio.run(validate())
        result = subprocess.run([sys.executable, "-m", "alembic", "downgrade", "013"], cwd=API, env=env, capture_output=True, text=True)
        assert result.returncode != 0
        assert "downgrade 014 is disabled" in result.stderr
        asyncio.run(after_down())
    finally:
        asyncio.run(engine.dispose())
