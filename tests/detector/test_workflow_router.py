"""Integration and unit tests for WorkflowModelRouter (Prompt P132)."""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from services.detector.router import WorkflowModelRouter
from services.detector.worker import DetectorWorker


def _event(
    ts: str,
    method: str,
    path_template: str,
    *,
    resource_type: str,
    resource_id: str,
    sub: str,
    role: str = "customer",
    status_code: int = 200,
) -> dict[str, Any]:
    return {
        "event_id": str(uuid.uuid4()),
        "ts_received": ts,
        "ts_completed": ts,
        "subject": {"issuer": "straph-test", "sub": sub, "role": role},
        "session_id": f"sess-{sub}",
        "token_id": f"tok-{sub}",
        "operation": {"method": method, "path_template": path_template},
        "resource_type": resource_type,
        "resource_id": resource_id,
        "status_code": status_code,
    }


def test_router_registers_and_resolves_orders_and_transfers() -> None:
    router = WorkflowModelRouter.from_default_models()

    orders_tables = router.get_tables("orders")
    order_tables = router.get_tables("Order")
    transfers_tables = router.get_tables("transfers")
    transfer_tables = router.get_tables("Transfer")

    assert orders_tables is not None
    assert orders_tables is order_tables
    assert orders_tables.initial_state == "CART_ACTIVE"

    assert transfers_tables is not None
    assert transfers_tables is transfer_tables
    assert transfers_tables.initial_state == "TRANSFER_INIT"

    assert router.get_tables("invoices") is None
    assert router.get_tables("") is None


def test_interleaved_checkout_and_transfer_clean_streams_no_cross_contamination() -> None:
    """Interleaved legal Checkout and 2FA Bank Transfer events advance cleanly with zero alerts."""
    router = WorkflowModelRouter.from_default_models()
    worker = DetectorWorker(router=router)

    stream = [
        # Checkout step 1
        _event(
            "2026-10-29T10:00:00.000Z",
            "POST",
            "/orders",
            resource_type="orders",
            resource_id="ord-1",
            sub="alice",
            status_code=201,
        ),
        # Transfer step 1
        _event(
            "2026-10-29T10:00:01.000Z",
            "POST",
            "/transfers",
            resource_type="transfers",
            resource_id="tr-1",
            sub="bob",
            status_code=201,
        ),
        # Checkout step 2
        _event(
            "2026-10-29T10:00:02.000Z",
            "PUT",
            "/orders/{id}/address",
            resource_type="orders",
            resource_id="ord-1",
            sub="alice",
        ),
        # Transfer step 2
        _event(
            "2026-10-29T10:00:03.000Z",
            "POST",
            "/transfers/{id}/otp/request",
            resource_type="transfers",
            resource_id="tr-1",
            sub="bob",
        ),
        # Checkout step 3
        _event(
            "2026-10-29T10:00:04.000Z",
            "POST",
            "/orders/{id}/payment",
            resource_type="orders",
            resource_id="ord-1",
            sub="alice",
        ),
        # Transfer step 3
        _event(
            "2026-10-29T10:00:05.000Z",
            "POST",
            "/transfers/{id}/otp/verify",
            resource_type="transfers",
            resource_id="tr-1",
            sub="bob",
        ),
        # Checkout step 4
        _event(
            "2026-10-29T10:00:06.000Z",
            "POST",
            "/payments/webhook",
            resource_type="orders",
            resource_id="ord-1",
            sub="payment-gw",
            role="payment-gateway",
        ),
        # Transfer step 4
        _event(
            "2026-10-29T10:00:07.000Z",
            "POST",
            "/transfers/{id}/confirm",
            resource_type="transfers",
            resource_id="tr-1",
            sub="bob",
        ),
    ]

    alerts = [a for ev in stream if (a := worker.process_event(ev)) is not None]
    assert alerts == []

    order_inst = worker.instance_store.get("orders", "ord-1")
    transfer_inst = worker.instance_store.get("transfers", "tr-1")
    assert order_inst is not None and order_inst.current_state == "PAID"
    assert transfer_inst is not None and transfer_inst.current_state == "EXECUTED"


def test_interleaved_violations_and_unknown_resource_routes_to_r4() -> None:
    """Violations in both workflows fire their respective rules; unknown resource fires R4."""
    router = WorkflowModelRouter.from_default_models()
    worker = DetectorWorker(router=router)

    # 1. Checkout skip-payment (R2)
    assert (
        worker.process_event(
            _event(
                "2026-10-29T11:00:00.000Z",
                "POST",
                "/orders",
                resource_type="orders",
                resource_id="ord-bad",
                sub="alice",
                status_code=201,
            )
        )
        is None
    )
    assert (
        worker.process_event(
            _event(
                "2026-10-29T11:00:01.000Z",
                "PUT",
                "/orders/{id}/address",
                resource_type="orders",
                resource_id="ord-bad",
                sub="alice",
            )
        )
        is None
    )
    order_alert = worker.process_event(
        _event(
            "2026-10-29T11:00:02.000Z",
            "POST",
            "/orders/{id}/fulfill",
            resource_type="orders",
            resource_id="ord-bad",
            sub="wh-1",
            role="warehouse",
        )
    )
    assert order_alert is not None
    assert order_alert["rule"] == "R2"
    assert order_alert["label"] == "SKIPPED"
    assert order_alert["model_version"] == router.get_tables("orders").model_version  # type: ignore[union-attr]

    # 2. Transfer OTP skip (R2)
    assert (
        worker.process_event(
            _event(
                "2026-10-29T11:00:03.000Z",
                "POST",
                "/transfers",
                resource_type="transfers",
                resource_id="tr-bad",
                sub="bob",
                status_code=201,
            )
        )
        is None
    )
    transfer_alert = worker.process_event(
        _event(
            "2026-10-29T11:00:04.000Z",
            "POST",
            "/transfers/{id}/confirm",
            resource_type="transfers",
            resource_id="tr-bad",
            sub="bob",
        )
    )
    assert transfer_alert is not None
    assert transfer_alert["rule"] == "R2"
    assert transfer_alert["label"] == "SKIPPED"
    assert transfer_alert["model_version"] == router.get_tables("transfers").model_version  # type: ignore[union-attr]

    # 3. Unknown resource_type -> Rule R4 (UNMODELED)
    unknown_alert = worker.process_event(
        _event(
            "2026-10-29T11:00:05.000Z",
            "POST",
            "/invoices/{id}/pay",
            resource_type="invoices",
            resource_id="inv-99",
            sub="charlie",
        )
    )
    assert unknown_alert is not None
    assert unknown_alert["rule"] == "R4"
    assert unknown_alert["label"] == "UNMODELED"
    assert unknown_alert["resource"] == {"type": "invoices", "id": "inv-99"}


def test_router_rejects_empty_resource_type() -> None:
    router = WorkflowModelRouter()
    with pytest.raises(ValueError):
        router.register_model("   ", {})
