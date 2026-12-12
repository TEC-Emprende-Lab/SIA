from datetime import UTC, datetime

from httpx import ASGITransport, AsyncClient
from sqlalchemy import event

from app.core.config import settings
from app.db.session import get_db
from app.main import app
from app.models.user import User
from app.models.user_role_grant import UserRoleGrant
from app.security.clerk import create_test_token


async def test_users_returns_authorized_roles_in_bounded_queries(db, monkeypatch):
    monkeypatch.setattr(settings, "environment", "test")
    monkeypatch.setattr(settings, "clerk_secret_key", "contract-test-secret-at-least-32-bytes")
    monkeypatch.setattr(settings, "clerk_issuer", "contract-issuer")
    monkeypatch.setattr(settings, "clerk_audience", "contract-audience")
    created = datetime(2024, 1, 1, tzinfo=UTC)
    coordinator = User(
        id="a",
        clerk_user_id="coord",
        email="coord@example.org",
        role="Coordinadora",
        created_at=created,
    )
    target = User(
        id="b",
        clerk_user_id="target",
        email="target@example.org",
        role="Gestor",
        created_at=created,
    )
    legacy = User(
        id="c",
        clerk_user_id="legacy",
        email="legacy@example.org",
        role="Emprendedor",
        created_at=created,
    )
    db.add_all([legacy, target, coordinator])
    await db.flush()
    db.add_all(
        [
            UserRoleGrant(user_id="b", role="Coordinadora"),
            UserRoleGrant(user_id="b", role="Gestor"),
            UserRoleGrant(user_id="b", role="Emprendedor", revoked_at=created),
        ]
    )
    await db.commit()

    async def override_db():
        yield db

    app.dependency_overrides[get_db] = override_db
    statements = []

    def count_selects(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith("SELECT"):
            statements.append(statement)

    event.listen(db.bind.sync_engine, "before_cursor_execute", count_selects)
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            headers = {"Authorization": f"Bearer {create_test_token('coord', coordinator.email)}"}
            response = await client.get("/users", headers=headers)
            assert response.status_code == 200
            assert len(statements) <= 5
            users = response.json()
            assert {user["id"]: user["available_roles"] for user in users} == {
                "a": ["Coordinadora"],
                "b": ["Coordinadora", "Gestor"],
                "c": ["Emprendedor"],
            }
            assert [user["id"] for user in users] == ["a", "b", "c"]
            me = await client.get("/users/me", headers=headers)
            assert me.status_code == 200
            assert me.json()["available_roles"] == ["Coordinadora"]
            denied = await client.get(
                "/users",
                headers={"Authorization": f"Bearer {create_test_token('target', target.email)}"},
            )
            assert denied.status_code == 403
    finally:
        event.remove(db.bind.sync_engine, "before_cursor_execute", count_selects)
        app.dependency_overrides.pop(get_db, None)
