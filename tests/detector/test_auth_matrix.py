"""Unit tests for CrossObjectPermissionMatrix and Rule R0 integration (Prompt P121)."""

from __future__ import annotations

import json
import uuid
from pathlib import Path

from services.detector.auth_matrix import (
    CrossObjectPermissionMatrix,
    has_cross_object_permission,
)
from services.detector.classifier import classify
from services.detector.store import InstanceRecord
from services.detector.tables import load_tables

ROOT_DIR = Path(__file__).resolve().parents[2]
CHECKOUT_MODEL_PATH = ROOT_DIR / "contracts" / "examples" / "model_checkout.json"


def _load_checkout_tables():
    with open(CHECKOUT_MODEL_PATH, "r", encoding="utf-8") as f:
        return load_tables(json.load(f))


def _make_event(method: str, path_template: str, sub: str, role: str) -> dict:
    ts = "2026-10-13T09:05:00Z"
    return {
        "event_id": str(uuid.uuid4()),
        "ts_received": ts,
        "ts_completed": ts,
        "subject": {"issuer": "auth", "sub": sub, "role": role},
        "session_id": "sess-1",
        "token_id": "tok-1",
        "operation": {"method": method, "path_template": path_template},
        "resource_type": "orders",
        "resource_id": "order-500",
        "status_code": 200,
    }


def test_matrix_configurable_role_mappings() -> None:
    """Custom CrossObjectPermissionMatrix grants only configured role-operation pairs."""
    matrix = CrossObjectPermissionMatrix(
        {
            "support": ["POST /orders/{id}/refund"],
            "auditor": ["GET /orders/{id}"],
        }
    )

    assert matrix.has_cross_object_permission("support", "POST /orders/{id}/refund") is True
    assert matrix.has_cross_object_permission("support", "POST /orders/999/refund") is True
    assert matrix.has_cross_object_permission("support", "POST /orders/{id}/ship") is False
    assert matrix.has_cross_object_permission("auditor", "GET /orders/{id}") is True
    assert matrix.has_cross_object_permission("customer", "POST /orders/{id}/refund") is False
    assert has_cross_object_permission("support", "POST /orders/{id}/refund") is True


def test_support_can_refund_other_user_order_but_customer_cannot() -> None:
    """Support agent bypasses Rule R0 for refund; another customer triggers R0 BOLA."""
    tables = _load_checkout_tables()
    matrix = CrossObjectPermissionMatrix(
        {
            "support": ["POST /orders/{id}/refund"],
            "auditor": ["GET /orders/{id}"],
        }
    )

    # Order owned by cust-alice in DELIVERED state
    inst_support = InstanceRecord(
        resource_type="orders",
        resource_id="order-500",
        current_state="DELIVERED",
        owner_subject="cust-alice",
    )
    support_refund = _make_event("POST", "/orders/{id}/refund", sub="support-bob", role="support")
    res_support = classify(inst_support, support_refund, tables, auth_matrix=matrix)
    assert res_support is None
    assert inst_support.current_state == "REFUNDED"

    # Another customer attempting to refund cust-alice's order triggers Rule R0
    inst_attacker = InstanceRecord(
        resource_type="orders",
        resource_id="order-500",
        current_state="DELIVERED",
        owner_subject="cust-alice",
    )
    attacker_refund = _make_event(
        "POST", "/orders/{id}/refund", sub="cust-mallory", role="customer"
    )
    res_attacker = classify(inst_attacker, attacker_refund, tables, auth_matrix=matrix)
    assert res_attacker is not None
    assert res_attacker.is_violation is True
    assert res_attacker.rule == "R0"
    assert res_attacker.label == "IDENTITY_MISMATCH"


def test_support_lacking_permission_for_other_operation_triggers_r0() -> None:
    """Support agent without cross-object permission for address edit triggers Rule R0."""
    tables = _load_checkout_tables()
    matrix = CrossObjectPermissionMatrix({"support": ["POST /orders/{id}/refund"]})

    inst = InstanceRecord(
        resource_type="orders",
        resource_id="order-500",
        current_state="ORDER_CREATED",
        owner_subject="cust-alice",
    )
    ev = _make_event("PUT", "/orders/{id}/address", sub="support-bob", role="support")
    res = classify(inst, ev, tables, auth_matrix=matrix)
    assert res is not None
    assert res.is_violation is True
    assert res.rule == "R0"
    assert res.label == "IDENTITY_MISMATCH"
