"""Add explicit, revocable per-user role grants.

Downgrade is deliberately unsupported, even with an empty table: dropping it
could erase active grants and revoked history, including concurrent writes.
The 013 application reads users.role and does not see these additional grants;
rolling back application code therefore changes effective authorization even
when the 014 schema and data are retained. Plan and test recovery separately
with a verified backup; do not stamp the database back to 013.
"""

import sqlalchemy as sa

from alembic import op

revision = "014"
down_revision = "013"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "user_role_grants",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("role", sa.String(32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "role IN ('Coordinadora', 'Gestor', 'Emprendedor')", name="ck_user_role_grants_role"
        ),
    )
    op.create_index(
        "uq_user_role_grants_active",
        "user_role_grants",
        ["user_id", "role"],
        unique=True,
        postgresql_where=sa.text("revoked_at IS NULL"),
        sqlite_where=sa.text("revoked_at IS NULL"),
    )


def downgrade():
    raise RuntimeError(
        "downgrade 014 is disabled: user role grants and their history must be preserved"
    )
