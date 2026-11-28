"""Unit tests for services.gateway.clock_monitor."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

import pytest

from services.gateway.clock_monitor import ClockSkewMonitor


def test_normal_monotonic_clocks_and_route_stats() -> None:
    monitor = ClockSkewMonitor(anomaly_threshold_seconds=5.0)
    t0 = datetime(2026, 10, 13, 9, 0, 0, tzinfo=UTC)

    ok1, d1 = monitor.validate_timestamps(t0, t0 + timedelta(seconds=1.0), route="/orders")
    ok2, d2 = monitor.validate_timestamps(t0, t0 + timedelta(seconds=3.0), route="/orders")

    assert ok1 is True and d1 == pytest.approx(1.0)
    assert ok2 is True and d2 == pytest.approx(3.0)

    stats = monitor.get_route_stats("/orders")
    assert stats["count"] == 2
    assert stats["mean"] == pytest.approx(2.0)
    assert stats["variance"] == pytest.approx(2.0)
    assert stats["skew_count"] == 0


def test_negative_drift_correction_and_logging(caplog: pytest.LogCaptureFixture) -> None:
    monitor = ClockSkewMonitor()
    t0 = datetime(2026, 10, 13, 9, 0, 5, tzinfo=UTC)
    t_earlier = t0 - timedelta(milliseconds=250)

    with caplog.at_level(logging.WARNING, logger="straph.gateway.clock_monitor"):
        ok, duration = monitor.validate_timestamps(t0, t_earlier, route="/orders/{id}/payment")

    assert ok is False
    assert duration == 0.0
    assert any("Clock-skew anomaly" in rec.message for rec in caplog.records)

    stats = monitor.get_route_stats("/orders/{id}/payment")
    assert stats["skew_count"] == 1
    assert stats["mean"] == 0.0


def test_anomalous_duration_logs_warning(caplog: pytest.LogCaptureFixture) -> None:
    monitor = ClockSkewMonitor(anomaly_threshold_seconds=2.0)
    t0 = datetime(2026, 10, 13, 9, 0, 0, tzinfo=UTC)

    with caplog.at_level(logging.WARNING, logger="straph.gateway.clock_monitor"):
        ok, duration = monitor.validate_timestamps(
            t0, t0 + timedelta(seconds=4.5), route="/slow-op"
        )

    assert ok is True
    assert duration == pytest.approx(4.5)
    assert any("Anomalous processing duration" in rec.message for rec in caplog.records)
