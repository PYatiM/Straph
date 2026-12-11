"""Unit tests for idempotency key exclusion in RedisCollisionEngine (Prompt P128)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Any

import fakeredis

from services.detector.collision import COLLISION_CONFLICTING_OPERATIONS, COLLISION_SAME_OPERATION
from services.detector.redis_collision import RedisCollisionEngine


def _make_event(
    event_id: str,
    ts_received: str,
    method: str,
    path_template: str,
    *,
    sub: str = "customer-1",
    resource_id: str = "ord-idem-1",
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    ev: dict[str, Any] = {
        "event_id": event_id,
        "ts_received": ts_received,
        "ts_completed": ts_received,
        "subject": {"issuer": "straph-test", "sub": sub, "role": "customer"},
        "session_id": f"sess-{sub}",
        "token_id": f"tok-{sub}",
        "operation": {"method": method, "path_template": path_template},
        "resource_type": "Order",
        "resource_id": resource_id,
        "status_code": 200,
    }
    if idempotency_key is not None:
        ev["idempotency_key"] = idempotency_key
    return ev


def test_concurrent_requests_sharing_idempotency_key_trigger_zero_collisions() -> None:
    redis_client = fakeredis.FakeRedis(decode_responses=True)
    engine = RedisCollisionEngine(redis_client, window_ms=100)

    ev1 = _make_event(
        "ev-dc-1",
        "2026-10-29T13:00:00.000Z",
        "POST",
        "/orders/{id}/refund",
        idempotency_key="idem-refund-123",
    )
    ev2 = _make_event(
        "ev-dc-2",
        "2026-10-29T13:00:00.000Z",
        "POST",
        "/orders/{id}/refund",
        idempotency_key="idem-refund-123",
    )

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(engine.check_collision, [ev1, ev2]))

    assert results == [None, None]
    idemp_key = "straph:idemp:Order:ord-idem-1"
    assert redis_client.sismember(idemp_key, "idem-refund-123|POST /orders/{id}/refund") == 1
    assert redis_client.pttl(idemp_key) > 0


def test_different_idempotency_keys_still_detect_collision() -> None:
    redis_client = fakeredis.FakeRedis(decode_responses=True)
    engine = RedisCollisionEngine(redis_client, window_ms=100)

    ev1 = _make_event(
        "ev-1",
        "2026-10-29T13:00:00.000Z",
        "POST",
        "/orders/{id}/refund",
        idempotency_key="idem-A",
    )
    ev2 = _make_event(
        "ev-2",
        "2026-10-29T13:00:00.010Z",
        "POST",
        "/orders/{id}/refund",
        idempotency_key="idem-B",
    )

    assert engine.check_collision(ev1) is None
    res = engine.check_collision(ev2)
    assert res is not None
    assert res.collision_type == COLLISION_SAME_OPERATION


def test_same_idempotency_key_on_different_conflicting_op_still_detects_collision() -> None:
    redis_client = fakeredis.FakeRedis(decode_responses=True)
    engine = RedisCollisionEngine(
        redis_client,
        window_ms=100,
        conflicts_map={"POST /orders/{id}/cancel": ["POST /orders/{id}/fulfill"]},
    )

    ev_cancel = _make_event(
        "ev-c",
        "2026-10-29T13:00:00.000Z",
        "POST",
        "/orders/{id}/cancel",
        idempotency_key="shared-key",
    )
    ev_fulfill = _make_event(
        "ev-f",
        "2026-10-29T13:00:00.005Z",
        "POST",
        "/orders/{id}/fulfill",
        idempotency_key="shared-key",
    )

    assert engine.check_collision(ev_cancel) is None
    res = engine.check_collision(ev_fulfill)
    assert res is not None
    assert res.collision_type == COLLISION_CONFLICTING_OPERATIONS
