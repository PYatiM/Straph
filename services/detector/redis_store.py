"""Redis-backed instance record store with atomic pipeline writes and TTL."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from redis.asyncio import Redis

from services.detector.store import InstanceRecord, InstanceStore

DEFAULT_IDLE_TIMEOUT_SEC = 3600


def _decode_str(value: Any, default: str = "") -> str:
    if value is None:
        return default
    if isinstance(value, bytes):
        return value.decode("utf-8")
    return str(value)


def _decode_map(raw: dict[Any, Any]) -> dict[str, str]:
    return {_decode_str(k): _decode_str(v) for k, v in raw.items()}


class RedisInstanceStore(InstanceStore):
    """Async Redis-backed instance store with atomic pipelines and TTL renewal."""

    def __init__(
        self,
        redis_client: Redis,
        idle_timeout_sec: int = DEFAULT_IDLE_TIMEOUT_SEC,
    ) -> None:
        if idle_timeout_sec <= 0:
            raise ValueError("idle_timeout_sec must be positive")
        self._redis = redis_client
        self.idle_timeout_sec = idle_timeout_sec

    @staticmethod
    def key_for(resource_type: str, resource_id: str) -> str:
        """Build canonical Redis key: straph:instance:{resource_type}:{resource_id}."""
        return f"straph:instance:{resource_type}:{resource_id}"

    @staticmethod
    def _serialize_record(record: InstanceRecord) -> dict[str, str]:
        return {
            "current_state": record.current_state,
            "owner_subject": record.owner_subject,
            "tainted": "1" if record.tainted else "0",
            "history_json": json.dumps(record.history),
            "idempotency_keys_json": json.dumps(sorted(record.idempotency_keys)),
        }

    @staticmethod
    def _deserialize_record(
        resource_type: str,
        resource_id: str,
        raw: dict[Any, Any],
    ) -> InstanceRecord:
        data = _decode_map(raw)
        history = json.loads(data.get("history_json", "[]"))
        idem_keys = set(json.loads(data.get("idempotency_keys_json", "[]")))
        tainted_val = data.get("tainted", "0").lower()
        tainted = tainted_val in ("1", "true", "yes")
        return InstanceRecord(
            resource_type=resource_type,
            resource_id=resource_id,
            current_state=data.get("current_state", "START"),
            owner_subject=data.get("owner_subject", "anonymous"),
            tainted=tainted,
            history=history,
            last_seen_ts=datetime.now(UTC),
            idempotency_keys=idem_keys,
        )

    async def get_or_create(
        self,
        resource_type: str,
        resource_id: str,
        initial_state: str = "START",
        owner_subject: str = "anonymous",
    ) -> InstanceRecord:
        """Get existing instance record from Redis or create and persist a new one."""
        key = self.key_for(resource_type, resource_id)
        raw = await self._redis.hgetall(key)
        if raw:
            record = self._deserialize_record(resource_type, resource_id, raw)
            if record.owner_subject == "anonymous" and owner_subject != "anonymous":
                record.owner_subject = owner_subject
                await self.update(record)
            return record

        record = InstanceRecord(
            resource_type=resource_type,
            resource_id=resource_id,
            current_state=initial_state,
            history=[],
            owner_subject=owner_subject,
            tainted=False,
            last_seen_ts=datetime.now(UTC),
            idempotency_keys=set(),
        )
        await self.update(record)
        return record

    async def get(self, resource_type: str, resource_id: str) -> InstanceRecord | None:
        """Retrieve instance record from Redis if present."""
        key = self.key_for(resource_type, resource_id)
        raw = await self._redis.hgetall(key)
        if not raw:
            return None
        return self._deserialize_record(resource_type, resource_id, raw)

    async def update(self, record: InstanceRecord) -> None:
        """Atomically persist instance fields and renew TTL via Redis pipeline."""
        key = self.key_for(record.resource_type, record.resource_id)
        existing_owner = await self._redis.hget(key, "owner_subject")
        bound_owner = _decode_str(existing_owner)
        if bound_owner and bound_owner != "anonymous":
            record.owner_subject = bound_owner

        mapping = self._serialize_record(record)
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.hset(key, mapping=mapping)
            pipe.expire(key, self.idle_timeout_sec)
            await pipe.execute()
