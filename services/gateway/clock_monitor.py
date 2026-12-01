"""Gateway timestamp drift and clock-skew analysis utility."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime

log = logging.getLogger("straph.gateway.clock_monitor")


@dataclass
class _RouteDurationStats:
    """Online Welford mean/variance tracker for route processing durations."""

    count: int = 0
    mean: float = 0.0
    m2: float = 0.0
    skew_count: int = 0

    def update(self, value: float) -> None:
        self.count += 1
        delta = value - self.mean
        self.mean += delta / self.count
        delta2 = value - self.mean
        self.m2 += delta * delta2

    @property
    def variance(self) -> float:
        if self.count < 2:
            return 0.0
        return self.m2 / (self.count - 1)


class ClockSkewMonitor:
    """Validates request/response timestamps and tracks per-route duration statistics."""

    def __init__(self, anomaly_threshold_seconds: float = 10.0) -> None:
        self.anomaly_threshold_seconds = anomaly_threshold_seconds
        self._route_stats: dict[str, _RouteDurationStats] = {}

    def validate_timestamps(
        self,
        ts_received: datetime,
        ts_completed: datetime,
        route: str = "default",
    ) -> tuple[bool, float]:
        """Validate ts_completed >= ts_received, clamp negative drift, and update stats.

        Returns:
            (is_monotonic, clamped_duration_seconds)
        """
        stats = self._route_stats.setdefault(route, _RouteDurationStats())
        delta = (ts_completed - ts_received).total_seconds()
        is_valid = delta >= 0.0

        if not is_valid:
            stats.skew_count += 1
            log.warning(
                "Clock-skew anomaly detected on route '%s': ts_completed (%s) < ts_received (%s) "
                "(delta=%.6fs); clamping duration to 0.0s",
                route,
                ts_completed.isoformat(),
                ts_received.isoformat(),
                delta,
            )
            clamped = 0.0
        else:
            clamped = delta
            if clamped > self.anomaly_threshold_seconds:
                log.warning(
                    "Anomalous processing duration on route '%s': %.3fs (threshold=%.3fs)",
                    route,
                    clamped,
                    self.anomaly_threshold_seconds,
                )

        stats.update(clamped)
        return is_valid, clamped

    def get_route_stats(self, route: str = "default") -> dict[str, float | int]:
        """Return count, mean, variance, and skew_count for a given route."""
        stats = self._route_stats.get(route)
        if stats is None:
            return {"count": 0, "mean": 0.0, "variance": 0.0, "skew_count": 0}
        return {
            "count": stats.count,
            "mean": stats.mean,
            "variance": stats.variance,
            "skew_count": stats.skew_count,
        }
