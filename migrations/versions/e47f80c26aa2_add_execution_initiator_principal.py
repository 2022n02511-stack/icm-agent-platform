"""Add authenticated initiator to executions."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e47f80c26aa2"
down_revision: str | Sequence[str] | None = "e4015f8e6180"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Require every execution to reference an existing principal."""
    connection = op.get_bind()
    execution_count = connection.execute(
        sa.text("SELECT COUNT(*) FROM executions")
    ).scalar_one()

    if execution_count:
        raise RuntimeError(
            "Cannot add execution initiators: existing executions require "
            "an explicit principal assignment before this migration."
        )

    with op.batch_alter_table("executions") as batch_op:
        batch_op.add_column(
            sa.Column("initiated_by_principal_id", sa.String(255), nullable=False)
        )
        batch_op.create_foreign_key(
            "fk_execution_initiated_by_principal",
            "principals",
            ["initiated_by_principal_id"],
            ["id"],
            ondelete="RESTRICT",
        )


def downgrade() -> None:
    """Remove the execution initiator requirement."""
    with op.batch_alter_table("executions") as batch_op:
        batch_op.drop_constraint(
            "fk_execution_initiated_by_principal",
            type_="foreignkey",
        )
        batch_op.drop_column("initiated_by_principal_id")
