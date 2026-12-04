"""Module 1 GUI view: File Organizer."""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk
from typing import TYPE_CHECKING, Any, Callable

from automation_suite.automation.file_organizer import (
    FileOrganizer,
    OrganizePreview,
    OrganizeResult,
)
from automation_suite.core.exceptions import AutomationSuiteError
from automation_suite.gui.dialogs import ask_confirmation, show_error, show_info, show_warning

if TYPE_CHECKING:
    from automation_suite.app import AutomationApp
    from automation_suite.core.task_manager import TaskContext, TaskEvent


class FileOrganizerView(ttk.Frame):
    """GUI screen for previewing, executing, and undoing File Organizer runs."""

    def __init__(
        self,
        parent: tk.Misc,
        app: AutomationApp,
        register_task_callback: Callable[[str, Callable[[TaskEvent], None]], None],
        on_activity_updated: Callable[[], None],
    ) -> None:
        super().__init__(parent, style="App.TFrame", padding=24)
        self.app = app
        self.organizer = FileOrganizer()
        self._register_task_callback = register_task_callback
        self._on_activity_updated = on_activity_updated

        self._current_preview: OrganizePreview | None = None
        self._last_operation_id: int | None = None

        self.columnconfigure(0, weight=1)
        self.rowconfigure(3, weight=1)

        self._build_ui()

    def _build_ui(self) -> None:
        ttk.Label(self, text="File Organizer", style="Heading.TLabel").grid(
            row=0, column=0, sticky="w"
        )
        ttk.Label(
            self,
            text="Scan a folder, preview extension categories safely, then organize with undo support.",
            style="Subheading.TLabel",
        ).grid(row=1, column=0, sticky="w", pady=(4, 16))

        # Controls card
        controls = ttk.Frame(self, style="Card.TFrame", padding=16)
        controls.grid(row=2, column=0, sticky="ew", pady=(0, 14))
        controls.columnconfigure(1, weight=1)

        ttk.Label(controls, text="Source Folder:", style="Card.TLabel").grid(
            row=0, column=0, sticky="w", padx=(0, 10)
        )
        self.dir_var = tk.StringVar()
        recent = self.app.settings.get("recent_directories", [])
        if recent:
            self.dir_var.set(recent[0])

        self.dir_entry = ttk.Entry(controls, textvariable=self.dir_var)
        self.dir_entry.grid(row=0, column=1, sticky="ew", padx=(0, 8))
        ttk.Button(
            controls,
            text="Browse...",
            style="Secondary.TButton",
            command=self._browse_dir,
        ).grid(row=0, column=2, sticky="e")

        ttk.Label(controls, text="Exclude Extensions:", style="Card.TLabel").grid(
            row=1, column=0, sticky="w", padx=(0, 10), pady=(10, 0)
        )
        default_ex = ", ".join(self.app.settings.get("excluded_extensions", [".tmp", ".ds_store"]))
        self.exclude_var = tk.StringVar(value=default_ex)
        ttk.Entry(controls, textvariable=self.exclude_var).grid(
            row=1, column=1, sticky="ew", padx=(0, 8), pady=(10, 0)
        )

        self.recursive_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            controls,
            text="Include subfolders",
            variable=self.recursive_var,
        ).grid(row=1, column=2, sticky="w", pady=(10, 0))

        # Action bar
        btn_row = ttk.Frame(controls, style="Card.TFrame")
        btn_row.grid(row=2, column=0, columnspan=3, sticky="w", pady=(14, 0))

        self.preview_btn = ttk.Button(
            btn_row,
            text="Preview (Dry Run)",
            style="Primary.TButton",
            command=self._start_preview,
        )
        self.preview_btn.pack(side="left", padx=(0, 8))

        self.execute_btn = ttk.Button(
            btn_row,
            text="Organize Files",
            style="Primary.TButton",
            command=self._confirm_and_execute,
            state="disabled",
        )
        self.execute_btn.pack(side="left", padx=(0, 8))

        self.undo_btn = ttk.Button(
            btn_row,
            text="Undo Last Run",
            style="Secondary.TButton",
            command=self._undo_last_run,
            state="disabled",
        )
        self.undo_btn.pack(side="left")

        # Preview / results table
        table_card = ttk.Frame(self, style="Card.TFrame", padding=12)
        table_card.grid(row=3, column=0, sticky="nsew")
        table_card.columnconfigure(0, weight=1)
        table_card.rowconfigure(1, weight=1)

        self.summary_var = tk.StringVar(value="Select a folder and click 'Preview (Dry Run)'.")
        ttk.Label(table_card, textvariable=self.summary_var, style="CardTitle.TLabel").grid(
            row=0, column=0, sticky="w", pady=(0, 8)
        )

        cols = ("file", "category", "destination", "note")
        self.tree = ttk.Treeview(table_card, columns=cols, show="headings")
        for col, heading, width in [
            ("file", "File", 200),
            ("category", "Category", 120),
            ("destination", "Planned Destination", 340),
            ("note", "Status / Note", 160),
        ]:
            self.tree.heading(col, text=heading)
            self.tree.column(col, width=width, anchor="w")
        self.tree.grid(row=1, column=0, sticky="nsew")

        scrollbar = ttk.Scrollbar(table_card, orient="vertical", command=self.tree.yview)
        scrollbar.grid(row=1, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=scrollbar.set)

    def _browse_dir(self) -> None:
        chosen = filedialog.askdirectory(parent=self, title="Select Folder to Organize")
        if chosen:
            self.dir_var.set(chosen)
            self._current_preview = None
            self.execute_btn.configure(state="disabled")

    def _parsed_exclusions(self) -> set[str]:
        raw = self.exclude_var.get()
        return {part.strip() for part in raw.split(",") if part.strip()}

    def _start_preview(self) -> None:
        raw_dir = self.dir_var.get().strip()
        if not raw_dir:
            show_warning("Missing Folder", "Please select a source folder first.", parent=self)
            return

        source_path = Path(raw_dir)
        exclusions = self._parsed_exclusions()
        recursive = self.recursive_var.get()

        self.preview_btn.configure(state="disabled")
        self.execute_btn.configure(state="disabled")
        self.summary_var.set("Scanning directory (dry run)...")

        def _worker(ctx: TaskContext) -> OrganizePreview:
            return self.organizer.preview(
                source_path,
                excluded_extensions=exclusions,
                recursive=recursive,
                task_ctx=ctx,
            )

        task_id = self.app.task_manager.submit("file_organizer_preview", _worker)
        self._register_task_callback(task_id, self._on_preview_event)

    def _on_preview_event(self, event: TaskEvent) -> None:
        if not self.winfo_exists():
            return
        if event.event_type in {"failed", "cancelled"}:
            self.preview_btn.configure(state="normal")
            if event.event_type == "failed":
                self.summary_var.set("Preview failed.")
            else:
                self.summary_var.set("Preview cancelled.")
            return
        if event.event_type != "completed":
            return

        self.preview_btn.configure(state="normal")
        preview: OrganizePreview = event.payload["result"]
        self._current_preview = preview
        self.app.settings.add_recent_directory(preview.root_dir)

        for row in self.tree.get_children():
            self.tree.delete(row)

        for item in preview.items:
            note = "Collision safe" if item.collision_resolved else "Ready to move"
            rel_dest = str(item.dest_path.relative_to(preview.root_dir))
            self.tree.insert("", "end", values=(item.source_path.name, item.category, rel_dest, note))

        for skip in preview.skipped:
            self.tree.insert("", "end", values=(skip.path.name, "—", "—", f"Skipped: {skip.reason}"))

        cat_summary = ", ".join(f"{k}: {v}" for k, v in sorted(preview.category_counts.items()))
        self.summary_var.set(
            f"Scanned {preview.total_files_scanned} file(s) | "
            f"To move: {len(preview.items)} | Skipped: {len(preview.skipped)}"
            + (f" ({cat_summary})" if cat_summary else "")
        )
        if preview.items:
            self.execute_btn.configure(state="normal")

    def _confirm_and_execute(self) -> None:
        if not self._current_preview or not self._current_preview.items:
            return
        count = len(self._current_preview.items)
        if not ask_confirmation(
            "Confirm Organization",
            f"Move {count} file(s) into category folders inside:\n{self._current_preview.root_dir}?",
            parent=self,
        ):
            return

        preview = self._current_preview
        self.preview_btn.configure(state="disabled")
        self.execute_btn.configure(state="disabled")

        def _worker(ctx: TaskContext) -> OrganizeResult:
            return self.organizer.execute(preview, self.app.history, task_ctx=ctx)

        task_id = self.app.task_manager.submit("file_organizer_execute", _worker)
        self._register_task_callback(task_id, self._on_execute_event)

    def _on_execute_event(self, event: TaskEvent) -> None:
        if not self.winfo_exists():
            return
        if event.event_type in {"failed", "cancelled"}:
            self.preview_btn.configure(state="normal")
            self._on_activity_updated()
            return
        if event.event_type != "completed":
            return

        self.preview_btn.configure(state="normal")
        result: OrganizeResult = event.payload["result"]
        self._current_preview = None
        self._last_operation_id = result.operation_id
        self.undo_btn.configure(state="normal" if result.moved_count > 0 else "disabled")
        self._on_activity_updated()

        msg = (
            f"Operation #{result.operation_id} ({result.status}): "
            f"Moved {result.moved_count}, Failed {result.failed_count}, Skipped {result.skipped_count}."
        )
        self.summary_var.set(msg)
        show_info("File Organizer Complete", msg, parent=self)

    def _undo_last_run(self) -> None:
        if self._last_operation_id is None:
            return
        if not ask_confirmation(
            "Confirm Undo",
            f"Revert Operation #{self._last_operation_id} and move files back to their original paths?",
            parent=self,
        ):
            return

        op_id = self._last_operation_id
        try:
            res = self.app.history.rollback_operation(op_id)
            self._on_activity_updated()
            if res["conflicts"]:
                show_warning(
                    "Partial Rollback",
                    f"Reverted {res['reverted']} file(s), but {len(res['conflicts'])} conflict(s) "
                    "were blocked for safety.",
                    parent=self,
                )
            else:
                show_info(
                    "Undo Complete",
                    f"Successfully reverted {res['reverted']} file(s).",
                    parent=self,
                )
                self.undo_btn.configure(state="disabled")
        except AutomationSuiteError as exc:
            show_error("Undo Blocked", str(exc), parent=self)
