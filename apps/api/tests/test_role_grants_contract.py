"""Security contract for per-request role selection (no real external services)."""

from httpx import ASGITransport, AsyncClient

from app.core.config import settings
from app.db.session import get_db
from app.main import app
from app.models.user import User
from app.security.clerk import create_test_token


async def test_ungranted_role_header_is_rejected(db, monkeypatch):
    monkeypatch.setattr(settings, "environment", "test")
    monkeypatch.setattr(settings, "clerk_secret_key", "contract-test-secret-at-least-32-bytes")
    monkeypatch.setattr(settings, "clerk_issuer", "contract-issuer")
    monkeypatch.setattr(settings, "clerk_audience", "contract-audience")
    user = User(clerk_user_id="role-contract", email="role-contract@example.org", role="Gestor")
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
                    "Authorization": f"Bearer {create_test_token(user.clerk_user_id, user.email)}",
                    "X-SIA-Active-Role": "Coordinadora",
                },
            )
        assert response.status_code == 403
    finally:
        app.dependency_overrides.pop(get_db, None)
