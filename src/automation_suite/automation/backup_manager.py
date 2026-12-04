"""Module 4: File Backup and Restore backend logic (zero Tkinter dependencies)."""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from automation_suite.core.exceptions import (
    PathSafetyError,
    TaskCancelledError,
    ValidationError,
)
from automation_suite.core.validators import (
    resolve_collision_path,
    validate_directory,
    validate_not_self_nested,
    validate_path_within_root,
)
from automation_suite.storage.database import OperationStatus
from automation_suite.utils.file_hash import FileIdentity, get_file_identity, verify_file_identity
from automation_suite.utils.logger import get_logger

if TYPE_CHECKING:
    from automation_suite.core.task_manager import TaskContext
    from automation_suite.storage.history_manager import HistoryManager

logger = get_logger("automation.backup_manager")


@dataclass
class BackupPlan:
    source_dir: Path
    dest_parent: Path
    backup_dir: Path
    files: list[Path] = field(default_factory=list)
    skipped: list[tuple[Path, str]] = field(default_factory=list)
    total_bytes: int = 0


@dataclass
class BackupResult:
    operation_id: int
    status: str
    backup_dir: Path
    copied_count: int
    verified_count: int
    failed_count: int
    skipped_count: int
    total_bytes: int
    errors: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class RestoreConflict:
    rel_path: str
    source_file: Path
    target_file: Path
    reason: str


@dataclass
class RestorePreview:
    backup_dir: Path
    restore_dir: Path
    conflict_policy: str
    files_to_copy: list[tuple[Path, Path]] = field(default_factory=list)
    conflicts: list[RestoreConflict] = field(default_factory=list)
    skipped: list[tuple[Path, str]] = field(default_factory=list)
    expected_identities: dict[Path, FileIdentity] = field(default_factory=dict)


@dataclass
class RestoreResult:
    operation_id: int
    status: str
    restored_count: int
    skipped_conflicts: int
    failed_count: int
    errors: list[str] = field(default_factory=list)


