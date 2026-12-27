"""Load approved ICM context resources for a LangGraph execution."""

from icm_platform.application.execution_workspace_preparation import (
    PreparedExecutionWorkspace,
)


class LangGraphContextLoader:
    """Read context resources selected during workspace preparation."""

    def load(self, workspace: PreparedExecutionWorkspace) -> str:
        """Load ordered context files from the materialized workspace."""
        root = workspace.workspace_root.resolve(strict=True)

        sections: list[str] = []

        for resource in sorted(
            workspace.context_plan.resources,
            key=lambda item: (item.layer, item.path.as_posix() if item.path else ""),
        ):
            if resource.path is None:
                continue

            path = resource.path.resolve(strict=True)

            if not path.is_relative_to(root):
                raise ValueError(
                    f"Context resource escapes the prepared workspace: {resource.path}"
                )

            if not path.is_file():
                raise ValueError(
                    f"Context resource is not a regular file: {resource.path}"
                )

            content = path.read_text(encoding="utf-8")

            sections.append(
                "\n".join(
                    (
                        f"## Context resource: {path.relative_to(root).as_posix()}",
                        f"Layer: {resource.layer}",
                        f"Scope: {resource.scope}",
                        f"Reason: {resource.reason}",
                        "",
                        content,
                    )
                )
            )

        return "\n\n".join(sections)
