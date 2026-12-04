"""Unit tests for config.py and utils/logger.py."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from automation_suite.config import AppPaths, get_app_data_dir
from automation_suite.utils.logger import LOGGER_NAME, get_logger, setup_logging


def test_app_paths_env_override(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    custom = tmp_path / "custom_data"
    monkeypatch.setenv("AUTOMATION_SUITE_DATA_DIR", str(custom))
    resolved = get_app_data_dir()
    assert resolved == custom.resolve()

    paths = AppPaths.from_data_dir()
    paths.ensure_directories()
    assert paths.data_dir.is_dir()
    assert paths.logs_dir.is_dir()
    assert paths.db_path == custom.resolve() / "history.db"
    assert paths.settings_path == custom.resolve() / "settings.json"


def test_setup_logging_writes_file_without_duplicate_handlers(tmp_path: Path) -> None:
    root_logger = logging.getLogger(LOGGER_NAME)
    for handler in list(root_logger.handlers):
        root_logger.removeHandler(handler)
        handler.close()

    logs_dir = tmp_path / "logs"
    logger1 = setup_logging(logs_dir)
    handler_count = len(logger1.handlers)
    logger2 = setup_logging(logs_dir)

    assert logger1 is logger2
    assert len(logger2.handlers) == handler_count

    child = get_logger("test_component")
    child.info("Phase 3 logging verification message")
    for handler in logger1.handlers:
        handler.flush()

    log_file = logs_dir / "automation_suite.log"
    assert log_file.exists()
    content = log_file.read_text(encoding="utf-8")
    assert "Phase 3 logging verification message" in content
