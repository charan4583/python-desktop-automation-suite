"""Phase 9 Packaging verification tests for the PyInstaller bundle."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
FROZEN_BIN = PROJECT_ROOT / "dist" / "AutomationSuite" / "AutomationSuite"
FROZEN_APP_BIN = (
    PROJECT_ROOT / "dist" / "AutomationSuite.app" / "Contents" / "MacOS" / "AutomationSuite"
)


def test_pyinstaller_spec_exists() -> None:
    spec = PROJECT_ROOT / "automation_suite.spec"
    assert spec.exists()
    content = spec.read_text(encoding="utf-8")
    assert "AutomationSuite" in content


def test_frozen_executable_core_and_storage_outside_bundle(
    tmp_path: Path,
) -> None:
    if not FROZEN_BIN.exists():
        pytest.skip("PyInstaller bundle not built in dist/")

    data_dir = tmp_path / "frozen_data"
    env = os.environ.copy()
    env["AUTOMATION_SUITE_DATA_DIR"] = str(data_dir)

    proc = subprocess.run(
        [str(FROZEN_BIN), "--check-core"],
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0, proc.stderr
    assert "Core OK" in proc.stdout
    assert (data_dir / "history.db").exists()
    assert (data_dir / "settings.json").exists()
    assert (data_dir / "logs" / "automation_suite.log").exists()


def test_frozen_app_bundle_core_check(tmp_path: Path) -> None:
    if not FROZEN_APP_BIN.exists():
        pytest.skip("macOS .app bundle not built in dist/")

    data_dir = tmp_path / "frozen_app_data"
    env = os.environ.copy()
    env["AUTOMATION_SUITE_DATA_DIR"] = str(data_dir)

    proc = subprocess.run(
        [str(FROZEN_APP_BIN), "--check-core"],
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0, proc.stderr
    assert "Core OK" in proc.stdout
