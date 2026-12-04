"""Module 3 GUI view: Duplicate File Finder."""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk
from typing import TYPE_CHECKING, Callable

from automation_suite.automation.duplicate_finder import (
    DeletionResult,
    DuplicateFinder,
    DuplicateScanResult,
)
from automation_suite.core.exceptions import AutomationSuiteError
from automation_suite.gui.dialogs import ask_confirmation, show_error, show_info, show_warning

if TYPE_CHECKING:
    from automation_suite.app import AutomationApp
    from automation_suite.core.task_manager import TaskContext, TaskEvent


def _format_bytes(num_bytes: int) -> str:
    value = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024.0 or unit == "TB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024.0
    return f"{num_bytes} B"


class DuplicateFinderView(ttk.Frame):
    """GUI screen for scanning duplicate files, exporting reports, and safe deletion."""

    def __init__(
        self,
        parent: tk.Misc,
        app: AutomationApp,
        register_task_callback: Callable[[str, Callable[[TaskEvent], None]], None],
        on_activity_updated: Callable[[], None],
    ) -> None:
        super().__init__(parent, style="App.TFrame", padding=24)
        self.app = app
        self.finder = DuplicateFinder()
        self._register_task_callback = register_task_callback
        self._on_activity_updated = on_activity_updated

        self._scan_result: DuplicateScanResult | None = None
        self._selected_paths: set[Path] = set()
        self._row_to_path: dict[str, Path] = {}
        self._row_to_group_sha: dict[str, str] = {}
        self._row_to_size: dict[str, int] = {}

        self.columnconfigure(0, weight=1)
        self.rowconfigure(3, weight=1)
        self._build_ui()

    def _build_ui(self) -> None:
        ttk.Label(self, text="Duplicate File Finder", style="Heading.TLabel").grid(
            row=0, column=0, sticky="w"
        )
        ttk.Label(
            self,
            text="Scan folders with size prefiltering and SHA-256 hashing. Deletion requires manual selection and keeps at least one verified copy.",
            style="Subheading.TLabel",
            wraplength=760,
        ).grid(row=1, column=0, sticky="w", pady=(4, 14))

        controls = ttk.Frame(self, style="Card.TFrame", padding=16)
        controls.grid(row=2, column=0, sticky="ew", pady=(0, 14))
        controls.columnconfigure(1, weight=1)

        ttk.Label(controls, text="Target Folder:", style="Card.TLabel").grid(
            row=0, column=0, sticky="w", padx=(0, 10)
        )
        self.dir_var = tk.StringVar()
        self.dir_entry = ttk.Entry(controls, textvariable=self.dir_var)
        self.dir_entry.grid(row=0, column=1, sticky="ew", padx=(0, 8))
        ttk.Button(
            controls,
            text="Browse...",
            style="Secondary.TButton",
            command=self._browse_dir,
        ).grid(row=0, column=2, sticky="e")

        opts = ttk.Frame(controls, style="Card.TFrame")
        opts.grid(row=1, column=0, columnspan=3, sticky="w", pady=(10, 0))
        self.recursive_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(opts, text="Scan subfolders recursively", variable=self.recursive_var).pack(
            side="left", padx=(0, 16)
        )
        self.include_empty_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(opts, text="Include empty (0-byte) files", variable=self.include_empty_var).pack(
            side="left"
        )

        btns = ttk.Frame(controls, style="Card.TFrame")
        btns.grid(row=2, column=0, columnspan=3, sticky="w", pady=(12, 0))

        self.scan_btn = ttk.Button(
            btns,
            text="Scan for Duplicates",
            style="Primary.TButton",
            command=self._start_scan,
        )
        self.scan_btn.pack(side="left", padx=(0, 8))

        self.toggle_btn = ttk.Button(
            btns,
            text="Toggle Selected Row",
            style="Secondary.TButton",
            command=self._toggle_highlighted_row,
            state="disabled",
        )
        self.toggle_btn.pack(side="left", padx=(0, 8))

        self.export_csv_btn = ttk.Button(
            btns,
            text="Export CSV",
            style="Secondary.TButton",
            command=lambda: self._export_report("csv"),
            state="disabled",
        )
        self.export_csv_btn.pack(side="left", padx=(0, 8))

        self.export_json_btn = ttk.Button(
            btns,
            text="Export JSON",
            style="Secondary.TButton",
            command=lambda: self._export_report("json"),
            state="disabled",
        )
        self.export_json_btn.pack(side="left", padx=(0, 8))

        self.delete_btn = ttk.Button(
            btns,
            text="Delete Selected",
            style="Primary.TButton",
            command=self._confirm_and_delete,
            state="disabled",
        )
        self.delete_btn.pack(side="left")

        # Results card
        table_card = ttk.Frame(self, style="Card.TFrame", padding=12)
        table_card.grid(row=3, column=0, sticky="nsew")
        table_card.columnconfigure(0, weight=1)
        table_card.rowconfigure(1, weight=1)

        self.summary_var = tk.StringVar(value="Select a folder and click 'Scan for Duplicates'.")
        ttk.Label(table_card, textvariable=self.summary_var, style="CardTitle.TLabel").grid(
            row=0, column=0, sticky="w", pady=(0, 8)
        )

        cols = ("selected", "path", "size", "hash")
        self.tree = ttk.Treeview(table_card, columns=cols, show="headings")
        for col, heading, width in [
            ("selected", "Delete?", 75),
            ("path", "File Path", 460),
            ("size", "Size", 95),
            ("hash", "SHA-256 (prefix)", 160),
        ]:
            self.tree.heading(col, text=heading)
            self.tree.column(col, width=width, anchor="w")
        self.tree.grid(row=1, column=0, sticky="nsew")
        self.tree.bind("<Double-1>", lambda _e: self._toggle_highlighted_row())

        scrollbar = ttk.Scrollbar(table_card, orient="vertical", command=self.tree.yview)
        scrollbar.grid(row=1, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=scrollbar.set)

    def _browse_dir(self) -> None:
        chosen = filedialog.askdirectory(parent=self, title="Select Folder to Scan for Duplicates")
        if chosen:
            self.dir_var.set(chosen)

    def _start_scan(self) -> None:
        raw_dir = self.dir_var.get().strip()
        if not raw_dir:
            show_warning("Missing Folder", "Please select a folder to scan.", parent=self)
            return

        root_path = Path(raw_dir)
        recursive = self.recursive_var.get()
        include_empty = self.include_empty_var.get()

        self.scan_btn.configure(state="disabled")
        self.delete_btn.configure(state="disabled")
        self.summary_var.set("Scanning files and computing SHA-256 hashes...")

        def _worker(ctx: TaskContext) -> DuplicateScanResult:
            return self.finder.scan(
                root_path,
                recursive=recursive,
                include_empty=include_empty,
                task_ctx=ctx,
            )

        tid = self.app.task_manager.submit("duplicate_finder_scan", _worker)
        self._register_task_callback(tid, self._on_scan_event)

    def _on_scan_event(self, event: TaskEvent) -> None:
        if not self.winfo_exists():
            return
        if event.event_type in {"failed", "cancelled"}:
            self.scan_btn.configure(state="normal")
            self.summary_var.set("Scan cancelled." if event.event_type == "cancelled" else "Scan failed.")
            return
        if event.event_type != "completed":
            return

        self.scan_btn.configure(state="normal")
        result: DuplicateScanResult = event.payload["result"]
        self._scan_result = result
        self._selected_paths.clear()
        self._populate_tree()

    def _populate_tree(self) -> None:
        for row in self.tree.get_children():
            self.tree.delete(row)
        self._row_to_path.clear()
        self._row_to_group_sha.clear()
        self._row_to_size.clear()

        if self._scan_result is None:
            return

        for idx, group in enumerate(self._scan_result.groups, start=1):
            for entry in group.files:
                mark = "[x]" if entry.path in self._selected_paths else "[ ]"
                row_id = self.tree.insert(
                    "",
                    "end",
                    values=(
                        mark,
                        f"[Group {idx}] {entry.path}",
                        _format_bytes(entry.size),
                        group.sha256[:16],
                    ),
                )
                self._row_to_path[row_id] = entry.path
                self._row_to_group_sha[row_id] = group.sha256
                self._row_to_size[row_id] = entry.size

        has_groups = bool(self._scan_result.groups)
        self.toggle_btn.configure(state="normal" if has_groups else "disabled")
        self.export_csv_btn.configure(state="normal" if has_groups else "disabled")
        self.export_json_btn.configure(state="normal" if has_groups else "disabled")
        self._refresh_summary()

    def _toggle_highlighted_row(self) -> None:
        if self._scan_result is None:
            return
        for row_id in self.tree.selection():
            path = self._row_to_path.get(row_id)
            sha = self._row_to_group_sha.get(row_id)
            if path is None or sha is None:
                continue
            if path in self._selected_paths:
                self._selected_paths.remove(path)
            else:
                group = next((g for g in self._scan_result.groups if g.sha256 == sha), None)
                if group is not None:
                    unselected = [f for f in group.files if f.path not in self._selected_paths and f.path != path]
                    if not unselected:
                        show_warning(
                            "Keeper Required",
                            "At least one copy in every duplicate group must remain unselected.",
                            parent=self,
                        )
                        continue
                self._selected_paths.add(path)

            mark = "[x]" if path in self._selected_paths else "[ ]"
            vals = list(self.tree.item(row_id, "values"))
            vals[0] = mark
            self.tree.item(row_id, values=vals)
        self._refresh_summary()

    def _refresh_summary(self) -> None:
        if self._scan_result is None:
            return
        r = self._scan_result
        est_freed = sum(
            self._row_to_size[rid]
            for rid, p in self._row_to_path.items()
            if p in self._selected_paths
        )
        self.summary_var.set(
            f"Scanned {r.total_files_scanned} file(s) | Groups: {len(r.groups)} | "
            f"Duplicate copies: {r.total_duplicate_files} ({_format_bytes(r.total_wasted_bytes)}) | "
            f"Selected: {len(self._selected_paths)} ({_format_bytes(est_freed)})"
        )
        self.delete_btn.configure(state="normal" if self._selected_paths else "disabled")

    def _export_report(self, fmt: str) -> None:
        if self._scan_result is None:
            return
        ext = f".{fmt}"
        chosen = filedialog.asksaveasfilename(
            parent=self,
            title=f"Export Duplicate Report ({fmt.upper()})",
            defaultextension=ext,
            filetypes=[(fmt.upper(), f"*{ext}")],
        )
        if not chosen:
            return
        try:
            out = self.finder.export_report(self._scan_result, Path(chosen), fmt=fmt)
            show_info("Export Complete", f"Report saved to:\n{out}", parent=self)
        except (AutomationSuiteError, OSError) as exc:
            show_error("Export Failed", str(exc), parent=self)

    def _confirm_and_delete(self) -> None:
        if self._scan_result is None or not self._selected_paths:
            return

        selected_list = sorted(self._selected_paths, key=lambda p: str(p))
        est_freed = sum(
            self._row_to_size[rid]
            for rid, p in self._row_to_path.items()
            if p in self._selected_paths
        )
        preview_lines = "\n".join(f"- {p}" for p in selected_list[:8])
        if len(selected_list) > 8:
            preview_lines += f"\n... and {len(selected_list) - 8} more file(s)"

        confirmed = ask_confirmation(
            "Confirm Permanent Deletion",
            f"PERMANENTLY DELETE {len(selected_list)} file(s) "
            f"(estimated space freed: {_format_bytes(est_freed)})?\n\n"
            f"{preview_lines}\n\n"
            "WARNING: Permanent deletion CANNOT be reversed via Undo Last Run.",
            parent=self,
        )
        if not confirmed:
            return

        scan_res = self._scan_result
        to_delete = set(self._selected_paths)
        self.scan_btn.configure(state="disabled")
        self.delete_btn.configure(state="disabled")

        def _worker(ctx: TaskContext) -> DeletionResult:
            return self.finder.delete_selected(
                scan_res,
                to_delete,
                self.app.history,
                task_ctx=ctx,
            )

        tid = self.app.task_manager.submit("duplicate_finder_delete", _worker)
        self._register_task_callback(tid, self._on_delete_event)

    def _on_delete_event(self, event: TaskEvent) -> None:
        if not self.winfo_exists():
            return
        if event.event_type in {"failed", "cancelled"}:
            self.scan_btn.configure(state="normal")
            self._on_activity_updated()
            return
        if event.event_type != "completed":
            return

        self.scan_btn.configure(state="normal")
        res: DeletionResult = event.payload["result"]
        self._selected_paths.clear()
        self._on_activity_updated()

        msg = (
            f"Operation #{res.operation_id} ({res.status}): "
            f"Deleted {res.deleted_count}, Blocked {res.blocked_count}, Failed {res.failed_count} "
            f"({ _format_bytes(res.freed_bytes) } freed)."
        )
        self.summary_var.set(msg)
        if res.blocked_count or res.failed_count:
            show_warning("Duplicate Deletion Summary", msg, parent=self)
        else:
            show_info("Duplicate Deletion Complete", msg, parent=self)
