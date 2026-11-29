"""add password lifecycle, session metadata, and cleanup indexes

Revision ID: a4b5c6d7e8f9
Revises: f3a4b5c6d7e8
Create Date: 2026-11-28 16:30:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a4b5c6d7e8f9"
down_revision: str | Sequence[str] | None = "f3a4b5c6d7e8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("password_changed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column("auth_sessions", sa.Column("ip_prefix", sa.String(length=45), nullable=True))
    op.add_column(
        "auth_sessions",
        sa.Column("user_agent_summary", sa.String(length=160), nullable=True),
    )
    op.create_index(
        "ix_auth_sessions_user_revoked_expires",
        "auth_sessions",
        ["user_id", "revoked_at", "expires_at"],
    )
    op.create_index("ix_auth_sessions_revoked_at", "auth_sessions", ["revoked_at"])
    op.create_index(
        "ix_email_outbox_status_created_at",
        "email_outbox",
        ["status", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_email_outbox_status_created_at", table_name="email_outbox")
    op.drop_index("ix_auth_sessions_revoked_at", table_name="auth_sessions")
    op.drop_index("ix_auth_sessions_user_revoked_expires", table_name="auth_sessions")
    op.drop_column("auth_sessions", "user_agent_summary")
    op.drop_column("auth_sessions", "ip_prefix")
    op.drop_column("users", "password_changed_at")
