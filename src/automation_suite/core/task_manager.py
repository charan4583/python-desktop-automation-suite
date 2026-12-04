"""Thread-safe background task runner with queue-based UI event bridge."""

from __future__ import annotations

import queue
import threading
import uuid
from dataclasses import dataclass
from typing import Any, Callable

from automation_suite.core.exceptions import TaskCancelledError
from automation_suite.utils.logger import get_logger

logger = get_logger("core.task_manager")


@dataclass(frozen=True)
class TaskEvent:
    """Message emitted by a worker thread for main-thread UI consumption."""

    task_id: str
    event_type: str  # 'started' | 'progress' | 'completed' | 'failed' | 'cancelled'
    payload: dict[str, Any]


class TaskContext:
    """Execution context passed into background worker callables."""

    def __init__(self, task_id: str, event_queue: queue.Queue[TaskEvent]) -> None:
        self.task_id = task_id
        self.cancel_event = threading.Event()
        self._queue = event_queue

    @property
    def is_cancelled(self) -> bool:
        return self.cancel_event.is_set()

    def check_cancelled(self) -> None:
        if self.cancel_event.is_set():
            raise TaskCancelledError("Operation cancelled by user.")

    def report_progress(self, current: int, total: int, message: str = "") -> None:
        percent = (current / total * 100.0) if total > 0 else 0.0
        self._queue.put(
            TaskEvent(
                task_id=self.task_id,
                event_type="progress",
                payload={
                    "current": current,
                    "total": total,
                    "percent": percent,
                    "message": message,
                },
            )
        )


class TaskManager:
    """Runs background tasks off the Tkinter main thread and bridges events via Queue."""

    def __init__(self) -> None:
        self.event_queue: queue.Queue[TaskEvent] = queue.Queue()
        self._lock = threading.Lock()
        self._contexts: dict[str, TaskContext] = {}
        self._threads: dict[str, threading.Thread] = {}

    def submit(
        self,
        name: str,
        fn: Callable[[TaskContext], Any],
    ) -> str:
        task_id = f"{name}-{uuid.uuid4().hex[:8]}"
        ctx = TaskContext(task_id=task_id, event_queue=self.event_queue)

        def _runner() -> None:
            self.event_queue.put(
                TaskEvent(task_id=task_id, event_type="started", payload={"name": name})
            )
            try:
                result = fn(ctx)
                if ctx.is_cancelled:
                    self.event_queue.put(
                        TaskEvent(task_id=task_id, event_type="cancelled", payload={"result": result})
                    )
                else:
                    self.event_queue.put(
                        TaskEvent(task_id=task_id, event_type="completed", payload={"result": result})
                    )
            except TaskCancelledError:
                logger.info("Task %s cancelled.", task_id)
                self.event_queue.put(
                    TaskEvent(task_id=task_id, event_type="cancelled", payload={})
                )
            except Exception as exc:  # noqa: BLE001
                logger.exception("Task %s failed: %s", task_id, exc)
                self.event_queue.put(
                    TaskEvent(
                        task_id=task_id,
                        event_type="failed",
                        payload={"error": str(exc), "exception_type": type(exc).__name__},
                    )
                )
            finally:
                with self._lock:
                    self._contexts.pop(task_id, None)
                    self._threads.pop(task_id, None)

        thread = threading.Thread(target=_runner, name=f"worker-{task_id}", daemon=True)
        with self._lock:
            self._contexts[task_id] = ctx
            self._threads[task_id] = thread
        thread.start()
        return task_id

    def cancel(self, task_id: str) -> bool:
        with self._lock:
            ctx = self._contexts.get(task_id)
        if ctx is None:
            return False
        ctx.cancel_event.set()
        return True

    def is_running(self, task_id: str) -> bool:
        with self._lock:
            thread = self._threads.get(task_id)
        return thread is not None and thread.is_alive()

    def active_task_ids(self) -> list[str]:
        with self._lock:
            return [tid for tid, t in self._threads.items() if t.is_alive()]

    def drain_events(self) -> list[TaskEvent]:
        events: list[TaskEvent] = []
        while True:
            try:
                events.append(self.event_queue.get_nowait())
            except queue.Empty:
                break
        return events

    def wait_for(self, task_id: str, timeout: float | None = None) -> None:
        with self._lock:
            thread = self._threads.get(task_id)
        if thread is not None:
            thread.join(timeout=timeout)
