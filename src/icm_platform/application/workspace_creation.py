"""Application service for creating workspaces and assigning their initial owner."""

from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Protocol

from icm_platform.domain.identities import (
    Principal,
    PrincipalStatus,
    PrincipalType,
)
from icm_platform.domain.primitives import (
    HumanWorkspaceMembershipId,
    PrincipalId,
    Timestamp,
    WorkspaceId,
)
from icm_platform.domain.workspaces import (
    HumanWorkspaceMembership,
    HumanWorkspaceRole,
    Workspace,
    WorkspaceStatus,
)


class WorkspaceRepository(Protocol):
    """Persistence interface for workspaces."""

    def get_workspace(self, workspace_id: WorkspaceId) -> Workspace | None: ...

    def save_workspace(self, workspace: Workspace) -> None: ...


class HumanWorkspaceMembershipRepository(Protocol):
    """Persistence interface for human workspace memberships."""

    def create(self, membership: HumanWorkspaceMembership) -> None: ...


class IdentityRepository(Protocol):
    """Persistence interface for platform principals."""

    def get_principal(self, principal_id: PrincipalId) -> Principal | None: ...


class UnitOfWork(Protocol):
    """Transactional boundary supporting serialized writes."""

    def __call__(
        self,
        *,
        write: bool = False,
    ) -> AbstractContextManager[None]: ...


class WorkspaceCreationApplicationService:
    """Create a workspace and assign its creator as the initial owner."""

    def __init__(
        self,
        *,
        workspace_repository: WorkspaceRepository,
        membership_repository: HumanWorkspaceMembershipRepository,
        identity_repository: IdentityRepository,
        unit_of_work: UnitOfWork,
        workspace_id_factory: Callable[[], WorkspaceId],
        membership_id_factory: Callable[[], HumanWorkspaceMembershipId],
        clock: Callable[[], Timestamp],
    ) -> None:
        self._workspace_repository = workspace_repository
        self._membership_repository = membership_repository
        self._identity_repository = identity_repository
        self._unit_of_work = unit_of_work
        self._workspace_id_factory = workspace_id_factory
        self._membership_id_factory = membership_id_factory
        self._clock = clock

    def create(self, creator_principal_id: PrincipalId) -> Workspace:
        """Create an active workspace with its creator as initial OWNER."""
        with self._unit_of_work(write=True):
            principal = self._identity_repository.get_principal(
                creator_principal_id,
            )

            if principal is None:
                raise ValueError("Workspace creator does not exist.")

            if principal.type is not PrincipalType.HUMAN:
                raise ValueError("Only human principals can create workspaces.")

            if principal.status is not PrincipalStatus.ACTIVE:
                raise ValueError("Disabled principals cannot create workspaces.")

            workspace_id = self._workspace_id_factory()

            if self._workspace_repository.get_workspace(workspace_id) is not None:
                raise ValueError(f"Workspace already exists: {workspace_id}")

            created_at = self._clock()

            workspace = Workspace(
                id=workspace_id,
                founding_owner_principal_id=creator_principal_id,
                created_at=created_at,
                status=WorkspaceStatus.ACTIVE,
            )

            membership = HumanWorkspaceMembership(
                id=self._membership_id_factory(),
                workspace_id=workspace_id,
                principal_id=creator_principal_id,
                role=HumanWorkspaceRole.OWNER,
                created_at=created_at,
                updated_at=created_at,
            )

            self._workspace_repository.save_workspace(workspace)
            self._membership_repository.create(membership)

            return workspace
