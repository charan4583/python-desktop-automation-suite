"""Chunked SHA-256 hashing and file identity verification helpers."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

DEFAULT_CHUNK_SIZE = 65536


@dataclass(frozen=True)
class FileIdentity:
    """Snapshot of a file's size, modification time, and SHA-256 digest."""

    file_size: int
    mtime_ns: int
    sha256: str


def compute_sha256(path: Path, chunk_size: int = DEFAULT_CHUNK_SIZE) -> str:
    """Compute SHA-256 hex digest using bounded-memory chunked reads."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


def get_file_identity(path: Path) -> FileIdentity:
    """Return size, nanosecond mtime, and SHA-256 digest for a regular file."""
    stat = path.stat(follow_symlinks=False)
    return FileIdentity(
        file_size=stat.st_size,
        mtime_ns=stat.st_mtime_ns,
        sha256=compute_sha256(path),
    )


def verify_file_identity(
    path: Path,
    expected_size: int | None,
    expected_sha256: str | None,
) -> bool:
    """Verify a regular file exists (not a symlink) and matches recorded size and SHA-256."""
    if not path.exists() or path.is_symlink() or not path.is_file():
        return False
    stat = path.stat(follow_symlinks=False)
    if expected_size is not None and stat.st_size != expected_size:
        return False
    if expected_sha256 is not None:
        return compute_sha256(path) == expected_sha256
    return True
