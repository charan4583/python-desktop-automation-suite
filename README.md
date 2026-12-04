# Python Desktop Automation & GUI Utilities Suite

A modular, safety-first Python desktop application that unifies eight file and data automation utilities behind a responsive Tkinter/ttk dashboard.

## Problem Statement & Objectives

Routine file management—sorting cluttered download folders, renaming photo batches, hunting duplicate files, backing up directories, cleaning CSV exports, and searching nested trees—often forces non-technical users to rely on risky one-off scripts or fragile manual steps.

This suite solves that with:
- **Preview-first workflows:** Every mutating utility supports a non-destructive preview before touching disk.
- **Zero silent overwrites or auto-deletions:** Collisions are resolved deterministically or blocked, and permanent duplicate deletion requires manual selection plus explicit confirmation.
- **Crash-safe journaling & verified undo:** Reversible moves/renames are journaled in SQLite (`PENDING` → `SUCCESS`) with SHA-256 identity verification before rollback.
- **Responsive desktop UI:** Heavy I/O runs on background `TaskManager` threads while Tkinter updates happen strictly on the main thread.

## Features (Modules 1–8)

1. **File Organizer** ([`file_organizer.py`](src/automation_suite/automation/file_organizer.py)) — Categorizes files by extension (`Images`, `Documents`, `Spreadsheets`, `Presentations`, `Videos`, `Audio`, `Archives`, `Code Files`, `Other Files`) with dry-run preview, exclusions, collision-safe naming (`name (1).ext`), symlink skipping, and SHA-256-verified undo.
2. **Batch File Renamer** ([`batch_renamer.py`](src/automation_suite/automation/batch_renamer.py)) — Applies prefixes, suffixes, find/replace, text removal, custom `{name}`/`{num}` patterns, and zero-padded numbering with duplicate/reserved-name conflict blocking and rollback.
3. **Duplicate File Finder** ([`duplicate_finder.py`](src/automation_suite/automation/duplicate_finder.py)) — Recursively scans folders using file-size prefiltering and chunked SHA-256 hashing, enforces verified keeper preservation, exports CSV/JSON reports, and requires explicit confirmation for permanent deletion.
4. **File Backup & Restore** ([`backup_manager.py`](src/automation_suite/automation/backup_manager.py)) — Creates timestamped snapshot backups (`backup_YYYYMMDD_HHMMSS`) preserving directory structure, verifies SHA-256 integrity (`verify_backup()`), detects existing backups, and previews restores with `skip` or `rename` conflict policies.
5. **Bulk File Extension Renamer** ([`bulk_extension_renamer.py`](src/automation_suite/automation/bulk_extension_renamer.py)) — Safely batch-renames extensions with conflict detection, undo support, and an explicit warning that renaming an extension does **not** convert the underlying file format.
6. **CSV & Text File Processor** ([`csv_text_processor.py`](src/automation_suite/automation/csv_text_processor.py)) — Streams CSV/TXT files to count rows/columns, detect empty/duplicate rows, filter/search/replace, auto-detect encodings (`utf-8-sig`, `utf-8`, `cp1252`, `latin-1`), and export atomically without altering original files.
7. **Folder & File Search** ([`file_search.py`](src/automation_suite/automation/file_search.py)) — Read-only search by filename, case sensitivity, extensions, size range, modified date, and streaming text-content keywords, with CSV/JSON export and OS file-manager reveal.
8. **Automation Task Manager & Activity History** ([`activity_history.py`](src/automation_suite/automation/activity_history.py)) — SQLite-backed operation log with module/status/date/search filters, duration tracking, error inspection, dashboard breakdowns (`COMPLETED`, `PARTIAL`, `FAILED`, `CANCELLED`, `INTERRUPTED`, `by_module`), and CSV/JSON export.

## Screenshots

Screenshots will be captured after Phase 9 packaging and added to [`docs/screenshots/`](docs/screenshots/). No fabricated or placeholder screenshots are included.

## Technology Stack

- **Language & GUI:** Python `3.14.10`, `tkinter` / `ttk` (Tcl/Tk `9.0.4`, Light & Dark themes)
- **Runtime Dependencies:** Python standard library only (`pathlib`, `os`, `shutil`, `sqlite3`, `hashlib`, `csv`, `json`, `logging`, `threading`, `queue`, `subprocess`, `datetime`)
- **Testing & Packaging:** `pytest` `9.2.0`, `PyInstaller` `6.22.3` (`automation_suite.spec`)

