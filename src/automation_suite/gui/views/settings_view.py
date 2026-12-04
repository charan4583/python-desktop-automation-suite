"""Settings view for theme selection and storage path inspection."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import TYPE_CHECKING, Callable

if TYPE_CHECKING:
    from automation_suite.app import AutomationApp


class SettingsView(ttk.Frame):
    """Displays and persists user preferences such as Light/Dark theme."""

    def __init__(
        self,
        parent: tk.Misc,
        app: AutomationApp,
        on_theme_change: Callable[[str], None],
    ) -> None:
        super().__init__(parent, style="App.TFrame", padding=24)
        self.app = app
        self._on_theme_change = on_theme_change
        self.columnconfigure(0, weight=1)

        ttk.Label(self, text="Settings", style="Heading.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(
            self,
            text="Configure appearance and inspect local application data paths.",
            style="Subheading.TLabel",
        ).grid(row=1, column=0, sticky="w", pady=(4, 18))

        theme_card = ttk.Frame(self, style="Card.TFrame", padding=16)
        theme_card.grid(row=2, column=0, sticky="ew", pady=(0, 14))
        ttk.Label(theme_card, text="Appearance Theme", style="CardTitle.TLabel").pack(anchor="w")
        ttk.Label(
            theme_card,
            text="Switch between Light and Dark mode (saved automatically to settings.json).",
            style="CardMuted.TLabel",
        ).pack(anchor="w", pady=(4, 10))

        self.theme_var = tk.StringVar(value=str(self.app.settings.get("theme", "light")))
        btn_row = ttk.Frame(theme_card, style="Card.TFrame")
        btn_row.pack(anchor="w")
        ttk.Radiobutton(
            btn_row,
            text="Light",
            variable=self.theme_var,
            value="light",
            command=self._apply_selected_theme,
        ).pack(side="left", padx=(0, 16))
        ttk.Radiobutton(
            btn_row,
            text="Dark",
            variable=self.theme_var,
            value="dark",
            command=self._apply_selected_theme,
        ).pack(side="left")

        paths_card = ttk.Frame(self, style="Card.TFrame", padding=16)
        paths_card.grid(row=3, column=0, sticky="ew")
        ttk.Label(paths_card, text="Storage & Diagnostics Paths", style="CardTitle.TLabel").pack(
            anchor="w", pady=(0, 8)
        )
        for label, value in [
            ("App Data Directory", str(self.app.paths.data_dir)),
            ("SQLite History DB", str(self.app.paths.db_path)),
            ("Settings JSON", str(self.app.paths.settings_path)),
            ("Logs Directory", str(self.app.paths.logs_dir)),
        ]:
            ttk.Label(
                paths_card,
                text=f"{label}: {value}",
                style="CardMuted.TLabel",
            ).pack(anchor="w", pady=2)

    def _apply_selected_theme(self) -> None:
        self._on_theme_change(self.theme_var.get())

    def sync_theme_var(self, theme_name: str) -> None:
        self.theme_var.set(theme_name)
