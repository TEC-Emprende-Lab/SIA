"""US-PRO-004 / US-PM-003: authorized, traceable sources and common chat rules."""

import asyncio
import os
import runpy
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi import Header
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event, func, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.db.session import get_db
from app.main import create_app
from app.models.audit import AuditLog
from app.models.comunicacion import Alert, Channel, Mention, Message, Notification
from app.models.expediente import (
    Entrepreneurship,
    EntrepreneurshipAssignment,
    ProgramCycle,
    ProgramCycleAssignment,
    ProgramEnrollment,
)
from app.models.user import User
from app.modules.comunicacion import service
from app.security.deps import get_current_user


def migrate(connection, direction):
    files = sorted((Path(__file__).resolve().parents[1] / "alembic/versions").glob("*.py"))
    if direction == "downgrade":
        files.reverse()
    with Operations.context(MigrationContext.configure(connection)):
        for file in files:
            runpy.run_path(str(file))[direction]()


@pytest.fixture
async def communication(isolated_migration_engine):
    url = os.getenv("COMUNICACION_TEST_DATABASE_URL", "sqlite+aiosqlite:///:memory:")
    engine = await isolated_migration_engine(url)
    if url.startswith("sqlite"):

        @event.listens_for(engine.sync_engine, "connect")
        def foreign_keys(connection, _record):
            connection.execute("PRAGMA foreign_keys=ON")

    async with engine.begin() as conn:
        await conn.run_sync(migrate, "upgrade")
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with sessions() as db:
        for uid, role in [
            ("coord", "Coordinadora"),
            ("manager", "Gestor"),
            ("founder", "Emprendedor"),
            ("scoped", "Gestor"),
            ("member", "Emprendedor"),
            ("outside", "Gestor"),
            ("wrong", "Emprendedor"),
        ]:
            db.add(User(id=uid, email=f"{uid}@test.example", role=role))
        db.add_all([Entrepreneurship(id="e1", name="Uno"), Entrepreneurship(id="e2", name="Dos")])
        await db.flush()
        for pid, eid, program in [
            ("p1", "e1", "Prototipado"),
            ("p2", "e2", "Prototipado"),
            ("p3", "e1", "Puesta en marcha"),
        ]:
            db.add(ProgramEnrollment(id=pid, entrepreneurship_id=eid, program=program))
        await db.flush()
        for cid, pid in [("c1", "p1"), ("c2", "p1"), ("c3", "p2"), ("c4", "p3")]:
            db.add(ProgramCycle(id=cid, enrollment_id=pid, name=cid))
        await db.flush()
        for uid, role in [("manager", "Gestor"), ("founder", "Emprendedor")]:
            db.add(EntrepreneurshipAssignment(entrepreneurship_id="e1", user_id=uid, role=role))
        db.add(
            EntrepreneurshipAssignment(
                entrepreneurship_id="e1", user_id="member", role="Emprendedor"
            )
        )
        for uid, role in [("scoped", "Gestor"), ("member", "Emprendedor"), ("wrong", "Gestor")]:
            db.add(ProgramCycleAssignment(program_cycle_id="c1", user_id=uid, role=role))
        await db.commit()
    app = create_app()

    async def database():
        async with sessions() as db:
            yield db

    async def actor(x_actor: str = Header(default="manager")):
        async with sessions() as db:
            return await db.get(User, x_actor)

    app.dependency_overrides[get_db] = database
    app.dependency_overrides[get_current_user] = actor
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client, sessions


def headers(actor):
    return {"x-actor": actor}


async def new_meeting(client, cycle="c1", actor="manager"):
    result = await client.post(
        f"/cycles/{cycle}/meetings",
        headers=headers(actor),
        json={
            "title": "Revisión",
            "scheduled_at": "2026-09-16T10:00:00Z",
            "participants": ["Ana", "Invitado externo"],
            "reference_url": "https://meet.google.com/example",
        },
    )
    assert result.status_code == 201, result.text
    return f"/cycles/{cycle}/meetings/{result.json()['id']}"


