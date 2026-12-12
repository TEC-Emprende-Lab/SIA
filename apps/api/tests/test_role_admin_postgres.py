"""PostgreSQL integration tests: only a harness-created, networkless instance."""

import os
import shutil
import subprocess
import tempfile
import time
from dataclasses import asdict
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.engine import URL
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models.audit import AuditLog
from app.models.user import User
from app.models.user_role_grant import UserRoleGrant
from app.role_admin import Request, execute


def validate_harness_environment():
    if "SIA_ROLE_ADMIN_TEST_URL" in os.environ:
        raise ValueError("external PostgreSQL URLs are forbidden")


def validate_container(info, container, name, socket_dir):
    mounts = info["Mounts"]
    if (
        info["Id"] != container
        or info["Name"] != "/" + name
        or info["HostConfig"]["NetworkMode"] != "none"
        or len(
            [
                m
                for m in mounts
                if m["Destination"] == "/socket" and m["Source"] == str(socket_dir) and m["RW"]
            ]
        )
        != 1
    ):
        raise RuntimeError("cannot verify synthetic PostgreSQL isolation")


@pytest.fixture(scope="module")
def synthetic_postgres():
    validate_harness_environment()
    if os.environ.get("SIA_ROLE_ADMIN_RUN_POSTGRES") != "1":
        pytest.skip("set SIA_ROLE_ADMIN_RUN_POSTGRES=1 to start an isolated PostgreSQL container")
    if not shutil.which("docker"):
        pytest.fail("Docker is required for the isolated PostgreSQL harness")
    with tempfile.TemporaryDirectory(prefix="sia-role-pg-") as root:
        socket_dir = Path(root) / "socket"
        socket_dir.mkdir(mode=0o777)
        socket_dir.chmod(0o777)
        name = "sia-role-test-" + uuid4().hex
        container = None
        try:
            result = subprocess.run(
                [
                    "docker",
                    "run",
                    "-d",
                    "--network",
                    "none",
                    "--name",
                    name,
                    "--mount",
                    f"type=bind,src={socket_dir},dst=/socket",
                    "-e",
                    "POSTGRES_HOST_AUTH_METHOD=trust",
                    "-e",
                    "POSTGRES_DB=sia_role_admin_test",
                    "-e",
                    "PGHOST=/socket",
                    "postgres:15-alpine",
                    "postgres",
                    "-c",
                    "listen_addresses=",
                    "-c",
                    "unix_socket_directories=/socket,/var/run/postgresql",
                    "-c",
                    "unix_socket_permissions=0777",
                ],
                capture_output=True,
                text=True,
                check=True,
                timeout=90,
            )
            container = result.stdout.strip()
            import json

            info = json.loads(subprocess.check_output(["docker", "inspect", container], text=True))[
                0
            ]
            validate_container(info, container, name, socket_dir)
            for _ in range(150):
                logs = subprocess.run(["docker", "logs", container], capture_output=True, text=True)
                if (
                    "PostgreSQL init process complete" in logs.stdout
                    and subprocess.run(
                        ["docker", "exec", container, "pg_isready", "-h", "/socket"],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    ).returncode
                    == 0
                ):
                    break
                time.sleep(0.2)
            else:
                raise RuntimeError(
                    f"synthetic PostgreSQL did not start: {logs.stdout} {logs.stderr}"
                )
            if not (socket_dir / ".s.PGSQL.5432").is_socket():
                raise RuntimeError("private PostgreSQL socket missing")
            yield str(socket_dir)
        finally:
            if container:
                subprocess.run(["docker", "rm", "-f", container], check=True, capture_output=True)


