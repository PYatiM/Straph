"""Unit tests for services.model_builder.versioning."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from services.model_builder.versioning import ModelVersionManager


def _base_model() -> dict:
    return {
        "model_version": "ignored@2026-01-01T00:00:00Z",
        "resource_type": "orders",
        "initial_state": "S0",
        "states": [
            {"state_id": "S0", "terminal": False, "description": "Initial"},
            {"state_id": "S1", "terminal": True, "description": "Created"},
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
                "support_count": 15,
                "review_status": "confirmed",
            }
        ],
    }


def test_content_hash_determinism_and_sensitivity() -> None:
    mgr = ModelVersionManager()
    m1 = _base_model()
    m2 = _base_model()
    m2["model_version"] = "different-stamp"

    h1 = mgr.generate_version_hash(m1)
    h2 = mgr.generate_version_hash(m2)
    assert len(h1) == 12
    assert h1 == h2

    # Adding one transition alters the hash
    m3 = _base_model()
    m3["transitions"].append(
        {
            "transition_id": "T2",
            "operation": {"method": "POST", "path_template": "/orders/{id}/cancel"},
            "from_states": ["S1"],
            "to_state": "S1",
            "allowed_roles": ["customer"],
            "single_use": True,
            "provenance": "spec",
            "support_count": 0,
            "review_status": "confirmed",
        }
    )
    h3 = mgr.generate_version_hash(m3)
    assert h3 != h1


def test_register_and_load_version(tmp_path: Path) -> None:
    mgr = ModelVersionManager()
    reg_path = tmp_path / "registry.json"
    m1 = _base_model()

    version_id = mgr.register_version(str(reg_path), m1, timestamp="20261013T090000Z")
    expected_hash = mgr.generate_version_hash(m1)
    assert version_id == f"v_{expected_hash}_20261013T090000Z"

    registry_data = json.loads(reg_path.read_text(encoding="utf-8"))
    assert len(registry_data["versions"]) == 1
    assert registry_data["versions"][0]["transition_count"] == 1
    assert registry_data["versions"][0]["version_hash"] == expected_hash

    loaded_by_hash = mgr.load_version(str(reg_path), expected_hash)
    loaded_by_full = mgr.load_version(str(reg_path), version_id)
    assert loaded_by_hash == loaded_by_full
    assert loaded_by_hash["model_version"] == version_id

    with pytest.raises(KeyError):
        mgr.load_version(str(reg_path), "deadbeef0000")
