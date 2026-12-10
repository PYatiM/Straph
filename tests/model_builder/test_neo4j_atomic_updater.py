"""Unit tests for services.model_builder.neo4j_atomic_updater."""

from __future__ import annotations

from services.model_builder.neo4j_atomic_updater import AtomicNeo4jUpdater
from services.model_builder.neo4j_loader import InMemoryGraphDriver


def _make_model(version: str, state_ids: list[str], transition_id: str) -> dict:
    return {
        "model_version": version,
        "resource_type": "orders",
        "initial_state": state_ids[0],
        "states": [
            {"state_id": sid, "terminal": idx == len(state_ids) - 1, "description": sid}
            for idx, sid in enumerate(state_ids)
        ],
        "transitions": [
            {
                "transition_id": transition_id,
                "operation": {"method": "POST", "path_template": "/orders"},
                "from_states": [state_ids[0]],
                "to_state": state_ids[-1],
                "allowed_roles": ["customer"],
                "single_use": True,
                "provenance": "both",
                "support_count": 5,
                "review_status": "confirmed",
            }
        ],
    }


def test_atomic_swap_archives_old_and_activates_only_new_model() -> None:
    driver = InMemoryGraphDriver()
    updater = AtomicNeo4jUpdater()

    v1 = _make_model("v1_hash@2026-01-01T00:00:00Z", ["S0", "S1"], "T1_V1")
    v2 = _make_model("v2_hash@2026-01-02T00:00:00Z", ["S0_NEW", "S1_NEW"], "T1_V2")

    with driver.session() as session:
        updater.activate_model_version(session, v1)
        active_v1 = updater.get_active_nodes(driver)
        assert {s["state_id"] for s in active_v1["states"]} == {"S0", "S1"}
        assert {t["transition_id"] for t in active_v1["transitions"]} == {"T1_V1"}

        updater.activate_model_version(session, v2)
        active_v2 = updater.get_active_nodes(driver)
        assert {s["state_id"] for s in active_v2["states"]} == {"S0_NEW", "S1_NEW"}
        assert {t["transition_id"] for t in active_v2["transitions"]} == {"T1_V2"}

        # Metadata reflects new active version
        assert driver.nodes["ModelMetadata"]["active"]["active_version"] == (
            "v2_hash@2026-01-02T00:00:00Z"
        )

        # Old nodes are archived, not active
        archived_states = [
            props
            for props in driver.get_states().values()
            if "ArchivedVersion" in props.get("_labels", set())
        ]
        assert len(archived_states) == 2
        assert all("Active" not in s["_labels"] for s in archived_states)

        # Relationships are wired for the newly active v2 model
        outgoing = driver.get_relationships("OUTGOING")
        targets = driver.get_relationships("TARGET")
        next_edges = driver.get_relationships("NEXT")
        assert any(r["from_state"] == "S0_NEW" and r["transition_id"] == "T1_V2" for r in outgoing)
        assert any(r["transition_id"] == "T1_V2" and r["to_state"] == "S1_NEW" for r in targets)
        assert any(r["from_state"] == "S0_NEW" and r["to_state"] == "S1_NEW" for r in next_edges)
