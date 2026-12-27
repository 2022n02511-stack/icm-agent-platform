"""Tests for preparing isolated execution workspaces."""

from pathlib import Path
from typing import cast

import pytest

from icm_platform.application.execution_preparation import (
    ResolvedExecutionContext,
)
from icm_platform.application.execution_workspace_preparation import (
    ExecutionWorkspacePreparationApplicationService,
)
from icm_platform.application.workspace_context import WorkspaceContextPlan
from icm_platform.domain.executions import ExecutionRequest, WorkspaceCapture
from icm_platform.domain.primitives import (
    AgentRevisionId,
    ModelConfigSnapshotId,
    RuntimeId,
    RuntimeRevisionId,
    TaskRevisionId,
    WorkspaceSnapshotId,
)
from icm_platform.domain.workspaces import WorkspaceSnapshot


def make_request(**overrides: object) -> ExecutionRequest:
    values: dict[str, object] = {
        "agent_revision_id": AgentRevisionId("agent-revision-1"),
        "task_revision_id": TaskRevisionId("task-revision-1"),
        "runtime_id": RuntimeId("runtime-1"),
        "runtime_revision_id": RuntimeRevisionId("runtime-revision-1"),
        "model_config_snapshot_id": ModelConfigSnapshotId("model-config-1"),
        "workspace_capture": WorkspaceCapture(
            snapshot_id=WorkspaceSnapshotId("workspace-snapshot-1"),
        ),
        "input": {"topic": "agent architectures"},
        "stage_path": "stages/01-research",
    }
    values.update(overrides)
    return ExecutionRequest(**values)


def make_snapshot() -> WorkspaceSnapshot:
    from datetime import UTC, datetime

    from icm_platform.domain.primitives import WorkspaceId

    return WorkspaceSnapshot(
        id=WorkspaceSnapshotId("workspace-snapshot-1"),
        workspace_id=WorkspaceId("workspace-1"),
        version=1,
        content_digest="a" * 64,
        created_at=datetime(2026, 12, 26, tzinfo=UTC),
    )


def make_resolved_context(
    snapshot: WorkspaceSnapshot,
) -> ResolvedExecutionContext:
    from types import SimpleNamespace

    return cast(
        ResolvedExecutionContext,
        SimpleNamespace(workspace_snapshot=snapshot),
    )


class FakeMaterializer:
    def __init__(self, result: Path | None = None) -> None:
        self.result = result
        self.calls: list[tuple[WorkspaceSnapshot, Path]] = []
        self.cleanup_calls: list[Path] = []
        self.error: Exception | None = None
        self.cleanup_error: Exception | None = None

    def materialize(
        self,
        snapshot: WorkspaceSnapshot,
        destination: Path,
    ) -> Path:
        self.calls.append((snapshot, destination))
        if self.error is not None:
            raise self.error
        if self.result is not None:
            return self.result
        return destination

    def cleanup(self, destination: Path) -> None:
        self.cleanup_calls.append(destination)
        if self.cleanup_error is not None:
            raise self.cleanup_error


class FakeContextResolver:
    def __init__(self) -> None:
        self.calls: list[tuple[Path, str, Path | None]] = []
        self.result = WorkspaceContextPlan(resources=(), diagnostics=())
        self.error: Exception | None = None

    def resolve(
        self,
        workspace_root: Path,
        stage: str,
        methodology_root: Path | None = None,
    ) -> WorkspaceContextPlan:
        self.calls.append((workspace_root, stage, methodology_root))
        if self.error is not None:
            raise self.error
        return self.result


@pytest.fixture
def preparation_dependencies(tmp_path: Path):
    snapshot = make_snapshot()
    materialized_path = tmp_path / "materialized-workspace"
    materializer = FakeMaterializer(result=materialized_path)
    resolver = FakeContextResolver()

    # The application service depends on the materialization abstraction.
    service = ExecutionWorkspacePreparationApplicationService(
        workspace_materializer=materializer,
        context_resolver=resolver,
    )

    return (
        service,
        make_resolved_context(snapshot),
        snapshot,
        materializer,
        resolver,
        materialized_path,
    )


