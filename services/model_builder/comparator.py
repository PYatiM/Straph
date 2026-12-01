"""Quantitative model evaluation report comparing learned model against ground truth."""

from __future__ import annotations

from typing import Any


def _transition_signatures(model: dict[str, Any]) -> set[tuple[str, str]]:
    """Extract normalized (method, path_template) signatures for transitions."""
    sigs: set[tuple[str, str]] = set()
    for tr in model.get("transitions", []):
        op = tr.get("operation", {})
        method = str(op.get("method", "")).strip().upper()
        path = str(op.get("path_template", "")).strip()
        if method or path:
            sigs.add((method, path))
    return sigs


def compare_with_ground_truth(
    learned_model: dict[str, Any],
    ground_truth_model: dict[str, Any],
) -> dict[str, Any]:
    """Compare a learned workflow model against a ground-truth model.

    Returns a JSON-serializable report dictionary including transition precision,
    transition recall, state_count_delta, provenance_distribution, and a formatted
    console summary in ``report_text``.
    """
    t_learned = _transition_signatures(learned_model)
    t_gt = _transition_signatures(ground_truth_model)
    intersection = t_learned & t_gt

    precision = len(intersection) / len(t_learned) if t_learned else 0.0
    recall = len(intersection) / len(t_gt) if t_gt else 0.0

    s_learned_count = len(learned_model.get("states", []))
    s_gt_count = len(ground_truth_model.get("states", []))
    state_count_delta = s_learned_count - s_gt_count

    provenance_dist = {"spec": 0, "trace": 0, "both": 0}
    for tr in learned_model.get("transitions", []):
        prov = str(tr.get("provenance", ""))
        if prov in provenance_dist:
            provenance_dist[prov] += 1

    report_lines = [
        "=== Model Evaluation Report ===",
        f"Transition Precision : {precision:.4f} ({len(intersection)}/{len(t_learned)})",
        f"Transition Recall    : {recall:.4f} ({len(intersection)}/{len(t_gt)})",
        f"State Count Delta    : {state_count_delta:+d} (learned={s_learned_count}, gt={s_gt_count})",
        (
            "Provenance Dist      : "
            f"spec={provenance_dist['spec']}, "
            f"trace={provenance_dist['trace']}, "
            f"both={provenance_dist['both']}"
        ),
    ]

    return {
        "transition_precision": precision,
        "transition_recall": recall,
        "state_count_delta": state_count_delta,
        "provenance_distribution": provenance_dist,
        "report_text": "\n".join(report_lines),
    }
