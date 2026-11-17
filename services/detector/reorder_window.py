"""Sliding priority queue reorder window for late-arriving API events."""

from __future__ import annotations

import heapq
from datetime import UTC, datetime
from typing import Any

DEFAULT_REORDER_WINDOW_MS = 500


def _parse_ts(value: Any) -> datetime:
    """Parse an ISO-8601 timestamp string into a UTC-aware datetime."""
    if isinstance(value, datetime):
        return value if value.tzinfo is not None else value.replace(tzinfo=UTC)
    if isinstance(value, str) and value:
        normalized = value.replace("Z", "+00:00")
        dt = datetime.fromisoformat(normalized)
        return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
    return datetime.now(UTC)


def _object_key(event: dict[str, Any]) -> tuple[str, str]:
    """Build per-business-object key (resource_type, resource_id)."""
    res_type = str(event.get("resource_type") or "")
    res_id = str(event.get("resource_id") or "")
    return (res_type, res_id)


class EventReorderWindow:
    """Per-object min-heap buffer that re-sorts out-of-order events within window_ms."""

    def __init__(self, window_ms: int = DEFAULT_REORDER_WINDOW_MS) -> None:
        if window_ms < 0:
            raise ValueError("window_ms must be non-negative")
        self.window_ms: int = window_ms
        # Heap entries per object: (ts_completed, event_id, seq, arrival_ts, event)
        self._heaps: dict[
            tuple[str, str],
            list[tuple[datetime, str, int, datetime, dict[str, Any]]],
        ] = {}
        self._max_event_ts: dict[tuple[str, str], datetime] = {}
        self._seq: int = 0

    def push_event(
        self,
        event: dict[str, Any],
        now: datetime | None = None,
    ) -> list[dict[str, Any]]:
        """Push an event into its object heap and release any events older than window_ms."""
        current_time = _parse_ts(now) if now is not None else datetime.now(UTC)
        event_ts = _parse_ts(event.get("ts_completed") or event.get("ts_received"))
        event_id = str(event.get("event_id") or "")
        obj_key = _object_key(event)

        heap = self._heaps.setdefault(obj_key, [])
        self._seq += 1
        heapq.heappush(heap, (event_ts, event_id, self._seq, current_time, event))

        prev_max = self._max_event_ts.get(obj_key)
        if prev_max is None or event_ts > prev_max:
            self._max_event_ts[obj_key] = event_ts

        return self._pop_expired_for_object(obj_key, current_time)

    def release_expired(self, now: datetime | None = None) -> list[dict[str, Any]]:
        """Release all buffered events across all objects whose age exceeds window_ms."""
        current_time = _parse_ts(now) if now is not None else datetime.now(UTC)
        released_entries: list[tuple[datetime, str, int, dict[str, Any]]] = []

        for obj_key in list(self._heaps.keys()):
            heap = self._heaps[obj_key]
            max_ts = self._max_event_ts.get(obj_key)
            while heap and self._is_expired(heap[0][0], heap[0][3], max_ts, current_time):
                ev_ts, ev_id, seq, _arr_ts, ev = heapq.heappop(heap)
                released_entries.append((ev_ts, ev_id, seq, ev))
            if not heap:
                self._heaps.pop(obj_key, None)
                self._max_event_ts.pop(obj_key, None)

        released_entries.sort(key=lambda item: (item[0], item[1], item[2]))
        return [item[3] for item in released_entries]

    def flush_all(self) -> list[dict[str, Any]]:
        """Force-drain all remaining buffered events in strictly sorted timestamp order."""
        drained: list[tuple[datetime, str, int, dict[str, Any]]] = []
        for heap in self._heaps.values():
            while heap:
                ev_ts, ev_id, seq, _arr_ts, ev = heapq.heappop(heap)
                drained.append((ev_ts, ev_id, seq, ev))

        self._heaps.clear()
        self._max_event_ts.clear()
        drained.sort(key=lambda item: (item[0], item[1], item[2]))
        return [item[3] for item in drained]

    def buffered_count(self) -> int:
        """Return total number of events currently buffered."""
        return sum(len(heap) for heap in self._heaps.values())

    def _is_expired(
        self,
        event_ts: datetime,
        arrival_ts: datetime,
        max_event_ts: datetime | None,
        current_time: datetime,
    ) -> bool:
        wall_age_ms = (current_time - arrival_ts).total_seconds() * 1000.0
        watermark_age_ms = (
            (max_event_ts - event_ts).total_seconds() * 1000.0 if max_event_ts is not None else 0.0
        )
        return max(wall_age_ms, watermark_age_ms) > self.window_ms

    def _pop_expired_for_object(
        self,
        obj_key: tuple[str, str],
        current_time: datetime,
    ) -> list[dict[str, Any]]:
        heap = self._heaps.get(obj_key)
        if not heap:
            return []

        max_ts = self._max_event_ts.get(obj_key)
        released: list[dict[str, Any]] = []
        while heap and self._is_expired(heap[0][0], heap[0][3], max_ts, current_time):
            _ev_ts, _ev_id, _seq, _arr_ts, ev = heapq.heappop(heap)
            released.append(ev)

        if not heap:
            self._heaps.pop(obj_key, None)
            self._max_event_ts.pop(obj_key, None)
        return released
