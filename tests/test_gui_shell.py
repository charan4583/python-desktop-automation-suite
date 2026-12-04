"""Tests for Phase 4 GUI shell and macOS Tk 9.0 crash-regression guards."""

from __future__ import annotations

import time
import tkinter as tk
from pathlib import Path

import pytest

from automation_suite.app import AutomationApp
from automation_suite.core.task_manager import TaskContext, TaskEvent
from automation_suite.gui.components.widgets import Tooltip
from automation_suite.gui.sidebar import NAV_ITEMS
from automation_suite.gui.theme import DARK_THEME, LIGHT_THEME, ThemeManager
from automation_suite.storage.database import ItemStatus, OperationStatus


def test_theme_manager_switching_and_fallback() -> None:
    tm = ThemeManager("light")
    assert tm.palette == LIGHT_THEME

    tm.toggle()
    assert tm.current_name == "dark"
    assert tm.palette == DARK_THEME

    tm.set_theme("unknown_theme")
    assert tm.current_name == "light"
    assert tm.palette == LIGHT_THEME


def test_sidebar_nav_items_cover_all_views() -> None:
    keys = [key for key, _ in NAV_ITEMS]
    expected = {
        "dashboard",
        "file_organizer",
        "batch_renamer",
        "duplicate_finder",
        "backup_restore",
        "extension_renamer",
        "csv_processor",
        "file_search",
        "activity_history",
        "settings",
        "about",
    }
    assert set(keys) == expected


@pytest.mark.gui
def test_gui_main_window_navigation_theme_polling_and_shutdown(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    gui_toplevel: tk.Toplevel,
) -> None:
    from automation_suite.gui.main_window import MainWindow

    monkeypatch.setenv("AUTOMATION_SUITE_DATA_DIR", str(tmp_path / "gui_data"))
    app = AutomationApp()

    op_id = app.database.create_operation("file_organizer", "organize", reversible=True)
    item_id = app.database.add_operation_item(
        op_id,
        "/tmp/a.jpg",
        "/tmp/Images/a.jpg",
        item_status=ItemStatus.PENDING,
    )
    app.database.update_item_status(item_id, ItemStatus.SUCCESS)
    app.database.update_operation_status(op_id, OperationStatus.COMPLETED)

    win = MainWindow(app, root=gui_toplevel)
    try:
        win.root.update_idletasks()
        assert win.dashboard_view.stat_ops._value_var.get() == "1"
        assert win.dashboard_view.stat_files._value_var.get() == "1"
        assert win.dashboard_view.stat_organized._value_var.get() == "1"

        win.navigate("file_organizer")
        assert win._current_view_key == "file_organizer"
        win.navigate("settings")
        assert win._current_view_key == "settings"
        win.navigate("about")
        assert win._current_view_key == "about"
        win.navigate("dashboard")
        assert win._current_view_key == "dashboard"

        win.toggle_theme()
        assert win.theme_manager.current_name == "dark"
        assert app.settings.get("theme") == "dark"

        def sample_task(ctx: TaskContext) -> str:
            ctx.report_progress(1, 2, "Working...")
            time.sleep(0.02)
            ctx.report_progress(2, 2, "Done")
            return "finished"

        tid = app.task_manager.submit("demo", sample_task)
        app.task_manager.wait_for(tid, timeout=2.0)
        win._poll_task_events()
        assert win.progress_var.get() == 100.0
        assert win.status_var.get() == "Ready"
    finally:
        win.shutdown()

    # Regression check: late events after shutdown must be safely ignored
    win.handle_task_event(TaskEvent("late-1", "completed", {"result": None}))
    win._poll_task_events()


@pytest.mark.gui
def test_tooltip_cleanup_on_widget_destroy(gui_toplevel: tk.Toplevel) -> None:
    btn = tk.Button(gui_toplevel, text="Hover")
    btn.pack()
    tip = Tooltip(btn, "Helpful tip")
    gui_toplevel.update_idletasks()
    btn.destroy()
    tip._hide()
    assert tip._tip_window is None


@pytest.mark.gui
def test_dashboard_responsive_wrapping_and_sidebar_contrast(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    gui_toplevel: tk.Toplevel,
) -> None:
    from automation_suite.gui.main_window import MainWindow

    monkeypatch.setenv("AUTOMATION_SUITE_DATA_DIR", str(tmp_path / "ui_polish_data"))
    app = AutomationApp()
    win = MainWindow(app, root=gui_toplevel)
    try:
        win.root.geometry("960x620")
        win.root.update()

        # Sidebar uses tk.Label with high-contrast foreground on dark slate background
        dash_item = win.sidebar._buttons["dashboard"]
        org_item = win.sidebar._buttons["file_organizer"]
        assert isinstance(dash_item, tk.Label)
        assert dash_item.cget("fg") == "#FFFFFF"
        assert org_item.cget("fg") == "#E2E8F0"
        assert org_item.cget("bg") == LIGHT_THEME.sidebar_bg

        # Module breakdown grid populates all 7 tracked modules individually
        assert len(win.dashboard_view._module_vars) == 7
        assert win.dashboard_view._module_vars["file_organizer"].get() == "File Organizer: 0"

        # Responsive StatCard subtitle never truncates and ActionCard wraplength stays bounded
        assert "\n" in win.dashboard_view.stat_issues._subtitle_var.get()
        assert int(win.dashboard_view.stat_issues._subtitle_lbl.cget("wraplength")) >= 110

        # Theme switch updates dashboard canvas background
        win.set_theme("dark")
        assert win.dashboard_view._canvas.cget("bg") == DARK_THEME.bg
        win.set_theme("light")
        assert win.dashboard_view._canvas.cget("bg") == LIGHT_THEME.bg
    finally:
        win.shutdown()
