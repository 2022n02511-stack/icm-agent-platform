"""SQLAlchemy Core tables for runtime persistence."""

from sqlalchemy import (
    Column,
    ForeignKey,
    Integer,
    String,
    Table,
    Text,
    UniqueConstraint,
)

from icm_platform.infrastructure.persistence.metadata import metadata

runtimes = Table(
    "runtimes",
    metadata,
    Column("id", String(255), primary_key=True),
    Column("created_at", String(40), nullable=False),
    Column("current_revision_id", String(255), nullable=True),
    Column("status", String(32), nullable=False),
)

runtime_revisions = Table(
    "runtime_revisions",
    metadata,
    Column("id", String(255), primary_key=True),
    Column(
        "runtime_id",
        String(255),
        ForeignKey("runtimes.id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("revision_number", Integer, nullable=False),
    Column("adapter_name", String(255), nullable=False),
    Column("adapter_version", String(255), nullable=False),
    Column("configuration", Text, nullable=False),
    Column("created_at", String(40), nullable=False),
    UniqueConstraint(
        "runtime_id",
        "revision_number",
        name="uq_runtime_revision_number",
    ),
)
