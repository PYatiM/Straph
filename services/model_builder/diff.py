"""Semantic model diffing engine for comparing versioned workflow models."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class ModelDiff:
    """Semantic diff between two workflow model versions."""

    added_states: list[str] = field(default_factory=list)
    removed_states: list[str] = field(default_factory=list)
    added_transitions: list[dict[str, Any]] = field(default_factory=list)
    removed_transitions: list[dict[str, Any]] = field(default_factory=list)
    modified_transitions: list[dict[str, Any]] = field(default_factory=list)

    @property
    def is_empty(self) -> bool:
        """Return True if there are no semantic differences."""
        return not (
            self.added_states
            or self.removed_states
            or self.added_transitions
            or self.removed_transitions
            or self.modified_transitions
        )


def _transition_key(tr: dict[str, Any]) -> tuple[str, str, tuple[str, ...]]:
    op = tr.get("operation", {})
    method = str(op.get("method", "")).strip().upper()
    path = str(op.get("path_template", "")).strip()
    from_states = tuple(sorted(str(s) for s in tr.get("from_states", [])))
    return (method, path, from_states)


def diff_models(model_v1: dict[str, Any], model_v2: dict[str, Any]) -> ModelDiff:
    """Compute semantic differences between model_v1 and model_v2."""
    s1 = {str(s["state_id"]) for s in model_v1.get("states", []) if "state_id" in s}
    s2 = {str(s["state_id"]) for s in model_v2.get("states", []) if "state_id" in s}

    added_states = sorted(s2 - s1)
    removed_states = sorted(s1 - s2)

    t1_map = {_transition_key(t): t for t in model_v1.get("transitions", [])}
    t2_map = {_transition_key(t): t for t in model_v2.get("transitions", [])}

    added_transitions = [t2_map[k] for k in sorted(set(t2_map) - set(t1_map))]
    removed_transitions = [t1_map[k] for k in sorted(set(t1_map) - set(t2_map))]

    modified_transitions: list[dict[str, Any]] = []
    for k in sorted(set(t1_map) & set(t2_map)):
        tr1 = t1_map[k]
        tr2 = t2_map[k]
        changes: list[str] = []
        if tr1.get("to_state") != tr2.get("to_state"):
            changes.append("to_state")
        if sorted(tr1.get("allowed_roles", [])) != sorted(tr2.get("allowed_roles", [])):
            changes.append("allowed_roles")
        if tr1.get("review_status") != tr2.get("review_status"):
            changes.append("review_status")
        if changes:
            modified_transitions.append(
                {
                    "key": {"method": k[0], "path_template": k[1], "from_states": list(k[2])},
                    "changes": changes,
                    "before": tr1,
                    "after": tr2,
                }
            )

    return ModelDiff(
        added_states=added_states,
        removed_states=removed_states,
        added_transitions=added_transitions,
        removed_transitions=removed_transitions,
        modified_transitions=modified_transitions,
    )


def render_diff_summary(diff: ModelDiff) -> str:
    """Render a human-readable text summary of a ModelDiff."""
    if diff.is_empty:
        return "No semantic differences detected."

    lines: list[str] = ["Model Diff Summary:"]
    if diff.added_states:
        lines.append(f"  + Added states ({len(diff.added_states)}): {', '.join(diff.added_states)}")
    if diff.removed_states:
        lines.append(
            f"  - Removed states ({len(diff.removed_states)}): {', '.join(diff.removed_states)}"
        )
    if diff.added_transitions:
        lines.append(f"  + Added transitions ({len(diff.added_transitions)}):")
        for tr in diff.added_transitions:
            op = tr.get("operation", {})
            lines.append(
                f"      {op.get('method')} {op.get('path_template')} "
                f"{tr.get('from_states')} -> {tr.get('to_state')}"
            )
    if diff.removed_transitions:
        lines.append(f"  - Removed transitions ({len(diff.removed_transitions)}):")
        for tr in diff.removed_transitions:
            op = tr.get("operation", {})
            lines.append(
                f"      {op.get('method')} {op.get('path_template')} "
                f"{tr.get('from_states')} -> {tr.get('to_state')}"
            )
    if diff.modified_transitions:
        lines.append(f"  ~ Modified transitions ({len(diff.modified_transitions)}):")
        for mod in diff.modified_transitions:
            k = mod["key"]
            lines.append(f"      {k['method']} {k['path_template']} ({', '.join(mod['changes'])})")

    return "\n".join(lines)
