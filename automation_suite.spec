# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller build specification for Python Desktop Automation & GUI Utilities Suite."""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(SPECPATH).resolve()
SRC_DIR = PROJECT_ROOT / "src"

a = Analysis(
    [str(PROJECT_ROOT / "main.py")],
    pathex=[str(SRC_DIR)],
    binaries=[],
    datas=[],
    hiddenimports=[
        "tkinter",
        "tkinter.ttk",
        "tkinter.filedialog",
        "tkinter.messagebox",
        "sqlite3",
        "csv",
        "json",
        "hashlib",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "pytest",
        "PyInstaller",
        "numpy",
        "pandas",
        "matplotlib",
    ],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="AutomationSuite",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch="arm64" if sys.platform == "darwin" else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="AutomationSuite",
)

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="AutomationSuite.app",
        icon=None,
        bundle_identifier="com.automationsuite.desktop",
        info_plist={
            "CFBundleName": "AutomationSuite",
            "CFBundleDisplayName": "Python Desktop Automation & GUI Utilities Suite",
            "CFBundleShortVersionString": "0.1.0",
            "NSHighResolutionCapable": True,
        },
    )
