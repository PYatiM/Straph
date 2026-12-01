"""Factory for detector InstanceStore with automatic in-memory fallback."""

from __future__ import annotations

import logging
import os
from typing import Any

import redis
import redis.asyncio as aioredis

from services.detector.redis_store import DEFAULT_IDLE_TIMEOUT_SEC, RedisInstanceStore
from services.detector.store import InMemoryInstanceStore, InstanceStore

log = logging.getLogger("straph.detector.store_factory")


def _get_cfg_value(config: Any, key: str, default: Any = None) -> Any:
    """Read configuration key from a mapping, attribute object, or environment."""
    if isinstance(config, dict):
        if key in config:
            return config[key]
        if key.lower() in config:
            return config[key.lower()]
    elif config is not None:
        if hasattr(config, key):
            return getattr(config, key)
        if hasattr(config, key.lower()):
            return getattr(config, key.lower())
    return os.getenv(key, default)


def _ping_redis(redis_url: str) -> bool:
    """Perform a synchronous Redis PING check with a short connection timeout."""
    client = redis.Redis.from_url(
        redis_url,
        socket_connect_timeout=1.0,
        socket_timeout=1.0,
    )
    try:
        return bool(client.ping())
    finally:
        client.close()


def get_instance_store(
    config: dict[str, Any] | Any | None = None,
    *,
    redis_client: aioredis.Redis | None = None,
) -> InstanceStore:
    """Instantiate RedisInstanceStore when configured and reachable, else InMemoryInstanceStore."""
    store_type = str(_get_cfg_value(config, "STORE_TYPE", "memory")).strip().lower()
    redis_url = str(_get_cfg_value(config, "REDIS_URL", "redis://localhost:6379/0"))
    idle_timeout_sec = int(_get_cfg_value(config, "IDLE_TIMEOUT_SEC", DEFAULT_IDLE_TIMEOUT_SEC))

    if store_type == "redis":
        try:
            if _ping_redis(redis_url):
                client = redis_client or aioredis.Redis.from_url(redis_url, decode_responses=True)
                return RedisInstanceStore(client, idle_timeout_sec=idle_timeout_sec)
            log.warning(
                "Redis ping returned False for %s; falling back to InMemoryInstanceStore",
                redis_url,
            )
        except Exception as exc:  # noqa: BLE001
            log.warning(
                "Redis connection failed (%s); falling back to InMemoryInstanceStore",
                exc,
            )
        return InMemoryInstanceStore()

    log.warning("Using InMemoryInstanceStore (STORE_TYPE=%s)", store_type)
    return InMemoryInstanceStore()
