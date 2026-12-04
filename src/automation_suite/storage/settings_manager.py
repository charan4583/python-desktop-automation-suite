"""Atomic JSON persistence for user settings and preferences."""

from __future__ import annotations

import copy
import json
import os
import tempfile
from pathlib import Path
from typing import Any

from automation_suite.config import DEFAULT_SETTINGS
from automation_suite.utils.logger import get_logger

logger = get_logger("storage.settings")


class SettingsManager:
    """Loads and atomically saves application preferences in settings.json."""

    def __init__(self, settings_path: Path) -> None:
        self.settings_path = settings_path
        self.settings_path.parent.mkdir(parents=True, exist_ok=True)
        self._data: dict[str, Any] = copy.deepcopy(DEFAULT_SETTINGS)
        self.load()

    def load(self) -> dict[str, Any]:
        if not self.settings_path.exists():
            self._data = copy.deepcopy(DEFAULT_SETTINGS)
            self.save()
            return self.all()

        try:
            raw = self.settings_path.read_text(encoding="utf-8")
            parsed = json.loads(raw)
            if not isinstance(parsed, dict):
                raise ValueError("Settings root must be a JSON object.")
            merged = copy.deepcopy(DEFAULT_SETTINGS)
            merged.update(parsed)
            self._data = merged
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            logger.warning(
                "Corrupt or unreadable settings.json (%s); resetting to defaults.",
                exc,
            )
            backup = self.settings_path.with_suffix(".json.corrupt")
            try:
                if self.settings_path.exists():
                    os.replace(self.settings_path, backup)
            except OSError:
                pass
            self._data = copy.deepcopy(DEFAULT_SETTINGS)
            self.save()
        return self.all()

    def save(self) -> None:
        fd, tmp_name = tempfile.mkstemp(
            dir=str(self.settings_path.parent),
            prefix=".settings_",
            suffix=".tmp",
        )
        tmp_path = Path(tmp_name)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(self._data, handle, indent=2)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_path, self.settings_path)
        finally:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)

    def get(self, key: str, default: Any = None) -> Any:
        return self._data.get(key, default)

    def set(self, key: str, value: Any, *, persist: bool = True) -> None:
        self._data[key] = value
        if persist:
            self.save()

    def all(self) -> dict[str, Any]:
        return copy.deepcopy(self._data)

    def add_recent_directory(self, directory: str | Path) -> None:
        path_str = str(Path(directory).resolve())
        recent: list[str] = [
            d for d in self._data.get("recent_directories", []) if d != path_str
        ]
        recent.insert(0, path_str)
        max_items = int(self._data.get("max_recent_directories", 10))
        self._data["recent_directories"] = recent[:max_items]
        self.save()
