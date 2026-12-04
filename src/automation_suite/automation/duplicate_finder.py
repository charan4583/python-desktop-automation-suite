"""Module 3: Duplicate File Finder backend logic (zero Tkinter dependencies)."""

from __future__ import annotations

import csv
import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from automation_suite.core.exceptions import (
    PathSafetyError,
    TaskCancelledError,
    ValidationError,
)
from automation_suite.core.validators import (
    validate_directory,
    validate_path_within_root,
)
from automation_suite.storage.database import ItemStatus, OperationStatus
from automation_suite.utils.file_hash import get_file_identity, verify_file_identity
from automation_suite.utils.logger import get_logger

if TYPE_CHECKING:
    from automation_suite.core.task_manager import TaskContext
    from automation_suite.storage.history_manager import HistoryManager

logger = get_logger("automation.duplicate_finder")


@dataclass(frozen=True)
class DuplicateFileEntry:
    path: Path
    size: int
    mtime_ns: int
    sha256: str


@dataclass
class DuplicateGroup:
    sha256: str
    size: int
    files: list[DuplicateFileEntry] = field(default_factory=list)

    @property
    def wasted_bytes(self) -> int:
        return self.size * max(0, len(self.files) - 1)


@dataclass
class DuplicateScanResult:
    root_dir: Path
    total_files_scanned: int
    groups: list[DuplicateGroup] = field(default_factory=list)
    skipped: list[tuple[Path, str]] = field(default_factory=list)

    @property
    def total_duplicate_files(self) -> int:
        return sum(max(0, len(g.files) - 1) for g in self.groups)

    @property
    def total_wasted_bytes(self) -> int:
        return sum(g.wasted_bytes for g in self.groups)


@dataclass
class DeletionResult:
    operation_id: int
    status: str
    deleted_count: int
    blocked_count: int
    failed_count: int
    freed_bytes: int
    blocked_reasons: dict[str, str] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)


