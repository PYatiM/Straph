"""Detector worker evaluating events against reference workflow models."""

from __future__ import annotations

import asyncio
import json
import logging
import os
from pathlib import Path
from typing import Any

from services.detector.alert_store import SQLiteAlertStore
from services.detector.alerts import AlertBuilder
from services.detector.classifier import ClassificationResult, classify, normalize_op_template
from services.detector.dedup import EventDeduplicator
from services.detector.redis_collision import RedisCollisionEngine
from services.detector.router import WorkflowModelRouter
from services.detector.store import InMemoryInstanceStore
from services.detector.tables import ModelTables, load_tables

log = logging.getLogger("straph.detector.worker")

ROOT_DIR = Path(__file__).resolve().parents[2]
CHECKOUT_MODEL_PATH = ROOT_DIR / "contracts" / "examples" / "model_checkout.json"


def _extract_conflicts_map(model_dict: dict[str, Any]) -> dict[str, list[str]]:
    """Build a mapping from normalized operation string to its declared conflict operations."""
    conflicts_map: dict[str, list[str]] = {}
    for tr in model_dict.get("transitions", []):
        op_obj = tr.get("operation", {})
        method = str(op_obj.get("method", "POST"))
        path_template = str(op_obj.get("path_template", ""))
        op_key = normalize_op_template(method, path_template)
        declared = tr.get("conflicts", [])
        if declared:
            normalized_targets: list[str] = []
            for item in declared:
                parts = str(item).strip().split(None, 1)
                if len(parts) == 2:
                    normalized_targets.append(normalize_op_template(parts[0], parts[1]))
                else:
                    normalized_targets.append(str(item).strip())
            conflicts_map.setdefault(op_key, []).extend(normalized_targets)
    return conflicts_map


