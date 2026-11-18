"""Align OpenAPI specification candidate operations with learned k-tails transitions."""

from __future__ import annotations

import copy
from typing import Any

from services.model_builder.openapi_parser import CandidateOperation


class TraceRefiner:
    """Refines mined FSM states and transitions against declared OpenAPI operations."""

    @staticmethod
    def _op_key(method: str, path_template: str) -> tuple[str, str]:
        return (method.strip().upper(), path_template.strip())

    def refine_model(
        self,
        spec_ops: list[CandidateOperation],
        states: list[dict[str, Any]],
        transitions: list[dict[str, Any]],
        resource_type: str | None = None,
    ) -> dict[str, Any]:
        """Align OpenAPI candidate operations with mined transitions.

        - Matches mined transitions against OpenAPI operations by (method, path_template).
        - Retains undeclared intermediate transitions discovered in traces as candidate edges.
        - Preserves spec-only operations as unvisited nodes/edges without dropping them.
        """
        refined_states = copy.deepcopy(states)
        refined_transitions = copy.deepcopy(transitions)

        if not refined_states:
            refined_states.append(
                {
                    "state_id": "S0",
                    "terminal": False,
                    "description": "Initial state",
                }
            )

        existing_state_ids = {s["state_id"] for s in refined_states}
        initial_state = "S0" if "S0" in existing_state_ids else refined_states[0]["state_id"]

        inferred_resource = resource_type
        if not inferred_resource:
            for op in spec_ops:
                if op.resource_type:
                    inferred_resource = op.resource_type
                    break
        if not inferred_resource:
            inferred_resource = "orders"

        spec_by_key: dict[tuple[str, str], CandidateOperation] = {
            self._op_key(op.method, op.path_template): op for op in spec_ops
        }
        matched_spec_keys: set[tuple[str, str]] = set()

        # Align existing mined transitions with spec operations
        existing_transition_ids: set[str] = set()
        for tr in refined_transitions:
            if "transition_id" in tr:
                existing_transition_ids.add(str(tr["transition_id"]))
            op_info = tr.get("operation", {})
            key = self._op_key(
                str(op_info.get("method", "")),
                str(op_info.get("path_template", "")),
            )
            if key in spec_by_key:
                matched_spec_keys.add(key)
                spec_op = spec_by_key[key]
                if spec_op.security_roles:
                    tr["allowed_roles"] = list(spec_op.security_roles)
                elif not tr.get("allowed_roles"):
                    tr["allowed_roles"] = ["customer"]
            else:
                # Undeclared intermediate transition discovered in traces
                tr["provenance"] = "trace"
                tr["review_status"] = "candidate"

        # Retain spec-only operations as unvisited nodes/edges
        next_t_num = len(refined_transitions) + 1
        for op in spec_ops:
            key = self._op_key(op.method, op.path_template)
            if key in matched_spec_keys:
                continue

            target_state_id = f"S_SPEC_{op.operation_id}"
            if target_state_id not in existing_state_ids:
                refined_states.append(
                    {
                        "state_id": target_state_id,
                        "terminal": False,
                        "description": f"Unvisited spec-only state for {op.operation_id}",
                    }
                )
                existing_state_ids.add(target_state_id)

            t_id = f"T_SPEC_{op.operation_id}"
            while t_id in existing_transition_ids:
                t_id = f"T{next_t_num}"
                next_t_num += 1
            existing_transition_ids.add(t_id)

            refined_transitions.append(
                {
                    "transition_id": t_id,
                    "operation": {
                        "method": op.method.upper(),
                        "path_template": op.path_template,
                    },
                    "from_states": [initial_state],
                    "to_state": target_state_id,
                    "allowed_roles": list(op.security_roles) if op.security_roles else ["customer"],
                    "single_use": False,
                    "provenance": "spec",
                    "support_count": 0,
                    "review_status": "confirmed",
                }
            )

        return {
            "model_version": "00000000@2026-01-01T00:00:00Z",
            "resource_type": inferred_resource,
            "initial_state": initial_state,
            "states": refined_states,
            "transitions": refined_transitions,
        }
