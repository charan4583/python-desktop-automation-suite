"""Comprehensive tests for Module 1: File Organizer (backend, safety, undo, and GUI)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from automation_suite.app import AutomationApp
from automation_suite.automation.file_organizer import FileOrganizer
from automation_suite.core.exceptions import PathSafetyError, TaskCancelledError
from automation_suite.core.task_manager import TaskContext
from automation_suite.storage.database import Database, OperationStatus
from automation_suite.storage.history_manager import HistoryManager


def test_preview_is_dry_run_and_categorizes_correctly(tmp_path: Path) -> None:
    work = tmp_path / "downloads"
    work.mkdir()
    (work / "photo.JPG").write_bytes(b"img")
    (work / "report.pdf").write_bytes(b"pdf")
    (work / "script.py").write_text("print(1)", encoding="utf-8")
    (work / "notes.xyz").write_text("other", encoding="utf-8")
    (work / "temp.tmp").write_text("ignore", encoding="utf-8")

    organizer = FileOrganizer()
    preview = organizer.preview(work, excluded_extensions={".tmp"})

    assert preview.total_files_scanned == 5
    assert len(preview.items) == 4
    assert len(preview.skipped) == 1
    assert preview.category_counts == {
        "Images": 1,
        "Documents": 1,
        "Code Files": 1,
        "Other Files": 1,
    }
    # Dry-run must NOT mutate filesystem
    assert not (work / "Images").exists()
    assert (work / "photo.JPG").exists()


def test_execute_collision_safe_naming_and_rollback(tmp_path: Path) -> None:
    work = tmp_path / "docs"
    work.mkdir()
    (work / "Images").mkdir()
    (work / "Images" / "photo.jpg").write_bytes(b"existing-photo")

    (work / "photo.jpg").write_bytes(b"new-photo")
    sub1 = work / "sub1"
    sub2 = work / "sub2"
    sub1.mkdir()
    sub2.mkdir()
    (sub1 / "dup.txt").write_text("from-sub1", encoding="utf-8")
    (sub2 / "dup.txt").write_text("from-sub2", encoding="utf-8")

    db = Database(tmp_path / "history.db")
    try:
        hm = HistoryManager(db)
        organizer = FileOrganizer()
        preview = organizer.preview(work, recursive=True)
        result = organizer.execute(preview, hm)

        assert result.status == OperationStatus.COMPLETED
        assert result.moved_count == 3
        assert (work / "Images" / "photo.jpg").read_bytes() == b"existing-photo"
        assert (work / "Images" / "photo (1).jpg").read_bytes() == b"new-photo"
        assert (work / "Documents" / "dup.txt").read_text(encoding="utf-8") == "from-sub1"
        assert (work / "Documents" / "dup (1).txt").read_text(encoding="utf-8") == "from-sub2"

        # Rollback restores moved files without touching pre-existing photo.jpg
        rb = hm.rollback_operation(result.operation_id)
        assert rb["status"] == OperationStatus.ROLLED_BACK
        assert rb["reverted"] == 3
        assert (work / "photo.jpg").read_bytes() == b"new-photo"
        assert (work / "Images" / "photo.jpg").read_bytes() == b"existing-photo"
        assert (sub1 / "dup.txt").read_text(encoding="utf-8") == "from-sub1"
        assert (sub2 / "dup.txt").read_text(encoding="utf-8") == "from-sub2"
    finally:
        db.close()


def test_symlink_and_excluded_folder_rejection(tmp_path: Path) -> None:
    outside = tmp_path / "outside.txt"
    outside.write_text("secret", encoding="utf-8")

    work = tmp_path / "work"
    work.mkdir()
    (work / "real.txt").write_text("real", encoding="utf-8")
    (work / "link.txt").symlink_to(outside)

    ignored_dir = work / "node_modules"
    ignored_dir.mkdir()
    (ignored_dir / "pkg.js").write_text("js", encoding="utf-8")

    organizer = FileOrganizer()
    preview = organizer.preview(work, excluded_names={"node_modules"}, recursive=True)

    assert [i.source_path.name for i in preview.items] == ["real.txt"]
    reasons = [s.reason for s in preview.skipped]
    assert any("Symbolic link" in r for r in reasons)
    assert any("Excluded folder" in r for r in reasons)

    with pytest.raises(PathSafetyError):
        organizer.preview(work / "link.txt")


def test_cooperative_cancellation_via_task_manager(tmp_path: Path) -> None:
    work = tmp_path / "cancel_dir"
    work.mkdir()
    for idx in range(5):
        (work / f"file_{idx}.txt").write_text(f"data-{idx}", encoding="utf-8")

    db = Database(tmp_path / "cancel.db")
    try:
        hm = HistoryManager(db)
        organizer = FileOrganizer()
        preview = organizer.preview(work)

        ctx = TaskContext("t1", __import__("queue").Queue())
        ctx.cancel_event.set()

        with pytest.raises(TaskCancelledError):
            organizer.execute(preview, hm, task_ctx=ctx)

        ops = db.list_operations(module="file_organizer")
        assert len(ops) == 1
        assert ops[0]["status"] == OperationStatus.CANCELLED
        # No files moved because cancellation was checked before first item
        assert (work / "file_0.txt").exists()
    finally:
        db.close()


def test_partial_os_error_handling_and_modified_file_blocks_undo(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    work = tmp_path / "err_dir"
    work.mkdir()
    (work / "a.txt").write_text("aaa", encoding="utf-8")
    (work / "b.txt").write_text("bbb", encoding="utf-8")

    db = Database(tmp_path / "err.db")
    try:
        hm = HistoryManager(db)
        organizer = FileOrganizer()
        preview = organizer.preview(work)

        real_move = shutil.move

        def flaky_move(src: str, dst: str) -> str:
            if Path(src).name == "b.txt":
                raise PermissionError("Simulated permission denied")
            return real_move(src, dst)

        monkeypatch.setattr(shutil, "move", flaky_move)
        result = organizer.execute(preview, hm)

        assert result.status == OperationStatus.PARTIAL
        assert result.moved_count == 1
        assert result.failed_count == 1

        # Modify moved a.txt externally -> rollback must be blocked
        moved_a = work / "Documents" / "a.txt"
        moved_a.write_text("tampered", encoding="utf-8")
        rb = hm.rollback_operation(result.operation_id)
        assert rb["status"] == OperationStatus.ROLLBACK_PARTIAL
        assert len(rb["conflicts"]) == 1
    finally:
        db.close()


@pytest.mark.gui
def test_file_organizer_gui_view_integration(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    gui_toplevel,
) -> None:
    from automation_suite.gui.main_window import MainWindow

    monkeypatch.setenv("AUTOMATION_SUITE_DATA_DIR", str(tmp_path / "app_data"))
    work = tmp_path / "gui_org"
    work.mkdir()
    (work / "pic.png").write_bytes(b"png")

    app = AutomationApp()
    win = MainWindow(app, root=gui_toplevel)
    try:
        win.navigate("file_organizer")
        view = win.file_organizer_view
        view.dir_var.set(str(work))
        view._start_preview()
        for tid in app.task_manager.active_task_ids():
            app.task_manager.wait_for(tid, timeout=2.0)
        win._poll_task_events()

        assert view._current_preview is not None
        assert len(view._current_preview.items) == 1
        assert str(view.execute_btn["state"]) == "normal"
    finally:
        win.shutdown()
