"""Comprehensive tests for Module 4: File Backup and Restore."""

from __future__ import annotations

import queue
import shutil
from pathlib import Path

import pytest

from automation_suite.app import AutomationApp
from automation_suite.automation.backup_manager import BackupManager
from automation_suite.core.exceptions import PathSafetyError, TaskCancelledError
from automation_suite.core.task_manager import TaskContext
from automation_suite.storage.database import Database, ItemStatus, OperationStatus
from automation_suite.storage.history_manager import HistoryManager


def test_timestamped_backup_preserves_structure_and_verifies_integrity(tmp_path: Path) -> None:
    src = tmp_path / "source"
    nested = src / "sub" / "deep"
    nested.mkdir(parents=True)
    (src / "root.txt").write_text("root-data", encoding="utf-8")
    (nested / "item.bin").write_bytes(b"binary-payload")

    dest_parent = tmp_path / "backups"
    dest_parent.mkdir()

    db = Database(tmp_path / "backup.db")
    try:
        hm = HistoryManager(db)
        bm = BackupManager()
        plan = bm.plan_backup(src, dest_parent)
        assert plan.backup_dir.name.startswith("backup_")

        res = bm.execute_backup(plan, hm, verify_integrity=True)
        assert res.status == OperationStatus.COMPLETED
        assert res.copied_count == 2
        assert res.verified_count == 2
        assert (res.backup_dir / "root.txt").read_text(encoding="utf-8") == "root-data"
        assert (res.backup_dir / "sub" / "deep" / "item.bin").read_bytes() == b"binary-payload"

        detected = bm.detect_existing_backups(dest_parent)
        assert res.backup_dir in detected
    finally:
        db.close()


def test_self_nesting_and_symlink_rejection(tmp_path: Path) -> None:
    src = tmp_path / "project"
    sub = src / "inside"
    sub.mkdir(parents=True)
    outside = tmp_path / "outside.txt"
    outside.write_text("secret", encoding="utf-8")
    (src / "real.txt").write_text("real", encoding="utf-8")
    (src / "link.txt").symlink_to(outside)

    bm = BackupManager()
    with pytest.raises(PathSafetyError):
        bm.plan_backup(src, sub)

    dest = tmp_path / "backups"
    dest.mkdir()
    plan = bm.plan_backup(src, dest)
    assert [p.name for p in plan.files] == ["real.txt"]
    assert any("Symbolic link" in r for _, r in plan.skipped)


def test_restore_preview_and_conflict_policies_never_overwrite(tmp_path: Path) -> None:
    backup = tmp_path / "backup_20261204_120000"
    (backup / "sub").mkdir(parents=True)
    (backup / "a.txt").write_text("backup-a", encoding="utf-8")
    (backup / "sub" / "b.txt").write_text("backup-b", encoding="utf-8")

    restore_target = tmp_path / "restore_here"
    restore_target.mkdir()
    (restore_target / "a.txt").write_text("existing-user-a", encoding="utf-8")

    db = Database(tmp_path / "restore.db")
    try:
        hm = HistoryManager(db)
        bm = BackupManager()

        # Policy 1: skip existing
        prev_skip = bm.preview_restore(backup, restore_target, conflict_policy="skip")
        assert len(prev_skip.conflicts) == 1
        assert len(prev_skip.files_to_copy) == 1
        res_skip = bm.execute_restore(prev_skip, hm)
        assert res_skip.restored_count == 1
        assert res_skip.skipped_conflicts == 1
        assert (restore_target / "a.txt").read_text(encoding="utf-8") == "existing-user-a"
        assert (restore_target / "sub" / "b.txt").read_text(encoding="utf-8") == "backup-b"

        # Policy 2: rename conflicting file
        prev_ren = bm.preview_restore(backup, restore_target, conflict_policy="rename")
        res_ren = bm.execute_restore(prev_ren, hm)
        assert res_ren.restored_count == 2
        assert (restore_target / "a.txt").read_text(encoding="utf-8") == "existing-user-a"
        assert (restore_target / "a (1).txt").read_text(encoding="utf-8") == "backup-a"
    finally:
        db.close()


