"""Structure checks for the detector service in docker-compose.yml and Dockerfile."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]
COMPOSE_PATH = ROOT / "docker-compose.yml"


def _load_compose() -> dict[str, Any]:
    data = yaml.safe_load(COMPOSE_PATH.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def test_detector_service_configured_in_compose() -> None:
    compose = _load_compose()
    assert "detector" in compose["services"]
    detector = compose["services"]["detector"]

    assert detector["build"]["context"] == "."
    dockerfile = ROOT / detector["build"]["dockerfile"]
    assert dockerfile.is_file()

    assert "kafka" in detector["depends_on"]
    env = detector["environment"]
    assert env["KAFKA_BOOTSTRAP_SERVERS"] == "kafka:9092"
    assert env["ALERTS_DB_PATH"] == "/data/alerts.db"
    assert env["EVENTS_TOPIC"] == "api.events"
    assert "alerts-data:/data" in detector["volumes"]


def test_detector_dockerfile_runs_worker_module() -> None:
    dockerfile_text = (ROOT / "services" / "detector" / "Dockerfile").read_text(encoding="utf-8")
    assert "services.detector.worker" in dockerfile_text
    assert "USER appuser" in dockerfile_text