def test_materializes_the_pinned_workspace_snapshot(
    preparation_dependencies,
    tmp_path: Path,
) -> None:
    service, context, snapshot, materializer, _, materialized_path = (
        preparation_dependencies
    )
    destination = tmp_path / "execution"

    service.prepare(
        context,
        stage_path="stages/01-research",
        destination=destination,
    )

    assert materializer.calls == [(snapshot, destination)]
    assert materialized_path != destination or materializer.result == destination


def test_resolves_context_against_materialized_directory(
    preparation_dependencies,
    tmp_path: Path,
) -> None:
    service, context, _, _, resolver, materialized_path = preparation_dependencies

    service.prepare(
        context,
        stage_path="stages/01-research",
        destination=tmp_path / "execution",
    )

    assert resolver.calls == [
        (materialized_path, "01-research", None),
    ]


def test_passes_selected_stage_to_context_resolver(
    preparation_dependencies,
    tmp_path: Path,
) -> None:
    service, context, _, _, resolver, _ = preparation_dependencies

    service.prepare(
        context,
        stage_path="stages/02-script",
        destination=tmp_path / "execution",
    )

    assert resolver.calls[0][1] == "02-script"


def test_rejects_missing_stage_path_before_materialization(
    preparation_dependencies,
    tmp_path: Path,
) -> None:
    service, context, _, materializer, resolver, _ = preparation_dependencies

    with pytest.raises(ValueError, match="stage"):
        service.prepare(
            context,
            stage_path=None,
            destination=tmp_path / "execution",
        )

    assert materializer.calls == []
    assert resolver.calls == []


def test_does_not_resolve_context_when_materialization_fails(
    preparation_dependencies,
    tmp_path: Path,
) -> None:
    service, context, _, materializer, resolver, _ = preparation_dependencies
    materializer.error = OSError("materialization failed")

    with pytest.raises(OSError, match="materialization failed"):
        service.prepare(
            context,
            stage_path="stages/01-research",
            destination=tmp_path / "execution",
        )

    assert resolver.calls == []


def test_returns_materialized_path_and_context_plan(
    preparation_dependencies,
    tmp_path: Path,
) -> None:
    service, context, _, _, resolver, materialized_path = preparation_dependencies

    result = service.prepare(
        context,
        stage_path="stages/01-research",
        destination=tmp_path / "execution",
    )

    assert result.workspace_root == materialized_path
    assert result.context_plan == resolver.result


def test_never_resolves_context_against_original_workspace(
    preparation_dependencies,
    tmp_path: Path,
) -> None:
    service, context, _, _, resolver, materialized_path = preparation_dependencies
    original_workspace = tmp_path / "original-workspace"

    result = service.prepare(
        context,
        stage_path="stages/01-research",
        destination=tmp_path / "execution",
    )

    resolved_roots = [call[0] for call in resolver.calls]
    assert original_workspace not in resolved_roots
    assert resolved_roots == [materialized_path]
    assert result.workspace_root != original_workspace


def test_cleans_up_workspace_when_context_resolution_fails(
    preparation_dependencies,
    tmp_path: Path,
) -> None:
    service, context, _, materializer, resolver, materialized_path = (
        preparation_dependencies
    )
    resolver.error = ValueError("context resolution failed")

    with pytest.raises(ValueError, match="context resolution failed"):
        service.prepare(
            context,
            stage_path="stages/01-research",
            destination=tmp_path / "execution",
        )

    assert materializer.cleanup_calls == [materialized_path]


def test_cleanup_failure_does_not_mask_context_resolution_failure(
    preparation_dependencies,
    tmp_path: Path,
) -> None:
    service, context, _, materializer, resolver, materialized_path = (
        preparation_dependencies
    )
    original_error = ValueError("context resolution failed")
    resolver.error = original_error
    materializer.cleanup_error = OSError("workspace cleanup failed")

    with pytest.raises(ValueError, match="context resolution failed") as exc_info:
        service.prepare(
            context,
            stage_path="stages/01-research",
            destination=tmp_path / "execution",
        )

    assert exc_info.value is original_error
    assert materializer.cleanup_calls == [materialized_path]
    assert any("workspace cleanup failed" in note for note in original_error.__notes__)
