"""Unit tests for planted logic flaws in the 2FA Bank Transfer app (Prompt P148)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from services.evaluation.target_app.transfer_app import (
    ENV_DOUBLE_TRANSFER,
    ENV_SKIP_OTP,
    TransferFlaws,
    TransferState,
    create_transfer_app,
)

CUSTOMER_HEADERS = {"X-User-Sub": "alice", "X-User-Roles": "customer"}


def test_flaws_default_off() -> None:
    """Both planted flaws default to False when env vars are unset."""
    flaws = TransferFlaws.from_env({})
    assert flaws.skip_otp is False
    assert flaws.double_transfer is False
    assert flaws.enabled == ()


def test_allow_skip_otp_env_permits_confirm_from_init(monkeypatch: pytest.MonkeyPatch) -> None:
    """When ALLOW_SKIP_OTP=true, /confirm succeeds with 200 directly from TRANSFER_INIT."""
    monkeypatch.setenv(ENV_SKIP_OTP, "true")
    monkeypatch.delenv(ENV_DOUBLE_TRANSFER, raising=False)

    client = TestClient(create_transfer_app())
    transfer_id = client.post("/transfers", headers=CUSTOMER_HEADERS).json()["transfer_id"]

    resp = client.post(f"/transfers/{transfer_id}/confirm", headers=CUSTOMER_HEADERS)
    assert resp.status_code == 200
    body = resp.json()
    assert body["state"] == TransferState.EXECUTED
    assert body["executed"] is True
    assert body["execution_count"] == 1


def test_skip_otp_blocked_when_flag_off(monkeypatch: pytest.MonkeyPatch) -> None:
    """When ALLOW_SKIP_OTP is not enabled, /confirm from TRANSFER_INIT returns 409."""
    monkeypatch.delenv(ENV_SKIP_OTP, raising=False)
    monkeypatch.delenv(ENV_DOUBLE_TRANSFER, raising=False)

    client = TestClient(create_transfer_app())
    transfer_id = client.post("/transfers", headers=CUSTOMER_HEADERS).json()["transfer_id"]

    resp = client.post(f"/transfers/{transfer_id}/confirm", headers=CUSTOMER_HEADERS)
    assert resp.status_code == 409


def test_allow_double_transfer_env_permits_replay(monkeypatch: pytest.MonkeyPatch) -> None:
    """When ALLOW_DOUBLE_TRANSFER=true, repeated /confirm on EXECUTED returns 200 OK."""
    monkeypatch.delenv(ENV_SKIP_OTP, raising=False)
    monkeypatch.setenv(ENV_DOUBLE_TRANSFER, "true")

    client = TestClient(create_transfer_app())
    transfer_id = client.post("/transfers", headers=CUSTOMER_HEADERS).json()["transfer_id"]
    otp_code = client.post(
        f"/transfers/{transfer_id}/request-otp", headers=CUSTOMER_HEADERS
    ).json()["otp_code"]
    client.post(
        f"/transfers/{transfer_id}/verify-otp",
        json={"otp": otp_code},
        headers=CUSTOMER_HEADERS,
    )

    first = client.post(f"/transfers/{transfer_id}/confirm", headers=CUSTOMER_HEADERS)
    assert first.status_code == 200
    assert first.json()["execution_count"] == 1

    second = client.post(f"/transfers/{transfer_id}/confirm", headers=CUSTOMER_HEADERS)
    assert second.status_code == 200
    body = second.json()
    assert body["state"] == TransferState.EXECUTED
    assert body["executed"] is True
    assert body["execution_count"] == 2


def test_double_transfer_blocked_when_flag_off(monkeypatch: pytest.MonkeyPatch) -> None:
    """When ALLOW_DOUBLE_TRANSFER is off, repeated /confirm returns 409."""
    monkeypatch.delenv(ENV_SKIP_OTP, raising=False)
    monkeypatch.delenv(ENV_DOUBLE_TRANSFER, raising=False)

    client = TestClient(create_transfer_app())
    transfer_id = client.post("/transfers", headers=CUSTOMER_HEADERS).json()["transfer_id"]
    otp_code = client.post(
        f"/transfers/{transfer_id}/request-otp", headers=CUSTOMER_HEADERS
    ).json()["otp_code"]
    client.post(
        f"/transfers/{transfer_id}/verify-otp",
        json={"otp": otp_code},
        headers=CUSTOMER_HEADERS,
    )

    assert (
        client.post(f"/transfers/{transfer_id}/confirm", headers=CUSTOMER_HEADERS).status_code
        == 200
    )
    assert (
        client.post(f"/transfers/{transfer_id}/confirm", headers=CUSTOMER_HEADERS).status_code
        == 409
    )
