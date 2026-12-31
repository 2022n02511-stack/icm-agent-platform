"""SQLAlchemy Core table for encrypted tool invocation snapshot metadata."""

from sqlalchemy import (
    CheckConstraint,
    Column,
    ForeignKeyConstraint,
    Integer,
    String,
    Table,
)

from icm_platform.infrastructure.persistence.metadata import metadata

tool_invocation_snapshots = Table(
    "tool_invocation_snapshots",
    metadata,
    Column("invocation_id", String(255), primary_key=True),
    Column("execution_id", String(255), nullable=False),
    Column("attempt_id", String(255), nullable=False),
    Column("storage_ref", String(255), nullable=False, unique=True),
    Column("encryption_key_ref", String(255), nullable=False),
    Column("format_version", Integer, nullable=False),
    Column("created_at", String(64), nullable=False),
    ForeignKeyConstraint(
        ["invocation_id", "execution_id", "attempt_id"],
        [
            "tool_invocation_reservations.id",
            "tool_invocation_reservations.execution_id",
            "tool_invocation_reservations.attempt_id",
        ],
        name="fk_tool_invocation_snapshot_reservation",
        ondelete="CASCADE",
    ),
    CheckConstraint(
        "format_version > 0",
        name="ck_tool_invocation_snapshot_format_version_positive",
    ),
)
