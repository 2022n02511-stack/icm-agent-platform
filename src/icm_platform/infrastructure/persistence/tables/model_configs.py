"""SQLAlchemy tables for model providers and immutable model configuration snapshots."""

from sqlalchemy import (
    Column,
    ForeignKey,
    String,
    Table,
    Text,
)

from icm_platform.infrastructure.persistence.metadata import metadata

model_providers = Table(
    "model_providers",
    metadata,
    Column("id", String, primary_key=True),
    Column("name", String, nullable=False),
    Column("created_at", String, nullable=False),
    Column("status", String, nullable=False),
)

model_config_snapshots = Table(
    "model_config_snapshots",
    metadata,
    Column("id", String, primary_key=True),
    Column(
        "provider_id",
        String,
        ForeignKey("model_providers.id", ondelete="RESTRICT"),
        nullable=False,
    ),
    Column("model_name", String, nullable=False),
    Column("parameters", Text, nullable=False),
    Column("credential_ref", Text, nullable=True),
    Column("base_url", Text, nullable=True),
    Column("created_at", String, nullable=False),
)
