"""Tests for LangGraph workspace context loading."""

from pathlib import Path

import pytest

from icm_platform.application.execution_workspace_preparation import (
    PreparedExecutionWorkspace,
)
from icm_platform.application.workspace_context import (
    ContextResource,
    WorkspaceContextPlan,
)
from icm_platform.infrastructure.runtimes.langgraph.context_loader import (
    LangGraphContextLoader,
)


def make_workspace(
    root: Path,
    resources: tuple[ContextResource, ...],
) -> PreparedExecutionWorkspace:
    return PreparedExecutionWorkspace(
        workspace_root=root,
        context_plan=WorkspaceContextPlan(
            resources=resources,
            diagnostics=(),
        ),
    )


def make_resource(layer: int, path: Path) -> ContextResource:
    return ContextResource(
        layer=layer,
        path=path,
        scope="global",
        reason="Test context",
        source="test",
    )


def test_loads_context_resources_in_layer_order(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    root.mkdir()

    root_context = root / "AGENTS.md"
    root_context.write_text("Root instructions", encoding="utf-8")

    stage_context = root / "stages" / "01-research" / "CONTEXT.md"
    stage_context.parent.mkdir(parents=True)
    stage_context.write_text("Stage instructions", encoding="utf-8")

    workspace = make_workspace(
        root,
        (
            make_resource(2, stage_context),
            make_resource(0, root_context),
        ),
    )

    result = LangGraphContextLoader().load(workspace)

    assert result.index("Root instructions") < result.index("Stage instructions")
    assert "Layer: 0" in result
    assert "Layer: 2" in result


def test_load_skips_resources_without_a_file_path(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    root.mkdir()

    conversation_resource = ContextResource(
        layer=3,
        path=None,
        scope="conversation",
        reason="Conversation context",
        source="test",
    )

    workspace = make_workspace(root, (conversation_resource,))

    assert LangGraphContextLoader().load(workspace) == ""


def test_load_rejects_resources_outside_workspace(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    root.mkdir()

    outside_file = tmp_path / "outside.md"
    outside_file.write_text("Outside content", encoding="utf-8")

    workspace = make_workspace(
        root,
        (make_resource(1, outside_file),),
    )

    with pytest.raises(ValueError, match="escapes the prepared workspace"):
        LangGraphContextLoader().load(workspace)


def test_load_rejects_missing_context_files(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    root.mkdir()

    missing_file = root / "missing.md"
    workspace = make_workspace(
        root,
        (make_resource(1, missing_file),),
    )

    with pytest.raises(FileNotFoundError):
        LangGraphContextLoader().load(workspace)
