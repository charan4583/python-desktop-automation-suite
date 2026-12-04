"""Comprehensive tests for Module 7: Folder and File Search Utility."""

from __future__ import annotations

import csv
import json
import os
import queue
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from automation_suite.app import AutomationApp
from automation_suite.automation import file_search as fs_mod
from automation_suite.automation.file_search import (
    FileSearcher,
    SearchCriteria,
    reveal_in_file_manager,
)
from automation_suite.core.exceptions import (
    CollisionError,
    PathSafetyError,
    TaskCancelledError,
)
from automation_suite.core.task_manager import TaskContext


def test_filename_case_extension_and_recursive_filters(tmp_path: Path) -> None:
    root = tmp_path / "search_root"
    sub = root / "nested"
    sub.mkdir(parents=True)

    (root / "Report_2026.txt").write_text("top", encoding="utf-8")
    (root / "report_old.md").write_text("md", encoding="utf-8")
    (sub / "Report_nested.txt").write_text("nested", encoding="utf-8")
    (sub / "image.png").write_bytes(b"png")

    searcher = FileSearcher()

    # Non-recursive case-insensitive
    res_flat = searcher.search(
        SearchCriteria(root_dir=root, filename_query="report", recursive=False)
    )
    assert {m.name for m in res_flat.matches} == {"Report_2026.txt", "report_old.md"}

    # Recursive case-sensitive + extension filter
    res_rec = searcher.search(
        SearchCriteria(
            root_dir=root,
            filename_query="Report",
            case_sensitive=True,
            extensions={".txt"},
            recursive=True,
        )
    )
    assert {m.name for m in res_rec.matches} == {"Report_2026.txt", "Report_nested.txt"}


def test_size_date_and_streaming_content_filters(tmp_path: Path) -> None:
    root = tmp_path / "filters"
    root.mkdir()

    small = root / "small.txt"
    small.write_text("hello world", encoding="utf-8")

    big = root / "big.py"
    big.write_text("x = 1\n# needle keyword here\n" + ("y = 2\n" * 50), encoding="utf-8")

    bin_file = root / "blob.bin"
    bin_file.write_bytes(b"needle inside binary")

    old_file = root / "old.txt"
    old_file.write_text("needle old", encoding="utf-8")
    old_ts = (datetime.now(timezone.utc) - timedelta(days=30)).timestamp()
    os.utime(old_file, (old_ts, old_ts))

    searcher = FileSearcher()

    # Size filter
    res_size = searcher.search(SearchCriteria(root_dir=root, min_size=100, max_size=2000))
    assert [m.name for m in res_size.matches] == ["big.py"]

    # Date + content keyword filter (must find big.py, skip old.txt by date and blob.bin by type)
    recent_cutoff = datetime.now(timezone.utc) - timedelta(days=5)
    res_kw = searcher.search(
        SearchCriteria(
            root_dir=root,
            modified_after=recent_cutoff,
            content_keyword="NEEDLE",
            case_sensitive=False,
        )
    )
    assert [m.name for m in res_kw.matches] == ["big.py"]


def test_symlinks_permission_errors_disappearing_files_and_cancellation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    outside = tmp_path / "outside.txt"
    outside.write_text("secret", encoding="utf-8")

    root = tmp_path / "safe"
    root.mkdir()
    locked_dir = root / "locked"
    locked_dir.mkdir()
    (locked_dir / "hidden.txt").write_text("x", encoding="utf-8")
    (root / "ok.txt").write_text("ok", encoding="utf-8")
    (root / "link.txt").symlink_to(outside)

    searcher = FileSearcher()

    with pytest.raises(PathSafetyError):
        searcher.search(SearchCriteria(root_dir=root / "link.txt"))

    real_scandir = os.scandir

    def flaky_scandir(path):
        if Path(path) == locked_dir:
            raise PermissionError("Simulated permission error")
        return real_scandir(path)

    monkeypatch.setattr(os, "scandir", flaky_scandir)
    res = searcher.search(SearchCriteria(root_dir=root))
    assert [m.name for m in res.matches] == ["ok.txt"]
    assert any("Symbolic link" in r for _, r in res.skipped)
    assert any("inaccessible" in r for _, r in res.skipped)

    # Cancellation
    ctx = TaskContext("s", queue.Queue())
    ctx.cancel_event.set()
    with pytest.raises(TaskCancelledError):
        searcher.search(SearchCriteria(root_dir=root), task_ctx=ctx)


def test_large_directory_export_collisions_and_reveal(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = tmp_path / "many"
    for d in range(5):
        sub = root / f"dir_{d}"
        sub.mkdir(parents=True)
        for f in range(50):
            (sub / f"item_{d}_{f}.txt").write_text("data", encoding="utf-8")

    searcher = FileSearcher()
    res = searcher.search(SearchCriteria(root_dir=root, extensions={".txt"}))
    assert len(res.matches) == 250
    assert res.total_size_bytes == 250 * 4

    csv_out = tmp_path / "results.csv"
    json_out = tmp_path / "results.json"
    searcher.export_results(res, csv_out, fmt="csv")
    searcher.export_results(res, json_out, fmt="json")

    with csv_out.open("r", encoding="utf-8") as handle:
        assert len(list(csv.reader(handle))) == 251

    parsed = json.loads(json_out.read_text(encoding="utf-8"))
    assert parsed["match_count"] == 250

    with pytest.raises(CollisionError):
        searcher.export_results(res, csv_out, fmt="csv", allow_rename_on_collision=False)

    alt = searcher.export_results(res, csv_out, fmt="csv", allow_rename_on_collision=True)
    assert alt.name == "results (1).csv"

    # Reveal in file manager safety
    called_cmds: list[list[str]] = []
    monkeypatch.setattr(
        fs_mod.subprocess,
        "run",
        lambda args, **kw: called_cmds.append(list(args)),
    )
    sample = root / "dir_0" / "item_0_0.txt"
    reveal_in_file_manager(sample)
    assert len(called_cmds) == 1

    link = tmp_path / "sym.txt"
    link.symlink_to(sample)
    with pytest.raises(PathSafetyError):
        reveal_in_file_manager(link)


@pytest.mark.gui
def test_file_search_gui_view_integration(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    gui_toplevel,
) -> None:
    from automation_suite.gui.main_window import MainWindow

    monkeypatch.setenv("AUTOMATION_SUITE_DATA_DIR", str(tmp_path / "app_data"))
    root = tmp_path / "gui_search"
    root.mkdir()
    (root / "alpha.py").write_text("print('hello')", encoding="utf-8")
    (root / "beta.txt").write_text("notes", encoding="utf-8")

    app = AutomationApp()
    win = MainWindow(app, root=gui_toplevel)
    try:
        win.navigate("file_search")
        view = win.file_search_view
        view.dir_var.set(str(root))
        view.ext_var.set(".py")
        view._start_search()
        for tid in app.task_manager.active_task_ids():
            app.task_manager.wait_for(tid, timeout=2.0)
        win._poll_task_events()

        assert view._last_result is not None
        assert [m.name for m in view._last_result.matches] == ["alpha.py"]
        assert str(view.export_csv_btn["state"]) == "normal"
    finally:
        win.shutdown()
