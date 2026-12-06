"""Unit tests for pure sliding-window collision detection logic (Prompt P126)."""

from __future__ import annotations

from typing import Any

import pytest

from services.detector.collision import (
    COLLISION_CONFLICTING_OPERATIONS,
    COLLISION_CROSS_IDENTITY,
    COLLISION_SAME_OPERATION,
    CollisionResult,
    detect_collision_pure,
)

CONFLICTS_MAP: dict[str, list[str]] = {
    "POST /orders/{id}/cancel": ["POST /orders/{id}/fulfill"],
    "POST /orders/{id}/fulfill": ["POST /orders/{id}/cancel"],
}


def _make_event(
    event_id: str,
    ts_received: str,
    method: str,
    path_template: str,
    *,
    sub: str = "user-1",
    role: str = "customer",
    resource_type: str = "Order",
    resource_id: str = "ord-100",
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    ev: dict[str, Any] = {
        "event_id": event_id,
        "ts_received": ts_received,
        "ts_completed": ts_received,
        "subject": {"issuer": "straph-test", "sub": sub, "role": role},
        "session_id": f"sess-{sub}",
        "token_id": f"tok-{sub}",
        "operation": {"method": method, "path_template": path_template},
        "resource_type": resource_type,
        "resource_id": resource_id,
        "status_code": 200,
    }
    if idempotency_key is not None:
        ev["idempotency_key"] = idempotency_key
    return ev


def test_case1_same_operation_one_shot_collision() -> None:
    ev1 = _make_event(
        "ev-1", "2026-10-29T13:00:00.000Z", "POST", "/orders/{id}/refund", sub="support-1"
    )
    ev2 = _make_event(
        "ev-2", "2026-10-29T13:00:00.050Z", "POST", "/orders/{id}/refund", sub="support-1"
    )

    result = detect_collision_pure([ev1], ev2, CONFLICTS_MAP, window_ms=100)
    assert isinstance(result, CollisionResult)
    assert result.is_collision is True
    assert result.collision_type == COLLISION_SAME_OPERATION
    assert result.conflicting_event_id == "ev-1"
    assert result.operation_pair == ("POST /orders/{id}/refund", "POST /orders/{id}/refund")


def test_case2_conflicting_operations_collision() -> None:
    ev1 = _make_event(
        "ev-1", "2026-10-29T13:00:00.000Z", "POST", "/orders/{id}/cancel", sub="user-1"
    )
    ev2 = _make_event(
        "ev-2", "2026-10-29T13:00:00.025Z", "POST", "/orders/{id}/fulfill", sub="user-1"
    )

    result = detect_collision_pure([ev1], ev2, CONFLICTS_MAP, window_ms=100)
    assert result is not None
    assert result.is_collision is True
    assert result.collision_type == COLLISION_CONFLICTING_OPERATIONS
    assert result.conflicting_event_id == "ev-1"
    assert result.operation_pair == ("POST /orders/{id}/cancel", "POST /orders/{id}/fulfill")


def test_case3_cross_identity_collision() -> None:
    ev1 = _make_event(
        "ev-1", "2026-10-29T13:00:00.000Z", "PUT", "/orders/{id}/address", sub="alice"
    )
    ev2 = _make_event("ev-2", "2026-10-29T13:00:00.080Z", "PUT", "/orders/{id}/address", sub="bob")

    result = detect_collision_pure([ev1], ev2, CONFLICTS_MAP, window_ms=100)
    assert result is not None
    assert result.is_collision is True
    assert result.collision_type == COLLISION_CROSS_IDENTITY
    assert result.conflicting_event_id == "ev-1"
    assert result.operation_pair == ("PUT /orders/{id}/address", "PUT /orders/{id}/address")


def test_window_boundaries_inclusive_and_exclusive() -> None:
    ev1 = _make_event(
        "ev-1", "2026-10-29T13:00:00.000Z", "POST", "/orders/{id}/refund", sub="support-1"
    )
    # Exactly at boundary (100 ms) -> collision
    ev_at_boundary = _make_event(
        "ev-2", "2026-10-29T13:00:00.100Z", "POST", "/orders/{id}/refund", sub="support-1"
    )
    assert detect_collision_pure([ev1], ev_at_boundary, CONFLICTS_MAP, window_ms=100) is not None

    # Just outside boundary (101 ms) -> no collision
    ev_outside = _make_event(
        "ev-3", "2026-10-29T13:00:00.101Z", "POST", "/orders/{id}/refund", sub="support-1"
    )
    assert detect_collision_pure([ev1], ev_outside, CONFLICTS_MAP, window_ms=100) is None


def test_shared_idempotency_key_ignored() -> None:
    ev1 = _make_event(
        "ev-1",
        "2026-10-29T13:00:00.000Z",
        "POST",
        "/orders/{id}/refund",
        sub="support-1",
        idempotency_key="idem-key-1",
    )
    ev2 = _make_event(
        "ev-2",
        "2026-10-29T13:00:00.000Z",
        "POST",
        "/orders/{id}/refund",
        sub="support-1",
        idempotency_key="idem-key-1",
    )
    assert detect_collision_pure([ev1], ev2, CONFLICTS_MAP, window_ms=100) is None


def test_different_objects_and_non_one_shot_same_user_no_collision() -> None:
    ev1 = _make_event(
        "ev-1",
        "2026-10-29T13:00:00.000Z",
        "POST",
        "/orders/{id}/refund",
        sub="support-1",
        resource_id="ord-1",
    )
    ev2 = _make_event(
        "ev-2",
        "2026-10-29T13:00:00.000Z",
        "POST",
        "/orders/{id}/refund",
        sub="support-2",
        resource_id="ord-2",
    )
    assert detect_collision_pure([ev1], ev2, CONFLICTS_MAP, window_ms=100) is None

    # Non-one-shot repeated by same user -> no collision
    addr1 = _make_event(
        "ev-3", "2026-10-29T13:00:00.000Z", "PUT", "/orders/{id}/address", sub="alice"
    )
    addr2 = _make_event(
        "ev-4", "2026-10-29T13:00:00.010Z", "PUT", "/orders/{id}/address", sub="alice"
    )
    assert detect_collision_pure([addr1], addr2, CONFLICTS_MAP, window_ms=100) is None


def test_negative_window_raises() -> None:
    ev = _make_event("ev-1", "2026-10-29T13:00:00.000Z", "POST", "/orders/{id}/refund")
    with pytest.raises(ValueError):
        detect_collision_pure([], ev, CONFLICTS_MAP, window_ms=-1)
