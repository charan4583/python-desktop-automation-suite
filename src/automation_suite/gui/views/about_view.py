"""About view showing version, runtime environment, and safety architecture."""

from __future__ import annotations

import platform
import sys
import tkinter as tk
from tkinter import ttk

from automation_suite.config import APP_TITLE, APP_VERSION


class AboutView(ttk.Frame):
    """Informational screen summarizing environment, safety model, and platform status."""

    def __init__(self, parent: tk.Misc) -> None:
        super().__init__(parent, style="App.TFrame", padding=24)
        self.columnconfigure(0, weight=1)

        ttk.Label(self, text=f"About {APP_TITLE}", style="Heading.TLabel").grid(
            row=0, column=0, sticky="w"
        )
        ttk.Label(self, text=f"Version {APP_VERSION}", style="Subheading.TLabel").grid(
            row=1, column=0, sticky="w", pady=(4, 18)
        )

        card = ttk.Frame(self, style="Card.TFrame", padding=18)
        card.grid(row=2, column=0, sticky="ew")

        tcl_patch = parent.winfo_toplevel().tk.eval("info patchlevel")
        details = [
            f"Python: {sys.version.split()[0]} ({platform.machine()})",
            f"Tcl/Tk: {tcl_patch}",
            "Storage: Hybrid SQLite (write-ahead transaction history) + atomic JSON settings",
            "Safety: Preview-first workflows, symlink rejection, SHA-256 identity-verified undo",
            "Platform Verification: Verified on macOS (Apple Silicon M3); Windows compatibility unverified on hardware",
        ]
        for line in details:
            ttk.Label(card, text=line, style="Card.TLabel", wraplength=680).pack(
                anchor="w", pady=3
            )
