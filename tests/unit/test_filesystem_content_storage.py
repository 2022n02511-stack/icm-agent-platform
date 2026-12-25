from hashlib import sha256
from pathlib import Path

import pytest

from icm_platform.infrastructure.storage.filesystem import (
    FilesystemContentStorage,
)


@pytest.fixture
def storage(tmp_path: Path) -> FilesystemContentStorage:
    return FilesystemContentStorage(tmp_path / "content")


def test_stores_bytes_and_returns_sha256_reference(
    storage: FilesystemContentStorage,
) -> None:
    content = b"hello world"

    reference = storage.store(content)

    assert reference == f"sha256:{sha256(content).hexdigest()}"


def test_reads_stored_content(
    storage: FilesystemContentStorage,
) -> None:
    content = b"workspace instructions"

    reference = storage.store(content)

    assert storage.read(reference) == content


def test_deduplicates_identical_content(
    storage: FilesystemContentStorage,
    tmp_path: Path,
) -> None:
    content = b"identical content"

    first = storage.store(content)
    second = storage.store(content)

    assert first == second
    assert (
        len([path for path in (tmp_path / "content").rglob("*") if path.is_file()]) == 1
    )


def test_stores_empty_content(
    storage: FilesystemContentStorage,
) -> None:
    reference = storage.store(b"")

    assert reference == f"sha256:{sha256(b'').hexdigest()}"
    assert storage.read(reference) == b""


def test_stores_binary_content(
    storage: FilesystemContentStorage,
) -> None:
    content = bytes(range(256))

    reference = storage.store(content)

    assert storage.read(reference) == content


@pytest.mark.parametrize(
    "reference",
    [
        "",
        "md5:" + "a" * 64,
        "sha256:abc",
        "sha256:" + "A" * 64,
        "sha256:" + "g" * 64,
        "../../etc/passwd",
        "sha256:../etc/passwd",
    ],
)
def test_rejects_malformed_storage_references(
    storage: FilesystemContentStorage,
    reference: str,
) -> None:
    with pytest.raises(ValueError):
        storage.read(reference)


def test_raises_when_blob_is_missing(
    storage: FilesystemContentStorage,
) -> None:
    reference = f"sha256:{'a' * 64}"

    with pytest.raises(FileNotFoundError):
        storage.read(reference)


def test_detects_corrupted_stored_content(
    storage: FilesystemContentStorage,
    tmp_path: Path,
) -> None:
    reference = storage.store(b"original content")
    blob = next(path for path in (tmp_path / "content").rglob("*") if path.is_file())
    blob.write_bytes(b"corrupted content")

    with pytest.raises(ValueError, match="digest"):
        storage.read(reference)


def test_different_content_does_not_overwrite_existing_blob(
    storage: FilesystemContentStorage,
) -> None:
    first_content = b"first content"
    second_content = b"second content"

    first_reference = storage.store(first_content)
    second_reference = storage.store(second_content)

    assert first_reference != second_reference
    assert storage.read(first_reference) == first_content
    assert storage.read(second_reference) == second_content
