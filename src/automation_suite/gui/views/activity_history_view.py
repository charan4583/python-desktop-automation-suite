"""Module 8 GUI view: Automation Task Manager & Activity History."""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk
from typing import TYPE_CHECKING, Callable

from automation_suite.automation.activity_history import (
    ActivityHistoryService,
    ActivityRecord,
)
from automation_suite.core.exceptions import AutomationSuiteError
from automation_suite.gui.dialogs import ask_confirmation, show_error, show_info, show_warning
from automation_suite.storage.database import OperationStatus

if TYPE_CHECKING:
    from automation_suite.app import AutomationApp


class ActivityHistoryView(ttk.Frame):
    """GUI screen for inspecting, filtering, exporting, and safely rolling back operation history."""

    MODULES = (
        "All",
        "file_organizer",
        "batch_renamer",
        "duplicate_finder",
        "backup_restore",
        "extension_renamer",
        "csv_processor",
        "file_search",
    )
    STATUSES = (
        "All",
        OperationStatus.COMPLETED,
        OperationStatus.PARTIAL,
        OperationStatus.FAILED,
        OperationStatus.CANCELLED,
        OperationStatus.INTERRUPTED,
        OperationStatus.ROLLED_BACK,
        OperationStatus.ROLLBACK_PARTIAL,
        OperationStatus.IN_PROGRESS,
    )

    def __init__(
        self,
        parent: tk.Misc,
        app: AutomationApp,
        on_activity_updated: Callable[[], None],
    ) -> None:
        super().__init__(parent, style="App.TFrame", padding=24)
        self.app = app
        self.service = ActivityHistoryService(app.database, app.history)
        self._on_activity_updated = on_activity_updated
        self._records: list[ActivityRecord] = []

        self.columnconfigure(0, weight=1)
        self.rowconfigure(3, weight=1)
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        ttk.Label(self, text="Activity History & Task Manager", style="Heading.TLabel").grid(
            row=0, column=0, sticky="w"
        )
        ttk.Label(
            self,
            text="Review completed, failed, cancelled, and interrupted operations, inspect errors, or export logs.",
            style="Subheading.TLabel",
        ).grid(row=1, column=0, sticky="w", pady=(4, 12))

        # Filters & stats card
        controls = ttk.Frame(self, style="Card.TFrame", padding=14)
        controls.grid(row=2, column=0, sticky="ew", pady=(0, 12))
        controls.columnconfigure(1, weight=1)
        controls.columnconfigure(3, weight=1)

        self.module_var = tk.StringVar(value="All")
        self.status_var = tk.StringVar(value="All")
        self.from_var = tk.StringVar()
        self.to_var = tk.StringVar()
        self.search_var = tk.StringVar()

        ttk.Label(controls, text="Module:", style="Card.TLabel").grid(
            row=0, column=0, sticky="w", padx=(0, 8), pady=3
        )
        ttk.Combobox(
            controls,
            textvariable=self.module_var,
            values=self.MODULES,
            state="readonly",
        ).grid(row=0, column=1, sticky="ew", padx=(0, 12), pady=3)

        ttk.Label(controls, text="Status:", style="Card.TLabel").grid(
            row=0, column=2, sticky="w", padx=(0, 8), pady=3
        )
        ttk.Combobox(
            controls,
            textvariable=self.status_var,
            values=self.STATUSES,
            state="readonly",
        ).grid(row=0, column=3, sticky="ew", pady=3)

        ttk.Label(controls, text="From (YYYY-MM-DD):", style="Card.TLabel").grid(
            row=1, column=0, sticky="w", padx=(0, 8), pady=3
        )
        ttk.Entry(controls, textvariable=self.from_var).grid(
            row=1, column=1, sticky="ew", padx=(0, 12), pady=3
        )

        ttk.Label(controls, text="To (YYYY-MM-DD):", style="Card.TLabel").grid(
            row=1, column=2, sticky="w", padx=(0, 8), pady=3
        )
        ttk.Entry(controls, textvariable=self.to_var).grid(
            row=1, column=3, sticky="ew", pady=3
        )

        ttk.Label(controls, text="Search:", style="Card.TLabel").grid(
            row=2, column=0, sticky="w", padx=(0, 8), pady=3
        )
        ttk.Entry(controls, textvariable=self.search_var).grid(
            row=2, column=1, columnspan=3, sticky="ew", pady=3
        )

        btns = ttk.Frame(controls, style="Card.TFrame")
        btns.grid(row=3, column=0, columnspan=4, sticky="w", pady=(10, 0))
        ttk.Button(
            btns,
            text="Refresh / Filter",
            style="Primary.TButton",
            command=self.refresh,
        ).pack(side="left", padx=(0, 8))
        ttk.Button(
            btns,
            text="View Details",
            style="Secondary.TButton",
            command=self._show_selected_details,
        ).pack(side="left", padx=(0, 8))
        self.rollback_btn = ttk.Button(
            btns,
            text="Rollback Selected",
            style="Secondary.TButton",
            command=self._rollback_selected,
            state="disabled",
        )
        self.rollback_btn.pack(side="left", padx=(0, 8))
        ttk.Button(
            btns,
            text="Export CSV",
            style="Secondary.TButton",
            command=lambda: self._export("csv"),
        ).pack(side="left", padx=(0, 8))
        ttk.Button(
            btns,
            text="Export JSON",
            style="Secondary.TButton",
            command=lambda: self._export("json"),
        ).pack(side="left")

        # Table card
        table_card = ttk.Frame(self, style="Card.TFrame", padding=12)
        table_card.grid(row=3, column=0, sticky="nsew")
        table_card.columnconfigure(0, weight=1)
        table_card.rowconfigure(1, weight=1)

        self.stats_var = tk.StringVar(value="")
        ttk.Label(table_card, textvariable=self.stats_var, style="CardTitle.TLabel").grid(
            row=0, column=0, sticky="w", pady=(0, 8)
        )

        cols = ("id", "module", "action", "status", "started", "duration", "items", "errors")
        self.tree = ttk.Treeview(table_card, columns=cols, show="headings")
        for col, heading, width in [
            ("id", "ID", 50),
            ("module", "Module", 140),
            ("action", "Action", 115),
            ("status", "Status", 125),
            ("started", "Started (UTC)", 155),
            ("duration", "Duration", 80),
            ("items", "Items", 60),
            ("errors", "Errors", 60),
        ]:
            self.tree.heading(col, text=heading)
            self.tree.column(col, width=width, anchor="w")
        self.tree.grid(row=1, column=0, sticky="nsew")
        self.tree.bind("<<TreeviewSelect>>", self._on_select)
        self.tree.bind("<Double-1>", lambda _e: self._show_selected_details())

        scrollbar = ttk.Scrollbar(table_card, orient="vertical", command=self.tree.yview)
        scrollbar.grid(row=1, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=scrollbar.set)

    def refresh(self) -> None:
        if not self.winfo_exists():
            return
        mod = self.module_var.get()
        st = self.status_var.get()
        try:
            self._records = self.service.query_operations(
                module=None if mod == "All" else mod,
                status=None if st == "All" else st,
                search_query=self.search_var.get().strip() or None,
                date_from=self.from_var.get().strip() or None,
                date_to=self.to_var.get().strip() or None,
            )
        except AutomationSuiteError as exc:
            show_warning("Filter Error", str(exc), parent=self)
            return

        for row in self.tree.get_children():
            self.tree.delete(row)

        for r in self._records:
            dur = f"{r.duration_seconds:.2f}s" if r.duration_seconds is not None else "—"
            self.tree.insert(
                "",
                "end",
                iid=str(r.id),
                values=(
                    r.id,
                    r.module,
                    r.action_type,
                    r.status,
                    r.started_at[:19].replace("T", " "),
                    dur,
                    r.item_count,
                    r.error_count,
                ),
            )

        stats = self.service.get_statistics()
        self.stats_var.set(
            f"All: {stats.total_all} | Completed: {stats.completed} | Partial: {stats.partial} | "
            f"Failed: {stats.failed} | Cancelled: {stats.cancelled} | Interrupted: {stats.interrupted} | "
            f"In Progress: {stats.in_progress}"
        )
        self.rollback_btn.configure(state="disabled")

    def _selected_record(self) -> ActivityRecord | None:
        sel = self.tree.selection()
        if not sel:
            return None
        op_id = int(sel[0])
        return next((r for r in self._records if r.id == op_id), None)

    def _on_select(self, _event: tk.Event[tk.Misc]) -> None:
        rec = self._selected_record()
        can_rb = (
            rec is not None
            and rec.reversible
            and rec.status
            in {
                OperationStatus.COMPLETED,
                OperationStatus.PARTIAL,
                OperationStatus.INTERRUPTED,
                OperationStatus.ROLLING_BACK,
                OperationStatus.ROLLBACK_PARTIAL,
            }
        )
        self.rollback_btn.configure(state="normal" if can_rb else "disabled")

    def _show_selected_details(self) -> None:
        rec = self._selected_record()
        if rec is None:
            show_warning("No Selection", "Select an operation row first.", parent=self)
            return
        details = self.service.get_operation_details(rec.id)
        items = details["items"]
        lines = [
            f"Operation #{rec.id} — {rec.module} ({rec.action_type})",
            f"Status: {rec.status} | Reversible: {rec.reversible}",
            f"Started: {rec.started_at}",
            f"Ended: {rec.ended_at or '—'}",
            f"Items: {len(items)} | Errors: {rec.error_count}",
        ]
        if rec.sample_errors:
            lines.append("\nSample Errors:")
            lines.extend(f"- {err}" for err in rec.sample_errors)
        show_info("Operation Details", "\n".join(lines), parent=self)

    def _rollback_selected(self) -> None:
        rec = self._selected_record()
        if rec is None:
            return
        if not ask_confirmation(
            "Confirm Rollback",
            f"Attempt identity-verified rollback for Operation #{rec.id} ({rec.module})?",
            parent=self,
        ):
            return
        try:
            res = self.app.history.rollback_operation(rec.id)
            self.refresh()
            self._on_activity_updated()
            if res["conflicts"]:
                show_warning(
                    "Partial Rollback",
                    f"Reverted {res['reverted']} item(s); {len(res['conflicts'])} conflict(s) blocked.",
                    parent=self,
                )
            else:
                show_info(
                    "Rollback Complete",
                    f"Reverted {res['reverted']} item(s) cleanly.",
                    parent=self,
                )
        except AutomationSuiteError as exc:
            show_error("Rollback Blocked", str(exc), parent=self)

    def _export(self, fmt: str) -> None:
        ext = f".{fmt}"
        chosen = filedialog.asksaveasfilename(
            parent=self,
            title=f"Export Activity History ({fmt.upper()})",
            defaultextension=ext,
            filetypes=[(fmt.upper(), f"*{ext}")],
        )
        if not chosen:
            return
        try:
            out = self.service.export_history(self._records, Path(chosen), fmt=fmt)
            show_info("Export Complete", f"History exported to:\n{out}", parent=self)
        except (AutomationSuiteError, OSError) as exc:
            show_error("Export Failed", str(exc), parent=self)
