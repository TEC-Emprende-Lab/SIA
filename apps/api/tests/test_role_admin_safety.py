from dataclasses import asdict
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.role_admin import Request, execute


def test_os_attribution_uses_effective_uid_not_environment(monkeypatch):
    import os
    import pwd

    import app.role_admin as role_admin

    monkeypatch.setenv("USER", "spoofed-user")
    attribution = role_admin.os_attribution()
    assert attribution["effective_uid"] == os.geteuid()
    assert attribution["os_user"] == pwd.getpwuid(os.geteuid()).pw_name



def test_cli_rejects_apply_before_loading_database_url(monkeypatch, capsys):
    import sys

    from app.role_admin import main

    monkeypatch.delenv("SIA_ROLE_ADMIN_DATABASE_URL", raising=False)
    monkeypatch.setattr(sys, "argv", ["role_admin", "grant", "--user-id", "u1", "--identity", "id", "--confirm-identity", "id", "--role", "Gestor", "--confirm-role", "Gestor", "--operator", "claimed", "--change-id", "c1", "--expected-db", "sia", "--apply"])
    with pytest.raises(SystemExit):
        main()
    assert "destination identity" in capsys.readouterr().err


@pytest.mark.asyncio
async def test_apply_fails_closed_before_connecting():
    def forbidden_factory():
        pytest.fail("apply must not connect without verified destination identity")

    request = Request("grant", "u1", "identity", "Gestor", "operator", "change")
    with pytest.raises(ValueError, match="destination identity"):
        await execute(forbidden_factory, request, "sia", apply=True)


@pytest.mark.asyncio
async def test_replay_reads_current_grant_instead_of_claiming_it_is_applied():
    request = Request("grant", "u1", "identity", "Gestor", "operator", "change")
    prior = SimpleNamespace(after={"request": asdict(request), "result": "granted"})
    session = MagicMock()
    session.bind.dialect.name = "postgresql"
    session.scalar = AsyncMock(return_value="sia")
    session.execute = AsyncMock()
    rows = [MagicMock(), MagicMock(), MagicMock()]
    rows[0].all.return_value = [prior]
    rows[1].one_or_none.return_value = SimpleNamespace(id="u1", clerk_user_id="identity", role="Emprendedor")
    rows[2].one_or_none.return_value = None
    session.scalars = AsyncMock(side_effect=rows)
    factory = MagicMock()
    factory.return_value.__aenter__.return_value = session
    result = await execute(factory, request, "sia")
    assert "replay" in result.lower()
    assert "granted" in result
    assert "inactive" in result
    assert session.scalars.await_count == 3
