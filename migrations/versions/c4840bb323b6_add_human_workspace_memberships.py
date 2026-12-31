"""Add human workspace memberships."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c4840bb323b6"
down_revision: str | Sequence[str] | None = "26ae890ce2ae"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create human workspace memberships."""
    op.create_table(
        "human_workspace_memberships",
        sa.Column("id", sa.String(255), nullable=False),
        sa.Column("workspace_id", sa.String(255), nullable=False),
        sa.Column("principal_id", sa.String(255), nullable=False),
        sa.Column("role", sa.String(32), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("created_at", sa.String(64), nullable=False),
        sa.Column("updated_at", sa.String(64), nullable=False),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name="fk_human_workspace_membership_workspace",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["principal_id"],
            ["principals.id"],
            name="fk_human_workspace_membership_principal",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "workspace_id",
            "principal_id",
            name="uq_human_workspace_membership",
        ),
    )


def downgrade() -> None:
    """Drop human workspace memberships."""
    op.drop_table("human_workspace_memberships")
