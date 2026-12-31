"""SQLAlchemy Core tables for workspace persistence."""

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

workspaces = Table(
    "workspaces",
    metadata,
    Column("id", String(255), primary_key=True),
    Column(
        "founding_owner_principal_id",
        String(255),
        ForeignKey(
            "principals.id",
            name="fk_workspace_founding_owner_principal",
            ondelete="RESTRICT",
        ),
        nullable=False,
    ),
    Column("created_at", String(40), nullable=False),
    Column("status", String(32), nullable=False),
)

workspace_snapshots = Table(
    "workspace_snapshots",
    metadata,
    Column("id", String(255), primary_key=True),
    Column(
        "workspace_id",
        String(255),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("version", Integer, nullable=False),
    Column("content_digest", String(64), nullable=False),
    Column("created_at", String(40), nullable=False),
    Column("created_by", String(255), nullable=True),
    UniqueConstraint(
        "workspace_id",
        "version",
        name="uq_workspace_snapshot_version",
    ),
)

workspace_snapshot_files = Table(
    "workspace_snapshot_files",
    metadata,
    Column(
        "snapshot_id",
        String(255),
        ForeignKey("workspace_snapshots.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column("path", String(1024), primary_key=True),
    Column("content_digest", String(64), nullable=False),
    Column("size_bytes", Integer, nullable=False),
    Column("storage_ref", Text, nullable=False),
)

human_workspace_memberships = Table(
    "human_workspace_memberships",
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
    Column("role", String(32), nullable=False),
    Column("status", String(32), nullable=False),
    Column("created_at", String(64), nullable=False),
    Column("updated_at", String(64), nullable=False),
    UniqueConstraint(
        "workspace_id",
        "principal_id",
        name="uq_human_workspace_membership",
    ),
)
