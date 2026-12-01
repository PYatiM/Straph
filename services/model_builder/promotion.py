"""Candidate transition review status and promotion threshold logic."""

from __future__ import annotations

import copy
from typing import Any


class TransitionPromoter:
    """Evaluates and promotes candidate transitions based on provenance and support count."""

    def __init__(self, support_threshold: int = 50) -> None:
        if support_threshold < 0:
            raise ValueError("support_threshold must be non-negative")
        self.support_threshold = support_threshold

    def apply_promotion_rules(
        self,
        model_dict: dict[str, Any],
        manual_overrides: set[str] | None = None,
    ) -> dict[str, Any]:
        """Evaluate review_status for all transitions in model_dict."""
        updated = copy.deepcopy(model_dict)
        overrides = manual_overrides or set()

        for tr in updated.get("transitions", []):
            provenance = tr.get("provenance")
            t_id = str(tr.get("transition_id", ""))
            support_count = int(tr.get("support_count", 0))

            if provenance in ("spec", "both"):
                tr["review_status"] = "confirmed"
            elif provenance == "trace":
                if support_count >= self.support_threshold or t_id in overrides:
                    tr["review_status"] = "confirmed"
                else:
                    tr["review_status"] = "candidate"

        return updated

    def promote_candidate(self, model_dict: dict[str, Any], transition_id: str) -> dict[str, Any]:
        """Manually approve a candidate transition, changing its review_status to 'confirmed'."""
        updated = copy.deepcopy(model_dict)
        found = False
        for tr in updated.get("transitions", []):
            if tr.get("transition_id") == transition_id:
                tr["review_status"] = "confirmed"
                found = True
                break

        if not found:
            raise KeyError(f"Transition '{transition_id}' not found in model")

        return updated
