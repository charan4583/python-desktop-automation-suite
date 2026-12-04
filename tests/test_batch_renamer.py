"""Comprehensive tests for Module 2: Batch File Renamer."""

from __future__ import annotations

import queue
from pathlib import Path

import pytest

from automation_suite.app import AutomationApp
from automation_suite.automation.batch_renamer import BatchRenamer, RenameRule
from automation_suite.core.exceptions import CollisionError, TaskCancelledError
from automation_suite.core.task_manager import TaskContext
from automation_suite.storage.database import Database, OperationStatus
from automation_suite.storage.history_manager import HistoryManager


def test_sequential_pattern_and_extension_preservation(tmp_path: Path) -> None:
    f1 = tmp_path / "IMG_001.jpg"
    f2 = tmp_path / "IMG_002.jpg"
    f1.write_bytes(b"img1")
    f2.write_bytes(b"img2")

    renamer = BatchRenamer()
    rule = RenameRule(pattern="Vacation_{num}", use_numbering=True, start_number=1, zero_pad=3)
    preview = renamer.preview([f1, f2], rule)

    assert not preview.conflicts
    assert [it.new_name for it in preview.items] == ["Vacation_001.jpg", "Vacation_002.jpg"]
    # Preview must not mutate disk
    assert f1.exists() and f2.exists()

    db = Database(tmp_path / "rename.db")
    try:
        hm = HistoryManager(db)
        res = renamer.execute(preview, hm)
        assert res.status == OperationStatus.COMPLETED
        assert res.renamed_count == 2
        assert (tmp_path / "Vacation_001.jpg").read_bytes() == b"img1"
        assert (tmp_path / "Vacation_002.jpg").read_bytes() == b"img2"

        # Rollback restores original names
        rb = hm.rollback_operation(res.operation_id)
        assert rb["status"] == OperationStatus.ROLLED_BACK
        assert f1.exists() and f2.exists()
    finally:
        db.close()


def test_prefix_suffix_find_replace_and_remove(tmp_path: Path) -> None:
    f = tmp_path / "draft_report_old.txt"
    f.write_text("hello", encoding="utf-8")

    renamer = BatchRenamer()
    rule = RenameRule(
        prefix="2026_",
        suffix="_final",
        find_text="report",
        replace_text="summary",
        remove_text="_old",
    )
    preview = renamer.preview([f], rule)
    assert preview.items[0].new_name == "2026_draft_summary_final.txt"


def test_duplicate_output_and_invalid_filename_conflicts_block_execution(tmp_path: Path) -> None:
    f1 = tmp_path / "a.txt"
    f2 = tmp_path / "b.txt"
    f1.write_text("a", encoding="utf-8")
    f2.write_text("b", encoding="utf-8")

    renamer = BatchRenamer()
    # Both map to same.txt -> duplicate output conflict
    preview_dup = renamer.preview([f1, f2], RenameRule(pattern="same"))
    assert len(preview_dup.conflicts) == 1

    # Invalid Windows reserved name
    preview_bad = renamer.preview([f1], RenameRule(pattern="CON"))
    assert len(preview_bad.conflicts) == 1

    db = Database(tmp_path / "conflict.db")
    try:
        hm = HistoryManager(db)
        with pytest.raises(CollisionError):
            renamer.execute(preview_dup, hm)
    finally:
        db.close()


def test_symlink_skipped_and_cancellation(tmp_path: Path) -> None:
    real = tmp_path / "real.txt"
    real.write_text("x", encoding="utf-8")
    link = tmp_path / "link.txt"
    link.symlink_to(real)

    renamer = BatchRenamer()
    preview = renamer.preview([real, link], RenameRule(prefix="new_"))
    assert len(preview.items) == 1
    assert len(preview.skipped) == 1

    db = Database(tmp_path / "cancel.db")
    try:
        hm = HistoryManager(db)
        ctx = TaskContext("t", queue.Queue())
        ctx.cancel_event.set()
        with pytest.raises(TaskCancelledError):
            renamer.execute(preview, hm, task_ctx=ctx)
        assert real.exists()
    finally:
        db.close()


@pytest.mark.gui
def test_batch_renamer_gui_view_integration(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    gui_toplevel,
) -> None:
    from automation_suite.gui.main_window import MainWindow

    monkeypatch.setenv("AUTOMATION_SUITE_DATA_DIR", str(tmp_path / "app_data"))
    f1 = tmp_path / "IMG_001.jpg"
    f1.write_bytes(b"jpg")

    app = AutomationApp()
    win = MainWindow(app, root=gui_toplevel)
    try:
        win.navigate("batch_renamer")
        view = win.batch_renamer_view
        view._selected_files = [f1]
        view.pattern_var.set("Vacation_{num}")
        view.use_num_var.set(True)
        view._preview_rename()

        assert view._current_preview is not None
        assert view._current_preview.items[0].new_name == "Vacation_001.jpg"
        assert str(view.execute_btn["state"]) == "normal"
    finally:
        win.shutdown()