@pytest.fixture
async def db(synthetic_postgres):
    suffix = uuid4().hex
    schema = "sia_test_" + suffix
    role = "sia_role_" + suffix
    admin_url = URL.create(
        "postgresql+asyncpg",
        username="postgres",
        database="sia_role_admin_test",
        query={"host": synthetic_postgres},
    )
    user_url = admin_url.set(username=role)
    admin = create_async_engine(admin_url)
    engine = None
    created_role = False
    created_schema = False
    try:
        async with admin.begin() as conn:
            await conn.execute(text(f'CREATE ROLE "{role}" LOGIN'))
            await conn.execute(text(f'CREATE SCHEMA "{schema}" AUTHORIZATION "{role}"'))
            await conn.execute(text(f'ALTER ROLE "{role}" SET search_path TO "{schema}"'))
        created_role = created_schema = True
        engine = create_async_engine(user_url)
        async with engine.begin() as conn:
            assert await conn.scalar(text("SELECT current_schema()")) == schema
            for table in (User.__table__, UserRoleGrant.__table__, AuditLog.__table__):
                await conn.run_sync(lambda c, t=table: t.create(c))
        factory = async_sessionmaker(engine, expire_on_commit=False)
        factory.synthetic_url = user_url.render_as_string(hide_password=False)
        factory.synthetic_schema = schema
        async with factory.begin() as session:
            session.add(
                User(
                    id="u1",
                    clerk_user_id="identity",
                    email="synthetic@example.invalid",
                    role="Gestor",
                )
            )
        yield factory
    finally:
        if engine is not None:
            await engine.dispose()
        try:
            async with admin.begin() as conn:
                if created_schema:
                    await conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
                if created_role:
                    await conn.execute(text(f'DROP ROLE "{role}"'))
        finally:
            await admin.dispose()


async def test_apply_is_rejected_without_changes(db):
    grant = Request("grant", "u1", "identity", "Coordinadora", "local-operator", "ticket-1")
    with pytest.raises(ValueError, match="apply disabled"):
        await execute(db, grant, "sia_role_admin_test", apply=True)
    async with db() as session:
        assert (await session.scalars(select(UserRoleGrant))).all() == []
        assert (await session.scalars(select(AuditLog))).all() == []


async def test_rejects_conflicts_and_dry_run_is_rolled_back(db):
    req = Request("grant", "u1", "identity", "Coordinadora", "operator", "c1")
    assert await execute(db, req, "sia_role_admin_test") == "granted"
    async with db() as session:
        assert (await session.scalars(select(UserRoleGrant))).all() == []
        assert (await session.scalars(select(AuditLog))).all() == []
    for invalid in (
        Request("grant", "u1", "wrong", "Coordinadora", "operator", "c1"),
        Request("grant", "u1", "identity", "Gestor", "operator", "c1"),
    ):
        with pytest.raises(ValueError):
            await execute(db, invalid, "sia_role_admin_test")
    with pytest.raises(ValueError, match="database mismatch"):
        await execute(db, req, "wrong-db")
    async with db.begin() as session:
        session.add(
            AuditLog(
                action="local_role_admin",
                entity_type="user_role_grant",
                entity_id="u1",
                after={"change_id": "c1", "request": asdict(req), "result": "granted"},
            )
        )
    with pytest.raises(ValueError, match="change id"):
        await execute(
            db,
            Request("revoke", "u1", "identity", "Coordinadora", "operator", "c1"),
            "sia_role_admin_test",
        )


async def test_dry_run_replays_existing_grant_without_changes(db):
    req = Request("grant", "u1", "identity", "Coordinadora", "operator", "c1")
    async with db.begin() as session:
        session.add(UserRoleGrant(user_id="u1", role="Coordinadora"))
        session.add(
            AuditLog(
                action="local_role_admin",
                entity_type="user_role_grant",
                entity_id="u1",
                after={"change_id": "c1", "request": asdict(req), "result": "granted"},
            )
        )
    result = await execute(db, req, "sia_role_admin_test")
    assert "REPLAY" in result and "active" in result
    async with db() as session:
        assert len((await session.scalars(select(UserRoleGrant))).all()) == 1
        assert len((await session.scalars(select(AuditLog))).all()) == 1


