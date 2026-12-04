"""Phase 9 comprehensive end-to-end tests for Modules 3-8 in isolated tmp_path directories."""

from __future__ import annotations

import os
import queue
import subprocess
import tkinter as tk
from pathlib import Path

import pytest

from automation_suite.app import AutomationApp
from automation_suite.automation.activity_history import ActivityHistoryService
from automation_suite.automation.backup_manager import BackupManager
from automation_suite.automation.bulk_extension_renamer import BulkExtensionRenamer
from automation_suite.automation.csv_text_processor import CsvTextProcessor, ProcessingOptions
from automation_suite.automation.duplicate_finder import DuplicateFinder
from automation_suite.automation.file_search import FileSearcher, SearchCriteria
from automation_suite.core.exceptions import (
    CollisionError,
    FilenameValidationError,
    PathSafetyError,
    TaskCancelledError,
    ValidationError,
)
from automation_suite.core.task_manager import TaskContext
from automation_suite.storage.database import Database, OperationStatus
from automation_suite.storage.history_manager import HistoryManager

PROJECT_ROOT = Path(__file__).resolve().parent.parent
FROZEN_APP_BIN = (
    PROJECT_ROOT / "dist" / "AutomationSuite.app" / "Contents" / "MacOS" / "AutomationSuite"
)


def _new_storage(tmp_path: Path, name: str = "data") -> tuple[Database, HistoryManager]:
    db_path = tmp_path / name / "history.db"
    db = Database(db_path)
    return db, HistoryManager(db)


