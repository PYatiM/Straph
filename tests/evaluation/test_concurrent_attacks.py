"""Unit tests for asyncio concurrent race-condition attack generators (Prompt P150)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from jsonschema import Draft7Validator

from services.evaluation.generators.concurrent_attacks import (
    generate_concurrent_cancel_vs_confirm,
    generate_concurrent_double_refund,
)

EVENT_SCHEMA_PATH = Path(__file__).resolve().parents[2] / "contracts" / "event.schema.json"
EVENT_VALIDATOR = Draft7Validator(json.loads(EVENT_SCHEMA_PATH.read_text(encoding="utf-8")))


def test_concurrent_double_refund_identical_timestamps_and_schema() -> None:
    events = asyncio.run(generate_concurrent_double_refund("ord-race-001", burst_size=5))

    assert len(events) == 5
    timestamps = {ev["ts_received"] for ev in events}
    assert len(timestamps) == 1

    event_ids = {ev["event_id"] for ev in events}
    assert len(event_ids) == 5

    for ev in events:
        EVENT_VALIDATOR.validate(ev)
        assert ev["resource_type"] == "Order"
        assert ev["resource_id"] == "ord-race-001"
        assert ev["operation"] == {"method": "POST", "path_template": "/orders/{id}/refund"}


def test_concurrent_cancel_vs_confirm_identical_timestamps_and_schema() -> None:
    events = asyncio.run(generate_concurrent_cancel_vs_confirm("ord-race-002"))

    assert len(events) == 2
    assert events[0]["ts_received"] == events[1]["ts_received"]
    assert events[0]["event_id"] != events[1]["event_id"]

    paths = {ev["operation"]["path_template"] for ev in events}
    assert paths == {"/orders/{id}/cancel", "/orders/{id}/fulfill"}

    for ev in events:
        EVENT_VALIDATOR.validate(ev)
        assert ev["resource_type"] == "Order"
        assert ev["resource_id"] == "ord-race-002"


def test_concurrent_attack_generators_invalid_inputs() -> None:
    with pytest.raises(ValueError):
        asyncio.run(generate_concurrent_double_refund("", burst_size=3))
    with pytest.raises(ValueError):
        asyncio.run(generate_concurrent_double_refund("ord-1", burst_size=0))
    with pytest.raises(ValueError):
        asyncio.run(generate_concurrent_cancel_vs_confirm("   "))