async def new_channel(client, cycle="c1"):
    result = await client.get("/channels?entrepreneurship_id=e1")
    assert result.status_code == 200, result.text
    kind = "finanzas" if cycle is None else "gestion_proyecto"
    channel = next(item for item in result.json() if item["kind"] == kind)
    return f"/channels/{channel['id']}"


async def test_standard_shared_channels_are_seeded_once(communication):
    client, _ = communication
    first = await client.get("/channels?entrepreneurship_id=e1")
    second = await client.get("/channels?entrepreneurship_id=e1")
    assert first.status_code == second.status_code == 200
    assert sorted((item["kind"], item["name"], item["cycle_id"]) for item in first.json()) == [
        ("finanzas", "Finanzas", None),
        ("gestion_proyecto", "Gestión de proyecto", None),
        ("reuniones", "Reuniones", None),
    ]
    assert [item["id"] for item in first.json()] == [item["id"] for item in second.json()]
    rejected = await client.post(
        "/channels", json={"entrepreneurship_id": "e1", "name": "Consultas"}
    )
    assert rejected.status_code == 422


@pytest.mark.skipif(
    not os.getenv("COMUNICACION_TEST_DATABASE_URL", "").startswith("postgresql"),
    reason="Requires PostgreSQL row locks",
)
async def test_reciprocal_mentions_with_authenticated_transactions(communication):
    from app.schemas.comunicacion import MessageCreate
    from app.security.deps import _request_user

    client, sessions = communication
    channel_a = (await new_channel(client)).split("/")[-1]
    channel_b = (await new_channel(client, None)).split("/")[-1]
    ready = asyncio.Event()
    arrived = 0

    async def send(actor_id, recipient_id, channel_id):
        nonlocal arrived
        async with sessions() as db:
            actor = await _request_user(db, await db.get(User, actor_id), None)
            arrived += 1
            if arrived == 2:
                ready.set()
            await asyncio.wait_for(ready.wait(), 5)
            return await service.create_message(
                db, actor, channel_id,
                MessageCreate(content="reciprocal", mentioned_user_ids=[recipient_id]),
            )

    await asyncio.wait_for(asyncio.gather(
        send("manager", "founder", channel_a),
        send("founder", "manager", channel_b),
    ), 15)
    async with sessions() as db:
        assert await db.scalar(select(func.count()).select_from(Message)) == 2
        assert await db.scalar(select(func.count()).select_from(Notification)) == 2


@pytest.mark.skipif(
    not os.getenv("COMUNICACION_TEST_DATABASE_URL", "").startswith("postgresql"),
    reason="Requires PostgreSQL transaction locks",
)
async def test_auth_grant_revocation_waits_and_then_denies(communication):
    from fastapi import HTTPException

    from app.models.user_role_grant import UserRoleGrant
    from app.security.deps import _request_user

    _, sessions = communication
    async with sessions() as db:
        db.add(UserRoleGrant(id="test-grant", user_id="manager", role="Coordinadora"))
        await db.commit()
    async with sessions() as authorized, sessions() as revoker:
        actor = await _request_user(authorized, await authorized.get(User, "manager"), "Coordinadora")
        assert actor.role == "Coordinadora"
        started = asyncio.Event()

        async def revoke():
            started.set()
            await revoker.execute(text(
                "UPDATE user_role_grants SET revoked_at = CURRENT_TIMESTAMP WHERE id = 'test-grant'"
            ))
            await revoker.commit()

        task = asyncio.create_task(revoke())
        await started.wait()
        await asyncio.sleep(0.2)
        assert not task.done()
        await authorized.commit()
        await asyncio.wait_for(task, 5)
    async with sessions() as db:
        with pytest.raises(HTTPException) as error:
            await _request_user(db, await db.get(User, "manager"), "Coordinadora")
        assert error.value.status_code == 403


