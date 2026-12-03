"""Benign concurrency scenario generators (Prompt P151).

Simulates legitimate concurrent client interactions that should NOT trigger alerts:
1. Idempotent double-click: two simultaneous ``POST /orders/{id}/payment`` calls
   sharing an identical ``idempotency_key``.
2. Cross-user concurrency: N distinct users executing checkout steps concurrently on
   completely distinct ``order_id``s.
"""

from __future__ import annotations

import json
import random
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from jsonschema import Draft7Validator

from services.evaluation.labels import ExpectedLabel, GroundTruthLabel

SCENARIO_BENIGN_DOUBLE_CLICK = "BENIGN_CONCURRENT_DOUBLE_CLICK"
SCENARIO_BENIGN_CROSS_USER = "BENIGN_CROSS_USER_CONCURRENCY"

_EVENT_SCHEMA_PATH = Path(__file__).resolve().parents[3] / "contracts" / "event.schema.json"
_EVENT_VALIDATOR = Draft7Validator(json.loads(_EVENT_SCHEMA_PATH.read_text(encoding="utf-8")))
_DEFAULT_DOUBLE_CLICK_TS = datetime(2026, 10, 29, 13, 10, 0, tzinfo=UTC)
_DEFAULT_CROSS_USER_TS = datetime(2026, 10, 29, 13, 15, 0, tzinfo=UTC)


def _seeded_uuid4(rng: random.Random) -> str:
    return str(uuid.UUID(int=rng.getrandbits(128), version=4))


def _format_ts(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def label_benign_events(
    events: list[dict[str, Any]],
    *,
    scenario_id: str,
    seed: int = 42,
) -> list[GroundTruthLabel]:
    """Create ``BENIGN`` (``is_violation=False``) ground-truth labels for all events."""
    return [
        GroundTruthLabel(
            event_id=ev["event_id"],
            is_violation=False,
            expected_label=ExpectedLabel.BENIGN,
            expected_rule=None,
            missing_ops=[],
            scenario_id=scenario_id,
            seed=seed,
        )
        for ev in events
    ]


def generate_benign_double_click(
    order_id: str,
    *,
    seed: int = 42,
    arrival_ts: datetime | None = None,
) -> list[dict[str, Any]]:
    """Generate two simultaneous ``POST /orders/{id}/payment`` events sharing an idempotency key."""
    if not isinstance(order_id, str) or not order_id.strip():
        raise ValueError("order_id must be a non-empty string.")

    clean_order_id = order_id.strip()
    rng = random.Random(f"benign_double_click:{clean_order_id}:{seed}")
    ts_rec = arrival_ts if arrival_ts is not None else _DEFAULT_DOUBLE_CLICK_TS
    ts_rec_str = _format_ts(ts_rec)
    idem_key = f"idem-pay-{clean_order_id}-{seed}"
    sub = f"customer-{clean_order_id}"
    session_id = f"sess-cust-{clean_order_id}"
    token_id = f"tok-cust-{clean_order_id}"

    events: list[dict[str, Any]] = []
    for idx in range(2):
        event: dict[str, Any] = {
            "event_id": _seeded_uuid4(rng),
            "ts_received": ts_rec_str,
            "ts_completed": _format_ts(ts_rec + timedelta(milliseconds=40 + idx * 5)),
            "subject": {
                "issuer": "straph-eval",
                "sub": sub,
                "role": "customer",
            },
            "session_id": session_id,
            "token_id": token_id,
            "operation": {
                "method": "POST",
                "path_template": "/orders/{id}/payment",
            },
            "resource_type": "Order",
            "resource_id": clean_order_id,
            "idempotency_key": idem_key,
            "status_code": 200,
        }
        _EVENT_VALIDATOR.validate(event)
        events.append(event)

    return events


def generate_benign_double_click_with_labels(
    order_id: str,
    *,
    seed: int = 42,
    arrival_ts: datetime | None = None,
) -> tuple[list[dict[str, Any]], list[GroundTruthLabel]]:
    """Generate benign double-click events along with BENIGN ground-truth labels."""
    events = generate_benign_double_click(order_id, seed=seed, arrival_ts=arrival_ts)
    labels = label_benign_events(events, scenario_id=SCENARIO_BENIGN_DOUBLE_CLICK, seed=seed)
    return events, labels


def generate_cross_user_concurrency(
    count: int = 10,
    *,
    seed: int = 42,
    arrival_ts: datetime | None = None,
) -> list[dict[str, Any]]:
    """Generate ``count`` users executing checkout steps concurrently on distinct order_ids."""
    if count < 1:
        raise ValueError("count must be at least 1.")

    rng = random.Random(f"benign_cross_user:{count}:{seed}")
    base_ts = arrival_ts if arrival_ts is not None else _DEFAULT_CROSS_USER_TS

    steps: list[tuple[str, str, int]] = [
        ("POST", "/orders", 201),
        ("PUT", "/orders/{id}/address", 200),
        ("POST", "/orders/{id}/payment", 200),
    ]

    events: list[dict[str, Any]] = []
    for step_idx, (method, path_template, status_code) in enumerate(steps):
        step_ts = base_ts + timedelta(seconds=step_idx * 2)
        for user_idx in range(count):
            order_id = f"ord-cross-{seed}-{user_idx + 1:03d}"
            sub = f"customer-cross-{user_idx + 1:03d}"
            ts_rec = step_ts + timedelta(milliseconds=user_idx * 2)
            event: dict[str, Any] = {
                "event_id": _seeded_uuid4(rng),
                "ts_received": _format_ts(ts_rec),
                "ts_completed": _format_ts(ts_rec + timedelta(milliseconds=35)),
                "subject": {
                    "issuer": "straph-eval",
                    "sub": sub,
                    "role": "customer",
                },
                "session_id": f"sess-{sub}",
                "token_id": f"tok-{sub}",
                "operation": {
                    "method": method,
                    "path_template": path_template,
                },
                "resource_type": "Order",
                "resource_id": order_id,
                "status_code": status_code,
            }
            _EVENT_VALIDATOR.validate(event)
            events.append(event)

    return events


def generate_cross_user_concurrency_with_labels(
    count: int = 10,
    *,
    seed: int = 42,
    arrival_ts: datetime | None = None,
) -> tuple[list[dict[str, Any]], list[GroundTruthLabel]]:
    """Generate cross-user concurrent checkout events paired with BENIGN labels."""
    events = generate_cross_user_concurrency(count=count, seed=seed, arrival_ts=arrival_ts)
    labels = label_benign_events(events, scenario_id=SCENARIO_BENIGN_CROSS_USER, seed=seed)
    return events, labels
