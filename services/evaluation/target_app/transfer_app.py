"""Secondary target demo app: 2FA Bank Transfer FastAPI application (Prompt P147).

Exposes a multi-step 2FA bank transfer workflow enforcing OTP verification before
single-use transfer execution:
- POST /transfers -> TRANSFER_INIT
- POST /transfers/{id}/request-otp -> OTP_SENT
- POST /transfers/{id}/verify-otp -> VERIFIED
- POST /transfers/{id}/confirm -> EXECUTED (requires role 'customer', single-use)
- POST /transfers/{id}/cancel -> REJECTED
"""

from __future__ import annotations

import os
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Request, status
from pydantic import BaseModel, Field

FIRST_TRANSFER_ID = 1001
DEFAULT_OTP_CODE = "123456"

ENV_SKIP_OTP = "ALLOW_SKIP_OTP"
ENV_DOUBLE_TRANSFER = "ALLOW_DOUBLE_TRANSFER"
_TRUE_VALUES = frozenset({"true", "1", "yes", "on"})


def _is_enabled(environ: Mapping[str, str], name: str) -> bool:
    return environ.get(name, "").strip().lower() in _TRUE_VALUES


@dataclass(frozen=True, slots=True)
class TransferFlaws:
    """Toggleable planted logic flaws for the 2FA Bank Transfer target app."""

    skip_otp: bool = False
    double_transfer: bool = False

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> TransferFlaws:
        """Read flaw flags from ``environ`` (defaults to ``os.environ``)."""
        env = os.environ if environ is None else environ
        return cls(
            skip_otp=_is_enabled(env, ENV_SKIP_OTP),
            double_transfer=_is_enabled(env, ENV_DOUBLE_TRANSFER),
        )

    @property
    def enabled(self) -> tuple[str, ...]:
        pairs = (
            (ENV_SKIP_OTP, self.skip_otp),
            (ENV_DOUBLE_TRANSFER, self.double_transfer),
        )
        return tuple(name for name, on in pairs if on)


class TransferState(StrEnum):
    """Lifecycle states for a 2FA bank transfer."""

    TRANSFER_INIT = "TRANSFER_INIT"
    OTP_SENT = "OTP_SENT"
    VERIFIED = "VERIFIED"
    EXECUTED = "EXECUTED"
    REJECTED = "REJECTED"


ALLOWED_TRANSFER_TRANSITIONS: dict[TransferState, frozenset[TransferState]] = {
    TransferState.TRANSFER_INIT: frozenset({TransferState.OTP_SENT, TransferState.REJECTED}),
    TransferState.OTP_SENT: frozenset({TransferState.VERIFIED, TransferState.REJECTED}),
    TransferState.VERIFIED: frozenset({TransferState.EXECUTED, TransferState.REJECTED}),
    TransferState.EXECUTED: frozenset(),
    TransferState.REJECTED: frozenset(),
}


class TransferNotFoundError(LookupError):
    """Raised when a transfer_id does not exist in the repository."""


class InvalidTransferTransitionError(ValueError):
    """Raised when a requested transfer state transition is not permitted."""


@dataclass
class TransferRecord:
    """In-memory representation of a bank transfer."""

    transfer_id: str
    owner_sub: str
    amount: float
    currency: str
    recipient_account: str
    state: TransferState = TransferState.TRANSFER_INIT
    otp_code: str | None = None
    execution_count: int = 0


