"""Unit tests for DetectorWorker Stage 4 collision gate (Prompt P129)."""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from services.detector.worker import DetectorWorker
from tests.detector.fixtures import ALL_FIXTURES


def _make_refund_event(
    ts_received: str,
    *,
    order_id: str = "ord-col-1",
    sub: str = "support-1",
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    ev: dict[str, Any] = {
        "event_id": str(uuid.uuid4()),
        "ts_received": ts_received,
        "ts_completed": ts_received,
        "subject": {"issuer": "straph-test", "sub": sub, "role": "support"},
        "session_id": f"sess-{sub}",
        "token_id": f"tok-{sub}",
        "operation": {"method": "POST", "path_template": "/orders/{id}/refund"},
        "resource_type": "Order",
        "resource_id": order_id,
        "status_code": 200,
    }
    if idempotency_key is not None:
        ev["idempotency_key"] = idempotency_key
    return ev


@pytest.mark.parametrize("tc_name", list(ALL_FIXTURES.keys()))
def test_tc1_to_tc10_identical_when_collision_flag_false(tc_name: str) -> None:
    """When enable_collision_detection=False, TC1-TC10 produce identical results."""
    worker_default = DetectorWorker()
    worker_disabled = DetectorWorker(enable_collision_detection=False)

    get_events, _ = ALL_FIXTURES[tc_name]
    events = get_events()

    alerts_default = [a for e in events if (a := worker_default.process_event(e)) is not None]
    alerts_disabled = [a for e in events if (a := worker_disabled.process_event(e)) is not None]

    assert len(alerts_default) == len(alerts_disabled)
    for a1, a2 in zip(alerts_default, alerts_disabled, strict=True):
        stripped_1 = {k: v for k, v in a1.items() if k != "alert_id"}
        stripped_2 = {k: v for k, v in a2.items() if k != "alert_id"}
        assert stripped_1 == stripped_2


def test_worker_emits_r5_collision_alert_when_enabled() -> None:
    """When enable_collision_detection=True, concurrent refunds emit COLLISION/R5/BLA3."""
    worker = DetectorWorker(enable_collision_detection=True, collision_window_ms=100)

    ev1 = _make_refund_event("2026-10-29T13:00:00.000Z", order_id="ord-col-99")
    ev2 = _make_refund_event("2026-10-29T13:00:00.020Z", order_id="ord-col-99")

    # First event goes through standard classifier (not a collision)
    first_alert = worker.process_event(ev1)
    assert first_alert is None or first_alert["rule"] != "R5"

    # Second concurrent event within 100ms triggers R5 COLLISION before classify()
    second_alert = worker.process_event(ev2)
    assert second_alert is not None
    assert second_alert["label"] == "COLLISION"
    assert second_alert["rule"] == "R5"
    assert second_alert["owasp_class"] == "BLA3"
    assert second_alert["collision_details"] == {
        "conflicting_event_ids": [ev1["event_id"]],
        "window_ms": 100,
        "collision_type": "SAME_OPERATION",
    }

    # Verify alert persisted to SQLite store
    stored = worker.alert_store.get_alert(second_alert["alert_id"])
    assert stored is not None
    assert stored["rule"] == "R5"
    assert stored["label"] == "COLLISION"


def test_worker_suppresses_collision_with_shared_idempotency_key() -> None:
    """Concurrent requests sharing an idempotency key do not emit R5 COLLISION."""
    worker = DetectorWorker(enable_collision_detection=True, collision_window_ms=100)

    ev1 = _make_refund_event(
        "2026-10-29T13:00:00.000Z", order_id="ord-idem-99", idempotency_key="idem-777"
    )
    ev2 = _make_refund_event(
        "2026-10-29T13:00:00.010Z", order_id="ord-idem-99", idempotency_key="idem-777"
    )

    worker.process_event(ev1)
    second_alert = worker.process_event(ev2)
    assert second_alert is None or second_alert["rule"] != "R5"
