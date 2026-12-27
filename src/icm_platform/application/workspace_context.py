"""Resolve ICM workspace context-loading instructions."""

import glob
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


@dataclass(frozen=True, slots=True)
class ContextResource:
    """A resource selected for an execution context."""

    layer: int
    path: Path | None
    scope: str
    reason: str
    source: str
    permitted_root: Path | None = None


@dataclass(frozen=True, slots=True)
class ContextDiagnostic:
    """A problem encountered while resolving a context reference."""

    location: str
    source: Path
    message: str


@dataclass(frozen=True, slots=True)
class WorkspaceContextPlan:
    """Ordered resources and diagnostics for a workspace stage."""

    resources: tuple[ContextResource, ...]
    diagnostics: tuple[ContextDiagnostic, ...]


class DiscoveredWorkspace(Protocol):
    """Minimal workspace discovery data required by the resolver."""

    @property
    def root(self) -> Path: ...

    @property
    def entrypoint(self) -> Path | None: ...

    @property
    def context(self) -> Path | None: ...

    @property
    def stage_contexts(self) -> tuple[Path, ...]: ...

    @property
    def files(self) -> tuple[Path, ...]: ...


class WorkspaceDiscoveryReader(Protocol):
    """Filesystem discovery boundary."""

    def discover(self, path: Path) -> DiscoveredWorkspace:
        """Discover files in a workspace."""


class WorkspaceTextReader(Protocol):
    """Text-reading boundary."""

    def read_text(self, path: Path) -> str:
        """Read a UTF-8 text file."""


