"""Pytest fixtures, including a single session-scoped Tk root for macOS Tk 9.0 stability."""

from __future__ import annotations

import tkinter as tk
from typing import Iterator

import pytest


@pytest.fixture(scope="session")
def gui_root() -> Iterator[tk.Tk]:
    """Single Tk root per pytest session to avoid macOS Cocoa/Tk 9.0 multi-root crashes."""
    root = tk.Tk()
    root.withdraw()
    try:
        yield root
    finally:
        try:
            if root.winfo_exists():
                root.destroy()
        except tk.TclError:
            pass


@pytest.fixture()
def gui_toplevel(gui_root: tk.Tk) -> Iterator[tk.Toplevel]:
    """Fresh Toplevel window per GUI test backed by the single session Tk root."""
    top = tk.Toplevel(gui_root)
    try:
        yield top
    finally:
        try:
            if top.winfo_exists():
                top.destroy()
        except tk.TclError:
            pass
