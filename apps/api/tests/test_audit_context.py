import asyncio

import pytest
from httpx import ASGITransport, AsyncClient

from app.audit.context import audit_identity
from app.audit.service import write_audit
from app.core.request_log import RequestLogMiddleware


async def test_audit_records_verified_role_without_mutating_payload(db):
    from app.audit.context import audit_identity

    payload = {"name": "unchanged"}
    token = audit_identity.set(("actor-1", "Gestor", "grant-1"))
    try:
        entry = await write_audit(db, "actor-1", "test", "Item", "1", after=payload)
    finally:
        audit_identity.reset(token)
    assert payload == {"name": "unchanged"}
    assert entry.actor_id == "actor-1"
    assert entry.after == {
        "name": "unchanged",
        "_audit_context": {"active_role": "Gestor", "grant_id": "grant-1"},
    }


async def test_rejects_forged_actor_and_reserved_metadata(db):
    token = audit_identity.set(("real", "Gestor", None))
    try:
        with pytest.raises(ValueError, match="actor"):
            await write_audit(db, "other", "test", "Item", "1")
        with pytest.raises(ValueError, match="reserved"):
            await write_audit(db, "real", "test", "Item", "1", after={"_audit_context": {}})
    finally:
        audit_identity.reset(token)


async def test_middleware_isolates_concurrent_requests_and_restores_context():
    ready = asyncio.Event()
    count = 0
    seen = {}

    async def endpoint(scope, receive, send):
        nonlocal count
        name = scope["path"][1:]
        assert audit_identity.get() is None
        audit_identity.set((name, name, None))
        count += 1
        if count == 2:
            ready.set()
        await ready.wait()
        seen[name] = audit_identity.get()
        await send({"type": "http.response.start", "status": 204, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    token = audit_identity.set(("outer", "outer", None))
    try:
        async with AsyncClient(
            transport=ASGITransport(app=RequestLogMiddleware(endpoint)), base_url="http://test"
        ) as client:
            await asyncio.gather(client.get("/one"), client.get("/two"))
        assert seen == {"one": ("one", "one", None), "two": ("two", "two", None)}
        assert audit_identity.get() == ("outer", "outer", None)
    finally:
        audit_identity.reset(token)


async def test_middleware_restores_context_on_exception():
    async def endpoint(scope, receive, send):
        assert audit_identity.get() is None
        audit_identity.set(("inner", "Gestor", None))
        raise RuntimeError("failure")

    token = audit_identity.set(("outer", "Gestor", None))
    try:
        async with AsyncClient(
            transport=ASGITransport(app=RequestLogMiddleware(endpoint)), base_url="http://test"
        ) as client:
            with pytest.raises(RuntimeError, match="failure"):
                await client.get("/")
        assert audit_identity.get() == ("outer", "Gestor", None)
    finally:
        audit_identity.reset(token)
