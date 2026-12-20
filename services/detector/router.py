"""Multi-workflow model router for DetectorWorker (Prompt P132).

Maintains a registry of precomputed ``ModelTables`` keyed by ``resource_type``
(e.g., ``'orders' -> model_checkout``, ``'transfers' -> model_transfer_2fa``) so a
single detector stream can evaluate interleaved workflows without cross-contamination.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from services.detector.tables import ModelTables, load_tables

ROOT_DIR = Path(__file__).resolve().parents[2]
CHECKOUT_MODEL_PATH = ROOT_DIR / "contracts" / "examples" / "model_checkout.json"
TRANSFER_MODEL_PATH = ROOT_DIR / "contracts" / "examples" / "model_transfer_2fa.json"


def _normalize_key(resource_type: str) -> str:
    return resource_type.strip().lower()


def _alias_keys(resource_type: str) -> set[str]:
    base = _normalize_key(resource_type)
    if not base:
        return set()
    aliases = {base}
    if base.endswith("s") and len(base) > 1:
        aliases.add(base[:-1])
    else:
        aliases.add(f"{base}s")
    return aliases


class WorkflowModelRouter:
    """Registry routing events to workflow ``ModelTables`` by ``resource_type``."""

    def __init__(
        self,
        models: dict[str, dict[str, Any] | ModelTables] | None = None,
    ) -> None:
        self._registry: dict[str, ModelTables] = {}
        if models:
            for resource_type, model_or_tables in models.items():
                self.register_model(resource_type, model_or_tables)

    def register_model(
        self,
        resource_type: str,
        model_or_tables: dict[str, Any] | ModelTables,
    ) -> ModelTables:
        """Register a workflow model dict or precomputed ``ModelTables`` for ``resource_type``."""
        if not isinstance(resource_type, str) or not resource_type.strip():
            raise ValueError("resource_type must be a non-empty string.")
        tables = (
            model_or_tables
            if isinstance(model_or_tables, ModelTables)
            else load_tables(model_or_tables)
        )
        for key in _alias_keys(resource_type):
            self._registry[key] = tables
        if isinstance(model_or_tables, dict):
            declared_type = model_or_tables.get("resource_type")
            if isinstance(declared_type, str) and declared_type.strip():
                for key in _alias_keys(declared_type):
                    self._registry[key] = tables
        return tables

    def get_tables(self, resource_type: str | None) -> ModelTables | None:
        """Return ``ModelTables`` for ``resource_type``, or ``None`` if unmodeled."""
        if not isinstance(resource_type, str) or not resource_type.strip():
            return None
        return self._registry.get(_normalize_key(resource_type))

    @property
    def registered_types(self) -> frozenset[str]:
        """Normalized resource_type keys currently registered."""
        return frozenset(self._registry.keys())

    @classmethod
    def from_default_models(cls) -> WorkflowModelRouter:
        """Build a router preloaded with checkout (orders) and 2FA transfer models."""
        checkout_model = json.loads(CHECKOUT_MODEL_PATH.read_text(encoding="utf-8"))
        transfer_model = json.loads(TRANSFER_MODEL_PATH.read_text(encoding="utf-8"))
        router = cls()
        router.register_model("orders", checkout_model)
        router.register_model("transfers", transfer_model)
        return router
