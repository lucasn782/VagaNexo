"""defer public registration password until email ownership is proven

Revision ID: b5c6d7e8f9a0
Revises: a4b5c6d7e8f9
Create Date: 2026-11-28 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b5c6d7e8f9a0"
down_revision: str | Sequence[str] | None = "a4b5c6d7e8f9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column(
        "users",
        "password_hash",
        existing_type=sa.String(length=255),
        nullable=True,
    )
    op.create_check_constraint(
        "ck_users_verified_accounts_require_password",
        "users",
        "status = 'pending_verification' OR password_hash IS NOT NULL",
    )
    op.add_column(
        "users",
        sa.Column(
            "password_reset_required",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.execute(
        sa.text(
            "UPDATE users SET password_reset_required = true "
            "WHERE status <> 'pending_verification' AND email_verified_at IS NOT NULL"
        )
    )
    op.execute(
        sa.text(
            "UPDATE auth_sessions AS sessions SET revoked_at = now() "
            "FROM users WHERE users.id = sessions.user_id "
            "AND users.password_reset_required = true AND sessions.revoked_at IS NULL"
        )
    )


def downgrade() -> None:
    bind = op.get_bind()
    incomplete = bind.execute(
        sa.text("SELECT count(*) FROM users WHERE password_hash IS NULL")
    ).scalar_one()
    if incomplete:
        raise RuntimeError("cannot downgrade while public registrations have not set a password")
    reset_required = bind.execute(
        sa.text("SELECT count(*) FROM users WHERE password_reset_required = true")
    ).scalar_one()
    if reset_required:
        raise RuntimeError("cannot downgrade while existing users still need a password reset")
    op.drop_column("users", "password_reset_required")
    op.drop_constraint(
        "ck_users_verified_accounts_require_password",
        "users",
        type_="check",
    )
    op.alter_column(
        "users",
        "password_hash",
        existing_type=sa.String(length=255),
        nullable=False,
    )
