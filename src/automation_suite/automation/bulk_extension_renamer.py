"""Module 5: Bulk File Extension Renamer backend logic (zero Tkinter dependencies).

Note: Renaming a file's extension only changes its filename; it does NOT convert
the underlying file format or binary/text encoding.
"""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from automation_suite.core.exceptions import (
    CollisionError,
    FilenameValidationError,
    PathSafetyError,
    TaskCancelledError,
)
from automation_suite.core.validators import (
    revalidate_before_mutation,
    validate_directory,
    validate_filename,
    validate_path_within_root,
)
from automation_suite.storage.database import OperationStatus
from automation_suite.utils.logger import get_logger

if TYPE_CHECKING:
    from automation_suite.core.task_manager import TaskContext
    from automation_suite.storage.history_manager import HistoryManager

logger = get_logger("automation.bulk_extension_renamer")


def normalize_extension(ext: str) -> str:
    """Validate and normalize a target file extension (e.g. 'md' -> '.md')."""
    cleaned = ext.strip()
    if not cleaned:
        raise FilenameValidationError("Target extension cannot be empty.")
    if not cleaned.startswith("."):
        cleaned = f".{cleaned}"
    if len(cleaned) < 2 or cleaned.count(".") > 1 and cleaned.endswith("."):
        raise FilenameValidationError(f"Invalid file extension: '{ext}'")
    if any(ch in cleaned for ch in '/\\<>:"|?* '):
        raise FilenameValidationError(f"Extension contains invalid characters: '{ext}'")
    validate_filename(f"sample{cleaned}")
    return cleaned


@dataclass(frozen=True)
class ExtensionRenameItem:
    source_path: Path
    dest_path: Path
    original_name: str
    new_name: str
    conflict: str | None = None


@dataclass
class ExtensionRenamePreview:
    root_dir: Path | None
    target_extension: str
    items: list[ExtensionRenameItem] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)
    skipped: list[tuple[Path, str]] = field(default_factory=list)


@dataclass
class ExtensionRenameResult:
    operation_id: int
    status: str
    renamed_count: int
    failed_count: int
    errors: list[str] = field(default_factory=list)


