# Contributing Guidelines

Contributions are welcome! Please follow these standards to keep the project safe, modular, and easy to maintain:

1. **Keep backends pure Python:** Modules under `src/automation_suite/automation/`, `core/`, `storage/`, and `utils/` must never import `tkinter`.
2. **Safety first:** Never silently overwrite or auto-delete user files. Validate paths with `validators.py` and journal reversible mutations via `HistoryManager`.
3. **Coding style:** Follow PEP 8, use `from __future__ import annotations` and type hints, and keep functions focused.
4. **Testing:** Add `pytest` tests using `tmp_path` for any new feature or bug fix, and verify `.venv/bin/pytest -v` passes before opening a pull request.
5. **Documentation:** Update `README.md`, `CHANGELOG.md`, and relevant files in `docs/` when behavior changes.
