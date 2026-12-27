"""add runtime persistence

Revision ID: 7b3e9c1a4d62
Revises: 5a6a246c9ec6
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "7b3e9c1a4d62"
down_revision: str | Sequence[str] | None = "5a6a246c9ec6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "runtimes",
        sa.Column("id", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.String(length=40), nullable=False),
        sa.Column("current_revision_id", sa.String(length=255), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "runtime_revisions",
        sa.Column("id", sa.String(length=255), nullable=False),
        sa.Column("runtime_id", sa.String(length=255), nullable=False),
        sa.Column("revision_number", sa.Integer(), nullable=False),
        sa.Column("adapter_name", sa.String(length=255), nullable=False),
        sa.Column("adapter_version", sa.String(length=255), nullable=False),
        sa.Column("configuration", sa.Text(), nullable=False),
        sa.Column("created_at", sa.String(length=40), nullable=False),
        sa.ForeignKeyConstraint(
            ["runtime_id"],
            ["runtimes.id"],
            name="fk_runtime_revision_runtime",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "runtime_id",
            "revision_number",
            name="uq_runtime_revision_number",
        ),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table("runtime_revisions")
    op.drop_table("runtimes")
