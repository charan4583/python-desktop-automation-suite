"""Main Tkinter application window, queue polling loop, and lifecycle management."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import TYPE_CHECKING, Callable

from automation_suite.config import APP_TITLE
from automation_suite.core.task_manager import TaskEvent
from automation_suite.gui.components.widgets import Tooltip
from automation_suite.gui.dashboard import DashboardView
from automation_suite.gui.dialogs import ask_confirmation, show_error, show_warning
from automation_suite.gui.sidebar import Sidebar
from automation_suite.gui.theme import ThemeManager
from automation_suite.gui.views.about_view import AboutView
from automation_suite.gui.views.activity_history_view import ActivityHistoryView
from automation_suite.gui.views.backup_restore_view import BackupRestoreView
from automation_suite.gui.views.batch_renamer_view import BatchRenamerView
from automation_suite.gui.views.csv_text_processor_view import CsvTextProcessorView
from automation_suite.gui.views.duplicate_finder_view import DuplicateFinderView
from automation_suite.gui.views.extension_renamer_view import ExtensionRenamerView
from automation_suite.gui.views.file_organizer_view import FileOrganizerView
from automation_suite.gui.views.file_search_view import FileSearchView
from automation_suite.gui.views.placeholder_view import PlaceholderView
from automation_suite.gui.views.settings_view import SettingsView

if TYPE_CHECKING:
    from automation_suite.app import AutomationApp

PLACEHOLDER_MODULES: dict[str, tuple[str, str]] = {}


class MainWindow:
    """Top-level GUI controller keeping all Tkinter operations on the main thread."""

    POLL_INTERVAL_MS = 50

    def __init__(
        self,
        app: AutomationApp,
        root: tk.Tk | tk.Toplevel | None = None,
    ) -> None:
        self.app = app
        self.root: tk.Tk | tk.Toplevel = root or tk.Tk()
        self.root.title(APP_TITLE)
        self.root.geometry("1120x720")
        self.root.minsize(960, 620)

        self.style = ttk.Style(self.root)
        initial_theme = str(self.app.settings.get("theme", "light"))
        self.theme_manager = ThemeManager(initial_theme)
        self.theme_manager.apply(self.style)

        self._active_task_id: str | None = None
        self._poll_after_id: str | None = None
        self._closed = False
        self._current_view_key = "dashboard"
        self._task_callbacks: dict[str, Callable[[TaskEvent], None]] = {}

        self._build_layout()
        self._bind_shortcuts()
        self.root.protocol("WM_DELETE_WINDOW", self.shutdown)

        self.navigate("dashboard")
        self._schedule_poll()
        self.root.after_idle(self._notify_startup_reconciliation)

    def _build_layout(self) -> None:
        self.root.columnconfigure(1, weight=1)
        self.root.rowconfigure(0, weight=1)

        self.sidebar = Sidebar(
            self.root,
            on_select=self.navigate,
            palette=self.theme_manager.palette,
        )
        self.sidebar.grid(row=0, column=0, rowspan=2, sticky="ns")

        self.content_area = ttk.Frame(self.root, style="App.TFrame")
        self.content_area.grid(row=0, column=1, sticky="nsew")
        self.content_area.columnconfigure(0, weight=1)
        self.content_area.rowconfigure(0, weight=1)

        # Status bar
        self.status_bar = ttk.Frame(self.root, style="StatusBar.TFrame", padding=(14, 8))
        self.status_bar.grid(row=1, column=1, sticky="ew")
        self.status_bar.columnconfigure(0, weight=1)

        self.status_var = tk.StringVar(value="Ready")
        ttk.Label(self.status_bar, textvariable=self.status_var, style="Status.TLabel").grid(
            row=0, column=0, sticky="w"
        )

        self.progress_var = tk.DoubleVar(value=0.0)
        self.progress_bar = ttk.Progressbar(
            self.status_bar,
            variable=self.progress_var,
            maximum=100.0,
            length=180,
            mode="determinate",
        )
        self.progress_bar.grid(row=0, column=1, padx=(12, 8))

        self.cancel_btn = ttk.Button(
            self.status_bar,
            text="Cancel Task",
            style="Secondary.TButton",
            command=self._cancel_active_task,
            state="disabled",
        )
        self.cancel_btn.grid(row=0, column=2, padx=(0, 8))

        self.theme_btn = ttk.Button(
            self.status_bar,
            text="Toggle Theme",
            style="Secondary.TButton",
            command=self.toggle_theme,
        )
        self.theme_btn.grid(row=0, column=3)
        Tooltip(self.theme_btn, "Switch between Light and Dark theme (Ctrl+T)")

        # Views registry
        self.views: dict[str, tk.Widget] = {}
        self.dashboard_view = DashboardView(self.content_area, self.app, self.navigate)
        self.dashboard_view.apply_theme(self.theme_manager.palette.bg)
        self.views["dashboard"] = self.dashboard_view

        self.settings_view = SettingsView(self.content_area, self.app, self.set_theme)
        self.views["settings"] = self.settings_view

        self.about_view = AboutView(self.content_area)
        self.views["about"] = self.about_view

        self.file_organizer_view = FileOrganizerView(
            self.content_area,
            self.app,
            register_task_callback=self.register_task_callback,
            on_activity_updated=self.dashboard_view.refresh,
        )
        self.views["file_organizer"] = self.file_organizer_view

        self.batch_renamer_view = BatchRenamerView(
            self.content_area,
            self.app,
            register_task_callback=self.register_task_callback,
            on_activity_updated=self.dashboard_view.refresh,
        )
        self.views["batch_renamer"] = self.batch_renamer_view

        self.duplicate_finder_view = DuplicateFinderView(
            self.content_area,
            self.app,
            register_task_callback=self.register_task_callback,
            on_activity_updated=self.dashboard_view.refresh,
        )
        self.views["duplicate_finder"] = self.duplicate_finder_view

        self.backup_restore_view = BackupRestoreView(
            self.content_area,
            self.app,
            register_task_callback=self.register_task_callback,
            on_activity_updated=self.dashboard_view.refresh,
        )
        self.views["backup_restore"] = self.backup_restore_view

        self.extension_renamer_view = ExtensionRenamerView(
            self.content_area,
            self.app,
            register_task_callback=self.register_task_callback,
            on_activity_updated=self.dashboard_view.refresh,
        )
        self.views["extension_renamer"] = self.extension_renamer_view

        self.csv_processor_view = CsvTextProcessorView(
            self.content_area,
            self.app,
            register_task_callback=self.register_task_callback,
            on_activity_updated=self.dashboard_view.refresh,
        )
        self.views["csv_processor"] = self.csv_processor_view

        self.file_search_view = FileSearchView(
            self.content_area,
            self.app,
            register_task_callback=self.register_task_callback,
        )
        self.views["file_search"] = self.file_search_view

        self.activity_history_view = ActivityHistoryView(
            self.content_area,
            self.app,
            on_activity_updated=self.dashboard_view.refresh,
        )
        self.views["activity_history"] = self.activity_history_view

        for key, (title, desc) in PLACEHOLDER_MODULES.items():
            self.views[key] = PlaceholderView(
                self.content_area,
                title=title,
                description=desc,
                phase_note=(
                    "This utility will be implemented in Phase 5 with dedicated backend logic, "
                    "validation, SQLite journaling, and automated tests."
                ),
                on_back=lambda: self.navigate("dashboard"),
            )

        for view in self.views.values():
            view.grid(row=0, column=0, sticky="nsew")

    def _bind_shortcuts(self) -> None:
        self.root.bind("<Control-t>", lambda _e: self.toggle_theme())
        self.root.bind("<Control-1>", lambda _e: self.navigate("dashboard"))
        self.root.bind("<Control-q>", lambda _e: self.shutdown())

    def navigate(self, key: str) -> None:
        if key not in self.views:
            return
        self._current_view_key = key
        self.sidebar.set_active(key)
        if key == "dashboard":
            self.dashboard_view.refresh()
        elif key == "activity_history":
            self.activity_history_view.refresh()
        self.views[key].tkraise()

    def set_theme(self, theme_name: str) -> None:
        palette = self.theme_manager.set_theme(theme_name, self.style)
        self.sidebar.apply_theme(palette)
        self.dashboard_view.apply_theme(palette.bg)
        self.settings_view.sync_theme_var(palette.name)
        self.app.settings.set("theme", palette.name)

    def toggle_theme(self) -> None:
        next_name = "dark" if self.theme_manager.current_name == "light" else "light"
        self.set_theme(next_name)

    def _schedule_poll(self) -> None:
        if not self._closed:
            try:
                if self.root.winfo_exists():
                    self._poll_after_id = self.root.after(
                        self.POLL_INTERVAL_MS,
                        self._poll_task_events,
                    )
            except tk.TclError:
                self._poll_after_id = None

    def _poll_task_events(self) -> None:
        self._poll_after_id = None
        if self._closed:
            return
        events = self.app.task_manager.drain_events()
        for event in events:
            if self._closed:
                break
            self.handle_task_event(event)
        if not self._closed:
            self._schedule_poll()

    def register_task_callback(
        self,
        task_id: str,
        callback: Callable[[TaskEvent], None],
    ) -> None:
        if not self._closed:
            self._task_callbacks[task_id] = callback

    def handle_task_event(self, event: TaskEvent) -> None:
        """Process a TaskEvent strictly on the Tkinter main thread."""
        if self._closed:
            return
        try:
            if not self.root.winfo_exists():
                return
        except tk.TclError:
            return

        cb = self._task_callbacks.get(event.task_id)
        if cb is not None:
            cb(event)
            if event.event_type in {"completed", "failed", "cancelled"}:
                self._task_callbacks.pop(event.task_id, None)

        if self._closed:
            return

        if event.event_type == "started":
            self._active_task_id = event.task_id
            self.progress_var.set(0.0)
            self.status_var.set(f"Running: {event.payload.get('name', 'task')}...")
            self.cancel_btn.configure(state="normal")
        elif event.event_type == "progress":
            self.progress_var.set(float(event.payload.get("percent", 0.0)))
            msg = event.payload.get("message", "")
            if msg:
                self.status_var.set(msg)
        elif event.event_type == "completed":
            self._active_task_id = None
            self.progress_var.set(100.0)
            self.status_var.set("Ready")
            self.cancel_btn.configure(state="disabled")
            self.dashboard_view.refresh()
        elif event.event_type == "cancelled":
            self._active_task_id = None
            self.progress_var.set(0.0)
            self.status_var.set("Task cancelled")
            self.cancel_btn.configure(state="disabled")
            self.dashboard_view.refresh()
        elif event.event_type == "failed":
            self._active_task_id = None
            self.progress_var.set(0.0)
            err = event.payload.get("error", "Unknown error")
            self.status_var.set(f"Error: {err}")
            self.cancel_btn.configure(state="disabled")
            show_error("Task Failed", err, parent=self.root)

    def _cancel_active_task(self) -> None:
        if self._active_task_id:
            self.app.task_manager.cancel(self._active_task_id)
            self.status_var.set("Cancelling task...")

    def _notify_startup_reconciliation(self) -> None:
        if self._closed:
            return
        if self.app.startup_reconciliation:
            count = len(self.app.startup_reconciliation)
            show_warning(
                "Startup Recovery",
                f"Reconciled {count} interrupted operation(s) from a previous session. "
                "Check Activity History before retrying or rolling back.",
                parent=self.root,
            )

    def shutdown(self) -> None:
        if self._closed:
            return
        active = self.app.task_manager.active_task_ids()
        if active:
            if not ask_confirmation(
                "Task Running",
                "A background task is still running. Cancel it and exit?",
                parent=self.root,
            ):
                return
            for tid in active:
                self.app.task_manager.cancel(tid)
                self.app.task_manager.wait_for(tid, timeout=2.0)

        self._closed = True
        self._task_callbacks.clear()
        if self._poll_after_id is not None:
            try:
                self.root.after_cancel(self._poll_after_id)
            except tk.TclError:
                pass
            finally:
                self._poll_after_id = None

        self.app.shutdown()
        try:
            if self.root.winfo_exists():
                if isinstance(self.root, tk.Tk):
                    self.root.quit()
                self.root.destroy()
        except tk.TclError:
            pass

    def run(self) -> None:
        self.root.mainloop()
