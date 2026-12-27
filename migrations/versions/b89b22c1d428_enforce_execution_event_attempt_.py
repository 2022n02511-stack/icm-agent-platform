"""enforce execution event attempt ownership

Revision ID: b89b22c1d428
Revises: 3c8f2a91d6b4
"""

from collections.abc import Sequence

from alembic import op

revision: str = "b89b22c1d428"
down_revision: str | Sequence[str] | None = "3c8f2a91d6b4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Enforce that an event references an attempt from its execution."""
    naming_convention = {
        "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    }

    with op.batch_alter_table(
        "execution_events",
        naming_convention=naming_convention,
    ) as batch_op:
        batch_op.drop_constraint(
            "fk_execution_events_attempt_id_execution_attempts",
            type_="foreignkey",
        )
        batch_op.create_foreign_key(
            "fk_execution_event_execution_attempt",
            "execution_attempts",
            ["execution_id", "attempt_id"],
            ["execution_id", "id"],
            ondelete="CASCADE",
        )


def downgrade() -> None:
    """Restore the original single-column attempt foreign key."""
    naming_convention = {
        "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    }

    with op.batch_alter_table(
        "execution_events",
        naming_convention=naming_convention,
    ) as batch_op:
        batch_op.drop_constraint(
            "fk_execution_event_execution_attempt",
            type_="foreignkey",
        )
        batch_op.create_foreign_key(
            "fk_execution_events_attempt_id_execution_attempts",
            "execution_attempts",
            ["attempt_id"],
            ["id"],
            ondelete="CASCADE",
        )
