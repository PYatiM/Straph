"""Concurrent burst detection tests verifying 1 advance and N-1 R5 alerts (Prompt P130)."""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

import pytest

from services.detector.worker import DetectorWorker

ORDER_ID = "5001"


def _make_event(
    ts_received: str,
    method: str,
    path_template: str,
    *,
    sub: str,
    role: str,
    status_code: int = 200,
) -> dict[str, Any]:
    return {
        "event_id": str(uuid.uuid4()),
        "ts_received": ts_received,
        "ts_completed": ts_received,
        "subject": {"issuer": "straph-test", "sub": sub, "role": role},
        "session_id": f"sess-{sub}",
        "token_id": f"tok-{sub}",
        "operation": {"method": method, "path_template": path_template},
        "resource_type": "Order",
        "resource_id": ORDER_ID,
        "status_code": status_code,
    }


def _advance_order_to_delivered(worker: DetectorWorker) -> None:
    """Walk Order 5001 legally to DELIVERED with timestamps spaced well outside the 100ms window."""
    steps = [
        ("2026-10-29T12:50:00.000Z", "POST", "/orders", "customer-5001", "customer", 201),
        (
            "2026-10-29T12:51:00.000Z",
            "PUT",
            "/orders/{id}/address",
            "customer-5001",
            "customer",
            200,
        ),
        (
            "2026-10-29T12:52:00.000Z",
            "POST",
            "/orders/{id}/payment",
            "customer-5001",
            "customer",
            200,
        ),
        (
            "2026-10-29T12:53:00.000Z",
            "POST",
            "/payments/webhook",
            "payment-gateway",
            "payment-gateway",
            200,
        ),
        (
            "2026-10-29T12:54:00.000Z",
            "POST",
            "/orders/{id}/fulfill",
            "warehouse-1",
            "warehouse",
            200,
        ),
        (
            "2026-10-29T12:55:00.000Z",
            "POST",
            "/orders/{id}/ship",
            "warehouse-1",
            "warehouse",
            200,
        ),
        (
            "2026-10-29T12:56:00.000Z",
            "POST",
            "/orders/{id}/deliver",
            "carrier-1",
            "carrier",
            200,
        ),
    ]
    for ts, method, path, sub, role, code in steps:
        alert = worker.process_event(
            _make_event(ts, method, path, sub=sub, role=role, status_code=code)
        )
        assert alert is None, f"Unexpected alert during legal setup: {alert}"


@pytest.mark.asyncio
async def test_concurrent_refund_burst_produces_one_advance_and_n_minus_one_collisions() -> None:
    """Fire 10 concurrent refund events at the same millisecond against Order 5001."""
    worker = DetectorWorker(enable_collision_detection=True, collision_window_ms=100)
    _advance_order_to_delivered(worker)

    burst_ts = "2026-10-29T13:00:00.000Z"
    burst_events = [
        _make_event(
            burst_ts,
            "POST",
            "/orders/{id}/refund",
            sub=f"support-agent-{i + 1}",
            role="support",
            status_code=200,
        )
        for i in range(10)
    ]

    async def _submit(event: dict[str, Any]) -> dict[str, Any] | None:
        return await asyncio.to_thread(worker.process_event, event)

    results = await asyncio.gather(*(_submit(ev) for ev in burst_events))

    normal_processed = [res for res in results if res is None]
    collision_alerts = [res for res in results if res is not None]

    assert len(normal_processed) == 1
    assert len(collision_alerts) == 9

    for alert in collision_alerts:
        assert alert["label"] == "COLLISION"
        assert alert["rule"] == "R5"
        assert alert["owasp_class"] == "BLA3"
        assert alert["resource"] == {"type": "Order", "id": ORDER_ID}
        assert alert["collision_details"]["window_ms"] == 100
        assert alert["collision_details"]["collision_type"] == "SAME_OPERATION"
        assert len(alert["collision_details"]["conflicting_event_ids"]) == 1

    # Verify instance advanced to REFUNDED and 9 alerts persisted in SQLite
    instance = worker.instance_store.get("Order", ORDER_ID)
    assert instance is not None
    assert instance.current_state == "REFUNDED"
    assert len(worker.alert_store.query_alerts(rule="R5")) == 9
