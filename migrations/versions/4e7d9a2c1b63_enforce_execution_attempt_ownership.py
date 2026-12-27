"""enforce execution attempt ownership

Revision ID: 4e7d9a2c1b63
Revises: b89b22c1d428
"""

from collections.abc import Sequence

from alembic import op

revision: str = "4e7d9a2c1b63"
down_revision: str | Sequence[str] | None = "b89b22c1d428"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Enforce ownership of current and recovered attempts."""
    with op.batch_alter_table("execution_attempts") as batch_op:
        batch_op.create_foreign_key(
            "fk_execution_attempt_recovered_from",
            "execution_attempts",
            ["execution_id", "recovered_from_attempt_id"],
            ["execution_id", "id"],
        )

    with op.batch_alter_table("executions") as batch_op:
        batch_op.create_foreign_key(
            "fk_execution_current_attempt",
            "execution_attempts",
            ["id", "current_attempt_id"],
            ["execution_id", "id"],
        )


def downgrade() -> None:
    """Remove current and recovered attempt ownership constraints."""
    with op.batch_alter_table("executions") as batch_op:
        batch_op.drop_constraint(
            "fk_execution_current_attempt",
            type_="foreignkey",
        )

    with op.batch_alter_table("execution_attempts") as batch_op:
        batch_op.drop_constraint(
            "fk_execution_attempt_recovered_from",
            type_="foreignkey",
        )
