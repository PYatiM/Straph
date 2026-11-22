"""Unit tests for services.model_builder.diff."""

from __future__ import annotations

import copy

from services.model_builder.diff import diff_models, render_diff_summary


def _base_model() -> dict:
    return {
        "model_version": "v_abc_1",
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
                "support_count": 10,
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
                "support_count": 10,
                "review_status": "confirmed",
            },
        ],
    }


def test_identical_models_produce_empty_diff() -> None:
    m1 = _base_model()
    m2 = _base_model()
    diff = diff_models(m1, m2)
    assert diff.is_empty is True
    assert diff.added_states == []
    assert diff.removed_states == []
    assert diff.added_transitions == []
    assert diff.removed_transitions == []
    assert diff.modified_transitions == []
    assert "No semantic differences" in render_diff_summary(diff)


def test_added_transition_and_state_detected() -> None:
    m1 = _base_model()
    m2 = copy.deepcopy(m1)
    m2["states"].append({"state_id": "S3", "terminal": True, "description": "Cancelled"})
    m2["transitions"].append(
        {
            "transition_id": "T3",
            "operation": {"method": "POST", "path_template": "/orders/{id}/cancel"},
            "from_states": ["S1"],
            "to_state": "S3",
            "allowed_roles": ["customer"],
            "single_use": True,
            "provenance": "spec",
            "support_count": 0,
            "review_status": "confirmed",
        }
    )

    diff = diff_models(m1, m2)
    assert diff.is_empty is False
    assert diff.added_states == ["S3"]
    assert len(diff.added_transitions) == 1
    assert diff.added_transitions[0]["transition_id"] == "T3"
    summary = render_diff_summary(diff)
    assert "Added states" in summary
    assert "/orders/{id}/cancel" in summary


def test_modified_target_state_detected() -> None:
    m1 = _base_model()
    m2 = copy.deepcopy(m1)
    m2["states"].append({"state_id": "S_ALT", "terminal": True, "description": "Alt"})
    m2["transitions"][1]["to_state"] = "S_ALT"

    diff = diff_models(m1, m2)
    assert diff.is_empty is False
    assert len(diff.modified_transitions) == 1
    mod = diff.modified_transitions[0]
    assert "to_state" in mod["changes"]
    assert mod["before"]["to_state"] == "S2"
    assert mod["after"]["to_state"] == "S_ALT"
    assert "Modified transitions" in render_diff_summary(diff)
