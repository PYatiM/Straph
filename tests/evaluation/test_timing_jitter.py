"""Unit tests for the network arrival timing jitter simulator (Prompt P152)."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pytest
from jsonschema import Draft7Validator

from services.evaluation.generators.concurrent_benign import generate_cross_user_concurrency
from services.evaluation.generators.transfer_traffic import TransferTrafficGenerator
from services.evaluation.timing_jitter import TimingJitterSimulator

EVENT_SCHEMA_PATH = Path(__file__).resolve().parents[2] / "contracts" / "event.schema.json"
EVENT_VALIDATOR = Draft7Validator(json.loads(EVENT_SCHEMA_PATH.read_text(encoding="utf-8")))


def _parse_ts(ts: str) -> datetime:
    return datetime.fromisoformat(ts)


def test_apply_jitter_preserves_schema_and_determinism() -> None:
    events, _ = TransferTrafficGenerator().generate_clean_sessions(count=5, seed=42)
    sim = TimingJitterSimulator(distribution="uniform")

    out_a = sim.apply_jitter(events, jitter_ms_range=(5, 50), reorder_prob=0.05, seed=123)
    out_b = sim.apply_jitter(events, jitter_ms_range=(5, 50), reorder_prob=0.05, seed=123)

    assert out_a == out_b
    assert len(out_a) == len(events)
    assert out_a != events

    for orig, perturbed in zip(events, out_a, strict=True):
        EVENT_VALIDATOR.validate(perturbed)
        rec = _parse_ts(perturbed["ts_received"])
        comp = _parse_ts(perturbed["ts_completed"])
        assert comp >= rec
        assert rec >= _parse_ts(orig["ts_received"])


def test_gaussian_distribution_and_overlapping_reordering() -> None:
    # Cross-user events overlap within milliseconds so reorder_prob=1.0 swaps adjacent pairs
    events = generate_cross_user_concurrency(count=6, seed=7)
    sim = TimingJitterSimulator(distribution="gaussian")

    jittered = sim.apply_jitter(events, jitter_ms_range=(5, 40), reorder_prob=1.0, seed=7)

    assert len(jittered) == len(events)
    for ev in jittered:
        EVENT_VALIDATOR.validate(ev)
        assert _parse_ts(ev["ts_completed"]) >= _parse_ts(ev["ts_received"])

    orig_ids = [ev["event_id"] for ev in events]
    new_ids = [ev["event_id"] for ev in jittered]
    assert set(orig_ids) == set(new_ids)
    assert orig_ids != new_ids


def test_invalid_parameters_raise() -> None:
    sim = TimingJitterSimulator()
    with pytest.raises(ValueError):
        TimingJitterSimulator(distribution="exponential")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        sim.apply_jitter([], jitter_ms_range=(-1, 10))
    with pytest.raises(ValueError):
        sim.apply_jitter([], jitter_ms_range=(50, 10))
    with pytest.raises(ValueError):
        sim.apply_jitter([], reorder_prob=1.5)
