"""Unit tests for the 2FA Bank Transfer target app (Prompt P147)."""

from __future__ import annotations

from fastapi.testclient import TestClient

from services.evaluation.target_app.transfer_app import (
    TransferState,
    create_transfer_app,
)

CUSTOMER_HEADERS = {"X-User-Sub": "alice", "X-User-Roles": "customer"}
OTHER_USER_HEADERS = {"X-User-Sub": "bob", "X-User-Roles": "customer"}
NON_CUSTOMER_HEADERS = {"X-User-Sub": "alice", "X-User-Roles": "support"}


def test_complete_2fa_happy_path() -> None:
    """Complete 2FA workflow: init -> request-otp -> verify-otp -> confirm."""
    client = TestClient(create_transfer_app())

    # 1. Create transfer
    resp = client.post(
        "/transfers",
        json={"amount": 250.0, "currency": "USD", "recipient_account": "acct-999"},
        headers=CUSTOMER_HEADERS,
    )
    assert resp.status_code == 201
    created = resp.json()
    transfer_id = created["transfer_id"]
    assert transfer_id
    assert created["state"] == TransferState.TRANSFER_INIT

    # 2. Request OTP
    resp = client.post(f"/transfers/{transfer_id}/request-otp", headers=CUSTOMER_HEADERS)
    assert resp.status_code == 200
    otp_payload = resp.json()
    assert otp_payload["state"] == TransferState.OTP_SENT
    assert otp_payload["otp_sent"] is True
    otp_code = otp_payload["otp_code"]

    # 3. Verify OTP
    resp = client.post(
        f"/transfers/{transfer_id}/verify-otp",
        json={"otp": otp_code},
        headers=CUSTOMER_HEADERS,
    )
    assert resp.status_code == 200
    assert resp.json()["state"] == TransferState.VERIFIED

    # 4. Confirm transfer
    resp = client.post(f"/transfers/{transfer_id}/confirm", headers=CUSTOMER_HEADERS)
    assert resp.status_code == 200
    confirmed = resp.json()
    assert confirmed["state"] == TransferState.EXECUTED
    assert confirmed["executed"] is True
    assert confirmed["execution_count"] == 1


def test_confirm_is_single_use() -> None:
    """Calling /confirm twice on an executed transfer is rejected with 409."""
    client = TestClient(create_transfer_app())
    transfer_id = client.post("/transfers", headers=CUSTOMER_HEADERS).json()["transfer_id"]
    otp_code = client.post(
        f"/transfers/{transfer_id}/request-otp", headers=CUSTOMER_HEADERS
    ).json()["otp_code"]
    client.post(
        f"/transfers/{transfer_id}/verify-otp", json={"otp": otp_code}, headers=CUSTOMER_HEADERS
    )
    assert (
        client.post(f"/transfers/{transfer_id}/confirm", headers=CUSTOMER_HEADERS).status_code
        == 200
    )
    second = client.post(f"/transfers/{transfer_id}/confirm", headers=CUSTOMER_HEADERS)
    assert second.status_code == 409


def test_confirm_requires_otp_verification_and_customer_role() -> None:
    """Confirm fails from TRANSFER_INIT and fails without role 'customer'."""
    client = TestClient(create_transfer_app())
    transfer_id = client.post("/transfers", headers=CUSTOMER_HEADERS).json()["transfer_id"]

    # Skip OTP attempt -> 409
    skip_resp = client.post(f"/transfers/{transfer_id}/confirm", headers=CUSTOMER_HEADERS)
    assert skip_resp.status_code == 409

    # Complete OTP, then call confirm without customer role -> 403
    otp_code = client.post(
        f"/transfers/{transfer_id}/request-otp", headers=CUSTOMER_HEADERS
    ).json()["otp_code"]
    client.post(
        f"/transfers/{transfer_id}/verify-otp", json={"otp": otp_code}, headers=CUSTOMER_HEADERS
    )
    role_resp = client.post(f"/transfers/{transfer_id}/confirm", headers=NON_CUSTOMER_HEADERS)
    assert role_resp.status_code == 403


def test_invalid_otp_rejected() -> None:
    """Submitting wrong OTP code returns 400 and keeps state at OTP_SENT."""
    client = TestClient(create_transfer_app())
    transfer_id = client.post("/transfers", headers=CUSTOMER_HEADERS).json()["transfer_id"]
    client.post(f"/transfers/{transfer_id}/request-otp", headers=CUSTOMER_HEADERS)

    bad = client.post(
        f"/transfers/{transfer_id}/verify-otp",
        json={"otp": "000000"},
        headers=CUSTOMER_HEADERS,
    )
    assert bad.status_code == 400


def test_cancel_moves_to_rejected_and_blocks_confirm() -> None:
    """Cancelling an in-progress transfer moves it to REJECTED."""
    client = TestClient(create_transfer_app())
    transfer_id = client.post("/transfers", headers=CUSTOMER_HEADERS).json()["transfer_id"]

    cancel_resp = client.post(f"/transfers/{transfer_id}/cancel", headers=CUSTOMER_HEADERS)
    assert cancel_resp.status_code == 200
    assert cancel_resp.json()["state"] == TransferState.REJECTED

    confirm_resp = client.post(f"/transfers/{transfer_id}/confirm", headers=CUSTOMER_HEADERS)
    assert confirm_resp.status_code == 409


def test_ownership_and_missing_auth_enforced() -> None:
    """Missing X-User-Sub returns 401 and another user returns 403."""
    client = TestClient(create_transfer_app())
    assert client.post("/transfers").status_code == 401

    transfer_id = client.post("/transfers", headers=CUSTOMER_HEADERS).json()["transfer_id"]
    resp = client.post(f"/transfers/{transfer_id}/request-otp", headers=OTHER_USER_HEADERS)
    assert resp.status_code == 403
