"""Add TOTP credentials, pending enrollments, challenges and recovery codes."""

import sqlalchemy as sa
from alembic import op

revision = "c6d7e8f9a0b1"
down_revision = "b5c6d7e8f9a0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "mfa_credentials",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column("ciphertext", sa.LargeBinary(), nullable=False),
        sa.Column("key_version", sa.Integer(), nullable=False),
        sa.Column("last_used_step", sa.BigInteger(), nullable=False),
        sa.Column("enabled_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("last_used_step >= 0", name="mfa_step_nonnegative"),
    )
    op.create_table(
        "mfa_enrollments",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column("ciphertext", sa.LargeBinary(), nullable=False),
        sa.Column("key_version", sa.Integer(), nullable=False),
        sa.Column(
            "session_id",
            sa.Uuid(),
            sa.ForeignKey("auth_sessions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_mfa_enrollments_session_id", "mfa_enrollments", ["session_id"])
    op.create_index("ix_mfa_enrollments_expires_at", "mfa_enrollments", ["expires_at"])
    op.create_table(
        "mfa_challenges",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "credential_id",
            sa.Uuid(),
            sa.ForeignKey("mfa_credentials.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("failed_attempts", sa.Integer(), nullable=False),
        sa.CheckConstraint("failed_attempts >= 0", name="mfa_attempts_nonnegative"),
    )
    op.create_index("ix_mfa_challenges_credential_id", "mfa_challenges", ["credential_id"])
    op.create_index("ix_mfa_challenges_expires_at", "mfa_challenges", ["expires_at"])
    op.create_table(
        "mfa_recovery_codes",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "credential_id",
            sa.Uuid(),
            sa.ForeignKey("mfa_credentials.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("generation_id", sa.Uuid(), nullable=False),
        sa.Column("code_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_mfa_recovery_codes_credential_id", "mfa_recovery_codes", ["credential_id"])
    op.create_index("ix_mfa_recovery_codes_consumed_at", "mfa_recovery_codes", ["consumed_at"])
    op.execute("""
        CREATE FUNCTION revoke_mfa_on_account_transition() RETURNS trigger
        LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
        BEGIN
            UPDATE auth_sessions SET revoked_at = statement_timestamp()
            WHERE user_id = NEW.id AND revoked_at IS NULL;
            DELETE FROM mfa_enrollments WHERE user_id = NEW.id;
            DELETE FROM mfa_challenges WHERE credential_id IN
                (SELECT id FROM mfa_credentials WHERE user_id = NEW.id);
            RETURN NEW;
        END;
        $$
    """)
    op.execute("""
        CREATE TRIGGER revoke_mfa_on_account_transition
        AFTER UPDATE OF status, is_active, password_reset_required ON users
        FOR EACH ROW WHEN (
            OLD.status IS DISTINCT FROM NEW.status OR
            OLD.is_active IS DISTINCT FROM NEW.is_active OR
            (NOT OLD.password_reset_required AND NEW.password_reset_required)
        )
        EXECUTE FUNCTION revoke_mfa_on_account_transition()
    """)


def downgrade() -> None:
    # Serialize the guard with inserts before dropping any second factors.
    op.execute("LOCK TABLE mfa_credentials IN ACCESS EXCLUSIVE MODE")
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM mfa_credentials)")):
        raise RuntimeError("cannot downgrade while MFA credentials are active")
    op.execute("DROP TRIGGER IF EXISTS revoke_mfa_on_account_transition ON users")
    op.execute("DROP FUNCTION IF EXISTS revoke_mfa_on_account_transition()")
    op.drop_table("mfa_recovery_codes")
    op.drop_table("mfa_challenges")
    op.drop_table("mfa_enrollments")
    op.drop_table("mfa_credentials")
