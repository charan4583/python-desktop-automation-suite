"""Comprehensive tests for Module 8: Automation Task Manager & Activity History."""

from __future__ import annotations

import csv
import json
import threading
from pathlib import Path

import pytest

from automation_suite.app import AutomationApp
from automation_suite.automation.activity_history import (
    ActivityHistoryService,
    compute_duration_seconds,
)
from automation_suite.core.exceptions import CollisionError, PathSafetyError, ValidationError
from automation_suite.storage.database import Database, ItemStatus, OperationStatus
from automation_suite.storage.history_manager import HistoryManager


def test_duration_calculation_and_filtered_queries(tmp_path: Path) -> None:
    assert compute_duration_seconds(
        "2026-12-04T10:00:00+00:00", "2026-12-04T10:00:05.500000+00:00"
    ) == pytest.approx(5.5)
    assert compute_duration_seconds("2026-12-04T10:00:00+00:00", None) is None

    db = Database(tmp_path / "hist.db")
    try:
        hm = HistoryManager(db)
        svc = ActivityHistoryService(db, hm)

        op1 = hm.start_operation("file_organizer", "organize", reversible=True)
        i1 = db.add_operation_item(op1, "/a", "/b", item_status=ItemStatus.PENDING)
        db.update_item_status(i1, ItemStatus.SUCCESS)
        hm.finish_operation(op1, OperationStatus.COMPLETED, summary={"moved": 1})

        op2 = hm.start_operation("batch_renamer", "rename", reversible=True)
        i2 = db.add_operation_item(op2, "/c", "/d", item_status=ItemStatus.PENDING)
        db.update_item_status(i2, ItemStatus.FAILED, error_message="Permission denied")
        hm.finish_operation(op2, OperationStatus.FAILED)

        op3 = hm.start_operation("duplicate_finder", "delete", reversible=False)
        hm.finish_operation(op3, OperationStatus.CANCELLED)

        op4 = hm.start_operation("backup_restore", "backup", reversible=False)
        db.update_operation_status(op4, OperationStatus.INTERRUPTED, ended=True)

        op5 = hm.start_operation("csv_processor", "export", reversible=False)
        hm.finish_operation(op5, OperationStatus.PARTIAL)

        op6 = hm.start_operation("file_search", "search", reversible=False)
        db.add_operation_item(op6, "/pending_a", "/pending_b", item_status=ItemStatus.PENDING)
        op7 = db.create_operation("file_organizer", "organize", reversible=True, status="PENDING")
        db.add_operation_item(op7, "/pending_c", "/pending_d", item_status=ItemStatus.PENDING)

        # Stats: ONLY COMPLETED counts as completed; PARTIAL, FAILED, CANCELLED, INTERRUPTED, IN_PROGRESS/PENDING separate
        stats = svc.get_statistics()
        assert stats.total_all == 7
        assert stats.completed == 1
        assert stats.partial == 1
        assert stats.failed == 1
        assert stats.cancelled == 1
        assert stats.interrupted == 1
        assert stats.in_progress == 2
        assert stats.files_processed == 1
        assert stats.files_organized == 1
        assert stats.by_module["file_organizer"] == 2
        assert stats.by_module["csv_processor"] == 1
        assert op6 > 0

        # Filters
        assert len(svc.query_operations(module="batch_renamer")) == 1
        assert len(svc.query_operations(status=OperationStatus.PARTIAL)) == 1
        assert len(svc.query_operations(status=OperationStatus.CANCELLED)) == 1
        assert len(svc.query_operations(status="PENDING")) == 1
        failed_recs = svc.query_operations(status=OperationStatus.FAILED)
        assert len(failed_recs) == 1
        assert failed_recs[0].error_count == 1
        assert failed_recs[0].sample_errors == ["Permission denied"]

        today = failed_recs[0].started_at[:10]
        assert len(svc.query_operations(date_from=today, date_to=today)) == 7
        assert len(svc.query_operations(date_from="2099-01-01")) == 0

        with pytest.raises(ValidationError):
            svc.query_operations(date_from="not-a-date")

        details = svc.get_operation_details(op2)
        assert details["operation"]["id"] == op2
        assert len(details["items"]) == 1
    finally:
        db.close()


def test_history_export_collisions_and_concurrent_access(tmp_path: Path) -> None:
    db = Database(tmp_path / "conc_hist.db")
    hm = HistoryManager(db)
    svc = ActivityHistoryService(db, hm)
    errors: list[Exception] = []

    def writer(idx: int) -> None:
        try:
            op = hm.start_operation("file_search", "search", reversible=False)
            hm.finish_operation(op, OperationStatus.COMPLETED, summary={"worker": idx})
            _ = svc.query_operations()
            _ = svc.get_statistics()
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    try:
        threads = [threading.Thread(target=writer, args=(i,)) for i in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=5.0)
        assert not errors

        records = svc.query_operations()
        assert len(records) == 5

        csv_out = tmp_path / "history.csv"
        json_out = tmp_path / "history.json"
        svc.export_history(records, csv_out, fmt="csv")
        svc.export_history(records, json_out, fmt="json")

        with csv_out.open("r", encoding="utf-8") as handle:
            assert len(list(csv.reader(handle))) == 6
        parsed = json.loads(json_out.read_text(encoding="utf-8"))
        assert parsed["record_count"] == 5

        with pytest.raises(CollisionError):
            svc.export_history(records, csv_out, fmt="csv", allow_rename_on_collision=False)

        link = tmp_path / "sym.csv"
        link.symlink_to(csv_out)
        with pytest.raises(PathSafetyError):
            svc.export_history(records, link, fmt="csv")
    finally:
        db.close()


@pytest.mark.gui
def test_activity_history_and_dashboard_gui_integration(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    gui_toplevel,
) -> None:
    from automation_suite.gui.main_window import MainWindow

    monkeypatch.setenv("AUTOMATION_SUITE_DATA_DIR", str(tmp_path / "app_data"))
    app = AutomationApp()

    op_ok = app.history.start_operation("file_organizer", "organize", reversible=True)
    app.history.finish_operation(op_ok, OperationStatus.COMPLETED)
    op_partial = app.history.start_operation("batch_renamer", "rename", reversible=True)
    app.history.finish_operation(op_partial, OperationStatus.PARTIAL)

    win = MainWindow(app, root=gui_toplevel)
    try:
        win.navigate("dashboard")
        # PARTIAL must NOT be counted as completed
        assert win.dashboard_view.stat_ops._value_var.get() == "1"
        assert win.dashboard_view.stat_issues._value_var.get() == "1"
        breakdown = win.dashboard_view.module_breakdown_var.get()
        assert "File Organizer: 1" in breakdown
        assert "Batch Renamer: 1" in breakdown
        assert "File Search: 0" in breakdown

        # Add a new operation and verify dashboard updates
        op_new = app.history.start_operation("file_search", "search", reversible=False)
        app.history.finish_operation(op_new, OperationStatus.COMPLETED)
        win.dashboard_view.refresh()
        assert win.dashboard_view.stat_ops._value_var.get() == "2"
        assert "File Search: 1" in win.dashboard_view.module_breakdown_var.get()

        win.navigate("activity_history")
        view = win.activity_history_view
        view.refresh()
        assert len(view._records) == 3
        assert "Partial: 1" in view.stats_var.get()

        view.status_var.set(OperationStatus.PARTIAL)
        view.refresh()
        assert len(view._records) == 1
        assert view._records[0].module == "batch_renamer"
    finally:
        win.shutdown()
