"""Unit tests for SettingsManager and Database."""

from __future__ import annotations

from pathlib import Path

from automation_suite.storage.database import Database, ItemStatus, OperationStatus
from automation_suite.storage.settings_manager import SettingsManager


def test_settings_manager_persistence_and_corrupt_recovery(tmp_path: Path) -> None:
    settings_path = tmp_path / "settings.json"
    sm = SettingsManager(settings_path)
    assert sm.get("theme") == "light"

    sm.set("theme", "dark")
    dir_a = tmp_path / "dir_a"
    dir_a.mkdir()
    sm.add_recent_directory(dir_a)

    reloaded = SettingsManager(settings_path)
    assert reloaded.get("theme") == "dark"
    assert reloaded.get("recent_directories") == [str(dir_a.resolve())]

    # Simulate corrupt JSON file
    settings_path.write_text("{broken json", encoding="utf-8")
    recovered = SettingsManager(settings_path)
    assert recovered.get("theme") == "light"
    assert (tmp_path / "settings.json.corrupt").exists()


def test_database_operations_and_dashboard_stats(tmp_path: Path) -> None:
    db = Database(tmp_path / "history.db")
    try:
        op_id = db.create_operation("file_organizer", "organize", reversible=True)
        item_id = db.add_operation_item(
            op_id,
            "/tmp/a.txt",
            "/tmp/Docs/a.txt",
            file_size=12,
            sha256="abc",
            item_status=ItemStatus.PENDING,
        )
        db.update_item_status(item_id, ItemStatus.SUCCESS)
        db.update_operation_status(op_id, OperationStatus.COMPLETED, summary={"moved": 1})

        ops = db.list_operations(module="file_organizer")
        assert len(ops) == 1
        assert ops[0]["status"] == OperationStatus.COMPLETED

        stats = db.get_dashboard_stats()
        assert stats == {
            "total_operations": 1,
            "total_files_processed": 1,
            "files_organized": 1,
        }
    finally:
        db.close()
