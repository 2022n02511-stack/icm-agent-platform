"""Application service for platform principal lifecycle operations."""

from contextlib import AbstractContextManager
from typing import Protocol

from icm_platform.domain.identities import (
    Principal,
    PrincipalStatus,
    PrincipalType,
)
from icm_platform.domain.primitives import PrincipalId, WorkspaceId
from icm_platform.domain.workspaces import (
    HumanWorkspaceMembership,
    HumanWorkspaceMembershipStatus,
    HumanWorkspaceRole,
    Workspace,
)


class WorkspaceRepository(Protocol):
    """Persistence interface for workspaces."""

    def get_workspace(self, workspace_id: WorkspaceId) -> Workspace | None: ...


class IdentityRepository(Protocol):
    """Persistence interface for platform principals."""

    def get_principal(self, principal_id: PrincipalId) -> Principal | None: ...

    def update_principal(self, principal: Principal) -> None: ...


class MembershipRepository(Protocol):
    """Persistence interface for human workspace memberships."""

    def list_for_principal(
        self,
        principal_id: PrincipalId,
    ) -> tuple[HumanWorkspaceMembership, ...]: ...

    def list_for_workspace(
        self,
        workspace_id: WorkspaceId,
    ) -> tuple[HumanWorkspaceMembership, ...]: ...


class UnitOfWork(Protocol):
    """Transactional boundary supporting serialized writes."""

    def __call__(
        self,
        *,
        write: bool = False,
    ) -> AbstractContextManager[None]: ...


class PrincipalLifecycleApplicationService:
    """Enforce principal lifecycle rules across workspace governance."""

    def __init__(
        self,
        *,
        identity_repository: IdentityRepository,
        membership_repository: MembershipRepository,
        workspace_repository: WorkspaceRepository,
        unit_of_work: UnitOfWork,
    ) -> None:
        self._identities = identity_repository
        self._memberships = membership_repository
        self._workspaces = workspace_repository
        self._unit_of_work = unit_of_work

    def _has_another_active_owner(
        self,
        workspace_id: WorkspaceId,
        departing_principal_id: PrincipalId,
    ) -> bool:
        for membership in self._memberships.list_for_workspace(workspace_id):
            if (
                membership.principal_id == departing_principal_id
                or membership.status is not HumanWorkspaceMembershipStatus.ACTIVE
                or membership.role is not HumanWorkspaceRole.OWNER
            ):
                continue

            principal = self._identities.get_principal(membership.principal_id)
            if (
                principal is not None
                and principal.type is PrincipalType.HUMAN
                and principal.status is PrincipalStatus.ACTIVE
            ):
                return True

        return False

    def disable(self, principal_id: PrincipalId) -> Principal:
        """Disable a principal without leaving a workspace without an active OWNER."""
        with self._unit_of_work(write=True):
            principal = self._identities.get_principal(principal_id)
            if principal is None:
                raise ValueError("Principal does not exist.")

            if principal.status is PrincipalStatus.DISABLED:
                return principal

            if principal.type is PrincipalType.HUMAN:
                memberships = self._memberships.list_for_principal(principal_id)

                for membership in memberships:
                    if (
                        membership.status is not HumanWorkspaceMembershipStatus.ACTIVE
                        or membership.role is not HumanWorkspaceRole.OWNER
                    ):
                        continue

                    workspace = self._workspaces.get_workspace(membership.workspace_id)
                    if (
                        workspace is not None
                        and workspace.founding_owner_principal_id == principal_id
                    ):
                        raise ValueError(
                            "Founding OWNER must leave the workspace before "
                            "being disabled."
                        )

                    if not self._has_another_active_owner(
                        membership.workspace_id,
                        principal_id,
                    ):
                        raise ValueError(
                            "Cannot disable principal without an active OWNER "
                            "in every workspace."
                        )

            disabled = principal.model_copy(update={"status": PrincipalStatus.DISABLED})
            self._identities.update_principal(disabled)
            return disabled
