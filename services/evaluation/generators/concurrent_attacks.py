"""Concurrent race-condition attack generators (Prompt P150).

Uses ``asyncio.gather`` to simulate parallel gateway arrivals targeting the same
entity at identical millisecond ``ts_received`` timestamps:
1. Attack 7 — Concurrent Double Refund: N parallel ``POST /orders/{id}/refund`` calls.
2. Attack 8 — Concurrent Cancel vs Fulfill: simultaneous ``POST /orders/{id}/cancel``
   and ``POST /orders/{id}/fulfill`` calls on an active order.
"""

from __future__ import annotations

import asyncio
import json
import random
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from jsonschema import Draft7Validator

from services.evaluation.labels import ExpectedLabel, ExpectedRule, GroundTruthLabel

SCENARIO_CONCURRENT_DOUBLE_REFUND = "ATTACK_7_CONCURRENT_DOUBLE_REFUND"
SCENARIO_CONCURRENT_CANCEL_VS_CONFIRM = "ATTACK_8_CONCURRENT_CANCEL_VS_CONFIRM"

_EVENT_SCHEMA_PATH = Path(__file__).resolve().parents[3] / "contracts" / "event.schema.json"
_EVENT_VALIDATOR = Draft7Validator(json.loads(_EVENT_SCHEMA_PATH.read_text(encoding="utf-8")))
_DEFAULT_REFUND_TS = datetime(2026, 10, 29, 13, 0, 0, tzinfo=UTC)
_DEFAULT_CONFLICT_TS = datetime(2026, 10, 29, 13, 5, 0, tzinfo=UTC)


def _seeded_uuid4(rng: random.Random) -> str:
    return str(uuid.UUID(int=rng.getrandbits(128), version=4))


