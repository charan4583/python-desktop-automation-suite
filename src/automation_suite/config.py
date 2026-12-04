"""Application configuration and cross-platform data path resolution."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

APP_NAME = "AutomationSuite"
APP_TITLE = "Python Desktop Automation & GUI Utilities Suite"
APP_VERSION = "0.1.0"

DEFAULT_SETTINGS: dict[str, Any] = {
    "theme": "light",
    "recent_directories": [],
    "max_recent_directories": 10,
    "excluded_extensions": [".tmp", ".ds_store"],
    "confirm_destructive_actions": True,
}


def get_app_data_dir() -> Path:
    """Return the OS-appropriate user application data directory."""
    override = os.environ.get("AUTOMATION_SUITE_DATA_DIR")
    if override:
        return Path(override).expanduser().resolve()

    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_NAME
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA")
        base = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
        return base / APP_NAME

    xdg_data = os.environ.get("XDG_DATA_HOME")
    base = Path(xdg_data) if xdg_data else Path.home() / ".local" / "share"
    return base / APP_NAME


@dataclass(frozen=True)
class AppPaths:
    """Resolved filesystem paths used by the application."""

    data_dir: Path
    logs_dir: Path
    db_path: Path
    settings_path: Path

    @classmethod
    def from_data_dir(cls, data_dir: Path | None = None) -> AppPaths:
        root = (data_dir or get_app_data_dir()).resolve()
        return cls(
            data_dir=root,
            logs_dir=root / "logs",
            db_path=root / "history.db",
            settings_path=root / "settings.json",
        )

    def ensure_directories(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.logs_dir.mkdir(parents=True, exist_ok=True)
