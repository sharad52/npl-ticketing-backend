# src/domain/booking/exceptions.py
class BookingDomainError(Exception):
    """Base exception for booking domain rule violations."""


class SeatNotFoundError(BookingDomainError):
    """Raised when the requested seat does not exist in the match inventory."""


class SeatUnavailableError(BookingDomainError):
    """Raised when a seat cannot be locked or has already been sold."""


class InvalidSeatHoldError(BookingDomainError):
    """Raised when confirming a booking without an active matching seat hold."""


class PriceMismatchError(BookingDomainError):
    """Raised when the client-quoted amount differs from the server-side seat price."""


class BookingInProgressError(BookingDomainError):
    """Raised when a confirmation with the same idempotency key is still running."""