@pytest.mark.skipif(
    not os.getenv("COMUNICACION_TEST_DATABASE_URL", "").startswith("postgresql"),
    reason="Requires PostgreSQL transaction locks",
)
async def test_concurrent_alert_retries_are_idempotent(communication):
    _, sessions = communication
    ready = asyncio.Event()
    arrived = 0

    async def emit():
        nonlocal arrived
        async with sessions() as db:
            actor = await db.get(User, "manager")
            arrived += 1
            if arrived == 2:
                ready.set()
            await asyncio.wait_for(ready.wait(), 5)
            alert = await service.emit_alert(db, actor, "e1", None, "founder", "test", "test", "retry-key")
            await db.commit()
            return alert.id

    ids = await asyncio.wait_for(asyncio.gather(emit(), emit()), 10)
    assert ids[0] == ids[1]
    async with sessions() as db:
        assert await db.scalar(select(func.count()).select_from(Alert)) == 1
        assert await db.scalar(select(func.count()).select_from(Notification)) == 1


async def test_shared_channel_uniqueness_preserves_legacy_channels(communication):
    """US-COM-001: uniqueness applies to shared kinds, not historical free channels."""
    client, sessions = communication
    shared = (await client.get("/channels?entrepreneurship_id=e1")).json()
    async with sessions() as db:
        db.add_all(
            [
                Channel(
                    id="legacy-one", entrepreneurship_id="e1", name="Histórico", created_by="coord"
                ),
                Channel(
                    id="legacy-two", entrepreneurship_id="e1", name="Histórico", created_by="coord"
                ),
                Channel(
                    entrepreneurship_id="e2", kind="finanzas", name="Finanzas", created_by="coord"
                ),
            ]
        )
        await db.commit()
        with pytest.raises(IntegrityError):
            async with db.begin_nested():
                db.add(
                    Channel(
                        entrepreneurship_id="e1",
                        kind="finanzas",
                        name="Duplicado",
                        created_by="coord",
                    )
                )
                await db.flush()
    visible = (await client.get("/channels?entrepreneurship_id=e1")).json()
    assert {row["id"] for row in visible} == {row["id"] for row in shared} | {
        "legacy-one",
        "legacy-two",
    }


@pytest.mark.skipif(
    not os.getenv("COMUNICACION_TEST_DATABASE_URL", "").startswith("postgresql"),
    reason="Requires independent PostgreSQL transactions and row locks",
)
@pytest.mark.parametrize("operations", [("get", "get"), ("post", "post"), ("get", "post")])
async def test_concurrent_shared_channels_reuse_same_rows(communication, monkeypatch, operations):
    """US-COM-001: simultaneous readers and creators never duplicate or fail."""
    client, sessions = communication
    original_scope = service.policy.scope
    ready = asyncio.Event()
    arrived = 0

    async def synchronized_scope(*args, **kwargs):
        nonlocal arrived
        await original_scope(*args, **kwargs)
        arrived += 1
        if arrived == len(operations):
            ready.set()
        await asyncio.wait_for(ready.wait(), timeout=5)

    monkeypatch.setattr(service.policy, "scope", synchronized_scope)

    async def request(operation):
        if operation == "get":
            response = await client.get("/channels?entrepreneurship_id=e1")
            assert response.status_code == 200, response.text
            return next(row["id"] for row in response.json() if row["kind"] == "finanzas")
        response = await client.post(
            "/channels", json={"entrepreneurship_id": "e1", "name": "Finanzas"}
        )
        assert response.status_code == 201, response.text
        return response.json()["id"]

    ids = await asyncio.wait_for(
        asyncio.gather(*(request(operation) for operation in operations)), timeout=15
    )
    assert len(set(ids)) == 1
    async with sessions() as db:
        channels = list(
            await db.scalars(select(Channel).where(Channel.entrepreneurship_id == "e1"))
        )
        assert len(channels) == (1 if operations == ("post", "post") else 3)
        assert len({row.kind for row in channels}) == len(channels)
        actions = list(
            await db.scalars(select(AuditLog.action).where(AuditLog.entity_type == "Channel"))
        )
        assert len(actions) == len(channels)


