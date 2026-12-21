# src/domain/booking/entities.py
from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from src.domain.booking.exceptions import InvalidSeatHoldError


@dataclass
class SeatHold:
    match_id: str
    seat_sk: str
    user_id: UUID
    amount_npr: Decimal

    def validate_for_confirmation(self, expected_user_id: UUID) -> None:
        if self.user_id != expected_user_id:
            raise InvalidSeatHoldError("Seat hold belongs to a different user.")
        if self.amount_npr <= Decimal("0.00"):
            raise InvalidSeatHoldError("Ticket amount must be positive.")
