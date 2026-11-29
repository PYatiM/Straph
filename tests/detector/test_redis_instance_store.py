"""Unit tests for RedisInstanceStore using fakeredis (Prompt P123)."""

from __future__ import annotations

import json

import fakeredis.aioredis as fakeredis_async
import pytest

from services.detector.redis_store import RedisInstanceStore
from services.detector.store import InstanceRecord, InstanceStore


@pytest.mark.asyncio
async def test_redis_store_persistence_and_json_roundtrip() -> None:
    """State, owner, taint, history, and idempotency_keys roundtrip cleanly via Redis."""
    client = fakeredis_async.FakeRedis(decode_responses=True)
    store = RedisInstanceStore(client, idle_timeout_sec=120)
    assert isinstance(store, InstanceStore)

    try:
        rec = await store.get_or_create(
            "orders",
            "order-901",
            initial_state="CART_ACTIVE",
            owner_subject="cust-1",
        )
        assert rec.current_state == "CART_ACTIVE"
        assert rec.owner_subject == "cust-1"

        rec.current_state = "PAID"
        rec.tainted = True
        rec.history.append({"operation": "POST /orders/{id}/payment", "status": 200})
        rec.idempotency_keys.add("idem-123")
        await store.update(rec)

        key = "straph:instance:orders:order-901"
        raw_hash = await client.hgetall(key)
        assert raw_hash["current_state"] == "PAID"
        assert raw_hash["owner_subject"] == "cust-1"
        assert raw_hash["tainted"] == "1"
        assert json.loads(raw_hash["history_json"]) == [
            {"operation": "POST /orders/{id}/payment", "status": 200}
        ]
        assert json.loads(raw_hash["idempotency_keys_json"]) == ["idem-123"]

        loaded = await store.get("orders", "order-901")
        assert loaded is not None
        assert loaded.current_state == "PAID"
        assert loaded.owner_subject == "cust-1"
        assert loaded.tainted is True
        assert loaded.history == [{"operation": "POST /orders/{id}/payment", "status": 200}]
        assert loaded.idempotency_keys == {"idem-123"}
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_redis_store_ttl_set_and_renewed_on_update() -> None:
    """Every update sets and renews key TTL to idle_timeout_sec."""
    client = fakeredis_async.FakeRedis(decode_responses=True)
    store = RedisInstanceStore(client, idle_timeout_sec=600)
    key = RedisInstanceStore.key_for("orders", "order-902")

    try:
        rec = await store.get_or_create("orders", "order-902", owner_subject="cust-2")
        ttl_initial = await client.ttl(key)
        assert 590 <= ttl_initial <= 600

        # Simulate elapsed TTL then update
        await client.expire(key, 30)
        assert await client.ttl(key) <= 30

        rec.current_state = "SHIPPED"
        await store.update(rec)
        ttl_renewed = await client.ttl(key)
        assert 590 <= ttl_renewed <= 600
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_redis_store_preserves_bound_owner_immutability() -> None:
    """Bound non-anonymous owner_subject cannot be overwritten by subsequent updates."""
    client = fakeredis_async.FakeRedis(decode_responses=True)
    store = RedisInstanceStore(client, idle_timeout_sec=300)

    try:
        await store.get_or_create("orders", "order-903", owner_subject="cust-alice")
        tampered = InstanceRecord(
            resource_type="orders",
            resource_id="order-903",
            current_state="CANCELLED",
            owner_subject="cust-mallory",
        )
        await store.update(tampered)

        loaded = await store.get("orders", "order-903")
        assert loaded is not None
        assert loaded.owner_subject == "cust-alice"
        assert loaded.current_state == "CANCELLED"
    finally:
        await client.aclose()
