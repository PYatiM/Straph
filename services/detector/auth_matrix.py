"""Cross-object role permission matrix for Rule R0 authorization checks."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping

UUID_OR_ID_SEGMENT = re.compile(r"^[0-9a-fA-F\-]{4,}$|^[0-9]+$")

DEFAULT_ROLE_PERMISSIONS: dict[str, list[str]] = {
    "support": [
        "POST /orders/{id}/refund",
        "POST /orders/{id}/cancel",
        "GET /orders/{id}",
    ],
    "auditor": [
        "GET /orders/{id}",
    ],
    "warehouse": [
        "POST /orders/{id}/fulfill",
        "POST /orders/{id}/ship",
        "POST /orders/{id}/deliver",
    ],
    "carrier": [
        "POST /orders/{id}/ship",
        "POST /orders/{id}/deliver",
    ],
    "payment-gateway": [
        "POST /payments/webhook",
    ],
    "admin": ["*"],
}


def _normalize_operation(operation: str) -> str:
    """Normalize an operation string like 'POST /orders/123/refund' -> 'POST /orders/{id}/refund'."""
    op = operation.strip()
    if op == "*":
        return "*"
    parts = op.split(" ", 1)
    if len(parts) == 2:
        method, path = parts[0].upper(), parts[1].strip()
    else:
        method, path = "", parts[0].strip()

    clean = path.split("?", 1)[0].split("#", 1)[0]
    segments = [s for s in clean.split("/") if s]
    if (
        segments
        and segments[0] == "orders"
        and len(segments) >= 2
        and (UUID_OR_ID_SEGMENT.match(segments[1]) or segments[1] != "items")
    ):
        segments[1] = "{id}"
    norm_path = "/" + "/".join(segments) if segments else "/"
    return f"{method} {norm_path}" if method else norm_path


class CrossObjectPermissionMatrix:
    """Configurable mapping from caller roles to allowed cross-object operations."""

    def __init__(
        self,
        role_mappings: Mapping[str, Iterable[str]] | None = None,
    ) -> None:
        source = DEFAULT_ROLE_PERMISSIONS if role_mappings is None else role_mappings
        self._permissions: dict[str, set[str]] = {}
        for role, ops in source.items():
            norm_role = role.strip()
            self._permissions[norm_role] = {_normalize_operation(op) for op in ops}

    def has_cross_object_permission(self, role: str, operation: str) -> bool:
        """Return True if role has explicit cross-object permission for operation."""
        allowed = self._permissions.get(role.strip())
        if not allowed:
            return False
        if "*" in allowed:
            return True

        norm_op = _normalize_operation(operation)
        if norm_op in allowed:
            return True

        # Also support matching by path_template when caller passes bare path
        if " " in norm_op:
            _, path_only = norm_op.split(" ", 1)
            if path_only in allowed:
                return True
        return False


DEFAULT_AUTH_MATRIX = CrossObjectPermissionMatrix()


def has_cross_object_permission(role: str, operation: str) -> bool:
    """Check cross-object permission against the default permission matrix."""
    return DEFAULT_AUTH_MATRIX.has_cross_object_permission(role, operation)
