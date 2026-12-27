"""Secure filesystem reader for workspace files."""

from __future__ import annotations

import os
import stat
from pathlib import Path, PurePosixPath


class FilesystemWorkspaceFileReader:
    """Read regular files without following symlinks inside a workspace."""

    def read_bytes(self, root: Path, relative_path: str) -> bytes:
        """Read a workspace-relative file through verified directory descriptors."""
        if os.name != "posix":
            raise NotImplementedError(
                "Secure workspace file reading requires POSIX openat support."
            )

        relative = PurePosixPath(relative_path)
        if (
            not relative.parts
            or relative.is_absolute()
            or any(part in {"", ".", ".."} for part in relative.parts)
            or "\\" in relative_path
            or "\x00" in relative_path
        ):
            raise ValueError("Invalid workspace-relative file path.")

        directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        file_flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK

        root_fd = os.open(root, directory_flags)
        current_fd = root_fd

        try:
            for part in relative.parts[:-1]:
                next_fd = os.open(
                    part,
                    directory_flags,
                    dir_fd=current_fd,
                )
                if current_fd != root_fd:
                    os.close(current_fd)
                current_fd = next_fd

            file_fd = os.open(
                relative.parts[-1],
                file_flags,
                dir_fd=current_fd,
            )

            try:
                if not stat.S_ISREG(os.fstat(file_fd).st_mode):
                    raise ValueError(
                        f"Workspace path is not a regular file: {relative_path}"
                    )

                with os.fdopen(file_fd, "rb") as file:
                    file_fd = -1
                    return file.read()
            finally:
                if file_fd >= 0:
                    os.close(file_fd)
        finally:
            if current_fd != root_fd:
                os.close(current_fd)
            os.close(root_fd)
