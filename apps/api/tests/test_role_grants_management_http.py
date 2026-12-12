"""Role-grant administration is deliberately not exposed over HTTP."""

from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.core.config import settings
from app.db.session import get_db
from app.main import app
from app.models.audit import AuditLog
from app.models.user import User
from app.models.user_role_grant import UserRoleGrant
from app.security.clerk import create_test_token


async def test_coordinator_cannot_manage_role_grants_over_http(db, monkeypatch):
    monkeypatch.setattr(settings, "environment", "test")
    monkeypatch.setattr(settings, "clerk_secret_key", "contract-test-secret-at-least-32-bytes")
    monkeypatch.setattr(settings, "clerk_issuer", "contract-issuer")
    monkeypatch.setattr(settings, "clerk_audience", "contract-audience")
    coordinator = User(id="coord", clerk_user_id="coord", email="coord@example.org", role="Coordinadora")
    target = User(id="target", clerk_user_id="target", email="target@example.org", role="Gestor")
    existing = User(id="existing", clerk_user_id="existing", email="existing@example.org", role="Gestor")
    db.add_all([coordinator, target, existing])
    await db.flush()
    db.add(UserRoleGrant(id="existing-grant", user_id="existing", role="Emprendedor"))
    await db.commit()

    async def override_db():
        yield db

    app.dependency_overrides[get_db] = override_db
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            headers = {"Authorization": f"Bearer {create_test_token('coord', coordinator.email)}"}
            path = "/users/target/role-grants/Emprendedor"
            for method in ("PUT", "POST", "DELETE"):
                response = await client.request(method, path, headers=headers)
                assert response.status_code in (404, 405)
            response = await client.delete("/users/existing/role-grants/Emprendedor", headers=headers)
            assert response.status_code in (404, 405)
        grants = (await db.execute(select(UserRoleGrant))).scalars().all()
        assert len(grants) == 1
        assert grants[0].id == "existing-grant" and grants[0].revoked_at is None
        assert (await db.execute(select(AuditLog))).scalars().all() == []
        assert (await db.get(User, "target")).role == "Gestor"
    finally:
        app.dependency_overrides.pop(get_db, None)
