"""2FA Bank Transfer traffic and attack generator (Prompt P149).

Generates schema-valid API event streams and GroundTruthLabel records for clean
2FA bank transfer workflows as well as OTP-skip (R2) and double-confirm replay (R1)
attack scenarios.
"""

from __future__ import annotations

import json
import random
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from jsonschema import Draft7Validator

from services.evaluation.labels import ExpectedLabel, ExpectedRule, GroundTruthLabel

SCENARIO_TRANSFER_CLEAN = "TRANSFER_CLEAN"
SCENARIO_TRANSFER_OTP_SKIP = "TRANSFER_ATTACK_OTP_SKIP"
SCENARIO_TRANSFER_REPLAY = "TRANSFER_ATTACK_REPLAY"

MISSING_OTP_OPS: list[str] = [
    "POST /transfers/{id}/request-otp",
    "POST /transfers/{id}/verify-otp",
]

_EVENT_SCHEMA_PATH = Path(__file__).resolve().parents[3] / "contracts" / "event.schema.json"
_BASE_TS = datetime(2026, 10, 29, 12, 0, 0, tzinfo=UTC)


def _load_event_validator() -> Draft7Validator:
    schema = json.loads(_EVENT_SCHEMA_PATH.read_text(encoding="utf-8"))
    return Draft7Validator(schema)


_EVENT_VALIDATOR = _load_event_validator()


def _seeded_uuid4(rng: random.Random) -> str:
    return str(uuid.UUID(int=rng.getrandbits(128), version=4))


