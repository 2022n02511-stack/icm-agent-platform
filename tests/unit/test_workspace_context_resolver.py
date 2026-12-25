"""Tests for resolving ICM workspace context-loading instructions."""

from pathlib import Path

import pytest

from icm_platform.application.workspace_context import (
    ContextDiagnostic,
    WorkspaceContextPlan,
    WorkspaceContextResolver,
)
from icm_platform.infrastructure.workspaces import WorkspaceDiscoveryService


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    root = tmp_path / "workspace"
    files = {
        "CLAUDE.md": "# Agent\n",
        "CONTEXT.md": "# Workspace\n",
        "stages/01-discovery/CONTEXT.md": (
            "# Discovery\n\n"
            "## Inputs\n\n"
            "| Source | File/Location | Section/Scope | Why |\n"
            "|---|---|---|---|\n"
            "| Reference | ../../references/guide.md | Full file | Guidance |\n"
            "| User | (conversation) | Full context | User input |\n"
        ),
        "references/guide.md": "# Guide\n",
        "stages/01-discovery/output/result.md": "# Result\n",
    }

    for relative, content in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    return root


class FilesystemTextReader:
    def read_text(self, path: Path) -> str:
        return path.read_text(encoding="utf-8")


@pytest.fixture
def resolver() -> WorkspaceContextResolver:
    return WorkspaceContextResolver(
        discovery_reader=WorkspaceDiscoveryService(),
        text_reader=FilesystemTextReader(),
    )


def test_resolves_workspace_and_stage_layers(
    workspace: Path, resolver: WorkspaceContextResolver
) -> None:
    plan = resolver.resolve(
        workspace_root=workspace,
        stage="01-discovery",
    )

    assert isinstance(plan, WorkspaceContextPlan)
    assert [resource.layer for resource in plan.resources[:3]] == [0, 1, 2]
    assert [resource.path for resource in plan.resources[:3]] == [
        (workspace / "CLAUDE.md").resolve(),
        (workspace / "CONTEXT.md").resolve(),
        (workspace / "stages/01-discovery/CONTEXT.md").resolve(),
    ]


def test_resolves_declared_file_and_preserves_scope(
    workspace: Path, resolver: WorkspaceContextResolver
) -> None:
    plan = resolver.resolve(
        workspace_root=workspace,
        stage="01-discovery",
    )

    resource = next(
        item
        for item in plan.resources
        if item.path == (workspace / "references/guide.md").resolve()
    )

    assert resource.layer == 3
    assert resource.scope == "Full file"
    assert resource.reason == "Guidance"


def test_preserves_conversation_input_as_external_resource(
    workspace: Path,
    resolver: WorkspaceContextResolver,
) -> None:
    plan = resolver.resolve(
        workspace_root=workspace,
        stage="01-discovery",
    )

    conversation = [item for item in plan.resources if item.source == "(conversation)"]

    assert len(conversation) == 1
    assert conversation[0].scope == "Full context"
    assert not plan.diagnostics


def test_reports_unresolved_input_without_failing(
    workspace: Path,
    resolver: WorkspaceContextResolver,
) -> None:
    stage_context = workspace / "stages/01-discovery/CONTEXT.md"
    stage_context.write_text(
        "# Discovery\n\n"
        "## Inputs\n\n"
        "| Source | File/Location | Section/Scope | Why |\n"
        "|---|---|---|---|\n"
        "| Reference | ../../references/missing.md | Full file | Missing example |\n",
        encoding="utf-8",
    )

    plan = resolver.resolve(
        workspace_root=workspace,
        stage="01-discovery",
    )

    assert len(plan.diagnostics) == 1
    assert isinstance(plan.diagnostics[0], ContextDiagnostic)
    assert plan.diagnostics[0].location == "../../references/missing.md"


def test_rejects_unknown_stage(
    workspace: Path, resolver: WorkspaceContextResolver
) -> None:
    with pytest.raises(ValueError, match="stage"):
        resolver.resolve(
            workspace_root=workspace,
            stage="99-unknown",
        )


