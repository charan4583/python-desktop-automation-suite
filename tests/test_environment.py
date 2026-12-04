"""Phase 2 environment and Tkinter GUI smoke tests."""

from __future__ import annotations

import platform
import sqlite3
import sys
import tkinter as tk
from pathlib import Path
from tkinter import ttk

import pytest

import automation_suite


def test_python_version() -> None:
    assert sys.version_info >= (3, 14), f"Python 3.14+ required, got {sys.version}"
    if sys.platform == "darwin":
        assert platform.machine() == "arm64", f"Expected arm64, got {platform.machine()}"


def test_stdlib_capabilities() -> None:
    assert hasattr(Path, "is_relative_to"), "Path.is_relative_to is required"
    conn = sqlite3.connect(":memory:")
    conn.execute("SELECT 1")
    conn.close()


def test_tkinter_available() -> None:
    assert tk.TkVersion >= 8.6, f"Expected Tcl/Tk >= 8.6, got {tk.TkVersion}"
    assert tk.TclVersion >= 8.6, f"Expected Tcl >= 8.6, got {tk.TclVersion}"


def test_package_importable() -> None:
    assert automation_suite.__version__ == "0.1.0"


@pytest.mark.gui
def test_tkinter_gui_smoke(gui_toplevel: tk.Toplevel) -> None:
    """Render a ttk widget inside a live window, trigger an event, and close cleanly."""
    clicked = False

    def on_click() -> None:
        nonlocal clicked
        clicked = True
        status_var.set("Responded")

    gui_toplevel.title("Phase 2 GUI Smoke Test")
    gui_toplevel.geometry("320x120")

    status_var = tk.StringVar(value="Ready")
    label = ttk.Label(gui_toplevel, textvariable=status_var)
    label.pack(pady=8)

    button = ttk.Button(gui_toplevel, text="Test Action", command=on_click)
    button.pack(pady=4)

    gui_toplevel.update_idletasks()
    gui_toplevel.update()

    assert gui_toplevel.winfo_exists() == 1
    assert button.winfo_ismapped() == 1

    button.invoke()
    gui_toplevel.update_idletasks()

    assert clicked is True
    assert status_var.get() == "Responded"
