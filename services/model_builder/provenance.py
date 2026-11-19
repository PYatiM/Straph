"""Tag transition provenance and attach empirical support counts."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import jsonschema

from services.model_builder.openapi_parser import CandidateOperation

MODEL_SCHEMA_PATH = Path(__file__).resolve().parents[2] / "contracts" / "model.schema.json"


def _load_model_schema() -> dict[str, Any]:
    with open(MODEL_SCHEMA_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def tag_provenance(
    model_dict: dict[str, Any],
    spec_ops: list[CandidateOperation],
    trace_counts: dict[tuple[str, str], int],
    *,
    validate_schema: bool = True,
) -> dict[str, Any]:
    """Tag each transition with provenance ('spec', 'trace', or 'both') and support_count.

    Args:
        model_dict: Workflow model dictionary conforming to contracts/model.schema.json.
        spec_ops: Candidate operations parsed from OpenAPI specification.
        trace_counts: Mapping of (METHOD, path_template) -> empirical trace count.
        validate_schema: When True, validate the resulting model against model.schema.json.

    Returns:
        Updated copy of model_dict with provenance and support_count populated.
    """
    updated = copy.deepcopy(model_dict)

    spec_keys: set[tuple[str, str]] = {
        (op.method.strip().upper(), op.path_template.strip()) for op in spec_ops
    }
    normalized_trace_counts: dict[tuple[str, str], int] = {
        (m.strip().upper(), p.strip()): int(count) for (m, p), count in trace_counts.items()
    }

    for tr in updated.get("transitions", []):
        op = tr.get("operation", {})
        key = (
            str(op.get("method", "")).strip().upper(),
            str(op.get("path_template", "")).strip(),
        )
        in_spec = key in spec_keys
        trace_count = normalized_trace_counts.get(key, 0)
        in_trace = trace_count > 0

        if in_spec and in_trace:
            tr["provenance"] = "both"
            tr["support_count"] = trace_count
        elif in_spec:
            tr["provenance"] = "spec"
            tr["support_count"] = 0
        else:
            tr["provenance"] = "trace"
            tr["support_count"] = trace_count

    if validate_schema:
        schema = _load_model_schema()
        jsonschema.validate(instance=updated, schema=schema)

    return updated
