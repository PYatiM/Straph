"""Unit tests for Neo4j CONFLICTS_WITH loading and partner queries."""

from __future__ import annotations

import json
from pathlib import Path

from services.model_builder.graph_queries import get_conflicting_transitions
from services.model_builder.neo4j_loader import InMemoryGraphDriver, Neo4jModelLoader

MODEL_CHECKOUT_PATH = (
    Path(__file__).resolve().parents[2] / "contracts" / "examples" / "model_checkout.json"
)


def test_load_conflicts_and_query_partners() -> None:
    checkout = json.loads(MODEL_CHECKOUT_PATH.read_text(encoding="utf-8"))
    driver = InMemoryGraphDriver()
    loader = Neo4jModelLoader()

    with driver.session() as session:
        loader.load_model(session, checkout)

    conflict_rels = driver.get_relationships("CONFLICTS_WITH")
    assert len(conflict_rels) >= 2

    cancel_conflicts = get_conflicting_transitions(driver, "POST /orders/{id}/cancel")
    assert "POST /orders/{id}/fulfill" in cancel_conflicts

    fulfill_conflicts = get_conflicting_transitions(driver, "POST /orders/{id}/fulfill")
    assert "POST /orders/{id}/cancel" in fulfill_conflicts
