"""Module 4 GUI view: File Backup and Restore."""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk
from typing import TYPE_CHECKING, Callable

from automation_suite.automation.backup_manager import (
    BackupManager,
    BackupResult,
    RestorePreview,
    RestoreResult,
)
from automation_suite.core.exceptions import AutomationSuiteError
from automation_suite.gui.dialogs import ask_confirmation, show_error, show_info, show_warning

if TYPE_CHECKING:
    from automation_suite.app import AutomationApp
    from automation_suite.core.task_manager import TaskContext, TaskEvent


class BackupRestoreView(ttk.Frame):
    """GUI screen for timestamped directory backups and conflict-safe restoration."""

    def __init__(
        self,
        parent: tk.Misc,
        app: AutomationApp,
        register_task_callback: Callable[[str, Callable[[TaskEvent], None]], None],
        on_activity_updated: Callable[[], None],
    ) -> None:
        super().__init__(parent, style="App.TFrame", padding=24)
        self.app = app
        self.manager = BackupManager()
        self._register_task_callback = register_task_callback
        self._on_activity_updated = on_activity_updated

        self._restore_preview: RestorePreview | None = None

        self.columnconfigure(0, weight=1)
        self.rowconfigure(4, weight=1)
        self._build_ui()

    def _build_ui(self) -> None:
        ttk.Label(self, text="Backup & Restore", style="Heading.TLabel").grid(
            row=0, column=0, sticky="w"
        )
        ttk.Label(
            self,
            text="Create verified timestamped snapshot backups and preview restorations without silent overwrites.",
            style="Subheading.TLabel",
            wraplength=760,
        ).grid(row=1, column=0, sticky="w", pady=(4, 14))

        # Backup card
        backup_card = ttk.Frame(self, style="Card.TFrame", padding=14)
        backup_card.grid(row=2, column=0, sticky="ew", pady=(0, 12))
        backup_card.columnconfigure(1, weight=1)

        ttk.Label(backup_card, text="Create Timestamped Backup", style="CardTitle.TLabel").grid(
            row=0, column=0, columnspan=3, sticky="w", pady=(0, 8)
        )

        self.src_dir_var = tk.StringVar()
        self.dest_dir_var = tk.StringVar()
        self.verify_var = tk.BooleanVar(value=True)

        ttk.Label(backup_card, text="Source Folder:", style="Card.TLabel").grid(
            row=1, column=0, sticky="w", padx=(0, 8), pady=3
        )
        ttk.Entry(backup_card, textvariable=self.src_dir_var).grid(
            row=1, column=1, sticky="ew", padx=(0, 8), pady=3
        )
        ttk.Button(
            backup_card,
            text="Browse...",
            style="Secondary.TButton",
            command=lambda: self._pick_dir(self.src_dir_var, "Select Source Folder"),
        ).grid(row=1, column=2, pady=3)

        ttk.Label(backup_card, text="Backup Destination:", style="Card.TLabel").grid(
            row=2, column=0, sticky="w", padx=(0, 8), pady=3
        )
        ttk.Entry(backup_card, textvariable=self.dest_dir_var).grid(
            row=2, column=1, sticky="ew", padx=(0, 8), pady=3
        )
        ttk.Button(
            backup_card,
            text="Browse...",
            style="Secondary.TButton",
            command=lambda: self._pick_dir(self.dest_dir_var, "Select Backup Destination"),
        ).grid(row=2, column=2, pady=3)

        b_opts = ttk.Frame(backup_card, style="Card.TFrame")
        b_opts.grid(row=3, column=0, columnspan=3, sticky="w", pady=(8, 0))
        ttk.Checkbutton(
            b_opts,
            text="Verify SHA-256 integrity after copy",
            variable=self.verify_var,
        ).pack(side="left", padx=(0, 14))

        self.backup_btn = ttk.Button(
            b_opts,
            text="Create Backup",
            style="Primary.TButton",
            command=self._confirm_and_backup,
        )
        self.backup_btn.pack(side="left", padx=(0, 8))

        ttk.Button(
            b_opts,
            text="Detect Existing Backups",
            style="Secondary.TButton",
            command=self._detect_backups,
        ).pack(side="left")

        # Restore card
        restore_card = ttk.Frame(self, style="Card.TFrame", padding=14)
        restore_card.grid(row=3, column=0, sticky="ew", pady=(0, 12))
        restore_card.columnconfigure(1, weight=1)

        ttk.Label(restore_card, text="Restore from Backup", style="CardTitle.TLabel").grid(
            row=0, column=0, columnspan=3, sticky="w", pady=(0, 8)
        )

        self.restore_backup_var = tk.StringVar()
        self.restore_target_var = tk.StringVar()
        self.conflict_policy_var = tk.StringVar(value="skip")

        ttk.Label(restore_card, text="Backup Folder:", style="Card.TLabel").grid(
            row=1, column=0, sticky="w", padx=(0, 8), pady=3
        )
        ttk.Entry(restore_card, textvariable=self.restore_backup_var).grid(
            row=1, column=1, sticky="ew", padx=(0, 8), pady=3
        )
        ttk.Button(
            restore_card,
            text="Browse...",
            style="Secondary.TButton",
            command=lambda: self._pick_dir(self.restore_backup_var, "Select Backup Folder"),
        ).grid(row=1, column=2, pady=3)

        ttk.Label(restore_card, text="Restore To:", style="Card.TLabel").grid(
            row=2, column=0, sticky="w", padx=(0, 8), pady=3
        )
        ttk.Entry(restore_card, textvariable=self.restore_target_var).grid(
            row=2, column=1, sticky="ew", padx=(0, 8), pady=3
        )
        ttk.Button(
            restore_card,
            text="Browse...",
            style="Secondary.TButton",
            command=lambda: self._pick_dir(self.restore_target_var, "Select Restore Destination"),
        ).grid(row=2, column=2, pady=3)

        r_opts = ttk.Frame(restore_card, style="Card.TFrame")
        r_opts.grid(row=3, column=0, columnspan=3, sticky="w", pady=(8, 0))
        ttk.Label(r_opts, text="If file exists:", style="Card.TLabel").pack(side="left", padx=(0, 8))
        ttk.Radiobutton(
            r_opts,
            text="Skip (safe)",
            variable=self.conflict_policy_var,
            value="skip",
        ).pack(side="left", padx=(0, 10))
        ttk.Radiobutton(
            r_opts,
            text="Keep both (rename)",
            variable=self.conflict_policy_var,
            value="rename",
        ).pack(side="left", padx=(0, 14))

        self.preview_restore_btn = ttk.Button(
            r_opts,
            text="Preview Restore",
            style="Secondary.TButton",
            command=self._preview_restore,
        )
        self.preview_restore_btn.pack(side="left", padx=(0, 8))

        self.execute_restore_btn = ttk.Button(
            r_opts,
            text="Execute Restore",
            style="Primary.TButton",
            command=self._confirm_and_restore,
            state="disabled",
        )
        self.execute_restore_btn.pack(side="left")

        # Results / Conflicts / Detected backups table
        table_card = ttk.Frame(self, style="Card.TFrame", padding=12)
        table_card.grid(row=4, column=0, sticky="nsew")
        table_card.columnconfigure(0, weight=1)
        table_card.rowconfigure(1, weight=1)

        self.summary_var = tk.StringVar(value="Ready to create a backup or preview a restore.")
        ttk.Label(table_card, textvariable=self.summary_var, style="CardTitle.TLabel").grid(
            row=0, column=0, sticky="w", pady=(0, 8)
        )

        self.tree = ttk.Treeview(table_card, columns=("item", "detail", "status"), show="headings")
        for col, heading, width in [
            ("item", "File / Backup", 300),
            ("detail", "Target / Info", 320),
            ("status", "Status", 180),
        ]:
            self.tree.heading(col, text=heading)
            self.tree.column(col, width=width, anchor="w")
        self.tree.grid(row=1, column=0, sticky="nsew")

    def _pick_dir(self, target_var: tk.StringVar, title: str) -> None:
        chosen = filedialog.askdirectory(parent=self, title=title)
        if chosen:
            target_var.set(chosen)

    def _detect_backups(self) -> None:
        raw_dest = self.dest_dir_var.get().strip()
        if not raw_dest:
            show_warning("Missing Destination", "Select a backup destination folder first.", parent=self)
            return
        backups = self.manager.detect_existing_backups(Path(raw_dest))
        for row in self.tree.get_children():
            self.tree.delete(row)
        for b in backups:
            self.tree.insert("", "end", values=(b.name, str(b), "Existing Backup"))
        self.summary_var.set(f"Detected {len(backups)} existing backup(s) in {raw_dest}.")
        if backups and not self.restore_backup_var.get().strip():
            self.restore_backup_var.set(str(backups[0]))

    def _confirm_and_backup(self) -> None:
        src_raw = self.src_dir_var.get().strip()
        dst_raw = self.dest_dir_var.get().strip()
        if not src_raw or not dst_raw:
            show_warning("Missing Folders", "Select both Source and Backup Destination folders.", parent=self)
            return

        verify = self.verify_var.get()
        try:
            plan = self.manager.plan_backup(Path(src_raw), Path(dst_raw))
        except AutomationSuiteError as exc:
            show_error("Backup Validation Error", str(exc), parent=self)
            return

        if not ask_confirmation(
            "Confirm Backup",
            f"Create timestamped backup of {len(plan.files)} file(s) into:\n{plan.backup_dir}?",
            parent=self,
        ):
            return

        self.backup_btn.configure(state="disabled")
        self.summary_var.set("Running backup...")

        def _worker(ctx: TaskContext) -> BackupResult:
            return self.manager.execute_backup(
                plan,
                self.app.history,
                verify_integrity=verify,
                task_ctx=ctx,
            )

        tid = self.app.task_manager.submit("backup_create", _worker)
        self._register_task_callback(tid, self._on_backup_event)

    def _on_backup_event(self, event: TaskEvent) -> None:
        if not self.winfo_exists():
            return
        if event.event_type in {"failed", "cancelled"}:
            self.backup_btn.configure(state="normal")
            self._on_activity_updated()
            return
        if event.event_type != "completed":
            return

        self.backup_btn.configure(state="normal")
        res: BackupResult = event.payload["result"]
        self.restore_backup_var.set(str(res.backup_dir))
        self._on_activity_updated()

        msg = (
            f"Backup #{res.operation_id} ({res.status}): "
            f"Copied {res.copied_count}, Verified {res.verified_count}, Failed {res.failed_count}."
        )
        self.summary_var.set(msg)
        show_info("Backup Complete", f"{msg}\nLocation: {res.backup_dir}", parent=self)

    def _preview_restore(self) -> None:
        b_raw = self.restore_backup_var.get().strip()
        r_raw = self.restore_target_var.get().strip()
        if not b_raw or not r_raw:
            show_warning("Missing Folders", "Select both Backup Folder and Restore To folder.", parent=self)
            return

        try:
            preview = self.manager.preview_restore(
                Path(b_raw),
                Path(r_raw),
                conflict_policy=self.conflict_policy_var.get(),
            )
        except AutomationSuiteError as exc:
            show_error("Restore Preview Failed", str(exc), parent=self)
            return

        self._restore_preview = preview
        for row in self.tree.get_children():
            self.tree.delete(row)

        for src, dst in preview.files_to_copy:
            self.tree.insert("", "end", values=(src.name, str(dst), "Ready to restore"))
        for conflict in preview.conflicts:
            if preview.conflict_policy == "skip":
                self.tree.insert("", "end", values=(conflict.rel_path, str(conflict.target_file), conflict.reason))

        self.summary_var.set(
            f"Restore Preview: {len(preview.files_to_copy)} file(s) to copy | "
            f"Conflicts: {len(preview.conflicts)} | Skipped: {len(preview.skipped)}"
        )
        self.execute_restore_btn.configure(state="normal" if preview.files_to_copy else "disabled")

    def _confirm_and_restore(self) -> None:
        if self._restore_preview is None or not self._restore_preview.files_to_copy:
            return
        preview = self._restore_preview
        if not ask_confirmation(
            "Confirm Restore",
            f"Restore {len(preview.files_to_copy)} file(s) into:\n{preview.restore_dir}\n"
            f"(Policy: {preview.conflict_policy}, existing files will never be silently overwritten)?",
            parent=self,
        ):
            return

        self.execute_restore_btn.configure(state="disabled")

        def _worker(ctx: TaskContext) -> RestoreResult:
            return self.manager.execute_restore(preview, self.app.history, task_ctx=ctx)

        tid = self.app.task_manager.submit("backup_restore", _worker)
        self._register_task_callback(tid, self._on_restore_event)

    def _on_restore_event(self, event: TaskEvent) -> None:
        if not self.winfo_exists():
            return
        if event.event_type in {"failed", "cancelled"}:
            self._on_activity_updated()
            return
        if event.event_type != "completed":
            return

        res: RestoreResult = event.payload["result"]
        self._restore_preview = None
        self._on_activity_updated()
        msg = (
            f"Restore #{res.operation_id} ({res.status}): "
            f"Restored {res.restored_count}, Skipped Conflicts {res.skipped_conflicts}, Failed {res.failed_count}."
        )
        self.summary_var.set(msg)
        show_info("Restore Complete", msg, parent=self)
