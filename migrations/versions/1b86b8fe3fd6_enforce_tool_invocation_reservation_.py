"""enforce tool invocation reservation scope

Revision ID: 1b86b8fe3fd6
Revises: 73a3b0f30ee9
Create Date: 2026-12-30 17:32:52.056577

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "1b86b8fe3fd6"
down_revision: str | None = "73a3b0f30ee9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Enforce invocation reservation scope uniqueness."""
    with op.batch_alter_table("tool_invocation_reservations") as batch_op:
        batch_op.create_unique_constraint(
            "uq_tool_invocation_reservation_scope",
            ["id", "execution_id", "attempt_id"],
        )


def downgrade() -> None:
    """Remove invocation reservation scope uniqueness."""
    with op.batch_alter_table("tool_invocation_reservations") as batch_op:
        batch_op.drop_constraint(
            "uq_tool_invocation_reservation_scope",
            type_="unique",
        )
