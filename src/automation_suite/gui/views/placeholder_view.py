"""Placeholder view for Phase 5 automation modules not yet implemented."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Callable


class PlaceholderView(ttk.Frame):
    """Clearly labeled placeholder screen until a utility is built in Phase 5."""

    def __init__(
        self,
        parent: tk.Misc,
        title: str,
        description: str,
        phase_note: str,
        on_back: Callable[[], None],
    ) -> None:
        super().__init__(parent, style="App.TFrame", padding=32)
        self.columnconfigure(0, weight=1)

        ttk.Label(self, text=title, style="Heading.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(self, text=description, style="Subheading.TLabel", wraplength=680).grid(
            row=1, column=0, sticky="w", pady=(6, 20)
        )

        card = ttk.Frame(self, style="Card.TFrame", padding=20)
        card.grid(row=2, column=0, sticky="ew")
        ttk.Label(card, text="Module Status: Scheduled for Phase 5", style="CardTitle.TLabel").pack(
            anchor="w"
        )
        ttk.Label(
            card,
            text=phase_note,
            style="CardMuted.TLabel",
            wraplength=640,
            justify="left",
        ).pack(anchor="w", pady=(8, 16))
        ttk.Button(
            card,
            text="Back to Dashboard",
            style="Primary.TButton",
            command=on_back,
        ).pack(anchor="w")
