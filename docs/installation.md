# Installation Guide (`INSTALLATION.md`)

## 1. Requirements

- **Python:** `3.14` or newer (`>= 3.14` in `pyproject.toml`).
- **Tcl/Tk:** `8.6` or newer (`9.0.4` verified on macOS M3; avoid Apple's deprecated system Tcl/Tk 8.5).
- **Runtime Dependencies:** None beyond the Python standard library (`requirements.txt`).
- **Development & Packaging Tools:** `pytest>=8.0`, `pyinstaller>=6.0` (`requirements-dev.txt`).

## 2. macOS (Apple Silicon M3) Setup — Verified

1. Verify Python 3.14 and Tcl/Tk >= 8.6:
   ```bash
   python3.14 --version
   python3.14 -c "import tkinter as tk; print('Tk:', tk.TkVersion, 'Tcl:', tk.TclVersion)"
   ```
2. Create and activate the virtual environment:
   ```bash
   cd python-desktop-automation-suite
   python3.14 -m venv .venv
   source .venv/bin/activate
   ```
3. Install development dependencies:
   ```bash
   pip install -r requirements-dev.txt
   ```
4. Verify core initialization and launch the GUI:
   ```bash
   .venv/bin/python main.py --check-core
   .venv/bin/python main.py
   ```

## 3. Windows 10/11 Setup — UNVERIFIED

> **Status:** Windows execution has **not** been tested on Windows hardware. The steps below follow standard Python conventions and are provided for future Windows verification.

```powershell
py -3.14 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
python main.py --check-core
python main.py
```

## 4. Packaging & Running the Standalone App (PyInstaller)

Build the macOS `arm64` bundle using `automation_suite.spec`:

```bash
.venv/bin/pyinstaller --noconfirm --clean automation_suite.spec
```

- **macOS Outputs (`dist/`):**
  - `dist/AutomationSuite.app` (ad-hoc signed only; no Apple Developer signature or notarization)
  - `dist/AutomationSuite/AutomationSuite` (`Mach-O 64-bit executable arm64`)
  - `dist/AutomationSuite-0.1.0-macos-arm64.zip` (`SHA-256: bf0d1ba7c678f896ec2f859d1e1e37254d0c3126058c2be3dc1827eb571879ef`)
- **Launch & Core Check (outside `.venv`):**
  ```bash
  open dist/AutomationSuite.app
  dist/AutomationSuite.app/Contents/MacOS/AutomationSuite --check-core
  ```
- **Windows 10/11 Packaging:** **UNVERIFIED** (not built or tested on Windows hardware).

## 5. Troubleshooting

- **`No module named tkinter` (macOS Homebrew Python):** Install the matching Tk formula (`brew install python-tk@3.14`) or use a Python 3.14 build with bundled Tcl/Tk (`9.0.4` or `8.6`).
- **Data & Logs Location:**
  - macOS: `~/Library/Application Support/AutomationSuite/`
  - Windows: `%APPDATA%\AutomationSuite\`
  - Override for isolated testing: set `AUTOMATION_SUITE_DATA_DIR`.