def test_partial_permission_error_cancellation_and_crash_recovery(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    src = tmp_path / "src"
    src.mkdir()
    (src / "ok.txt").write_text("ok-content", encoding="utf-8")
    (src / "fail.txt").write_text("fail-content", encoding="utf-8")
    dest = tmp_path / "backups"
    dest.mkdir()

    db = Database(tmp_path / "partial.db")
    try:
        hm = HistoryManager(db)
        bm = BackupManager()
        plan = bm.plan_backup(src, dest)

        real_copy2 = shutil.copy2

        def flaky_copy(s: str, d: str) -> str:
            if Path(s).name == "fail.txt":
                raise PermissionError("Simulated permission error")
            return real_copy2(s, d)

        monkeypatch.setattr(shutil, "copy2", flaky_copy)
        res = bm.execute_backup(plan, hm)
        assert res.status == OperationStatus.PARTIAL
        assert res.copied_count == 1
        assert res.failed_count == 1

        # Cancellation test
        monkeypatch.setattr(shutil, "copy2", real_copy2)
        plan2 = bm.plan_backup(src, dest)
        ctx = TaskContext("b", queue.Queue())
        ctx.cancel_event.set()
        with pytest.raises(TaskCancelledError):
            bm.execute_backup(plan2, hm, task_ctx=ctx)

        # Crash recovery for interrupted copy operation
        op_id = hm.start_operation("backup_restore", "backup", reversible=False)
        s_done = src / "ok.txt"
        d_done = tmp_path / "crashed_backup" / "ok.txt"
        d_done.parent.mkdir()
        hm.record_pending_item(op_id, s_done, d_done)
        real_copy2(str(s_done), str(d_done))

        s_part = src / "fail.txt"
        d_part = tmp_path / "crashed_backup" / "fail.txt"
        hm.record_pending_item(op_id, s_part, d_part)
        d_part.write_text("partial", encoding="utf-8")

        reports = hm.reconcile_unfinished_operations()
        assert len(reports) == 1
        assert reports[0]["promoted"] == 1
        assert reports[0]["failed"] == 1
        assert d_part.exists()  # partial copy never auto-deleted
        items = db.get_operation_items(op_id)
        assert items[0]["item_status"] == ItemStatus.SUCCESS
        assert items[1]["item_status"] == ItemStatus.FAILED
    finally:
        db.close()


@pytest.mark.gui
def test_backup_restore_gui_view_integration(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    gui_toplevel,
) -> None:
    from automation_suite.gui.main_window import MainWindow
    from automation_suite.gui.views import backup_restore_view as br_view_mod

    monkeypatch.setenv("AUTOMATION_SUITE_DATA_DIR", str(tmp_path / "app_data"))
    src = tmp_path / "gui_src"
    src.mkdir()
    (src / "doc.txt").write_text("hello", encoding="utf-8")
    dest = tmp_path / "gui_backups"
    dest.mkdir()
    restore_dir = tmp_path / "gui_restored"
    restore_dir.mkdir()

    app = AutomationApp()
    win = MainWindow(app, root=gui_toplevel)
    try:
        win.navigate("backup_restore")
        view = win.backup_restore_view
        view.src_dir_var.set(str(src))
        view.dest_dir_var.set(str(dest))

        monkeypatch.setattr(br_view_mod, "ask_confirmation", lambda *a, **k: True)
        monkeypatch.setattr(br_view_mod, "show_info", lambda *a, **k: None)

        view._confirm_and_backup()
        for tid in app.task_manager.active_task_ids():
            app.task_manager.wait_for(tid, timeout=2.0)
        win._poll_task_events()

        backup_path = Path(view.restore_backup_var.get())
        assert (backup_path / "doc.txt").read_text(encoding="utf-8") == "hello"

        view.restore_target_var.set(str(restore_dir))
        view._preview_restore()
        assert str(view.execute_restore_btn["state"]) == "normal"

        view._confirm_and_restore()
        for tid in app.task_manager.active_task_ids():
            app.task_manager.wait_for(tid, timeout=2.0)
        win._poll_task_events()
        assert (restore_dir / "doc.txt").read_text(encoding="utf-8") == "hello"
    finally:
        win.shutdown()
