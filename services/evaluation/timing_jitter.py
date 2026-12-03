"""Network arrival timing jitter and latency simulator (Prompt P152).

Perturbs ``ts_received`` and ``ts_completed`` timestamps on API event streams with
configurable uniform or Gaussian latency jitter and probabilistic adjacent reordering
for overlapping arrival intervals, while preserving RFC-3339 schema compliance and
seed determinism.
"""

from __future__ import annotations

import copy
import random
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

DistributionType = Literal["uniform", "gaussian"]


def _parse_ts(ts: str) -> datetime:
    normalized = ts[:-1] + "+00:00" if ts.endswith("Z") else ts
    dt = datetime.fromisoformat(normalized)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _format_ts(dt: datetime) -> str:
    utc_dt = dt.astimezone(UTC)
    return utc_dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{utc_dt.microsecond // 1000:03d}Z"


class TimingJitterSimulator:
    """Simulates realistic network latency jitter and packet reordering on event streams."""

    def __init__(self, distribution: DistributionType = "uniform") -> None:
        if distribution not in ("uniform", "gaussian"):
            raise ValueError(f"Unsupported distribution: {distribution!r}")
        self._distribution: DistributionType = distribution

    def _sample_ms(self, rng: random.Random, low: int, high: int) -> float:
        if low == high:
            return float(low)
        if self._distribution == "uniform":
            return rng.uniform(low, high)
        mean = (low + high) / 2.0
        std = max((high - low) / 4.0, 1e-6)
        sample = rng.gauss(mean, std)
        return min(max(sample, float(low)), float(high))

    def apply_jitter(
        self,
        events: list[dict[str, Any]],
        jitter_ms_range: tuple[int, int] = (5, 50),
        reorder_prob: float = 0.05,
        seed: int = 42,
    ) -> list[dict[str, Any]]:
        """Apply latency jitter and optional overlapping-interval reordering to ``events``.

        Args:
            events: Input list of schema-valid API event dicts (not mutated).
            jitter_ms_range: Inclusive ``(min_ms, max_ms)`` delay range added to timestamps.
            reorder_prob: Probability in ``[0.0, 1.0]`` of swapping adjacent events whose
                ``[ts_received, ts_completed]`` arrival intervals overlap.
            seed: Deterministic RNG seed.

        Returns:
            New list of jittered event dicts preserving ``ts_completed >= ts_received``.
        """
        low, high = jitter_ms_range
        if low < 0 or high < low:
            raise ValueError("jitter_ms_range must satisfy 0 <= min_ms <= max_ms.")
        if not (0.0 <= reorder_prob <= 1.0):
            raise ValueError("reorder_prob must be between 0.0 and 1.0.")

        rng = random.Random(
            f"timing_jitter:{self._distribution}:{low}:{high}:{reorder_prob}:{seed}"
        )

        jittered: list[dict[str, Any]] = []
        intervals: list[tuple[datetime, datetime]] = []

        for event in events:
            cloned = copy.deepcopy(event)
            orig_rec = _parse_ts(cloned["ts_received"])
            orig_comp = _parse_ts(cloned["ts_completed"])
            base_duration = max(orig_comp - orig_rec, timedelta(0))

            rec_delay_ms = self._sample_ms(rng, low, high)
            extra_proc_ms = self._sample_ms(rng, 0, max(high - low, 0))

            new_rec = orig_rec + timedelta(milliseconds=rec_delay_ms)
            new_comp = new_rec + base_duration + timedelta(milliseconds=extra_proc_ms)

            cloned["ts_received"] = _format_ts(new_rec)
            cloned["ts_completed"] = _format_ts(new_comp)

            jittered.append(cloned)
            intervals.append((new_rec, new_comp))

        # Swap adjacent events that fall within overlapping [ts_received, ts_completed] intervals
        idx = 0
        while idx < len(jittered) - 1:
            rec_a, comp_a = intervals[idx]
            rec_b, comp_b = intervals[idx + 1]
            overlaps = rec_b <= comp_a and rec_a <= comp_b
            if overlaps and rng.random() < reorder_prob:
                jittered[idx], jittered[idx + 1] = jittered[idx + 1], jittered[idx]
                intervals[idx], intervals[idx + 1] = intervals[idx + 1], intervals[idx]
                idx += 2
            else:
                idx += 1

        return jittered
