"""SQLAlchemy Core table for tool invocation reconciliations."""

from sqlalchemy import Column, ForeignKey, String, Table

from icm_platform.infrastructure.persistence.metadata import metadata

tool_invocation_reconciliations = Table(
    "tool_invocation_reconciliations",
    metadata,
    Column(
        "reservation_id",
        String(255),
        ForeignKey(
            "tool_invocation_reservations.id",
            name="fk_tool_invocation_reconciliation_reservation",
            ondelete="CASCADE",
        ),
        primary_key=True,
    ),
    Column("status", String(32), nullable=False),
    Column("reconciled_at", String(64), nullable=False),
)