class TransferRepository:
    """Thread-safe in-memory repository for bank transfer records."""

    def __init__(self, *, strict: bool = True) -> None:
        self._strict = strict
        self._lock = threading.RLock()
        self._next_id = FIRST_TRANSFER_ID
        self._transfers: dict[str, TransferRecord] = {}

    def create_transfer(
        self,
        owner_sub: str,
        *,
        amount: float = 100.0,
        currency: str = "USD",
        recipient_account: str = "acct-dest-001",
    ) -> TransferRecord:
        with self._lock:
            transfer_id = f"tr-{self._next_id}"
            self._next_id += 1
            record = TransferRecord(
                transfer_id=transfer_id,
                owner_sub=owner_sub,
                amount=amount,
                currency=currency,
                recipient_account=recipient_account,
                state=TransferState.TRANSFER_INIT,
            )
            self._transfers[transfer_id] = record
            return record

    def get_transfer(self, transfer_id: str) -> TransferRecord:
        with self._lock:
            record = self._transfers.get(transfer_id)
            if record is None:
                raise TransferNotFoundError(f"Transfer {transfer_id!r} not found")
            return record

    def transition_state(
        self,
        transfer_id: str,
        new_state: TransferState,
        *,
        extra_sources: frozenset[TransferState] = frozenset(),
    ) -> TransferRecord:
        with self._lock:
            record = self.get_transfer(transfer_id)
            allowed_targets = ALLOWED_TRANSFER_TRANSITIONS.get(record.state, frozenset())
            if (
                self._strict
                and new_state not in allowed_targets
                and record.state not in extra_sources
            ):
                raise InvalidTransferTransitionError(
                    f"Cannot transition transfer {transfer_id!r} from {record.state} to {new_state}"
                )
            record.state = new_state
            return record

    def set_otp(self, transfer_id: str, otp_code: str) -> TransferRecord:
        with self._lock:
            record = self.get_transfer(transfer_id)
            record.otp_code = otp_code
            return record

    def increment_execution_count(self, transfer_id: str) -> TransferRecord:
        with self._lock:
            record = self.get_transfer(transfer_id)
            record.execution_count += 1
            return record


# --- Pydantic request / response schemas ---


class CreateTransferRequest(BaseModel):
    amount: float = Field(default=100.0, gt=0)
    currency: str = Field(default="USD", min_length=3, max_length=3)
    recipient_account: str = Field(default="acct-dest-001", min_length=1)


class TransferResponse(BaseModel):
    transfer_id: str
    state: str
    amount: float
    currency: str
    recipient_account: str
    execution_count: int = 0


class OtpRequestResponse(BaseModel):
    transfer_id: str
    state: str
    otp_sent: bool
    otp_code: str


class VerifyOtpRequest(BaseModel):
    otp: str = Field(min_length=1)


class TransferStateResponse(BaseModel):
    transfer_id: str
    state: str


class ConfirmTransferResponse(BaseModel):
    transfer_id: str
    state: str
    executed: bool
    execution_count: int


# --- Auth & state dependencies ---


def get_caller_sub(
    x_user_sub: Annotated[str | None, Header()] = None,
) -> str:
    """Identify the caller from ``X-User-Sub``."""
    if x_user_sub is None or not x_user_sub.strip():
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="missing X-User-Sub header")
    return x_user_sub.strip()


def get_caller_roles(
    x_user_roles: Annotated[str | None, Header()] = None,
) -> frozenset[str]:
    """Read comma-separated roles from ``X-User-Roles``."""
    if not x_user_roles:
        return frozenset()
    return frozenset(r.strip() for r in x_user_roles.split(",") if r.strip())


def _get_repo(request: Request) -> TransferRepository:
    return request.app.state.transfer_repository


def _get_flaws(request: Request) -> TransferFlaws:
    return request.app.state.transfer_flaws


def _load_owned_transfer(
    repo: TransferRepository,
    transfer_id: str,
    caller_sub: str,
) -> TransferRecord:
    try:
        record = repo.get_transfer(transfer_id)
    except TransferNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    if record.owner_sub != caller_sub:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="transfer belongs to another user")
    return record


