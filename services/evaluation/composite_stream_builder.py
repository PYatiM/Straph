"""Composite multi-workflow benchmark stream builder (Prompt P153).

Combines into a single chronologically ordered stream:
- 50 Checkout clean sessions + 50 Bank Transfer clean sessions
- Attacks 1-6 on Checkout (Skip, Backward, Replay, BOLA, BFLA, Split-Token)
- Attacks 7-8 (Concurrent double refund & concurrent cancel vs fulfill)
- Benign concurrent double-clicks and cross-user concurrent bursts

Saves the resulting JSONL event stream to ``data/streams/multi_workflow_seed{seed}.jsonl``.
"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from services.evaluation.generators.attack_backward import generate_post_ship_edit_attack
from services.evaluation.generators.attack_bfla import generate_bfla_attack
from services.evaluation.generators.attack_bola import generate_bola_attack
from services.evaluation.generators.attack_replay import generate_double_refund_attack
from services.evaluation.generators.attack_skip import generate_skip_payment_attack
from services.evaluation.generators.attack_split_token import generate_split_token_attack
from services.evaluation.generators.concurrent_attacks import (
    generate_concurrent_cancel_vs_confirm_with_labels,
    generate_concurrent_double_refund_with_labels,
)
from services.evaluation.generators.concurrent_benign import (
    generate_benign_double_click_with_labels,
    generate_cross_user_concurrency_with_labels,
)
from services.evaluation.generators.transfer_traffic import TransferTrafficGenerator
from services.evaluation.labels import GroundTruthLabel
from services.evaluation.run_prototype_eval import generate_legal_checkout

DEFAULT_STREAMS_DIR = Path(__file__).resolve().parents[2] / "data" / "streams"


def _shift_event_timestamps(events: list[dict[str, Any]], offset: timedelta) -> None:
    """Shift ``ts_received`` and ``ts_completed`` in-place by ``offset``."""
    if offset == timedelta(0):
        return
    for event in events:
        for key in ("ts_received", "ts_completed"):
            dt = datetime.fromisoformat(event[key]) + offset
            event[key] = dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def _run_concurrent_attacks(
    seed: int,
) -> tuple[list[dict[str, Any]], list[GroundTruthLabel]]:
    async def _gather() -> tuple[list[dict[str, Any]], list[GroundTruthLabel]]:
        ev7, lbl7 = await generate_concurrent_double_refund_with_labels(
            f"ord-atk7-{seed}", burst_size=5, seed=seed
        )
        ev8, lbl8 = await generate_concurrent_cancel_vs_confirm_with_labels(
            f"ord-atk8-{seed}", seed=seed
        )
        return ev7 + ev8, lbl7 + lbl8

    return asyncio.run(_gather())


def save_stream_jsonl(events: list[dict[str, Any]], path: Path) -> Path:
    """Write an event stream to a JSONL file (one JSON event object per line)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for event in events:
            fh.write(json.dumps(event) + "\n")
    return path


def load_stream_jsonl(path: Path) -> list[dict[str, Any]]:
    """Read an event stream from a JSONL file."""
    with path.open("r", encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def build_multi_workflow_stream(
    seed: int = 42,
    *,
    output_path: Path | str | None = None,
    save: bool = True,
) -> tuple[list[dict[str, Any]], list[GroundTruthLabel]]:
    """Build a unified, chronologically ordered multi-workflow benchmark stream.

    Args:
        seed: Deterministic seed for all constituent generators.
        output_path: Optional JSONL output path; defaults to
            ``data/streams/multi_workflow_seed{seed}.jsonl``.
        save: When True, writes the chronological event stream to ``output_path``.

    Returns:
        Tuple of ``(events, labels)`` in identical chronological order where
        ``events[i]["event_id"] == labels[i].event_id`` for all ``i``.
    """
    all_events: list[dict[str, Any]] = []
    all_labels: list[GroundTruthLabel] = []

    # 1. 50 Checkout clean sessions
    for idx in range(50):
        ev, lbl = generate_legal_checkout(f"ord-clean-{seed}-{idx + 1:04d}", seed=seed)
        _shift_event_timestamps(ev, timedelta(seconds=idx * 25))
        all_events.extend(ev)
        all_labels.extend(lbl)

    # 2. 50 Bank Transfer clean sessions
    transfer_gen = TransferTrafficGenerator()
    tr_events, tr_labels = transfer_gen.generate_clean_sessions(count=50, seed=seed)
    all_events.extend(tr_events)
    all_labels.extend(tr_labels)

    # 3. Attacks 1-6 on Checkout
    attack_generators = [
        generate_skip_payment_attack(f"ord-atk1-{seed}", seed=seed),
        generate_post_ship_edit_attack(f"ord-atk2-{seed}", seed=seed),
        generate_double_refund_attack(f"ord-atk3-{seed}", seed=seed),
        generate_bola_attack(f"ord-atk4-{seed}", seed=seed),
        generate_bfla_attack(f"ord-atk5-{seed}", seed=seed),
        generate_split_token_attack(f"ord-atk6-{seed}", seed=seed),
    ]
    for ev, lbl in attack_generators:
        all_events.extend(ev)
        all_labels.extend(lbl)

    # 4. Attacks 7-8 (Concurrent double refund & concurrent cancel vs fulfill)
    conc_atk_events, conc_atk_labels = _run_concurrent_attacks(seed=seed)
    all_events.extend(conc_atk_events)
    all_labels.extend(conc_atk_labels)

    # 5. Benign double-clicks and cross-user concurrent bursts
    dc_events, dc_labels = generate_benign_double_click_with_labels(
        f"ord-benign-click-{seed}", seed=seed
    )
    all_events.extend(dc_events)
    all_labels.extend(dc_labels)

    cu_events, cu_labels = generate_cross_user_concurrency_with_labels(count=10, seed=seed)
    all_events.extend(cu_events)
    all_labels.extend(cu_labels)

    # Sort events and labels together chronologically so synchronicity is preserved
    paired = list(zip(all_events, all_labels, strict=True))
    paired.sort(
        key=lambda item: (item[0]["ts_received"], item[0]["ts_completed"], item[0]["event_id"])
    )

    sorted_events = [item[0] for item in paired]
    sorted_labels = [item[1] for item in paired]

    if save:
        dest = (
            Path(output_path)
            if output_path is not None
            else DEFAULT_STREAMS_DIR / f"multi_workflow_seed{seed}.jsonl"
        )
        save_stream_jsonl(sorted_events, dest)

    return sorted_events, sorted_labels


if __name__ == "__main__":
    events, labels = build_multi_workflow_stream(seed=42)
    print(f"Generated {len(events)} events and {len(labels)} labels.")
