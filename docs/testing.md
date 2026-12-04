# Testing Strategy & Results (`TESTING.md`)

## 1. Test Organization & Markers

- **Headless Unit, Safety, Integration, E2E & Packaging Tests (93 tests):** Run in `tmp_path` temporary directories without requiring a display server.
- **Live GUI Integration Tests (`@pytest.mark.gui`, 14 tests):** Marked in `pyproject.toml` and executed against a single session-scoped `tk.Tk()` root (`tests/conftest.py`) and per-test `tk.Toplevel` windows.
- **Safety Rule:** Every destructive test runs exclusively inside isolated `tmp_path` directories—never against personal user folders.

## 2. Commands

Run the complete test suite (including all 14 `@pytest.mark.gui` tests) in normal macOS Terminal:

```bash
cd python-desktop-automation-suite
.venv/bin/pytest -v
```

Run headless tests only (for restricted environments without WindowServer):

```bash
.venv/bin/pytest -v -m "not gui"
```

## 3. Verified Test Results

- **Latest Full macOS Terminal Suite (`.venv/bin/pytest -v`, Python `3.14.10` `arm64`, Tcl/Tk `9.0.4`, `pytest 9.2.0`):** **`107 passed in 3.79s`** (`93` headless/E2E/packaging + `14` live `@pytest.mark.gui` tests).
- **Sandboxed Headless Suite (`.venv/bin/pytest -v -m "not gui"`):** **`93 passed, 14 deselected in 1.23s`**.
- **Windows 10/11:** **UNVERIFIED** (not yet tested on Windows hardware).

## 4. Test Suites Covered

| Test File | Scope |
| :--- | :--- |
| `tests/test_environment.py` | Python 3.14.10 `arm64`, Tcl/Tk 9.0.4, SQLite, live Tkinter smoke |
| `tests/test_config_and_logger.py` | Cross-platform `AppPaths`, rotating file logs |
| `tests/test_validators.py` | Filenames, Windows reserved names, symlinks, self-nesting, collisions |
| `tests/test_settings_and_database.py` | Atomic `settings.json`, corrupt recovery, SQLite schema & stats |
| `tests/test_history_and_recovery.py` | Write-ahead journal, SHA-256 rollback, crash recovery |
| `tests/test_phase3_audit.py` | Multi-threaded SQLite, full crash matrix, resumable rollback |
| `tests/test_task_manager.py` | Background workers, progress queue, cancellation, `main --check-core` |
| `tests/test_gui_shell.py` | Light/Dark themes, sidebar routes, contrast, responsive wrapping, polling, `Tooltip` destroy |
| `tests/test_file_organizer.py` | Module 1 dry-run, categories, collisions, exclusions, undo, GUI |
| `tests/test_batch_renamer.py` | Module 2 patterns, conflicts, reserved names, rollback, GUI |
| `tests/test_duplicate_finder.py` | Module 3 size prefilter, keeper preservation, tamper block, export, GUI |
| `tests/test_backup_manager.py` | Module 4 timestamped backup, self-nesting, restore conflicts, GUI |
| `tests/test_backup_manager_audit.py` | `verify_backup()`, tampered backup rejection, `ENOSPC`, restore cancel |
| `tests/test_bulk_extension_renamer.py` | Module 5 extension validation, conflicts, rollback, GUI |
| `tests/test_csv_text_processor.py` | Module 6 CSV/TXT streaming, encodings, atomic export, GUI |
| `tests/test_file_search.py` | Module 7 filters, streaming content, permissions, reveal, GUI |
| `tests/test_activity_history.py` | Module 8 `PARTIAL`/`PENDING` stats, filters, duration, export, GUI |
| `tests/test_phase6_integration.py` | Cross-module pipeline, AST Tkinter check, concurrency, GUI nav sync |
| `tests/test_phase7_qa.py` | 2 MB last-byte hash diff, 500-file organize/undo, Unicode, disappearing files, multi-crash recovery |
| `tests/test_packaging.py` | PyInstaller spec validation, frozen binary & `.app` `--check-core`, external data-dir isolation |
| `tests/test_phase9_e2e_modules_3_to_8.py` | Phase 9 full E2E lifecycles for Modules 3–8, frozen `.app` restart recovery, and live GUI integration |

## 5. Manual Verification Checklist (`dist/AutomationSuite.app`)

- [x] Run `.venv/bin/pytest -v` in normal macOS Terminal (`107 passed in 3.79s`, including all `14` `@pytest.mark.gui` tests).
- [x] **Module 1 (File Organizer):** **PASS** (`~/Desktop/automation_test`: folder selection & preview **PASS**, Organize Files execution & category moves **PASS**, Undo Last Run returning all 3 files **PASS**).
- [x] **Module 2 (Batch Renamer):** **PASS** (`~/Desktop/automation_test`: 3 files selected **PASS**, Preview Rename 3 ready / 0 conflicts / 0 skipped **PASS**, Execute Rename Op ID 2: 3 passed / 0 failed **PASS**, Undo Last Run restoring all 3 original filenames **PASS**).
- [ ] Optional: spot-check native `filedialog` pickers and **Open Containing Folder** (Finder reveal) inside `dist/AutomationSuite.app`.
- [ ] Run `.venv/bin/pytest -v` on Windows 10/11 hardware (currently **UNVERIFIED**).
