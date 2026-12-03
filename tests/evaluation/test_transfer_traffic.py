"""Unit tests for the 2FA Bank Transfer traffic and attack generator (Prompt P149)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft7Validator

from services.evaluation.generators.transfer_traffic import (
    MISSING_OTP_OPS,
    TransferTrafficGenerator,
)
from services.evaluation.labels import ExpectedLabel, ExpectedRule

EVENT_SCHEMA_PATH = Path(__file__).resolve().parents[2] / "contracts" / "event.schema.json"
EVENT_VALIDATOR = Draft7Validator(json.loads(EVENT_SCHEMA_PATH.read_text(encoding="utf-8")))


def test_generate_clean_sessions_schema_and_labels() -> None:
    gen = TransferTrafficGenerator()
    events, labels = gen.generate_clean_sessions(count=5, seed=42)

    assert len(events) == 20
    assert len(labels) == 20
    for event, label in zip(events, labels, strict=True):
        EVENT_VALIDATOR.validate(event)
        assert event["event_id"] == label.event_id
        assert event["resource_type"] == "Transfer"
        assert label.is_violation is False
        assert label.expected_label == ExpectedLabel.BENIGN
        assert label.expected_rule is None


def test_generate_clean_sessions_deterministic() -> None:
    gen = TransferTrafficGenerator()
    events_a, labels_a = gen.generate_clean_sessions(count=3, seed=99)
    events_b, labels_b = gen.generate_clean_sessions(count=3, seed=99)
    assert events_a == events_b
    assert labels_a == labels_b


def test_generate_otp_skip_attack() -> None:
    gen = TransferTrafficGenerator()
    events, labels = gen.generate_otp_skip_attack("tr-attack-001")

    assert len(events) == 2
    assert len(labels) == 2
    for event in events:
        EVENT_VALIDATOR.validate(event)

    assert events[0]["operation"]["path_template"] == "/transfers"
    assert labels[0].is_violation is False

    assert events[1]["operation"]["path_template"] == "/transfers/{id}/confirm"
    assert labels[1].is_violation is True
    assert labels[1].expected_label == ExpectedLabel.SKIPPED
    assert labels[1].expected_rule == ExpectedRule.R2
    assert labels[1].missing_ops == MISSING_OTP_OPS


def test_generate_transfer_replay_attack() -> None:
    gen = TransferTrafficGenerator()
    events, labels = gen.generate_transfer_replay_attack("tr-replay-001")

    assert len(events) == 5
    assert len(labels) == 5
    for event in events:
        EVENT_VALIDATOR.validate(event)

    assert all(not lbl.is_violation for lbl in labels[:4])
    assert events[3]["operation"]["path_template"] == "/transfers/{id}/confirm"
    assert events[4]["operation"]["path_template"] == "/transfers/{id}/confirm"
    assert labels[4].is_violation is True
    assert labels[4].expected_label == ExpectedLabel.REPLAYED
    assert labels[4].expected_rule == ExpectedRule.R1


def test_invalid_inputs_raise() -> None:
    gen = TransferTrafficGenerator()
    with pytest.raises(ValueError):
        gen.generate_clean_sessions(-1)
    with pytest.raises(ValueError):
        gen.generate_otp_skip_attack("   ")
    with pytest.raises(ValueError):
        gen.generate_transfer_replay_attack("")
