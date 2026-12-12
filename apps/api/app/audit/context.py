"""Trusted, request-local authorization context for audit records.

Authentication is responsible for setting this only after authorizing the role.
"""

from contextvars import ContextVar

# (authenticated actor id, effective role, authorizing grant id or None)
audit_identity: ContextVar[tuple[str, str, str | None] | None] = ContextVar(
    "audit_identity", default=None
)
