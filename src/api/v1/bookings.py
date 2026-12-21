# src/api/v1/bookings.py
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, Field

from src.api.deps import get_booking_service, get_current_user_id
from src.application.booking_service import BookingService
from src.domain.booking.exceptions import (
    BookingDomainError,
    BookingInProgressError,
    InvalidSeatHoldError,
    PriceMismatchError,
    SeatNotFoundError,
    SeatUnavailableError,
)

router = APIRouter(prefix="/bookings", tags=["Bookings"])

_STATUS_BY_ERROR: dict[type[BookingDomainError], int] = {
    SeatNotFoundError: status.HTTP_404_NOT_FOUND,
    SeatUnavailableError: status.HTTP_409_CONFLICT,
    InvalidSeatHoldError: status.HTTP_409_CONFLICT,
    PriceMismatchError: status.HTTP_409_CONFLICT,
    BookingInProgressError: status.HTTP_409_CONFLICT,
}


def _to_http(exc: BookingDomainError) -> HTTPException:
    code = _STATUS_BY_ERROR.get(type(exc), status.HTTP_400_BAD_REQUEST)
    return HTTPException(status_code=code, detail=str(exc))


class SeatRef(BaseModel):
    match_id: str = Field(min_length=1, max_length=64)
    seat_sk: str = Field(min_length=1, max_length=128)


class ConfirmBookingInput(SeatRef):
    amount_npr: Decimal = Field(gt=Decimal("0.00"), max_digits=10, decimal_places=2)
    payment_provider: str | None = Field(default=None, max_length=32)
    payment_reference: str | None = Field(default=None, max_length=64)


@router.post("/lock")
async def lock_seat(
    payload: SeatRef,
    user_id: str = Depends(get_current_user_id),
    service: BookingService = Depends(get_booking_service),
) -> dict[str, Any]:
    try:
        return await service.lock_seat(
            user_id=user_id, match_id=payload.match_id, seat_sk=payload.seat_sk
        )
    except BookingDomainError as exc:
        raise _to_http(exc) from exc


@router.post("/release")
async def release_seat(
    payload: SeatRef,
    user_id: str = Depends(get_current_user_id),
    service: BookingService = Depends(get_booking_service),
) -> dict[str, Any]:
    return await service.release_seat(
        user_id=user_id, match_id=payload.match_id, seat_sk=payload.seat_sk
    )


@router.post("/confirm")
async def confirm_booking(
    payload: ConfirmBookingInput,
    x_idempotency_key: str = Header(..., min_length=8, max_length=128),
    user_id: str = Depends(get_current_user_id),
    service: BookingService = Depends(get_booking_service),
) -> dict[str, Any]:
    try:
        return await service.confirm_booking(
            user_id=user_id,
            match_id=payload.match_id,
            seat_sk=payload.seat_sk,
            amount_npr=payload.amount_npr,
            idempotency_key=x_idempotency_key,
            payment_provider=payload.payment_provider,
            payment_reference=payload.payment_reference,
        )
    except BookingDomainError as exc:
        raise _to_http(exc) from exc


@router.get("/me")
async def my_bookings(
    user_id: str = Depends(get_current_user_id),
    service: BookingService = Depends(get_booking_service),
) -> list[dict[str, Any]]:
    return await service.list_user_bookings(user_id)