class BulkExtensionRenamer:
    """Safely batch-renames file extensions with preview, conflict checks, and undo."""

    def collect_from_directory(
        self,
        root_dir: Path,
        *,
        recursive: bool = False,
        source_extension: str = "",
        excluded_extensions: set[str] | None = None,
    ) -> tuple[Path, list[Path], list[tuple[Path, str]]]:
        root = validate_directory(root_dir, must_exist=True)
        src_filter = ""
        if source_extension.strip():
            src_filter = source_extension.strip().lower()
            if not src_filter.startswith("."):
                src_filter = f".{src_filter}"

        ex_exts = {
            (e.strip().lower() if e.strip().startswith(".") else f".{e.strip().lower()}")
            for e in (excluded_extensions or set())
            if e.strip()
        }

        collected: list[Path] = []
        skipped: list[tuple[Path, str]] = []

        def _walk(current: Path) -> None:
            try:
                entries = sorted(os.scandir(current), key=lambda e: e.name.lower())
            except OSError as exc:
                skipped.append((current, f"Directory unreadable: {exc}"))
                return

            for entry in entries:
                entry_path = Path(entry.path)
                if entry.is_symlink():
                    skipped.append((entry_path, "Symbolic link skipped"))
                    continue
                if entry.is_dir(follow_symlinks=False):
                    if recursive:
                        _walk(entry_path)
                    continue
                if not entry.is_file(follow_symlinks=False):
                    continue
                try:
                    safe = validate_path_within_root(entry_path, root)
                except PathSafetyError as exc:
                    skipped.append((entry_path, str(exc)))
                    continue

                ext_lower = safe.suffix.lower()
                if ext_lower in ex_exts:
                    skipped.append((safe, f"Excluded extension ({safe.suffix})"))
                    continue
                if src_filter and ext_lower != src_filter:
                    continue
                collected.append(safe)

        _walk(root)
        return root, collected, skipped

    def preview(
        self,
        files: list[Path],
        new_extension: str,
        *,
        root_dir: Path | None = None,
        excluded_extensions: set[str] | None = None,
        pre_skipped: list[tuple[Path, str]] | None = None,
    ) -> ExtensionRenamePreview:
        norm_ext = normalize_extension(new_extension)
        ex_exts = {
            (e.strip().lower() if e.strip().startswith(".") else f".{e.strip().lower()}")
            for e in (excluded_extensions or set())
            if e.strip()
        }

        items: list[ExtensionRenameItem] = []
        conflicts: list[str] = []
        skipped: list[tuple[Path, str]] = list(pre_skipped or [])
        seen_dests: dict[Path, Path] = {}

        for raw in files:
            path = Path(raw)
            if path.is_symlink():
                skipped.append((path, "Symbolic link skipped"))
                continue
            if not path.exists() or not path.is_file():
                skipped.append((path, "File missing or not a regular file"))
                continue

            if root_dir is not None:
                try:
                    resolved_src = validate_path_within_root(path, root_dir)
                except PathSafetyError as exc:
                    skipped.append((path, str(exc)))
                    continue
            else:
                resolved_src = path.resolve()

            if resolved_src.suffix.lower() in ex_exts:
                skipped.append((resolved_src, f"Excluded extension ({resolved_src.suffix})"))
                continue

            new_name = f"{resolved_src.stem}{norm_ext}"
            conflict_reason: str | None = None
            try:
                validate_filename(new_name)
            except FilenameValidationError as exc:
                conflict_reason = str(exc)

            dest_path = resolved_src.parent / new_name
            if conflict_reason is None:
                if dest_path in seen_dests:
                    conflict_reason = f"Duplicate output filename: {new_name}"
                elif dest_path != resolved_src and (dest_path.exists() or dest_path.is_symlink()):
                    conflict_reason = f"Target file already exists: {new_name}"

            seen_dests[dest_path] = resolved_src
            if conflict_reason:
                conflicts.append(conflict_reason)

            items.append(
                ExtensionRenameItem(
                    source_path=resolved_src,
                    dest_path=dest_path,
                    original_name=resolved_src.name,
                    new_name=new_name,
                    conflict=conflict_reason,
                )
            )

        return ExtensionRenamePreview(
            root_dir=root_dir.resolve() if root_dir else None,
            target_extension=norm_ext,
            items=items,
            conflicts=conflicts,
            skipped=skipped,
        )

    def execute(
        self,
        preview: ExtensionRenamePreview,
        history: HistoryManager,
        *,
        task_ctx: TaskContext | None = None,
    ) -> ExtensionRenameResult:
        if preview.conflicts:
            raise CollisionError(
                f"Cannot execute extension rename with {len(preview.conflicts)} conflict(s)."
            )

        actionable = [it for it in preview.items if it.source_path != it.dest_path]
        op_id = history.start_operation("extension_renamer", "rename_extension", reversible=True)
        renamed = 0
        failed = 0
        errors: list[str] = []
        total = len(actionable)

        try:
            for idx, item in enumerate(actionable, start=1):
                if task_ctx is not None:
                    task_ctx.check_cancelled()
                    task_ctx.report_progress(
                        idx - 1,
                        total,
                        f"Renaming {item.original_name} → {item.new_name}",
                    )

                boundary = preview.root_dir or item.source_path.parent
                try:
                    safe_src, safe_dst = revalidate_before_mutation(
                        item.source_path,
                        item.dest_path,
                        boundary,
                    )
                    if not safe_src.exists() or not safe_src.is_file():
                        raise PathSafetyError(
                            f"Source file missing or not a regular file: {safe_src.name}"
                        )
                    if safe_dst.exists() or safe_dst.is_symlink():
                        raise CollisionError(f"Destination appeared before rename: {safe_dst.name}")
                    expected_size = safe_src.stat(follow_symlinks=False).st_size
                except (PathSafetyError, CollisionError, OSError) as exc:
                    failed += 1
                    errors.append(str(exc))
                    item_id = history.record_pending_item(op_id, item.source_path, item.dest_path)
                    history.mark_item_failed(item_id, str(exc))
                    continue
                item_id = history.record_pending_item(op_id, safe_src, safe_dst)
                try:
                    shutil.move(str(safe_src), str(safe_dst))
                    history.mark_item_success(item_id, safe_dst, expected_size=expected_size)
                    renamed += 1
                except OSError as exc:
                    failed += 1
                    msg = f"Failed to rename {safe_src.name}: {exc}"
                    errors.append(msg)
                    history.mark_item_failed(item_id, msg)
                    logger.error(msg)

            if failed == 0:
                status = OperationStatus.COMPLETED
            elif renamed > 0:
                status = OperationStatus.PARTIAL
            else:
                status = OperationStatus.FAILED

            history.finish_operation(
                op_id,
                status,
                summary={
                    "target_extension": preview.target_extension,
                    "renamed": renamed,
                    "failed": failed,
                    "skipped": len(preview.skipped),
                },
            )
            if task_ctx is not None:
                task_ctx.report_progress(total, total, "Extension rename complete")

            return ExtensionRenameResult(
                operation_id=op_id,
                status=status,
                renamed_count=renamed,
                failed_count=failed,
                errors=errors,
            )
        except TaskCancelledError:
            history.finish_operation(
                op_id,
                OperationStatus.CANCELLED,
                summary={"renamed": renamed, "failed": failed},
            )
            raise