def test_resolves_methodology_root_reference(
    workspace: Path,
    tmp_path: Path,
    resolver: WorkspaceContextResolver,
) -> None:
    methodology_root = tmp_path / "methodology"
    core_file = methodology_root / "_core" / "CONVENTIONS.md"
    core_file.parent.mkdir(parents=True)
    core_file.write_text("# Core conventions\n", encoding="utf-8")

    stage_context = workspace / "stages/01-discovery/CONTEXT.md"
    stage_context.write_text(
        "# Discovery\n\n"
        "## Inputs\n\n"
        "| Source | File/Location | Section/Scope | Why |\n"
        "|---|---|---|---|\n"
        '| Core | /_core/CONVENTIONS.md | "Pattern 1: Stage Contracts" | Rules |\n',
        encoding="utf-8",
    )

    plan = resolver.resolve(
        workspace_root=workspace,
        stage="01-discovery",
        methodology_root=methodology_root,
    )

    resource = next(item for item in plan.resources if item.path == core_file)

    assert resource.layer == 3
    assert resource.scope == '"Pattern 1: Stage Contracts"'


def test_expands_directory_input_deterministically(
    workspace: Path, resolver: WorkspaceContextResolver
) -> None:
    output = workspace / "stages/01-discovery/output"
    (output / "nested").mkdir()
    (output / "a.md").write_text("A", encoding="utf-8")
    (output / "nested/b.md").write_text("B", encoding="utf-8")

    stage_context = workspace / "stages/01-discovery/CONTEXT.md"
    stage_context.write_text(
        "# Discovery\n\n"
        "## Inputs\n\n"
        "| Source | File/Location | Section/Scope | Why |\n"
        "|---|---|---|---|\n"
        "| Previous | output/ | All files | Prior work |\n",
        encoding="utf-8",
    )

    plan = resolver.resolve(
        workspace_root=workspace,
        stage="01-discovery",
    )

    paths = [item.path for item in plan.resources if item.layer == 4]

    assert paths == [
        (output / "a.md").resolve(),
        (output / "nested/b.md").resolve(),
        (output / "result.md").resolve(),
    ]


def test_expands_glob_input_deterministically(
    workspace: Path, resolver: WorkspaceContextResolver
) -> None:
    templates = workspace / "_core" / "templates"
    templates.mkdir(parents=True)
    (templates / "b.md").write_text("B", encoding="utf-8")
    (templates / "a.md").write_text("A", encoding="utf-8")

    stage_context = workspace / "stages/01-discovery/CONTEXT.md"
    stage_context.write_text(
        "# Discovery\n\n"
        "## Inputs\n\n"
        "| Source | File/Location | Section/Scope | Why |\n"
        "|---|---|---|---|\n"
        "| Template | ../../_core/templates/*.md | Full file | Template |\n",
        encoding="utf-8",
    )

    plan = resolver.resolve(
        workspace_root=workspace,
        stage="01-discovery",
    )

    paths = [item.path for item in plan.resources if item.layer == 3]

    assert paths == [
        (templates / "a.md").resolve(),
        (templates / "b.md").resolve(),
    ]


def test_supports_nonsequential_stage_output_references(
    workspace: Path,
    resolver: WorkspaceContextResolver,
) -> None:
    earlier_output = workspace / "stages/01-discovery/output/workflow-map.md"
    later_stage = workspace / "stages/05-validation"
    later_stage.mkdir(parents=True)
    (later_stage / "CONTEXT.md").write_text(
        "# Validation\n\n"
        "## Inputs\n\n"
        "| Source | File/Location | Section/Scope | Why |\n"
        "|---|---|---|---|\n"
        "| Discovery | ../01-discovery/output/workflow-map.md | "
        "Full file | Original map |\n",
        encoding="utf-8",
    )
    earlier_output.parent.mkdir(parents=True, exist_ok=True)
    earlier_output.write_text("# Workflow map\n", encoding="utf-8")

    plan = resolver.resolve(
        workspace_root=workspace,
        stage="05-validation",
    )

    assert any(
        item.path == earlier_output.resolve() and item.layer == 4
        for item in plan.resources
    )


