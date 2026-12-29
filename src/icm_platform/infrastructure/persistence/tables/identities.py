"""SQLAlchemy tables for platform principals and external identities."""

from sqlalchemy import (
    Column,
    ForeignKeyConstraint,
    PrimaryKeyConstraint,
    String,
    Table,
)

from icm_platform.infrastructure.persistence.metadata import metadata

principals = Table(
    "principals",
    metadata,
    Column("id", String(255), primary_key=True),
    Column("type", String(32), nullable=False),
    Column("status", String(32), nullable=False),
    Column("created_at", String(64), nullable=False),
)

external_identities = Table(
    "external_identities",
    metadata,
    Column("issuer", String(1024), nullable=False),
    Column("subject", String(1024), nullable=False),
    Column("principal_id", String(255), nullable=False),
    Column("created_at", String(64), nullable=False),
    ForeignKeyConstraint(
        ["principal_id"],
        ["principals.id"],
        name="fk_external_identity_principal",
        ondelete="RESTRICT",
    ),
    PrimaryKeyConstraint("issuer", "subject"),
)
