"""SQLite-backed alert store re-exported from the canonical detector store."""

from __future__ import annotations

from services.detector.alert_store import SQLiteAlertStore

__all__ = [
    "SQLiteAlertStore",
]
