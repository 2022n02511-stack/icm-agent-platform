"""Application service for human workspace membership and governance."""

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
    HumanWorkspaceMembershipStatus,
    HumanWorkspaceRole,
    Workspace,
    WorkspaceStatus,
)


class WorkspaceRepository(Protocol):
    def get_workspace(self, workspace_id: WorkspaceId) -> Workspace | None: ...

    def save_workspace(self, workspace: Workspace) -> None: ...


class MembershipRepository(Protocol):
    def get_for_principal(
        self,
        workspace_id: WorkspaceId,
        principal_id: PrincipalId,
    ) -> HumanWorkspaceMembership | None: ...

    def list_for_workspace(
        self,
        workspace_id: WorkspaceId,
    ) -> tuple[HumanWorkspaceMembership, ...]: ...

    def create(self, membership: HumanWorkspaceMembership) -> None: ...

    def update(self, membership: HumanWorkspaceMembership) -> None: ...


class IdentityRepository(Protocol):
    def get_principal(self, principal_id: PrincipalId) -> Principal | None: ...


class UnitOfWork(Protocol):
    def __call__(
        self,
        *,
        write: bool = False,
    ) -> AbstractContextManager[None]: ...


class HumanWorkspaceMembershipApplicationService:
    """Enforce human workspace membership and governance rules."""

    def __init__(
        self,
        *,
        workspace_repository: WorkspaceRepository,
        membership_repository: MembershipRepository,
        identity_repository: IdentityRepository,
        unit_of_work: UnitOfWork,
        membership_id_factory: Callable[[], HumanWorkspaceMembershipId],
        clock: Callable[[], Timestamp],
    ) -> None:
        self._workspaces = workspace_repository
        self._memberships = membership_repository
        self._identities = identity_repository
        self._unit_of_work = unit_of_work
        self._membership_id_factory = membership_id_factory
        self._clock = clock

    def _require_active_workspace(self, workspace_id: WorkspaceId) -> Workspace:
        workspace = self._workspaces.get_workspace(workspace_id)
        if workspace is None:
            raise ValueError("Workspace does not exist.")
        if workspace.status is not WorkspaceStatus.ACTIVE:
            raise ValueError("Workspace is archived.")
        return workspace

    def _require_human_principal(self, principal_id: PrincipalId) -> Principal:
        principal = self._identities.get_principal(principal_id)
        if principal is None:
            raise ValueError("Principal does not exist.")
        if principal.type is not PrincipalType.HUMAN:
            raise ValueError("Workspace membership requires a human principal.")
        if principal.status is not PrincipalStatus.ACTIVE:
            raise ValueError("Principal is disabled.")
        return principal

    def _require_active_membership(
        self,
        workspace_id: WorkspaceId,
        principal_id: PrincipalId,
    ) -> HumanWorkspaceMembership:
        self._require_human_principal(principal_id)
        membership = self._memberships.get_for_principal(
            workspace_id,
            principal_id,
        )
        if (
            membership is None
            or membership.status is not HumanWorkspaceMembershipStatus.ACTIVE
        ):
            raise ValueError("Active workspace membership required.")
        return membership

    @staticmethod
    def _require_owner_or_admin(
        membership: HumanWorkspaceMembership,
    ) -> None:
        if membership.role not in {
            HumanWorkspaceRole.OWNER,
            HumanWorkspaceRole.ADMIN,
        }:
            raise PermissionError("Workspace OWNER or ADMIN role required.")

    @staticmethod
    def _require_owner(membership: HumanWorkspaceMembership) -> None:
        if membership.role is not HumanWorkspaceRole.OWNER:
            raise PermissionError("Workspace OWNER role required.")

    def _active_owners(
        self,
        workspace_id: WorkspaceId,
    ) -> tuple[HumanWorkspaceMembership, ...]:
        owners = []
        for membership in self._memberships.list_for_workspace(workspace_id):
            if (
                membership.status is not HumanWorkspaceMembershipStatus.ACTIVE
                or membership.role is not HumanWorkspaceRole.OWNER
            ):
                continue

            principal = self._identities.get_principal(membership.principal_id)
            if (
                principal is not None
                and principal.type is PrincipalType.HUMAN
                and principal.status is PrincipalStatus.ACTIVE
            ):
                owners.append(membership)

        return tuple(owners)

    def _require_another_active_owner(
        self,
        workspace_id: WorkspaceId,
        departing_principal_id: PrincipalId,
    ) -> None:
        if not any(
            owner.principal_id != departing_principal_id
            for owner in self._active_owners(workspace_id)
        ):
            raise ValueError("Workspace must retain at least one active OWNER.")

    def add_member(
        self,
        workspace_id: WorkspaceId,
        actor_principal_id: PrincipalId,
        target_principal_id: PrincipalId,
        role: HumanWorkspaceRole,
    ) -> HumanWorkspaceMembership:
        """Add a human member or reactivate an existing membership."""
        with self._unit_of_work(write=True):
            workspace = self._require_active_workspace(workspace_id)
            actor = self._require_active_membership(
                workspace_id,
                actor_principal_id,
            )
            self._require_owner_or_admin(actor)

            if actor.role is HumanWorkspaceRole.ADMIN and role not in {
                HumanWorkspaceRole.EDITOR,
                HumanWorkspaceRole.VIEWER,
            }:
                raise PermissionError("ADMIN cannot assign OWNER or ADMIN roles.")

            self._require_human_principal(target_principal_id)

            existing = self._memberships.get_for_principal(
                workspace_id,
                target_principal_id,
            )
            now = self._clock()

            if existing is not None:
                if existing.status is HumanWorkspaceMembershipStatus.ACTIVE:
                    raise ValueError("Principal is already an active workspace member.")

                if actor.role is HumanWorkspaceRole.ADMIN and existing.role in {
                    HumanWorkspaceRole.OWNER,
                    HumanWorkspaceRole.ADMIN,
                }:
                    raise PermissionError(
                        "ADMIN cannot reactivate revoked OWNER or ADMIN memberships."
                    )

                if target_principal_id == workspace.founding_owner_principal_id:
                    if role is not HumanWorkspaceRole.OWNER:
                        raise PermissionError(
                            "The founding OWNER must be reactivated as OWNER."
                        )
                    if actor.role is not HumanWorkspaceRole.OWNER:
                        raise PermissionError(
                            "Only an OWNER can reactivate the founding OWNER."
                        )

                updated = existing.model_copy(
                    update={
                        "role": role,
                        "status": HumanWorkspaceMembershipStatus.ACTIVE,
                        "updated_at": now,
                    }
                )
                self._memberships.update(updated)
                return updated

            membership = HumanWorkspaceMembership(
                id=self._membership_id_factory(),
                workspace_id=workspace_id,
                principal_id=target_principal_id,
                role=role,
                status=HumanWorkspaceMembershipStatus.ACTIVE,
                created_at=now,
                updated_at=now,
            )
            self._memberships.create(membership)
            return membership

    def change_role(
        self,
        workspace_id: WorkspaceId,
        actor_principal_id: PrincipalId,
        target_principal_id: PrincipalId,
        role: HumanWorkspaceRole,
    ) -> HumanWorkspaceMembership:
        """Change a member's role subject to workspace governance."""
        with self._unit_of_work(write=True):
            workspace = self._require_active_workspace(workspace_id)
            actor = self._require_active_membership(
                workspace_id,
                actor_principal_id,
            )
            self._require_owner_or_admin(actor)

            target = self._memberships.get_for_principal(
                workspace_id,
                target_principal_id,
            )
            if (
                target is None
                or target.status is not HumanWorkspaceMembershipStatus.ACTIVE
            ):
                raise ValueError("Active target membership required.")

            if role is HumanWorkspaceRole.OWNER:
                self._require_human_principal(target_principal_id)

            if actor.role is HumanWorkspaceRole.ADMIN:
                if target.role in {
                    HumanWorkspaceRole.OWNER,
                    HumanWorkspaceRole.ADMIN,
                }:
                    raise PermissionError(
                        "ADMIN cannot change OWNER or ADMIN memberships."
                    )
                if role in {
                    HumanWorkspaceRole.OWNER,
                    HumanWorkspaceRole.ADMIN,
                }:
                    raise PermissionError("ADMIN cannot assign OWNER or ADMIN roles.")

            if (
                target.principal_id == workspace.founding_owner_principal_id
                and role is not HumanWorkspaceRole.OWNER
            ):
                raise PermissionError(
                    "The founding OWNER cannot be demoted through role changes."
                )

            if (
                target.role is HumanWorkspaceRole.OWNER
                and role is not HumanWorkspaceRole.OWNER
            ):
                self._require_another_active_owner(
                    workspace_id,
                    target_principal_id,
                )

            updated = target.model_copy(
                update={"role": role, "updated_at": self._clock()}
            )
            self._memberships.update(updated)
            return updated

    def revoke_member(
        self,
        workspace_id: WorkspaceId,
        actor_principal_id: PrincipalId,
        target_principal_id: PrincipalId,
    ) -> HumanWorkspaceMembership:
        """Revoke membership or allow a member to leave voluntarily."""
        with self._unit_of_work(write=True):
            workspace = self._require_active_workspace(workspace_id)
            actor = self._require_active_membership(
                workspace_id,
                actor_principal_id,
            )
            target = self._memberships.get_for_principal(
                workspace_id,
                target_principal_id,
            )
            if (
                target is None
                or target.status is not HumanWorkspaceMembershipStatus.ACTIVE
            ):
                raise ValueError("Active target membership required.")

            is_self_revocation = actor_principal_id == target_principal_id

            if not is_self_revocation:
                self._require_owner_or_admin(actor)

                if actor.role is HumanWorkspaceRole.ADMIN:
                    if target.role in {
                        HumanWorkspaceRole.OWNER,
                        HumanWorkspaceRole.ADMIN,
                    }:
                        raise PermissionError(
                            "ADMIN cannot revoke OWNER or ADMIN memberships."
                        )

                if target.principal_id == workspace.founding_owner_principal_id:
                    raise PermissionError(
                        "The founding OWNER cannot be revoked by another member."
                    )

            if target.role is HumanWorkspaceRole.OWNER:
                self._require_another_active_owner(
                    workspace_id,
                    target_principal_id,
                )

            revoked = target.model_copy(
                update={
                    "status": HumanWorkspaceMembershipStatus.REVOKED,
                    "updated_at": self._clock(),
                }
            )
            self._memberships.update(revoked)
            return revoked

    def transfer_ownership(
        self,
        workspace_id: WorkspaceId,
        actor_principal_id: PrincipalId,
        target_principal_id: PrincipalId,
    ) -> HumanWorkspaceMembership:
        """Grant OWNER status to another active workspace member."""
        with self._unit_of_work(write=True):
            self._require_active_workspace(workspace_id)
            actor = self._require_active_membership(
                workspace_id,
                actor_principal_id,
            )
            self._require_owner(actor)

            target = self._memberships.get_for_principal(
                workspace_id,
                target_principal_id,
            )
            if (
                target is None
                or target.status is not HumanWorkspaceMembershipStatus.ACTIVE
            ):
                raise ValueError("Active target membership required.")

            if target.role is HumanWorkspaceRole.OWNER:
                raise ValueError("Target is already an OWNER.")

            self._require_human_principal(target_principal_id)

            updated = target.model_copy(
                update={
                    "role": HumanWorkspaceRole.OWNER,
                    "updated_at": self._clock(),
                }
            )
            self._memberships.update(updated)
            return updated

    def archive_workspace(
        self,
        workspace_id: WorkspaceId,
        actor_principal_id: PrincipalId,
    ) -> Workspace:
        """Archive a workspace without deleting its data."""
        with self._unit_of_work(write=True):
            workspace = self._require_active_workspace(workspace_id)
            actor = self._require_active_membership(
                workspace_id,
                actor_principal_id,
            )
            self._require_owner(actor)

            archived = workspace.model_copy(update={"status": WorkspaceStatus.ARCHIVED})
            self._workspaces.save_workspace(archived)
            return archived

    def restore_workspace(
        self,
        workspace_id: WorkspaceId,
        actor_principal_id: PrincipalId,
    ) -> Workspace:
        """Restore an archived workspace."""
        with self._unit_of_work(write=True):
            workspace = self._workspaces.get_workspace(workspace_id)
            if workspace is None:
                raise ValueError("Workspace does not exist.")
            if workspace.status is not WorkspaceStatus.ARCHIVED:
                raise ValueError("Workspace is not archived.")

            actor = self._require_active_membership(
                workspace_id,
                actor_principal_id,
            )
            self._require_owner(actor)

            restored = workspace.model_copy(update={"status": WorkspaceStatus.ACTIVE})
            self._workspaces.save_workspace(restored)
            return restored
