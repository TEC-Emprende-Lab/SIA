"""Offline administrative role operations; never impersonates an HTTP user."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, cast

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import VALID_ROLES


def os_attribution() -> dict[str, int | str]:
    """Effective local account, not proof of the human operating it."""
    import os
    import pwd

    uid = os.geteuid()
    return {"effective_uid": uid, "os_user": pwd.getpwuid(uid).pw_name}


@dataclass(frozen=True)
class Request:
    action: str
    user_id: str
    identity: str
    role: str
    operator: str
    change_id: str

    def __post_init__(self) -> None:
        if self.role not in VALID_ROLES:
            raise ValueError("invalid role")
        if self.action not in {"grant", "revoke"}:
            raise ValueError("invalid action")
        if any(
            not x or not x.strip()
            for x in (self.user_id, self.identity, self.operator, self.change_id)
        ):
            raise ValueError("all identifiers are required")


async def execute(
    factory: Callable[[], AsyncSession], request: Request, expected_db: str, *, apply: bool = False
) -> str:
    """Serialize CLI writers, then lock user before grant, and audit atomically."""
    from dataclasses import asdict
    from datetime import UTC, datetime

    from sqlalchemy import select, text

    from app.models.audit import AuditLog
    from app.models.user import User
    from app.models.user_role_grant import UserRoleGrant

    # No independent, authenticated server identity is configured. A database
    # name and connection URL alone cannot establish the intended destination.
    if apply:
        raise ValueError("apply disabled: independent destination identity cannot be verified")
    if not expected_db or not expected_db.strip():
        raise ValueError("expected database required")
    async with factory() as session:
        async with session.begin():
            if session.bind.dialect.name != "postgresql":
                raise ValueError("PostgreSQL required")
            actual_db = await session.scalar(text("select current_database()"))
            if actual_db != expected_db:
                raise ValueError("database mismatch")
            # This advisory lock must precede every row lock in this CLI.
            await session.execute(text("select pg_advisory_xact_lock(1936286017, 1380928588)"))
            prior = (
                await session.scalars(
                    select(AuditLog).where(
                        AuditLog.action == "local_role_admin",
                        AuditLog.after["change_id"].as_string() == request.change_id,
                    )
                )
            ).all()
            payload = asdict(request)
            if prior:
                if len(prior) != 1 or cast(dict[str, Any], prior[0].after).get("request") != payload:
                    raise ValueError("change id already used for another request")
            user = (
                await session.scalars(
                    select(User).where(User.id == request.user_id).with_for_update(read=True)
                )
            ).one_or_none()
            if user is None or user.clerk_user_id != request.identity:
                raise ValueError("user identity mismatch")
            if user.role == request.role:
                raise ValueError("role is the independent persistent users.role")
            grant = (
                await session.scalars(
                    select(UserRoleGrant)
                    .where(
                        UserRoleGrant.user_id == user.id,
                        UserRoleGrant.role == request.role,
                        UserRoleGrant.revoked_at.is_(None),
                    )
                    .with_for_update()
                )
            ).one_or_none()
            if prior:
                state = "active" if grant is not None else "inactive"
                return (f"REPLAY: historical result={cast(dict[str, Any], prior[0].after)['result']}; "
                        f"readback additional grant={state} (point-in-time, not a guarantee)")
            if request.action == "grant" and grant is None:
                grant = UserRoleGrant(user_id=user.id, role=request.role)
                session.add(grant)
                await session.flush()
                result = "granted"
            elif request.action == "revoke" and grant is not None:
                grant.revoked_at = datetime.now(UTC)
                result = "revoked"
            else:
                result = "unchanged"
            session.add(
                AuditLog(
                    actor_id=None,
                    action="local_role_admin",
                    entity_type="user_role_grant",
                    entity_id=grant.id if grant else user.id,
                    before=None,
                    after={
                        "operator_claimed": request.operator,
                        "os_attribution": os_attribution(),
                        "change_id": request.change_id,
                        "request": payload,
                        "result": result,
                    },
                )
            )
            await session.flush()
            if not apply:
                await session.rollback()
            return result


def main() -> None:
    import argparse
    import asyncio
    import os

    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    parser = argparse.ArgumentParser(
        description="Local role administration; apply disabled pending independent destination verification",
        epilog=("Dry-run uses a transaction and rolls it back; it may still have database side effects. "
                "OS account is not proof of a human identity; --operator and --change-id are claims, "
                "not authentication or approval. Use external access and approval controls."),
    )
    parser.add_argument("action", choices=("grant", "revoke"))
    for name in (
        "user-id",
        "identity",
        "role",
        "operator",
        "change-id",
        "expected-db",
        "confirm-identity",
        "confirm-role",
    ):
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if args.apply:
        parser.error("apply disabled: independent destination identity cannot be verified")
    if args.identity != args.confirm_identity or args.role != args.confirm_role:
        parser.error("identity or role confirmation mismatch")
    url = os.environ.get("SIA_ROLE_ADMIN_DATABASE_URL")
    if not url or not url.startswith("postgresql+asyncpg://"):
        parser.error("SIA_ROLE_ADMIN_DATABASE_URL must be a PostgreSQL asyncpg URL")
    request = Request(
        args.action, args.user_id, args.identity, args.role, args.operator, args.change_id
    )

    async def run() -> str:
        engine = create_async_engine(url)
        try:
            return await execute(
                async_sessionmaker(engine, expire_on_commit=False),
                request,
                args.expected_db,
                apply=args.apply,
            )
        finally:
            await engine.dispose()

    print(("APPLIED: " if args.apply else "DRY RUN (rolled back): ") + asyncio.run(run()))


if __name__ == "__main__":
    main()
