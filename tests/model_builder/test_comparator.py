"""Unit tests for services.model_builder.comparator."""

from __future__ import annotations

import copy

from services.model_builder.comparator import compare_with_ground_truth


def _ground_truth() -> dict:
    return {
        "model_version": "gt@2026-01-01T00:00:00Z",
        "resource_type": "orders",
        "initial_state": "S0",
        "states": [
            {"state_id": "S0", "terminal": False, "description": "Initial"},
            {"state_id": "S1", "terminal": False, "description": "Created"},
            {"state_id": "S2", "terminal": True, "description": "Paid"},
        ],
        "transitions": [
            {
                "transition_id": "T1",
                "operation": {"method": "POST", "path_template": "/orders"},
                "from_states": ["S0"],
                "to_state": "S1",
                "allowed_roles": ["customer"],
                "single_use": True,
                "provenance": "both",
                "support_count": 20,
                "review_status": "confirmed",
            },
            {
                "transition_id": "T2",
                "operation": {"method": "POST", "path_template": "/orders/{id}/payment"},
                "from_states": ["S1"],
                "to_state": "S2",
                "allowed_roles": ["customer"],
                "single_use": True,
                "provenance": "both",
                "support_count": 20,
                "review_status": "confirmed",
            },
        ],
    }


def test_perfect_model_metrics() -> None:
    gt = _ground_truth()
    learned = copy.deepcopy(gt)
    report = compare_with_ground_truth(learned, gt)

    assert report["transition_precision"] == 1.0
    assert report["transition_recall"] == 1.0
    assert report["state_count_delta"] == 0
    assert report["provenance_distribution"] == {"spec": 0, "trace": 0, "both": 2}
    assert "Transition Precision : 1.0000" in report["report_text"]


def test_underfitted_model_metrics() -> None:
    gt = _ground_truth()
    learned = copy.deepcopy(gt)
    learned["states"].pop()
    learned["transitions"].pop()  # Missing payment transition
    learned["transitions"][0]["provenance"] = "spec"

    report = compare_with_ground_truth(learned, gt)
    assert report["transition_precision"] == 1.0
    assert report["transition_recall"] == 0.5
    assert report["state_count_delta"] == -1
    assert report["provenance_distribution"] == {"spec": 1, "trace": 0, "both": 0}


def test_overfitted_model_metrics() -> None:
    gt = _ground_truth()
    learned = copy.deepcopy(gt)
    learned["states"].append({"state_id": "S_EXTRA", "terminal": False, "description": "Extra"})
    learned["transitions"].append(
        {
            "transition_id": "T_EXTRA",
            "operation": {"method": "POST", "path_template": "/orders/{id}/spurious"},
            "from_states": ["S1"],
            "to_state": "S_EXTRA",
            "allowed_roles": ["customer"],
            "single_use": False,
            "provenance": "trace",
            "support_count": 1,
            "review_status": "candidate",
        }
    )

    report = compare_with_ground_truth(learned, gt)
    assert report["transition_precision"] == 2 / 3
    assert report["transition_recall"] == 1.0
    assert report["state_count_delta"] == 1
    assert report["provenance_distribution"] == {"spec": 0, "trace": 1, "both": 2}
