"""Hypothesis property-based tests for partition, determinism, and non-interference (Prompt P131)."""

from __future__ import annotations

import inspect
import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import patch

from hypothesis import given, seed, settings
from hypothesis import strategies as st

from services.detector.classifier import (
    classify,
    history_has_op,
    normalize_op_template,
    normalize_path,
)
from services.detector.store import InstanceRecord
from services.detector.tables import ModelTables, load_tables
from services.detector.worker import DetectorWorker

ROOT_DIR = Path(__file__).resolve().parents[2]
CHECKOUT_MODEL_PATH = ROOT_DIR / "contracts" / "examples" / "model_checkout.json"
CHECKOUT_MODEL: dict[str, Any] = json.loads(CHECKOUT_MODEL_PATH.read_text(encoding="utf-8"))
CHECKOUT_TABLES: ModelTables = load_tables(CHECKOUT_MODEL)

# Build list of (method, path_template, authorized_role) from model_checkout.json
_MODEL_OPS: list[tuple[str, str, str]] = [
    (
        str(tr["operation"]["method"]),
        str(tr["operation"]["path_template"]),
        str(tr["allowed_roles"][0]),
    )
    for tr in CHECKOUT_MODEL["transitions"]
]

_BASE_TS = datetime(2026, 10, 29, 10, 0, 0, tzinfo=UTC)


def _build_event(
    idx: int,
    method: str,
    path_template: str,
    role: str,
    *,
    order_id: str = "ord-prop-1",
    status_code: int = 200,
) -> dict[str, Any]:
    ts_rec = _BASE_TS + timedelta(seconds=idx * 5)
    ts_comp = ts_rec + timedelta(milliseconds=30)
    sub = f"customer-{order_id}" if role == "customer" else f"{role}-svc-1"
    return {
        "event_id": str(
            uuid.UUID(int=(idx + 1) * 0x9E3779B97F4A7C15 & ((1 << 128) - 1), version=4)
        ),
        "ts_received": ts_rec.strftime("%Y-%m-%dT%H:%M:%S.") + f"{ts_rec.microsecond // 1000:03d}Z",
        "ts_completed": ts_comp.strftime("%Y-%m-%dT%H:%M:%S.")
        + f"{ts_comp.microsecond // 1000:03d}Z",
        "subject": {"issuer": "straph-prop", "sub": sub, "role": role},
        "session_id": f"sess-{sub}",
        "token_id": f"tok-{sub}",
        "operation": {"method": method, "path_template": path_template},
        "resource_type": "Order",
        "resource_id": order_id,
        "status_code": status_code,
    }


@st.composite
def checkout_operation_sequences(draw: st.DrawFn) -> list[tuple[str, str, str, int]]:
    """Generate random operation sequences over model_checkout.json."""
    length = draw(st.integers(min_value=1, max_value=12))
    steps: list[tuple[str, str, str, int]] = []
    for _ in range(length):
        method, path_template, role = draw(st.sampled_from(_MODEL_OPS))
        status_code = draw(st.sampled_from([200, 201, 400, 409]))
        steps.append((method, path_template, role, status_code))
    return steps


@seed(42)
@settings(max_examples=200, deadline=None)
@given(sequence=checkout_operation_sequences())
def test_partition_proposition_illegal_non_replay_fires_r2_xor_r3(
    sequence: list[tuple[str, str, str, int]],
) -> None:
    """For any modeled, authorized, non-replay illegal event, exactly one of R2 or R3 fires."""
    instance = InstanceRecord(
        resource_type="Order",
        resource_id="ord-prop-1",
        current_state=CHECKOUT_TABLES.initial_state,
        owner_subject="customer-ord-prop-1",
    )

    for idx, (method, path_template, role, status_code) in enumerate(sequence):
        event = _build_event(idx, method, path_template, role, status_code=status_code)
        op_key = normalize_op_template(method, path_template)
        norm_path = normalize_path(path_template)
        pre_state = instance.current_state

        valid_sources = CHECKOUT_TABLES.source_states.get(op_key, set())
        is_legal = pre_state in valid_sources
        is_replay = op_key in CHECKOUT_TABLES.one_shot_ops and history_has_op(
            instance.history, op_key, norm_path
        )

        result = classify(instance, event, CHECKOUT_TABLES)

        if not is_legal and not is_replay:
            assert result is not None
            assert result.is_violation is True
            assert (result.label, result.rule) in {("SKIPPED", "R2"), ("OUT_OF_ORDER", "R3")}

            reachable_states = CHECKOUT_TABLES.reachability.get(pre_state, set())
            reachable_ahead = any(src in reachable_states for src in valid_sources)
            if reachable_ahead:
                assert result.label == "SKIPPED"
                assert result.rule == "R2"
            else:
                assert result.label == "OUT_OF_ORDER"
                assert result.rule == "R3"


@seed(42)
@settings(max_examples=200, deadline=None)
@given(sequence=checkout_operation_sequences())
def test_determinism_invariant_byte_identical_alerts(
    sequence: list[tuple[str, str, str, int]],
) -> None:
    """Replaying an identical random event sequence produces byte-identical alerts across workers."""
    events = [
        _build_event(idx, method, path_template, role, status_code=status_code)
        for idx, (method, path_template, role, status_code) in enumerate(sequence)
    ]

    def _run_worker() -> bytes:
        counter = 0

        def _deterministic_uuid4() -> uuid.UUID:
            nonlocal counter
            counter += 1
            return uuid.UUID(int=counter, version=4)

        worker = DetectorWorker(model_dict=CHECKOUT_MODEL)
        alerts: list[dict[str, Any]] = []
        with patch("services.detector.alerts.uuid.uuid4", side_effect=_deterministic_uuid4):
            for ev in events:
                alert = worker.process_event(ev)
                if alert is not None:
                    alerts.append(alert)
        return json.dumps(alerts, sort_keys=True).encode("utf-8")

    bytes_run_1 = _run_worker()
    bytes_run_2 = _run_worker()
    assert bytes_run_1 == bytes_run_2


def test_non_interference_guard_classify_has_zero_rank_score_references() -> None:
    """Assert classify() source code contains zero references to rank_score."""
    source = inspect.getsource(classify)
    assert "rank_score" not in source
