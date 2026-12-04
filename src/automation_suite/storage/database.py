"""SQLite database layer for transaction-based operation history."""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from automation_suite.core.exceptions import StorageError


class OperationStatus:
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    PARTIAL = "PARTIAL"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    INTERRUPTED = "INTERRUPTED"
    ROLLING_BACK = "ROLLING_BACK"
    ROLLED_BACK = "ROLLED_BACK"
    ROLLBACK_PARTIAL = "ROLLBACK_PARTIAL"


class ItemStatus:
    PENDING = "PENDING"
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"
    REVERTED = "REVERTED"
    ROLLBACK_FAILED = "ROLLBACK_FAILED"


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS operations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    module TEXT NOT NULL,
    action_type TEXT NOT NULL,
    status TEXT NOT NULL,
    reversible INTEGER NOT NULL DEFAULT 0,
    started_at TEXT NOT NULL,
    ended_at TEXT,
    summary_json TEXT
);

CREATE TABLE IF NOT EXISTS operation_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    operation_id INTEGER NOT NULL,
    source_path TEXT NOT NULL,
    dest_path TEXT NOT NULL,
    file_size INTEGER,
    mtime_ns INTEGER,
    sha256 TEXT,
    item_status TEXT NOT NULL,
    error_message TEXT,
    FOREIGN KEY (operation_id) REFERENCES operations(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_operations_status ON operations(status);
CREATE INDEX IF NOT EXISTS idx_operations_module ON operations(module);
CREATE INDEX IF NOT EXISTS idx_items_op_status ON operation_items(operation_id, item_status);
"""


class Database:
    """Thread-safe SQLite wrapper for operation and item journaling."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(
            str(self.db_path),
            check_same_thread=False,
        )
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA foreign_keys = ON;")
            self._conn.execute("PRAGMA journal_mode = WAL;")
            self._conn.executescript(SCHEMA_SQL)
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def create_operation(
        self,
        module: str,
        action_type: str,
        *,
        reversible: bool = False,
        status: str = OperationStatus.IN_PROGRESS,
    ) -> int:
        try:
            with self._lock:
                cur = self._conn.execute(
                    """
                    INSERT INTO operations (module, action_type, status, reversible, started_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (module, action_type, status, int(reversible), utc_now_iso()),
                )
                self._conn.commit()
                assert cur.lastrowid is not None
                return int(cur.lastrowid)
        except sqlite3.Error as exc:
            raise StorageError(f"Failed to create operation: {exc}") from exc

    def update_operation_status(
        self,
        operation_id: int,
        status: str,
        *,
        summary: dict[str, Any] | None = None,
        ended: bool = True,
    ) -> None:
        try:
            summary_json = json.dumps(summary) if summary is not None else None
            ended_at = utc_now_iso() if ended else None
            with self._lock:
                self._conn.execute(
                    """
                    UPDATE operations
                    SET status = ?,
                        ended_at = COALESCE(?, ended_at),
                        summary_json = COALESCE(?, summary_json)
                    WHERE id = ?
                    """,
                    (status, ended_at, summary_json, operation_id),
                )
                self._conn.commit()
        except sqlite3.Error as exc:
            raise StorageError(f"Failed to update operation {operation_id}: {exc}") from exc

    def add_operation_item(
        self,
        operation_id: int,
        source_path: str,
        dest_path: str,
        *,
        file_size: int | None = None,
        mtime_ns: int | None = None,
        sha256: str | None = None,
        item_status: str = ItemStatus.PENDING,
        error_message: str | None = None,
    ) -> int:
        try:
            with self._lock:
                cur = self._conn.execute(
                    """
                    INSERT INTO operation_items (
                        operation_id, source_path, dest_path,
                        file_size, mtime_ns, sha256, item_status, error_message
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        operation_id,
                        source_path,
                        dest_path,
                        file_size,
                        mtime_ns,
                        sha256,
                        item_status,
                        error_message,
                    ),
                )
                self._conn.commit()
                assert cur.lastrowid is not None
                return int(cur.lastrowid)
        except sqlite3.Error as exc:
            raise StorageError(f"Failed to add operation item: {exc}") from exc

    def update_item_status(
        self,
        item_id: int,
        item_status: str,
        *,
        error_message: str | None = None,
    ) -> None:
        try:
            with self._lock:
                self._conn.execute(
                    """
                    UPDATE operation_items
                    SET item_status = ?, error_message = ?
                    WHERE id = ?
                    """,
                    (item_status, error_message, item_id),
                )
                self._conn.commit()
        except sqlite3.Error as exc:
            raise StorageError(f"Failed to update item {item_id}: {exc}") from exc

    def get_operation(self, operation_id: int) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM operations WHERE id = ?",
                (operation_id,),
            ).fetchone()
            return dict(row) if row else None

    def list_operations(
        self,
        *,
        module: str | None = None,
        status: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        query = "SELECT * FROM operations WHERE 1=1"
        params: list[Any] = []
        if module:
            query += " AND module = ?"
            params.append(module)
        if status:
            query += " AND status = ?"
            params.append(status)
        query += " ORDER BY id DESC LIMIT ?"
        params.append(limit)
        with self._lock:
            rows = self._conn.execute(query, params).fetchall()
            return [dict(row) for row in rows]

    def get_operation_items(
        self,
        operation_id: int,
        *,
        statuses: tuple[str, ...] | None = None,
        descending: bool = False,
    ) -> list[dict[str, Any]]:
        query = "SELECT * FROM operation_items WHERE operation_id = ?"
        params: list[Any] = [operation_id]
        if statuses:
            placeholders = ",".join("?" for _ in statuses)
            query += f" AND item_status IN ({placeholders})"
            params.extend(statuses)
        query += " ORDER BY id DESC" if descending else " ORDER BY id ASC"
        with self._lock:
            rows = self._conn.execute(query, params).fetchall()
            return [dict(row) for row in rows]

    def get_unfinished_operations(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM operations
                WHERE status IN (?, ?)
                ORDER BY id ASC
                """,
                (OperationStatus.IN_PROGRESS, OperationStatus.ROLLING_BACK),
            ).fetchall()
            return [dict(row) for row in rows]

    def list_operations_filtered(
        self,
        *,
        module: str | None = None,
        status: str | None = None,
        action_type: str | None = None,
        search_query: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        query = "SELECT * FROM operations WHERE 1=1"
        params: list[Any] = []
        if module:
            query += " AND module = ?"
            params.append(module)
        if status:
            query += " AND status = ?"
            params.append(status)
        if action_type:
            query += " AND action_type = ?"
            params.append(action_type)
        if date_from:
            query += " AND substr(started_at, 1, 10) >= ?"
            params.append(date_from)
        if date_to:
            query += " AND substr(started_at, 1, 10) <= ?"
            params.append(date_to)
        if search_query:
            like = f"%{search_query}%"
            query += " AND (module LIKE ? OR action_type LIKE ? OR status LIKE ? OR COALESCE(summary_json, '') LIKE ?)"
            params.extend([like, like, like, like])
        query += " ORDER BY id DESC LIMIT ?"
        params.append(limit)
        with self._lock:
            rows = self._conn.execute(query, params).fetchall()
            return [dict(row) for row in rows]

    def get_dashboard_stats(self) -> dict[str, int]:
        with self._lock:
            total_ops = self._conn.execute(
                "SELECT COUNT(*) FROM operations WHERE status = ?",
                (OperationStatus.COMPLETED,),
            ).fetchone()[0]
            total_items = self._conn.execute(
                "SELECT COUNT(*) FROM operation_items WHERE item_status = ?",
                (ItemStatus.SUCCESS,),
            ).fetchone()[0]
            organized_items = self._conn.execute(
                """
                SELECT COUNT(*) FROM operation_items oi
                JOIN operations o ON o.id = oi.operation_id
                WHERE o.module = 'file_organizer' AND oi.item_status = ?
                """,
                (ItemStatus.SUCCESS,),
            ).fetchone()[0]
            return {
                "total_operations": int(total_ops),
                "total_files_processed": int(total_items),
                "files_organized": int(organized_items),
            }

    def get_extended_dashboard_stats(self) -> dict[str, Any]:
        with self._lock:
            base = self.get_dashboard_stats()
            partial_ops = self._conn.execute(
                "SELECT COUNT(*) FROM operations WHERE status = ?",
                (OperationStatus.PARTIAL,),
            ).fetchone()[0]
            failed_ops = self._conn.execute(
                "SELECT COUNT(*) FROM operations WHERE status = ?",
                (OperationStatus.FAILED,),
            ).fetchone()[0]
            cancelled_ops = self._conn.execute(
                "SELECT COUNT(*) FROM operations WHERE status = ?",
                (OperationStatus.CANCELLED,),
            ).fetchone()[0]
            interrupted_ops = self._conn.execute(
                "SELECT COUNT(*) FROM operations WHERE status = ?",
                (OperationStatus.INTERRUPTED,),
            ).fetchone()[0]
            in_progress_ops = self._conn.execute(
                "SELECT COUNT(*) FROM operations WHERE status IN (?, 'PENDING')",
                (OperationStatus.IN_PROGRESS,),
            ).fetchone()[0]
            total_all = self._conn.execute("SELECT COUNT(*) FROM operations").fetchone()[0]
            module_rows = self._conn.execute(
                "SELECT module, COUNT(*) AS cnt FROM operations GROUP BY module"
            ).fetchall()
            return {
                **base,
                "partial_operations": int(partial_ops),
                "failed_operations": int(failed_ops),
                "cancelled_operations": int(cancelled_ops),
                "interrupted_operations": int(interrupted_ops),
                "in_progress_operations": int(in_progress_ops),
                "total_all_operations": int(total_all),
                "by_module": {str(r["module"]): int(r["cnt"]) for r in module_rows},
            }
