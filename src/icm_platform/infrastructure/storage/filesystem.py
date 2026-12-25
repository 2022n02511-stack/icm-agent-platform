"""Filesystem-backed content-addressed storage."""

from __future__ import annotations

from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile


class FilesystemContentStorage:
    """Store and retrieve immutable content by its SHA-256 digest."""

    def __init__(self, root: Path) -> None:
        self._root = root

    def store(self, content: bytes) -> str:
        """Store content and return its content-addressed reference."""
        digest = sha256(content).hexdigest()
        reference = f"sha256:{digest}"
        destination = self._path_for_digest(digest)

        if destination.exists():
            self._verify_content(destination.read_bytes(), digest)
            return reference

        destination.parent.mkdir(parents=True, exist_ok=True)

        temporary_path: Path | None = None

        try:
            with NamedTemporaryFile(
                mode="wb",
                dir=destination.parent,
                prefix=".tmp-",
                delete=False,
            ) as temporary_file:
                temporary_path = Path(temporary_file.name)
                temporary_file.write(content)
                temporary_file.flush()

            try:
                destination.hardlink_to(temporary_path)
            except FileExistsError:
                self._verify_content(destination.read_bytes(), digest)

            return reference
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)

    def read(self, storage_ref: str) -> bytes:
        """Read content and verify it matches the referenced digest."""
        digest = self._parse_reference(storage_ref)
        content = self._path_for_digest(digest).read_bytes()
        self._verify_content(content, digest)
        return content

    def _path_for_digest(self, digest: str) -> Path:
        return self._root / "sha256" / digest[:2] / digest[2:]

    @staticmethod
    def _parse_reference(storage_ref: str) -> str:
        if not storage_ref.startswith("sha256:"):
            raise ValueError("Unsupported content storage reference.")

        digest = storage_ref.removeprefix("sha256:")

        if len(digest) != 64 or any(
            character not in "0123456789abcdef" for character in digest
        ):
            raise ValueError("Invalid SHA-256 content storage reference.")

        return digest

    @staticmethod
    def _verify_content(content: bytes, expected_digest: str) -> None:
        actual_digest = sha256(content).hexdigest()

        if actual_digest != expected_digest:
            raise ValueError("Stored content digest does not match its reference.")
