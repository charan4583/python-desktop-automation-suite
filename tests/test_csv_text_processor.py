"""Comprehensive tests for Module 6: CSV and Text File Processor."""

from __future__ import annotations

import csv
import queue
from pathlib import Path

import pytest

from automation_suite.app import AutomationApp
from automation_suite.automation.csv_text_processor import (
    CsvTextProcessor,
    ProcessingOptions,
)
from automation_suite.core.exceptions import (
    CollisionError,
    PathSafetyError,
    TaskCancelledError,
    ValidationError,
)
from automation_suite.core.task_manager import TaskContext
from automation_suite.storage.database import Database, OperationStatus
from automation_suite.storage.history_manager import HistoryManager


def test_csv_inspect_preview_deduplicate_columns_and_export(tmp_path: Path) -> None:
    src = tmp_path / "people.csv"
    src.write_text(
        "name, role , city\n"
        "Alice, dev, Hyderabad\n"
        " , , \n"
        "Alice, dev, Hyderabad\n"
        "Bob, qa, Pune\n",
        encoding="utf-8",
    )

    proc = CsvTextProcessor()
    info = proc.inspect_file(src)
    assert info.total_rows == 5
    assert info.column_count == 3
    assert info.empty_row_count == 1
    assert info.duplicate_row_count == 1

    opts = ProcessingOptions(
        mode="csv",
        remove_empty_rows=True,
        remove_duplicates=True,
        strip_whitespace=True,
        selected_columns=["name", " role "],
    )
    prev = proc.preview_processing(src, opts)
    assert prev.headers == ["name", "role"]
    assert prev.empty_rows_removed == 1
    assert prev.duplicate_rows_removed == 1
    assert prev.preview_rows == [["Alice", "dev"], ["Bob", "qa"]]

    db = Database(tmp_path / "csv.db")
    try:
        hm = HistoryManager(db)
        out = tmp_path / "people_clean.csv"
        res = proc.export_processed(src, out, opts, hm)
        assert res.status == OperationStatus.COMPLETED
        assert res.rows_written == 3  # header + 2 data rows
        with out.open("r", encoding="utf-8") as handle:
            rows = list(csv.reader(handle))
        assert rows == [["name", "role"], ["Alice", "dev"], ["Bob", "qa"]]
        # Original file preserved untouched
        assert " , , " in src.read_text(encoding="utf-8")
    finally:
        db.close()


def test_text_processing_search_filter_and_replace(tmp_path: Path) -> None:
    src = tmp_path / "notes.txt"
    src.write_text("alpha one\n\nbeta two\nalpha one\n", encoding="utf-8")

    proc = CsvTextProcessor()
    opts_filter = ProcessingOptions(
        mode="text",
        remove_empty_rows=True,
        remove_duplicates=True,
        search_query="alpha",
    )
    prev = proc.preview_processing(src, opts_filter)
    assert prev.preview_rows == [["alpha one"]]

    opts_replace = ProcessingOptions(
        mode="text",
        remove_empty_rows=True,
        remove_duplicates=False,
        search_query="alpha",
        replace_text="gamma",
    )
    db = Database(tmp_path / "txt.db")
    try:
        hm = HistoryManager(db)
        out = tmp_path / "notes_out.txt"
        proc.export_processed(src, out, opts_replace, hm)
        assert out.read_text(encoding="utf-8") == "gamma one\nbeta two\ngamma one\n"
    finally:
        db.close()


def test_encoding_malformed_csv_and_symlink_and_conflict_guards(tmp_path: Path) -> None:
    # cp1252 fallback
    cp = tmp_path / "win1252.txt"
    cp.write_bytes(b"caf\xe9\n")
    proc = CsvTextProcessor()
    info = proc.inspect_file(cp, mode="text")
    assert info.encoding_used == "cp1252"

    # Binary NUL bytes rejected
    binary = tmp_path / "bin.csv"
    binary.write_bytes(b"a,b\n\x00\x01\n")
    with pytest.raises(ValidationError):
        proc.inspect_file(binary)

    # Invalid delimiter rejected
    good = tmp_path / "good.csv"
    good.write_text("a,b\n1,2\n", encoding="utf-8")
    with pytest.raises(ValidationError):
        proc.inspect_file(good, delimiter="::")

    # Symlink rejected
    link = tmp_path / "link.csv"
    link.symlink_to(good)
    with pytest.raises(PathSafetyError):
        proc.inspect_file(link)

    # Overwriting source or existing destination blocked
    db = Database(tmp_path / "guard.db")
    try:
        hm = HistoryManager(db)
        opts = ProcessingOptions(mode="csv")
        with pytest.raises(ValidationError):
            proc.export_processed(good, good, opts, hm)

        existing = tmp_path / "exists.csv"
        existing.write_text("keep", encoding="utf-8")
        with pytest.raises(CollisionError):
            proc.export_processed(good, existing, opts, hm, allow_rename_on_collision=False)

        res = proc.export_processed(good, existing, opts, hm, allow_rename_on_collision=True)
        assert res.output_path.name == "exists (1).csv"
        assert existing.read_text(encoding="utf-8") == "keep"
    finally:
        db.close()


def test_cancellation_and_os_error_cleanup(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    src = tmp_path / "big.txt"
    src.write_text("line1\nline2\n", encoding="utf-8")

    proc = CsvTextProcessor()
    opts = ProcessingOptions(mode="text")
    db = Database(tmp_path / "err.db")
    try:
        hm = HistoryManager(db)
        out = tmp_path / "out.txt"

        ctx = TaskContext("c", queue.Queue())
        ctx.cancel_event.set()
        with pytest.raises(TaskCancelledError):
            proc.export_processed(src, out, opts, hm, task_ctx=ctx)
        assert not out.exists()
        assert not list(tmp_path.glob(".export_*.tmp"))

        def fail_replace(s: Path, d: Path) -> None:
            raise PermissionError("Simulated permission denied")

        monkeypatch.setattr("os.replace", fail_replace)
        with pytest.raises(PermissionError):
            proc.export_processed(src, out, opts, hm)
        assert not out.exists()
        assert not list(tmp_path.glob(".export_*.tmp"))
    finally:
        db.close()


@pytest.mark.gui
def test_csv_text_processor_gui_view_integration(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    gui_toplevel,
) -> None:
    from automation_suite.gui.main_window import MainWindow

    monkeypatch.setenv("AUTOMATION_SUITE_DATA_DIR", str(tmp_path / "app_data"))
    src = tmp_path / "sample.csv"
    src.write_text("id,name\n1,Alice\n,\n1,Alice\n", encoding="utf-8")

    app = AutomationApp()
    win = MainWindow(app, root=gui_toplevel)
    try:
        win.navigate("csv_processor")
        view = win.csv_processor_view
        view.file_var.set(str(src))
        view.mode_var.set("csv")
        view.remove_dup_var.set(True)
        view._start_preview()
        for tid in app.task_manager.active_task_ids():
            app.task_manager.wait_for(tid, timeout=2.0)
        win._poll_task_events()

        assert view._last_preview is not None
        assert view._last_preview.preview_rows == [["1", "Alice"]]
        assert str(view.export_btn["state"]) == "normal"
    finally:
        win.shutdown()
