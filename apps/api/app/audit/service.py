from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.context import audit_identity
from app.models.audit import AuditLog


async def write_audit(
    db: AsyncSession,
    actor_id: str | None,
    action: str,
    entity_type: str,
    entity_id: str,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
) -> AuditLog:
    identity = audit_identity.get()
    if identity is not None:
        authenticated_actor, role, grant_id = identity
        if actor_id != authenticated_actor:
            raise ValueError("audit actor does not match authenticated actor")
        if after is not None and "_audit_context" in after:
            raise ValueError("reserved audit context key")
        context: dict[str, Any] = {"active_role": role}
        if grant_id is not None:
            context["grant_id"] = grant_id
        after = {**(after or {}), "_audit_context": context}
    entry = AuditLog(
        actor_id=actor_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        before=before,
        after=after,
    )
    db.add(entry)
    await db.flush()
    return entry