def _format_ts(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


class TransferTrafficGenerator:
    """Generator for clean and adversarial 2FA Bank Transfer event streams."""

    def __init__(self, *, validate: bool = True) -> None:
        self._validate = validate

    def _build_event(
        self,
        *,
        event_id: str,
        ts_received: datetime,
        ts_completed: datetime,
        sub: str,
        session_id: str,
        token_id: str,
        method: str,
        path_template: str,
        transfer_id: str,
        status_code: int,
    ) -> dict[str, Any]:
        event: dict[str, Any] = {
            "event_id": event_id,
            "ts_received": _format_ts(ts_received),
            "ts_completed": _format_ts(ts_completed),
            "subject": {
                "issuer": "straph-eval",
                "sub": sub,
                "role": "customer",
            },
            "session_id": session_id,
            "token_id": token_id,
            "operation": {
                "method": method,
                "path_template": path_template,
            },
            "resource_type": "Transfer",
            "resource_id": transfer_id,
            "status_code": status_code,
        }
        if self._validate:
            _EVENT_VALIDATOR.validate(event)
        return event

    def generate_clean_sessions(
        self,
        count: int,
        seed: int = 42,
    ) -> tuple[list[dict[str, Any]], list[GroundTruthLabel]]:
        """Generate ``count`` clean 4-step 2FA bank transfer sessions."""
        if count < 0:
            raise ValueError("count must be non-negative.")

        rng = random.Random(f"transfer_clean:{seed}")
        events: list[dict[str, Any]] = []
        labels: list[GroundTruthLabel] = []

        steps: list[tuple[str, str, int]] = [
            ("POST", "/transfers", 201),
            ("POST", "/transfers/{id}/request-otp", 200),
            ("POST", "/transfers/{id}/verify-otp", 200),
            ("POST", "/transfers/{id}/confirm", 200),
        ]

        for session_idx in range(count):
            transfer_id = f"tr-clean-{seed}-{session_idx + 1:04d}"
            sub = f"customer-{transfer_id}"
            session_id = f"sess-{transfer_id}"
            token_id = f"tok-{transfer_id}"
            session_start = _BASE_TS + timedelta(seconds=session_idx * 30)

            for step_idx, (method, path_template, status_code) in enumerate(steps):
                event_id = _seeded_uuid4(rng)
                ts_rec = session_start + timedelta(seconds=step_idx * 5)
                ts_comp = ts_rec + timedelta(milliseconds=45)
                events.append(
                    self._build_event(
                        event_id=event_id,
                        ts_received=ts_rec,
                        ts_completed=ts_comp,
                        sub=sub,
                        session_id=session_id,
                        token_id=token_id,
                        method=method,
                        path_template=path_template,
                        transfer_id=transfer_id,
                        status_code=status_code,
                    )
                )
                labels.append(
                    GroundTruthLabel(
                        event_id=event_id,
                        is_violation=False,
                        expected_label=ExpectedLabel.BENIGN,
                        expected_rule=None,
                        missing_ops=[],
                        scenario_id=SCENARIO_TRANSFER_CLEAN,
                        seed=seed,
                    )
                )

        return events, labels

    def generate_otp_skip_attack(
        self,
        transfer_id: str,
        seed: int = 42,
    ) -> tuple[list[dict[str, Any]], list[GroundTruthLabel]]:
        """Generate an OTP-skip attack calling /confirm directly from TRANSFER_INIT."""
        if not isinstance(transfer_id, str) or not transfer_id.strip():
            raise ValueError("transfer_id must be a non-empty string.")

        clean_id = transfer_id.strip()
        rng = random.Random(f"transfer_otp_skip:{clean_id}:{seed}")
        sub = f"attacker-{clean_id}"
        session_id = f"sess-{clean_id}"
        token_id = f"tok-{clean_id}"

        ev1_id = _seeded_uuid4(rng)
        ev2_id = _seeded_uuid4(rng)

        t0 = _BASE_TS + timedelta(hours=1)
        t1 = t0 + timedelta(seconds=10)

        events = [
            self._build_event(
                event_id=ev1_id,
                ts_received=t0,
                ts_completed=t0 + timedelta(milliseconds=40),
                sub=sub,
                session_id=session_id,
                token_id=token_id,
                method="POST",
                path_template="/transfers",
                transfer_id=clean_id,
                status_code=201,
            ),
            self._build_event(
                event_id=ev2_id,
                ts_received=t1,
                ts_completed=t1 + timedelta(milliseconds=40),
                sub=sub,
                session_id=session_id,
                token_id=token_id,
                method="POST",
                path_template="/transfers/{id}/confirm",
                transfer_id=clean_id,
                status_code=200,
            ),
        ]

        labels = [
            GroundTruthLabel(
                event_id=ev1_id,
                is_violation=False,
                expected_label=ExpectedLabel.BENIGN,
                expected_rule=None,
                missing_ops=[],
                scenario_id=SCENARIO_TRANSFER_OTP_SKIP,
                seed=seed,
            ),
            GroundTruthLabel(
                event_id=ev2_id,
                is_violation=True,
                expected_label=ExpectedLabel.SKIPPED,
                expected_rule=ExpectedRule.R2,
                missing_ops=list(MISSING_OTP_OPS),
                scenario_id=SCENARIO_TRANSFER_OTP_SKIP,
                seed=seed,
            ),
        ]

        return events, labels

    def generate_transfer_replay_attack(
        self,
        transfer_id: str,
        seed: int = 42,
    ) -> tuple[list[dict[str, Any]], list[GroundTruthLabel]]:
        """Generate a double-confirm replay attack calling /confirm twice on one transfer."""
        if not isinstance(transfer_id, str) or not transfer_id.strip():
            raise ValueError("transfer_id must be a non-empty string.")

        clean_id = transfer_id.strip()
        rng = random.Random(f"transfer_replay:{clean_id}:{seed}")
        sub = f"attacker-{clean_id}"
        session_id = f"sess-{clean_id}"
        token_id = f"tok-{clean_id}"

        steps: list[tuple[str, str, int, bool]] = [
            ("POST", "/transfers", 201, False),
            ("POST", "/transfers/{id}/request-otp", 200, False),
            ("POST", "/transfers/{id}/verify-otp", 200, False),
            ("POST", "/transfers/{id}/confirm", 200, False),
            ("POST", "/transfers/{id}/confirm", 200, True),
        ]

        t0 = _BASE_TS + timedelta(hours=2)
        events: list[dict[str, Any]] = []
        labels: list[GroundTruthLabel] = []

        for idx, (method, path_template, status_code, is_replay) in enumerate(steps):
            event_id = _seeded_uuid4(rng)
            ts_rec = t0 + timedelta(seconds=idx * 5)
            ts_comp = ts_rec + timedelta(milliseconds=40)
            events.append(
                self._build_event(
                    event_id=event_id,
                    ts_received=ts_rec,
                    ts_completed=ts_comp,
                    sub=sub,
                    session_id=session_id,
                    token_id=token_id,
                    method=method,
                    path_template=path_template,
                    transfer_id=clean_id,
                    status_code=status_code,
                )
            )
            labels.append(
                GroundTruthLabel(
                    event_id=event_id,
                    is_violation=is_replay,
                    expected_label=ExpectedLabel.REPLAYED if is_replay else ExpectedLabel.BENIGN,
                    expected_rule=ExpectedRule.R1 if is_replay else None,
                    missing_ops=[],
                    scenario_id=SCENARIO_TRANSFER_REPLAY,
                    seed=seed,
                )
            )

        return events, labels