## Architecture Overview

The application uses a layered, decoupled architecture:
- **GUI (`gui/`):** Renders views and dispatches work to `TaskManager`, polling `queue.Queue` on the main thread via `root.after(50)`.
- **Core (`core/`):** `TaskManager` (worker threads + cooperative `threading.Event` cancellation), `validators.py` (path boundaries, symlinks, self-nesting, Windows-safe filenames), and domain exceptions.
- **Automation (`automation/`):** Pure Python utility services with **zero Tkinter imports**.
- **Storage & Utils (`storage/`, `utils/`):** Hybrid persistence (`settings.json` written atomically + `history.db` SQLite WAL database with write-ahead journaling and startup crash recovery) and rotating file logs.

See [`docs/architecture.md`](docs/architecture.md) for the full design and database schema.

## Project Structure

```text
python-desktop-automation-suite/
├── main.py
├── automation_suite.spec
├── pyproject.toml
├── requirements.txt
├── requirements-dev.txt
├── PROJECT_STATUS.md
├── CHANGELOG.md
├── CONTRIBUTING.md
├── LICENSE
├── src/automation_suite/
│   ├── app.py
│   ├── config.py
│   ├── core/          # exceptions.py, task_manager.py, validators.py
│   ├── automation/    # 8 pure-Python utility backends
│   ├── gui/           # main_window.py, sidebar.py, dashboard.py, theme.py, dialogs.py, components/, views/
│   ├── storage/       # database.py, history_manager.py, settings_manager.py
│   └── utils/         # file_hash.py, logger.py
├── tests/             # 21 test modules (107 tests total)
├── docs/              # architecture.md, installation.md, user_guide.md, developer_guide.md, testing.md
└── assets/icons/
```

## Installation & Execution (macOS M3 — Verified)

```bash
git clone <repository-url>
cd python-desktop-automation-suite
python3.14 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python main.py
```

Headless core & startup-recovery check:

```bash
.venv/bin/python main.py --check-core
```

## Packaging & Distribution (PyInstaller)

Build the macOS `arm64` bundle from [`automation_suite.spec`](automation_suite.spec):

```bash
.venv/bin/pyinstaller --noconfirm --clean automation_suite.spec
```

- **Outputs (`dist/`):** `dist/AutomationSuite.app` (ad-hoc signed only, not Apple Developer signed/notarized), `dist/AutomationSuite/AutomationSuite`, and `dist/AutomationSuite-0.1.0-macos-arm64.zip` (`SHA-256: bf0d1ba7c678f896ec2f859d1e1e37254d0c3126058c2be3dc1827eb571879ef`).
- **Windows 10/11 Packaging:** **UNVERIFIED** (not built or tested on Windows hardware).

See [`docs/installation.md`](docs/installation.md) and [`docs/user_guide.md`](docs/user_guide.md) for detailed instructions.

## Testing

Run the complete test suite (including all 14 live `@pytest.mark.gui` tests) in a normal desktop terminal:

```bash
.venv/bin/pytest -v
```

Run headless tests only:

```bash
.venv/bin/pytest -v -m "not gui"
```

- **Verified on macOS Apple Silicon M3 (`arm64`, Python `3.14.10`, Tcl/Tk `9.0.4`):** **`107 passed in 3.79s`** (`93` headless/E2E/packaging tests + `14` live `@pytest.mark.gui` tests).
- **Windows 10/11:** **UNVERIFIED** (compatible by design via `pathlib` and `sys.platform` guards, not yet tested on Windows hardware).

See [`docs/testing.md`](docs/testing.md) for the full test matrix.

## Limitations & Future Enhancements

- **Known limitations:** User-space `Path.resolve()` checks cannot eliminate OS-level TOCTOU race conditions; Backup & Restore performs full timestamped snapshots (not incremental deltas); the macOS `.app` bundle uses ad-hoc signing (`icon=None`); interactive desktop click-through of native `filedialog`/Finder actions and Windows hardware execution remain unverified.
- **Future enhancements:** Apple Developer signing/notarization and custom `.icns`/`.ico` app icons, Windows hardware verification, and optional incremental backup manifests.

## License & Author

Licensed under the [MIT License](LICENSE). Built as a portfolio-ready Python desktop software engineering project.
