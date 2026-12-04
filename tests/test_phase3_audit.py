"""Phase 3 audit verification tests: SQLite concurrency, crash matrix, and resumable rollback."""

from __future__ import annotations

import shutil
import threading
from pathlib import Path

from automation_suite.storage.database import Database, ItemStatus, OperationStatus
from automation_suite.storage.history_manager import HistoryManager


def test_sqlite_multithreaded_concurrent_writes_and_reads(tmp_path: Path) -> None:
    db = Database(tmp_path / "concurrent.db")
    errors: list[Exception] = []

    def worker(worker_idx: int) -> None:
        try:
            op_id = db.create_operation("audit_test", f"worker_{worker_idx}", reversible=True)
            for i in range(10):
                item_id = db.add_operation_item(
                    op_id,
                    f"/tmp/src_{worker_idx}_{i}.txt",
                    f"/tmp/dst_{worker_idx}_{i}.txt",
                    file_size=100 + i,
                    mtime_ns=123456789,
                    sha256="deadbeef",
                    item_status=ItemStatus.PENDING,
                )
                db.update_item_status(item_id, ItemStatus.SUCCESS)
            db.update_operation_status(op_id, OperationStatus.COMPLETED)
            _ = db.list_operations(limit=20)
            _ = db.get_dashboard_stats()
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    try:
        threads = [threading.Thread(target=worker, args=(idx,)) for idx in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=5.0)

        assert not errors, f"Unexpected SQLite concurrency errors: {errors}"
        stats = db.get_dashboard_stats()
        assert stats["total_operations"] == 6
        assert stats["total_files_processed"] == 60
    finally:
        db.close()


def test_file_identity_records_size_mtime_ns_and_sha256(tmp_path: Path) -> None:
    db = Database(tmp_path / "identity.db")
    try:
        hm = HistoryManager(db)
        src = tmp_path / "sample.bin"
        src.write_bytes(b"abc123")
        dst = tmp_path / "out" / "sample.bin"
        dst.parent.mkdir()

        op_id = hm.start_operation("file_organizer", "organize", reversible=True)
        item_id = hm.record_pending_item(op_id, src, dst)
        items = db.get_operation_items(op_id)
        assert len(items) == 1
        assert items[0]["id"] == item_id
        assert items[0]["file_size"] == 6
        assert isinstance(items[0]["mtime_ns"], int) and items[0]["mtime_ns"] > 0
        assert len(items[0]["sha256"]) == 64
    finally:
        db.close()


def test_crash_recovery_before_mutation_duplicate_copy_and_ambiguous_states(tmp_path: Path) -> None:
    db = Database(tmp_path / "crash_matrix.db")
    try:
        hm = HistoryManager(db)
        op_id = hm.start_operation("file_organizer", "organize", reversible=True)

        # 1. Crash BEFORE mutation (source exists, dest absent)
        s1 = tmp_path / "before_mutation.txt"
        s1.write_text("intact", encoding="utf-8")
        d1 = tmp_path / "out" / "before_mutation.txt"
        d1.parent.mkdir()
        hm.record_pending_item(op_id, s1, d1)

        # 2. Crash after cross-FS copy, before source delete (both exist with matching SHA-256)
        s2 = tmp_path / "dup_copy.txt"
        s2.write_text("exact-same-content", encoding="utf-8")
        d2 = tmp_path / "out" / "dup_copy.txt"
        hm.record_pending_item(op_id, s2, d2)
        shutil.copy2(str(s2), str(d2))

        # 3. Ambiguous destination mismatch (source absent, dest modified)
        s3 = tmp_path / "mismatch.txt"
        s3.write_text("original", encoding="utf-8")
        d3 = tmp_path / "out" / "mismatch.txt"
        hm.record_pending_item(op_id, s3, d3)
        s3.unlink()
        d3.write_text("tampered", encoding="utf-8")

        # 4. Both missing
        s4 = tmp_path / "missing.txt"
        s4.write_text("gone", encoding="utf-8")
        d4 = tmp_path / "out" / "missing.txt"
        hm.record_pending_item(op_id, s4, d4)
        s4.unlink()

        reports = hm.reconcile_unfinished_operations()
        assert len(reports) == 1
        assert reports[0]["promoted"] == 0
        assert reports[0]["failed"] == 4

        items = db.get_operation_items(op_id)
        assert all(it["item_status"] == ItemStatus.FAILED for it in items)
        assert "before filesystem mutation" in items[0]["error_message"]
        assert "duplicate copy exists at both paths" in items[1]["error_message"]
        assert "identity mismatch" in items[2]["error_message"]
        assert "Both source and destination missing" in items[3]["error_message"]

        # Never auto-delete uncertain files
        assert s1.exists()
        assert s2.exists() and d2.exists()
        assert d3.exists()
    finally:
        db.close()


