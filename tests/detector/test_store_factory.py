"""Unit tests for get_instance_store factory and fallback behavior (Prompt P124)."""

from __future__ import annotations

import logging
from types import SimpleNamespace

import fakeredis.aioredis as fakeredis_async
import redis

from services.detector.redis_store import RedisInstanceStore
from services.detector.store import InMemoryInstanceStore
from services.detector.store_factory import get_instance_store


def test_factory_returns_in_memory_when_store_type_memory(caplog) -> None:
    """STORE_TYPE='memory' logs warning and returns InMemoryInstanceStore."""
    with caplog.at_level(logging.WARNING, logger="straph.detector.store_factory"):
        store = get_instance_store({"STORE_TYPE": "memory"})

    assert isinstance(store, InMemoryInstanceStore)
    assert any("InMemoryInstanceStore" in rec.message for rec in caplog.records)


def test_factory_returns_redis_store_when_ping_succeeds(monkeypatch) -> None:
    """STORE_TYPE='redis' with successful ping returns configured RedisInstanceStore."""
    fake_async_client = fakeredis_async.FakeRedis(decode_responses=True)
    monkeypatch.setattr("services.detector.store_factory._ping_redis", lambda _url: True)

    cfg = SimpleNamespace(
        STORE_TYPE="redis",
        REDIS_URL="redis://localhost:6379/0",
        IDLE_TIMEOUT_SEC=1800,
    )
    store = get_instance_store(cfg, redis_client=fake_async_client)

    assert isinstance(store, RedisInstanceStore)
    assert store.idle_timeout_sec == 1800


def test_factory_falls_back_to_in_memory_when_redis_fails(monkeypatch, caplog) -> None:
    """Failed Redis ping logs warning and falls back to InMemoryInstanceStore."""

    def _failing_ping(_url: str) -> bool:
        raise redis.ConnectionError("Connection refused")

    monkeypatch.setattr("services.detector.store_factory._ping_redis", _failing_ping)

    with caplog.at_level(logging.WARNING, logger="straph.detector.store_factory"):
        store = get_instance_store({"STORE_TYPE": "redis", "REDIS_URL": "redis://bad-host:6379/0"})

    assert isinstance(store, InMemoryInstanceStore)
    assert any("falling back to InMemoryInstanceStore" in rec.message for rec in caplog.records)


def test_factory_defaults_to_in_memory_when_config_missing(monkeypatch) -> None:
    """Missing STORE_TYPE defaults safely to InMemoryInstanceStore."""
    monkeypatch.delenv("STORE_TYPE", raising=False)
    store = get_instance_store({})
    assert isinstance(store, InMemoryInstanceStore)