@pytest.mark.parametrize("cycle", ["c1", "c4"])
async def test_meetings_minutes_human_review_and_immutability(communication, cycle):
    client, sessions = communication
    path = await new_meeting(client, cycle)
    draft = await client.post(
        path + "/minutes/drafts", json={"transcript": "Ana acordó revisar el prototipo."}
    )
    assert draft.status_code == 201, draft.text
    data = draft.json()
    assert data["origin"] == "ia_borrador"
    assert data["source_transcript"] in data["content"]
    assert data["status"] == "borrador"
    minutes = path + "/minutes/" + data["id"]
    assert (await client.get(path + "/minutes", headers=headers("founder"))).json() == []
    approval = {
        "expected_revision": 1,
        "observation": "Texto contrastado con fuente",
        "human_reviewed": True,
    }
    assert (
        await client.post(minutes + "/approval", json=approval, headers=headers("founder"))
    ).status_code == 403
    assert (
        await client.post(minutes + "/approval", json={**approval, "human_reviewed": False})
    ).status_code == 422
    approved = await client.post(minutes + "/approval", json=approval)
    assert approved.status_code == 200, approved.text
    assert approved.json()["reviewed_by"] == "manager"
    assert len((await client.get(path + "/minutes", headers=headers("founder"))).json()) == 1
    assert (
        await client.put(
            minutes, json={"expected_revision": 2, "observation": "cambio", "content": "Otro texto"}
        )
    ).status_code == 409
    assert (
        await client.post(minutes + "/approval", json={**approval, "expected_revision": 2})
    ).status_code == 409
    async with sessions() as db:
        with pytest.raises(DBAPIError):
            await db.execute(
                text("UPDATE meeting_minutes SET content = :content WHERE id = :id"),
                {"content": "Alterado", "id": data["id"]},
            )
        await db.rollback()
        log = await db.scalar(select(AuditLog).where(AuditLog.action == "minutes.approved"))
        assert log.actor_id == "manager" and log.created_at
        assert log.after["observation"] == approval["observation"]


@pytest.mark.parametrize("actor", ["outside", "wrong"])
async def test_unauthorized_roles_and_scopes(communication, actor):
    client, _ = communication
    assert (await client.get("/cycles/c1/meetings", headers=headers(actor))).status_code == 403
    assert (
        await client.get("/channels?entrepreneurship_id=e1&cycle_id=c1", headers=headers(actor))
    ).status_code == 403


async def test_exact_cycle_shared_scope_and_cross_links(communication):
    client, _ = communication
    path = await new_meeting(client, actor="scoped")
    assert (await client.get("/cycles/c2/meetings", headers=headers("scoped"))).status_code == 403
    assert (await client.get(path.replace("/c1/", "/c2/"))).status_code == 404
    assert (
        await client.get("/channels?entrepreneurship_id=e1", headers=headers("scoped"))
    ).status_code == 403
    assert (
        await client.post(
            "/channels",
            headers=headers("scoped"),
            json={"entrepreneurship_id": "e1", "name": "shared"},
        )
    ).status_code == 403
    assert (
        await client.post(
            "/channels",
            headers=headers("coord"),
            json={"entrepreneurship_id": "e2", "cycle_id": "c1", "name": "cruce"},
        )
    ).status_code == 404
    shared = await new_channel(client, None)
    assert (await client.get(shared + "/messages", headers=headers("founder"))).status_code == 200
    assert (await client.get(shared + "/messages", headers=headers("member"))).status_code == 200
    assert (
        await client.post(
            "/cycles/c1/meetings",
            headers=headers("founder"),
            json={"title": "x", "scheduled_at": "2026-09-16T10:00:00Z", "participants": []},
        )
    ).status_code == 403


async def test_agreements_responsibility_and_revision(communication):
    client, _ = communication
    path = await new_meeting(client)
    data = {
        "description": "Validar prototipo",
        "responsible_id": "member",
        "due_date": "2026-10-01",
        "next_steps": "Recoger evidencia",
    }
    assert (
        await client.post(path + "/agreements", json={**data, "responsible_id": "outside"})
    ).status_code == 422
    created = await client.post(path + "/agreements", json=data)
    assert created.status_code == 201, created.text
    url = path + "/agreements/" + created.json()["id"]
    update = {
        **data,
        "description": "Validar con usuarios",
        "expected_revision": 1,
        "observation": "Precisión",
    }
    assert (await client.put(url, json=update)).status_code == 200
    assert (await client.put(url, json=update)).status_code == 409
    other = await new_meeting(client, "c2")
    assert (
        await client.put(
            other + "/agreements/" + created.json()["id"], json={**update, "expected_revision": 2}
        )
    ).status_code == 404


