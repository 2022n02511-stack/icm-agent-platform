"""Add workspace founding owner.

Revision ID: 059f3dc30131
Revises: c4840bb323b6
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "059f3dc30131"
down_revision: str | Sequence[str] | None = "c4840bb323b6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Require an explicitly assigned founding owner for every workspace."""
    connection = op.get_bind()
    workspace_count = connection.execute(
        sa.text("SELECT COUNT(*) FROM workspaces")
    ).scalar_one()

    if workspace_count:
        raise RuntimeError(
            "Cannot add workspace founding owners: existing workspaces "
            "require explicit founding-owner assignments before migration."
        )

    with op.batch_alter_table("workspaces") as batch_op:
        batch_op.add_column(
            sa.Column(
                "founding_owner_principal_id",
                sa.String(255),
                nullable=False,
            )
        )
        batch_op.create_foreign_key(
            "fk_workspace_founding_owner_principal",
            "principals",
            ["founding_owner_principal_id"],
            ["id"],
            ondelete="RESTRICT",
        )


def downgrade() -> None:
    """Remove the founding owner requirement."""
    with op.batch_alter_table("workspaces") as batch_op:
        batch_op.drop_constraint(
            "fk_workspace_founding_owner_principal",
            type_="foreignkey",
        )
        batch_op.drop_column("founding_owner_principal_id")
