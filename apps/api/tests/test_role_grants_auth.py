from httpx import ASGITransport, AsyncClient

from app.main import app


async def test_role_header_does_not_bypass_authentication():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/users/me", headers={"X-SIA-Active-Role": "Gestor"})
    assert response.status_code == 401
