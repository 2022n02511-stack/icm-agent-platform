"""SQLAlchemy Core table for registered tool definitions."""

from sqlalchemy import Column, String, Table, Text, text

from icm_platform.infrastructure.persistence.metadata import metadata

tools = Table(
    "tools",
    metadata,
    Column("id", String(255), primary_key=True),
    Column("name", String(255), nullable=False),
    Column("description", Text, nullable=False),
    Column("operations", Text, nullable=False),
    Column(
        "approval_required_operations",
        Text,
        nullable=False,
        server_default=text("'[]'"),
    ),
)
