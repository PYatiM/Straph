"""Persistent SQLite review queue for Rule R4 unmodeled operations."""

from __future__ import annotations

import sqlite3
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

VALID_DISPOSITIONS = frozenset({"pending", "promoted", "rejected"})


class ReviewQueueRepository:
    """Thread-safe SQLite repository tracking R4 unmodeled operations for review."""

    def __init__(self, db_path: str | Path = ":memory:") -> None:
        self.db_path = str(db_path)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_db()

    def _init_db(self) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS unmodeled_operations (
                    op_id TEXT PRIMARY KEY,
                    method TEXT NOT NULL,
                    path_template TEXT NOT NULL,
                    hit_count INTEGER NOT NULL DEFAULT 1,
                    first_seen TEXT NOT NULL,
                    last_seen TEXT NOT NULL,
                    disposition TEXT NOT NULL DEFAULT 'pending'
                        CHECK (disposition IN ('pending', 'promoted', 'rejected'))
                )
                """
            )

    def enqueue_unmodeled(self, event: dict[str, Any]) -> None:
        """Insert a new unmodeled operation or increment hit_count if already queued."""
        op = event.get("operation", {})
        method = str(op.get("method", "GET")).strip().upper()
        path_template = str(op.get("path_template", "/")).strip()
        op_id = f"{method} {path_template}"
        ts = str(
            event.get("ts_completed")
            or event.get("ts_received")
            or datetime.now(UTC).isoformat().replace("+00:00", "Z")
        )

        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO unmodeled_operations (
                    op_id, method, path_template, hit_count, first_seen, last_seen, disposition
                )
                VALUES (?, ?, ?, 1, ?, ?, 'pending')
                ON CONFLICT(op_id) DO UPDATE SET
                    hit_count = unmodeled_operations.hit_count + 1,
                    last_seen = excluded.last_seen
                """,
                (op_id, method, path_template, ts, ts),
            )

    def get_pending_reviews(self) -> list[dict[str, Any]]:
        """Return all unmodeled operations with disposition == 'pending'."""
        with self._lock:
            cursor = self._conn.execute(
                """
                SELECT op_id, method, path_template, hit_count, first_seen, last_seen, disposition
                FROM unmodeled_operations
                WHERE disposition = 'pending'
                ORDER BY hit_count DESC, last_seen DESC
                """
            )
            return [dict(row) for row in cursor.fetchall()]

    def get_operation(self, op_id: str) -> dict[str, Any] | None:
        """Return a single unmodeled operation record by op_id if present."""
        with self._lock:
            cursor = self._conn.execute(
                """
                SELECT op_id, method, path_template, hit_count, first_seen, last_seen, disposition
                FROM unmodeled_operations
                WHERE op_id = ?
                """,
                (op_id,),
            )
            row = cursor.fetchone()
            return dict(row) if row is not None else None

    def update_disposition(self, op_id: str, disposition: str) -> None:
        """Update disposition ('pending', 'promoted', or 'rejected') for an operation."""
        if disposition not in VALID_DISPOSITIONS:
            raise ValueError(
                f"Invalid disposition '{disposition}'; expected one of {sorted(VALID_DISPOSITIONS)}"
            )
        with self._lock, self._conn:
            self._conn.execute(
                """
                UPDATE unmodeled_operations
                SET disposition = ?
                WHERE op_id = ?
                """,
                (disposition, op_id),
            )

    def close(self) -> None:
        """Close the underlying SQLite connection."""
        with self._lock:
            self._conn.close()