def create_transfer_app(
    *,
    strict: bool = True,
    flaws: TransferFlaws | None = None,
) -> FastAPI:
    """Create a FastAPI app for the 2FA Bank Transfer workflow with fresh state."""
    app = FastAPI(title="Straph 2FA Bank Transfer Target App")
    app.state.transfer_repository = TransferRepository(strict=strict)
    app.state.transfer_flaws = flaws if flaws is not None else TransferFlaws.from_env()

    @app.get("/health", include_in_schema=False)
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post(
        "/transfers",
        response_model=TransferResponse,
        status_code=status.HTTP_201_CREATED,
        operation_id="CreateTransfer",
    )
    def create_transfer(
        caller_sub: Annotated[str, Depends(get_caller_sub)],
        repo: Annotated[TransferRepository, Depends(_get_repo)],
        body: CreateTransferRequest | None = None,
    ) -> TransferResponse:
        req = body if body is not None else CreateTransferRequest()
        record = repo.create_transfer(
            owner_sub=caller_sub,
            amount=req.amount,
            currency=req.currency,
            recipient_account=req.recipient_account,
        )
        return TransferResponse(
            transfer_id=record.transfer_id,
            state=record.state.value,
            amount=record.amount,
            currency=record.currency,
            recipient_account=record.recipient_account,
            execution_count=record.execution_count,
        )

    @app.post(
        "/transfers/{transfer_id}/request-otp",
        response_model=OtpRequestResponse,
        operation_id="RequestTransferOtp",
    )
    def request_otp(
        transfer_id: str,
        caller_sub: Annotated[str, Depends(get_caller_sub)],
        repo: Annotated[TransferRepository, Depends(_get_repo)],
    ) -> OtpRequestResponse:
        _load_owned_transfer(repo, transfer_id, caller_sub)
        try:
            record = repo.transition_state(transfer_id, TransferState.OTP_SENT)
        except InvalidTransferTransitionError as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc)) from exc
        repo.set_otp(transfer_id, DEFAULT_OTP_CODE)
        return OtpRequestResponse(
            transfer_id=record.transfer_id,
            state=record.state.value,
            otp_sent=True,
            otp_code=DEFAULT_OTP_CODE,
        )

    @app.post(
        "/transfers/{transfer_id}/verify-otp",
        response_model=TransferStateResponse,
        operation_id="VerifyTransferOtp",
    )
    def verify_otp(
        transfer_id: str,
        body: VerifyOtpRequest,
        caller_sub: Annotated[str, Depends(get_caller_sub)],
        repo: Annotated[TransferRepository, Depends(_get_repo)],
    ) -> TransferStateResponse:
        record = _load_owned_transfer(repo, transfer_id, caller_sub)
        if record.state != TransferState.OTP_SENT:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                detail=f"Cannot verify OTP while transfer is in state {record.state}",
            )
        if body.otp != record.otp_code:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="invalid OTP code")
        try:
            updated = repo.transition_state(transfer_id, TransferState.VERIFIED)
        except InvalidTransferTransitionError as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc)) from exc
        return TransferStateResponse(transfer_id=updated.transfer_id, state=updated.state.value)

    @app.post(
        "/transfers/{transfer_id}/confirm",
        response_model=ConfirmTransferResponse,
        operation_id="ConfirmTransfer",
    )
    def confirm_transfer(
        transfer_id: str,
        caller_sub: Annotated[str, Depends(get_caller_sub)],
        caller_roles: Annotated[frozenset[str], Depends(get_caller_roles)],
        repo: Annotated[TransferRepository, Depends(_get_repo)],
        flaws: Annotated[TransferFlaws, Depends(_get_flaws)],
    ) -> ConfirmTransferResponse:
        if "customer" not in caller_roles:
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                detail="role 'customer' is required to confirm a transfer",
            )
        _load_owned_transfer(repo, transfer_id, caller_sub)
        extra_sources: set[TransferState] = set()
        if flaws.skip_otp:
            extra_sources.add(TransferState.TRANSFER_INIT)
        if flaws.double_transfer:
            extra_sources.add(TransferState.EXECUTED)
        try:
            updated = repo.transition_state(
                transfer_id,
                TransferState.EXECUTED,
                extra_sources=frozenset(extra_sources),
            )
        except InvalidTransferTransitionError as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc)) from exc
        repo.increment_execution_count(transfer_id)
        return ConfirmTransferResponse(
            transfer_id=updated.transfer_id,
            state=updated.state.value,
            executed=True,
            execution_count=updated.execution_count,
        )

    @app.post(
        "/transfers/{transfer_id}/cancel",
        response_model=TransferStateResponse,
        operation_id="CancelTransfer",
    )
    def cancel_transfer(
        transfer_id: str,
        caller_sub: Annotated[str, Depends(get_caller_sub)],
        repo: Annotated[TransferRepository, Depends(_get_repo)],
    ) -> TransferStateResponse:
        _load_owned_transfer(repo, transfer_id, caller_sub)
        try:
            updated = repo.transition_state(transfer_id, TransferState.REJECTED)
        except InvalidTransferTransitionError as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc)) from exc
        return TransferStateResponse(transfer_id=updated.transfer_id, state=updated.state.value)

    return app


app = create_transfer_app()
