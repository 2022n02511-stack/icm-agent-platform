"""Load approved ICM context resources for a LangGraph execution."""

from icm_platform.application.execution_workspace_preparation import (
    PreparedExecutionWorkspace,
)
from icm_platform.infrastructure.workspaces.file_reader import (
    FilesystemWorkspaceFileReader,
)


class LangGraphContextLoader:
    """Read context resources selected during workspace preparation."""

    def __init__(
        self,
        file_reader: FilesystemWorkspaceFileReader | None = None,
    ) -> None:
        self._file_reader = file_reader or FilesystemWorkspaceFileReader()

    def load(self, workspace: PreparedExecutionWorkspace) -> str:
        """Load ordered context files from their approved filesystem roots."""
        workspace.workspace_root.resolve(strict=True)

        sections: list[str] = []

        for resource in sorted(
            workspace.context_plan.resources,
            key=lambda item: (
                item.layer,
                item.path.as_posix() if item.path else "",
            ),
        ):
            if resource.path is None:
                continue

            if resource.permitted_root is None:
                raise ValueError("Context resource has no permitted filesystem root.")

            permitted_root = resource.permitted_root.resolve(strict=True)

            try:
                relative_path = resource.path.relative_to(permitted_root).as_posix()
            except ValueError:
                raise ValueError(
                    "Context resource escapes its permitted filesystem root."
                ) from None

            content = self._file_reader.read_bytes(
                permitted_root,
                relative_path,
            ).decode("utf-8")

            sections.append(
                "\n".join(
                    (
                        f"## Context resource: {relative_path}",
                        f"Layer: {resource.layer}",
                        f"Scope: {resource.scope}",
                        f"Reason: {resource.reason}",
                        "",
                        content,
                    )
                )
            )

        return "\n\n".join(sections)
