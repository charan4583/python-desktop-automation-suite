"""Dashboard view displaying live SQLite statistics, module breakdown, and recent activity."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import TYPE_CHECKING, Callable

from automation_suite.gui.components.widgets import ActionCard, StatCard

if TYPE_CHECKING:
    from automation_suite.app import AutomationApp

UTILITY_CARDS: list[tuple[str, str, str]] = [
    ("file_organizer", "File Organizer", "Categorize and move files into structured folders with dry-run preview and undo."),
    ("batch_renamer", "Batch Renamer", "Rename multiple files using prefixes, suffixes, patterns, and conflict checks."),
    ("duplicate_finder", "Duplicate Finder", "Detect duplicate files using size pre-checks and SHA-256 hashing."),
    ("backup_restore", "Backup & Restore", "Create timestamped directory backups with verification and safe restore."),
    ("extension_renamer", "Extension Renamer", "Safely batch-rename file extensions with explicit format-change warnings."),
    ("csv_processor", "CSV & Text Processor", "Inspect, deduplicate, and filter CSV/TXT files without altering originals."),
    ("file_search", "File Search", "Find files by name, extension, size, or date and reveal in Finder/Explorer."),
    ("activity_history", "Activity History", "Inspect completed, failed, and rolled-back operations from SQLite history."),
]

TRACKED_MODULES: list[tuple[str, str]] = [
    ("file_organizer", "File Organizer"),
    ("batch_renamer", "Batch Renamer"),
    ("duplicate_finder", "Duplicate Finder"),
    ("backup_restore", "Backup & Restore"),
    ("extension_renamer", "Extension Renamer"),
    ("csv_processor", "CSV & Text"),
    ("file_search", "File Search"),
]


class DashboardView(ttk.Frame):
    """Main overview screen backed by real SQLite history and statistics."""

    def __init__(
        self,
        parent: tk.Misc,
        app: AutomationApp,
        on_navigate: Callable[[str], None],
    ) -> None:
        super().__init__(parent, style="App.TFrame")
        self.app = app
        self._on_navigate = on_navigate
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)

        # Scrollable canvas wrapper so smaller window sizes never clip content
        self._canvas = tk.Canvas(self, highlightthickness=0, borderwidth=0)
        self._scrollbar = ttk.Scrollbar(self, orient="vertical", command=self._canvas.yview)
        self._canvas.configure(yscrollcommand=self._scrollbar.set)
        self._canvas.grid(row=0, column=0, sticky="nsew")
        self._scrollbar.grid(row=0, column=1, sticky="ns")

        self._inner = ttk.Frame(self._canvas, style="App.TFrame", padding=20)
        self._inner.columnconfigure(0, weight=1)
        self._inner.rowconfigure(5, weight=1)
        self._canvas_window = self._canvas.create_window((0, 0), window=self._inner, anchor="nw")

        self._inner.bind("<Configure>", self._on_inner_configure, add="+")
        self._canvas.bind("<Configure>", self._on_canvas_configure, add="+")

        header = ttk.Frame(self._inner, style="App.TFrame")
        header.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        header.columnconfigure(0, weight=1)
        ttk.Label(header, text="Welcome to Automation Suite", style="Heading.TLabel").grid(
            row=0, column=0, sticky="w"
        )
        ttk.Label(
            header,
            text="Preview-first file and data automation backed by write-ahead SQLite journaling.",
            style="Subheading.TLabel",
        ).grid(row=1, column=0, sticky="w", pady=(4, 0))
        ttk.Button(
            header,
            text="Refresh Stats",
            style="Secondary.TButton",
            command=self.refresh,
        ).grid(row=0, column=1, rowspan=2, sticky="e")

        # Metrics row (uniform columns and equal heights)
        stats_frame = ttk.Frame(self._inner, style="App.TFrame")
        stats_frame.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        for col in range(4):
            stats_frame.columnconfigure(col, weight=1, uniform="stats")

        self.stat_ops = StatCard(stats_frame, "Completed Operations", "0", "Fully completed only")
        self.stat_files = StatCard(stats_frame, "Files Processed", "0", "Verified item mutations")
        self.stat_organized = StatCard(stats_frame, "Files Organized", "0", "File Organizer moves")
        self.stat_issues = StatCard(
            stats_frame,
            "Partial / Other States",
            "0",
            "Partial: 0 · Failed: 0\nCancelled: 0 · Interrupted: 0",
        )
        self.stat_ops.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        self.stat_files.grid(row=0, column=1, sticky="nsew", padx=6)
        self.stat_organized.grid(row=0, column=2, sticky="nsew", padx=6)
        self.stat_issues.grid(row=0, column=3, sticky="nsew", padx=(6, 0))

        # Operations by module breakdown card (clean 4-column grid, never splits mid-label)
        module_card = ttk.Frame(self._inner, style="Card.TFrame", padding=12)
        module_card.grid(row=2, column=0, sticky="ew", pady=(0, 12))
        module_card.columnconfigure(0, weight=1)
        ttk.Label(module_card, text="Operations by Module", style="CardTitle.TLabel").grid(
            row=0, column=0, sticky="w", pady=(0, 6)
        )

        self.module_breakdown_var = tk.StringVar(value="")
        self._module_vars: dict[str, tk.StringVar] = {}
        module_grid = ttk.Frame(module_card, style="Card.TFrame")
        module_grid.grid(row=1, column=0, sticky="ew")
        for col in range(4):
            module_grid.columnconfigure(col, weight=1, uniform="modules")

        for idx, (key, label) in enumerate(TRACKED_MODULES):
            r, c = divmod(idx, 4)
            var = tk.StringVar(value=f"{label}: 0")
            self._module_vars[key] = var
            ttk.Label(
                module_grid,
                textvariable=var,
                style="CardMuted.TLabel",
                anchor="w",
            ).grid(row=r, column=c, sticky="ew", padx=(0, 10), pady=2)

        # Quick access grid (uniform columns & rows so cards never clip)
        ttk.Label(self._inner, text="Utilities", style="CardTitle.TLabel").grid(
            row=3, column=0, sticky="w", pady=(0, 6)
        )
        cards_frame = ttk.Frame(self._inner, style="App.TFrame")
        cards_frame.grid(row=4, column=0, sticky="ew", pady=(0, 12))
        for col in range(4):
            cards_frame.columnconfigure(col, weight=1, uniform="cards")
        for row in range(2):
            cards_frame.rowconfigure(row, weight=1, uniform="card_rows")

        for idx, (key, title, desc) in enumerate(UTILITY_CARDS):
            r, c = divmod(idx, 4)
            card = ActionCard(
                cards_frame,
                title=title,
                description=desc,
                on_open=lambda k=key: self._on_navigate(k),
            )
            card.grid(row=r, column=c, sticky="nsew", padx=5, pady=5)

        # Recent activity table
        activity_frame = ttk.Frame(self._inner, style="Card.TFrame", padding=12)
        activity_frame.grid(row=5, column=0, sticky="nsew")
        activity_frame.columnconfigure(0, weight=1)
        activity_frame.rowconfigure(1, weight=1)

        ttk.Label(activity_frame, text="Recent Activity", style="CardTitle.TLabel").grid(
            row=0, column=0, sticky="w", pady=(0, 6)
        )
        columns = ("id", "module", "action", "status", "started_at")
        self.tree = ttk.Treeview(
            activity_frame,
            columns=columns,
            show="headings",
            height=4,
        )
        for col, heading, width in [
            ("id", "ID", 55),
            ("module", "Module", 150),
            ("action", "Action", 120),
            ("status", "Status", 130),
            ("started_at", "Started (UTC)", 210),
        ]:
            self.tree.heading(col, text=heading)
            self.tree.column(col, width=width, anchor="w")
        self.tree.grid(row=1, column=0, sticky="nsew")

        self.refresh()

    def _on_inner_configure(self, _event: tk.Event[tk.Misc]) -> None:
        self._canvas.configure(scrollregion=self._canvas.bbox("all"))

    def _on_canvas_configure(self, event: tk.Event[tk.Misc]) -> None:
        self._canvas.itemconfigure(self._canvas_window, width=event.width)

    def apply_theme(self, bg_color: str) -> None:
        self._canvas.configure(bg=bg_color)

    def refresh(self) -> None:
        stats = self.app.database.get_extended_dashboard_stats()
        self.stat_ops.set_value(stats["total_operations"])
        self.stat_files.set_value(stats["total_files_processed"])
        self.stat_organized.set_value(stats["files_organized"])

        partial = stats["partial_operations"]
        failed = stats["failed_operations"]
        cancelled = stats["cancelled_operations"]
        interrupted = stats["interrupted_operations"]
        self.stat_issues.set_value(
            partial + failed + cancelled + interrupted,
            f"Partial: {partial} · Failed: {failed}\nCancelled: {cancelled} · Interrupted: {interrupted}",
        )

        by_mod: dict[str, int] = stats["by_module"]
        parts: list[str] = []
        for key, label in TRACKED_MODULES:
            text = f"{label}: {by_mod.get(key, 0)}"
            parts.append(text)
            if key in self._module_vars:
                self._module_vars[key].set(text)
        self.module_breakdown_var.set("  |  ".join(parts))

        for row_id in self.tree.get_children():
            self.tree.delete(row_id)

        recent = self.app.database.list_operations(limit=8)
        if not recent:
            self.tree.insert("", "end", values=("—", "No operations recorded yet", "—", "—", "—"))
            return
        for op in recent:
            self.tree.insert(
                "",
                "end",
                values=(
                    op["id"],
                    op["module"],
                    op["action_type"],
                    op["status"],
                    op["started_at"][:19].replace("T", " "),
                ),
            )
