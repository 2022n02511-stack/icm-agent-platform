"""Workspace filesystem infrastructure."""

from icm_platform.infrastructure.workspaces.discovery import (
    WorkspaceDiscovery,
    WorkspaceDiscoveryService,
)

__all__ = [
    "WorkspaceDiscovery",
    "WorkspaceDiscoveryService",
    "FilesystemWorkspaceMaterializer",
]
