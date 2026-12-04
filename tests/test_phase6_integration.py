"""Phase 6 Integration Tests: cross-module workflows, Tkinter isolation, restart recovery, and GUI sync."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from automation_suite.app import AutomationApp
from automation_suite.automation.activity_history import ActivityHistoryService
from automation_suite.automation.backup_manager import BackupManager
from automation_suite.automation.bulk_extension_renamer import BulkExtensionRenamer
from automation_suite.automation.csv_text_processor import CsvTextProcessor, ProcessingOptions
from automation_suite.automation.duplicate_finder import DuplicateFinder
from automation_suite.automation.file_organizer import FileOrganizer
from automation_suite.automation.file_search import FileSearcher, SearchCriteria
from automation_suite.core.task_manager import TaskContext
from automation_suite.gui.sidebar import NAV_ITEMS
from automation_suite.storage.database import OperationStatus


def test_backends_have_zero_tkinter_imports() -> None:
    pkg_root = Path(__file__).resolve().parent.parent / "src" / "automation_suite"
    non_gui_dirs = ("automation", "core", "storage", "utils")
    violations: list[str] = []

    for sub in non_gui_dirs:
        for py_file in (pkg_root / sub).rglob("*.py"):
            tree = ast.parse(py_file.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        if alias.name == "tkinter" or alias.name.startswith("tkinter."):
                            violations.append(f"{py_file.name}: import {alias.name}")
                elif isinstance(node, ast.ImportFrom):
                    if node.module and (
                        node.module == "tkinter" or node.module.startswith("tkinter.")
                    ):
                        violations.append(f"{py_file.name}: from {node.module}")

    assert not violations, f"Tkinter imported in non-GUI modules: {violations}"


def test_end_to_end_multi_module_workflow_and_restart_recovery(tmp_path: Path) -> None:
    data_dir = tmp_path / "app_data"
    work = tmp_path / "workspace"
    work.mkdir()
    (work / "photo.jpg").write_bytes(b"img-bytes")
    (work / "notes.txt").write_text("hello notes", encoding="utf-8")
    (work / "records.csv").write_text("id,val\n1,a\n1,a\n2,b\n", encoding="utf-8")

    app = AutomationApp(data_dir=data_dir)
    try:
        # 1. File Organizer
        org = FileOrganizer()
        org_prev = org.preview(work)
        org_res = org.execute(org_prev, app.history)
        assert org_res.status == OperationStatus.COMPLETED

        # 2. Extension Renamer on organized Documents/notes.txt -> notes.md
        ext_ren = BulkExtensionRenamer()
        doc_txt = work / "Documents" / "notes.txt"
        ext_prev = ext_ren.preview([doc_txt], ".md", root_dir=work)
        ext_res = ext_ren.execute(ext_prev, app.history)
        assert ext_res.status == OperationStatus.COMPLETED
        assert (work / "Documents" / "notes.md").exists()

        # 3. CSV Processor on Spreadsheets/records.csv
        csv_proc = CsvTextProcessor()
        csv_src = work / "Spreadsheets" / "records.csv"
        csv_out = work / "Spreadsheets" / "records_clean.csv"
        csv_res = csv_proc.export_processed(
            csv_src,
            csv_out,
            ProcessingOptions(mode="csv", remove_duplicates=True),
            app.history,
        )
        assert csv_res.rows_written == 3

        # 4. Backup & Verify
        bm = BackupManager()
        backup_root = tmp_path / "backups"
        backup_root.mkdir()
        b_plan = bm.plan_backup(work, backup_root)
        b_res = bm.execute_backup(b_plan, app.history, verify_integrity=True)
        assert b_res.status == OperationStatus.COMPLETED
        assert bm.verify_backup(b_res.backup_dir, source_dir=work)["ok"] is True

        # 5. File Search inside backup
        searcher = FileSearcher()
        s_res = searcher.search(SearchCriteria(root_dir=b_res.backup_dir, extensions={".md"}))
        assert [m.name for m in s_res.matches] == ["notes.md"]

        # 6. Activity History & Dashboard stats consistency
        svc = ActivityHistoryService(app.database, app.history)
        stats = svc.get_statistics()
        assert stats.completed == 4
        assert stats.by_module["file_organizer"] == 1
        assert stats.by_module["extension_renamer"] == 1
        assert stats.by_module["csv_processor"] == 1
        assert stats.by_module["backup_restore"] == 1

        # Simulate an interrupted operation before shutdown
        crashed_op = app.history.start_operation("file_organizer", "organize", reversible=True)
        ghost_src = work / "Documents" / "notes.md"
        app.history.record_pending_item(crashed_op, ghost_src, work / "Other Files" / "notes.md")
    finally:
        app.shutdown()

    # Restart app and verify startup reconciliation
    restarted = AutomationApp(data_dir=data_dir)
    try:
        assert len(restarted.startup_reconciliation) == 1
        assert restarted.startup_reconciliation[0]["new_status"] == OperationStatus.INTERRUPTED
        svc2 = ActivityHistoryService(restarted.database, restarted.history)
        stats2 = svc2.get_statistics()
        assert stats2.interrupted == 1
        assert stats2.completed == 4
    finally:
        restarted.shutdown()


def test_concurrent_task_manager_execution_and_events(tmp_path: Path) -> None:
    dir_a = tmp_path / "dir_a"
    dir_b = tmp_path / "dir_b"
    dir_a.mkdir()
    dir_b.mkdir()
    (dir_a / "a1.txt").write_text("same", encoding="utf-8")
    (dir_a / "a2.txt").write_text("same", encoding="utf-8")
    (dir_b / "findme.py").write_text("print(1)", encoding="utf-8")

    app = AutomationApp(data_dir=tmp_path / "app_data")
    try:
        finder = DuplicateFinder()
        searcher = FileSearcher()

        tid1 = app.task_manager.submit(
            "dup_scan",
            lambda ctx: finder.scan(dir_a, task_ctx=ctx),
        )
        tid2 = app.task_manager.submit(
            "file_search",
            lambda ctx: searcher.search(SearchCriteria(root_dir=dir_b, extensions={".py"}), task_ctx=ctx),
        )

        app.task_manager.wait_for(tid1, timeout=3.0)
        app.task_manager.wait_for(tid2, timeout=3.0)
        events = app.task_manager.drain_events()
        completed = {e.task_id: e.payload["result"] for e in events if e.event_type == "completed"}

        assert tid1 in completed and len(completed[tid1].groups) == 1
        assert tid2 in completed and len(completed[tid2].matches) == 1
    finally:
        app.shutdown()


@pytest.mark.gui
def test_phase6_gui_all_views_navigation_and_sync(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    gui_toplevel,
) -> None:
    from automation_suite.gui.main_window import PLACEHOLDER_MODULES, MainWindow

    monkeypatch.setenv("AUTOMATION_SUITE_DATA_DIR", str(tmp_path / "gui_data"))
    app = AutomationApp()
    win = MainWindow(app, root=gui_toplevel)
    try:
        assert PLACEHOLDER_MODULES == {}
        for key, _label in NAV_ITEMS:
            win.navigate(key)
            assert win._current_view_key == key
            assert key in win.views

        # Record operation and confirm navigating to activity_history auto-refreshes
        op_id = app.history.start_operation("file_organizer", "organize", reversible=True)
        app.history.finish_operation(op_id, OperationStatus.COMPLETED)
        win.navigate("activity_history")
        assert len(win.activity_history_view._records) == 1
    finally:
        win.shutdown()
