"""Unit tests for services.model_builder.trace_refiner."""

from __future__ import annotations

from services.model_builder.openapi_parser import CandidateOperation
from services.model_builder.trace_refiner import TraceRefiner


def test_trace_refiner_preserves_spec_only_operations_and_maps_trace_edges() -> None:
    spec_ops = [
        CandidateOperation(
            operation_id="createOrder",
            method="POST",
            path_template="/orders",
            resource_type="orders",
            security_roles=["customer"],
        ),
        CandidateOperation(
            operation_id="payOrder",
            method="POST",
            path_template="/orders/{id}/payment",
            resource_type="orders",
            security_roles=["customer"],
        ),
        CandidateOperation(
            operation_id="refundOrder",
            method="POST",
            path_template="/orders/{id}/refund",
            resource_type="orders",
            security_roles=["support"],
        ),
    ]

    # Trace only observed createOrder, payOrder, and an undeclared debug endpoint
    states = [
        {"state_id": "S0", "terminal": False, "description": "Initial"},
        {"state_id": "S1", "terminal": False, "description": "Created"},
        {"state_id": "S_FINAL", "terminal": True, "description": "Paid"},
    ]
    transitions = [
        {
            "transition_id": "T1",
            "operation": {"method": "POST", "path_template": "/orders"},
            "from_states": ["S0"],
            "to_state": "S1",
            "allowed_roles": ["customer"],
            "single_use": False,
            "provenance": "trace",
            "support_count": 10,
            "review_status": "candidate",
        },
        {
            "transition_id": "T2",
            "operation": {"method": "POST", "path_template": "/orders/{id}/payment"},
            "from_states": ["S1"],
            "to_state": "S_FINAL",
            "allowed_roles": ["customer"],
            "single_use": False,
            "provenance": "trace",
            "support_count": 10,
            "review_status": "candidate",
        },
        {
            "transition_id": "T3",
            "operation": {"method": "POST", "path_template": "/orders/{id}/undeclared-step"},
            "from_states": ["S1"],
            "to_state": "S1",
            "allowed_roles": ["customer"],
            "single_use": False,
            "provenance": "trace",
            "support_count": 2,
            "review_status": "candidate",
        },
    ]

    model = TraceRefiner().refine_model(spec_ops, states, transitions)
    assert model["resource_type"] == "orders"
    assert model["initial_state"] == "S0"

    paths = {
        (t["operation"]["method"], t["operation"]["path_template"]) for t in model["transitions"]
    }
    assert ("POST", "/orders") in paths
    assert ("POST", "/orders/{id}/payment") in paths
    assert ("POST", "/orders/{id}/undeclared-step") in paths
    assert ("POST", "/orders/{id}/refund") in paths

    refund_tr = next(
        t for t in model["transitions"] if t["operation"]["path_template"] == "/orders/{id}/refund"
    )
    assert refund_tr["provenance"] == "spec"
    assert refund_tr["support_count"] == 0
    assert refund_tr["allowed_roles"] == ["support"]
    assert any(s["state_id"] == refund_tr["to_state"] for s in model["states"])

    undeclared_tr = next(
        t
        for t in model["transitions"]
        if t["operation"]["path_template"] == "/orders/{id}/undeclared-step"
    )
    assert undeclared_tr["provenance"] == "trace"
    assert undeclared_tr["review_status"] == "candidate"
