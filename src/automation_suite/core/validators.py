"""Path, symlink, nesting, collision, and cross-platform filename validators."""

from __future__ import annotations

from pathlib import Path

from automation_suite.core.exceptions import (
    FilenameValidationError,
    PathSafetyError,
)

INVALID_FILENAME_CHARS = frozenset('<>:"/\\|?*')
WINDOWS_RESERVED_NAMES = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)


def validate_filename(name: str) -> str:
    """Validate a single filename (not a path) for macOS and Windows safety."""
    if not name or name in {".", ".."}:
        raise FilenameValidationError("Filename cannot be empty, '.', or '..'.")
    if any(ord(ch) < 32 for ch in name):
        raise FilenameValidationError("Filename contains control characters.")
    if any(ch in INVALID_FILENAME_CHARS for ch in name):
        raise FilenameValidationError(
            f"Filename '{name}' contains invalid characters."
        )
    if name.endswith(" ") or name.endswith("."):
        raise FilenameValidationError(
            f"Filename '{name}' cannot end with a space or period."
        )
    stem = Path(name).stem.upper()
    if stem in WINDOWS_RESERVED_NAMES:
        raise FilenameValidationError(
            f"Filename '{name}' uses a Windows-reserved device name."
        )
    return name


def validate_directory(path: Path, must_exist: bool = True) -> Path:
    """Validate that a directory is not a symlink and optionally exists."""
    if path.is_symlink():
        raise PathSafetyError(f"Symlink directories are not allowed: {path}")
    resolved = path.resolve()
    if must_exist:
        if not resolved.exists():
            raise PathSafetyError(f"Directory does not exist: {path}")
        if not resolved.is_dir():
            raise PathSafetyError(f"Path is not a directory: {path}")
    return resolved


def validate_path_within_root(
    target: Path,
    root: Path,
    *,
    allow_symlink: bool = False,
) -> Path:
    """Ensure target is not a symlink and resolves strictly inside root.

    Note: User-space path checks cannot eliminate OS-level TOCTOU races if an
    external process swaps a directory between validation and mutation; callers
    must revalidate immediately before performing filesystem writes.
    """
    if not allow_symlink and target.is_symlink():
        raise PathSafetyError(f"Symbolic links are skipped for safety: {target}")
    resolved_root = root.resolve()
    resolved_target = target.resolve()
    if not resolved_target.is_relative_to(resolved_root):
        raise PathSafetyError(
            f"Path '{resolved_target}' escapes root boundary '{resolved_root}'."
        )
    return resolved_target


def validate_not_self_nested(source: Path, destination: Path) -> None:
    """Prevent moving or backing up a directory into itself or a subdirectory."""
    resolved_source = source.resolve()
    resolved_dest = destination.resolve()
    if resolved_source.is_dir() and resolved_dest.is_relative_to(resolved_source):
        raise PathSafetyError(
            f"Cannot place directory '{resolved_source}' inside itself ('{resolved_dest}')."
        )


def revalidate_before_mutation(
    source: Path,
    dest: Path,
    source_root: Path,
    dest_root: Path | None = None,
) -> tuple[Path, Path]:
    """Re-verify path boundaries and symlink safety immediately before mutation."""
    safe_source = validate_path_within_root(source, source_root)
    effective_dest_root = dest_root or source_root
    if dest.is_symlink():
        raise PathSafetyError(f"Destination cannot be a symlink: {dest}")
    resolved_dest_parent = dest.parent.resolve()
    if not resolved_dest_parent.is_relative_to(effective_dest_root.resolve()):
        raise PathSafetyError(
            f"Destination '{dest}' escapes boundary '{effective_dest_root}'."
        )
    return safe_source, dest


def resolve_collision_path(target: Path) -> Path:
    """Return a non-colliding path using 'stem (n).suffix' if target already exists."""
    if not target.exists():
        return target
    parent = target.parent
    stem = target.stem
    suffix = target.suffix
    counter = 1
    while True:
        candidate = parent / f"{stem} ({counter}){suffix}"
        if not candidate.exists():
            return candidate
        counter += 1
