"""add artifact persistence

Revision ID: 5a6a246c9ec6
Revises: af323b44ffe0
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "5a6a246c9ec6"
down_revision: str | Sequence[str] | None = "af323b44ffe0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    with op.batch_alter_table("execution_attempts") as batch_op:
        batch_op.create_unique_constraint(
            "uq_execution_attempt_execution_id_id",
            ["execution_id", "id"],
        )

    op.create_table(
        "artifacts",
        sa.Column("id", sa.String(length=255), nullable=False),
        sa.Column("execution_id", sa.String(length=255), nullable=False),
        sa.Column("attempt_id", sa.String(length=255), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("media_type", sa.String(length=255), nullable=False),
        sa.Column("content_digest", sa.String(length=64), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("storage_ref", sa.Text(), nullable=False),
        sa.Column("created_at", sa.String(length=40), nullable=False),
        sa.Column("supersedes_artifact_id", sa.String(length=255)),
        sa.Column("metadata", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["execution_id", "attempt_id"],
            ["execution_attempts.execution_id", "execution_attempts.id"],
            name="fk_artifact_execution_attempt",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["supersedes_artifact_id"],
            ["artifacts.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table("artifacts")

    with op.batch_alter_table("execution_attempts") as batch_op:
        batch_op.drop_constraint(
            "uq_execution_attempt_execution_id_id",
            type_="unique",
        )
