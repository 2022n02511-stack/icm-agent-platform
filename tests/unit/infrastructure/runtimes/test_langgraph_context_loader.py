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


def make_resource(
    layer: int,
    path: Path | None,
    root: Path,
) -> ContextResource:
    return ContextResource(
        layer=layer,
        path=path,
        scope="test",
        reason="test reason",
        source="test",
        permitted_root=root if path is not None else None,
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
            make_resource(2, stage_context, root),
            make_resource(0, root_context, root),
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
        (make_resource(1, outside_file, root),),
    )

    with pytest.raises(ValueError, match="escapes its permitted filesystem root"):
        LangGraphContextLoader().load(workspace)


def test_load_rejects_missing_context_files(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    root.mkdir()

    missing_file = root / "missing.md"
    workspace = make_workspace(
        root,
        (make_resource(1, missing_file, root),),
    )

    with pytest.raises(FileNotFoundError):
        LangGraphContextLoader().load(workspace)


def test_load_rejects_symlinked_context_file(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    root.mkdir()

    outside_file = tmp_path / "outside.md"
    outside_file.write_text("Outside content", encoding="utf-8")

    linked_file = root / "linked.md"
    linked_file.symlink_to(outside_file)

    workspace = make_workspace(root, (make_resource(1, linked_file, root),))

    with pytest.raises(OSError):
        LangGraphContextLoader().load(workspace)


def test_load_rejects_symlinked_context_directory(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    root.mkdir()

    outside_dir = tmp_path / "outside"
    outside_dir.mkdir()
    outside_file = outside_dir / "context.md"
    outside_file.write_text("Outside content", encoding="utf-8")

    linked_dir = root / "linked"
    linked_dir.symlink_to(outside_dir, target_is_directory=True)

    workspace = make_workspace(
        root,
        (make_resource(1, linked_dir / "context.md", root),),
    )

    with pytest.raises(OSError):
        LangGraphContextLoader().load(workspace)


def test_load_rejects_directory_as_context_resource(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    root.mkdir()

    directory = root / "context"
    directory.mkdir()

    workspace = make_workspace(root, (make_resource(1, directory, root),))

    with pytest.raises(ValueError, match="not a regular file"):
        LangGraphContextLoader().load(workspace)


def test_load_reads_methodology_resource_from_its_permitted_root(
    tmp_path: Path,
) -> None:
    workspace_root = tmp_path / "workspace"
    workspace_root.mkdir()

    methodology_root = tmp_path / "methodology"
    core_dir = methodology_root / "_core"
    core_dir.mkdir(parents=True)

    convention_file = core_dir / "CONVENTIONS.md"
    convention_file.write_text("Methodology conventions", encoding="utf-8")

    workspace = make_workspace(
        workspace_root,
        (
            make_resource(
                3,
                convention_file,
                methodology_root,
            ),
        ),
    )

    result = LangGraphContextLoader().load(workspace)

    assert "Methodology conventions" in result
    assert "Context resource: _core/CONVENTIONS.md" in result
