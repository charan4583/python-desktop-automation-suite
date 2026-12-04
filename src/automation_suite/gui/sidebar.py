"""Sidebar navigation component for the main desktop window."""

from __future__ import annotations

import tkinter as tk
from typing import Callable

from automation_suite.gui.theme import ThemePalette

NAV_ITEMS: list[tuple[str, str]] = [
    ("dashboard", "Dashboard"),
    ("file_organizer", "File Organizer"),
    ("batch_renamer", "Batch Renamer"),
    ("duplicate_finder", "Duplicate Finder"),
    ("backup_restore", "Backup & Restore"),
    ("extension_renamer", "Extension Renamer"),
    ("csv_processor", "CSV & Text Processor"),
    ("file_search", "File Search"),
    ("activity_history", "Activity History"),
    ("settings", "Settings"),
    ("about", "About"),
]


class Sidebar(tk.Frame):
    """Fixed-width left navigation rail with high-contrast item highlighting."""

    def __init__(
        self,
        parent: tk.Misc,
        on_select: Callable[[str], None],
        palette: ThemePalette,
    ) -> None:
        super().__init__(parent, width=220, bg=palette.sidebar_bg)
        self.pack_propagate(False)
        self._on_select = on_select
        self._palette = palette
        self._buttons: dict[str, tk.Label] = {}
        self._active_key = "dashboard"
        self._hover_key: str | None = None

        self._header = tk.Label(
            self,
            text="Automation Suite",
            bg=palette.sidebar_bg,
            fg="#F8FAFC",
            font=("TkDefaultFont", 14, "bold"),
            anchor="w",
            padx=18,
            pady=18,
        )
        self._header.pack(fill="x")

        # Use tk.Label rather than tk.Button so macOS Aqua never overrides bg/fg
        for key, label in NAV_ITEMS:
            item = tk.Label(
                self,
                text=f"  {label}",
                anchor="w",
                padx=14,
                pady=9,
                font=("TkDefaultFont", 11),
                cursor="hand2",
            )
            item.pack(fill="x", padx=8, pady=2)
            item.bind("<Button-1>", lambda _e, k=key: self._handle_click(k))
            item.bind("<Enter>", lambda _e, k=key: self._on_hover(k, True))
            item.bind("<Leave>", lambda _e, k=key: self._on_hover(k, False))
            self._buttons[key] = item

        self.apply_theme(palette)

    def _handle_click(self, key: str) -> None:
        self.set_active(key)
        self._on_select(key)

    def _on_hover(self, key: str, entering: bool) -> None:
        self._hover_key = key if entering else (None if self._hover_key == key else self._hover_key)
        self._refresh_buttons()

    def set_active(self, key: str) -> None:
        if key in self._buttons:
            self._active_key = key
        self._refresh_buttons()

    def apply_theme(self, palette: ThemePalette) -> None:
        self._palette = palette
        self.configure(bg=palette.sidebar_bg)
        self._header.configure(bg=palette.sidebar_bg, fg="#F8FAFC")
        self._refresh_buttons()

    def _refresh_buttons(self) -> None:
        p = self._palette
        for key, item in self._buttons.items():
            is_active = key == self._active_key
            is_hovered = key == self._hover_key
            if is_active:
                bg = p.sidebar_active
                fg = "#FFFFFF"
                font = ("TkDefaultFont", 11, "bold")
            elif is_hovered:
                bg = p.sidebar_active
                fg = "#F8FAFC"
                font = ("TkDefaultFont", 11)
            else:
                bg = p.sidebar_bg
                fg = "#E2E8F0"
                font = ("TkDefaultFont", 11)
            item.configure(bg=bg, fg=fg, font=font)