# ---------------------------------------------------------------------------
# Module 3 — Duplicate File Finder (E2E)
# ---------------------------------------------------------------------------
def test_e2e_module3_duplicate_finder_lifecycle(tmp_path: Path) -> None:
    db, history = _new_storage(tmp_path, "m3")
    finder = DuplicateFinder()
    try:
        # Input validation
        with pytest.raises(PathSafetyError):
            finder.scan(tmp_path / "missing_dir")

        scan_dir = tmp_path / "dup_scan"
        scan_dir.mkdir()
        (scan_dir / "keep.txt").write_text("identical-payload-123", encoding="utf-8")
        (scan_dir / "copy1.txt").write_text("identical-payload-123", encoding="utf-8")
        (scan_dir / "same_size_diff.txt").write_text("different-payload-999", encoding="utf-8")
        (scan_dir / "unique.txt").write_text("unique", encoding="utf-8")
        (scan_dir / "link_copy.txt").symlink_to(scan_dir / "keep.txt")

        scan_res = finder.scan(scan_dir, recursive=True)
        assert any("Symbolic link" in reason for _, reason in scan_res.skipped)
        assert len(scan_res.groups) == 1
        group = scan_res.groups[0]
        assert len(group.files) == 2

        # Export report
        report_csv = tmp_path / "dup_report.csv"
        finder.export_report(scan_res, report_csv, fmt="csv")
        assert report_csv.exists()
        assert "keep.txt" in report_csv.read_text(encoding="utf-8")

        # Keeper preservation: selecting all copies is blocked
        with pytest.raises(ValidationError):
            finder.delete_selected(scan_res, {f.path for f in group.files}, history)

        # Safe deletion of non-keeper duplicate only
        victim = group.files[1].path
        keeper = group.files[0].path
        del_res = finder.delete_selected(scan_res, {victim}, history)
        assert del_res.status == OperationStatus.COMPLETED
        assert del_res.deleted_count == 1
        assert keeper.exists()
        assert not victim.exists()

        # Cancellation during scan
        ctx = TaskContext("m3-cancel", queue.Queue())
        ctx.cancel_event.set()
        with pytest.raises(TaskCancelledError):
            finder.scan(scan_dir, task_ctx=ctx)

        # SQLite persistence & crash recovery of pending deletion item
        op_id = history.start_operation("duplicate_finder", "delete", reversible=False)
        pending_file = scan_dir / "still_here.txt"
        pending_file.write_text("temp", encoding="utf-8")
        history.record_pending_item(op_id, pending_file, pending_file)
        reconciled = history.reconcile_unfinished_operations()
        assert any(r["operation_id"] == op_id for r in reconciled)
        assert db.get_operation(op_id)["status"] == OperationStatus.INTERRUPTED
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Module 4 — Backup & Restore (E2E)
# ---------------------------------------------------------------------------
def test_e2e_module4_backup_and_restore_lifecycle(tmp_path: Path) -> None:
    db, history = _new_storage(tmp_path, "m4")
    mgr = BackupManager()
    try:
        src = tmp_path / "src_project"
        src.mkdir()
        (src / "notes.txt").write_text("original notes", encoding="utf-8")
        sub = src / "sub"
        sub.mkdir()
        (sub / "config.json").write_text('{"env": "test"}', encoding="utf-8")

        # Input validation: self-nesting and missing source blocked
        with pytest.raises(PathSafetyError):
            mgr.plan_backup(src, src / "nested_backup")
        with pytest.raises(PathSafetyError):
            mgr.plan_backup(tmp_path / "nonexistent", tmp_path / "backups")

        backups_root = tmp_path / "backups"
        plan = mgr.plan_backup(src, backups_root)
        b_res = mgr.execute_backup(plan, history)
        assert b_res.status == OperationStatus.COMPLETED
        assert b_res.copied_count == 2
        assert mgr.verify_backup(b_res.backup_dir, source_dir=src)["ok"]

        # Tamper detection against source parity
        tamper_target = b_res.backup_dir / "notes.txt"
        tamper_target.write_text("tampered!", encoding="utf-8")
        assert not mgr.verify_backup(b_res.backup_dir, source_dir=src)["ok"]

        # Fresh backup for restore tests (distinct parent avoids same-second collision)
        backups_root_2 = tmp_path / "backups_2"
        plan2 = mgr.plan_backup(src, backups_root_2)
        b_res2 = mgr.execute_backup(plan2, history)
        assert mgr.verify_backup(b_res2.backup_dir, source_dir=src)["ok"]

        # Restore preview & collision policies (skip vs rename)
        restore_target = tmp_path / "restore_target"
        restore_target.mkdir()
        (restore_target / "notes.txt").write_text("existing do not overwrite", encoding="utf-8")

        preview_skip = mgr.preview_restore(b_res2.backup_dir, restore_target, conflict_policy="skip")
        assert len(preview_skip.conflicts) == 1
        r_skip = mgr.execute_restore(preview_skip, history)
        assert r_skip.status == OperationStatus.COMPLETED
        assert (restore_target / "notes.txt").read_text(encoding="utf-8") == "existing do not overwrite"
        assert (restore_target / "sub" / "config.json").exists()

        preview_rename = mgr.preview_restore(b_res2.backup_dir, restore_target, conflict_policy="rename")
        r_rename = mgr.execute_restore(preview_rename, history)
        assert r_rename.status == OperationStatus.COMPLETED
        assert (restore_target / "notes (1).txt").exists()

        # Cancellation
        ctx = TaskContext("m4-cancel", queue.Queue())
        ctx.cancel_event.set()
        with pytest.raises(TaskCancelledError):
            mgr.plan_backup(src, tmp_path / "backups_3", task_ctx=ctx)

        # Crash recovery
        op_id = history.start_operation("backup_restore", "backup", reversible=False)
        reconciled = history.reconcile_unfinished_operations()
        assert any(r["operation_id"] == op_id for r in reconciled)
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Module 5 — Bulk File Extension Renamer (E2E)
# ---------------------------------------------------------------------------
def test_e2e_module5_bulk_extension_renamer_lifecycle(tmp_path: Path) -> None:
    db, history = _new_storage(tmp_path, "m5")
    renamer = BulkExtensionRenamer()
    try:
        work = tmp_path / "ext_work"
        work.mkdir()
        f1 = work / "alpha.txt"
        f2 = work / "beta.txt"
        existing = work / "beta.log"
        f1.write_text("a", encoding="utf-8")
        f2.write_text("b", encoding="utf-8")
        existing.write_text("keep-existing", encoding="utf-8")
        (work / "sym.txt").symlink_to(f1)

        # Validation: invalid extension
        with pytest.raises(FilenameValidationError):
            renamer.preview([f1], "", root_dir=work)
        with pytest.raises(FilenameValidationError):
            renamer.preview([f1], "bad/ext", root_dir=work)

        # Collision detection on beta.txt -> beta.log
        preview_conflict = renamer.preview([f1, f2], "log", root_dir=work)
        assert preview_conflict.conflicts
        with pytest.raises(CollisionError):
            renamer.execute(preview_conflict, history)

        # Remove collision file and execute clean rename + undo
        existing.unlink()
        preview_ok = renamer.preview([f1, f2], ".log", root_dir=work)
        assert not preview_ok.conflicts
        res = renamer.execute(preview_ok, history)
        assert res.status == OperationStatus.COMPLETED
        assert res.renamed_count == 2
        assert (work / "alpha.log").exists() and (work / "beta.log").exists()

        # Undo restores .txt
        rb = history.rollback_operation(res.operation_id)
        assert rb["reverted"] == 2
        assert f1.exists() and f2.exists()

        # Partial failure when one file disappears before execute
        preview_partial = renamer.preview([f1, f2], "md", root_dir=work)
        f2.unlink()
        res_partial = renamer.execute(preview_partial, history)
        assert res_partial.status == OperationStatus.PARTIAL
        assert res_partial.renamed_count == 1
        assert res_partial.failed_count == 1

        # Cancellation during execute
        preview_cancel = renamer.preview([work / "alpha.md"], "txt", root_dir=work)
        ctx = TaskContext("m5-cancel", queue.Queue())
        ctx.cancel_event.set()
        with pytest.raises(TaskCancelledError):
            renamer.execute(preview_cancel, history, task_ctx=ctx)
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Module 6 — CSV & Text Processor (E2E)
# ---------------------------------------------------------------------------
def test_e2e_module6_csv_text_processor_lifecycle(tmp_path: Path) -> None:
    db, history = _new_storage(tmp_path, "m6")
    proc = CsvTextProcessor()
    try:
        csv_file = tmp_path / "data.csv"
        csv_file.write_text(
            "name,role,city\nAlice,Engineer,Hyd\nAlice,Engineer,Hyd\n,\nBob,Designer,Blr\n",
            encoding="utf-8-sig",
        )
        sym = tmp_path / "sym.csv"
        sym.symlink_to(csv_file)

        # Validation
        with pytest.raises(ValidationError):
            proc.inspect_file(tmp_path / "missing.csv")
        with pytest.raises(PathSafetyError):
            proc.inspect_file(sym)

        inspection = proc.inspect_file(csv_file)
        assert inspection.encoding_used == "utf-8-sig"
        assert inspection.total_rows == 5  # header + 4 rows

        opts = ProcessingOptions(
            remove_empty_rows=True,
            remove_duplicates=True,
            selected_columns=["name", "city"],
            search_query="Hyd",
            replace_text="Hyderabad",
        )
        preview = proc.preview_processing(csv_file, opts)
        assert preview.output_row_count == 3  # header + Alice + Bob
        assert preview.duplicate_rows_removed == 1

        # Atomic export + collision guard
        out_csv = tmp_path / "cleaned.csv"
        exp_res = proc.export_processed(csv_file, out_csv, opts, history)
        assert exp_res.status == OperationStatus.COMPLETED
        assert "Hyderabad" in out_csv.read_text(encoding="utf-8")
        assert "Alice,Engineer,Hyd" in csv_file.read_text(encoding="utf-8-sig")

        with pytest.raises(CollisionError):
            proc.export_processed(csv_file, out_csv, opts, history, allow_rename_on_collision=False)

        # Cancellation
        ctx = TaskContext("m6-cancel", queue.Queue())
        ctx.cancel_event.set()
        with pytest.raises(TaskCancelledError):
            proc.preview_processing(csv_file, opts, task_ctx=ctx)
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Module 7 — Folder & File Search (E2E)
# ---------------------------------------------------------------------------
def test_e2e_module7_file_search_lifecycle(tmp_path: Path) -> None:
    db, _history = _new_storage(tmp_path, "m7")
    svc = FileSearcher()
    try:
        root = tmp_path / "search_root"
        root.mkdir()
        (root / "Report_2026.txt").write_text("Quarterly automation summary", encoding="utf-8")
        (root / "notes.md").write_text("Other notes", encoding="utf-8")
        (root / "sym_link.txt").symlink_to(root / "Report_2026.txt")

        # Validation
        with pytest.raises(PathSafetyError):
            svc.search(SearchCriteria(root_dir=tmp_path / "missing"))
        with pytest.raises(ValidationError):
            svc.search(SearchCriteria(root_dir=root, min_size=500, max_size=10))

        # Search by name + content + extension
        res = svc.search(
            SearchCriteria(
                root_dir=root,
                filename_query="report",
                extensions=[".txt"],
                content_keyword="automation",
            ),
        )
        assert len(res.matches) == 1
        assert len(res.skipped) == 1
        assert res.matches[0].name == "Report_2026.txt"

        # Export & collision check
        out_json = tmp_path / "search_results.json"
        svc.export_results(res, out_json, fmt="json")
        assert out_json.exists()
        with pytest.raises(CollisionError):
            svc.export_results(res, out_json, fmt="json")

        # Cancellation
        ctx = TaskContext("m7-cancel", queue.Queue())
        ctx.cancel_event.set()
        with pytest.raises(TaskCancelledError):
            svc.search(SearchCriteria(root_dir=root), task_ctx=ctx)
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Module 8 — Activity History, TaskManager & Frozen .app Restart Persistence
# ---------------------------------------------------------------------------
def test_e2e_module8_activity_history_and_frozen_app_restart_recovery(tmp_path: Path) -> None:
    data_dir = tmp_path / "frozen_restart_data"
    data_dir.mkdir()
    db_path = data_dir / "history.db"

    db = Database(db_path)
    history = HistoryManager(db)
    svc = ActivityHistoryService(db, history)
    try:
        op_ok = history.start_operation("file_search", "search", reversible=False)
        history.finish_operation(op_ok, OperationStatus.COMPLETED, summary={"matches": 3})

        op_part = history.start_operation("bulk_extension_renamer", "rename_extensions", reversible=True)
        item_fail = history.record_pending_item(op_part, tmp_path / "a.txt", tmp_path / "a.md")
        history.mark_item_failed(item_fail, "Permission denied")
        history.finish_operation(op_part, OperationStatus.PARTIAL)

        # Leave one operation IN_PROGRESS to simulate a crash before restart
        op_crash = history.start_operation("backup_restore", "backup", reversible=False)

        all_ops = svc.query_operations()
        assert len(all_ops) == 3
        partial_ops = svc.query_operations(status=OperationStatus.PARTIAL)
        assert len(partial_ops) == 1 and partial_ops[0].error_count == 1

        stats = svc.get_statistics()
        assert stats.completed == 1
        assert stats.partial == 1
        assert stats.in_progress == 1

        export_csv = tmp_path / "history_export.csv"
        svc.export_history(all_ops, export_csv, fmt="csv")
        assert export_csv.exists()
    finally:
        db.close()

    if not FROZEN_APP_BIN.exists():
        pytest.skip("PyInstaller .app bundle not built in dist/")

    env = os.environ.copy()
    env["AUTOMATION_SUITE_DATA_DIR"] = str(data_dir)

    # Boot 1 of frozen .app reconciles the IN_PROGRESS operation -> INTERRUPTED
    proc1 = subprocess.run(
        [str(FROZEN_APP_BIN), "--check-core"],
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc1.returncode == 0, proc1.stderr
    assert "reconciled=1" in proc1.stdout

    # Boot 2 confirms persistence and clean state (reconciled=0)
    proc2 = subprocess.run(
        [str(FROZEN_APP_BIN), "--check-core"],
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc2.returncode == 0, proc2.stderr
    assert "reconciled=0" in proc2.stdout

    db_check = Database(db_path)
    try:
        reconciled_op = db_check.get_operation(op_crash)
        assert reconciled_op is not None
        assert reconciled_op["status"] == OperationStatus.INTERRUPTED
    finally:
        db_check.close()


# ---------------------------------------------------------------------------
# Live GUI Integration across Modules 3-8 (@pytest.mark.gui)
# ---------------------------------------------------------------------------
@pytest.mark.gui
def test_gui_modules_3_to_8_end_to_end(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    gui_toplevel: tk.Toplevel,
) -> None:
    from automation_suite.gui.main_window import MainWindow

    monkeypatch.setenv("AUTOMATION_SUITE_DATA_DIR", str(tmp_path / "gui_e2e_data"))
    app = AutomationApp()
    win = MainWindow(app, root=gui_toplevel)
    try:
        work = tmp_path / "gui_work"
        work.mkdir()
        (work / "dup_a.txt").write_text("same-data", encoding="utf-8")
        (work / "dup_b.txt").write_text("same-data", encoding="utf-8")
        (work / "notes.txt").write_text("hello automation", encoding="utf-8")
        csv_path = work / "sample.csv"
        csv_path.write_text("col1,col2\n1,alpha\n2,beta\n", encoding="utf-8")
        backup_root = tmp_path / "gui_backups"

        # Module 3: Duplicate Finder scan via GUI
        win.navigate("duplicate_finder")
        win.duplicate_finder_view.dir_var.set(str(work))
        win.duplicate_finder_view._start_scan()
        for tid in list(app.task_manager.active_task_ids()):
            app.task_manager.wait_for(tid, timeout=5.0)
        win._poll_task_events()
        assert win.duplicate_finder_view._scan_result is not None
        assert len(win.duplicate_finder_view._scan_result.groups) == 1

        # Module 4: Backup & Restore view mount + backup detection
        win.navigate("backup_restore")
        win.backup_restore_view.src_dir_var.set(str(work))
        win.backup_restore_view.dest_dir_var.set(str(backup_root))
        win.backup_restore_view._detect_backups()

        # Module 5: Bulk Extension Renamer preview via GUI
        win.navigate("extension_renamer")
        win.extension_renamer_view.dir_var.set(str(work))
        win.extension_renamer_view.src_ext_var.set("txt")
        win.extension_renamer_view.new_ext_var.set("log")
        win.extension_renamer_view._preview_changes()
        assert win.extension_renamer_view._current_preview is not None
        assert len(win.extension_renamer_view._current_preview.items) == 3

        # Module 6: CSV & Text Processor preview via GUI
        win.navigate("csv_processor")
        win.csv_processor_view.file_var.set(str(csv_path))
        win.csv_processor_view._start_preview()
        for tid in list(app.task_manager.active_task_ids()):
            app.task_manager.wait_for(tid, timeout=5.0)
        win._poll_task_events()
        assert win.csv_processor_view._last_preview is not None
        assert win.csv_processor_view._last_preview.output_row_count == 3

        # Module 7: File Search via GUI
        win.navigate("file_search")
        win.file_search_view.dir_var.set(str(work))
        win.file_search_view.name_var.set("notes")
        win.file_search_view._start_search()
        for tid in list(app.task_manager.active_task_ids()):
            app.task_manager.wait_for(tid, timeout=5.0)
        win._poll_task_events()
        assert win.file_search_view._last_result is not None
        assert len(win.file_search_view._last_result.matches) == 1

        # Module 8: Record & verify Activity History + Dashboard refresh
        op_id = app.history.start_operation("file_search", "search", reversible=False)
        app.history.finish_operation(op_id, OperationStatus.COMPLETED)
        win.navigate("activity_history")
        assert len(win.activity_history_view.tree.get_children()) >= 1
        win.navigate("dashboard")
        assert int(win.dashboard_view.stat_ops._value_var.get()) >= 1
    finally:
        win.shutdown()
