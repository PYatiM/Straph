"""Atomic Redis sliding-window collision engine using Lua (Prompt P127).

Backed by Redis Sorted Sets (``ZADD``, ``ZRANGEBYSCORE``, ``ZREMRANGEBYSCORE``)
under key ``straph:collision:{resource_type}:{resource_id}``. Each incoming event
executes a single atomic Lua script that prunes expired entries, checks for
same-operation one-shot, conflicting-operation, or cross-identity collisions, and
records non-colliding events with a sliding TTL.
"""

from __future__ import annotations

from collections.abc import Collection
from typing import Any

from services.detector.collision import (
    DEFAULT_ONE_SHOT_OPS,
    CollisionResult,
    extract_operation_key,
    extract_timestamp_ms,
)

COLLISION_LUA_SCRIPT = """
local key = KEYS[1]
local idemp_key = KEYS[2]
local current_ts = tonumber(ARGV[1])
local window_ms = tonumber(ARGV[2])
local member = ARGV[3]
local event_id = ARGV[4]
local op = ARGV[5]
local sub = ARGV[6]
local is_one_shot = ARGV[7]
local conflicts_csv = ARGV[8]
local ttl_ms = tonumber(ARGV[9])
local idemp_member = ARGV[10]

-- 0. Idempotency key filter: suppress benign retries / double-clicks on identical op
if idemp_member ~= nil and idemp_member ~= '' then
    if redis.call('SISMEMBER', idemp_key, idemp_member) == 1 then
        return nil
    end
end

local min_score = current_ts - window_ms
local max_score = current_ts + window_ms

-- 1. Prune entries strictly older than current_ts - window_ms
redis.call('ZREMRANGEBYSCORE', key, '-inf', min_score - 1)

-- Parse conflicts set from comma-separated string
local conflicts = {}
if conflicts_csv ~= nil and conflicts_csv ~= '' then
    for token in string.gmatch(conflicts_csv, '([^,]+)') do
        conflicts[token] = true
    end
end

-- 2. Inspect existing members within [current_ts - window_ms, current_ts + window_ms]
local members = redis.call('ZRANGEBYSCORE', key, min_score, max_score)

local conflict_result = nil
local cross_identity_result = nil

for _, existing in ipairs(members) do
    local m_id, m_op, m_sub = string.match(existing, '^([^:]+):([^:]+):(.*)$')
    if m_id ~= nil and m_id ~= event_id then
        -- Case 1: SAME_OPERATION (one-shot)
        if is_one_shot == '1' and m_op == op then
            return {'SAME_OPERATION', m_id, m_op}
        end
        -- Case 2: CONFLICTING_OPERATIONS
        if conflict_result == nil and conflicts[m_op] then
            conflict_result = {'CONFLICTING_OPERATIONS', m_id, m_op}
        end
        -- Case 3: CROSS_IDENTITY
        if cross_identity_result == nil and sub ~= '' and m_sub ~= '' and m_sub ~= sub then
            cross_identity_result = {'CROSS_IDENTITY', m_id, m_op}
        end
    end
end

if conflict_result ~= nil then
    return conflict_result
end

if cross_identity_result ~= nil then
    return cross_identity_result
end

-- 4. No conflict: atomically record current event (and idempotency key if present) with TTL
redis.call('ZADD', key, current_ts, member)
redis.call('PEXPIRE', key, ttl_ms)
if idemp_member ~= nil and idemp_member ~= '' then
    redis.call('SADD', idemp_key, idemp_member)
    redis.call('PEXPIRE', idemp_key, ttl_ms)
end
return nil
"""


def _decode_str(value: Any) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8")
    return str(value)


class RedisCollisionEngine:
    """Redis Sorted-Set + Lua atomic sliding-window collision detector."""

    def __init__(
        self,
        redis_client: Any,
        *,
        window_ms: int = 100,
        conflicts_map: dict[str, list[str]] | None = None,
        one_shot_ops: Collection[str] | None = None,
    ) -> None:
        if window_ms < 0:
            raise ValueError("window_ms must be non-negative.")
        self._redis = redis_client
        self.window_ms = window_ms
        self._conflicts_map: dict[str, set[str]] = {}
        if conflicts_map:
            for op, targets in conflicts_map.items():
                self._conflicts_map.setdefault(op, set()).update(targets)
                for target in targets:
                    self._conflicts_map.setdefault(target, set()).add(op)
        self._one_shot_ops: frozenset[str] = (
            DEFAULT_ONE_SHOT_OPS if one_shot_ops is None else frozenset(one_shot_ops)
        )
        self._script = self._redis.register_script(COLLISION_LUA_SCRIPT)

    @staticmethod
    def _collision_key(resource_type: str, resource_id: str) -> str:
        return f"straph:collision:{resource_type}:{resource_id}"

    @staticmethod
    def _idempotency_key(resource_type: str, resource_id: str) -> str:
        return f"straph:idemp:{resource_type}:{resource_id}"

    def check_collision(self, event: dict[str, Any]) -> CollisionResult | None:
        """Atomically evaluate and record ``event`` in the Redis sliding window."""
        res_type = event.get("resource_type")
        res_id = event.get("resource_id")
        if not res_type or not res_id:
            return None

        event_id = str(event.get("event_id", ""))
        op = extract_operation_key(event)
        ts_ms = extract_timestamp_ms(event)
        subj = event.get("subject", {})
        sub = str(subj.get("sub") or subj.get("identity") or "") if isinstance(subj, dict) else ""

        raw_idem = event.get("idempotency_key")
        idemp_member = (
            f"{raw_idem.strip()}|{op}" if isinstance(raw_idem, str) and raw_idem.strip() else ""
        )

        is_one_shot = "1" if (event.get("one_shot") is True or op in self._one_shot_ops) else "0"
        conflicts_csv = ",".join(sorted(self._conflicts_map.get(op, ())))
        ttl_ms = max(self.window_ms * 2, 1000)

        key = self._collision_key(str(res_type), str(res_id))
        idemp_key = self._idempotency_key(str(res_type), str(res_id))
        member = f"{event_id}:{op}:{sub}"

        raw_result = self._script(
            keys=[key, idemp_key],
            args=[
                ts_ms,
                self.window_ms,
                member,
                event_id,
                op,
                sub,
                is_one_shot,
                conflicts_csv,
                ttl_ms,
                idemp_member,
            ],
        )

        if raw_result is None:
            return None

        collision_type = _decode_str(raw_result[0])
        conflicting_event_id = _decode_str(raw_result[1])
        conflicting_op = _decode_str(raw_result[2])
        return CollisionResult(
            is_collision=True,
            collision_type=collision_type,
            conflicting_event_id=conflicting_event_id,
            operation_pair=(conflicting_op, op),
        )
