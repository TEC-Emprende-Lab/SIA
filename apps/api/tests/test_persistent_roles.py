from httpx import ASGITransport, AsyncClient

from app.core.config import settings
from app.db.session import get_db
from app.main import app
from app.models.user import User
from app.security.clerk import create_test_token


async def test_legacy_user_has_default_available_role(db, monkeypatch):
    monkeypatch.setattr(settings, "environment", "test")
    monkeypatch.setattr(settings, "clerk_secret_key", "contract-test-secret-at-least-32-bytes")
    monkeypatch.setattr(settings, "clerk_issuer", "contract-issuer")
    monkeypatch.setattr(settings, "clerk_audience", "contract-audience")
    user = User(clerk_user_id="legacy-role", email="legacy-role@example.org", role="Gestor")
    db.add(user)
    await db.commit()

    async def override_db():
        yield db

    app.dependency_overrides[get_db] = override_db
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.get(
                "/users/me",
                headers={
                    "Authorization": f"Bearer {create_test_token(user.clerk_user_id, user.email)}"
                },
            )
        assert response.status_code == 200
        assert response.json()["role"] == "Gestor"
        assert response.json()["available_roles"] == ["Gestor"]
    finally:
        app.dependency_overrides.pop(get_db, None)


async def test_granted_role_selection_and_revocation(db, monkeypatch):
    from sqlalchemy import text

    monkeypatch.setattr(settings, "environment", "test")
    monkeypatch.setattr(settings, "clerk_secret_key", "contract-test-secret-at-least-32-bytes")
    monkeypatch.setattr(settings, "clerk_issuer", "contract-issuer")
    monkeypatch.setattr(settings, "clerk_audience", "contract-audience")
    user = User(clerk_user_id="granted-role", email="granted-role@example.org", role="Gestor")
    db.add(user)
    await db.flush()
    await db.execute(
        text(
            "INSERT INTO user_role_grants (id, user_id, role, created_at) VALUES ('grant-1', :uid, 'Coordinadora', CURRENT_TIMESTAMP)"
        ),
        {"uid": user.id},
    )
    await db.commit()

    async def override_db():
        yield db

    app.dependency_overrides[get_db] = override_db
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            headers = {
                "Authorization": f"Bearer {create_test_token(user.clerk_user_id, user.email)}",
                "X-SIA-Active-Role": "Coordinadora",
            }
            response = await client.get("/users/me", headers=headers)
            assert response.status_code == 200
            assert response.json()["role"] == "Coordinadora"
            assert set(response.json()["available_roles"]) == {"Gestor", "Coordinadora"}
            assert user.role == "Gestor"
            assert (await client.get("/users", headers=headers)).status_code == 200
            default_headers = {"Authorization": headers["Authorization"]}
            assert (await client.get("/users", headers=default_headers)).status_code == 403
            default = await client.get("/users/me", headers=default_headers)
            assert default.json()["role"] == "Gestor"
            assert (
                await client.get("/users/me", headers={**headers, "X-SIA-Active-Role": "Admin"})
            ).status_code == 403
            assert (
                await client.get("/users/me", headers={**headers, "X-SIA-Active-Role": ""})
            ).status_code == 403
            bad_token = create_test_token(
                user.clerk_user_id, user.email, secret="wrong-secret-at-least-32-bytes-long"
            )
            assert (
                await client.get(
                    "/users/me", headers={**headers, "Authorization": f"Bearer {bad_token}"}
                )
            ).status_code == 401
            expired = create_test_token(user.clerk_user_id, user.email, exp_seconds=-1000)
            assert (
                await client.get(
                    "/users/me", headers={**headers, "Authorization": f"Bearer {expired}"}
                )
            ).status_code == 401
            await db.execute(
                text(
                    "UPDATE user_role_grants SET revoked_at = CURRENT_TIMESTAMP WHERE id = 'grant-1'"
                )
            )
            await db.commit()
            assert (await client.get("/users/me", headers=headers)).status_code == 403
    finally:
        app.dependency_overrides.pop(get_db, None)
