"""Pure sliding-window collision detection logic for Stage 4 (Prompt P126).

Detects concurrent race-condition collisions on a single business entity within a
configurable millisecond window:
1. ``SAME_OPERATION``: duplicate one-shot operation on the same object within window.
2. ``CONFLICTING_OPERATIONS``: mutually exclusive operations (e.g. cancel vs fulfill).
3. ``CROSS_IDENTITY``: two distinct subjects acting on the same object within window.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from services.detector.classifier import normalize_op_template

COLLISION_SAME_OPERATION = "SAME_OPERATION"
COLLISION_CONFLICTING_OPERATIONS = "CONFLICTING_OPERATIONS"
COLLISION_CROSS_IDENTITY = "CROSS_IDENTITY"

DEFAULT_ONE_SHOT_OPS: frozenset[str] = frozenset(
    {
        "POST /orders/{id}/refund",
        "POST /transfers/{id}/confirm",
        "POST /transfers/{id}/verify-otp",
        "POST /transfers/{id}/otp/verify",
        "POST /transfers/{id}/cancel",
    }
)


@dataclass(frozen=True, slots=True)
class CollisionResult:
    """Result returned when a sliding-window collision is detected."""

    is_collision: bool
    collision_type: str
    conflicting_event_id: str
    operation_pair: tuple[str, str]


def extract_timestamp_ms(event: dict[str, Any]) -> int:
    """Extract event arrival timestamp as epoch milliseconds."""
    raw = event.get("ts_received") or event.get("ts_completed")
    if isinstance(raw, (int, float)):
        return int(raw)
    if isinstance(raw, str) and raw.strip():
        dt = datetime.fromisoformat(raw.strip())
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return int(dt.timestamp() * 1000)
    return 0


def extract_operation_key(event: dict[str, Any]) -> str:
    """Return normalized ``METHOD /path_template`` string for an event."""
    op_obj = event.get("operation", {})
    if isinstance(op_obj, str):
        return op_obj
    method = str(op_obj.get("method", "POST"))
    path_template = str(op_obj.get("path_template", ""))
    return normalize_op_template(method, path_template)


def _is_same_object(ev_a: dict[str, Any], ev_b: dict[str, Any]) -> bool:
    type_a = ev_a.get("resource_type")
    id_a = ev_a.get("resource_id")
    type_b = ev_b.get("resource_type")
    id_b = ev_b.get("resource_id")
    if not type_a or not id_a or not type_b or not id_b:
        return False
    return str(type_a) == str(type_b) and str(id_a) == str(id_b)


def _is_one_shot_op(
    event: dict[str, Any],
    op_key: str,
    one_shot_ops: Collection[str] | None,
) -> bool:
    if event.get("one_shot") is True:
        return True
    op_obj = event.get("operation")
    if isinstance(op_obj, dict) and op_obj.get("one_shot") is True:
        return True
    ops_set = DEFAULT_ONE_SHOT_OPS if one_shot_ops is None else one_shot_ops
    return op_key in ops_set


def _extract_subject(event: dict[str, Any]) -> str:
    subj = event.get("subject", {})
    if isinstance(subj, dict):
        return str(subj.get("sub") or subj.get("identity") or "")
    return ""


def detect_collision_pure(
    recent_events: list[dict[str, Any]],
    new_event: dict[str, Any],
    conflicts_map: dict[str, list[str]],
    window_ms: int,
    *,
    one_shot_ops: Collection[str] | None = None,
) -> CollisionResult | None:
    """Pure sliding-window collision detector over ``recent_events`` and ``new_event``.

    Evaluates recent events on the same ``(resource_type, resource_id)`` where
    ``|t_new - t_recent| <= window_ms`` in priority order:
    1. ``SAME_OPERATION`` (one-shot operation repeated within window)
    2. ``CONFLICTING_OPERATIONS`` (operation pair present in ``conflicts_map``)
    3. ``CROSS_IDENTITY`` (different subjects acting on the same object within window)

    Pairs sharing an identical non-empty ``idempotency_key`` are ignored as benign retries.
    """
    if window_ms < 0:
        raise ValueError("window_ms must be non-negative.")

    new_ts = extract_timestamp_ms(new_event)
    new_op = extract_operation_key(new_event)
    new_id = str(new_event.get("event_id", ""))
    new_sub = _extract_subject(new_event)
    new_idem = new_event.get("idempotency_key")
    new_is_one_shot = _is_one_shot_op(new_event, new_op, one_shot_ops)

    # Filter recent events on the same object within |t_new - t_recent| <= window_ms
    in_window: list[dict[str, Any]] = []
    for recent in recent_events:
        if not _is_same_object(recent, new_event):
            continue
        recent_id = str(recent.get("event_id", ""))
        if new_id and recent_id == new_id:
            continue
        recent_ts = extract_timestamp_ms(recent)
        if abs(new_ts - recent_ts) > window_ms:
            continue
        recent_idem = recent.get("idempotency_key")
        if (
            isinstance(new_idem, str)
            and new_idem
            and isinstance(recent_idem, str)
            and recent_idem == new_idem
        ):
            continue
        in_window.append(recent)

    # Case 1: SAME_OPERATION (one-shot)
    if new_is_one_shot:
        for recent in in_window:
            recent_op = extract_operation_key(recent)
            if recent_op == new_op:
                return CollisionResult(
                    is_collision=True,
                    collision_type=COLLISION_SAME_OPERATION,
                    conflicting_event_id=str(recent.get("event_id", "")),
                    operation_pair=(recent_op, new_op),
                )

    # Case 2: CONFLICTING_OPERATIONS
    new_conflicts = set(conflicts_map.get(new_op, ()))
    for recent in in_window:
        recent_op = extract_operation_key(recent)
        recent_conflicts = set(conflicts_map.get(recent_op, ()))
        if new_op in recent_conflicts or recent_op in new_conflicts:
            return CollisionResult(
                is_collision=True,
                collision_type=COLLISION_CONFLICTING_OPERATIONS,
                conflicting_event_id=str(recent.get("event_id", "")),
                operation_pair=(recent_op, new_op),
            )

    # Case 3: CROSS_IDENTITY
    if new_sub:
        for recent in in_window:
            recent_sub = _extract_subject(recent)
            if recent_sub and recent_sub != new_sub:
                recent_op = extract_operation_key(recent)
                return CollisionResult(
                    is_collision=True,
                    collision_type=COLLISION_CROSS_IDENTITY,
                    conflicting_event_id=str(recent.get("event_id", "")),
                    operation_pair=(recent_op, new_op),
                )

    return None
