"""Unit tests for benign concurrency scenario generators (Prompt P151)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft7Validator

from services.evaluation.generators.concurrent_benign import (
    generate_benign_double_click,
    generate_benign_double_click_with_labels,
    generate_cross_user_concurrency,
    generate_cross_user_concurrency_with_labels,
)
from services.evaluation.labels import ExpectedLabel

EVENT_SCHEMA_PATH = Path(__file__).resolve().parents[2] / "contracts" / "event.schema.json"
EVENT_VALIDATOR = Draft7Validator(json.loads(EVENT_SCHEMA_PATH.read_text(encoding="utf-8")))


def test_benign_double_click_shares_idempotency_key_and_zero_violations() -> None:
    events, labels = generate_benign_double_click_with_labels("ord-click-001")

    assert len(events) == 2
    assert len(labels) == 2
    assert events[0]["ts_received"] == events[1]["ts_received"]
    assert events[0]["idempotency_key"] == events[1]["idempotency_key"]
    assert events[0]["idempotency_key"] is not None
    assert events[0]["event_id"] != events[1]["event_id"]

    for ev, lbl in zip(events, labels, strict=True):
        EVENT_VALIDATOR.validate(ev)
        assert ev["operation"] == {"method": "POST", "path_template": "/orders/{id}/payment"}
        assert ev["resource_id"] == "ord-click-001"
        assert lbl.is_violation is False
        assert lbl.expected_label == ExpectedLabel.BENIGN
        assert lbl.expected_rule is None


def test_cross_user_concurrency_distinct_orders_and_zero_violations() -> None:
    events, labels = generate_cross_user_concurrency_with_labels(count=10)

    assert len(events) == 30
    assert len(labels) == 30

    distinct_orders = {ev["resource_id"] for ev in events}
    distinct_users = {ev["subject"]["sub"] for ev in events}
    assert len(distinct_orders) == 10
    assert len(distinct_users) == 10

    for ev, lbl in zip(events, labels, strict=True):
        EVENT_VALIDATOR.validate(ev)
        assert ev["event_id"] == lbl.event_id
        assert lbl.is_violation is False
        assert lbl.expected_label == ExpectedLabel.BENIGN
        assert lbl.expected_rule is None


def test_invalid_inputs_raise() -> None:
    with pytest.raises(ValueError):
        generate_benign_double_click("   ")
    with pytest.raises(ValueError):
        generate_cross_user_concurrency(count=0)
