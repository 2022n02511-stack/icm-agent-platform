"""Tests for discovering existing ICM workspace structures."""

from pathlib import Path

import pytest

from icm_platform.infrastructure.workspaces.discovery import (
    WorkspaceDiscoveryService,
)


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    root = tmp_path / "example-workspace"

    files = [
        "CLAUDE.md",
        "CONTEXT.md",
        "setup/questionnaire.md",
        "shared/project-context.md",
        "references/conventions.md",
        "skills/example/SKILL.md",
        "stages/02-build/CONTEXT.md",
        "stages/02-build/references/build-guide.md",
        "stages/02-build/output/result.md",
        "stages/01-research/CONTEXT.md",
        "stages/01-research/output/research.md",
    ]

    for relative_path in files:
        file_path = root / relative_path
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_text("# Example\n", encoding="utf-8")

    return root


def test_discovers_existing_icm_workspace(workspace: Path) -> None:
    discovery = WorkspaceDiscoveryService().discover(workspace)

    assert discovery.root == workspace.resolve()
    assert discovery.entrypoint == (workspace / "CLAUDE.md").resolve()
    assert discovery.context == (workspace / "CONTEXT.md").resolve()


def test_discovers_stage_contexts_in_deterministic_order(
    workspace: Path,
) -> None:
    discovery = WorkspaceDiscoveryService().discover(workspace)

    assert discovery.stage_contexts == (
        (workspace / "stages/01-research/CONTEXT.md").resolve(),
        (workspace / "stages/02-build/CONTEXT.md").resolve(),
    )


def test_discovers_persistent_reference_files(workspace: Path) -> None:
    discovery = WorkspaceDiscoveryService().discover(workspace)

    relative_paths = {
        path.relative_to(discovery.root).as_posix()
        for path in discovery.reference_files
    }

    assert relative_paths == {
        "references/conventions.md",
        "shared/project-context.md",
        "skills/example/SKILL.md",
        "stages/02-build/references/build-guide.md",
    }


def test_discovers_stage_output_artifacts(workspace: Path) -> None:
    discovery = WorkspaceDiscoveryService().discover(workspace)

    relative_paths = {
        path.relative_to(discovery.root).as_posix() for path in discovery.artifact_files
    }

    assert relative_paths == {
        "stages/01-research/output/research.md",
        "stages/02-build/output/result.md",
    }


def test_discovers_all_regular_files_in_sorted_order(
    workspace: Path,
) -> None:
    discovery = WorkspaceDiscoveryService().discover(workspace)

    relative_paths = [
        path.relative_to(discovery.root).as_posix() for path in discovery.files
    ]

    assert relative_paths == sorted(relative_paths)
    assert len(relative_paths) == 11


def test_manifest_is_optional(workspace: Path) -> None:
    discovery = WorkspaceDiscoveryService().discover(workspace)

    assert discovery.manifest is None


def test_discovers_optional_agent_manifest(workspace: Path) -> None:
    manifest = workspace / "agent.yaml"
    manifest.write_text("runtime: example\n", encoding="utf-8")

    discovery = WorkspaceDiscoveryService().discover(workspace)

    assert discovery.manifest == manifest.resolve()


def test_workspace_without_icm_entry_files_is_discoverable(
    tmp_path: Path,
) -> None:
    root = tmp_path / "minimal-workspace"
    root.mkdir()

    discovery = WorkspaceDiscoveryService().discover(root)

    assert discovery.root == root.resolve()
    assert discovery.entrypoint is None
    assert discovery.context is None
    assert discovery.stage_contexts == ()
    assert discovery.files == ()


def test_rejects_missing_workspace(tmp_path: Path) -> None:
    missing = tmp_path / "missing"

    with pytest.raises(FileNotFoundError):
        WorkspaceDiscoveryService().discover(missing)


def test_rejects_file_instead_of_workspace_directory(
    tmp_path: Path,
) -> None:
    file_path = tmp_path / "not-a-workspace"
    file_path.write_text("not a directory", encoding="utf-8")

    with pytest.raises(NotADirectoryError):
        WorkspaceDiscoveryService().discover(file_path)


def test_does_not_follow_symlinked_files_outside_workspace(
    workspace: Path,
    tmp_path: Path,
) -> None:
    outside = tmp_path / "secret.md"
    outside.write_text("outside content", encoding="utf-8")

    link = workspace / "outside.md"
    link.symlink_to(outside)

    discovery = WorkspaceDiscoveryService().discover(workspace)

    assert link not in discovery.files
    assert all(path.is_relative_to(discovery.root) for path in discovery.files)


def test_does_not_follow_symlinked_directories_outside_workspace(
    workspace: Path,
    tmp_path: Path,
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.md").write_text("outside", encoding="utf-8")

    link = workspace / "external"
    link.symlink_to(outside, target_is_directory=True)

    discovery = WorkspaceDiscoveryService().discover(workspace)

    assert not any("external" in path.parts for path in discovery.files)
    assert all(path.is_relative_to(discovery.root) for path in discovery.files)


def test_ignores_nested_directories_named_stages(workspace: Path) -> None:
    nested = workspace / "archive" / "stages" / "old-stage"
    nested.mkdir(parents=True)
    (nested / "CONTEXT.md").write_text("old context", encoding="utf-8")
    (nested / "output").mkdir()
    (nested / "output" / "old.md").write_text("old artifact", encoding="utf-8")

    discovery = WorkspaceDiscoveryService().discover(workspace)

    assert all(
        path.is_relative_to(workspace / "stages") for path in discovery.stage_contexts
    )
    assert all(
        path.is_relative_to(workspace / "stages") for path in discovery.artifact_files
    )


def test_ignores_output_directories_outside_stages(workspace: Path) -> None:
    output = workspace / "exports" / "output"
    output.mkdir(parents=True)
    (output / "export.md").write_text("export", encoding="utf-8")

    discovery = WorkspaceDiscoveryService().discover(workspace)

    assert (output / "export.md").resolve() not in discovery.artifact_files


def test_discovers_nested_files_inside_stage_output(workspace: Path) -> None:
    nested = workspace / "stages" / "01-research" / "output" / "drafts"
    nested.mkdir()
    artifact = nested / "draft.md"
    artifact.write_text("draft", encoding="utf-8")

    discovery = WorkspaceDiscoveryService().discover(workspace)

    assert artifact.resolve() in discovery.artifact_files


def test_does_not_follow_internal_symlinks(workspace: Path) -> None:
    target = workspace / "shared" / "project-context.md"
    link = workspace / "linked-context.md"
    link.symlink_to(target)

    discovery = WorkspaceDiscoveryService().discover(workspace)

    assert link not in discovery.files
    assert target in discovery.files


def test_rejects_fifo_in_workspace(tmp_path: Path) -> None:
    import os

    root = tmp_path / "workspace"
    root.mkdir()
    os.mkfifo(root / "named-pipe")

    with pytest.raises(ValueError, match="unsupported filesystem entry"):
        WorkspaceDiscoveryService().discover(root)


def test_resolves_symlinked_workspace_root(
    workspace: Path,
    tmp_path: Path,
) -> None:
    link = tmp_path / "workspace-link"
    link.symlink_to(workspace, target_is_directory=True)

    discovery = WorkspaceDiscoveryService().discover(link)

    assert discovery.root == workspace.resolve()
    assert discovery.context == (workspace / "CONTEXT.md").resolve()