async def test_messages_mentions_receipts_notifications_and_history(communication):
    client, sessions = communication
    channel = await new_channel(client)
    bad = await client.post(
        channel + "/messages", json={"content": "Hola", "mentioned_user_ids": ["outside"]}
    )
    assert bad.status_code == 422
    assert (await client.get(channel + "/messages")).json() == []
    created = await client.post(
        channel + "/messages",
        json={"content": "Hola Ana", "mentioned_user_ids": ["member", "member"]},
    )
    assert created.status_code == 201, created.text
    data = created.json()
    assert data["mentioned_user_ids"] == ["member"]
    assert (await client.get(channel + "/unread", headers=headers("member"))).json()["count"] == 1
    alerts = (await client.get("/alerts", headers=headers("member"))).json()
    assert len(alerts) == 1 and alerts[0]["cycle_id"] is None
    assert (await client.get("/alerts")).json() == []
    notifications = (await client.get("/notifications", headers=headers("member"))).json()
    notification_path = "/notifications/" + notifications[0]["id"] + "/read"
    assert (await client.put(notification_path)).status_code == 404
    assert (await client.put(notification_path, headers=headers("member"))).status_code == 200
    assert (await client.put(notification_path, headers=headers("member"))).status_code == 200
    receipt = await client.put(
        channel + "/read-receipt",
        headers=headers("member"),
        json={"last_read_message_id": data["id"]},
    )
    assert receipt.status_code == 200, receipt.text
    assert (await client.get(channel + "/unread", headers=headers("member"))).json()["count"] == 0
    revision = {"expected_revision": 1, "observation": "Corrección", "content": "Hola de nuevo"}
    message_path = channel + "/messages/" + data["id"]
    assert (
        await client.put(message_path, headers=headers("member"), json=revision)
    ).status_code == 403
    assert (await client.put(message_path, json=revision)).status_code == 200
    assert (await client.put(message_path, json=revision)).status_code == 409
    removed = await client.request(
        "DELETE", message_path, json={"expected_revision": 2, "observation": "Retirado por autor"}
    )
    assert removed.status_code == 200 and removed.json()["content"] is None
    assert (await client.get(channel + "/messages")).json()[0]["content"] is None
    async with sessions() as db:
        message = await db.get(Message, data["id"])
        assert message.content == "Hola de nuevo" and message.revoked_at
        assert await db.scalar(select(func.count()).select_from(Mention)) == 1
        log = await db.scalar(select(AuditLog).where(AuditLog.action == "message.revoked"))
        assert log.before["content"] == "Hola de nuevo" and log.actor_id == "manager"


async def test_receipts_are_monotonic_and_cannot_cross_channels(communication):
    client, _ = communication
    channel = await new_channel(client)
    other = await new_channel(client, None)
    first = (await client.post(channel + "/messages", json={"content": "Primero"})).json()
    second = (await client.post(channel + "/messages", json={"content": "Segundo"})).json()
    foreign = (await client.post(other + "/messages", json={"content": "Otro"})).json()
    mark = channel + "/read-receipt"
    assert (await client.put(mark, json={"last_read_message_id": foreign["id"]})).status_code == 404
    assert (await client.put(mark, json={"last_read_message_id": second["id"]})).status_code == 200
    result = await client.put(mark, json={"last_read_message_id": first["id"]})
    assert result.json()["last_read_message_id"] == second["id"]


async def test_revocation_hides_history_and_inbox_without_deletion(communication):
    client, sessions = communication
    actor, model = "founder", EntrepreneurshipAssignment
    channel = await new_channel(client)
    await client.post(
        channel + "/messages", json={"content": "Aviso", "mentioned_user_ids": [actor]}
    )
    notification = (await client.get("/notifications", headers=headers(actor))).json()[0]
    async with sessions() as db:
        assignment = await db.scalar(select(model).where(model.user_id == actor))
        assignment.revoked_at = datetime.now(UTC)
        await db.commit()
    assert (await client.get(channel + "/messages", headers=headers(actor))).status_code == 403
    assert (await client.get("/alerts", headers=headers(actor))).json() == []
    assert (await client.get("/notifications", headers=headers(actor))).json() == []
    assert (
        await client.put("/notifications/" + notification["id"] + "/read", headers=headers(actor))
    ).status_code == 403
    assert (
        await client.post(
            channel + "/messages", json={"content": "Aviso", "mentioned_user_ids": [actor]}
        )
    ).status_code == 422
    async with sessions() as db:
        assert await db.scalar(select(func.count()).select_from(Notification)) == 1
        db.add(
            EntrepreneurshipAssignment(entrepreneurship_id="e1", user_id=actor, role="Emprendedor")
        )
        await db.commit()
    assert len((await client.get("/alerts", headers=headers(actor))).json()) == 1