class WorkspaceContextResolver:
    """Resolve explicitly declared ICM context without executing instructions."""

    def __init__(
        self,
        discovery_reader: WorkspaceDiscoveryReader,
        text_reader: WorkspaceTextReader,
    ) -> None:
        self._discovery = discovery_reader
        self._text = text_reader

    def resolve(
        self,
        workspace_root: Path,
        stage: str,
        methodology_root: Path | None = None,
    ) -> WorkspaceContextPlan:
        """Build an ordered context plan for a selected workspace stage."""
        if (
            not stage
            or stage in {".", ".."}
            or Path(stage).is_absolute()
            or "/" in stage
            or "\\" in stage
        ):
            raise ValueError(f"Invalid stage identifier: {stage!r}")

        discovery = self._discovery.discover(workspace_root)
        stage_context = discovery.root / "stages" / stage / "CONTEXT.md"

        if stage_context.resolve() not in discovery.stage_contexts:
            raise ValueError(f"Unknown stage: {stage}")

        workspace_root = discovery.root.resolve()
        resolved_methodology_root = (
            methodology_root.resolve() if methodology_root is not None else None
        )

        resources: list[ContextResource] = []
        diagnostics: list[ContextDiagnostic] = []

        for layer, path in (
            (0, discovery.entrypoint),
            (1, discovery.context),
            (2, stage_context.resolve()),
        ):
            if path is not None:
                resources.append(
                    ContextResource(
                        layer,
                        path,
                        "Full file",
                        "",
                        "",
                        permitted_root=workspace_root,
                    )
                )

        content = self._text.read_text(stage_context.resolve())
        rows, table_error, malformed_rows = self._input_rows(content)

        if table_error:
            diagnostics.append(ContextDiagnostic("Inputs", stage_context, table_error))
        if malformed_rows:
            diagnostics.append(
                ContextDiagnostic(
                    "Inputs",
                    stage_context,
                    f"Skipped {malformed_rows} malformed input row(s): "
                    "row cell count does not match the table headers.",
                )
            )

        workspace_root = discovery.root.resolve()
        resolved_methodology_root = (
            methodology_root.resolve() if methodology_root is not None else None
        )

        for source, location, scope, reason in rows:
            if location == "(conversation)":
                resources.append(ContextResource(3, None, scope, reason, location))
                continue

            is_methodology_reference = location.startswith("/_core/")
            if is_methodology_reference and resolved_methodology_root is None:
                diagnostics.append(
                    ContextDiagnostic(
                        location,
                        stage_context,
                        "A methodology root is required for /_core references.",
                    )
                )
                continue

            if is_methodology_reference:
                assert resolved_methodology_root is not None
                permitted_root = resolved_methodology_root
                target = permitted_root / location.removeprefix("/")
                inventory = self._external_files(permitted_root)
            else:
                permitted_root = workspace_root
                target = stage_context.parent / location
                inventory = discovery.files

            resolved_target = target.resolve()

            if not resolved_target.is_relative_to(permitted_root):
                diagnostics.append(
                    ContextDiagnostic(
                        location,
                        stage_context,
                        "Reference escapes its permitted root.",
                    )
                )
                continue

            matches = self._expand(target, inventory)

            if not matches:
                diagnostics.append(
                    ContextDiagnostic(
                        location,
                        stage_context,
                        "Reference could not be resolved.",
                    )
                )
                continue

            for path in matches:
                layer = 3
                if path.is_relative_to(workspace_root):
                    relative = path.relative_to(workspace_root)
                    if (
                        len(relative.parts) >= 4
                        and relative.parts[0] == "stages"
                        and relative.parts[2] == "output"
                    ):
                        layer = 4

                resources.append(
                    ContextResource(
                        layer,
                        path,
                        scope,
                        reason,
                        source,
                        permitted_root=permitted_root,
                    )
                )

        return WorkspaceContextPlan(
            resources=tuple(resources),
            diagnostics=tuple(diagnostics),
        )

    @staticmethod
    def _input_rows(
        content: str,
    ) -> tuple[list[tuple[str, str, str, str]], str | None, int]:
        """Extract valid rows and count malformed rows in the Inputs table."""
        lines = content.splitlines()
        heading = next(
            (i for i, line in enumerate(lines) if line.strip().lower() == "## inputs"),
            None,
        )
        if heading is None:
            return [], "Stage context has no Inputs section.", 0

        table_lines = []
        for line in lines[heading + 1 :]:
            if line.startswith("#"):
                break
            if line.strip().startswith("|"):
                table_lines.append(line.strip())

        if len(table_lines) < 2:
            return [], "Inputs section has no valid Markdown table.", 0

        headers = [
            cell.strip().lower() for cell in table_lines[0].strip("|").split("|")
        ]
        required = ("source", "file/location", "section/scope", "why")

        if any(header not in headers for header in required):
            return [], "Inputs table is missing required columns.", 0

        indexes = [headers.index(header) for header in required]
        rows: list[tuple[str, str, str, str]] = []
        malformed_rows = 0

        for line in table_lines[2:]:
            cells = [cell.strip() for cell in line.strip("|").split("|")]
            if len(cells) != len(headers):
                malformed_rows += 1
                continue
            rows.append(
                (
                    cells[indexes[0]],
                    cells[indexes[1]],
                    cells[indexes[2]],
                    cells[indexes[3]],
                )
            )

        return rows, None, malformed_rows

    @classmethod
    def _external_files(cls, root: Path) -> tuple[Path, ...]:
        """Discover regular files without traversing symlinks."""
        discovered: list[Path] = []

        def walk(directory: Path) -> None:
            for entry in sorted(directory.iterdir(), key=lambda item: item.name):
                if entry.is_symlink():
                    continue
                if entry.is_dir():
                    walk(entry)
                elif entry.is_file():
                    discovered.append(entry.resolve())

        if root.is_dir() and not cls._has_symlink_component(root):
            walk(root)

        return tuple(discovered)

    @staticmethod
    def _has_symlink_component(path: Path) -> bool:
        """Return whether any existing component of a path is a symlink."""
        absolute = Path(path.anchor)
        for part in path.parts[1:]:
            absolute = absolute / part
            if absolute.is_symlink():
                return True
        return False

    @classmethod
    def _expand(cls, target: Path, files: tuple[Path, ...]) -> tuple[Path, ...]:
        """Expand a file, directory, or glob against an approved inventory."""
        if cls._has_symlink_component(target):
            return ()

        allowed = {path.resolve() for path in files}

        if any(character in str(target) for character in "*?["):
            matches = (Path(match) for match in glob.glob(str(target), recursive=True))
            resolved = (
                path.resolve()
                for path in matches
                if not cls._has_symlink_component(path)
            )
            return tuple(
                sorted(
                    (path for path in resolved if path in allowed),
                    key=lambda path: path.as_posix(),
                )
            )

        resolved_target = target.resolve()

        if resolved_target.is_file():
            return (resolved_target,) if resolved_target in allowed else ()

        if resolved_target.is_dir():
            return tuple(
                sorted(
                    (path for path in allowed if path.is_relative_to(resolved_target)),
                    key=lambda path: path.as_posix(),
                )
            )

        return ()
