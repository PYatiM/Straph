"""Unit tests for services.model_builder.promotion."""

from __future__ import annotations

import pytest

from services.model_builder.promotion import TransitionPromoter


def _sample_model() -> dict:
    return {
        "model_version": "9fceb02d41@2026-10-13T09:00:00Z",
        "resource_type": "orders",
        "initial_state": "S0",
        "states": [
            {"state_id": "S0", "terminal": False, "description": "Initial"},
            {"state_id": "S1", "terminal": True, "description": "Done"},
        ],
        "transitions": [
            {
                "transition_id": "T_SPEC",
                "operation": {"method": "POST", "path_template": "/orders"},
                "from_states": ["S0"],
                "to_state": "S1",
                "allowed_roles": ["customer"],
                "single_use": False,
                "provenance": "spec",
                "support_count": 0,
                "review_status": "candidate",
            },
            {
                "transition_id": "T_TRACE_LOW",
                "operation": {"method": "POST", "path_template": "/orders/{id}/retry"},
                "from_states": ["S0"],
                "to_state": "S1",
                "allowed_roles": ["customer"],
                "single_use": False,
                "provenance": "trace",
                "support_count": 49,
                "review_status": "candidate",
            },
            {
                "transition_id": "T_TRACE_HIGH",
                "operation": {"method": "POST", "path_template": "/orders/{id}/fast-track"},
                "from_states": ["S0"],
                "to_state": "S1",
                "allowed_roles": ["customer"],
                "single_use": False,
                "provenance": "trace",
                "support_count": 50,
                "review_status": "candidate",
            },
        ],
    }


def test_trace_only_remains_candidate_below_threshold_and_promotes_at_threshold() -> None:
    promoter = TransitionPromoter(support_threshold=50)
    evaluated = promoter.apply_promotion_rules(_sample_model())
    by_id = {t["transition_id"]: t for t in evaluated["transitions"]}

    assert by_id["T_SPEC"]["review_status"] == "confirmed"
    assert by_id["T_TRACE_LOW"]["review_status"] == "candidate"
    assert by_id["T_TRACE_HIGH"]["review_status"] == "confirmed"


def test_manual_override_and_promote_candidate() -> None:
    promoter = TransitionPromoter(support_threshold=50)
    evaluated = promoter.apply_promotion_rules(_sample_model(), manual_overrides={"T_TRACE_LOW"})
    by_id = {t["transition_id"]: t for t in evaluated["transitions"]}
    assert by_id["T_TRACE_LOW"]["review_status"] == "confirmed"

    base = _sample_model()
    promoted = promoter.promote_candidate(base, "T_TRACE_LOW")
    promoted_by_id = {t["transition_id"]: t for t in promoted["transitions"]}
    assert promoted_by_id["T_TRACE_LOW"]["review_status"] == "confirmed"

    with pytest.raises(KeyError):
        promoter.promote_candidate(base, "T_MISSING")