async def test_transaction_rollback_on_audit_failure(communication, monkeypatch):
    client, sessions = communication
    channel = await new_channel(client)

    async def fail(*args, **kwargs):
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr(service, "write_audit", fail)
    with pytest.raises(RuntimeError):
        await client.post(
            channel + "/messages", json={"content": "No guardar", "mentioned_user_ids": ["member"]}
        )
    async with sessions() as db:
        for model in [Message, Mention, Alert, Notification]:
            assert await db.scalar(select(func.count()).select_from(model)) == 0


async def test_migration_guards_and_historical_meetings(communication):
    client, sessions = communication
    path = await new_meeting(client)
    channel = await new_channel(client)
    minutes = (await client.post(path + "/minutes", json={"content": "Manual"})).json()
    result = await client.request(
        "DELETE", path, json={"expected_revision": 1, "observation": "Cancelada"}
    )
    assert result.status_code == 200 and result.json()["revoked_at"]
    assert (await client.get(path)).status_code == 200
    assert (await client.post(path + "/minutes", json={"content": "Nuevo"})).status_code == 409
    async with sessions() as db:
        for sql, params in [
            ("DELETE FROM meeting_minutes WHERE id=:id", {"id": minutes["id"]}),
            (
                "UPDATE channels SET cycle_id=:cycle WHERE id=:id",
                {"id": channel.rsplit("/", 1)[1], "cycle": "c3"},
            ),
        ]:
            with pytest.raises(DBAPIError):
                await db.execute(text(sql), params)
            await db.rollback()
        db.add(
            Channel(entrepreneurship_id="e2", cycle_id="c1", name="Inválido", created_by="coord")
        )
        with pytest.raises(DBAPIError):
            await db.flush()
        await db.rollback()


async def test_pagination_and_untrusted_fields(communication):
    client, _ = communication
    channel = await new_channel(client)
    assert (
        await client.post(channel + "/messages", json={"content": " ", "created_by": "coord"})
    ).status_code == 422
    for value in ["a", "b", "c"]:
        assert (
            await client.post(channel + "/messages", json={"content": value})
        ).status_code == 201
    result = await client.get(channel + "/messages?offset=1&limit=1")
    assert [row["content"] for row in result.json()] == ["b"]
    assert (await client.get(channel + "/messages?limit=101")).status_code == 422


async def test_real_router_requires_authentication():
    async with AsyncClient(
        transport=ASGITransport(app=create_app()), base_url="http://test"
    ) as client:
        for path in [
            "/cycles/c1/meetings",
            "/channels?entrepreneurship_id=e1",
            "/alerts",
            "/notifications",
        ]:
            assert (await client.get(path)).status_code == 401


@pytest.mark.skipif(
    not os.getenv("COMUNICACION_TEST_DATABASE_URL", "").startswith("postgresql"),
    reason="Requires disposable PostgreSQL",
)
async def test_concurrent_approval_and_edit(communication):
    client, _ = communication
    path = await new_meeting(client)
    minutes = (await client.post(path + "/minutes", json={"content": "Original"})).json()
    url = path + "/minutes/" + minutes["id"]
    results = await asyncio.gather(
        client.post(
            url + "/approval",
            json={"expected_revision": 1, "observation": "Revisado", "human_reviewed": True},
        ),
        client.put(
            url, json={"expected_revision": 1, "observation": "Editado", "content": "Cambio"}
        ),
    )
    assert sorted(result.status_code for result in results) == [200, 409]
