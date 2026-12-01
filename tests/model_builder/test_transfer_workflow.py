"""Unit tests for services.model_builder.transfer_workflow."""

from __future__ import annotations

import json
from pathlib import Path

from jsonschema import Draft7Validator

from services.model_builder.transfer_workflow import (
    DEFAULT_OUTPUT_PATH,
    MODEL_SCHEMA_PATH,
    build_transfer_model,
)


def test_transfer_model_schema_and_target_uniqueness(tmp_path: Path) -> None:
    out_file = tmp_path / "model_transfer_2fa.json"
    model = build_transfer_model(output_path=out_file)
    assert out_file.exists()

    schema = json.loads(MODEL_SCHEMA_PATH.read_text(encoding="utf-8"))
    errors = list(Draft7Validator(schema).iter_errors(model))
    assert errors == []

    expected_states = {
        "TRANSFER_INIT",
        "AUTH_PENDING",
        "OTP_SENT",
        "VERIFIED",
        "EXECUTED",
        "REJECTED",
    }
    state_ids = {s["state_id"] for s in model["states"]}
    assert state_ids == expected_states

    # Verify target-uniqueness invariant and single_use on confirm transfer
    targets: dict[tuple[str, str], set[str]] = {}
    confirm_tr = None
    for tr in model["transitions"]:
        assert set(tr["from_states"]) <= state_ids
        assert tr["to_state"] in state_ids
        key = (tr["operation"]["method"], tr["operation"]["path_template"])
        targets.setdefault(key, set()).add(tr["to_state"])
        if tr["operation"]["path_template"] == "/transfers/{id}/confirm":
            confirm_tr = tr

    assert all(len(v) == 1 for v in targets.values())
    assert confirm_tr is not None
    assert confirm_tr["single_use"] is True


def test_default_transfer_model_file_generated() -> None:
    model = build_transfer_model(output_path=DEFAULT_OUTPUT_PATH)
    assert DEFAULT_OUTPUT_PATH.exists()
    loaded = json.loads(DEFAULT_OUTPUT_PATH.read_text(encoding="utf-8"))
    assert loaded == model
