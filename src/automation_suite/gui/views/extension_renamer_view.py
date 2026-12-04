"""Module 5 GUI view: Bulk File Extension Renamer."""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk
from typing import TYPE_CHECKING, Callable

from automation_suite.automation.bulk_extension_renamer import (
    BulkExtensionRenamer,
    ExtensionRenamePreview,
    ExtensionRenameResult,
)
from automation_suite.core.exceptions import AutomationSuiteError
from automation_suite.gui.dialogs import ask_confirmation, show_error, show_info, show_warning

if TYPE_CHECKING:
    from automation_suite.app import AutomationApp
    from automation_suite.core.task_manager import TaskContext, TaskEvent


class ExtensionRenamerView(ttk.Frame):
    """GUI screen for safely batch-renaming file extensions with clear format-change warnings."""

    def __init__(
        self,
        parent: tk.Misc,
        app: AutomationApp,
        register_task_callback: Callable[[str, Callable[[TaskEvent], None]], None],
        on_activity_updated: Callable[[], None],
    ) -> None:
        super().__init__(parent, style="App.TFrame", padding=24)
        self.app = app
        self.renamer = BulkExtensionRenamer()
        self._register_task_callback = register_task_callback
        self._on_activity_updated = on_activity_updated

        self._selected_files: list[Path] = []
        self._current_preview: ExtensionRenamePreview | None = None
        self._last_operation_id: int | None = None

        self.columnconfigure(0, weight=1)
        self.rowconfigure(4, weight=1)
        self._build_ui()

    def _build_ui(self) -> None:
        ttk.Label(self, text="Bulk File Extension Renamer", style="Heading.TLabel").grid(
            row=0, column=0, sticky="w"
        )
        ttk.Label(
            self,
            text="Batch-rename file extensions safely with conflict detection and undo support.",
            style="Subheading.TLabel",
        ).grid(row=1, column=0, sticky="w", pady=(4, 10))

        # Explicit format conversion disclaimer card
        notice = ttk.Frame(self, style="Card.TFrame", padding=10)
        notice.grid(row=2, column=0, sticky="ew", pady=(0, 12))
        ttk.Label(
            notice,
            text="Important: Changing a filename extension only renames the file — it does NOT convert the actual file format.",
            style="CardTitle.TLabel",
            wraplength=760,
        ).pack(anchor="w")

        controls = ttk.Frame(self, style="Card.TFrame", padding=16)
        controls.grid(row=3, column=0, sticky="ew", pady=(0, 12))
        controls.columnconfigure(1, weight=1)
        controls.columnconfigure(3, weight=1)

        self.dir_var = tk.StringVar()
        self.src_ext_var = tk.StringVar()
        self.new_ext_var = tk.StringVar()
        self.exclude_var = tk.StringVar(value=".tmp, .ds_store")
        self.recursive_var = tk.BooleanVar(value=False)

        ttk.Label(controls, text="Folder (optional):", style="Card.TLabel").grid(
            row=0, column=0, sticky="w", padx=(0, 8), pady=4
        )
        ttk.Entry(controls, textvariable=self.dir_var).grid(
            row=0, column=1, columnspan=2, sticky="ew", padx=(0, 8), pady=4
        )
        src_btns = ttk.Frame(controls, style="Card.TFrame")
        src_btns.grid(row=0, column=3, sticky="e", pady=4)
        ttk.Button(src_btns, text="Browse Folder...", style="Secondary.TButton", command=self._pick_dir).pack(
            side="left", padx=(0, 6)
        )
        ttk.Button(src_btns, text="Select Files...", style="Secondary.TButton", command=self._pick_files).pack(
            side="left"
        )

        ttk.Label(controls, text="Filter Current Ext:", style="Card.TLabel").grid(
            row=1, column=0, sticky="w", padx=(0, 8), pady=4
        )
        ttk.Entry(controls, textvariable=self.src_ext_var).grid(
            row=1, column=1, sticky="ew", padx=(0, 12), pady=4
        )
        ttk.Label(controls, text="New Extension:", style="Card.TLabel").grid(
            row=1, column=2, sticky="w", padx=(0, 8), pady=4
        )
        ttk.Entry(controls, textvariable=self.new_ext_var).grid(
            row=1, column=3, sticky="ew", pady=4
        )

        ttk.Label(controls, text="Exclude Exts:", style="Card.TLabel").grid(
            row=2, column=0, sticky="w", padx=(0, 8), pady=4
        )
        ttk.Entry(controls, textvariable=self.exclude_var).grid(
            row=2, column=1, sticky="ew", padx=(0, 12), pady=4
        )
        ttk.Checkbutton(controls, text="Include subfolders", variable=self.recursive_var).grid(
            row=2, column=2, columnspan=2, sticky="w", pady=4
        )

        btns = ttk.Frame(controls, style="Card.TFrame")
        btns.grid(row=3, column=0, columnspan=4, sticky="w", pady=(10, 0))

        self.preview_btn = ttk.Button(
            btns,
            text="Preview Changes",
            style="Primary.TButton",
            command=self._preview_changes,
        )
        self.preview_btn.pack(side="left", padx=(0, 8))

        self.execute_btn = ttk.Button(
            btns,
            text="Rename Extensions",
            style="Primary.TButton",
            command=self._confirm_and_execute,
            state="disabled",
        )
        self.execute_btn.pack(side="left", padx=(0, 8))

        self.undo_btn = ttk.Button(
            btns,
            text="Undo Last Run",
            style="Secondary.TButton",
            command=self._undo_last_run,
            state="disabled",
        )
        self.undo_btn.pack(side="left")

        table_card = ttk.Frame(self, style="Card.TFrame", padding=12)
        table_card.grid(row=4, column=0, sticky="nsew")
        table_card.columnconfigure(0, weight=1)
        table_card.rowconfigure(1, weight=1)

        self.summary_var = tk.StringVar(value="Choose a folder or files, enter a new extension, and click Preview.")
        ttk.Label(table_card, textvariable=self.summary_var, style="CardTitle.TLabel").grid(
            row=0, column=0, sticky="w", pady=(0, 8)
        )

        self.tree = ttk.Treeview(table_card, columns=("orig", "new", "status"), show="headings")
        for col, heading, width in [
            ("orig", "Original Filename", 260),
            ("new", "New Filename", 260),
            ("status", "Status / Conflict", 260),
        ]:
            self.tree.heading(col, text=heading)
            self.tree.column(col, width=width, anchor="w")
        self.tree.grid(row=1, column=0, sticky="nsew")

    def _pick_dir(self) -> None:
        chosen = filedialog.askdirectory(parent=self, title="Select Folder")
        if chosen:
            self.dir_var.set(chosen)
            self._selected_files = []
            self._current_preview = None
            self.execute_btn.configure(state="disabled")

    def _pick_files(self) -> None:
        chosen = filedialog.askopenfilenames(parent=self, title="Select Files")
        if chosen:
            self._selected_files = [Path(p) for p in chosen]
            self.dir_var.set("")
            self._current_preview = None
            self.execute_btn.configure(state="disabled")
            self.summary_var.set(f"{len(self._selected_files)} file(s) selected. Click Preview Changes.")

    def _parsed_exclusions(self) -> set[str]:
        return {p.strip() for p in self.exclude_var.get().split(",") if p.strip()}

    def _preview_changes(self) -> None:
        new_ext = self.new_ext_var.get().strip()
        exclusions = self._parsed_exclusions()

        try:
            if self._selected_files:
                preview = self.renamer.preview(
                    self._selected_files,
                    new_ext,
                    excluded_extensions=exclusions,
                )
            elif self.dir_var.get().strip():
                root, files, pre_skipped = self.renamer.collect_from_directory(
                    Path(self.dir_var.get().strip()),
                    recursive=self.recursive_var.get(),
                    source_extension=self.src_ext_var.get(),
                    excluded_extensions=exclusions,
                )
                preview = self.renamer.preview(
                    files,
                    new_ext,
                    root_dir=root,
                    excluded_extensions=exclusions,
                    pre_skipped=pre_skipped,
                )
            else:
                show_warning("No Input", "Select a folder or files first.", parent=self)
                return
        except AutomationSuiteError as exc:
            show_error("Validation Error", str(exc), parent=self)
            return

        self._current_preview = preview
        for row in self.tree.get_children():
            self.tree.delete(row)

        for item in preview.items:
            status = item.conflict or ("Unchanged" if item.source_path == item.dest_path else "Ready")
            self.tree.insert("", "end", values=(item.original_name, item.new_name, status))
        for path, reason in preview.skipped:
            self.tree.insert("", "end", values=(path.name, "—", f"Skipped: {reason}"))

        actionable = sum(1 for i in preview.items if i.source_path != i.dest_path)
        self.summary_var.set(
            f"Preview: {actionable} file(s) to rename to '{preview.target_extension}' | "
            f"Conflicts: {len(preview.conflicts)} | Skipped: {len(preview.skipped)}"
        )
        can_run = actionable > 0 and len(preview.conflicts) == 0
        self.execute_btn.configure(state="normal" if can_run else "disabled")

    def _confirm_and_execute(self) -> None:
        if not self._current_preview or self._current_preview.conflicts:
            return
        preview = self._current_preview
        actionable = [it for it in preview.items if it.source_path != it.dest_path]
        if not actionable:
            return
        if not ask_confirmation(
            "Confirm Extension Rename",
            f"Rename extension to '{preview.target_extension}' on {len(actionable)} file(s)?\n\n"
            "Reminder: This renames extensions only and does NOT convert file formats.",
            parent=self,
        ):
            return

        self.execute_btn.configure(state="disabled")

        def _worker(ctx: TaskContext) -> ExtensionRenameResult:
            return self.renamer.execute(preview, self.app.history, task_ctx=ctx)

        tid = self.app.task_manager.submit("extension_renamer_execute", _worker)
        self._register_task_callback(tid, self._on_execute_event)

    def _on_execute_event(self, event: TaskEvent) -> None:
        if not self.winfo_exists():
            return
        if event.event_type in {"failed", "cancelled"}:
            self._on_activity_updated()
            return
        if event.event_type != "completed":
            return

        res: ExtensionRenameResult = event.payload["result"]
        self._last_operation_id = res.operation_id
        self._current_preview = None
        self.undo_btn.configure(state="normal" if res.renamed_count > 0 else "disabled")
        self._on_activity_updated()
        msg = f"Operation #{res.operation_id} ({res.status}): Renamed {res.renamed_count}, Failed {res.failed_count}."
        self.summary_var.set(msg)
        show_info("Extension Rename Complete", msg, parent=self)

    def _undo_last_run(self) -> None:
        if self._last_operation_id is None:
            return
        if not ask_confirmation(
            "Confirm Undo",
            f"Revert Operation #{self._last_operation_id} and restore original extensions?",
            parent=self,
        ):
            return
        try:
            res = self.app.history.rollback_operation(self._last_operation_id)
            self._on_activity_updated()
            if res["conflicts"]:
                show_warning(
                    "Partial Rollback",
                    f"Reverted {res['reverted']} file(s), {len(res['conflicts'])} conflict(s) blocked.",
                    parent=self,
                )
            else:
                show_info("Undo Complete", f"Restored {res['reverted']} file(s).", parent=self)
                self.undo_btn.configure(state="disabled")
        except AutomationSuiteError as exc:
            show_error("Undo Blocked", str(exc), parent=self)
