# User Guide (`USER_GUIDE.md`)

## 1. Launching & Navigating

Launch the application from the project root:

```bash
.venv/bin/python main.py
```

Use the left sidebar to switch between **Dashboard**, the **8 automation utilities**, **Settings** (Light/Dark theme toggle + storage paths), and **About**. Keyboard shortcuts: `Ctrl+1` (Dashboard), `Ctrl+T` (Toggle Theme), `Ctrl+Q` (Safe Shutdown).

## 2. Safety Workflow Across Modules

- **Preview first:** Mutating utilities (`File Organizer`, `Batch Renamer`, `Extension Renamer`, `Backup & Restore` restore, `CSV & Text Processor`) let you preview changes before writing to disk.
- **Cancel safely:** Click **Cancel Task** in the bottom status bar during long scans or batches; completed items stay recorded and remaining items stop cleanly.
- **Undo Last Run:** Supported for reversible moves and renames (`File Organizer`, `Batch Renamer`, `Extension Renamer`). Rollback verifies each destination file's SHA-256 hash before moving it back and blocks rollback if the file was modified externally.

## 3. Utility Reference

1. **File Organizer:** Select a source folder, optionally add excluded extensions (e.g., `.tmp, .ds_store`) or enable subfolder scanning, click **Preview (Dry Run)**, review category counts, then click **Organize Files**. Existing filenames are never overwritten (`name (1).ext`).
2. **Batch File Renamer:** Select multiple files, configure prefixes, suffixes, find/replace, text removal, or `{name}`/`{num}` patterns, click **Preview Rename**, resolve any highlighted conflicts, and confirm **Rename Files**.
3. **Duplicate File Finder:** Scan a folder (size prefiltering + chunked SHA-256). Highlight rows and click **Toggle Selected Row** (or double-click) to mark copies for deletion. **Warning:** At least one verified copy per group is always preserved, and **permanent deletion cannot be undone via Undo Last Run**. Export reports anytime via **Export CSV** or **Export JSON**.
4. **Backup & Restore:** Select Source and Destination folders and click **Create Backup** to generate a timestamped snapshot (`backup_YYYYMMDD_HHMMSS`) with optional SHA-256 verification. To restore, choose a backup and target folder, pick **Skip (safe)** or **Keep both (rename)**, click **Preview Restore**, then confirm **Execute Restore**.
5. **Bulk File Extension Renamer:** Select a folder (with optional current-extension filter) or individual files, enter the new extension (e.g., `.md`), preview, and confirm. **Important:** Changing an extension only renames the file—it does **not** convert the actual file format.
6. **CSV & Text File Processor:** Choose a `.csv` or `.txt` file, set delimiter/encoding (`auto` tries `utf-8-sig`, `utf-8`, `cp1252`, `latin-1`), configure empty/duplicate row removal, column projection, or search/replace, click **Inspect & Preview**, then **Export Processed Copy...** to save to a new file (originals are never overwritten).
7. **Folder & File Search:** Enter a root folder and any combination of filename, extensions, min/max size, modified dates (`YYYY-MM-DD`), or text-content keyword, then click **Search**. Select any result to **Open Containing Folder** or export to CSV/JSON.
8. **Activity History & Task Manager:** Filter operations by module, status (`COMPLETED`, `PARTIAL`, `FAILED`, `CANCELLED`, `INTERRUPTED`), date range, or keyword; double-click any row for error details; roll back eligible reversible runs; or export history logs.

## 4. Common Errors & Solutions

- **"Destination file modified or replaced externally":** Rollback was blocked to protect your edits. Inspect the file manually before retrying.
- **"Cannot place directory inside itself":** Choose a Backup or Restore destination outside the source folder tree.
- **"Startup Recovery" warning on launch:** A previous session exited mid-operation. Open **Activity History** to review reconciled `INTERRUPTED` items.
