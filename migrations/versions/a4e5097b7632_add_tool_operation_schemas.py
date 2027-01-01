"""add tool operation schemas

Revision ID: a4e5097b7632
Revises: 85ea725ffc63
Create Date: 2027-01-01 18:00:46.519839

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a4e5097b7632"
down_revision: str | Sequence[str] | None = "85ea725ffc63"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "tools",
        sa.Column(
            "operation_schemas",
            sa.Text(),
            nullable=False,
            server_default=sa.text("'{}'"),
        ),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("tools", "operation_schemas")
