"""Prepare an isolated, stage-specific workspace for execution."""

from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Protocol

from icm_platform.application.execution_preparation import (
    ResolvedExecutionContext,
)
from icm_platform.application.workspace_context import (
    WorkspaceContextPlan,
    WorkspaceContextResolver,
)
from icm_platform.domain.workspaces import WorkspaceSnapshot


class WorkspaceMaterializer(Protocol):
    """Materialize an immutable workspace snapshot."""

    def materialize(
        self,
        snapshot: WorkspaceSnapshot,
        destination: Path,
    ) -> Path: ...

    def cleanup(self, destination: Path) -> None: ...


@dataclass(frozen=True, slots=True)
class PreparedExecutionWorkspace:
    """Materialized workspace and its resolved ICM context."""

    workspace_root: Path
    context_plan: WorkspaceContextPlan


class ExecutionWorkspacePreparationApplicationService:
    """Prepare an isolated workspace and resolve its selected stage context."""

    def __init__(
        self,
        *,
        workspace_materializer: WorkspaceMaterializer,
        context_resolver: WorkspaceContextResolver,
    ) -> None:
        self._workspace_materializer = workspace_materializer
        self._context_resolver = context_resolver

    def prepare(
        self,
        resolved_context: ResolvedExecutionContext,
        *,
        stage_path: str | None,
        destination: Path,
        methodology_root: Path | None = None,
    ) -> PreparedExecutionWorkspace:
        """Materialize the pinned snapshot and resolve the selected stage."""

        stage = self._resolve_stage_identifier(stage_path)

        workspace_root = self._workspace_materializer.materialize(
            resolved_context.workspace_snapshot,
            destination,
        )

        try:
            context_plan = self._context_resolver.resolve(
                workspace_root=workspace_root,
                stage=stage,
                methodology_root=methodology_root,
            )
        except BaseException as preparation_error:
            try:
                self._workspace_materializer.cleanup(workspace_root)
            except Exception as cleanup_error:
                preparation_error.add_note(
                    "Workspace cleanup also failed: "
                    f"{type(cleanup_error).__name__}: {cleanup_error}"
                )
            raise

        return PreparedExecutionWorkspace(
            workspace_root=workspace_root,
            context_plan=context_plan,
        )

    @staticmethod
    def _resolve_stage_identifier(stage_path: str | None) -> str:
        if stage_path is None:
            raise ValueError(
                "A stage path is required for execution workspace preparation."
            )

        if "\\\\" in stage_path:
            raise ValueError("Stage path must use POSIX separators.")

        path = PurePosixPath(stage_path)

        if (
            path.is_absolute()
            or len(path.parts) != 2
            or path.parts[0] != "stages"
            or path.as_posix() != stage_path
            or path.parts[1] in {"", ".", ".."}
        ):
            raise ValueError("Stage path must be a canonical direct child of stages/.")

        return path.parts[1]

    def cleanup(self, workspace: PreparedExecutionWorkspace) -> None:
        """Clean up a prepared execution workspace."""
        self._workspace_materializer.cleanup(workspace.workspace_root)
