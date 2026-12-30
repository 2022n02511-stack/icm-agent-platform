"""add tool approval requests

Revision ID: 73a3b0f30ee9
Revises: e47f80c26aa2
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "73a3b0f30ee9"
down_revision: str | None = "e47f80c26aa2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create invocation-specific tool approval requests."""
    op.create_table(
        "tool_approval_requests",
        sa.Column("id", sa.String(length=255), nullable=False),
        sa.Column("invocation_id", sa.String(length=255), nullable=False),
        sa.Column("execution_id", sa.String(length=255), nullable=False),
        sa.Column("attempt_id", sa.String(length=255), nullable=False),
        sa.Column("tool_id", sa.String(length=255), nullable=False),
        sa.Column("operation", sa.String(length=255), nullable=False),
        sa.Column("requested_by_principal_id", sa.String(length=255), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.String(length=64), nullable=True),
        sa.Column("resolved_by_principal_id", sa.String(length=255), nullable=True),
        sa.Column("resolved_at", sa.String(length=64), nullable=True),
        sa.ForeignKeyConstraint(
            ["invocation_id"],
            ["tool_invocation_reservations.id"],
            name="fk_tool_approval_invocation",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["invocation_id", "execution_id", "attempt_id"],
            [
                "tool_invocation_reservations.id",
                "tool_invocation_reservations.execution_id",
                "tool_invocation_reservations.attempt_id",
            ],
            name="fk_tool_approval_invocation_attempt",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tool_id"],
            ["tools.id"],
            name="fk_tool_approval_tool",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["requested_by_principal_id"],
            ["principals.id"],
            name="fk_tool_approval_requester",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["resolved_by_principal_id"],
            ["principals.id"],
            name="fk_tool_approval_resolver",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("invocation_id", name="uq_tool_approval_invocation"),
    )


def downgrade() -> None:
    """Drop tool approval requests."""
    op.drop_table("tool_approval_requests")
