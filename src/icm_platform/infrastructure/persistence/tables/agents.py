"""SQLAlchemy Core tables for agent persistence."""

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

agents = Table(
    "agents",
    metadata,
    Column("id", String(255), primary_key=True),
    Column("created_at", String(40), nullable=False),
    Column("current_revision_id", String(255), nullable=True),
    Column("status", String(32), nullable=False),
)

agent_revisions = Table(
    "agent_revisions",
    metadata,
    Column("id", String(255), primary_key=True),
    Column(
        "agent_id",
        String(255),
        ForeignKey("agents.id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("revision_number", Integer, nullable=False),
    Column("name", String(255), nullable=False),
    Column("description", Text, nullable=True),
    Column("runtime_id", String(255), nullable=False),
    Column("model_config_snapshot_id", String(255), nullable=False),
    Column("configuration", Text, nullable=False),
    Column("created_at", String(40), nullable=False),
    Column("tool_grants", Text, nullable=False, server_default="[]"),
    UniqueConstraint(
        "agent_id",
        "revision_number",
        name="uq_agent_revision_number",
    ),
)
