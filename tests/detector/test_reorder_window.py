"""Unit tests for EventReorderWindow (Prompt P119)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from services.detector.reorder_window import EventReorderWindow


def _make_event(
    ts_completed: datetime,
    resource_id: str = "order-1",
    path: str = "/orders/{id}/payment",
    event_id: str | None = None,
) -> dict:
    ts_str = ts_completed.astimezone(UTC).isoformat().replace("+00:00", "Z")
    return {
        "event_id": event_id or str(uuid.uuid4()),
        "ts_received": ts_str,
        "ts_completed": ts_str,
        "subject": {"issuer": "auth", "sub": "cust-1", "role": "customer"},
        "session_id": "sess-1",
        "token_id": "tok-1",
        "operation": {"method": "POST", "path_template": path},
        "resource_type": "orders",
        "resource_id": resource_id,
        "status_code": 200,
    }


def test_inverted_arrival_released_chronologically_on_expiry() -> None:
    """Call B (t2) arriving before Call A (t1) within window_ms is released as [A, B]."""
    window = EventReorderWindow(window_ms=500)
    base_wall = datetime(2026, 10, 13, 9, 0, 0, tzinfo=UTC)
    t1 = base_wall + timedelta(milliseconds=100)
    t2 = base_wall + timedelta(milliseconds=200)

    call_a = _make_event(
        t1, path="/orders/{id}/address", event_id="00000000-0000-4000-8000-000000000001"
    )
    call_b = _make_event(
        t2, path="/orders/{id}/payment", event_id="00000000-0000-4000-8000-000000000002"
    )

    # Inverted network arrival: B arrives first, then A 50ms later
    assert window.push_event(call_b, now=base_wall) == []
    assert window.push_event(call_a, now=base_wall + timedelta(milliseconds=50)) == []
    assert window.buffered_count() == 2

    # Advance past 500ms window
    released = window.release_expired(now=base_wall + timedelta(milliseconds=600))
    assert [e["event_id"] for e in released] == [call_a["event_id"], call_b["event_id"]]
    assert window.buffered_count() == 0


def test_inverted_arrival_released_chronologically_via_watermark_and_flush() -> None:
    """Later event exceeding window_ms releases earlier inverted arrivals in t1, t2 order."""
    window = EventReorderWindow(window_ms=500)
    t1 = datetime(2026, 10, 13, 9, 0, 0, 100000, tzinfo=UTC)
    t2 = datetime(2026, 10, 13, 9, 0, 0, 200000, tzinfo=UTC)
    t3 = datetime(2026, 10, 13, 9, 0, 1, 0, tzinfo=UTC)

    call_a = _make_event(t1, path="/orders/{id}/address")
    call_b = _make_event(t2, path="/orders/{id}/payment")
    call_c = _make_event(t3, path="/orders/{id}/fulfill")

    now = datetime(2026, 10, 13, 9, 0, 1, tzinfo=UTC)
    assert window.push_event(call_b, now=now) == []
    assert window.push_event(call_a, now=now) == []

    # Pushing call_c (800ms+ after t1 and t2) releases call_a then call_b
    released = window.push_event(call_c, now=now)
    assert [e["event_id"] for e in released] == [call_a["event_id"], call_b["event_id"]]

    # Remaining call_c is drained on shutdown
    flushed = window.flush_all()
    assert [e["event_id"] for e in flushed] == [call_c["event_id"]]
    assert window.buffered_count() == 0


def test_tie_breaking_by_event_id_and_per_object_isolation() -> None:
    """Equal timestamps break ties by event_id, and separate objects buffer independently."""
    window = EventReorderWindow(window_ms=500)
    ts = datetime(2026, 10, 13, 9, 0, 0, tzinfo=UTC)
    ev_high = _make_event(
        ts, resource_id="order-1", event_id="ffffffff-ffff-4fff-8fff-ffffffffffff"
    )
    ev_low = _make_event(ts, resource_id="order-1", event_id="00000000-0000-4000-8000-000000000001")
    ev_other = _make_event(ts + timedelta(seconds=2), resource_id="order-2")

    window.push_event(ev_high, now=ts)
    window.push_event(ev_low, now=ts)
    # Event on order-2 does not force-expire order-1 events
    assert window.push_event(ev_other, now=ts) == []

    drained = window.flush_all()
    assert [e["event_id"] for e in drained] == [
        ev_low["event_id"],
        ev_high["event_id"],
        ev_other["event_id"],
    ]


def test_negative_window_rejected() -> None:
    """Negative window_ms raises ValueError."""
    with pytest.raises(ValueError):
        EventReorderWindow(window_ms=-1)
