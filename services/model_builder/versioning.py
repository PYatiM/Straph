"""Export versioned model JSON with SHA-256 content hashing and local version registry."""

from __future__ import annotations

import copy
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


class ModelVersionManager:
    """Manages content-addressed model versioning and a local JSON registry."""

    @staticmethod
    def generate_version_hash(model_dict: dict[str, Any]) -> str:
        """Canonicalize JSON excluding model_version and return 12-char SHA-256 hex digest."""
        payload = copy.deepcopy(model_dict)
        payload.pop("model_version", None)
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:12]

    def stamp_version(
        self,
        model_dict: dict[str, Any],
        timestamp: str | None = None,
    ) -> tuple[str, dict[str, Any]]:
        """Return (version_id, stamped_model_copy) using format v_{hash}_{timestamp}."""
        content_hash = self.generate_version_hash(model_dict)
        ts = timestamp or datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        version_id = f"v_{content_hash}_{ts}"
        stamped = copy.deepcopy(model_dict)
        stamped["model_version"] = version_id
        return version_id, stamped

    def stamp_schema_version(
        self,
        model_dict: dict[str, Any],
        timestamp: str | None = None,
    ) -> tuple[str, dict[str, Any]]:
        """Return (version_id, stamped_model_copy) conforming to model.schema.json (<hash>@<ISO-UTC>)."""
        content_hash = self.generate_version_hash(model_dict)
        ts = timestamp or datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        version_id = f"{content_hash}@{ts}"
        stamped = copy.deepcopy(model_dict)
        stamped["model_version"] = version_id
        return version_id, stamped

    def register_version(
        self,
        registry_path: str | Path,
        model_dict: dict[str, Any],
        timestamp: str | None = None,
    ) -> str:
        """Export stamped model JSON and record metadata in registry.json."""
        reg_path = Path(registry_path)
        if reg_path.suffix != ".json":
            reg_path = reg_path / "registry.json"
        reg_path.parent.mkdir(parents=True, exist_ok=True)

        content_hash = self.generate_version_hash(model_dict)
        ts = timestamp or datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        version_id = f"v_{content_hash}_{ts}"

        stamped = copy.deepcopy(model_dict)
        stamped["model_version"] = version_id

        model_file = reg_path.parent / f"{version_id}.json"
        model_file.write_text(json.dumps(stamped, indent=2, sort_keys=True), encoding="utf-8")

        registry: dict[str, Any] = {"versions": []}
        if reg_path.exists():
            registry = json.loads(reg_path.read_text(encoding="utf-8"))
            if "versions" not in registry or not isinstance(registry["versions"], list):
                registry = {"versions": []}

        entry = {
            "version": version_id,
            "version_hash": content_hash,
            "timestamp": ts,
            "transition_count": len(stamped.get("transitions", [])),
            "file_path": str(model_file),
        }
        registry["versions"].append(entry)
        reg_path.write_text(json.dumps(registry, indent=2), encoding="utf-8")

        return version_id

    def load_version(self, registry_path: str | Path, version_hash: str) -> dict[str, Any]:
        """Load a registered model version by content hash or full version string."""
        reg_path = Path(registry_path)
        if reg_path.suffix != ".json":
            reg_path = reg_path / "registry.json"
        if not reg_path.exists():
            raise FileNotFoundError(f"Registry not found at {reg_path}")

        registry = json.loads(reg_path.read_text(encoding="utf-8"))
        for entry in reversed(registry.get("versions", [])):
            if entry.get("version_hash") == version_hash or entry.get("version") == version_hash:
                model_path = Path(entry["file_path"])
                return json.loads(model_path.read_text(encoding="utf-8"))

        raise KeyError(f"Version '{version_hash}' not found in registry {reg_path}")
