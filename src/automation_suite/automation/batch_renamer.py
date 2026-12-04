"""Module 2: Batch File Renamer backend logic (zero Tkinter dependencies)."""

from __future__ import annotations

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
    validate_filename,
)
from automation_suite.storage.database import OperationStatus
from automation_suite.utils.logger import get_logger

if TYPE_CHECKING:
    from automation_suite.core.task_manager import TaskContext
    from automation_suite.storage.history_manager import HistoryManager

logger = get_logger("automation.batch_renamer")


@dataclass(frozen=True)
class RenameRule:
    prefix: str = ""
    suffix: str = ""
    find_text: str = ""
    replace_text: str = ""
    remove_text: str = ""
    pattern: str = ""
    use_numbering: bool = False
    start_number: int = 1
    zero_pad: int = 3
    preserve_extension: bool = True


@dataclass(frozen=True)
class RenamePlanItem:
    source_path: Path
    dest_path: Path
    original_name: str
    new_name: str
    conflict: str | None = None


@dataclass
class RenamePreview:
    items: list[RenamePlanItem] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)
    skipped: list[tuple[Path, str]] = field(default_factory=list)


@dataclass
class RenameResult:
    operation_id: int
    status: str
    renamed_count: int
    failed_count: int
    errors: list[str] = field(default_factory=list)


class BatchRenamer:
    """Previews and safely executes batch file renames with conflict detection."""

    def preview(self, files: list[Path], rule: RenameRule) -> RenamePreview:
        items: list[RenamePlanItem] = []
        conflicts: list[str] = []
        skipped: list[tuple[Path, str]] = []
        seen_dests: dict[Path, Path] = {}

        seq = rule.start_number
        for raw_path in files:
            path = Path(raw_path)
            if path.is_symlink():
                skipped.append((path, "Symbolic link skipped"))
                continue
            if not path.exists() or not path.is_file():
                skipped.append((path, "File missing or not a regular file"))
                continue

            resolved_src = path.resolve()
            stem = resolved_src.stem
            ext = resolved_src.suffix if rule.preserve_extension else ""

            if rule.remove_text:
                stem = stem.replace(rule.remove_text, "")
            if rule.find_text:
                stem = stem.replace(rule.find_text, rule.replace_text)

            num_str = str(seq).zfill(max(1, rule.zero_pad))
            if rule.pattern:
                new_stem = rule.pattern.replace("{name}", stem)
                if "{num}" in new_stem:
                    new_stem = new_stem.replace("{num}", num_str)
                elif rule.use_numbering:
                    new_stem = f"{new_stem}_{num_str}"
            elif rule.use_numbering:
                new_stem = f"{stem}_{num_str}"
            else:
                new_stem = stem

            new_name = f"{rule.prefix}{new_stem}{rule.suffix}{ext}"
            seq += 1

            conflict_reason: str | None = None
            try:
                validate_filename(new_name)
            except FilenameValidationError as exc:
                conflict_reason = str(exc)

            dest_path = resolved_src.parent / new_name
            if conflict_reason is None:
                if dest_path in seen_dests:
                    conflict_reason = f"Duplicate output filename in batch: {new_name}"
                elif dest_path != resolved_src and (dest_path.exists() or dest_path.is_symlink()):
                    conflict_reason = f"Target filename already exists on disk: {new_name}"

            seen_dests[dest_path] = resolved_src
            if conflict_reason:
                conflicts.append(conflict_reason)

            items.append(
                RenamePlanItem(
                    source_path=resolved_src,
                    dest_path=dest_path,
                    original_name=resolved_src.name,
                    new_name=new_name,
                    conflict=conflict_reason,
                )
            )

        return RenamePreview(items=items, conflicts=conflicts, skipped=skipped)

    def execute(
        self,
        preview: RenamePreview,
        history: HistoryManager,
        *,
        task_ctx: TaskContext | None = None,
    ) -> RenameResult:
        if preview.conflicts:
            raise CollisionError(
                f"Cannot execute rename with {len(preview.conflicts)} unresolved conflict(s)."
            )

        actionable = [it for it in preview.items if it.source_path != it.dest_path]
        op_id = history.start_operation("batch_renamer", "rename", reversible=True)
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

                try:
                    safe_src, safe_dst = revalidate_before_mutation(
                        item.source_path,
                        item.dest_path,
                        item.source_path.parent,
                    )
                    if safe_dst.exists() or safe_dst.is_symlink():
                        raise CollisionError(f"Destination appeared before rename: {safe_dst.name}")
                except (PathSafetyError, CollisionError) as exc:
                    failed += 1
                    errors.append(str(exc))
                    item_id = history.record_pending_item(op_id, item.source_path, item.dest_path)
                    history.mark_item_failed(item_id, str(exc))
                    continue

                expected_size = safe_src.stat(follow_symlinks=False).st_size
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
                summary={"renamed": renamed, "failed": failed, "skipped": len(preview.skipped)},
            )
            if task_ctx is not None:
                task_ctx.report_progress(total, total, "Batch rename complete")

            return RenameResult(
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
