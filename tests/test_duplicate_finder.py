"""Comprehensive tests for Module 3: Duplicate File Finder (backend, safety, recovery, GUI)."""

from __future__ import annotations

import csv
import json
import queue
from pathlib import Path

import pytest

from automation_suite.app import AutomationApp
from automation_suite.automation import duplicate_finder as df_mod
from automation_suite.automation.duplicate_finder import DuplicateFinder
from automation_suite.core.exceptions import (
    PathSafetyError,
    RollbackConflictError,
    TaskCancelledError,
    ValidationError,
)
from automation_suite.core.task_manager import TaskContext
from automation_suite.storage.database import Database, ItemStatus, OperationStatus
from automation_suite.storage.history_manager import HistoryManager


def test_scan_groups_duplicates_separates_same_size_and_prefilters_unique(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = tmp_path / "scan_root"
    sub = root / "nested"
    sub.mkdir(parents=True)

    (root / "dup_a.txt").write_bytes(b"identical-data")
    (sub / "dup_b.txt").write_bytes(b"identical-data")
    (root / "same_size_1.txt").write_bytes(b"123456")
    (root / "same_size_2.txt").write_bytes(b"abcdef")
    (root / "unique.txt").write_bytes(b"unique-length-content-here")

    hashed_names: list[str] = []
    real_ident = df_mod.get_file_identity

    def spy_ident(path: Path):
        hashed_names.append(path.name)
        return real_ident(path)

    monkeypatch.setattr(df_mod, "get_file_identity", spy_ident)

    finder = DuplicateFinder()
    res = finder.scan(root, recursive=True)

    assert "unique.txt" not in hashed_names
    assert len(res.groups) == 1
    assert res.total_duplicate_files == 1
    assert res.total_wasted_bytes == len(b"identical-data")
    assert {f.path.name for f in res.groups[0].files} == {"dup_a.txt", "dup_b.txt"}


def test_empty_files_and_symlink_and_path_traversal_protection(tmp_path: Path) -> None:
    outside = tmp_path / "outside.txt"
    outside.write_bytes(b"outside")

    root = tmp_path / "safe"
    root.mkdir()
    (root / "e1.txt").write_bytes(b"")
    (root / "e2.txt").write_bytes(b"")
    (root / "link.txt").symlink_to(outside)

    finder = DuplicateFinder()
    res_no_empty = finder.scan(root, include_empty=False)
    assert len(res_no_empty.groups) == 0
    assert any("Symbolic link" in reason for _, reason in res_no_empty.skipped)

    res_with_empty = finder.scan(root, include_empty=True)
    assert len(res_with_empty.groups) == 1

    with pytest.raises(PathSafetyError):
        finder.scan(root / "link.txt")


def test_delete_selected_preserves_verified_keeper_and_blocks_all_copies(tmp_path: Path) -> None:
    root = tmp_path / "dup_del"
    root.mkdir()
    k = root / "keep.bin"
    d1 = root / "copy1.bin"
    d2 = root / "copy2.bin"
    for p in (k, d1, d2):
        p.write_bytes(b"duplicate-payload")

    db = Database(tmp_path / "dup.db")
    try:
        hm = HistoryManager(db)
        finder = DuplicateFinder()
        scan = finder.scan(root)

        # Deleting all copies must be blocked
        with pytest.raises(ValidationError):
            finder.delete_selected(scan, {k, d1, d2}, hm)
        assert k.exists() and d1.exists() and d2.exists()

        # Deleting 2 of 3 keeps keeper intact and is marked non-reversible
        res = finder.delete_selected(scan, {d1, d2}, hm)
        assert res.status == OperationStatus.COMPLETED
        assert res.deleted_count == 2
        assert res.freed_bytes == 2 * len(b"duplicate-payload")
        assert k.exists()
        assert not d1.exists() and not d2.exists()

        with pytest.raises(RollbackConflictError):
            hm.rollback_operation(res.operation_id)
    finally:
        db.close()


def test_keeper_or_target_modification_or_replacement_blocks_deletion(tmp_path: Path) -> None:
    root = tmp_path / "tamper"
    root.mkdir()
    keeper = root / "keeper.txt"
    target1 = root / "target1.txt"
    target2 = root / "target2.txt"
    for p in (keeper, target1, target2):
        p.write_text("same-text", encoding="utf-8")

    db = Database(tmp_path / "tamper.db")
    try:
        hm = HistoryManager(db)
        finder = DuplicateFinder()
        scan = finder.scan(root)

        # 1. Modify selected target1 -> target1 blocked, target2 deleted
        target1.write_text("changed!!", encoding="utf-8")
        res1 = finder.delete_selected(scan, {target1, target2}, hm)
        assert res1.blocked_count == 1
        assert res1.deleted_count == 1
        assert target1.exists()
        assert not target2.exists()

        # 2. Replace remaining target1 with symlink -> blocked
        scan2 = finder.scan(root)
        # Re-create duplicate pair
        t3 = root / "t3.txt"
        t3.write_text("same-text", encoding="utf-8")
        scan2 = finder.scan(root)
        t3.unlink()
        t3.symlink_to(keeper)
        res2 = finder.delete_selected(scan2, {t3}, hm)
        assert res2.blocked_count == 1
        assert t3.is_symlink()

        # 3. Modify keeper after scan -> whole group deletion blocked
        t4 = root / "t4.txt"
        t4.write_text("same-text", encoding="utf-8")
        scan3 = finder.scan(root)
        keeper.write_text("keeper-edited", encoding="utf-8")
        with pytest.raises(ValidationError):
            finder.delete_selected(scan3, {t4}, hm)
        assert t4.exists()
    finally:
        db.close()


def test_cancellation_during_scan_and_deletion_and_partial_os_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = tmp_path / "cancel_del"
    root.mkdir()
    a = root / "a.txt"
    b = root / "b.txt"
    c = root / "c.txt"
    for p in (a, b, c):
        p.write_text("same", encoding="utf-8")

    finder = DuplicateFinder()
    ctx_scan = TaskContext("s", queue.Queue())
    ctx_scan.cancel_event.set()
    with pytest.raises(TaskCancelledError):
        finder.scan(root, task_ctx=ctx_scan)

    scan = finder.scan(root)
    db = Database(tmp_path / "cancel_del.db")
    try:
        hm = HistoryManager(db)
        ctx_del = TaskContext("d", queue.Queue())
        ctx_del.cancel_event.set()
        with pytest.raises(TaskCancelledError):
            finder.delete_selected(scan, {b, c}, hm, task_ctx=ctx_del)
        assert b.exists() and c.exists()

        # Partial OSError during unlink
        real_unlink = Path.unlink

        def flaky_unlink(self_path: Path, missing_ok: bool = False) -> None:
            if self_path.name == "c.txt":
                raise PermissionError("Denied")
            real_unlink(self_path, missing_ok=missing_ok)

        monkeypatch.setattr(Path, "unlink", flaky_unlink)
        res = finder.delete_selected(scan, {b, c}, hm)
        assert res.status == OperationStatus.PARTIAL
        assert res.deleted_count == 1
        assert res.failed_count == 1
        assert c.exists()
    finally:
        db.close()


def test_crash_recovery_for_pending_deletion_records(tmp_path: Path) -> None:
    db = Database(tmp_path / "del_crash.db")
    try:
        hm = HistoryManager(db)
        op_id = hm.start_operation("duplicate_finder", "delete", reversible=False)

        f_intact = tmp_path / "intact.txt"
        f_intact.write_text("same", encoding="utf-8")
        hm.record_pending_item(op_id, f_intact, f_intact)

        f_absent = tmp_path / "absent.txt"
        f_absent.write_text("same", encoding="utf-8")
        hm.record_pending_item(op_id, f_absent, f_absent)
        f_absent.unlink()

        f_changed = tmp_path / "changed.txt"
        f_changed.write_text("same", encoding="utf-8")
        hm.record_pending_item(op_id, f_changed, f_changed)
        f_changed.write_text("edited-by-user", encoding="utf-8")

        reports = hm.reconcile_unfinished_operations()
        assert len(reports) == 1
        assert reports[0]["new_status"] == OperationStatus.INTERRUPTED
        assert reports[0]["intact"] == 1
        assert reports[0]["absent"] == 1
        assert reports[0]["uncertain"] == 1

        # Never auto-retry deletion
        assert f_intact.exists()
        assert f_changed.exists()
        items = db.get_operation_items(op_id)
        assert all(it["item_status"] == ItemStatus.FAILED for it in items)
    finally:
        db.close()


def test_csv_and_json_report_exports(tmp_path: Path) -> None:
    root = tmp_path / "exp"
    root.mkdir()
    (root / "1.txt").write_text("dup", encoding="utf-8")
    (root / "2.txt").write_text("dup", encoding="utf-8")

    finder = DuplicateFinder()
    scan = finder.scan(root)

    csv_path = finder.export_report(scan, tmp_path / "report.csv", fmt="csv")
    json_path = finder.export_report(scan, tmp_path / "report.json", fmt="json")

    with csv_path.open("r", encoding="utf-8") as handle:
        rows = list(csv.reader(handle))
    assert len(rows) == 3  # header + 2 files

    parsed = json.loads(json_path.read_text(encoding="utf-8"))
    assert parsed["total_duplicate_files"] == 1
    assert len(parsed["groups"]) == 1


@pytest.mark.gui
def test_duplicate_finder_gui_integration_and_confirmation(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    gui_toplevel,
) -> None:
    from automation_suite.gui.main_window import MainWindow
    from automation_suite.gui.views import duplicate_finder_view as df_view_mod

    monkeypatch.setenv("AUTOMATION_SUITE_DATA_DIR", str(tmp_path / "app_data"))
    root = tmp_path / "gui_dup"
    root.mkdir()
    f1 = root / "copy1.txt"
    f2 = root / "copy2.txt"
    f1.write_text("same-content", encoding="utf-8")
    f2.write_text("same-content", encoding="utf-8")

    app = AutomationApp()
    win = MainWindow(app, root=gui_toplevel)
    try:
        win.navigate("duplicate_finder")
        view = win.duplicate_finder_view
        view.dir_var.set(str(root))
        view._start_scan()
        for tid in app.task_manager.active_task_ids():
            app.task_manager.wait_for(tid, timeout=2.0)
        win._poll_task_events()

        assert view._scan_result is not None
        assert len(view._scan_result.groups) == 1

        # Select first row only (second stays keeper)
        first_row = view.tree.get_children()[0]
        view.tree.selection_set(first_row)
        view._toggle_highlighted_row()
        assert len(view._selected_paths) == 1

        # Cancel confirmation -> nothing deleted
        monkeypatch.setattr(df_view_mod, "ask_confirmation", lambda *a, **k: False)
        view._confirm_and_delete()
        assert f1.exists() and f2.exists()

        # Approve confirmation -> selected copy deleted, keeper remains
        monkeypatch.setattr(df_view_mod, "ask_confirmation", lambda *a, **k: True)
        monkeypatch.setattr(df_view_mod, "show_info", lambda *a, **k: None)
        view._confirm_and_delete()
        for tid in app.task_manager.active_task_ids():
            app.task_manager.wait_for(tid, timeout=2.0)
        win._poll_task_events()
        assert (f1.exists() ^ f2.exists())
    finally:
        win.shutdown()
