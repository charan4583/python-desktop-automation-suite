"""Unit tests for TaskManager, AutomationApp bootstrap, and main.py."""

from __future__ import annotations

import time
from pathlib import Path

import pytest

import main as app_entry
from automation_suite.app import AutomationApp
from automation_suite.core.task_manager import TaskContext, TaskManager


def test_task_manager_progress_and_completion() -> None:
    tm = TaskManager()

    def worker(ctx: TaskContext) -> str:
        ctx.report_progress(1, 2, "halfway")
        ctx.report_progress(2, 2, "done")
        return "ok"

    tid = tm.submit("sample", worker)
    tm.wait_for(tid, timeout=3.0)
    events = tm.drain_events()
    types = [e.event_type for e in events]
    assert types[0] == "started"
    assert "progress" in types
    assert types[-1] == "completed"
    assert events[-1].payload["result"] == "ok"


def test_task_manager_cancellation() -> None:
    tm = TaskManager()

    def slow_worker(ctx: TaskContext) -> None:
        for _ in range(50):
            ctx.check_cancelled()
            time.sleep(0.01)

    tid = tm.submit("cancel_test", slow_worker)
    time.sleep(0.03)
    assert tm.cancel(tid) is True
    tm.wait_for(tid, timeout=3.0)
    events = tm.drain_events()
    assert events[-1].event_type == "cancelled"


def test_task_manager_failure_event() -> None:
    tm = TaskManager()

    def failing_worker(ctx: TaskContext) -> None:
        raise RuntimeError("boom")

    tid = tm.submit("fail_test", failing_worker)
    tm.wait_for(tid, timeout=3.0)
    events = tm.drain_events()
    assert events[-1].event_type == "failed"
    assert events[-1].payload["error"] == "boom"


def test_automation_app_and_main_check_core(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    data_dir = tmp_path / "app_data"
    monkeypatch.setenv("AUTOMATION_SUITE_DATA_DIR", str(data_dir))

    app = AutomationApp()
    assert app.paths.db_path.exists()
    assert app.paths.settings_path.exists()
    app.shutdown()

    exit_code = app_entry.main(["--check-core"])
    assert exit_code == 0
    captured = capsys.readouterr()
    assert "Core OK" in captured.out
