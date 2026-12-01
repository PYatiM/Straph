"""Conflict annotation reader and bidirectional annotator for workflow models."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import yaml


class ConflictAnnotator:
    """Loads mutually exclusive operation pairs and annotates model transitions."""

    @staticmethod
    def load_conflict_config(config_path: str | Path) -> list[tuple[str, str]]:
        """Parse a YAML or JSON file containing mutually exclusive operation pairs."""
        path = Path(config_path)
        raw_text = path.read_text(encoding="utf-8")
        if path.suffix.lower() == ".json":
            data = json.loads(raw_text)
        else:
            data = yaml.safe_load(raw_text)

        pairs_raw = data.get("conflicts", data) if isinstance(data, dict) else data
        if not isinstance(pairs_raw, list):
            raise TypeError("Conflict config must be a list of pairs or contain a 'conflicts' list")

        pairs: list[tuple[str, str]] = []
        for item in pairs_raw:
            if isinstance(item, (list, tuple)) and len(item) == 2:
                pairs.append((str(item[0]).strip(), str(item[1]).strip()))
            elif isinstance(item, dict) and "a" in item and "b" in item:
                pairs.append((str(item["a"]).strip(), str(item["b"]).strip()))
            else:
                raise ValueError(f"Invalid conflict pair entry: {item!r}")
        return pairs

    @staticmethod
    def _transition_op_id(tr: dict[str, Any]) -> str:
        op = tr.get("operation", {})
        method = str(op.get("method", "")).strip().upper()
        path = str(op.get("path_template", "")).strip()
        return f"{method} {path}".strip()

    def annotate_model(
        self,
        model_dict: dict[str, Any],
        conflicts: list[tuple[str, str]],
    ) -> dict[str, Any]:
        """Populate symmetric `conflicts` lists on matching transitions."""
        updated = copy.deepcopy(model_dict)

        # Build symmetric adjacency map of conflicting operations
        conflict_map: dict[str, list[str]] = {}
        for op_a, op_b in conflicts:
            a, b = op_a.strip(), op_b.strip()
            if not a or not b or a == b:
                continue
            conflict_map.setdefault(a, [])
            if b not in conflict_map[a]:
                conflict_map[a].append(b)
            conflict_map.setdefault(b, [])
            if a not in conflict_map[b]:
                conflict_map[b].append(a)

        for tr in updated.get("transitions", []):
            op_id = self._transition_op_id(tr)
            t_id = str(tr.get("transition_id", ""))

            partners: list[str] = list(tr.get("conflicts", []))
            for key in (op_id, t_id):
                for partner in conflict_map.get(key, []):
                    if partner not in partners:
                        partners.append(partner)

            if partners:
                tr["conflicts"] = partners

        return updated
