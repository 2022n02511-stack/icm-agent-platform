"""SQLAlchemy Core table for invocation-specific tool approval requests."""

from sqlalchemy import (
    Column,
    ForeignKey,
    ForeignKeyConstraint,
    String,
    Table,
    UniqueConstraint,
)

from icm_platform.infrastructure.persistence.metadata import metadata

tool_approval_requests = Table(
    "tool_approval_requests",
    metadata,
    Column("id", String(255), primary_key=True),
    Column("invocation_id", String(255), nullable=False),
    Column("execution_id", String(255), nullable=False),
    Column("attempt_id", String(255), nullable=False),
    Column(
        "tool_id",
        String(255),
        ForeignKey("tools.id", name="fk_tool_approval_tool", ondelete="RESTRICT"),
        nullable=False,
    ),
    Column("operation", String(255), nullable=False),
    Column(
        "requested_by_principal_id",
        String(255),
        ForeignKey(
            "principals.id",
            name="fk_tool_approval_requester",
            ondelete="RESTRICT",
        ),
        nullable=False,
    ),
    Column("status", String(32), nullable=False),
    Column("created_at", String(64), nullable=False),
    Column("expires_at", String(64), nullable=True),
    Column(
        "resolved_by_principal_id",
        String(255),
        ForeignKey(
            "principals.id",
            name="fk_tool_approval_resolver",
            ondelete="RESTRICT",
        ),
        nullable=True,
    ),
    Column("resolved_at", String(64), nullable=True),
    ForeignKeyConstraint(
        ["invocation_id", "execution_id", "attempt_id"],
        [
            "tool_invocation_reservations.id",
            "tool_invocation_reservations.execution_id",
            "tool_invocation_reservations.attempt_id",
        ],
        name="fk_tool_approval_invocation_attempt",
        ondelete="CASCADE",
    ),
    UniqueConstraint(
        "invocation_id",
        name="uq_tool_approval_invocation",
    ),
)
