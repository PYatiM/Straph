"""Unit tests for services.model_builder.conflict_annotator."""

from __future__ import annotations

import json
from pathlib import Path

from services.model_builder.conflict_annotator import ConflictAnnotator

MODEL_CHECKOUT_PATH = (
    Path(__file__).resolve().parents[2] / "contracts" / "examples" / "model_checkout.json"
)


def test_load_conflict_config_yaml_and_json(tmp_path: Path) -> None:
    yaml_file = tmp_path / "conflicts.yaml"
    yaml_file.write_text(
        "conflicts:\n  - ['POST /orders/{id}/cancel', 'POST /orders/{id}/fulfill']\n",
        encoding="utf-8",
    )
    pairs_yaml = ConflictAnnotator.load_conflict_config(yaml_file)
    assert pairs_yaml == [("POST /orders/{id}/cancel", "POST /orders/{id}/fulfill")]

    json_file = tmp_path / "conflicts.json"
    json_file.write_text(
        json.dumps([["POST /orders/{id}/cancel", "POST /orders/{id}/fulfill"]]),
        encoding="utf-8",
    )
    pairs_json = ConflictAnnotator.load_conflict_config(json_file)
    assert pairs_json == [("POST /orders/{id}/cancel", "POST /orders/{id}/fulfill")]


def test_symmetric_conflict_annotation_on_checkout_model() -> None:
    checkout = json.loads(MODEL_CHECKOUT_PATH.read_text(encoding="utf-8"))
    annotator = ConflictAnnotator()

    annotated = annotator.annotate_model(
        checkout,
        [("POST /orders/{id}/cancel", "POST /orders/{id}/fulfill")],
    )

    by_path = {t["operation"]["path_template"]: t for t in annotated["transitions"]}
    cancel_tr = by_path["/orders/{id}/cancel"]
    fulfill_tr = by_path["/orders/{id}/fulfill"]

    assert "POST /orders/{id}/fulfill" in cancel_tr["conflicts"]
    assert "POST /orders/{id}/cancel" in fulfill_tr["conflicts"]
