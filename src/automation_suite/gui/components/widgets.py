"""Reusable Tkinter/ttk UI components: StatCard, ActionCard, and Tooltip."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Callable


class Tooltip:
    """Lightweight hover tooltip attached to a Tkinter widget."""

    def __init__(self, widget: tk.Widget, text: str) -> None:
        self.widget = widget
        self.text = text
        self._tip_window: tk.Toplevel | None = None
        widget.bind("<Enter>", self._show, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<Destroy>", self._hide, add="+")

    def _show(self, _event: tk.Event[tk.Misc]) -> None:
        if self._tip_window is not None or not self.text:
            return
        try:
            if not self.widget.winfo_exists():
                return
            x = self.widget.winfo_rootx() + 16
            y = self.widget.winfo_rooty() + self.widget.winfo_height() + 6
            tw = tk.Toplevel(self.widget)
            tw.wm_overrideredirect(True)
            tw.wm_geometry(f"+{x}+{y}")
            label = tk.Label(
                tw,
                text=self.text,
                background="#1E293B",
                foreground="#F8FAFC",
                relief="solid",
                borderwidth=1,
                padx=8,
                pady=4,
                font=("TkDefaultFont", 9),
            )
            label.pack()
            self._tip_window = tw
        except tk.TclError:
            self._tip_window = None

    def _hide(self, _event: tk.Event[tk.Misc] | None = None) -> None:
        if self._tip_window is not None:
            try:
                self._tip_window.destroy()
            except tk.TclError:
                pass
            finally:
                self._tip_window = None


class StatCard(ttk.Frame):
    """Dashboard metric card showing a label, numeric value, and responsive caption."""

    def __init__(
        self,
        parent: tk.Misc,
        title: str,
        value: str = "0",
        subtitle: str = "",
    ) -> None:
        super().__init__(parent, style="Card.TFrame", padding=12)
        self.columnconfigure(0, weight=1)
        self._value_var = tk.StringVar(value=value)
        self._subtitle_var = tk.StringVar(value=subtitle)

        self._title_lbl = ttk.Label(
            self,
            text=title,
            style="CardMuted.TLabel",
            wraplength=180,
            justify="left",
        )
        self._title_lbl.grid(row=0, column=0, sticky="ew")

        ttk.Label(self, textvariable=self._value_var, style="StatValue.TLabel").grid(
            row=1, column=0, sticky="w", pady=(4, 2)
        )

        self._subtitle_lbl = ttk.Label(
            self,
            textvariable=self._subtitle_var,
            style="CardMuted.TLabel",
            wraplength=180,
            justify="left",
        )
        self._subtitle_lbl.grid(row=2, column=0, sticky="ew")
        self.bind("<Configure>", self._on_resize, add="+")

    def _on_resize(self, event: tk.Event[tk.Misc]) -> None:
        wrap = max(110, event.width - 24)
        self._title_lbl.configure(wraplength=wrap)
        self._subtitle_lbl.configure(wraplength=wrap)

    def set_value(self, value: str | int, subtitle: str | None = None) -> None:
        self._value_var.set(str(value))
        if subtitle is not None:
            self._subtitle_var.set(subtitle)


class ActionCard(ttk.Frame):
    """Quick-launch card for navigating to an automation utility with responsive wrapping."""

    def __init__(
        self,
        parent: tk.Misc,
        title: str,
        description: str,
        on_open: Callable[[], None],
        button_text: str = "Open Utility",
    ) -> None:
        super().__init__(parent, style="Card.TFrame", padding=12)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)

        self._title_lbl = ttk.Label(
            self,
            text=title,
            style="CardTitle.TLabel",
            wraplength=180,
            justify="left",
        )
        self._title_lbl.grid(row=0, column=0, sticky="ew")

        self._desc_lbl = ttk.Label(
            self,
            text=description,
            style="CardMuted.TLabel",
            wraplength=180,
            justify="left",
        )
        self._desc_lbl.grid(row=1, column=0, sticky="new", pady=(6, 10))

        btn = ttk.Button(
            self,
            text=button_text,
            style="Primary.TButton",
            command=on_open,
        )
        btn.grid(row=2, column=0, sticky="sw")
        self.bind("<Configure>", self._on_resize, add="+")

    def _on_resize(self, event: tk.Event[tk.Misc]) -> None:
        wrap = max(120, event.width - 24)
        self._title_lbl.configure(wraplength=wrap)
        self._desc_lbl.configure(wraplength=wrap)
