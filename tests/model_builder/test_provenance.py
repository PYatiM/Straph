"""Unit tests for services.model_builder.provenance."""

from __future__ import annotations

from services.model_builder.openapi_parser import CandidateOperation
from services.model_builder.provenance import tag_provenance


def test_tag_provenance_assigns_both_spec_and_trace_and_validates_schema() -> None:
    model_dict = {
        "model_version": "9fceb02d41@2026-10-13T09:00:00Z",
        "resource_type": "orders",
        "initial_state": "S0",
        "states": [
            {"state_id": "S0", "terminal": False, "description": "Initial"},
            {"state_id": "S1", "terminal": False, "description": "Created"},
            {"state_id": "S2", "terminal": True, "description": "Done"},
        ],
        "transitions": [
            {
                "transition_id": "T1",
                "operation": {"method": "POST", "path_template": "/orders"},
                "from_states": ["S0"],
                "to_state": "S1",
                "allowed_roles": ["customer"],
                "single_use": False,
                "provenance": "trace",
                "support_count": 0,
                "review_status": "candidate",
            },
            {
                "transition_id": "T2",
                "operation": {"method": "POST", "path_template": "/orders/{id}/refund"},
                "from_states": ["S1"],
                "to_state": "S2",
                "allowed_roles": ["support"],
                "single_use": True,
                "provenance": "spec",
                "support_count": 99,
                "review_status": "confirmed",
            },
            {
                "transition_id": "T3",
                "operation": {"method": "POST", "path_template": "/orders/{id}/legacy-step"},
                "from_states": ["S1"],
                "to_state": "S2",
                "allowed_roles": ["customer"],
                "single_use": False,
                "provenance": "trace",
                "support_count": 0,
                "review_status": "candidate",
            },
        ],
    }

    spec_ops = [
        CandidateOperation(
            operation_id="createOrder",
            method="POST",
            path_template="/orders",
            resource_type="orders",
        ),
        CandidateOperation(
            operation_id="refundOrder",
            method="POST",
            path_template="/orders/{id}/refund",
            resource_type="orders",
        ),
    ]
    trace_counts = {
        ("POST", "/orders"): 42,
        ("POST", "/orders/{id}/legacy-step"): 7,
    }

    tagged = tag_provenance(model_dict, spec_ops, trace_counts)
    by_id = {t["transition_id"]: t for t in tagged["transitions"]}

    assert by_id["T1"]["provenance"] == "both"
    assert by_id["T1"]["support_count"] == 42

    assert by_id["T2"]["provenance"] == "spec"
    assert by_id["T2"]["support_count"] == 0

    assert by_id["T3"]["provenance"] == "trace"
    assert by_id["T3"]["support_count"] == 7