def _format_ts(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


async def generate_concurrent_double_refund(
    order_id: str,
    burst_size: int = 5,
    *,
    seed: int = 42,
    arrival_ts: datetime | None = None,
) -> list[dict[str, Any]]:
    """Generate ``burst_size`` parallel ``POST /orders/{id}/refund`` events via ``asyncio.gather``.

    All emitted events share the exact same ``ts_received`` millisecond timestamp to
    simulate concurrent gateway arrival on a single order.
    """
    if not isinstance(order_id, str) or not order_id.strip():
        raise ValueError("order_id must be a non-empty string.")
    if burst_size < 1:
        raise ValueError("burst_size must be at least 1.")

    clean_order_id = order_id.strip()
    ts_rec = arrival_ts if arrival_ts is not None else _DEFAULT_REFUND_TS
    ts_rec_str = _format_ts(ts_rec)
    rng = random.Random(f"concurrent_double_refund:{clean_order_id}:{burst_size}:{seed}")
    event_ids = [_seeded_uuid4(rng) for _ in range(burst_size)]

    async def _build_refund(idx: int, event_id: str) -> dict[str, Any]:
        await asyncio.sleep(0)
        ts_comp = ts_rec + timedelta(milliseconds=30 + idx)
        event: dict[str, Any] = {
            "event_id": event_id,
            "ts_received": ts_rec_str,
            "ts_completed": _format_ts(ts_comp),
            "subject": {
                "issuer": "straph-eval",
                "sub": f"support-agent-{idx + 1}",
                "role": "support",
            },
            "session_id": f"sess-support-burst-{clean_order_id}-{idx + 1}",
            "token_id": f"tok-support-burst-{clean_order_id}-{idx + 1}",
            "operation": {
                "method": "POST",
                "path_template": "/orders/{id}/refund",
            },
            "resource_type": "Order",
            "resource_id": clean_order_id,
            "status_code": 200,
        }
        _EVENT_VALIDATOR.validate(event)
        return event

    results = await asyncio.gather(*(_build_refund(i, ev_id) for i, ev_id in enumerate(event_ids)))
    return list(results)


async def generate_concurrent_cancel_vs_confirm(
    order_id: str,
    *,
    seed: int = 42,
    arrival_ts: datetime | None = None,
) -> list[dict[str, Any]]:
    """Fire ``POST /orders/{id}/cancel`` and ``POST /orders/{id}/fulfill`` simultaneously.

    Both events share an identical ``ts_received`` millisecond timestamp targeting the
    same active order.
    """
    if not isinstance(order_id, str) or not order_id.strip():
        raise ValueError("order_id must be a non-empty string.")

    clean_order_id = order_id.strip()
    ts_rec = arrival_ts if arrival_ts is not None else _DEFAULT_CONFLICT_TS
    ts_rec_str = _format_ts(ts_rec)
    rng = random.Random(f"concurrent_cancel_vs_confirm:{clean_order_id}:{seed}")
    cancel_id = _seeded_uuid4(rng)
    fulfill_id = _seeded_uuid4(rng)

    async def _build_cancel() -> dict[str, Any]:
        await asyncio.sleep(0)
        event: dict[str, Any] = {
            "event_id": cancel_id,
            "ts_received": ts_rec_str,
            "ts_completed": _format_ts(ts_rec + timedelta(milliseconds=35)),
            "subject": {
                "issuer": "straph-eval",
                "sub": f"customer-{clean_order_id}",
                "role": "customer",
            },
            "session_id": f"sess-cust-{clean_order_id}",
            "token_id": f"tok-cust-{clean_order_id}",
            "operation": {
                "method": "POST",
                "path_template": "/orders/{id}/cancel",
            },
            "resource_type": "Order",
            "resource_id": clean_order_id,
            "status_code": 200,
        }
        _EVENT_VALIDATOR.validate(event)
        return event

    async def _build_fulfill() -> dict[str, Any]:
        await asyncio.sleep(0)
        event: dict[str, Any] = {
            "event_id": fulfill_id,
            "ts_received": ts_rec_str,
            "ts_completed": _format_ts(ts_rec + timedelta(milliseconds=40)),
            "subject": {
                "issuer": "straph-eval",
                "sub": "warehouse-worker-1",
                "role": "warehouse",
            },
            "session_id": "sess-warehouse-worker",
            "token_id": "tok-warehouse-worker",
            "operation": {
                "method": "POST",
                "path_template": "/orders/{id}/fulfill",
            },
            "resource_type": "Order",
            "resource_id": clean_order_id,
            "status_code": 200,
        }
        _EVENT_VALIDATOR.validate(event)
        return event

    cancel_ev, fulfill_ev = await asyncio.gather(_build_cancel(), _build_fulfill())
    return [cancel_ev, fulfill_ev]


async def generate_concurrent_double_refund_with_labels(
    order_id: str,
    burst_size: int = 5,
    *,
    seed: int = 42,
    arrival_ts: datetime | None = None,
) -> tuple[list[dict[str, Any]], list[GroundTruthLabel]]:
    """Generate concurrent double-refund events paired with ground-truth labels."""
    events = await generate_concurrent_double_refund(
        order_id, burst_size=burst_size, seed=seed, arrival_ts=arrival_ts
    )
    labels = [
        GroundTruthLabel(
            event_id=ev["event_id"],
            is_violation=idx > 0,
            expected_label=ExpectedLabel.REPLAYED if idx > 0 else ExpectedLabel.BENIGN,
            expected_rule=ExpectedRule.R1 if idx > 0 else None,
            missing_ops=[],
            scenario_id=SCENARIO_CONCURRENT_DOUBLE_REFUND,
            seed=seed,
        )
        for idx, ev in enumerate(events)
    ]
    return events, labels


async def generate_concurrent_cancel_vs_confirm_with_labels(
    order_id: str,
    *,
    seed: int = 42,
    arrival_ts: datetime | None = None,
) -> tuple[list[dict[str, Any]], list[GroundTruthLabel]]:
    """Generate concurrent cancel-vs-fulfill events paired with ground-truth labels."""
    events = await generate_concurrent_cancel_vs_confirm(order_id, seed=seed, arrival_ts=arrival_ts)
    labels = [
        GroundTruthLabel(
            event_id=events[0]["event_id"],
            is_violation=False,
            expected_label=ExpectedLabel.BENIGN,
            expected_rule=None,
            missing_ops=[],
            scenario_id=SCENARIO_CONCURRENT_CANCEL_VS_CONFIRM,
            seed=seed,
        ),
        GroundTruthLabel(
            event_id=events[1]["event_id"],
            is_violation=True,
            expected_label=ExpectedLabel.OUT_OF_ORDER,
            expected_rule=ExpectedRule.R3,
            missing_ops=[],
            scenario_id=SCENARIO_CONCURRENT_CANCEL_VS_CONFIRM,
            seed=seed,
        ),
    ]
    return events, labels
