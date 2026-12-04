"""Transaction-based operation history, crash recovery, and resumable rollback."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from automation_suite.core.exceptions import RollbackConflictError
from automation_suite.storage.database import (
    Database,
    ItemStatus,
    OperationStatus,
)
from automation_suite.utils.file_hash import (
    get_file_identity,
    verify_file_identity,
)
from automation_suite.utils.logger import get_logger

logger = get_logger("storage.history")


class HistoryManager:
    """Manages write-ahead operation journaling, startup recovery, and undo."""

    def __init__(self, database: Database) -> None:
        self.db = database

    def start_operation(
        self,
        module: str,
        action_type: str,
        *,
        reversible: bool = False,
    ) -> int:
        return self.db.create_operation(
            module=module,
            action_type=action_type,
            reversible=reversible,
            status=OperationStatus.IN_PROGRESS,
        )

    def record_pending_item(
        self,
        operation_id: int,
        source_path: Path,
        dest_path: Path,
    ) -> int:
        """Journal a PENDING item with pre-mutation file identity before FS write."""
        file_size: int | None = None
        mtime_ns: int | None = None
        sha256: str | None = None
        if source_path.exists() and source_path.is_file() and not source_path.is_symlink():
            identity = get_file_identity(source_path)
            file_size = identity.file_size
            mtime_ns = identity.mtime_ns
            sha256 = identity.sha256

        return self.db.add_operation_item(
            operation_id=operation_id,
            source_path=str(source_path),
            dest_path=str(dest_path),
            file_size=file_size,
            mtime_ns=mtime_ns,
            sha256=sha256,
            item_status=ItemStatus.PENDING,
        )

    def mark_item_success(
        self,
        item_id: int,
        dest_path: Path,
        *,
        expected_size: int | None = None,
    ) -> None:
        """Verify destination exists (and size matches if known) before marking SUCCESS."""
        if not dest_path.exists() or dest_path.is_symlink():
            self.db.update_item_status(
                item_id,
                ItemStatus.FAILED,
                error_message=f"Destination missing after operation: {dest_path}",
            )
            return
        if expected_size is not None and dest_path.is_file():
            actual_size = dest_path.stat(follow_symlinks=False).st_size
            if actual_size != expected_size:
                self.db.update_item_status(
                    item_id,
                    ItemStatus.FAILED,
                    error_message=(
                        f"Post-operation size mismatch: expected {expected_size}, got {actual_size}"
                    ),
                )
                return
        self.db.update_item_status(item_id, ItemStatus.SUCCESS)

    def mark_item_failed(self, item_id: int, error_message: str) -> None:
        self.db.update_item_status(item_id, ItemStatus.FAILED, error_message=error_message)

    def record_skipped_item(
        self,
        operation_id: int,
        source_path: Path,
        dest_path: Path,
        reason: str,
    ) -> int:
        return self.db.add_operation_item(
            operation_id=operation_id,
            source_path=str(source_path),
            dest_path=str(dest_path),
            item_status=ItemStatus.SKIPPED,
            error_message=reason,
        )

    def finish_operation(
        self,
        operation_id: int,
        status: str,
        summary: dict[str, Any] | None = None,
    ) -> None:
        self.db.update_operation_status(
            operation_id,
            status,
            summary=summary,
            ended=True,
        )

    def reconcile_unfinished_operations(self) -> list[dict[str, Any]]:
        """Detect and safely reconcile IN_PROGRESS or ROLLING_BACK operations on startup."""
        unfinished = self.db.get_unfinished_operations()
        reports: list[dict[str, Any]] = []
        for op in unfinished:
            if op["status"] == OperationStatus.IN_PROGRESS:
                reports.append(self._reconcile_in_progress(op))
            elif op["status"] == OperationStatus.ROLLING_BACK:
                reports.append(self._reconcile_rolling_back(op))
        return reports

    def _reconcile_in_progress(self, op: dict[str, Any]) -> dict[str, Any]:
        if op["action_type"] == "delete":
            return self._reconcile_in_progress_delete(op)
        if op["action_type"] in {"backup", "restore"}:
            return self._reconcile_in_progress_copy(op)
        op_id = int(op["id"])
        pending_items = self.db.get_operation_items(
            op_id,
            statuses=(ItemStatus.PENDING,),
        )
        promoted = 0
        failed = 0
        for item in pending_items:
            item_id = int(item["id"])
            src = Path(item["source_path"])
            dst = Path(item["dest_path"])
            expected_size = item["file_size"]
            expected_hash = item["sha256"]

            src_exists = src.exists() or src.is_symlink()
            dst_exists = dst.exists() or dst.is_symlink()

            if not src_exists and dst_exists:
                if verify_file_identity(dst, expected_size, expected_hash):
                    self.db.update_item_status(item_id, ItemStatus.SUCCESS)
                    promoted += 1
                else:
                    self.db.update_item_status(
                        item_id,
                        ItemStatus.FAILED,
                        error_message="Destination identity mismatch after crash; manual check required.",
                    )
                    failed += 1
            elif src_exists and not dst_exists:
                self.db.update_item_status(
                    item_id,
                    ItemStatus.FAILED,
                    error_message="Interrupted before filesystem mutation; source intact.",
                )
                failed += 1
            elif src_exists and dst_exists:
                src_ok = verify_file_identity(src, expected_size, expected_hash)
                dst_ok = verify_file_identity(dst, expected_size, expected_hash)
                if src_ok and not dst_ok:
                    msg = (
                        "Interrupted cross-filesystem move: partial destination copy detected; "
                        "source intact. Inspect and remove partial destination manually."
                    )
                elif src_ok and dst_ok:
                    msg = (
                        "Interrupted cross-filesystem move: duplicate copy exists at both paths; "
                        "user intervention required."
                    )
                else:
                    msg = (
                        "Interrupted move with conflicting source/destination state; "
                        "manual resolution required."
                    )
                self.db.update_item_status(item_id, ItemStatus.FAILED, error_message=msg)
                failed += 1
            else:
                self.db.update_item_status(
                    item_id,
                    ItemStatus.FAILED,
                    error_message="Both source and destination missing after crash.",
                )
                failed += 1

        self.db.update_operation_status(op_id, OperationStatus.INTERRUPTED, ended=True)
        logger.warning(
            "Reconciled interrupted operation %s (%s): promoted=%d, failed=%d",
            op_id,
            op["module"],
            promoted,
            failed,
        )
        return {
            "operation_id": op_id,
            "previous_status": OperationStatus.IN_PROGRESS,
            "new_status": OperationStatus.INTERRUPTED,
            "promoted": promoted,
            "failed": failed,
        }

    def _reconcile_in_progress_delete(self, op: dict[str, Any]) -> dict[str, Any]:
        """Reconcile interrupted permanent-deletion operations without retrying."""
        op_id = int(op["id"])
        pending_items = self.db.get_operation_items(
            op_id,
            statuses=(ItemStatus.PENDING,),
        )
        intact = 0
        absent = 0
        changed_or_unknown = 0

        for item in pending_items:
            item_id = int(item["id"])
            src = Path(item["source_path"])
            expected_size = item["file_size"]
            expected_hash = item["sha256"]

            try:
                exists = src.exists() or src.is_symlink()
                if not exists:
                    self.db.update_item_status(
                        item_id,
                        ItemStatus.FAILED,
                        error_message="File already absent after interrupted deletion; manual review required.",
                    )
                    absent += 1
                elif verify_file_identity(src, expected_size, expected_hash):
                    self.db.update_item_status(
                        item_id,
                        ItemStatus.FAILED,
                        error_message="Interrupted before deletion; original file intact.",
                    )
                    intact += 1
                else:
                    self.db.update_item_status(
                        item_id,
                        ItemStatus.FAILED,
                        error_message="File exists but changed after scan; manual review required.",
                    )
                    changed_or_unknown += 1
            except OSError as exc:
                self.db.update_item_status(
                    item_id,
                    ItemStatus.FAILED,
                    error_message=f"File state cannot be determined ({exc}); manual review required.",
                )
                changed_or_unknown += 1

        self.db.update_operation_status(op_id, OperationStatus.INTERRUPTED, ended=True)
        logger.warning(
            "Reconciled interrupted delete operation %s: intact=%d, absent=%d, uncertain=%d",
            op_id,
            intact,
            absent,
            changed_or_unknown,
        )
        return {
            "operation_id": op_id,
            "previous_status": OperationStatus.IN_PROGRESS,
            "new_status": OperationStatus.INTERRUPTED,
            "intact": intact,
            "absent": absent,
            "uncertain": changed_or_unknown,
        }

    def _reconcile_in_progress_copy(self, op: dict[str, Any]) -> dict[str, Any]:
        """Reconcile interrupted backup or restore copy operations without auto-deleting."""
        op_id = int(op["id"])
        pending_items = self.db.get_operation_items(
            op_id,
            statuses=(ItemStatus.PENDING,),
        )
        promoted = 0
        failed = 0
        for item in pending_items:
            item_id = int(item["id"])
            dst = Path(item["dest_path"])
            expected_size = item["file_size"]
            expected_hash = item["sha256"]

            dst_exists = dst.exists() or dst.is_symlink()
            if dst_exists and verify_file_identity(dst, expected_size, expected_hash):
                self.db.update_item_status(item_id, ItemStatus.SUCCESS)
                promoted += 1
            elif dst_exists:
                self.db.update_item_status(
                    item_id,
                    ItemStatus.FAILED,
                    error_message=(
                        "Partial backup/restore destination copy detected after crash; "
                        "not auto-deleted. Inspect and remove manually."
                    ),
                )
                failed += 1
            else:
                self.db.update_item_status(
                    item_id,
                    ItemStatus.FAILED,
                    error_message="Interrupted before copy completed; source intact.",
                )
                failed += 1

        self.db.update_operation_status(op_id, OperationStatus.INTERRUPTED, ended=True)
        return {
            "operation_id": op_id,
            "previous_status": OperationStatus.IN_PROGRESS,
            "new_status": OperationStatus.INTERRUPTED,
            "promoted": promoted,
            "failed": failed,
        }

    def _reconcile_rolling_back(self, op: dict[str, Any]) -> dict[str, Any]:
        op_id = int(op["id"])
        items = self.db.get_operation_items(
            op_id,
            statuses=(ItemStatus.SUCCESS, ItemStatus.ROLLBACK_FAILED),
            descending=True,
        )
        auto_reverted = 0
        conflicts = 0
        still_pending_rollback = 0

        for item in items:
            item_id = int(item["id"])
            src = Path(item["source_path"])
            dst = Path(item["dest_path"])
            expected_size = item["file_size"]
            expected_hash = item["sha256"]

            src_exists = src.exists() or src.is_symlink()
            dst_exists = dst.exists() or dst.is_symlink()

            if src_exists and not dst_exists:
                if verify_file_identity(src, expected_size, expected_hash):
                    self.db.update_item_status(item_id, ItemStatus.REVERTED, error_message=None)
                    auto_reverted += 1
                else:
                    self.db.update_item_status(
                        item_id,
                        ItemStatus.ROLLBACK_FAILED,
                        error_message="Source exists with mismatched file identity after interrupted rollback.",
                    )
                    conflicts += 1
            elif dst_exists and not src_exists:
                if verify_file_identity(dst, expected_size, expected_hash):
                    still_pending_rollback += 1
                else:
                    self.db.update_item_status(
                        item_id,
                        ItemStatus.ROLLBACK_FAILED,
                        error_message="Destination file modified or replaced externally.",
                    )
                    conflicts += 1
            elif src_exists and dst_exists:
                self.db.update_item_status(
                    item_id,
                    ItemStatus.ROLLBACK_FAILED,
                    error_message="Both source and destination exist after interrupted rollback; manual resolution required.",
                )
                conflicts += 1
            else:
                self.db.update_item_status(
                    item_id,
                    ItemStatus.ROLLBACK_FAILED,
                    error_message="Both source and destination missing after crash.",
                )
                conflicts += 1

        if still_pending_rollback == 0:
            new_status = (
                OperationStatus.ROLLED_BACK if conflicts == 0 else OperationStatus.ROLLBACK_PARTIAL
            )
            self.db.update_operation_status(op_id, new_status, ended=True)
        else:
            new_status = OperationStatus.ROLLING_BACK

        return {
            "operation_id": op_id,
            "previous_status": OperationStatus.ROLLING_BACK,
            "new_status": new_status,
            "auto_reverted": auto_reverted,
            "conflicts": conflicts,
            "resumable": still_pending_rollback,
        }

    def rollback_operation(
        self,
        operation_id: int,
        *,
        retry_conflicts: bool = False,
    ) -> dict[str, Any]:
        """Execute resumable, identity-verified reverse-order rollback."""
        op = self.db.get_operation(operation_id)
        if op is None:
            raise RollbackConflictError(f"Operation {operation_id} not found.")
        if not op["reversible"]:
            raise RollbackConflictError(
                f"Operation {operation_id} ({op['module']}) is not reversible."
            )
        if op["status"] == OperationStatus.ROLLED_BACK:
            raise RollbackConflictError(f"Operation {operation_id} is already rolled back.")

        self.db.update_operation_status(
            operation_id,
            OperationStatus.ROLLING_BACK,
            ended=False,
        )

        target_statuses = (
            (ItemStatus.SUCCESS, ItemStatus.ROLLBACK_FAILED)
            if retry_conflicts
            else (ItemStatus.SUCCESS,)
        )
        items = self.db.get_operation_items(
            operation_id,
            statuses=target_statuses,
            descending=True,
        )

        reverted = 0
        conflicts: list[dict[str, str]] = []

        for item in items:
            item_id = int(item["id"])
            src = Path(item["source_path"])
            dst = Path(item["dest_path"])
            expected_size = item["file_size"]
            expected_hash = item["sha256"]

            if src.exists() or src.is_symlink():
                reason = f"Source path already exists (collision): {src}"
                self.db.update_item_status(item_id, ItemStatus.ROLLBACK_FAILED, error_message=reason)
                conflicts.append({"source": str(src), "dest": str(dst), "reason": reason})
                continue

            if not dst.exists() or dst.is_symlink():
                reason = f"Destination file missing or is a symlink: {dst}"
                self.db.update_item_status(item_id, ItemStatus.ROLLBACK_FAILED, error_message=reason)
                conflicts.append({"source": str(src), "dest": str(dst), "reason": reason})
                continue

            if not verify_file_identity(dst, expected_size, expected_hash):
                reason = "Destination file modified or replaced after operation; rollback blocked."
                self.db.update_item_status(item_id, ItemStatus.ROLLBACK_FAILED, error_message=reason)
                conflicts.append({"source": str(src), "dest": str(dst), "reason": reason})
                continue

            try:
                src.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(dst), str(src))
                if not verify_file_identity(src, expected_size, expected_hash):
                    reason = "Post-rollback identity verification failed at source path."
                    self.db.update_item_status(
                        item_id,
                        ItemStatus.ROLLBACK_FAILED,
                        error_message=reason,
                    )
                    conflicts.append({"source": str(src), "dest": str(dst), "reason": reason})
                    continue
                self.db.update_item_status(item_id, ItemStatus.REVERTED, error_message=None)
                reverted += 1
            except OSError as exc:
                reason = f"Filesystem error during rollback: {exc}"
                self.db.update_item_status(item_id, ItemStatus.ROLLBACK_FAILED, error_message=reason)
                conflicts.append({"source": str(src), "dest": str(dst), "reason": reason})

        remaining_failed = self.db.get_operation_items(
            operation_id,
            statuses=(ItemStatus.ROLLBACK_FAILED, ItemStatus.SUCCESS),
        )
        final_status = (
            OperationStatus.ROLLED_BACK
            if not remaining_failed
            else OperationStatus.ROLLBACK_PARTIAL
        )
        self.db.update_operation_status(operation_id, final_status, ended=True)

        return {
            "operation_id": operation_id,
            "status": final_status,
            "reverted": reverted,
            "conflicts": conflicts,
        }
