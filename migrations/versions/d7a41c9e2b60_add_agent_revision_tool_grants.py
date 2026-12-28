"""add tool grants to immutable agent revisions

Revision ID: d7a41c9e2b60
Revises: 4e7d9a2c1b63
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d7a41c9e2b60"
down_revision: str | Sequence[str] | None = "4e7d9a2c1b63"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add revision-scoped tool authorization grants."""
    op.add_column(
        "agent_revisions",
        sa.Column(
            "tool_grants",
            sa.Text(),
            server_default=sa.text("'[]'"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    """Remove revision-scoped tool authorization grants."""
    op.drop_column("agent_revisions", "tool_grants")
