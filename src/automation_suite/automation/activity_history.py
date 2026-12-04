"""Module 8: Automation Task Manager & Activity History service (zero Tkinter imports)."""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from automation_suite.core.exceptions import (
    CollisionError,
    PathSafetyError,
    ValidationError,
)
from automation_suite.core.validators import resolve_collision_path, validate_filename
from automation_suite.storage.database import Database, ItemStatus
from automation_suite.storage.history_manager import HistoryManager


@dataclass
class ActivityRecord:
    id: int
    module: str
    action_type: str
    status: str
    reversible: bool
    started_at: str
    ended_at: str | None
    duration_seconds: float | None
    summary: dict[str, Any] = field(default_factory=dict)
    item_count: int = 0
    error_count: int = 0
    sample_errors: list[str] = field(default_factory=list)


@dataclass
class ActivityStatistics:
    total_all: int
    completed: int
    partial: int
    failed: int
    cancelled: int
    interrupted: int
    in_progress: int
    files_processed: int
    files_organized: int
    by_module: dict[str, int] = field(default_factory=dict)


def compute_duration_seconds(started_at: str, ended_at: str | None) -> float | None:
    """Compute elapsed seconds between ISO-8601 timestamps."""
    if not ended_at:
        return None
    try:
        start_dt = datetime.fromisoformat(started_at)
        end_dt = datetime.fromisoformat(ended_at)
        return max(0.0, (end_dt - start_dt).total_seconds())
    except ValueError:
        return None


class ActivityHistoryService:
    """Queries, aggregates, and exports SQLite operation history safely."""

    def __init__(self, database: Database, history: HistoryManager) -> None:
        self.db = database
        self.history = history

    def query_operations(
        self,
        *,
        module: str | None = None,
        status: str | None = None,
        action_type: str | None = None,
        search_query: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
        limit: int = 200,
    ) -> list[ActivityRecord]:
        for label, d_val in (("date_from", date_from), ("date_to", date_to)):
            if d_val:
                try:
                    datetime.strptime(d_val, "%Y-%m-%d")
                except ValueError as exc:
                    raise ValidationError(f"Invalid {label} format (expected YYYY-MM-DD).") from exc

        rows = self.db.list_operations_filtered(
            module=module or None,
            status=status or None,
            action_type=action_type or None,
            search_query=search_query or None,
            date_from=date_from or None,
            date_to=date_to or None,
            limit=limit,
        )

        records: list[ActivityRecord] = []
        for row in rows:
            op_id = int(row["id"])
            items = self.db.get_operation_items(op_id)
            err_msgs = [
                str(it["error_message"])
                for it in items
                if it["item_status"] in {ItemStatus.FAILED, ItemStatus.ROLLBACK_FAILED}
                and it["error_message"]
            ]
            summary: dict[str, Any] = {}
            if row["summary_json"]:
                try:
                    parsed = json.loads(row["summary_json"])
                    if isinstance(parsed, dict):
                        summary = parsed
                except json.JSONDecodeError:
                    summary = {}

            records.append(
                ActivityRecord(
                    id=op_id,
                    module=str(row["module"]),
                    action_type=str(row["action_type"]),
                    status=str(row["status"]),
                    reversible=bool(row["reversible"]),
                    started_at=str(row["started_at"]),
                    ended_at=row["ended_at"],
                    duration_seconds=compute_duration_seconds(
                        str(row["started_at"]),
                        row["ended_at"],
                    ),
                    summary=summary,
                    item_count=len(items),
                    error_count=len(err_msgs),
                    sample_errors=err_msgs[:5],
                )
            )
        return records

    def get_operation_details(self, operation_id: int) -> dict[str, Any]:
        op = self.db.get_operation(operation_id)
        if op is None:
            raise ValidationError(f"Operation #{operation_id} not found.")
        items = self.db.get_operation_items(operation_id)
        return {
            "operation": op,
            "duration_seconds": compute_duration_seconds(op["started_at"], op["ended_at"]),
            "items": items,
        }

    def get_statistics(self) -> ActivityStatistics:
        raw = self.db.get_extended_dashboard_stats()
        return ActivityStatistics(
            total_all=int(raw["total_all_operations"]),
            completed=int(raw["total_operations"]),
            partial=int(raw["partial_operations"]),
            failed=int(raw["failed_operations"]),
            cancelled=int(raw["cancelled_operations"]),
            interrupted=int(raw["interrupted_operations"]),
            in_progress=int(raw["in_progress_operations"]),
            files_processed=int(raw["total_files_processed"]),
            files_organized=int(raw["files_organized"]),
            by_module=dict(raw["by_module"]),
        )

    @staticmethod
    def export_history(
        records: list[ActivityRecord],
        output_path: Path,
        *,
        fmt: str = "csv",
        allow_rename_on_collision: bool = False,
    ) -> Path:
        if output_path.is_symlink():
            raise PathSafetyError(f"Export path cannot be a symlink: {output_path}")
        validate_filename(output_path.name)

        resolved_out = output_path.resolve()
        if resolved_out.exists():
            if allow_rename_on_collision:
                resolved_out = resolve_collision_path(resolved_out)
            else:
                raise CollisionError(f"Export destination already exists: {resolved_out.name}")

        resolved_out.parent.mkdir(parents=True, exist_ok=True)
        fmt_clean = fmt.lower().strip()

        if fmt_clean == "csv":
            with resolved_out.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.writer(handle)
                writer.writerow(
                    [
                        "operation_id",
                        "module",
                        "action_type",
                        "status",
                        "reversible",
                        "started_at",
                        "ended_at",
                        "duration_seconds",
                        "item_count",
                        "error_count",
                    ]
                )
                for r in records:
                    writer.writerow(
                        [
                            r.id,
                            r.module,
                            r.action_type,
                            r.status,
                            r.reversible,
                            r.started_at,
                            r.ended_at or "",
                            f"{r.duration_seconds:.3f}" if r.duration_seconds is not None else "",
                            r.item_count,
                            r.error_count,
                        ]
                    )
            return resolved_out

        if fmt_clean == "json":
            payload = {
                "record_count": len(records),
                "operations": [
                    {
                        "id": r.id,
                        "module": r.module,
                        "action_type": r.action_type,
                        "status": r.status,
                        "reversible": r.reversible,
                        "started_at": r.started_at,
                        "ended_at": r.ended_at,
                        "duration_seconds": r.duration_seconds,
                        "item_count": r.item_count,
                        "error_count": r.error_count,
                        "summary": r.summary,
                    }
                    for r in records
                ],
            }
            resolved_out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
            return resolved_out

        raise ValidationError(f"Unsupported export format: {fmt}")
