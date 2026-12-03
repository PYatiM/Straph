"""Unit tests for the composite multi-workflow benchmark stream builder (Prompt P153)."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from jsonschema import Draft7Validator

from services.evaluation.composite_stream_builder import (
    build_multi_workflow_stream,
    load_stream_jsonl,
)

EVENT_SCHEMA_PATH = Path(__file__).resolve().parents[2] / "contracts" / "event.schema.json"
EVENT_VALIDATOR = Draft7Validator(json.loads(EVENT_SCHEMA_PATH.read_text(encoding="utf-8")))


def test_build_multi_workflow_stream_ordering_and_synchronicity(tmp_path: Path) -> None:
    out_file = tmp_path / "multi_workflow_seed42.jsonl"
    events, labels = build_multi_workflow_stream(seed=42, output_path=out_file, save=True)

    assert len(events) == len(labels)
    assert len(events) > 500
    assert out_file.is_file()

    # Verify JSONL persistence matches returned stream
    loaded = load_stream_jsonl(out_file)
    assert loaded == events

    # Verify chronological ordering and 1:1 label synchronicity
    prev_ts: datetime | None = None
    seen_event_ids: set[str] = set()
    for event, label in zip(events, labels, strict=True):
        EVENT_VALIDATOR.validate(event)
        assert event["event_id"] == label.event_id
        assert event["event_id"] not in seen_event_ids
        seen_event_ids.add(event["event_id"])

        curr_ts = datetime.fromisoformat(event["ts_received"])
        if prev_ts is not None:
            assert curr_ts >= prev_ts
        prev_ts = curr_ts


def test_build_multi_workflow_stream_contains_all_workflows_and_attacks(tmp_path: Path) -> None:
    events, labels = build_multi_workflow_stream(
        seed=42, output_path=tmp_path / "stream.jsonl", save=True
    )

    resource_types = {ev["resource_type"] for ev in events}
    assert {"Order", "Cart", "Transfer"}.issubset(resource_types)

    scenario_ids = {lbl.scenario_id for lbl in labels}
    expected_scenarios = {
        "LEGAL_CHECKOUT",
        "TRANSFER_CLEAN",
        "ATTACK_1_SKIP_PAYMENT",
        "ATTACK_2_ADDRESS_AFTER_SHIPPING",
        "ATTACK_3_DOUBLE_REFUND",
        "ATTACK_4_BOLA_CANCEL",
        "ATTACK_5_BFLA_FULFILL",
        "ATTACK_6_SPLIT_TOKEN_SKIP",
        "ATTACK_7_CONCURRENT_DOUBLE_REFUND",
        "ATTACK_8_CONCURRENT_CANCEL_VS_CONFIRM",
        "BENIGN_CONCURRENT_DOUBLE_CLICK",
        "BENIGN_CROSS_USER_CONCURRENCY",
    }
    assert expected_scenarios.issubset(scenario_ids)

    # 6 single-violation checkout attacks + 4 concurrent refund replays + 1 cancel/fulfill conflict
    violations = [lbl for lbl in labels if lbl.is_violation]
    assert len(violations) == 11


def test_build_multi_workflow_stream_is_deterministic(tmp_path: Path) -> None:
    ev_a, lbl_a = build_multi_workflow_stream(seed=42, output_path=tmp_path / "a.jsonl", save=True)
    ev_b, lbl_b = build_multi_workflow_stream(seed=42, output_path=tmp_path / "b.jsonl", save=True)
    assert ev_a == ev_b
    assert lbl_a == lbl_b
