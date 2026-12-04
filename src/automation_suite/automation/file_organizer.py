"""Module 1: File Organizer backend logic (zero Tkinter dependencies)."""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from automation_suite.core.exceptions import PathSafetyError, TaskCancelledError
from automation_suite.core.validators import (
    resolve_collision_path,
    revalidate_before_mutation,
    validate_directory,
    validate_path_within_root,
)
from automation_suite.storage.database import OperationStatus
from automation_suite.utils.logger import get_logger

if TYPE_CHECKING:
    from automation_suite.core.task_manager import TaskContext
    from automation_suite.storage.history_manager import HistoryManager

logger = get_logger("automation.file_organizer")

DEFAULT_CATEGORIES: dict[str, frozenset[str]] = {
    "Images": frozenset({".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".svg", ".heic", ".tiff", ".ico"}),
    "Documents": frozenset({".pdf", ".doc", ".docx", ".txt", ".rtf", ".odt", ".md", ".epub"}),
    "Spreadsheets": frozenset({".xls", ".xlsx", ".csv", ".ods", ".tsv"}),
    "Presentations": frozenset({".ppt", ".pptx", ".key", ".odp"}),
    "Videos": frozenset({".mp4", ".mov", ".mkv", ".avi", ".webm", ".wmv", ".m4v"}),
    "Audio": frozenset({".mp3", ".wav", ".flac", ".aac", ".ogg", ".m4a"}),
    "Archives": frozenset({".zip", ".tar", ".gz", ".bz2", ".7z", ".rar", ".xz"}),
    "Code Files": frozenset({
        ".py", ".js", ".ts", ".html", ".css", ".json", ".xml", ".yaml", ".yml",
        ".sh", ".sql", ".java", ".c", ".cpp", ".rs", ".go",
    }),
}
FALLBACK_CATEGORY = "Other Files"


@dataclass(frozen=True)
class OrganizePlanItem:
    source_path: Path
    dest_path: Path
    category: str
    collision_resolved: bool = False


@dataclass(frozen=True)
class SkippedItem:
    path: Path
    reason: str


@dataclass
class OrganizePreview:
    root_dir: Path
    total_files_scanned: int
    items: list[OrganizePlanItem] = field(default_factory=list)
    skipped: list[SkippedItem] = field(default_factory=list)
    category_counts: dict[str, int] = field(default_factory=dict)


@dataclass
class OrganizeResult:
    operation_id: int
    status: str
    moved_count: int
    failed_count: int
    skipped_count: int
    errors: list[str] = field(default_factory=list)


def categorize_extension(extension: str) -> str:
    """Map a file extension (case-insensitive) to its organization folder name."""
    ext = extension.lower().strip()
    if ext and not ext.startswith("."):
        ext = f".{ext}"
    for category, extensions in DEFAULT_CATEGORIES.items():
        if ext in extensions:
            return category
    return FALLBACK_CATEGORY


def _normalize_exclusions(excluded_extensions: set[str] | list[str] | None) -> set[str]:
    normalized: set[str] = set()
    if not excluded_extensions:
        return normalized
    for raw in excluded_extensions:
        ext = raw.strip().lower()
        if not ext:
            continue
        if not ext.startswith("."):
            ext = f".{ext}"
        normalized.add(ext)
    return normalized


class FileOrganizer:
    """Scans, previews (dry-run), and safely organizes files by extension."""

    def preview(
        self,
        source_dir: Path,
        *,
        excluded_extensions: set[str] | list[str] | None = None,
        excluded_names: set[str] | None = None,
        recursive: bool = False,
        task_ctx: TaskContext | None = None,
    ) -> OrganizePreview:
        """Build a dry-run organization plan without modifying any files."""
        root = validate_directory(source_dir, must_exist=True)
        ex_exts = _normalize_exclusions(excluded_extensions)
        ex_names = {n.lower() for n in (excluded_names or set())}
        category_folders = set(DEFAULT_CATEGORIES.keys()) | {FALLBACK_CATEGORY}

        items: list[OrganizePlanItem] = []
        skipped: list[SkippedItem] = []
        category_counts: dict[str, int] = {}
        planned_dests: set[Path] = set()
        total_scanned = 0

        def _scan(current_dir: Path) -> None:
            nonlocal total_scanned
            if task_ctx is not None:
                task_ctx.check_cancelled()

            try:
                entries = sorted(os.scandir(current_dir), key=lambda e: e.name.lower())
            except OSError as exc:
                skipped.append(SkippedItem(current_dir, f"Directory unreadable: {exc}"))
                return

            for entry in entries:
                if task_ctx is not None:
                    task_ctx.check_cancelled()

                entry_path = Path(entry.path)
                if entry.is_symlink():
                    skipped.append(SkippedItem(entry_path, "Symbolic link skipped"))
                    continue

                if entry.is_dir(follow_symlinks=False):
                    if recursive:
                        if entry.name.lower() in ex_names:
                            skipped.append(SkippedItem(entry_path, "Excluded folder"))
                            continue
                        if current_dir == root and entry.name in category_folders:
                            continue
                        _scan(entry_path)
                    continue

                if not entry.is_file(follow_symlinks=False):
                    continue

                total_scanned += 1
                try:
                    safe_src = validate_path_within_root(entry_path, root)
                except PathSafetyError as exc:
                    skipped.append(SkippedItem(entry_path, str(exc)))
                    continue

                if safe_src.name.lower() in ex_names:
                    skipped.append(SkippedItem(safe_src, "Excluded filename"))
                    continue

                if safe_src.suffix.lower() in ex_exts:
                    skipped.append(SkippedItem(safe_src, f"Excluded extension ({safe_src.suffix})"))
                    continue

                category = categorize_extension(safe_src.suffix)
                target_dir = root / category
                candidate = target_dir / safe_src.name

                # Already in the exact target location
                if safe_src == candidate:
                    continue

                final_dest = self._resolve_unique_dest(candidate, planned_dests)
                collision_resolved = final_dest != candidate
                planned_dests.add(final_dest)

                items.append(
                    OrganizePlanItem(
                        source_path=safe_src,
                        dest_path=final_dest,
                        category=category,
                        collision_resolved=collision_resolved,
                    )
                )
                category_counts[category] = category_counts.get(category, 0) + 1

        _scan(root)
        return OrganizePreview(
            root_dir=root,
            total_files_scanned=total_scanned,
            items=items,
            skipped=skipped,
            category_counts=category_counts,
        )

    @staticmethod
    def _resolve_unique_dest(candidate: Path, planned_dests: set[Path]) -> Path:
        resolved = resolve_collision_path(candidate)
        if resolved not in planned_dests:
            return resolved
        parent = candidate.parent
        stem = candidate.stem
        suffix = candidate.suffix
        counter = 1
        while True:
            alt = parent / f"{stem} ({counter}){suffix}"
            if not alt.exists() and alt not in planned_dests:
                return alt
            counter += 1

    def execute(
        self,
        preview: OrganizePreview,
        history: HistoryManager,
        *,
        task_ctx: TaskContext | None = None,
    ) -> OrganizeResult:
        """Execute a previewed plan using write-ahead journaling and safe collision checks."""
        op_id = history.start_operation("file_organizer", "organize", reversible=True)
        moved = 0
        failed = 0
        errors: list[str] = []
        total = len(preview.items)

        for skip in preview.skipped:
            history.record_skipped_item(op_id, skip.path, skip.path, skip.reason)

        try:
            for idx, plan_item in enumerate(preview.items, start=1):
                if task_ctx is not None:
                    task_ctx.check_cancelled()
                    task_ctx.report_progress(
                        idx - 1,
                        total,
                        f"Organizing {plan_item.source_path.name} ({idx}/{total})",
                    )

                final_dest = resolve_collision_path(plan_item.dest_path)
                try:
                    safe_src, safe_dst = revalidate_before_mutation(
                        plan_item.source_path,
                        final_dest,
                        preview.root_dir,
                    )
                except PathSafetyError as exc:
                    failed += 1
                    errors.append(str(exc))
                    item_id = history.record_pending_item(
                        op_id,
                        plan_item.source_path,
                        final_dest,
                    )
                    history.mark_item_failed(item_id, str(exc))
                    continue

                expected_size = (
                    safe_src.stat(follow_symlinks=False).st_size
                    if safe_src.exists() and safe_src.is_file()
                    else None
                )
                item_id = history.record_pending_item(op_id, safe_src, safe_dst)
                try:
                    safe_dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(safe_src), str(safe_dst))
                    history.mark_item_success(item_id, safe_dst, expected_size=expected_size)
                    moved += 1
                except OSError as exc:
                    failed += 1
                    msg = f"Failed to move {safe_src.name}: {exc}"
                    errors.append(msg)
                    history.mark_item_failed(item_id, msg)
                    logger.error(msg)

            if failed == 0:
                status = OperationStatus.COMPLETED
            elif moved > 0:
                status = OperationStatus.PARTIAL
            else:
                status = OperationStatus.FAILED

            summary = {
                "root_dir": str(preview.root_dir),
                "moved": moved,
                "failed": failed,
                "skipped": len(preview.skipped),
            }
            history.finish_operation(op_id, status, summary=summary)
            if task_ctx is not None:
                task_ctx.report_progress(total, total, "Organization complete")

            return OrganizeResult(
                operation_id=op_id,
                status=status,
                moved_count=moved,
                failed_count=failed,
                skipped_count=len(preview.skipped),
                errors=errors,
            )
        except TaskCancelledError:
            history.finish_operation(
                op_id,
                OperationStatus.CANCELLED,
                summary={"moved": moved, "failed": failed, "skipped": len(preview.skipped)},
            )
            raise
