"""Unit tests for ReviewQueueRepository (Prompt P122)."""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest

from services.detector.review_queue import ReviewQueueRepository


def _make_unmodeled_event(method: str, path_template: str, ts: str) -> dict:
    return {
        "event_id": str(uuid.uuid4()),
        "ts_received": ts,
        "ts_completed": ts,
        "subject": {"issuer": "auth", "sub": "user-1", "role": "customer"},
        "session_id": "sess-1",
        "token_id": "tok-1",
        "operation": {"method": method, "path_template": path_template},
        "resource_type": "admin",
        "resource_id": "cfg-1",
        "status_code": 404,
    }


def test_enqueue_increments_hit_count_and_updates_last_seen(tmp_path: Path) -> None:
    """Repeated unmodeled events increment hit_count while preserving first_seen."""
    db_file = tmp_path / "review_queue.db"
    repo = ReviewQueueRepository(db_file)
    try:
        ev1 = _make_unmodeled_event("POST", "/admin/debug", "2026-10-13T09:00:00Z")
        ev2 = _make_unmodeled_event("POST", "/admin/debug", "2026-10-13T09:05:00Z")
        ev3 = _make_unmodeled_event("GET", "/internal/metrics", "2026-10-13T09:02:00Z")

        repo.enqueue_unmodeled(ev1)
        repo.enqueue_unmodeled(ev2)
        repo.enqueue_unmodeled(ev3)

        pending = repo.get_pending_reviews()
        assert len(pending) == 2
        assert pending[0]["op_id"] == "POST /admin/debug"
        assert pending[0]["hit_count"] == 2
        assert pending[0]["first_seen"] == "2026-10-13T09:00:00Z"
        assert pending[0]["last_seen"] == "2026-10-13T09:05:00Z"
        assert pending[0]["disposition"] == "pending"

        assert pending[1]["op_id"] == "GET /internal/metrics"
        assert pending[1]["hit_count"] == 1
    finally:
        repo.close()


def test_update_disposition_filters_pending_and_persists(tmp_path: Path) -> None:
    """Updating disposition to promoted or rejected removes op from pending reviews."""
    db_file = tmp_path / "review_queue.db"
    repo = ReviewQueueRepository(db_file)
    try:
        repo.enqueue_unmodeled(
            _make_unmodeled_event("POST", "/beta/export", "2026-10-13T09:00:00Z")
        )
        repo.enqueue_unmodeled(_make_unmodeled_event("DELETE", "/tmp/nuke", "2026-10-13T09:01:00Z"))

        repo.update_disposition("POST /beta/export", "promoted")
        repo.update_disposition("DELETE /tmp/nuke", "rejected")

        assert repo.get_pending_reviews() == []
        promoted = repo.get_operation("POST /beta/export")
        rejected = repo.get_operation("DELETE /tmp/nuke")
        assert promoted is not None and promoted["disposition"] == "promoted"
        assert rejected is not None and rejected["disposition"] == "rejected"
    finally:
        repo.close()


def test_invalid_disposition_raises_value_error() -> None:
    """Unsupported disposition strings raise ValueError."""
    repo = ReviewQueueRepository(":memory:")
    try:
        repo.enqueue_unmodeled(_make_unmodeled_event("GET", "/unknown", "2026-10-13T09:00:00Z"))
        with pytest.raises(ValueError):
            repo.update_disposition("GET /unknown", "approved")
    finally:
        repo.close()
