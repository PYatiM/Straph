"""Unit tests for RedisCollisionEngine using fakeredis Lua execution (Prompt P127)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Any

import fakeredis
import pytest

from services.detector.collision import (
    COLLISION_CONFLICTING_OPERATIONS,
    COLLISION_CROSS_IDENTITY,
    COLLISION_SAME_OPERATION,
)
from services.detector.redis_collision import RedisCollisionEngine

CONFLICTS_MAP: dict[str, list[str]] = {
    "POST /orders/{id}/cancel": ["POST /orders/{id}/fulfill"],
}


def _make_event(
    event_id: str,
    ts_received: str,
    method: str,
    path_template: str,
    *,
    sub: str = "support-1",
    resource_type: str = "Order",
    resource_id: str = "ord-500",
) -> dict[str, Any]:
    return {
        "event_id": event_id,
        "ts_received": ts_received,
        "ts_completed": ts_received,
        "subject": {"issuer": "straph-test", "sub": sub, "role": "support"},
        "session_id": f"sess-{sub}",
        "token_id": f"tok-{sub}",
        "operation": {"method": method, "path_template": path_template},
        "resource_type": resource_type,
        "resource_id": resource_id,
        "status_code": 200,
    }


def test_atomic_same_operation_detection_and_pruning() -> None:
    redis_client = fakeredis.FakeRedis(decode_responses=True)
    engine = RedisCollisionEngine(redis_client, window_ms=100, conflicts_map=CONFLICTS_MAP)

    ev1 = _make_event("ev-1", "2026-10-29T13:00:00.000Z", "POST", "/orders/{id}/refund")
    ev2 = _make_event("ev-2", "2026-10-29T13:00:00.040Z", "POST", "/orders/{id}/refund")
    ev3 = _make_event("ev-3", "2026-10-29T13:00:00.250Z", "POST", "/orders/{id}/refund")

    assert engine.check_collision(ev1) is None

    res = engine.check_collision(ev2)
    assert res is not None
    assert res.is_collision is True
    assert res.collision_type == COLLISION_SAME_OPERATION
    assert res.conflicting_event_id == "ev-1"
    assert res.operation_pair == ("POST /orders/{id}/refund", "POST /orders/{id}/refund")

    # After window expires (250 ms > 100 ms), ev1 is pruned and ev3 succeeds cleanly
    assert engine.check_collision(ev3) is None
    key = "straph:collision:Order:ord-500"
    assert redis_client.zcard(key) == 1
    assert redis_client.pttl(key) > 0


def test_atomic_conflicting_operations_and_cross_identity() -> None:
    redis_client = fakeredis.FakeRedis(decode_responses=True)
    engine = RedisCollisionEngine(redis_client, window_ms=100, conflicts_map=CONFLICTS_MAP)

    cancel_ev = _make_event(
        "ev-cancel",
        "2026-10-29T13:00:00.000Z",
        "POST",
        "/orders/{id}/cancel",
        sub="alice",
        resource_id="ord-600",
    )
    fulfill_ev = _make_event(
        "ev-fulfill",
        "2026-10-29T13:00:00.010Z",
        "POST",
        "/orders/{id}/fulfill",
        sub="warehouse-1",
        resource_id="ord-600",
    )
    assert engine.check_collision(cancel_ev) is None
    res = engine.check_collision(fulfill_ev)
    assert res is not None
    assert res.collision_type == COLLISION_CONFLICTING_OPERATIONS
    assert res.conflicting_event_id == "ev-cancel"

    # Cross-identity on a separate order
    addr_a = _make_event(
        "ev-a",
        "2026-10-29T13:00:00.000Z",
        "PUT",
        "/orders/{id}/address",
        sub="alice",
        resource_id="ord-601",
    )
    addr_b = _make_event(
        "ev-b",
        "2026-10-29T13:00:00.020Z",
        "PUT",
        "/orders/{id}/address",
        sub="bob",
        resource_id="ord-601",
    )
    assert engine.check_collision(addr_a) is None
    res_cross = engine.check_collision(addr_b)
    assert res_cross is not None
    assert res_cross.collision_type == COLLISION_CROSS_IDENTITY
    assert res_cross.conflicting_event_id == "ev-a"


def test_atomic_race_condition_under_parallel_threads() -> None:
    redis_client = fakeredis.FakeRedis(decode_responses=True)
    engine = RedisCollisionEngine(redis_client, window_ms=100, conflicts_map=CONFLICTS_MAP)

    events = [
        _make_event(
            f"ev-race-{i}",
            "2026-10-29T13:00:00.000Z",
            "POST",
            "/orders/{id}/refund",
            sub=f"support-{i}",
            resource_id="ord-race",
        )
        for i in range(10)
    ]

    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(engine.check_collision, events))

    allowed = [r for r in results if r is None]
    collisions = [r for r in results if r is not None]
    assert len(allowed) == 1
    assert len(collisions) == 9
    assert all(c.collision_type == COLLISION_SAME_OPERATION for c in collisions)


def test_invalid_window_raises() -> None:
    redis_client = fakeredis.FakeRedis(decode_responses=True)
    with pytest.raises(ValueError):
        RedisCollisionEngine(redis_client, window_ms=-10)
