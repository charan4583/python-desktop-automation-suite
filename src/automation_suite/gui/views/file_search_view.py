"""Module 7 GUI view: Folder and File Search Utility."""

from __future__ import annotations

import tkinter as tk
from datetime import datetime, timezone
from pathlib import Path
from tkinter import filedialog, ttk
from typing import TYPE_CHECKING, Callable

from automation_suite.automation.file_search import (
    FileSearcher,
    FileSearchResult,
    SearchCriteria,
    reveal_in_file_manager,
)
from automation_suite.core.exceptions import AutomationSuiteError
from automation_suite.gui.dialogs import show_error, show_info, show_warning

if TYPE_CHECKING:
    from automation_suite.app import AutomationApp
    from automation_suite.core.task_manager import TaskContext, TaskEvent


def _format_bytes(num_bytes: int) -> str:
    value = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024.0 or unit == "GB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024.0
    return f"{num_bytes} B"


class FileSearchView(ttk.Frame):
    """GUI screen for searching files by name, extension, size, date, and text content."""

    def __init__(
        self,
        parent: tk.Misc,
        app: AutomationApp,
        register_task_callback: Callable[[str, Callable[[TaskEvent], None]], None],
    ) -> None:
        super().__init__(parent, style="App.TFrame", padding=24)
        self.app = app
        self.searcher = FileSearcher()
        self._register_task_callback = register_task_callback

        self._last_result: FileSearchResult | None = None
        self._row_to_path: dict[str, Path] = {}

        self.columnconfigure(0, weight=1)
        self.rowconfigure(3, weight=1)
        self._build_ui()

    def _build_ui(self) -> None:
        ttk.Label(self, text="Folder & File Search", style="Heading.TLabel").grid(
            row=0, column=0, sticky="w"
        )
        ttk.Label(
            self,
            text="Search safely inside a root folder by filename, extension, size, modified date, or text content.",
            style="Subheading.TLabel",
        ).grid(row=1, column=0, sticky="w", pady=(4, 14))

        controls = ttk.Frame(self, style="Card.TFrame", padding=16)
        controls.grid(row=2, column=0, sticky="ew", pady=(0, 12))
        controls.columnconfigure(1, weight=1)
        controls.columnconfigure(3, weight=1)

        self.dir_var = tk.StringVar()
        self.name_var = tk.StringVar()
        self.ext_var = tk.StringVar()
        self.content_var = tk.StringVar()
        self.min_size_var = tk.StringVar()
        self.max_size_var = tk.StringVar()
        self.after_date_var = tk.StringVar()
        self.before_date_var = tk.StringVar()
        self.recursive_var = tk.BooleanVar(value=True)
        self.case_var = tk.BooleanVar(value=False)

        ttk.Label(controls, text="Root Folder:", style="Card.TLabel").grid(
            row=0, column=0, sticky="w", padx=(0, 8), pady=4
        )
        ttk.Entry(controls, textvariable=self.dir_var).grid(
            row=0, column=1, columnspan=2, sticky="ew", padx=(0, 8), pady=4
        )
        ttk.Button(
            controls,
            text="Browse...",
            style="Secondary.TButton",
            command=self._pick_dir,
        ).grid(row=0, column=3, sticky="e", pady=4)

        ttk.Label(controls, text="Filename Contains:", style="Card.TLabel").grid(
            row=1, column=0, sticky="w", padx=(0, 8), pady=4
        )
        ttk.Entry(controls, textvariable=self.name_var).grid(
            row=1, column=1, sticky="ew", padx=(0, 12), pady=4
        )
        ttk.Label(controls, text="Extensions (.py, .txt):", style="Card.TLabel").grid(
            row=1, column=2, sticky="w", padx=(0, 8), pady=4
        )
        ttk.Entry(controls, textvariable=self.ext_var).grid(
            row=1, column=3, sticky="ew", pady=4
        )

        ttk.Label(controls, text="Min Size (bytes):", style="Card.TLabel").grid(
            row=2, column=0, sticky="w", padx=(0, 8), pady=4
        )
        ttk.Entry(controls, textvariable=self.min_size_var).grid(
            row=2, column=1, sticky="ew", padx=(0, 12), pady=4
        )
        ttk.Label(controls, text="Max Size (bytes):", style="Card.TLabel").grid(
            row=2, column=2, sticky="w", padx=(0, 8), pady=4
        )
        ttk.Entry(controls, textvariable=self.max_size_var).grid(
            row=2, column=3, sticky="ew", pady=4
        )

        ttk.Label(controls, text="Modified After (YYYY-MM-DD):", style="Card.TLabel").grid(
            row=3, column=0, sticky="w", padx=(0, 8), pady=4
        )
        ttk.Entry(controls, textvariable=self.after_date_var).grid(
            row=3, column=1, sticky="ew", padx=(0, 12), pady=4
        )
        ttk.Label(controls, text="Modified Before (YYYY-MM-DD):", style="Card.TLabel").grid(
            row=3, column=2, sticky="w", padx=(0, 8), pady=4
        )
        ttk.Entry(controls, textvariable=self.before_date_var).grid(
            row=3, column=3, sticky="ew", pady=4
        )

        ttk.Label(controls, text="Content Keyword (text):", style="Card.TLabel").grid(
            row=4, column=0, sticky="w", padx=(0, 8), pady=4
        )
        ttk.Entry(controls, textvariable=self.content_var).grid(
            row=4, column=1, sticky="ew", padx=(0, 12), pady=4
        )
        opts = ttk.Frame(controls, style="Card.TFrame")
        opts.grid(row=4, column=2, columnspan=2, sticky="w", pady=4)
        ttk.Checkbutton(opts, text="Recursive", variable=self.recursive_var).pack(
            side="left", padx=(0, 12)
        )
        ttk.Checkbutton(opts, text="Case-sensitive", variable=self.case_var).pack(side="left")

        btns = ttk.Frame(controls, style="Card.TFrame")
        btns.grid(row=5, column=0, columnspan=4, sticky="w", pady=(10, 0))

        self.search_btn = ttk.Button(
            btns,
            text="Search",
            style="Primary.TButton",
            command=self._start_search,
        )
        self.search_btn.pack(side="left", padx=(0, 8))

        self.open_folder_btn = ttk.Button(
            btns,
            text="Open Containing Folder",
            style="Secondary.TButton",
            command=self._open_selected_folder,
            state="disabled",
        )
        self.open_folder_btn.pack(side="left", padx=(0, 8))

        self.export_csv_btn = ttk.Button(
            btns,
            text="Export CSV",
            style="Secondary.TButton",
            command=lambda: self._export("csv"),
            state="disabled",
        )
        self.export_csv_btn.pack(side="left", padx=(0, 8))

        self.export_json_btn = ttk.Button(
            btns,
            text="Export JSON",
            style="Secondary.TButton",
            command=lambda: self._export("json"),
            state="disabled",
        )
        self.export_json_btn.pack(side="left")

        table_card = ttk.Frame(self, style="Card.TFrame", padding=12)
        table_card.grid(row=3, column=0, sticky="nsew")
        table_card.columnconfigure(0, weight=1)
        table_card.rowconfigure(1, weight=1)

        self.summary_var = tk.StringVar(value="Enter search criteria and click Search.")
        ttk.Label(table_card, textvariable=self.summary_var, style="CardTitle.TLabel").grid(
            row=0, column=0, sticky="w", pady=(0, 8)
        )

        cols = ("name", "ext", "size", "modified", "type", "path")
        self.tree = ttk.Treeview(table_card, columns=cols, show="headings")
        for col, heading, width in [
            ("name", "Name", 170),
            ("ext", "Ext", 65),
            ("size", "Size", 85),
            ("modified", "Modified (UTC)", 150),
            ("type", "Type", 100),
            ("path", "Full Path", 280),
        ]:
            self.tree.heading(col, text=heading)
            self.tree.column(col, width=width, anchor="w")
        self.tree.grid(row=1, column=0, sticky="nsew")
        self.tree.bind("<<TreeviewSelect>>", self._on_selection_change)

        scrollbar = ttk.Scrollbar(table_card, orient="vertical", command=self.tree.yview)
        scrollbar.grid(row=1, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=scrollbar.set)

    def _pick_dir(self) -> None:
        chosen = filedialog.askdirectory(parent=self, title="Select Root Folder to Search")
        if chosen:
            self.dir_var.set(chosen)

    def _build_criteria(self) -> SearchCriteria:
        raw_dir = self.dir_var.get().strip()
        if not raw_dir:
            raise ValueError("Please select a root folder.")

        min_s = int(self.min_size_var.get().strip()) if self.min_size_var.get().strip() else None
        max_s = int(self.max_size_var.get().strip()) if self.max_size_var.get().strip() else None

        after_dt = None
        if self.after_date_var.get().strip():
            after_dt = datetime.strptime(self.after_date_var.get().strip(), "%Y-%m-%d").replace(
                tzinfo=timezone.utc
            )

        before_dt = None
        if self.before_date_var.get().strip():
            before_dt = datetime.strptime(
                self.before_date_var.get().strip(), "%Y-%m-%d"
            ).replace(hour=23, minute=59, second=59, tzinfo=timezone.utc)

        exts = [e.strip() for e in self.ext_var.get().split(",") if e.strip()]
        return SearchCriteria(
            root_dir=Path(raw_dir),
            filename_query=self.name_var.get().strip(),
            case_sensitive=self.case_var.get(),
            extensions=exts,
            recursive=self.recursive_var.get(),
            min_size=min_s,
            max_size=max_s,
            modified_after=after_dt,
            modified_before=before_dt,
            content_keyword=self.content_var.get(),
        )

    def _start_search(self) -> None:
        try:
            criteria = self._build_criteria()
        except ValueError as exc:
            show_warning("Invalid Criteria", str(exc), parent=self)
            return

        self.search_btn.configure(state="disabled")
        self.open_folder_btn.configure(state="disabled")
        self.summary_var.set("Searching...")

        def _worker(ctx: TaskContext) -> FileSearchResult:
            return self.searcher.search(criteria, task_ctx=ctx)

        tid = self.app.task_manager.submit("file_search", _worker)
        self._register_task_callback(tid, self._on_search_event)

    def _on_search_event(self, event: TaskEvent) -> None:
        if not self.winfo_exists():
            return
        if event.event_type in {"failed", "cancelled"}:
            self.search_btn.configure(state="normal")
            self.summary_var.set(
                "Search cancelled." if event.event_type == "cancelled" else "Search failed."
            )
            return
        if event.event_type != "completed":
            return

        self.search_btn.configure(state="normal")
        res: FileSearchResult = event.payload["result"]
        self._last_result = res
        self._row_to_path.clear()
        for row in self.tree.get_children():
            self.tree.delete(row)

        for m in res.matches:
            rid = self.tree.insert(
                "",
                "end",
                values=(
                    m.name,
                    m.extension or "—",
                    _format_bytes(m.size),
                    m.modified_at.strftime("%Y-%m-%d %H:%M"),
                    m.file_type,
                    str(m.path),
                ),
            )
            self._row_to_path[rid] = m.path

        has_matches = bool(res.matches)
        self.export_csv_btn.configure(state="normal" if has_matches else "disabled")
        self.export_json_btn.configure(state="normal" if has_matches else "disabled")
        self.summary_var.set(
            f"Matches: {len(res.matches)} file(s) ({_format_bytes(res.total_size_bytes)}) | "
            f"Scanned: {res.scanned_count} | Skipped: {len(res.skipped)}"
        )

    def _on_selection_change(self, _event: tk.Event[tk.Misc]) -> None:
        has_sel = bool(self.tree.selection())
        self.open_folder_btn.configure(state="normal" if has_sel else "disabled")

    def _open_selected_folder(self) -> None:
        sel = self.tree.selection()
        if not sel:
            return
        target = self._row_to_path.get(sel[0])
        if target is None:
            return
        try:
            reveal_in_file_manager(target)
        except AutomationSuiteError as exc:
            show_error("Cannot Open Folder", str(exc), parent=self)

    def _export(self, fmt: str) -> None:
        if self._last_result is None:
            return
        ext = f".{fmt}"
        chosen = filedialog.asksaveasfilename(
            parent=self,
            title=f"Export Search Results ({fmt.upper()})",
            defaultextension=ext,
            filetypes=[(fmt.upper(), f"*{ext}")],
        )
        if not chosen:
            return
        try:
            out = self.searcher.export_results(self._last_result, Path(chosen), fmt=fmt)
            show_info("Export Complete", f"Search results saved to:\n{out}", parent=self)
        except (AutomationSuiteError, OSError) as exc:
            show_error("Export Failed", str(exc), parent=self)
