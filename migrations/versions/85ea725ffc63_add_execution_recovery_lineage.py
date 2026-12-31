"""add execution recovery lineage

Revision ID: 85ea725ffc63
Revises: 059f3dc30131
Create Date: 2027-01-01 02:55:26.733134

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "85ea725ffc63"
down_revision: str | Sequence[str] | None = "059f3dc30131"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add execution recovery lineage."""
    with op.batch_alter_table("executions") as batch_op:
        batch_op.add_column(
            sa.Column("recovered_from_execution_id", sa.String(255), nullable=True)
        )
        batch_op.create_foreign_key(
            "fk_execution_recovered_from_execution",
            "executions",
            ["recovered_from_execution_id"],
            ["id"],
            ondelete="RESTRICT",
        )


def downgrade() -> None:
    """Remove execution recovery lineage."""
    with op.batch_alter_table("executions") as batch_op:
        batch_op.drop_constraint(
            "fk_execution_recovered_from_execution",
            type_="foreignkey",
        )
        batch_op.drop_column("recovered_from_execution_id")