def test_rejects_stage_path_traversal(
    workspace: Path, resolver: WorkspaceContextResolver
) -> None:
    with pytest.raises(ValueError, match="stage"):
        resolver.resolve(workspace_root=workspace, stage="../../outside")


def test_does_not_resolve_reference_outside_workspace(
    workspace: Path, resolver: WorkspaceContextResolver, tmp_path: Path
) -> None:
    outside = tmp_path / "outside.md"
    outside.write_text("Sensitive", encoding="utf-8")
    stage_context = workspace / "stages/01-discovery/CONTEXT.md"
    stage_context.write_text(
        "# Discovery\n\n## Inputs\n\n"
        "| Source | File/Location | Section/Scope | Why |\n"
        "|---|---|---|---|\n"
        "| External | ../../../../outside.md | Full file | Not allowed |\n",
        encoding="utf-8",
    )

    plan = resolver.resolve(workspace_root=workspace, stage="01-discovery")

    assert outside.resolve() not in [item.path for item in plan.resources]
    assert any(item.location == "../../../../outside.md" for item in plan.diagnostics)


def test_does_not_resolve_symlinked_reference(
    workspace: Path, resolver: WorkspaceContextResolver, tmp_path: Path
) -> None:
    outside = tmp_path / "outside.md"
    outside.write_text("External", encoding="utf-8")
    (workspace / "references/external.md").symlink_to(outside)
    stage_context = workspace / "stages/01-discovery/CONTEXT.md"
    stage_context.write_text(
        "# Discovery\n\n## Inputs\n\n"
        "| Source | File/Location | Section/Scope | Why |\n"
        "|---|---|---|---|\n"
        "| Reference | ../../references/external.md | Full file | Link |\n",
        encoding="utf-8",
    )

    plan = resolver.resolve(workspace_root=workspace, stage="01-discovery")

    assert outside.resolve() not in [item.path for item in plan.resources]
    assert any(
        item.location == "../../references/external.md" for item in plan.diagnostics
    )


def test_does_not_allow_methodology_reference_to_escape_root(
    workspace: Path, resolver: WorkspaceContextResolver, tmp_path: Path
) -> None:
    methodology_root = tmp_path / "methodology"
    methodology_root.mkdir()
    outside = tmp_path / "outside.md"
    outside.write_text("External", encoding="utf-8")
    stage_context = workspace / "stages/01-discovery/CONTEXT.md"
    stage_context.write_text(
        "# Discovery\n\n## Inputs\n\n"
        "| Source | File/Location | Section/Scope | Why |\n"
        "|---|---|---|---|\n"
        "| Core | /_core/../../outside.md | Full file | Escape |\n",
        encoding="utf-8",
    )

    plan = resolver.resolve(
        workspace_root=workspace,
        stage="01-discovery",
        methodology_root=methodology_root,
    )

    assert outside.resolve() not in [item.path for item in plan.resources]
    assert any(item.location == "/_core/../../outside.md" for item in plan.diagnostics)


def test_reports_malformed_input_rows_without_discarding_valid_rows(
    workspace: Path,
    resolver: WorkspaceContextResolver,
) -> None:
    stage_context = workspace / "stages/01-discovery/CONTEXT.md"
    stage_context.write_text(
        "# Discovery\n\n"
        "## Inputs\n\n"
        "| Source | File/Location | Section/Scope | Why |\n"
        "|---|---|---|---|\n"
        "| Reference | ../../references/guide.md | Full file | Guidance |\n"
        "| Malformed | ../../references/missing.md | Missing reason |\n",
        encoding="utf-8",
    )

    plan = resolver.resolve(workspace_root=workspace, stage="01-discovery")

    assert any(
        item.path == (workspace / "references/guide.md").resolve()
        for item in plan.resources
    )
    assert len(plan.diagnostics) == 1
    assert plan.diagnostics[0].location == "Inputs"
    assert "malformed" in plan.diagnostics[0].message.lower()
