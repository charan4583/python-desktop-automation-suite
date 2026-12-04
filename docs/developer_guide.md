# Developer Guide (`DEVELOPER_GUIDE.md`)

## 1. Code Structure & Responsibilities

- `src/automation_suite/config.py`: Cross-platform `AppPaths` and `DEFAULT_SETTINGS`.
- `src/automation_suite/app.py`: Wires `AppPaths`, `setup_logging()`, `SettingsManager`, `Database`, `HistoryManager`, `TaskManager`, and runs startup reconciliation.
- `src/automation_suite/core/`:
  - `exceptions.py`: Domain exception hierarchy rooted at `AutomationSuiteError`.
  - `validators.py`: Filename, symlink, boundary, self-nesting, and collision helpers.
  - `task_manager.py`: Daemon worker threads, `TaskContext` cancellation, and `queue.Queue` event emission.
- `src/automation_suite/storage/`:
  - `database.py`: Thread-safe SQLite (`WAL` + `RLock`).
  - `history_manager.py`: Write-ahead journaling, startup crash recovery, and identity-verified rollback.
  - `settings_manager.py`: Atomic `settings.json` persistence.
- `src/automation_suite/automation/`: Pure-Python utility backends (zero `tkinter` imports).
- `src/automation_suite/gui/`: `MainWindow`, `Sidebar`, `DashboardView`, `ThemeManager`, reusable `components/`, and per-module `views/`.

## 2. Threading & UI Communication Contract

1. Heavy filesystem or data work runs inside `app.task_manager.submit(name, fn)`.
2. Worker functions accept `ctx: TaskContext`, call `ctx.check_cancelled()` regularly, and emit progress via `ctx.report_progress(current, total, message)`.
3. Workers **never** touch Tkinter widgets or `tk.Variable` instances.
4. `MainWindow._poll_task_events()` runs on the main thread every `50ms` via `root.after()`, draining `event_queue` and dispatching to registered view callbacks.
5. Every async view callback checks `if not self.winfo_exists(): return` before updating UI state.

## 3. How to Add a New Module

1. Create a pure-Python backend class in `src/automation_suite/automation/<module>.py` using `validators.py` and `HistoryManager`.
2. Create a `ttk.Frame` view in `src/automation_suite/gui/views/<module>_view.py` that submits work via `TaskManager` and guards callbacks with `winfo_exists()`.
3. Register the navigation key in `gui/sidebar.py` (`NAV_ITEMS`), mount the view in `gui/main_window.py`, and add a quick-launch card in `gui/dashboard.py` (`UTILITY_CARDS`).
4. Add unit, safety, and `@pytest.mark.gui` tests under `tests/`.

## 4. Coding & Testing Conventions

- Include `from __future__ import annotations` and PEP 484 type hints.
- Follow PEP 8 formatting and keep backends decoupled from `tkinter`.
- Use `pytest` `tmp_path` fixtures for all filesystem tests; never test against real user directories.
- GUI tests must use the session-scoped `gui_toplevel` fixture from `tests/conftest.py` for macOS Tk 9.0 stability.