class BackupManager:
    """Timestamped snapshot backup and conflict-safe restoration service."""

    BACKUP_PREFIX = "backup_"

    @classmethod
    def detect_existing_backups(cls, dest_parent: Path) -> list[Path]:
        """Return existing timestamped backup directories sorted newest first."""
        if not dest_parent.exists() or dest_parent.is_symlink() or not dest_parent.is_dir():
            return []
        backups: list[Path] = []
        try:
            for entry in os.scandir(dest_parent):
                if entry.is_symlink():
                    continue
                if entry.is_dir(follow_symlinks=False) and entry.name.startswith(cls.BACKUP_PREFIX):
                    backups.append(Path(entry.path))
        except OSError:
            return []
        backups.sort(key=lambda p: p.name, reverse=True)
        return backups

    def plan_backup(
        self,
        source_dir: Path,
        dest_parent: Path,
        *,
        task_ctx: TaskContext | None = None,
    ) -> BackupPlan:
        src_root = validate_directory(source_dir, must_exist=True)
        if dest_parent.is_symlink():
            raise PathSafetyError(f"Backup destination cannot be a symlink: {dest_parent}")
        validate_not_self_nested(src_root, dest_parent)

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        candidate = dest_parent.resolve() / f"{self.BACKUP_PREFIX}{timestamp}"
        backup_dir = resolve_collision_path(candidate)

        files: list[Path] = []
        skipped: list[tuple[Path, str]] = []
        total_bytes = 0

        def _walk(current: Path) -> None:
            nonlocal total_bytes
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
                    _walk(entry_path)
                    continue
                if not entry.is_file(follow_symlinks=False):
                    continue
                try:
                    safe = validate_path_within_root(entry_path, src_root)
                    total_bytes += safe.stat(follow_symlinks=False).st_size
                    files.append(safe)
                except (PathSafetyError, OSError) as exc:
                    skipped.append((entry_path, str(exc)))

        _walk(src_root)
        return BackupPlan(
            source_dir=src_root,
            dest_parent=dest_parent.resolve(),
            backup_dir=backup_dir,
            files=files,
            skipped=skipped,
            total_bytes=total_bytes,
        )

    def execute_backup(
        self,
        plan: BackupPlan,
        history: HistoryManager,
        *,
        verify_integrity: bool = True,
        task_ctx: TaskContext | None = None,
    ) -> BackupResult:
        validate_not_self_nested(plan.source_dir, plan.dest_parent)
        plan.backup_dir.mkdir(parents=True, exist_ok=True)

        op_id = history.start_operation("backup_restore", "backup", reversible=False)
        for skip_path, reason in plan.skipped:
            history.record_skipped_item(op_id, skip_path, skip_path, reason)

        copied = 0
        verified = 0
        failed = 0
        errors: list[str] = []
        total = len(plan.files)

        try:
            for idx, src in enumerate(plan.files, start=1):
                if task_ctx is not None:
                    task_ctx.check_cancelled()
                    task_ctx.report_progress(
                        idx - 1,
                        total,
                        f"Backing up {src.name} ({idx}/{total})",
                    )

                try:
                    safe_src = validate_path_within_root(src, plan.source_dir)
                except PathSafetyError as exc:
                    failed += 1
                    errors.append(str(exc))
                    continue

                rel = safe_src.relative_to(plan.source_dir)
                dst = plan.backup_dir / rel
                ident = get_file_identity(safe_src)
                item_id = history.record_pending_item(op_id, safe_src, dst)

                try:
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(str(safe_src), str(dst))
                    if verify_integrity:
                        if not verify_file_identity(dst, ident.file_size, ident.sha256):
                            msg = f"Integrity verification failed for {rel}"
                            failed += 1
                            errors.append(msg)
                            history.mark_item_failed(item_id, msg)
                            continue
                        verified += 1
                    history.mark_item_success(item_id, dst, expected_size=ident.file_size)
                    copied += 1
                except OSError as exc:
                    failed += 1
                    msg = f"Failed to copy {rel}: {exc}"
                    errors.append(msg)
                    history.mark_item_failed(item_id, msg)
                    logger.error(msg)

            if failed == 0:
                status = OperationStatus.COMPLETED
            elif copied > 0:
                status = OperationStatus.PARTIAL
            else:
                status = OperationStatus.FAILED

            history.finish_operation(
                op_id,
                status,
                summary={
                    "source_dir": str(plan.source_dir),
                    "backup_dir": str(plan.backup_dir),
                    "copied": copied,
                    "verified": verified,
                    "failed": failed,
                    "skipped": len(plan.skipped),
                },
            )
            if task_ctx is not None:
                task_ctx.report_progress(total, total, "Backup complete")

            return BackupResult(
                operation_id=op_id,
                status=status,
                backup_dir=plan.backup_dir,
                copied_count=copied,
                verified_count=verified,
                failed_count=failed,
                skipped_count=len(plan.skipped),
                total_bytes=plan.total_bytes,
                errors=errors,
            )
        except TaskCancelledError:
            history.finish_operation(
                op_id,
                OperationStatus.CANCELLED,
                summary={
                    "source_dir": str(plan.source_dir),
                    "backup_dir": str(plan.backup_dir),
                    "copied": copied,
                    "failed": failed,
                },
            )
            raise

    def verify_backup(
        self,
        backup_dir: Path,
        source_dir: Path | None = None,
    ) -> dict[str, Any]:
        """Verify backup readability, symlink absence, and optional SHA-256 parity with source."""
        b_root = validate_directory(backup_dir, must_exist=True)
        checked = 0
        mismatched: list[str] = []
        missing: list[str] = []
        symlinks: list[str] = []

        def _walk(current: Path) -> None:
            nonlocal checked
            for entry in sorted(os.scandir(current), key=lambda e: e.name.lower()):
                p = Path(entry.path)
                if entry.is_symlink():
                    symlinks.append(str(p.relative_to(b_root)))
                    continue
                if entry.is_dir(follow_symlinks=False):
                    _walk(p)
                    continue
                if entry.is_file(follow_symlinks=False):
                    safe = validate_path_within_root(p, b_root)
                    _ = get_file_identity(safe)
                    checked += 1

        _walk(b_root)

        if source_dir is not None:
            s_root = validate_directory(source_dir, must_exist=True)

            def _compare(current: Path) -> None:
                for entry in sorted(os.scandir(current), key=lambda e: e.name.lower()):
                    p = Path(entry.path)
                    if entry.is_symlink():
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        _compare(p)
                        continue
                    if entry.is_file(follow_symlinks=False):
                        safe_src = validate_path_within_root(p, s_root)
                        rel = safe_src.relative_to(s_root)
                        backup_file = b_root / rel
                        if not backup_file.exists() or backup_file.is_symlink():
                            missing.append(str(rel))
                            continue
                        src_ident = get_file_identity(safe_src)
                        if not verify_file_identity(
                            backup_file, src_ident.file_size, src_ident.sha256
                        ):
                            mismatched.append(str(rel))

            _compare(s_root)

        ok = not mismatched and not missing and not symlinks
        return {
            "ok": ok,
            "checked_files": checked,
            "mismatched": mismatched,
            "missing": missing,
            "symlinks": symlinks,
        }

    def preview_restore(
        self,
        backup_dir: Path,
        restore_dir: Path,
        *,
        conflict_policy: str = "skip",
    ) -> RestorePreview:
        if conflict_policy not in {"skip", "rename"}:
            raise ValidationError(f"Unsupported conflict policy: {conflict_policy}")

        b_root = validate_directory(backup_dir, must_exist=True)
        if restore_dir.is_symlink():
            raise PathSafetyError(f"Restore destination cannot be a symlink: {restore_dir}")
        r_root = restore_dir.resolve()
        validate_not_self_nested(b_root, r_root)

        files_to_copy: list[tuple[Path, Path]] = []
        conflicts: list[RestoreConflict] = []
        skipped: list[tuple[Path, str]] = []
        expected_identities: dict[Path, FileIdentity] = {}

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
                    _walk(entry_path)
                    continue
                if not entry.is_file(follow_symlinks=False):
                    continue

                try:
                    safe_src = validate_path_within_root(entry_path, b_root)
                    ident = get_file_identity(safe_src)
                except (PathSafetyError, OSError) as exc:
                    skipped.append((entry_path, str(exc)))
                    continue

                rel = safe_src.relative_to(b_root)
                target = r_root / rel
                if target.exists() or target.is_symlink():
                    if conflict_policy == "skip":
                        conflicts.append(
                            RestoreConflict(
                                rel_path=str(rel),
                                source_file=safe_src,
                                target_file=target,
                                reason="Target already exists (skipped to prevent overwrite)",
                            )
                        )
                    else:
                        alt = resolve_collision_path(target)
                        conflicts.append(
                            RestoreConflict(
                                rel_path=str(rel),
                                source_file=safe_src,
                                target_file=alt,
                                reason=f"Target exists; will restore as {alt.name}",
                            )
                        )
                        expected_identities[safe_src] = ident
                        files_to_copy.append((safe_src, alt))
                else:
                    expected_identities[safe_src] = ident
                    files_to_copy.append((safe_src, target))

        _walk(b_root)
        return RestorePreview(
            backup_dir=b_root,
            restore_dir=r_root,
            conflict_policy=conflict_policy,
            files_to_copy=files_to_copy,
            conflicts=conflicts,
            skipped=skipped,
            expected_identities=expected_identities,
        )

    def execute_restore(
        self,
        preview: RestorePreview,
        history: HistoryManager,
        *,
        task_ctx: TaskContext | None = None,
    ) -> RestoreResult:
        op_id = history.start_operation("backup_restore", "restore", reversible=False)
        restored = 0
        skipped_conflicts = sum(1 for c in preview.conflicts if preview.conflict_policy == "skip")
        failed = 0
        errors: list[str] = []
        total = len(preview.files_to_copy)

        try:
            for idx, (src_file, dst_file) in enumerate(preview.files_to_copy, start=1):
                if task_ctx is not None:
                    task_ctx.check_cancelled()
                    task_ctx.report_progress(
                        idx - 1,
                        total,
                        f"Restoring {src_file.name} ({idx}/{total})",
                    )

                try:
                    safe_src = validate_path_within_root(src_file, preview.backup_dir)
                except PathSafetyError as exc:
                    failed += 1
                    errors.append(str(exc))
                    continue

                expected = preview.expected_identities.get(safe_src)
                if expected is not None and not verify_file_identity(
                    safe_src, expected.file_size, expected.sha256
                ):
                    msg = f"Backup file modified or corrupted since preview: {safe_src.name}"
                    failed += 1
                    errors.append(msg)
                    continue

                if dst_file.exists() or dst_file.is_symlink():
                    if preview.conflict_policy == "skip":
                        skipped_conflicts += 1
                        continue
                    dst_file = resolve_collision_path(dst_file)

                if dst_file.parent.exists():
                    try:
                        validate_path_within_root(dst_file.parent, preview.restore_dir)
                    except PathSafetyError as exc:
                        failed += 1
                        errors.append(str(exc))
                        continue

                ident = get_file_identity(safe_src)
                item_id = history.record_pending_item(op_id, safe_src, dst_file)
                try:
                    dst_file.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(str(safe_src), str(dst_file))
                    if not verify_file_identity(dst_file, ident.file_size, ident.sha256):
                        msg = f"Restore integrity mismatch for {dst_file.name}"
                        failed += 1
                        errors.append(msg)
                        history.mark_item_failed(item_id, msg)
                        continue
                    history.mark_item_success(item_id, dst_file, expected_size=ident.file_size)
                    restored += 1
                except OSError as exc:
                    failed += 1
                    msg = f"Failed to restore {src_file.name}: {exc}"
                    errors.append(msg)
                    history.mark_item_failed(item_id, msg)
                    logger.error(msg)

            if failed == 0:
                status = OperationStatus.COMPLETED
            elif restored > 0:
                status = OperationStatus.PARTIAL
            else:
                status = OperationStatus.FAILED

            history.finish_operation(
                op_id,
                status,
                summary={
                    "backup_dir": str(preview.backup_dir),
                    "restore_dir": str(preview.restore_dir),
                    "restored": restored,
                    "skipped_conflicts": skipped_conflicts,
                    "failed": failed,
                },
            )
            if task_ctx is not None:
                task_ctx.report_progress(total, total, "Restore complete")

            return RestoreResult(
                operation_id=op_id,
                status=status,
                restored_count=restored,
                skipped_conflicts=skipped_conflicts,
                failed_count=failed,
                errors=errors,
            )
        except TaskCancelledError:
            history.finish_operation(
                op_id,
                OperationStatus.CANCELLED,
                summary={"restored": restored, "failed": failed},
            )
            raise
