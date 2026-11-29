"""Automated builder and validator for the secondary 2FA Bank Transfer workflow model."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import jsonschema

ROOT_DIR = Path(__file__).resolve().parents[2]
MODEL_SCHEMA_PATH = ROOT_DIR / "contracts" / "model.schema.json"
DEFAULT_OUTPUT_PATH = ROOT_DIR / "contracts" / "examples" / "model_transfer_2fa.json"


def build_transfer_model(output_path: str | Path | None = DEFAULT_OUTPUT_PATH) -> dict[str, Any]:
    """Build the 2FA bank transfer workflow model, validate it, and optionally save to disk."""
    model: dict[str, Any] = {
        "model_version": "a1b2c3d4e5@2026-10-13T09:00:00Z",
        "resource_type": "Transfer",
        "initial_state": "TRANSFER_INIT",
        "states": [
            {
                "state_id": "TRANSFER_INIT",
                "terminal": False,
                "description": "Transfer request initialized",
            },
            {
                "state_id": "AUTH_PENDING",
                "terminal": False,
                "description": "Transfer awaiting second-factor authentication",
            },
            {
                "state_id": "OTP_SENT",
                "terminal": False,
                "description": "One-time passcode dispatched to user",
            },
            {
                "state_id": "VERIFIED",
                "terminal": False,
                "description": "2FA OTP verified, ready for execution",
            },
            {
                "state_id": "EXECUTED",
                "terminal": True,
                "description": "Bank transfer executed (single-use terminal state)",
            },
            {
                "state_id": "REJECTED",
                "terminal": True,
                "description": "Transfer cancelled or rejected",
            },
        ],
        "transitions": [
            {
                "transition_id": "TR_T1",
                "operation": {"method": "POST", "path_template": "/transfers"},
                "from_states": ["TRANSFER_INIT"],
                "to_state": "AUTH_PENDING",
                "allowed_roles": ["customer"],
                "single_use": False,
                "provenance": "spec",
                "support_count": 0,
                "review_status": "confirmed",
            },
            {
                "transition_id": "TR_T2",
                "operation": {"method": "POST", "path_template": "/transfers/{id}/otp/request"},
                "from_states": ["AUTH_PENDING"],
                "to_state": "OTP_SENT",
                "allowed_roles": ["customer"],
                "single_use": False,
                "provenance": "spec",
                "support_count": 0,
                "review_status": "confirmed",
            },
            {
                "transition_id": "TR_T3",
                "operation": {"method": "POST", "path_template": "/transfers/{id}/otp/verify"},
                "from_states": ["OTP_SENT"],
                "to_state": "VERIFIED",
                "allowed_roles": ["customer"],
                "single_use": True,
                "provenance": "spec",
                "support_count": 0,
                "review_status": "confirmed",
            },
            {
                "transition_id": "TR_T4",
                "operation": {"method": "POST", "path_template": "/transfers/{id}/confirm"},
                "from_states": ["VERIFIED"],
                "to_state": "EXECUTED",
                "allowed_roles": ["customer"],
                "single_use": True,
                "provenance": "spec",
                "support_count": 0,
                "review_status": "confirmed",
            },
            {
                "transition_id": "TR_T5",
                "operation": {"method": "POST", "path_template": "/transfers/{id}/cancel"},
                "from_states": ["TRANSFER_INIT", "AUTH_PENDING", "OTP_SENT", "VERIFIED"],
                "to_state": "REJECTED",
                "allowed_roles": ["customer", "support"],
                "single_use": True,
                "provenance": "spec",
                "support_count": 0,
                "review_status": "confirmed",
            },
        ],
    }

    if MODEL_SCHEMA_PATH.exists():
        schema = json.loads(MODEL_SCHEMA_PATH.read_text(encoding="utf-8"))
        jsonschema.validate(instance=model, schema=schema)

    if output_path is not None:
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(model, indent=2) + "\n", encoding="utf-8")

    return model
