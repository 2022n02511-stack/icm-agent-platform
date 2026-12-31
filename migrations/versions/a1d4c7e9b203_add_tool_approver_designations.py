"""Add workspace-scoped tool approver designations."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a1d4c7e9b203"
down_revision: str | Sequence[str] | None = "6e5003395c27"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create workspace-scoped tool approver designations."""
    op.create_table(
        "tool_approver_designations",
        sa.Column("id", sa.String(length=255), nullable=False),
        sa.Column("workspace_id", sa.String(length=255), nullable=False),
        sa.Column("principal_id", sa.String(length=255), nullable=False),
        sa.Column(
            "designated_by_principal_id",
            sa.String(length=255),
            nullable=False,
        ),
        sa.Column("designated_at", sa.String(length=64), nullable=False),
        sa.Column("revoked_at", sa.String(length=64), nullable=True),
        sa.Column(
            "revoked_by_principal_id",
            sa.String(length=255),
            nullable=True,
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name="fk_tool_approver_designation_workspace",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["principal_id"],
            ["principals.id"],
            name="fk_tool_approver_designation_principal",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["designated_by_principal_id"],
            ["principals.id"],
            name="fk_tool_approver_designation_designator",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["revoked_by_principal_id"],
            ["principals.id"],
            name="fk_tool_approver_designation_revoker",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade() -> None:
    """Drop workspace-scoped tool approver designations."""
    op.drop_table("tool_approver_designations")
