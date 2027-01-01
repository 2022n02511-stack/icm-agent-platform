"""SQLAlchemy Core table for registered tool definitions."""

from sqlalchemy import Column, ForeignKey, Index, String, Table, Text, text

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
    Column(
        "operation_schemas",
        Text,
        nullable=False,
        server_default=text("'{}'"),
    ),
)


tool_approver_designations = Table(
    "tool_approver_designations",
    metadata,
    Column("id", String(255), primary_key=True),
    Column(
        "workspace_id",
        String(255),
        ForeignKey("workspaces.id", ondelete="RESTRICT"),
        nullable=False,
    ),
    Column(
        "principal_id",
        String(255),
        ForeignKey("principals.id", ondelete="RESTRICT"),
        nullable=False,
    ),
    Column(
        "designated_by_principal_id",
        String(255),
        ForeignKey("principals.id", ondelete="RESTRICT"),
        nullable=False,
    ),
    Column("designated_at", String(64), nullable=False),
    Column(
        "revoked_at",
        String(64),
        nullable=True,
    ),
    Column(
        "revoked_by_principal_id",
        String(255),
        ForeignKey("principals.id", ondelete="RESTRICT"),
        nullable=True,
    ),
)

Index(
    "uq_tool_approver_designation_active",
    tool_approver_designations.c.workspace_id,
    tool_approver_designations.c.principal_id,
    unique=True,
    sqlite_where=text("revoked_at IS NULL"),
)
