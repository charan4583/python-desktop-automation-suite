# System Architecture (`ARCHITECTURE.md`)

## 1. Layered Design

The suite separates presentation, orchestration, business logic, and persistence so automation services never depend on Tkinter:

1. **GUI Layer (`src/automation_suite/gui/`):** `MainWindow`, `Sidebar`, `DashboardView`, `ThemeManager`, reusable `components/`, and per-module `views/`. All Tkinter calls execute strictly on the main thread.
2. **Core Layer (`src/automation_suite/core/`):**
   - `TaskManager`: Spawns daemon worker threads, passes `TaskContext` (`cancel_event`, `report_progress()`), and emits `TaskEvent` objects onto `queue.Queue`. `MainWindow._poll_task_events()` drains this queue every `50ms` via `root.after()`.
   - `validators.py`: Enforces `Path.resolve()` + `is_relative_to()` root boundaries, symlink rejection, self-nesting checks (`validate_not_self_nested()`), Windows-safe filename rules, and deterministic collision naming (`name (1).ext`).
3. **Automation Layer (`src/automation_suite/automation/`):** Eight pure-Python modules with zero `tkinter` imports (verified by `test_backends_have_zero_tkinter_imports`).
4. **Storage & Utilities (`storage/`, `utils/`):**
   - `SettingsManager`: Atomic JSON persistence (`mkstemp` + `fsync` + `os.replace`) in the OS app-data directory.
   - `Database` + `HistoryManager`: Thread-safe SQLite (`WAL` mode, `RLock`, `PRAGMA foreign_keys = ON`) for write-ahead operation journaling and crash recovery.
   - `file_hash.py` & `logger.py`: Chunked SHA-256 (`64 KB`) hashing and `RotatingFileHandler` logs.

## 2. Database Schema (`history.db`)

```text
operations
├── id            INTEGER PRIMARY KEY AUTOINCREMENT
├── module        TEXT NOT NULL
├── action_type   TEXT NOT NULL
├── status        TEXT NOT NULL   -- IN_PROGRESS | COMPLETED | PARTIAL | FAILED | CANCELLED | INTERRUPTED | ROLLING_BACK | ROLLED_BACK | ROLLBACK_PARTIAL
├── reversible    INTEGER NOT NULL DEFAULT 0
├── started_at    TEXT NOT NULL
├── ended_at      TEXT
└── summary_json  TEXT

operation_items
├── id            INTEGER PRIMARY KEY AUTOINCREMENT
├── operation_id  INTEGER NOT NULL REFERENCES operations(id) ON DELETE CASCADE
├── source_path   TEXT NOT NULL
├── dest_path     TEXT NOT NULL
├── file_size     INTEGER
├── mtime_ns      INTEGER
├── sha256        TEXT
├── item_status   TEXT NOT NULL   -- PENDING | SUCCESS | FAILED | SKIPPED | REVERTED | ROLLBACK_FAILED
└── error_message TEXT
```

## 3. Write-Ahead Journaling, Crash Recovery & Rollback

1. **Before mutation (`PENDING`):** `HistoryManager.record_pending_item()` snapshots `file_size`, `mtime_ns`, and `sha256` before touching disk.
2. **After mutation (`SUCCESS` / `FAILED`):** Destination existence/size (or absence for deletion) is verified before committing `SUCCESS`.
3. **Startup reconciliation (`reconcile_unfinished_operations()`):**
   - **Moves/Renames (`IN_PROGRESS`):** Promotes `PENDING` items whose destination exists with matching SHA-256 and absent source; flags interrupted cross-filesystem partial/duplicate copies as `FAILED` **without auto-deleting any file**.
   - **Permanent Deletions (`action_type='delete'`):** Never auto-retries; marks intact, absent, changed, or unreadable items `FAILED` for manual review.
   - **Backup/Restore (`action_type IN ('backup', 'restore')`):** Promotes verified copies; flags partial destination copies without auto-deleting.
   - **Interrupted Rollbacks (`ROLLING_BACK`):** Reconciles items already moved back to `source_path` with matching SHA-256 as `REVERTED` and allows resuming remaining `SUCCESS` items in reverse order (`ORDER BY id DESC`).
4. **TOCTOU Boundary:** `revalidate_before_mutation()` re-checks symlinks and boundaries right before each file write, while acknowledging that user-space Python cannot eliminate OS-level TOCTOU race conditions.
