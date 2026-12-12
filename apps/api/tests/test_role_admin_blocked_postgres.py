"""Fail-closed integration checks against the isolated PostgreSQL harness only."""
import asyncio
import os
import sys

import pytest
from sqlalchemy import select
from test_role_admin_postgres import db, synthetic_postgres  # noqa: F401

from app.models.audit import AuditLog
from app.models.user_role_grant import UserRoleGrant
from app.role_admin import Request, execute


async def test_apply_blocked_without_writing_to_synthetic_postgres(db):  # noqa: F811
    request = Request("grant", "u1", "identity", "Coordinadora", "operator", "block-test")
    assert await execute(db, request, "sia_role_admin_test") == "granted"
    with pytest.raises(ValueError, match="apply disabled"):
        await execute(db, request, "sia_role_admin_test", apply=True)
    args = [sys.executable, "-m", "app.role_admin", "grant", "--user-id", "u1",
            "--identity", "identity", "--confirm-identity", "identity", "--role",
            "Coordinadora", "--confirm-role", "Coordinadora", "--operator", "operator",
            "--change-id", "block-test", "--expected-db", "sia_role_admin_test", "--apply"]
    process = await asyncio.create_subprocess_exec(
        *args, env={**os.environ, "SIA_ROLE_ADMIN_DATABASE_URL": db.synthetic_url},
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    out, err = await process.communicate()
    assert process.returncode != 0 and b"apply disabled" in err and b"APPLIED" not in out
    async with db() as session:
        assert (await session.scalars(select(UserRoleGrant))).all() == []
        assert (await session.scalars(select(AuditLog))).all() == []