async def test_concurrent_dry_runs_roll_back_grants_and_audits(db):
    import asyncio

    req = Request("grant", "u1", "identity", "Coordinadora", "operator", "same-change")
    assert (
        await asyncio.wait_for(
            asyncio.gather(
                *[execute(db, req, "sia_role_admin_test") for _ in range(4)]
            ),
            5,
        )
        == ["granted"] * 4
    )
    async with db() as session:
        assert (await session.scalars(select(UserRoleGrant))).all() == []
        assert (await session.scalars(select(AuditLog))).all() == []


async def test_revoke_dry_run_waits_for_http_share_lock_then_rolls_back(db):
    import asyncio

    async with db.begin() as session:
        session.add(UserRoleGrant(user_id="u1", role="Coordinadora"))
    async with db() as http:
        async with http.begin():
            await http.execute(select(User).where(User.id == "u1").with_for_update(read=True))
            await http.execute(
                select(UserRoleGrant)
                .where(UserRoleGrant.user_id == "u1")
                .with_for_update(read=True)
            )
            task = asyncio.create_task(
                execute(
                    db,
                    Request("revoke", "u1", "identity", "Coordinadora", "operator", "c2"),
                    "sia_role_admin_test",
                )
            )
            await asyncio.sleep(0.15)
            assert not task.done()
    assert await asyncio.wait_for(task, 5) == "revoked"
    async with db() as session:
        grant = (await session.scalars(select(UserRoleGrant))).one()
        assert grant.revoked_at is None
        assert (await session.scalars(select(AuditLog))).all() == []


async def test_audit_failure_rolls_back_grant(db):
    from sqlalchemy import text
    from sqlalchemy.exc import IntegrityError

    async with db.begin() as session:
        await session.execute(
            text("ALTER TABLE audit_logs ADD CONSTRAINT synthetic_fail CHECK (false)")
        )
    with pytest.raises(IntegrityError):
        await execute(
            db,
            Request("grant", "u1", "identity", "Coordinadora", "operator", "c1"),
            "sia_role_admin_test",
        )
    async with db() as session:
        assert (await session.scalars(select(UserRoleGrant))).all() == []


async def test_cli_dry_run_then_rejects_apply(db):
    import asyncio
    import sys

    env = {**os.environ, "SIA_ROLE_ADMIN_DATABASE_URL": db.synthetic_url}
    args = [
        sys.executable,
        "-m",
        "app.role_admin",
        "grant",
        "--user-id",
        "u1",
        "--identity",
        "identity",
        "--confirm-identity",
        "identity",
        "--role",
        "Coordinadora",
        "--confirm-role",
        "Coordinadora",
        "--operator",
        "operator",
        "--change-id",
        "cli-1",
        "--expected-db",
        "sia_role_admin_test",
    ]

    async def run(*extra):
        process = await asyncio.create_subprocess_exec(
            *args, *extra, env=env, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
        )
        out, err = await process.communicate()
        return process.returncode, out.decode(), err.decode()

    code, out, err = await run()
    assert code == 0, err
    assert "DRY RUN" in out
    async with db() as session:
        assert (await session.scalars(select(UserRoleGrant))).all() == []
    code, out, err = await run("--apply")
    assert code != 0
    assert "apply disabled" in err
    assert "APPLIED" not in out
    async with db() as session:
        assert (await session.scalars(select(UserRoleGrant))).all() == []
        assert (await session.scalars(select(AuditLog))).all() == []


async def test_fixture_uses_only_its_own_schema(db):
    async with db() as session:
        assert await session.scalar(text("SELECT current_schema()")) == db.synthetic_schema
        assert await session.scalar(text("SELECT current_schemas(false)")) == [db.synthetic_schema]
        assert not await session.scalar(
            text("SELECT has_schema_privilege(current_user, 'public', 'CREATE')")
        )
        assert (
            await session.scalar(
                text(
                    "SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public' AND table_name IN ('users', 'user_role_grants', 'audit_logs')"
                )
            )
            == 0
        )
