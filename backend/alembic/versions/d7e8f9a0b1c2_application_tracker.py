"""Add owner-scoped application tracker."""

import sqlalchemy as sa
from alembic import op

revision = "d7e8f9a0b1c2"
down_revision = "c6d7e8f9a0b1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "applications",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "owner_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("job_title", sa.String(120), nullable=False),
        sa.Column("company", sa.String(120), nullable=False),
        sa.Column("stage", sa.String(16), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "stage IN ('draft', 'applied', 'interview', 'closed')",
            name=op.f("ck_applications_valid_stage"),
        ),
    )
    op.create_index(
        "ix_applications_owner_created", "applications", ["owner_id", "created_at", "id"]
    )
    op.create_table(
        "application_transitions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "application_id",
            sa.Uuid(),
            sa.ForeignKey("applications.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("destination", sa.String(16), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(
            "source IN ('draft', 'applied', 'interview', 'closed')",
            name=op.f("ck_application_transitions_valid_source"),
        ),
        sa.CheckConstraint(
            "destination IN ('draft', 'applied', 'interview', 'closed')",
            name=op.f("ck_application_transitions_valid_destination"),
        ),
    )
    op.create_index(
        "ix_application_transitions_application_sequence",
        "application_transitions",
        ["application_id", "sequence"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_application_transitions_application_sequence", table_name="application_transitions"
    )
    op.drop_table("application_transitions")
    op.drop_index("ix_applications_owner_created", table_name="applications")
    op.drop_table("applications")
