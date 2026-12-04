"""Module 6 GUI view: CSV and Text File Processor."""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk
from typing import TYPE_CHECKING, Callable

from automation_suite.automation.csv_text_processor import (
    CsvTextProcessor,
    ExportResult,
    FileInspection,
    ProcessedPreview,
    ProcessingOptions,
)
from automation_suite.core.exceptions import AutomationSuiteError
from automation_suite.gui.dialogs import ask_confirmation, show_error, show_info, show_warning

if TYPE_CHECKING:
    from automation_suite.app import AutomationApp
    from automation_suite.core.task_manager import TaskContext, TaskEvent


class CsvTextProcessorView(ttk.Frame):
    """GUI screen for inspecting, filtering, deduplicating, and exporting CSV/TXT files."""

    def __init__(
        self,
        parent: tk.Misc,
        app: AutomationApp,
        register_task_callback: Callable[[str, Callable[[TaskEvent], None]], None],
        on_activity_updated: Callable[[], None],
    ) -> None:
        super().__init__(parent, style="App.TFrame", padding=24)
        self.app = app
        self.processor = CsvTextProcessor()
        self._register_task_callback = register_task_callback
        self._on_activity_updated = on_activity_updated

        self._last_preview: ProcessedPreview | None = None

        self.columnconfigure(0, weight=1)
        self.rowconfigure(3, weight=1)
        self._build_ui()

    def _build_ui(self) -> None:
        ttk.Label(self, text="CSV & Text File Processor", style="Heading.TLabel").grid(
            row=0, column=0, sticky="w"
        )
        ttk.Label(
            self,
            text="Inspect, filter, deduplicate, and export CSV or text files to a new file without altering originals.",
            style="Subheading.TLabel",
        ).grid(row=1, column=0, sticky="w", pady=(4, 14))

        controls = ttk.Frame(self, style="Card.TFrame", padding=16)
        controls.grid(row=2, column=0, sticky="ew", pady=(0, 12))
        controls.columnconfigure(1, weight=1)
        controls.columnconfigure(3, weight=1)

        self.file_var = tk.StringVar()
        self.mode_var = tk.StringVar(value="csv")
        self.delim_var = tk.StringVar(value=",")
        self.encoding_var = tk.StringVar(value="auto")
        self.search_var = tk.StringVar()
        self.replace_var = tk.StringVar()
        self.use_replace_var = tk.BooleanVar(value=False)
        self.columns_var = tk.StringVar()
        self.remove_empty_var = tk.BooleanVar(value=True)
        self.remove_dup_var = tk.BooleanVar(value=False)
        self.strip_ws_var = tk.BooleanVar(value=False)

        ttk.Label(controls, text="Input File:", style="Card.TLabel").grid(
            row=0, column=0, sticky="w", padx=(0, 8), pady=4
        )
        ttk.Entry(controls, textvariable=self.file_var).grid(
            row=0, column=1, columnspan=2, sticky="ew", padx=(0, 8), pady=4
        )
        ttk.Button(
            controls,
            text="Browse File...",
            style="Secondary.TButton",
            command=self._pick_file,
        ).grid(row=0, column=3, sticky="e", pady=4)

        ttk.Label(controls, text="Mode / Delim:", style="Card.TLabel").grid(
            row=1, column=0, sticky="w", padx=(0, 8), pady=4
        )
        mode_box = ttk.Frame(controls, style="Card.TFrame")
        mode_box.grid(row=1, column=1, sticky="w", pady=4)
        ttk.Combobox(
            mode_box,
            textvariable=self.mode_var,
            values=("csv", "text"),
            width=7,
            state="readonly",
        ).pack(side="left", padx=(0, 8))
        ttk.Entry(mode_box, textvariable=self.delim_var, width=4).pack(side="left")

        ttk.Label(controls, text="Encoding:", style="Card.TLabel").grid(
            row=1, column=2, sticky="w", padx=(0, 8), pady=4
        )
        ttk.Combobox(
            controls,
            textvariable=self.encoding_var,
            values=("auto", "utf-8", "utf-8-sig", "cp1252", "latin-1"),
            state="readonly",
        ).grid(row=1, column=3, sticky="ew", pady=4)

        ttk.Label(controls, text="Search / Filter:", style="Card.TLabel").grid(
            row=2, column=0, sticky="w", padx=(0, 8), pady=4
        )
        ttk.Entry(controls, textvariable=self.search_var).grid(
            row=2, column=1, sticky="ew", padx=(0, 12), pady=4
        )
        ttk.Checkbutton(
            controls,
            text="Replace with:",
            variable=self.use_replace_var,
        ).grid(row=2, column=2, sticky="w", padx=(0, 8), pady=4)
        ttk.Entry(controls, textvariable=self.replace_var).grid(
            row=2, column=3, sticky="ew", pady=4
        )

        ttk.Label(controls, text="Columns (optional):", style="Card.TLabel").grid(
            row=3, column=0, sticky="w", padx=(0, 8), pady=4
        )
        ttk.Entry(controls, textvariable=self.columns_var).grid(
            row=3, column=1, sticky="ew", padx=(0, 12), pady=4
        )

        checks = ttk.Frame(controls, style="Card.TFrame")
        checks.grid(row=3, column=2, columnspan=2, sticky="w", pady=4)
        ttk.Checkbutton(checks, text="Remove empty rows", variable=self.remove_empty_var).pack(
            side="left", padx=(0, 10)
        )
        ttk.Checkbutton(checks, text="Remove duplicates", variable=self.remove_dup_var).pack(
            side="left", padx=(0, 10)
        )
        ttk.Checkbutton(checks, text="Strip whitespace", variable=self.strip_ws_var).pack(side="left")

        btns = ttk.Frame(controls, style="Card.TFrame")
        btns.grid(row=4, column=0, columnspan=4, sticky="w", pady=(10, 0))
        self.preview_btn = ttk.Button(
            btns,
            text="Inspect & Preview",
            style="Primary.TButton",
            command=self._start_preview,
        )
        self.preview_btn.pack(side="left", padx=(0, 8))

        self.export_btn = ttk.Button(
            btns,
            text="Export Processed Copy...",
            style="Primary.TButton",
            command=self._confirm_and_export,
            state="disabled",
        )
        self.export_btn.pack(side="left")

        table_card = ttk.Frame(self, style="Card.TFrame", padding=12)
        table_card.grid(row=3, column=0, sticky="nsew")
        table_card.columnconfigure(0, weight=1)
        table_card.rowconfigure(1, weight=1)

        self.summary_var = tk.StringVar(value="Select a CSV or TXT file and click Inspect & Preview.")
        ttk.Label(table_card, textvariable=self.summary_var, style="CardTitle.TLabel").grid(
            row=0, column=0, sticky="w", pady=(0, 8)
        )

        self.tree = ttk.Treeview(table_card, show="headings")
        self.tree.grid(row=1, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(table_card, orient="vertical", command=self.tree.yview)
        scrollbar.grid(row=1, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=scrollbar.set)

    def _pick_file(self) -> None:
        chosen = filedialog.askopenfilename(
            parent=self,
            title="Select CSV or Text File",
            filetypes=[("CSV / Text Files", "*.csv *.txt *.tsv *.log"), ("All Files", "*.*")],
        )
        if chosen:
            self.file_var.set(chosen)
            ext = Path(chosen).suffix.lower()
            self.mode_var.set("csv" if ext == ".csv" else "text")
            self._last_preview = None
            self.export_btn.configure(state="disabled")

    def _build_options(self) -> ProcessingOptions:
        enc_val = self.encoding_var.get()
        cols = [c.strip() for c in self.columns_var.get().split(",") if c.strip()]
        return ProcessingOptions(
            mode=self.mode_var.get(),
            delimiter=self.delim_var.get() or ",",
            remove_empty_rows=self.remove_empty_var.get(),
            remove_duplicates=self.remove_dup_var.get(),
            strip_whitespace=self.strip_ws_var.get(),
            search_query=self.search_var.get(),
            replace_text=self.replace_var.get() if self.use_replace_var.get() else None,
            selected_columns=cols or None,
            encoding=None if enc_val == "auto" else enc_val,
        )

    def _start_preview(self) -> None:
        raw = self.file_var.get().strip()
        if not raw:
            show_warning("No File", "Select an input CSV or TXT file first.", parent=self)
            return

        src = Path(raw)
        opts = self._build_options()
        self.preview_btn.configure(state="disabled")
        self.export_btn.configure(state="disabled")
        self.summary_var.set("Inspecting and previewing file...")

        def _worker(ctx: TaskContext) -> tuple[FileInspection, ProcessedPreview]:
            info = self.processor.inspect_file(
                src,
                mode=opts.mode,
                delimiter=opts.delimiter,
                encoding=opts.encoding,
            )
            prev = self.processor.preview_processing(src, opts, task_ctx=ctx)
            return info, prev

        tid = self.app.task_manager.submit("csv_processor_preview", _worker)
        self._register_task_callback(tid, self._on_preview_event)

    def _on_preview_event(self, event: TaskEvent) -> None:
        if not self.winfo_exists():
            return
        if event.event_type in {"failed", "cancelled"}:
            self.preview_btn.configure(state="normal")
            self.summary_var.set("Preview failed or cancelled.")
            return
        if event.event_type != "completed":
            return

        self.preview_btn.configure(state="normal")
        info, prev = event.payload["result"]
        self._last_preview = prev

        for row in self.tree.get_children():
            self.tree.delete(row)

        headers = prev.headers or [f"Col {i + 1}" for i in range(max(1, info.column_count))]
        col_ids = [f"c{i}" for i in range(len(headers))]
        self.tree.configure(columns=col_ids)
        for cid, title in zip(col_ids, headers):
            self.tree.heading(cid, text=title)
            self.tree.column(cid, width=max(110, 760 // max(1, len(headers))), anchor="w")

        for row in prev.preview_rows:
            padded = row + [""] * max(0, len(headers) - len(row))
            self.tree.insert("", "end", values=padded[: len(headers)])

        self.summary_var.set(
            f"Encoding: {info.encoding_used} | Input rows: {info.total_rows} "
            f"(Cols: {info.column_count}, Empty: {info.empty_row_count}, Dups: {info.duplicate_row_count}) | "
            f"Output rows: {prev.output_row_count}"
        )
        self.export_btn.configure(state="normal")

    def _confirm_and_export(self) -> None:
        if self._last_preview is None:
            return
        src = self._last_preview.source_path
        ext = ".csv" if self._last_preview.mode == "csv" else ".txt"
        chosen = filedialog.asksaveasfilename(
            parent=self,
            title="Export Processed Copy",
            defaultextension=ext,
            initialfile=f"{src.stem}_processed{ext}",
            filetypes=[("Output File", f"*{ext}"), ("All Files", "*.*")],
        )
        if not chosen:
            return

        out_path = Path(chosen)
        if not ask_confirmation(
            "Confirm Export",
            f"Write {self._last_preview.output_row_count} processed row(s) to:\n{out_path}\n\n"
            f"(Original file '{src.name}' will remain untouched.)",
            parent=self,
        ):
            return

        opts = self._build_options()
        self.export_btn.configure(state="disabled")

        def _worker(ctx: TaskContext) -> ExportResult:
            return self.processor.export_processed(
                src,
                out_path,
                opts,
                self.app.history,
                allow_rename_on_collision=False,
                task_ctx=ctx,
            )

        tid = self.app.task_manager.submit("csv_processor_export", _worker)
        self._register_task_callback(tid, self._on_export_event)

    def _on_export_event(self, event: TaskEvent) -> None:
        if not self.winfo_exists():
            return
        if event.event_type in {"failed", "cancelled"}:
            self.export_btn.configure(state="normal")
            self._on_activity_updated()
            return
        if event.event_type != "completed":
            return

        self.export_btn.configure(state="normal")
        res: ExportResult = event.payload["result"]
        self._on_activity_updated()
        msg = (
            f"Operation #{res.operation_id} ({res.status}): "
            f"Wrote {res.rows_written} row(s) to {res.output_path.name}."
        )
        self.summary_var.set(msg)
        show_info("Export Complete", msg, parent=self)