class DetectorWorker:
    """Deterministic IDS engine evaluating API events against reference workflow models."""

    def __init__(
        self,
        model_dict: dict[str, Any] | None = None,
        alert_store: SQLiteAlertStore | None = None,
        instance_store: InMemoryInstanceStore | None = None,
        deduplicator: EventDeduplicator | None = None,
        alert_builder: AlertBuilder | None = None,
        enable_collision_detection: bool = False,
        collision_engine: RedisCollisionEngine | None = None,
        collision_window_ms: int = 100,
        router: WorkflowModelRouter | None = None,
    ) -> None:
        if model_dict is None:
            with open(CHECKOUT_MODEL_PATH, "r", encoding="utf-8") as f:
                model_dict = json.load(f)

        self.model_dict = model_dict
        self.tables: ModelTables = load_tables(model_dict)
        self.model_version: str = self.tables.model_version
        self.router: WorkflowModelRouter | None = router
        self.instance_store: InMemoryInstanceStore = instance_store or InMemoryInstanceStore()
        self.dedup: EventDeduplicator = deduplicator or EventDeduplicator()
        self.alert_store: SQLiteAlertStore = alert_store or SQLiteAlertStore(":memory:")
        self.alert_builder: AlertBuilder = alert_builder or AlertBuilder()

        self.enable_collision_detection: bool = enable_collision_detection
        self.collision_window_ms: int = collision_window_ms
        self.collision_engine: RedisCollisionEngine | None = collision_engine
        if self.enable_collision_detection and self.collision_engine is None:
            import fakeredis

            conflicts_map = _extract_conflicts_map(model_dict)
            self.collision_engine = RedisCollisionEngine(
                fakeredis.FakeRedis(decode_responses=True),
                window_ms=self.collision_window_ms,
                conflicts_map=conflicts_map,
                one_shot_ops=self.tables.one_shot_ops,
            )

    def process_event(self, event_dict: dict[str, Any]) -> dict[str, Any] | None:
        """Process one API event through deduplication, instance tracking, and classification."""
        # 1. Deduplicate by event_id
        event_id = str(event_dict.get("event_id", ""))
        if event_id and self.dedup.is_duplicate(event_id):
            return None

        # 2. Lookup or create instance record
        res_type = event_dict.get("resource_type")
        res_id = event_dict.get("resource_id")
        if not res_type or not res_id:
            return None

        # 2. Resolve workflow model tables (via router if configured)
        active_tables: ModelTables | None = (
            self.router.get_tables(str(res_type)) if self.router is not None else self.tables
        )

        caller_sub = str(event_dict.get("subject", {}).get("sub", "anonymous"))
        caller_role = str(event_dict.get("subject", {}).get("role", "customer"))
        owner = caller_sub if caller_role == "customer" else "anonymous"

        if active_tables is None:
            # Unknown resource_type -> route directly to Rule R4 (UNMODELED)
            instance = self.instance_store.get_or_create(
                resource_type=str(res_type),
                resource_id=str(res_id),
                initial_state="START",
                owner_subject=owner,
            )
            unmodeled_result = ClassificationResult(
                is_violation=True,
                label="UNMODELED",
                rule="R4",
                severity="attempted",
            )
            alert = self.alert_builder.build_alert(
                instance=instance,
                event=event_dict,
                classification=unmodeled_result,
                model_version=self.model_version,
            )
            self.alert_store.save_alert(alert)
            return alert

        active_model_version = active_tables.model_version

        instance = self.instance_store.get_or_create(
            resource_type=str(res_type),
            resource_id=str(res_id),
            initial_state=active_tables.initial_state,
            owner_subject=owner,
        )

        # 2.5 Stage 4 Collision Gate (when enabled)
        if self.enable_collision_detection and self.collision_engine is not None:
            collision = self.collision_engine.check_collision(event_dict)
            if collision is not None and collision.is_collision:
                status_code = int(event_dict.get("status_code", 200))
                severity = "accepted" if 200 <= status_code < 300 else "attempted"
                if severity == "accepted":
                    instance.tainted = True
                    self.instance_store.update(instance)

                collision_classification = ClassificationResult(
                    is_violation=True,
                    label="COLLISION",
                    rule="R5",
                    severity=severity,
                )
                collision_details = {
                    "conflicting_event_ids": [collision.conflicting_event_id],
                    "window_ms": getattr(
                        self.collision_engine, "window_ms", self.collision_window_ms
                    ),
                    "collision_type": collision.collision_type,
                }
                alert = self.alert_builder.build_alert(
                    instance=instance,
                    event=event_dict,
                    classification=collision_classification,
                    model_version=active_model_version,
                    collision_details=collision_details,
                )
                self.alert_store.save_alert(alert)
                return alert

        # 3. Classify event
        result = classify(instance, event_dict, active_tables)
        self.instance_store.update(instance)

        # 4. If violation, build and persist alert
        if result is not None and result.is_violation:
            alert = self.alert_builder.build_alert(
                instance=instance,
                event=event_dict,
                classification=result,
                model_version=active_model_version,
            )
            self.alert_store.save_alert(alert)
            return alert

        return None


async def run_kafka_worker(
    *,
    bootstrap_servers: str | None = None,
    events_topic: str | None = None,
    group_id: str | None = None,
    alerts_db_path: str | None = None,
) -> None:
    """Consume API events from Kafka and persist emitted alerts to SQLite."""
    from services.gateway.bootstrap_topics import bootstrap_topics
    from services.gateway.consumer import AsyncKafkaConsumer

    servers = bootstrap_servers or os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092")
    topic = events_topic or os.getenv("EVENTS_TOPIC", "api.events")
    group = group_id or os.getenv("KAFKA_GROUP_ID", "straph-detector")
    db_path = alerts_db_path or os.getenv("ALERTS_DB_PATH", "/data/alerts.db")

    try:
        bootstrap_topics(bootstrap_servers=servers)
    except Exception:
        log.warning(
            "Kafka topic bootstrap skipped or failed; continuing with consumer startup",
            exc_info=True,
        )

    alert_store = SQLiteAlertStore(db_path)
    worker = DetectorWorker(alert_store=alert_store)
    consumer = AsyncKafkaConsumer(
        bootstrap_servers=servers,
        group_id=group,
        topics=[topic],
    )
    log.info(
        "Detector Kafka worker started (servers=%s, topic=%s, group=%s, db=%s)",
        servers,
        topic,
        group,
        db_path,
    )
    try:
        await consumer.run(worker.process_event)
    finally:
        alert_store.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(run_kafka_worker())
