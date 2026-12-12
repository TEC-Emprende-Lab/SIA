from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.core.config import settings
from app.db.session import get_db
from app.main import app
from app.models.audit import AuditLog
from app.models.user import User
from app.security.clerk import create_test_token


async def test_default_role_audited_on_invitation_mutation(db, monkeypatch):
    monkeypatch.setattr(settings, "environment", "test")
    monkeypatch.setattr(settings, "clerk_secret_key", "contract-test-secret-at-least-32-bytes")
    monkeypatch.setattr(settings, "clerk_issuer", "contract-issuer")
    monkeypatch.setattr(settings, "clerk_audience", "contract-audience")
    user = User(
        clerk_user_id="audit-default", email="audit-default@example.org", role="Coordinadora"
    )
    db.add(user)
    await db.commit()

    async def override_db():
        yield db

    app.dependency_overrides[get_db] = override_db
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.post(
                "/invitations",
                headers={
                    "Authorization": f"Bearer {create_test_token(user.clerk_user_id, user.email)}"
                },
                json={"email": "new@example.org", "role": "Gestor"},
            )
        assert response.status_code == 201
        entry = await db.scalar(select(AuditLog).where(AuditLog.action == "invitation.create"))
        assert entry.actor_id == user.id
        assert entry.after["_audit_context"] == {"active_role": "Coordinadora"}
    finally:
        app.dependency_overrides.pop(get_db, None)


async def test_grant_revocation_and_precise_audit(db, monkeypatch):
    from datetime import UTC, datetime

    from app.models.user_role_grant import UserRoleGrant

    monkeypatch.setattr(settings, "environment", "test")
    monkeypatch.setattr(settings, "clerk_secret_key", "contract-test-secret-at-least-32-bytes")
    monkeypatch.setattr(settings, "clerk_issuer", "contract-issuer")
    monkeypatch.setattr(settings, "clerk_audience", "contract-audience")
    user = User(clerk_user_id="audit-grant", email="audit-grant@example.org", role="Gestor")
    db.add(user)
    await db.flush()
    old = UserRoleGrant(
        id="old-grant", user_id=user.id, role="Coordinadora", revoked_at=datetime.now(UTC)
    )
    grant = UserRoleGrant(id="active-grant", user_id=user.id, role="Coordinadora")
    db.add_all([old, grant])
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
            response = await client.post(
                "/invitations",
                headers=headers,
                json={"email": "granted@example.org", "role": "Gestor"},
            )
            assert response.status_code == 201
            entry = await db.scalar(
                select(AuditLog).where(AuditLog.entity_id == response.json()["id"])
            )
            assert entry.actor_id == user.id
            assert entry.after["_audit_context"] == {
                "active_role": "Coordinadora",
                "grant_id": "active-grant",
            }
            grant.revoked_at = datetime.now(UTC)
            await db.commit()
            denied = await client.post(
                "/invitations",
                headers=headers,
                json={"email": "denied@example.org", "role": "Gestor"},
            )
            assert denied.status_code == 403
            assert len((await db.scalars(select(AuditLog))).all()) == 1
    finally:
        app.dependency_overrides.pop(get_db, None)


async def test_invitation_acceptance_audits_new_authenticated_actor(db, monkeypatch):
    from datetime import UTC, datetime, timedelta

    from app.models.invitation import Invitation

    monkeypatch.setattr(settings, "environment", "test")
    monkeypatch.setattr(settings, "clerk_secret_key", "contract-test-secret-at-least-32-bytes")
    monkeypatch.setattr(settings, "clerk_issuer", "contract-issuer")
    monkeypatch.setattr(settings, "clerk_audience", "contract-audience")
    invitation = Invitation(
        email="accept@example.org",
        role="Gestor",
        token="accept-token",
        expires_at=datetime.now(UTC) + timedelta(days=1),
    )
    db.add(invitation)
    await db.commit()

    async def override_db():
        yield db

    app.dependency_overrides[get_db] = override_db
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            token = create_test_token("accepted-user", "accept@example.org")
            response = await client.get("/users/me", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 200
        entry = await db.scalar(select(AuditLog).where(AuditLog.action == "invitation.accepted"))
        assert entry.actor_id == response.json()["id"]
        assert entry.after["_audit_context"] == {"active_role": "Gestor"}
    finally:
        app.dependency_overrides.pop(get_db, None)


async def test_concurrent_http_mutations_keep_authenticated_context_isolated(db, monkeypatch):
    import asyncio

    from sqlalchemy.ext.asyncio import async_sessionmaker

    from app.models.user_role_grant import UserRoleGrant

    session_factory = async_sessionmaker(db.bind, expire_on_commit=False)

    monkeypatch.setattr(settings, "environment", "test")
    monkeypatch.setattr(settings, "clerk_secret_key", "contract-test-secret-at-least-32-bytes")
    monkeypatch.setattr(settings, "clerk_issuer", "contract-issuer")
    monkeypatch.setattr(settings, "clerk_audience", "contract-audience")
    first = User(
        clerk_user_id="concurrent-a", email="concurrent-a@example.org", role="Coordinadora"
    )
    second = User(clerk_user_id="concurrent-b", email="concurrent-b@example.org", role="Gestor")
    db.add_all([first, second])
    await db.flush()
    db.add(UserRoleGrant(id="concurrent-grant", user_id=second.id, role="Coordinadora"))
    await db.commit()
    ready = asyncio.Event()
    count = 0

    async def synchronize(*args, **kwargs):
        nonlocal count
        count += 1
        if count == 2:
            ready.set()
        await asyncio.wait_for(ready.wait(), timeout=5)

    monkeypatch.setattr("app.modules.identity.routes.check_rate_limit", synchronize)

    async def override_db():
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_db
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:

            async def invite(user, role, email):
                headers = {
                    "Authorization": f"Bearer {create_test_token(user.clerk_user_id, user.email)}"
                }
                if role:
                    headers["X-SIA-Active-Role"] = role
                return await client.post(
                    "/invitations", headers=headers, json={"email": email, "role": "Gestor"}
                )

            a, b = await asyncio.gather(
                invite(first, None, "concurrent-new-a@example.org"),
                invite(second, "Coordinadora", "concurrent-new-b@example.org"),
            )
        assert (a.status_code, b.status_code) == (201, 201)
        entries = (
            await db.scalars(select(AuditLog).where(AuditLog.action == "invitation.create"))
        ).all()
        identities = {entry.actor_id: entry.after["_audit_context"] for entry in entries}
        assert identities == {
            first.id: {"active_role": "Coordinadora"},
            second.id: {"active_role": "Coordinadora", "grant_id": "concurrent-grant"},
        }
    finally:
        app.dependency_overrides.pop(get_db, None)