class DuplicateFinder:
    """Finds duplicate files using size prefiltering and chunked SHA-256 hashing."""

    def scan(
        self,
        root_dir: Path,
        *,
        recursive: bool = True,
        include_empty: bool = False,
        min_size: int = 0,
        task_ctx: TaskContext | None = None,
    ) -> DuplicateScanResult:
        root = validate_directory(root_dir, must_exist=True)
        size_buckets: dict[int, list[Path]] = {}
        skipped: list[tuple[Path, str]] = []
        total_scanned = 0

        def _walk(current: Path) -> None:
            nonlocal total_scanned
            if task_ctx is not None:
                task_ctx.check_cancelled()

            try:
                entries = sorted(os.scandir(current), key=lambda e: e.name.lower())
            except OSError as exc:
                skipped.append((current, f"Directory unreadable: {exc}"))
                return

            for entry in entries:
                if task_ctx is not None:
                    task_ctx.check_cancelled()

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
                    safe_path = validate_path_within_root(entry_path, root)
                    stat = safe_path.stat(follow_symlinks=False)
                except (PathSafetyError, OSError) as exc:
                    skipped.append((entry_path, str(exc)))
                    continue

                total_scanned += 1
                size = stat.st_size
                if size == 0 and not include_empty:
                    continue
                if size < min_size:
                    continue
                size_buckets.setdefault(size, []).append(safe_path)

        _walk(root)

        # Size prefilter: only hash files whose size appears 2+ times
        candidates: list[Path] = []
        for paths in size_buckets.values():
            if len(paths) >= 2:
                candidates.extend(paths)

        hash_groups: dict[tuple[int, str], list[DuplicateFileEntry]] = {}
        total_candidates = len(candidates)
        for idx, file_path in enumerate(candidates, start=1):
            if task_ctx is not None:
                task_ctx.check_cancelled()
                task_ctx.report_progress(
                    idx - 1,
                    total_candidates,
                    f"Hashing {file_path.name} ({idx}/{total_candidates})",
                )
            try:
                ident = get_file_identity(file_path)
                entry = DuplicateFileEntry(
                    path=file_path,
                    size=ident.file_size,
                    mtime_ns=ident.mtime_ns,
                    sha256=ident.sha256,
                )
                hash_groups.setdefault((ident.file_size, ident.sha256), []).append(entry)
            except OSError as exc:
                skipped.append((file_path, f"Hashing failed: {exc}"))

        groups = [
            DuplicateGroup(sha256=sha, size=size, files=entries)
            for (size, sha), entries in hash_groups.items()
            if len(entries) >= 2
        ]
        groups.sort(key=lambda g: g.wasted_bytes, reverse=True)

        if task_ctx is not None:
            task_ctx.report_progress(total_candidates, total_candidates, "Duplicate scan complete")

        return DuplicateScanResult(
            root_dir=root,
            total_files_scanned=total_scanned,
            groups=groups,
            skipped=skipped,
        )

    def delete_selected(
        self,
        scan_result: DuplicateScanResult,
        selected_paths: set[Path],
        history: HistoryManager,
        *,
        task_ctx: TaskContext | None = None,
    ) -> DeletionResult:
        """Safely delete manually selected duplicates while preserving at least one verified keeper."""
        if not selected_paths:
            raise ValidationError("No files selected for deletion.")

        resolved_selected = {Path(os.path.abspath(p)) for p in selected_paths}
        path_to_group: dict[Path, DuplicateGroup] = {}
        for group in scan_result.groups:
            for entry in group.files:
                path_to_group[Path(os.path.abspath(entry.path))] = group

        # Pre-flight: verify every affected group retains at least one verified keeper
        affected_groups: dict[tuple[int, str], DuplicateGroup] = {}
        selected_entries: list[tuple[DuplicateGroup, DuplicateFileEntry]] = []

        for group in scan_result.groups:
            group_selected = [
                e for e in group.files if Path(os.path.abspath(e.path)) in resolved_selected
            ]
            if not group_selected:
                continue

            keepers = [
                e for e in group.files if Path(os.path.abspath(e.path)) not in resolved_selected
            ]
            if not keepers:
                raise ValidationError(
                    f"Cannot delete all {len(group.files)} copies in duplicate group "
                    f"({group.sha256[:12]}...); at least one copy must remain."
                )

            verified_keeper_found = any(
                self._is_valid_keeper(k, scan_result.root_dir) for k in keepers
            )
            if not verified_keeper_found:
                raise ValidationError(
                    f"No verified keeper remains on disk for duplicate group ({group.sha256[:12]}...); "
                    "deletion blocked."
                )

            affected_groups[(group.size, group.sha256)] = group
            for entry in group_selected:
                selected_entries.append((group, entry))

        if not selected_entries:
            raise ValidationError("Selected paths do not match any scanned duplicate group.")

        op_id = history.start_operation("duplicate_finder", "delete", reversible=False)
        deleted = 0
        blocked = 0
        failed = 0
        freed_bytes = 0
        blocked_reasons: dict[str, str] = {}
        errors: list[str] = []
        total = len(selected_entries)

        try:
            for idx, (group, entry) in enumerate(selected_entries, start=1):
                if task_ctx is not None:
                    task_ctx.check_cancelled()
                    task_ctx.report_progress(
                        idx - 1,
                        total,
                        f"Deleting {entry.path.name} ({idx}/{total})",
                    )

                block_reason = self._revalidate_target_for_deletion(
                    entry,
                    scan_result.root_dir,
                    group,
                    resolved_selected,
                )
                if block_reason is not None:
                    blocked += 1
                    blocked_reasons[str(entry.path)] = block_reason
                    errors.append(f"{entry.path.name}: {block_reason}")
                    continue

                item_id = history.record_pending_item(op_id, entry.path, entry.path)
                try:
                    entry.path.unlink()
                    if entry.path.exists() or entry.path.is_symlink():
                        msg = f"File still present after unlink: {entry.path}"
                        failed += 1
                        errors.append(msg)
                        history.mark_item_failed(item_id, msg)
                    else:
                        history.db.update_item_status(item_id, ItemStatus.SUCCESS)
                        deleted += 1
                        freed_bytes += entry.size
                except OSError as exc:
                    failed += 1
                    msg = f"Failed to delete {entry.path.name}: {exc}"
                    errors.append(msg)
                    history.mark_item_failed(item_id, msg)
                    logger.error(msg)

            if failed == 0 and blocked == 0:
                status = OperationStatus.COMPLETED
            elif deleted > 0:
                status = OperationStatus.PARTIAL
            else:
                status = OperationStatus.FAILED

            history.finish_operation(
                op_id,
                status,
                summary={
                    "root_dir": str(scan_result.root_dir),
                    "deleted": deleted,
                    "blocked": blocked,
                    "failed": failed,
                    "freed_bytes": freed_bytes,
                },
            )
            if task_ctx is not None:
                task_ctx.report_progress(total, total, "Duplicate deletion complete")

            return DeletionResult(
                operation_id=op_id,
                status=status,
                deleted_count=deleted,
                blocked_count=blocked,
                failed_count=failed,
                freed_bytes=freed_bytes,
                blocked_reasons=blocked_reasons,
                errors=errors,
            )
        except TaskCancelledError:
            history.finish_operation(
                op_id,
                OperationStatus.CANCELLED,
                summary={
                    "deleted": deleted,
                    "blocked": blocked,
                    "failed": failed,
                    "freed_bytes": freed_bytes,
                },
            )
            raise

    @staticmethod
    def _is_valid_keeper(keeper: DuplicateFileEntry, root_dir: Path) -> bool:
        try:
            safe = validate_path_within_root(keeper.path, root_dir)
            return verify_file_identity(safe, keeper.size, keeper.sha256)
        except (PathSafetyError, OSError):
            return False

    def _revalidate_target_for_deletion(
        self,
        entry: DuplicateFileEntry,
        root_dir: Path,
        group: DuplicateGroup,
        resolved_selected: set[Path],
    ) -> str | None:
        # Re-check keeper right before deleting this item
        keepers = [
            e for e in group.files if Path(os.path.abspath(e.path)) not in resolved_selected
        ]
        if not any(self._is_valid_keeper(k, root_dir) for k in keepers):
            return "No verified keeper remains on disk; deletion blocked."

        if entry.path.is_symlink():
            return "Target is a symbolic link; deletion blocked."
        try:
            safe_path = validate_path_within_root(entry.path, root_dir)
        except PathSafetyError as exc:
            return str(exc)

        if not safe_path.exists() or not safe_path.is_file():
            return "Target file missing or not a regular file."
        if not verify_file_identity(safe_path, entry.size, entry.sha256):
            return "Target file modified or replaced after scan; deletion blocked."
        return None

    @staticmethod
    def export_report(
        scan_result: DuplicateScanResult,
        output_path: Path,
        fmt: str = "csv",
    ) -> Path:
        fmt_clean = fmt.lower().strip()
        output_path.parent.mkdir(parents=True, exist_ok=True)
        if fmt_clean == "json":
            payload = {
                "root_dir": str(scan_result.root_dir),
                "total_files_scanned": scan_result.total_files_scanned,
                "total_duplicate_files": scan_result.total_duplicate_files,
                "total_wasted_bytes": scan_result.total_wasted_bytes,
                "groups": [
                    {
                        "sha256": g.sha256,
                        "size": g.size,
                        "wasted_bytes": g.wasted_bytes,
                        "files": [str(f.path) for f in g.files],
                    }
                    for g in scan_result.groups
                ],
            }
            output_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
            return output_path

        if fmt_clean == "csv":
            with output_path.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.writer(handle)
                writer.writerow(["group_sha256", "file_size_bytes", "wasted_bytes", "file_path"])
                for g in scan_result.groups:
                    for f in g.files:
                        writer.writerow([g.sha256, g.size, g.wasted_bytes, str(f.path)])
            return output_path

        raise ValidationError(f"Unsupported report format: {fmt}")
