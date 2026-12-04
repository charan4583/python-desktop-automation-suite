"""Application bootstrap and core service wiring."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from automation_suite.config import AppPaths
from automation_suite.core.task_manager import TaskManager
from automation_suite.storage.database import Database
from automation_suite.storage.history_manager import HistoryManager
from automation_suite.storage.settings_manager import SettingsManager
from automation_suite.utils.logger import get_logger, setup_logging


class AutomationApp:
    """Initializes core services, logging, storage, and startup crash recovery."""

    def __init__(self, data_dir: Path | None = None) -> None:
        self.paths = AppPaths.from_data_dir(data_dir)
        self.paths.ensure_directories()
        self.logger = setup_logging(self.paths.logs_dir)
        self.app_logger = get_logger("app")

        self.settings = SettingsManager(self.paths.settings_path)
        self.database = Database(self.paths.db_path)
        self.history = HistoryManager(self.database)
        self.task_manager = TaskManager()

        self.startup_reconciliation: list[dict[str, Any]] = (
            self.history.reconcile_unfinished_operations()
        )
        self.app_logger.info(
            "Core initialized (data_dir=%s, reconciled=%d)",
            self.paths.data_dir,
            len(self.startup_reconciliation),
        )

    def run_gui(self) -> None:
        from automation_suite.gui.main_window import MainWindow

        window = MainWindow(self)
        window.run()

    def shutdown(self) -> None:
        self.database.close()
        self.app_logger.info("Application core shut down cleanly.")
