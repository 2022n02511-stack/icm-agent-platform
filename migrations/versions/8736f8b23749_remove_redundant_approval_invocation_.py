"""Remove redundant approval invocation foreign key.

Revision ID: 8736f8b23749
Revises: 1b86b8fe3fd6
Create Date: 2026-12-30 17:51:59.353667

"""

from collections.abc import Sequence

from alembic import op

revision: str = "8736f8b23749"
down_revision: str | None = "1b86b8fe3fd6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Remove the redundant single-column invocation foreign key."""
    with op.batch_alter_table("tool_approval_requests") as batch_op:
        batch_op.drop_constraint(
            "fk_tool_approval_invocation",
            type_="foreignkey",
        )


def downgrade() -> None:
    """Restore the single-column invocation foreign key."""
    with op.batch_alter_table("tool_approval_requests") as batch_op:
        batch_op.create_foreign_key(
            "fk_tool_approval_invocation",
            "tool_invocation_reservations",
            ["invocation_id"],
            ["id"],
            ondelete="CASCADE",
        )
