"""Filesystem adapter for materializing immutable workspace files."""

from __future__ import annotations

import ctypes
import os
import shutil
from collections.abc import Sequence
from pathlib import Path, PurePosixPath
from tempfile import mkdtemp

from icm_platform.domain.workspaces import WorkspaceSnapshotFile


class FilesystemWorkspaceMaterializer:
    """Safely materialize verified files into a new workspace directory."""

    def materialize(
        self,
        files: Sequence[tuple[WorkspaceSnapshotFile, bytes]],
        destination: Path,
    ) -> Path:
        """Build a workspace in a temporary directory and publish it atomically."""
        destination = Path(destination)

        if destination.exists() or destination.is_symlink():
            raise FileExistsError(
                f"Workspace destination already exists: {destination}"
            )

        parent = destination.parent.resolve(strict=True)

        if not parent.is_dir():
            raise ValueError("Workspace destination parent must be a directory.")

        destination = parent / destination.name

        if not destination.name or destination.name in {".", ".."}:
            raise ValueError("Invalid workspace destination.")

        self._validate_manifest_paths(files)

        temporary_root = Path(mkdtemp(prefix=".workspace-materialization-", dir=parent))

        try:
            for entry, content in files:
                if not isinstance(content, bytes):
                    raise TypeError("Workspace file content must be bytes.")

                relative_path = PurePosixPath(entry.path)
                target = temporary_root.joinpath(*relative_path.parts)

                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(content)

            if destination.exists() or destination.is_symlink():
                raise FileExistsError(
                    f"Workspace destination already exists: {destination}"
                )

            self._rename_noreplace(temporary_root, destination)
            return destination
        except Exception:
            shutil.rmtree(temporary_root, ignore_errors=True)
            raise

    @staticmethod
    def _validate_manifest_paths(
        files: Sequence[tuple[WorkspaceSnapshotFile, bytes]],
    ) -> None:
        """Reject duplicate paths and file/directory collisions."""
        paths = [entry.path for entry, _ in files]
        path_set = set(paths)

        if len(paths) != len(path_set):
            raise ValueError("Workspace materialization contains duplicate paths.")

        for path in path_set:
            parts = PurePosixPath(path).parts

            if any(
                "/".join(parts[:index]) in path_set for index in range(1, len(parts))
            ):
                raise ValueError(f"Workspace file/directory path collision: {path}")

    @staticmethod
    def _rename_noreplace(source: Path, destination: Path) -> None:
        """Atomically rename a directory without replacing an existing path."""
        if not hasattr(os, "O_DIRECTORY") or os.name != "posix":
            raise NotImplementedError(
                "Atomic no-replace directory publication requires Linux."
            )

        libc = ctypes.CDLL(None, use_errno=True)
        renameat2 = getattr(libc, "renameat2", None)

        if renameat2 is None:
            raise NotImplementedError("The system does not support renameat2.")

        renameat2.argtypes = [
            ctypes.c_int,
            ctypes.c_char_p,
            ctypes.c_int,
            ctypes.c_char_p,
            ctypes.c_uint,
        ]
        renameat2.restype = ctypes.c_int

        result = renameat2(
            -100,
            os.fsencode(source),
            -100,
            os.fsencode(destination),
            1,  # RENAME_NOREPLACE
        )

        if result != 0:
            error_number = ctypes.get_errno()
            raise OSError(error_number, os.strerror(error_number), destination)
