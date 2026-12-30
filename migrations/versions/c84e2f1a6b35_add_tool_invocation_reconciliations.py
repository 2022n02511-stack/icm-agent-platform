"""Add tool invocation reconciliation persistence."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c84e2f1a6b35"
down_revision: str | Sequence[str] | None = "b163a4137325"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create tool invocation reconciliations."""
    op.create_table(
        "tool_invocation_reconciliations",
        sa.Column("reservation_id", sa.String(length=255), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("reconciled_at", sa.String(length=64), nullable=False),
        sa.ForeignKeyConstraint(
            ["reservation_id"],
            ["tool_invocation_reservations.id"],
            name="fk_tool_invocation_reconciliation_reservation",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("reservation_id"),
    )


def downgrade() -> None:
    """Remove tool invocation reconciliations."""
    op.drop_table("tool_invocation_reconciliations")
