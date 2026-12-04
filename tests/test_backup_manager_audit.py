"""Module 4 audit regression tests: integrity verification, restore tampering, disk-full, and cancel."""

from __future__ import annotations

import errno
import queue
import shutil
from pathlib import Path

import pytest

from automation_suite.automation.backup_manager import BackupManager
from automation_suite.core.exceptions import TaskCancelledError
from automation_suite.core.task_manager import TaskContext
from automation_suite.storage.database import Database, ItemStatus, OperationStatus
from automation_suite.storage.history_manager import HistoryManager


def test_verify_backup_detects_intact_corrupted_and_incomplete_backups(tmp_path: Path) -> None:
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.txt").write_text("alpha", encoding="utf-8")
    (src / "b.txt").write_text("beta", encoding="utf-8")
    dest = tmp_path / "backups"
    dest.mkdir()

    db = Database(tmp_path / "verify.db")
    try:
        hm = HistoryManager(db)
        bm = BackupManager()
        plan = bm.plan_backup(src, dest)
        res = bm.execute_backup(plan, hm, verify_integrity=True)

        ok_report = bm.verify_backup(res.backup_dir, source_dir=src)
        assert ok_report["ok"] is True
        assert ok_report["checked_files"] == 2

        # Corrupt one backed-up file and remove another
        (res.backup_dir / "a.txt").write_text("corrupted", encoding="utf-8")
        (res.backup_dir / "b.txt").unlink()
        bad_report = bm.verify_backup(res.backup_dir, source_dir=src)
        assert bad_report["ok"] is False
        assert bad_report["mismatched"] == ["a.txt"]
        assert bad_report["missing"] == ["b.txt"]
    finally:
        db.close()


def test_restore_rejects_corrupted_backup_and_handles_late_target_collision(tmp_path: Path) -> None:
    backup = tmp_path / "backup_20261204_150000"
    backup.mkdir()
    (backup / "ok.txt").write_text("good", encoding="utf-8")
    (backup / "tampered.txt").write_text("original-backup", encoding="utf-8")
    restore_dir = tmp_path / "restore"
    restore_dir.mkdir()

    db = Database(tmp_path / "restore_audit.db")
    try:
        hm = HistoryManager(db)
        bm = BackupManager()
        preview = bm.preview_restore(backup, restore_dir, conflict_policy="skip")

        # Tamper with backup file after preview & create a late collision at ok.txt
        (backup / "tampered.txt").write_text("corrupted-after-preview", encoding="utf-8")
        (restore_dir / "ok.txt").write_text("user-created-late", encoding="utf-8")

        res = bm.execute_restore(preview, hm)
        assert res.restored_count == 0
        assert res.skipped_conflicts == 1
        assert res.failed_count == 1
        assert res.status == OperationStatus.FAILED
        assert (restore_dir / "ok.txt").read_text(encoding="utf-8") == "user-created-late"
        assert not (restore_dir / "tampered.txt").exists()
    finally:
        db.close()


def test_restore_cancellation_disk_full_and_restore_crash_recovery(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    backup = tmp_path / "backup_20261204_150001"
    backup.mkdir()
    (backup / "f1.txt").write_text("one", encoding="utf-8")
    (backup / "f2.txt").write_text("two", encoding="utf-8")
    restore_dir = tmp_path / "restore"
    restore_dir.mkdir()

    db = Database(tmp_path / "restore_fail.db")
    try:
        hm = HistoryManager(db)
        bm = BackupManager()

        # 1. Cancellation during restore
        preview = bm.preview_restore(backup, restore_dir, conflict_policy="skip")
        ctx = TaskContext("r", queue.Queue())
        ctx.cancel_event.set()
        with pytest.raises(TaskCancelledError):
            bm.execute_restore(preview, hm, task_ctx=ctx)
        assert not (restore_dir / "f1.txt").exists()

        # 2. Disk-full ENOSPC during restore
        real_copy2 = shutil.copy2

        def enospc_copy(s: str, d: str) -> str:
            if Path(s).name == "f2.txt":
                raise OSError(errno.ENOSPC, "No space left on device")
            return real_copy2(s, d)

        monkeypatch.setattr(shutil, "copy2", enospc_copy)
        res = bm.execute_restore(preview, hm)
        assert res.status == OperationStatus.PARTIAL
        assert res.restored_count == 1
        assert res.failed_count == 1
        monkeypatch.setattr(shutil, "copy2", real_copy2)

        # 3. Crash recovery for interrupted restore PENDING item (partial dest never auto-deleted)
        op_id = hm.start_operation("backup_restore", "restore", reversible=False)
        part_dst = restore_dir / "f2.txt"
        hm.record_pending_item(op_id, backup / "f2.txt", part_dst)
        part_dst.write_text("partial", encoding="utf-8")
        reports = hm.reconcile_unfinished_operations()
        assert len(reports) == 1
        assert reports[0]["failed"] == 1
        assert part_dst.exists()
        assert db.get_operation_items(op_id)[0]["item_status"] == ItemStatus.FAILED
    finally:
        db.close()
