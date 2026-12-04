"""Unit tests for write-ahead journaling, identity-verified rollback, and crash recovery."""

from __future__ import annotations

import shutil
from pathlib import Path

from automation_suite.storage.database import Database, ItemStatus, OperationStatus
from automation_suite.storage.history_manager import HistoryManager


def test_journal_and_identity_verified_rollback(tmp_path: Path) -> None:
    db = Database(tmp_path / "history.db")
    try:
        hm = HistoryManager(db)
        src = tmp_path / "photo.jpg"
        src.write_bytes(b"original-image-bytes")
        dst_dir = tmp_path / "Images"
        dst_dir.mkdir()
        dst = dst_dir / "photo.jpg"

        op_id = hm.start_operation("file_organizer", "organize", reversible=True)
        item_id = hm.record_pending_item(op_id, src, dst)
        shutil.move(str(src), str(dst))
        hm.mark_item_success(item_id, dst, expected_size=len(b"original-image-bytes"))
        hm.finish_operation(op_id, OperationStatus.COMPLETED)

        result = hm.rollback_operation(op_id)
        assert result["status"] == OperationStatus.ROLLED_BACK
        assert result["reverted"] == 1
        assert src.exists()
        assert not dst.exists()
    finally:
        db.close()


def test_rollback_blocked_when_destination_modified(tmp_path: Path) -> None:
    db = Database(tmp_path / "history.db")
    try:
        hm = HistoryManager(db)
        src = tmp_path / "notes.txt"
        src.write_text("v1", encoding="utf-8")
        dst = tmp_path / "Docs" / "notes.txt"
        dst.parent.mkdir()

        op_id = hm.start_operation("file_organizer", "organize", reversible=True)
        item_id = hm.record_pending_item(op_id, src, dst)
        shutil.move(str(src), str(dst))
        hm.mark_item_success(item_id, dst)
        hm.finish_operation(op_id, OperationStatus.COMPLETED)

        # External modification at destination
        dst.write_text("v2-modified-by-user", encoding="utf-8")

        result = hm.rollback_operation(op_id)
        assert result["status"] == OperationStatus.ROLLBACK_PARTIAL
        assert result["reverted"] == 0
        assert len(result["conflicts"]) == 1
        assert not src.exists()
        assert dst.read_text(encoding="utf-8") == "v2-modified-by-user"
    finally:
        db.close()


def test_startup_reconciliation_in_progress_and_cross_fs_partial_copy(tmp_path: Path) -> None:
    db = Database(tmp_path / "history.db")
    try:
        hm = HistoryManager(db)
        op_id = hm.start_operation("file_organizer", "organize", reversible=True)

        # Case 1: Move finished before crash (source gone, dest matches)
        f1_src = tmp_path / "f1.txt"
        f1_src.write_text("file-one", encoding="utf-8")
        f1_dst = tmp_path / "out" / "f1.txt"
        f1_dst.parent.mkdir()
        hm.record_pending_item(op_id, f1_src, f1_dst)
        shutil.move(str(f1_src), str(f1_dst))

        # Case 2: Cross-FS partial copy (both exist, dest truncated)
        f2_src = tmp_path / "f2.txt"
        f2_src.write_text("file-two-full-content", encoding="utf-8")
        f2_dst = tmp_path / "out" / "f2.txt"
        hm.record_pending_item(op_id, f2_src, f2_dst)
        f2_dst.write_text("file-two", encoding="utf-8")  # partial copy

        reports = hm.reconcile_unfinished_operations()
        assert len(reports) == 1
        assert reports[0]["new_status"] == OperationStatus.INTERRUPTED
        assert reports[0]["promoted"] == 1
        assert reports[0]["failed"] == 1

        # Partial destination file must NEVER be auto-deleted
        assert f2_src.exists()
        assert f2_dst.exists()
    finally:
        db.close()


def test_startup_reconciliation_crash_after_fs_rollback_before_sqlite_commit(tmp_path: Path) -> None:
    db = Database(tmp_path / "history.db")
    try:
        hm = HistoryManager(db)
        src = tmp_path / "data.csv"
        src.write_text("a,b\n1,2\n", encoding="utf-8")
        dst = tmp_path / "archive" / "data.csv"
        dst.parent.mkdir()

        op_id = hm.start_operation("file_organizer", "organize", reversible=True)
        item_id = hm.record_pending_item(op_id, src, dst)
        shutil.move(str(src), str(dst))
        hm.mark_item_success(item_id, dst)

        # Simulate crash mid-rollback: status=ROLLING_BACK, file moved back, item still SUCCESS
        db.update_operation_status(op_id, OperationStatus.ROLLING_BACK, ended=False)
        shutil.move(str(dst), str(src))

        reports = hm.reconcile_unfinished_operations()
        assert len(reports) == 1
        assert reports[0]["auto_reverted"] == 1
        assert reports[0]["new_status"] == OperationStatus.ROLLED_BACK

        items = db.get_operation_items(op_id)
        assert items[0]["item_status"] == ItemStatus.REVERTED
    finally:
        db.close()
