"""Add persistence for tool invocation reservations."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b163a4137325"
down_revision: str | Sequence[str] | None = "f4254582fef3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create the tool invocation reservations table."""
    op.create_table(
        "tool_invocation_reservations",
        sa.Column("id", sa.String(length=255), nullable=False),
        sa.Column("execution_id", sa.String(length=255), nullable=False),
        sa.Column("attempt_id", sa.String(length=255), nullable=False),
        sa.Column("correlation_id", sa.String(length=255), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.ForeignKeyConstraint(
            ["execution_id", "attempt_id"],
            ["execution_attempts.execution_id", "execution_attempts.id"],
            name="fk_tool_invocation_reservation_attempt",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("correlation_id"),
    )


def downgrade() -> None:
    """Remove tool invocation reservations."""
    op.drop_table("tool_invocation_reservations")
