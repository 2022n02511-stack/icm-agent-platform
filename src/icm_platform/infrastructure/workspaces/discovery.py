"""Read-only discovery of existing ICM workspace structures."""

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class WorkspaceDiscovery:
    """Discovered paths within an ICM workspace."""

    root: Path
    entrypoint: Path | None
    context: Path | None
    stage_contexts: tuple[Path, ...]
    reference_files: tuple[Path, ...]
    artifact_files: tuple[Path, ...]
    files: tuple[Path, ...]
    manifest: Path | None


class WorkspaceDiscoveryService:
    """Discover workspace files without reading or executing their contents."""

    _REFERENCE_DIRECTORIES = frozenset(
        {
            "references",
            "shared",
            "skills",
            "brand-vault",
            "design-system",
        }
    )

    def discover(self, path: Path) -> WorkspaceDiscovery:
        """Discover regular files under an existing workspace directory."""
        requested_root = Path(path)

        if not requested_root.exists():
            raise FileNotFoundError(requested_root)

        if not requested_root.is_dir():
            raise NotADirectoryError(requested_root)

        root = requested_root.resolve(strict=True)
        files = self._discover_files(root)

        entrypoint = self._optional_file(root / "CLAUDE.md", files)
        context = self._optional_file(root / "CONTEXT.md", files)
        manifest = self._optional_file(root / "agent.yaml", files)

        stage_contexts = tuple(
            file_path
            for file_path in files
            if (
                file_path.relative_to(root).parts[0] == "stages"
                and len(file_path.relative_to(root).parts) == 3
                and file_path.name == "CONTEXT.md"
            )
        )

        reference_files = tuple(
            file_path for file_path in files if self._is_reference_file(root, file_path)
        )

        artifact_files = tuple(
            file_path for file_path in files if self._is_stage_output(root, file_path)
        )

        return WorkspaceDiscovery(
            root=root,
            entrypoint=entrypoint,
            context=context,
            stage_contexts=stage_contexts,
            reference_files=reference_files,
            artifact_files=artifact_files,
            files=files,
            manifest=manifest,
        )

    @staticmethod
    def _discover_files(root: Path) -> tuple[Path, ...]:
        """Return sorted regular files without traversing symlinked directories."""
        discovered: list[Path] = []

        def walk(directory: Path) -> None:
            for entry in sorted(directory.iterdir(), key=lambda item: item.name):
                if entry.is_symlink():
                    continue

                if entry.is_dir():
                    walk(entry)
                elif entry.is_file():
                    discovered.append(entry)

        walk(root)
        return tuple(discovered)

    @staticmethod
    def _optional_file(candidate: Path, files: tuple[Path, ...]) -> Path | None:
        return candidate if candidate in files else None

    @classmethod
    def _is_reference_file(cls, root: Path, file_path: Path) -> bool:
        relative_parts = file_path.relative_to(root).parts
        return any(part in cls._REFERENCE_DIRECTORIES for part in relative_parts)

    @staticmethod
    def _is_stage_output(root: Path, file_path: Path) -> bool:
        relative_parts = file_path.relative_to(root).parts

        return (
            len(relative_parts) >= 4
            and relative_parts[0] == "stages"
            and relative_parts[2] == "output"
        )
