"""Module 2 GUI view: Batch File Renamer."""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk
from typing import TYPE_CHECKING, Callable

from automation_suite.automation.batch_renamer import (
    BatchRenamer,
    RenamePreview,
    RenameResult,
    RenameRule,
)
from automation_suite.core.exceptions import AutomationSuiteError
from automation_suite.gui.dialogs import ask_confirmation, show_error, show_info, show_warning

if TYPE_CHECKING:
    from automation_suite.app import AutomationApp
    from automation_suite.core.task_manager import TaskContext, TaskEvent


class BatchRenamerView(ttk.Frame):
    """GUI screen for configuring, previewing, executing, and rolling back batch renames."""

    def __init__(
        self,
        parent: tk.Misc,
        app: AutomationApp,
        register_task_callback: Callable[[str, Callable[[TaskEvent], None]], None],
        on_activity_updated: Callable[[], None],
    ) -> None:
        super().__init__(parent, style="App.TFrame", padding=24)
        self.app = app
        self.renamer = BatchRenamer()
        self._register_task_callback = register_task_callback
        self._on_activity_updated = on_activity_updated

        self._selected_files: list[Path] = []
        self._current_preview: RenamePreview | None = None
        self._last_operation_id: int | None = None

        self.columnconfigure(0, weight=1)
        self.rowconfigure(3, weight=1)
        self._build_ui()

    def _build_ui(self) -> None:
        ttk.Label(self, text="Batch File Renamer", style="Heading.TLabel").grid(
            row=0, column=0, sticky="w"
        )
        ttk.Label(
            self,
            text="Preview prefixes, suffixes, text replacements, and sequential patterns before renaming.",
            style="Subheading.TLabel",
        ).grid(row=1, column=0, sticky="w", pady=(4, 14))

        controls = ttk.Frame(self, style="Card.TFrame", padding=16)
        controls.grid(row=2, column=0, sticky="ew", pady=(0, 14))
        for col in (1, 3):
            controls.columnconfigure(col, weight=1)

        # File selection row
        file_row = ttk.Frame(controls, style="Card.TFrame")
        file_row.grid(row=0, column=0, columnspan=4, sticky="ew", pady=(0, 10))
        ttk.Button(
            file_row,
            text="Select Files...",
            style="Secondary.TButton",
            command=self._select_files,
        ).pack(side="left", padx=(0, 8))
        ttk.Button(
            file_row,
            text="Clear",
            style="Secondary.TButton",
            command=self._clear_files,
        ).pack(side="left", padx=(0, 12))
        self.file_count_var = tk.StringVar(value="0 file(s) selected")
        ttk.Label(file_row, textvariable=self.file_count_var, style="CardMuted.TLabel").pack(
            side="left"
        )

        # Rule fields
        self.prefix_var = tk.StringVar()
        self.suffix_var = tk.StringVar()
        self.find_var = tk.StringVar()
        self.replace_var = tk.StringVar()
        self.remove_var = tk.StringVar()
        self.pattern_var = tk.StringVar()
        self.use_num_var = tk.BooleanVar(value=False)
        self.start_num_var = tk.IntVar(value=1)
        self.zero_pad_var = tk.IntVar(value=3)
        self.preserve_ext_var = tk.BooleanVar(value=True)

        fields = [
            ("Prefix:", self.prefix_var, 1, 0),
            ("Suffix:", self.suffix_var, 1, 2),
            ("Find Text:", self.find_var, 2, 0),
            ("Replace With:", self.replace_var, 2, 2),
            ("Remove Text:", self.remove_var, 3, 0),
            ("Pattern ({name}, {num}):", self.pattern_var, 3, 2),
        ]
        for label, var, r, c in fields:
            ttk.Label(controls, text=label, style="Card.TLabel").grid(
                row=r, column=c, sticky="w", padx=(0, 8), pady=4
            )
            ttk.Entry(controls, textvariable=var).grid(
                row=r, column=c + 1, sticky="ew", padx=(0, 14), pady=4
            )

        opts = ttk.Frame(controls, style="Card.TFrame")
        opts.grid(row=4, column=0, columnspan=4, sticky="w", pady=(8, 0))
        ttk.Checkbutton(opts, text="Sequential numbering", variable=self.use_num_var).pack(
            side="left", padx=(0, 12)
        )
        ttk.Label(opts, text="Start:", style="Card.TLabel").pack(side="left")
        ttk.Spinbox(opts, from_=0, to=99999, textvariable=self.start_num_var, width=5).pack(
            side="left", padx=(4, 12)
        )
        ttk.Label(opts, text="Pad:", style="Card.TLabel").pack(side="left")
        ttk.Spinbox(opts, from_=1, to=6, textvariable=self.zero_pad_var, width=4).pack(
            side="left", padx=(4, 12)
        )
        ttk.Checkbutton(opts, text="Preserve extension", variable=self.preserve_ext_var).pack(
            side="left"
        )

        # Action bar
        btns = ttk.Frame(controls, style="Card.TFrame")
        btns.grid(row=5, column=0, columnspan=4, sticky="w", pady=(12, 0))
        self.preview_btn = ttk.Button(
            btns,
            text="Preview Rename",
            style="Primary.TButton",
            command=self._preview_rename,
        )
        self.preview_btn.pack(side="left", padx=(0, 8))

        self.execute_btn = ttk.Button(
            btns,
            text="Rename Files",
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

        # Preview table
        table_card = ttk.Frame(self, style="Card.TFrame", padding=12)
        table_card.grid(row=3, column=0, sticky="nsew")
        table_card.columnconfigure(0, weight=1)
        table_card.rowconfigure(1, weight=1)

        self.summary_var = tk.StringVar(value="Select files and click 'Preview Rename'.")
        ttk.Label(table_card, textvariable=self.summary_var, style="CardTitle.TLabel").grid(
            row=0, column=0, sticky="w", pady=(0, 8)
        )

        self.tree = ttk.Treeview(
            table_card,
            columns=("original", "new", "status"),
            show="headings",
        )
        for col, heading, width in [
            ("original", "Original Filename", 260),
            ("new", "New Filename", 260),
            ("status", "Status / Conflict", 260),
        ]:
            self.tree.heading(col, text=heading)
            self.tree.column(col, width=width, anchor="w")
        self.tree.grid(row=1, column=0, sticky="nsew")

    def _select_files(self) -> None:
        chosen = filedialog.askopenfilenames(parent=self, title="Select Files to Rename")
        if chosen:
            self._selected_files = [Path(p) for p in chosen]
            self.file_count_var.set(f"{len(self._selected_files)} file(s) selected")
            self._current_preview = None
            self.execute_btn.configure(state="disabled")

    def _clear_files(self) -> None:
        self._selected_files = []
        self._current_preview = None
        self.file_count_var.set("0 file(s) selected")
        self.execute_btn.configure(state="disabled")
        for row in self.tree.get_children():
            self.tree.delete(row)
        self.summary_var.set("Select files and click 'Preview Rename'.")

    def _build_rule(self) -> RenameRule:
        return RenameRule(
            prefix=self.prefix_var.get(),
            suffix=self.suffix_var.get(),
            find_text=self.find_var.get(),
            replace_text=self.replace_var.get(),
            remove_text=self.remove_var.get(),
            pattern=self.pattern_var.get(),
            use_numbering=self.use_num_var.get(),
            start_number=int(self.start_num_var.get()),
            zero_pad=int(self.zero_pad_var.get()),
            preserve_extension=self.preserve_ext_var.get(),
        )

    def _preview_rename(self) -> None:
        if not self._selected_files:
            show_warning("No Files", "Please select one or more files first.", parent=self)
            return

        preview = self.renamer.preview(self._selected_files, self._build_rule())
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
            f"Preview: {actionable} file(s) to rename | Conflicts: {len(preview.conflicts)} | Skipped: {len(preview.skipped)}"
        )
        can_run = actionable > 0 and len(preview.conflicts) == 0
        self.execute_btn.configure(state="normal" if can_run else "disabled")

    def _confirm_and_execute(self) -> None:
        if not self._current_preview or self._current_preview.conflicts:
            return
        actionable = [
            it for it in self._current_preview.items if it.source_path != it.dest_path
        ]
        if not actionable:
            return
        if not ask_confirmation(
            "Confirm Batch Rename",
            f"Rename {len(actionable)} file(s)?",
            parent=self,
        ):
            return

        preview = self._current_preview
        self.execute_btn.configure(state="disabled")

        def _worker(ctx: TaskContext) -> RenameResult:
            return self.renamer.execute(preview, self.app.history, task_ctx=ctx)

        tid = self.app.task_manager.submit("batch_renamer_execute", _worker)
        self._register_task_callback(tid, self._on_execute_event)

    def _on_execute_event(self, event: TaskEvent) -> None:
        if not self.winfo_exists():
            return
        if event.event_type in {"failed", "cancelled"}:
            self._on_activity_updated()
            return
        if event.event_type != "completed":
            return

        result: RenameResult = event.payload["result"]
        self._last_operation_id = result.operation_id
        self._current_preview = None
        self.undo_btn.configure(state="normal" if result.renamed_count > 0 else "disabled")
        self._on_activity_updated()

        msg = f"Operation #{result.operation_id} ({result.status}): Renamed {result.renamed_count}, Failed {result.failed_count}."
        self.summary_var.set(msg)
        show_info("Batch Rename Complete", msg, parent=self)

    def _undo_last_run(self) -> None:
        if self._last_operation_id is None:
            return
        if not ask_confirmation(
            "Confirm Undo",
            f"Revert Operation #{self._last_operation_id} and restore original filenames?",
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
                show_info("Undo Complete", f"Restored {res['reverted']} filename(s).", parent=self)
                self.undo_btn.configure(state="disabled")
        except AutomationSuiteError as exc:
            show_error("Undo Blocked", str(exc), parent=self)
