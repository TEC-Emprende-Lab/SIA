from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Any, cast

from fastapi import Depends, Header, HTTPException
from jwt import PyJWTError
from jwt.exceptions import (
    ExpiredSignatureError,
    ImmatureSignatureError,
    InvalidAudienceError,
    InvalidIssuerError,
    InvalidSignatureError,
    MissingRequiredClaimError,
)
from pydantic import EmailStr, TypeAdapter, ValidationError
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.context import audit_identity
from app.audit.service import write_audit
from app.db.session import get_db
from app.models.invitation import Invitation
from app.models.user import VALID_ROLES, User
from app.models.user_role_grant import UserRoleGrant
from app.modules.identity.service import lock_invitation_email
from app.security.clerk import verify_clerk_token


def _email_verified_claim(value: object) -> bool:
    """Clerk may emit boolean true, status 'verified', or string 'true' from templates."""
    return value is True or value in {"verified", "true"}


@dataclass(frozen=True)
class RequestUser:
    """Request-local identity; never change the persistent User's role."""

    user: User
    role: str
    available_roles: tuple[str, ...]

    def __getattr__(self, name: str) -> Any:
        return getattr(self.user, name)


async def _request_user(db: AsyncSession, user: User, selected: str | None) -> User:
    # users.role is an independent, persistent legacy authority. A grant of the
    # same role does not make that authority revocable; update users.role itself.
    # FOR SHARE serializes role changes with requests using the legacy authority.
    user = (await db.execute(
        select(User).where(User.id == user.id).with_for_update(read=True)
        .execution_options(populate_existing=True)
    )).scalar_one()
    if user.role not in VALID_ROLES:
        raise HTTPException(status_code=403, detail="Rol de usuario inválido")
    grants = await db.execute(
        select(UserRoleGrant.role, UserRoleGrant.id).where(
            UserRoleGrant.user_id == user.id, UserRoleGrant.revoked_at.is_(None)
        )
    )
    grant_ids = {role: grant_id for role, grant_id in grants if role in VALID_ROLES}
    roles = {user.role, *grant_ids}
    if selected is not None and (selected not in VALID_ROLES or selected not in roles):
        raise HTTPException(status_code=403, detail="Rol no concedido")
    role = selected if selected is not None else user.role
    grant_id = None
    if role != user.role:
        # The lock and the protected mutation must use this same transaction.
        # A concurrent UPDATE/DELETE of the grant waits until commit/rollback;
        # if revocation got there first PostgreSQL rechecks revoked_at after wait.
        grant_id = await db.scalar(
            select(UserRoleGrant.id).where(
                UserRoleGrant.user_id == user.id,
                UserRoleGrant.role == role,
                UserRoleGrant.revoked_at.is_(None),
            ).with_for_update(read=True)
        )
        if grant_id is None:
            raise HTTPException(status_code=403, detail="Rol no concedido")
    audit_identity.set((user.id, role, grant_id))
    return cast(User, RequestUser(user, role, tuple(sorted(roles))))


async def get_current_user(
    authorization: Annotated[str | None, Header()] = None,
    db: AsyncSession = Depends(get_db),
    active_role: Annotated[str | None, Header(alias="X-SIA-Active-Role")] = None,
) -> User:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="No autenticado")
    token = authorization.removeprefix("Bearer ").strip()
    try:
        claims = verify_clerk_token(token)
    except MissingRequiredClaimError as exc:
        raise HTTPException(status_code=401, detail=f"Token inválido: falta {exc.claim}") from exc
    except InvalidAudienceError as exc:
        raise HTTPException(status_code=401, detail="Token inválido: audiencia") from exc
    except InvalidIssuerError as exc:
        raise HTTPException(status_code=401, detail="Token inválido: emisor") from exc
    except ExpiredSignatureError as exc:
        raise HTTPException(status_code=401, detail="Token inválido: expirado") from exc
    except ImmatureSignatureError as exc:
        raise HTTPException(status_code=401, detail="Token inválido: nbf") from exc
    except InvalidSignatureError as exc:
        raise HTTPException(status_code=401, detail="Token inválido: firma") from exc
    except (PyJWTError, ValueError) as exc:
        raise HTTPException(status_code=401, detail="Token inválido") from exc
    clerk_user_id = claims.get("sub")
    if not isinstance(clerk_user_id, str) or not clerk_user_id or len(clerk_user_id) > 128:
        raise HTTPException(status_code=401, detail="Token sin identidad")
    if not _email_verified_claim(claims.get("email_verified")):
        raise HTTPException(status_code=401, detail="Se requiere correo verificado")
    try:
        email = str(TypeAdapter(EmailStr).validate_python(claims.get("email"))).lower().strip()
    except ValidationError as exc:
        raise HTTPException(status_code=401, detail="Token sin correo válido") from exc
    result_user = await db.execute(select(User).where(User.clerk_user_id == clerk_user_id))
    user: User | None = result_user.scalar_one_or_none()
    if user:
        return await _request_user(db, user, active_role)
    await lock_invitation_email(db, email)
    result_email = await db.execute(select(User).where(func.lower(User.email) == email))
    existing: User | None = result_email.scalar_one_or_none()
    if existing:
        if existing.clerk_user_id == clerk_user_id:
            return await _request_user(db, existing, active_role)
        raise HTTPException(
            status_code=403, detail="Identidad ya vinculada; requiere revisión administrativa"
        )
    now = datetime.now(UTC)
    result_inv = await db.execute(
        select(Invitation)
        .where(
            func.lower(Invitation.email) == email,
            Invitation.used_at.is_(None),
            Invitation.expires_at > now,
        )
        .with_for_update()
    )
    invitations = list(result_inv.scalars())
    if len(invitations) != 1:
        raise HTTPException(status_code=403, detail="Se requiere invitación vigente")
    invitation = invitations[0]
    if invitation.role not in {"Coordinadora", "Gestor", "Emprendedor"}:
        raise HTTPException(status_code=403, detail="Rol de invitación no autorizado")
    if active_role is not None and active_role != invitation.role:
        raise HTTPException(status_code=403, detail="Rol no concedido")
    consumed = await db.scalar(
        update(Invitation)
        .where(
            Invitation.id == invitation.id,
            Invitation.used_at.is_(None),
            Invitation.expires_at > now,
        )
        .values(used_at=now)
        .returning(Invitation.id)
        .execution_options(synchronize_session="fetch")
    )
    if consumed is None:
        raise HTTPException(status_code=409, detail="Invitación ya utilizada")
    user_new = User(clerk_user_id=clerk_user_id, email=email, role=invitation.role)
    db.add(user_new)
    try:
        await db.flush()
        audit_identity.set((user_new.id, user_new.role, None))
        await write_audit(
            db,
            user_new.id,
            "invitation.accepted",
            "Invitation",
            invitation.id,
            before={"used_at": None},
            after={"used_at": now.isoformat(), "user_id": user_new.id},
        )
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(status_code=409, detail="Identidad ya registrada") from exc
    await db.refresh(user_new)
    return await _request_user(db, user_new, active_role)


async def require_role(
    allowed: set[str],
    user: Annotated[User, Depends(get_current_user)],
) -> User:
    if user.role not in allowed:
        raise HTTPException(status_code=403, detail="No autorizado para esta acción")
    return user