def test_reverse_order_resumable_rollback_and_source_collision(
    tmp_path: Path,
    monkeypatch,
) -> None:
    db = Database(tmp_path / "rollback_audit.db")
    try:
        hm = HistoryManager(db)
        op_id = hm.start_operation("batch_renamer", "rename", reversible=True)
        out_dir = tmp_path / "out"
        out_dir.mkdir()

        pairs: list[tuple[Path, Path]] = []
        for idx in range(1, 4):
            s = tmp_path / f"file_{idx}.txt"
            s.write_text(f"payload-{idx}", encoding="utf-8")
            d = out_dir / f"renamed_{idx}.txt"
            item_id = hm.record_pending_item(op_id, s, d)
            shutil.move(str(s), str(d))
            hm.mark_item_success(item_id, d)
            pairs.append((s, d))
        hm.finish_operation(op_id, OperationStatus.COMPLETED)

        # Verify reverse-order execution via move spy
        move_order: list[str] = []
        real_move = shutil.move

        def tracking_move(src_str: str, dst_str: str) -> str:
            move_order.append(Path(src_str).name)
            return real_move(src_str, dst_str)

        monkeypatch.setattr(shutil, "move", tracking_move)
        res = hm.rollback_operation(op_id)
        assert res["status"] == OperationStatus.ROLLED_BACK
        assert res["reverted"] == 3
        assert move_order == ["renamed_3.txt", "renamed_2.txt", "renamed_1.txt"]

        # Test source collision blocking rollback
        op2 = hm.start_operation("file_organizer", "organize", reversible=True)
        cs = tmp_path / "collide.txt"
        cs.write_text("original", encoding="utf-8")
        cd = out_dir / "collide.txt"
        cid = hm.record_pending_item(op2, cs, cd)
        real_move(str(cs), str(cd))
        hm.mark_item_success(cid, cd)
        hm.finish_operation(op2, OperationStatus.COMPLETED)

        cs.write_text("new-user-file", encoding="utf-8")
        res2 = hm.rollback_operation(op2)
        assert res2["status"] == OperationStatus.ROLLBACK_PARTIAL
        assert len(res2["conflicts"]) == 1
        assert cs.read_text(encoding="utf-8") == "new-user-file"
        assert cd.exists()
    finally:
        db.close()


def test_resumable_rollback_after_mid_rollback_crash_and_mismatch_conflict(tmp_path: Path) -> None:
    db = Database(tmp_path / "resume_rollback.db")
    try:
        hm = HistoryManager(db)
        out_dir = tmp_path / "out"
        out_dir.mkdir()

        op_id = hm.start_operation("file_organizer", "organize", reversible=True)

        # Item 1: already reverted before crash (source exists with matching hash, item_status=REVERTED)
        s1 = tmp_path / "r1.txt"
        s1.write_text("one", encoding="utf-8")
        d1 = out_dir / "r1.txt"
        i1 = hm.record_pending_item(op_id, s1, d1)
        shutil.move(str(s1), str(d1))
        hm.mark_item_success(i1, d1)

        # Item 2: still at dest when crash happened
        s2 = tmp_path / "r2.txt"
        s2.write_text("two", encoding="utf-8")
        d2 = out_dir / "r2.txt"
        i2 = hm.record_pending_item(op_id, s2, d2)
        shutil.move(str(s2), str(d2))
        hm.mark_item_success(i2, d2)

        # Item 3: FS rollback moved back, crash before SQLite commit, AND file was tampered -> conflict!
        s3 = tmp_path / "r3.txt"
        s3.write_text("three", encoding="utf-8")
        d3 = out_dir / "r3.txt"
        i3 = hm.record_pending_item(op_id, s3, d3)
        shutil.move(str(s3), str(d3))
        hm.mark_item_success(i3, d3)

        # Simulate mid-rollback crash state
        db.update_operation_status(op_id, OperationStatus.ROLLING_BACK, ended=False)
        shutil.move(str(d1), str(s1))
        db.update_item_status(i1, ItemStatus.REVERTED)
        shutil.move(str(d3), str(s3))
        s3.write_text("tampered-three", encoding="utf-8")

        reports = hm.reconcile_unfinished_operations()
        assert len(reports) == 1
        assert reports[0]["new_status"] == OperationStatus.ROLLING_BACK
        assert reports[0]["resumable"] == 1
        assert reports[0]["conflicts"] == 1

        # Resume rollback: Item 2 reverts cleanly; Item 3 stays ROLLBACK_FAILED
        resumed = hm.rollback_operation(op_id)
        assert resumed["reverted"] == 1
        assert resumed["status"] == OperationStatus.ROLLBACK_PARTIAL
        assert s2.exists() and not d2.exists()
        items = {it["id"]: it for it in db.get_operation_items(op_id)}
        assert items[i1]["item_status"] == ItemStatus.REVERTED
        assert items[i2]["item_status"] == ItemStatus.REVERTED
        assert items[i3]["item_status"] == ItemStatus.ROLLBACK_FAILED
    finally:
        db.close()
