"""Standardized modal dialog wrappers for user feedback and confirmations."""

from __future__ import annotations

import tkinter as tk
from tkinter import messagebox


def show_info(title: str, message: str, parent: tk.Misc | None = None) -> None:
    messagebox.showinfo(title, message, parent=parent)


def show_warning(title: str, message: str, parent: tk.Misc | None = None) -> None:
    messagebox.showwarning(title, message, parent=parent)


def show_error(title: str, message: str, parent: tk.Misc | None = None) -> None:
    messagebox.showerror(title, message, parent=parent)


def ask_confirmation(title: str, message: str, parent: tk.Misc | None = None) -> bool:
    return bool(messagebox.askyesno(title, message, parent=parent))
