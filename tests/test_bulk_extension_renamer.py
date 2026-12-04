"""Comprehensive tests for Module 5: Bulk File Extension Renamer."""

from __future__ import annotations

import queue
import shutil
from pathlib import Path

import pytest

from automation_suite.app import AutomationApp
from automation_suite.automation.bulk_extension_renamer import (
    BulkExtensionRenamer,
    normalize_extension,
)
from automation_suite.core.exceptions import (
    CollisionError,
    FilenameValidationError,
    TaskCancelledError,
)
from automation_suite.core.task_manager import TaskContext
from automation_suite.storage.database import Database, OperationStatus
from automation_suite.storage.history_manager import HistoryManager


def test_extension_normalization_and_validation() -> None:
    assert normalize_extension("md") == ".md"
    assert normalize_extension(" .JSON ") == ".JSON"
    for bad in ("", " ", ".", "bad/ext", "a b", "bad<ext"):
        with pytest.raises(FilenameValidationError):
            normalize_extension(bad)


def test_collect_preview_execute_and_rollback(tmp_path: Path) -> None:
    work = tmp_path / "notes"
    sub = work / "sub"
    sub.mkdir(parents=True)
    f1 = work / "readme.txt"
    f2 = sub / "guide.txt"
    f3 = work / "ignore.tmp"
    f4 = work / "keep.py"
    f1.write_text("r1", encoding="utf-8")
    f2.write_text("g2", encoding="utf-8")
    f3.write_text("tmp", encoding="utf-8")
    f4.write_text("py", encoding="utf-8")

    outside = tmp_path / "outside.txt"
    outside.write_text("x", encoding="utf-8")
    (work / "link.txt").symlink_to(outside)

    renamer = BulkExtensionRenamer()
    root, files, pre_skipped = renamer.collect_from_directory(
        work,
        recursive=True,
        source_extension=".txt",
        excluded_extensions={".tmp"},
    )
    assert len(files) == 2
    assert any("Symbolic link" in r for _, r in pre_skipped)

    preview = renamer.preview(files, "md", root_dir=root, pre_skipped=pre_skipped)
    assert not preview.conflicts
    assert {it.new_name for it in preview.items} == {"readme.md", "guide.md"}
    # Dry-run preview must not mutate disk
    assert f1.exists() and f2.exists()

    db = Database(tmp_path / "ext.db")
    try:
        hm = HistoryManager(db)
        res = renamer.execute(preview, hm)
        assert res.status == OperationStatus.COMPLETED
        assert res.renamed_count == 2
        assert (work / "readme.md").read_text(encoding="utf-8") == "r1"
        assert (sub / "guide.md").read_text(encoding="utf-8") == "g2"
        assert f4.exists()

        rb = hm.rollback_operation(res.operation_id)
        assert rb["status"] == OperationStatus.ROLLED_BACK
        assert rb["reverted"] == 2
        assert f1.exists() and f2.exists()
    finally:
        db.close()


def test_collisions_cancellation_os_error_and_crash_recovery(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    work = tmp_path / "conflicts"
    work.mkdir()
    a_txt = work / "doc.txt"
    a_log = work / "doc.log"
    b_txt = work / "other.txt"
    a_txt.write_text("a", encoding="utf-8")
    a_log.write_text("b", encoding="utf-8")
    b_txt.write_text("c", encoding="utf-8")

    renamer = BulkExtensionRenamer()
    # Both doc.txt and doc.log -> doc.md = duplicate collision
    prev_dup = renamer.preview([a_txt, a_log], ".md")
    assert len(prev_dup.conflicts) == 1

    db = Database(tmp_path / "ext_err.db")
    try:
        hm = HistoryManager(db)
        with pytest.raises(CollisionError):
            renamer.execute(prev_dup, hm)

        # Cancellation check
        prev_ok = renamer.preview([a_txt, b_txt], ".md")
        ctx = TaskContext("e", queue.Queue())
        ctx.cancel_event.set()
        with pytest.raises(TaskCancelledError):
            renamer.execute(prev_ok, hm, task_ctx=ctx)
        assert a_txt.exists() and b_txt.exists()

        # Partial PermissionError
        real_move = shutil.move

        def flaky_move(s: str, d: str) -> str:
            if Path(s).name == "other.txt":
                raise PermissionError("Denied")
            return real_move(s, d)

        monkeypatch.setattr(shutil, "move", flaky_move)
        res = renamer.execute(prev_ok, hm)
        assert res.status == OperationStatus.PARTIAL
        assert res.renamed_count == 1
        assert res.failed_count == 1
        monkeypatch.setattr(shutil, "move", real_move)

        # Crash recovery on PENDING rename
        op_id = hm.start_operation("extension_renamer", "rename_extension", reversible=True)
        hm.record_pending_item(op_id, b_txt, work / "other.md")
        real_move(str(b_txt), str(work / "other.md"))
        reports = hm.reconcile_unfinished_operations()
        assert any(r["operation_id"] == op_id and r["promoted"] == 1 for r in reports)
    finally:
        db.close()


@pytest.mark.gui
def test_extension_renamer_gui_view_integration(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    gui_toplevel,
) -> None:
    from automation_suite.gui.main_window import MainWindow
    from automation_suite.gui.views import extension_renamer_view as ext_view_mod

    monkeypatch.setenv("AUTOMATION_SUITE_DATA_DIR", str(tmp_path / "app_data"))
    work = tmp_path / "gui_ext"
    work.mkdir()
    f = work / "note.txt"
    f.write_text("hello", encoding="utf-8")

    app = AutomationApp()
    win = MainWindow(app, root=gui_toplevel)
    try:
        win.navigate("extension_renamer")
        view = win.extension_renamer_view
        view.dir_var.set(str(work))
        view.new_ext_var.set(".md")
        view._preview_changes()

        assert view._current_preview is not None
        assert str(view.execute_btn["state"]) == "normal"

        monkeypatch.setattr(ext_view_mod, "ask_confirmation", lambda *a, **k: True)
        monkeypatch.setattr(ext_view_mod, "show_info", lambda *a, **k: None)
        view._confirm_and_execute()
        for tid in app.task_manager.active_task_ids():
            app.task_manager.wait_for(tid, timeout=2.0)
        win._poll_task_events()

        assert (work / "note.md").read_text(encoding="utf-8") == "hello"
        assert str(view.undo_btn["state"]) == "normal"
    finally:
        win.shutdown()
