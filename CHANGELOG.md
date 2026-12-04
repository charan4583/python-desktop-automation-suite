# Changelog

All notable changes to the **Python Desktop Automation & GUI Utilities Suite** are documented in this file.

## [0.1.0] — 2026-12-04

### Added
- **Core Foundation (Phase 3):** Cross-platform `AppPaths`, rotating file logging, path/filename/symlink/self-nesting validators, atomic `settings.json` persistence, SQLite `WAL` database (`history.db`), write-ahead journaling, crash recovery, resumable SHA-256-verified rollback, and `TaskManager` worker-thread queue.
- **GUI Shell (Phase 4):** `MainWindow`, `Sidebar`, `DashboardView`, `SettingsView`, `AboutView`, Light/Dark `ThemeManager`, reusable `StatCard`/`ActionCard`/`Tooltip` widgets, and keyboard shortcuts.
- **Automation Modules 1–8 (Phase 5):**
  1. File Organizer (`file_organizer.py` + `file_organizer_view.py`)
  2. Batch File Renamer (`batch_renamer.py` + `batch_renamer_view.py`)
  3. Duplicate File Finder (`duplicate_finder.py` + `duplicate_finder_view.py`)
  4. Backup & Restore (`backup_manager.py` + `backup_restore_view.py`)
  5. Bulk File Extension Renamer (`bulk_extension_renamer.py` + `extension_renamer_view.py`)
  6. CSV & Text File Processor (`csv_text_processor.py` + `csv_text_processor_view.py`)
  7. Folder & File Search (`file_search.py` + `file_search_view.py`)
  8. Automation Task Manager & Activity History (`activity_history.py` + `activity_history_view.py`)
- **Integration, QA & Documentation (Phases 6–8):** Cross-module integration tests, 500-file and 2 MB stress tests, and full `README.md` + `docs/` guides.
- **Packaging & Release (Phase 9):** Added `automation_suite.spec` (PyInstaller `6.22.3` macOS `arm64` `.app` + onedir bundle), `main.py` frozen `sys.path` guard, `tests/test_packaging.py`, `tests/test_phase9_e2e_modules_3_to_8.py`, and distributable `dist/AutomationSuite-0.1.0-macos-arm64.zip` (verified `107 passed in 3.79s` on macOS ARM64).
- **Dashboard & Sidebar UI Polish (Phase 9):** Replaced macOS-overridden `tk.Button` sidebar items with high-contrast `tk.Label` items, added responsive `<Configure>` `wraplength` updates to `StatCard`/`ActionCard`, formatted `Operations by Module` as a 4-column grid, and wrapped `DashboardView` in a scrollable canvas.

### Fixed
- **macOS Tk 9.0 Lifecycle:** Consolidated `@pytest.mark.gui` tests onto a single session-scoped `tk.Tk()` root (`tests/conftest.py`), deferred startup alerts to `after_idle()`, eliminated stray `tk.Tk()` calls in `AboutView`, and added `winfo_exists()` / `<Destroy>` guards.
- **Duplicate Symlink Dereference:** Used `os.path.abspath()` when matching selected paths in `DuplicateFinder.delete_selected()` so symlinked targets cannot be misclassified as selecting their keeper.
- **Activity History Navigation & Stats:** Auto-refreshed `ActivityHistoryView` on sidebar navigation, separated `PARTIAL` and `IN_PROGRESS`/`PENDING` counts from `COMPLETED`, and added `Operations by Module` breakdown to `DashboardView`.
- **Bulk Extension Renamer Disappearing-File Guard:** Wrapped `safe_src.stat()` inside the per-item `try/except` block in `BulkExtensionRenamer.execute()` so a file removed between preview and execution records `FAILED` (`OperationStatus.PARTIAL`) instead of raising an uncaught `FileNotFoundError`.
