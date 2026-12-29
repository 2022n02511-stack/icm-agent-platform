"""Add platform identity persistence."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e4015f8e6180"
down_revision: str | Sequence[str] | None = "c84e2f1a6b35"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create platform principal and external identity tables."""
    op.create_table(
        "principals",
        sa.Column("id", sa.String(length=255), nullable=False),
        sa.Column("type", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.String(length=64), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "external_identities",
        sa.Column("issuer", sa.String(length=1024), nullable=False),
        sa.Column("subject", sa.String(length=1024), nullable=False),
        sa.Column("principal_id", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.String(length=64), nullable=False),
        sa.ForeignKeyConstraint(
            ["principal_id"],
            ["principals.id"],
            name="fk_external_identity_principal",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("issuer", "subject"),
    )


def downgrade() -> None:
    """Remove platform identity tables."""
    op.drop_table("external_identities")
    op.drop_table("principals")
