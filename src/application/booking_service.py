import asyncio
import logging
import uuid
from decimal import Decimal
from typing import Any

import redis.asyncio as aioredis
from arq.connections import ArqRedis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import settings
from src.core.security import sign_ticket_qr
from src.domain.booking.exceptions import (
    BookingInProgressError,
    InvalidSeatHoldError,
    PriceMismatchError,
    SeatNotFoundError,
    SeatUnavailableError,
)
from src.infrastructure.db.dynamodb import DynamoSeatRepository
from src.infrastructure.db.models import Booking, BookingStatus, LedgerEntry, OutboxEvent

logger = logging.getLogger("npl.booking")

_PENDING_MARKER = b"PENDING"
_PENDING_TTL_SECONDS = 60


def _hold_key(user_id: str, match_id: str) -> str:
    return f"hold:{user_id}:{match_id}"


def _idem_key(user_id: str, idempotency_key: str) -> str:
    return f"idem:booking:{user_id}:{idempotency_key}"


def booking_to_dict(booking: Booking) -> dict[str, Any]:
    return {
        "booking_id": str(booking.id),
        "match_id": booking.match_id,
        "seat_sk": booking.seat_sk,
        "seat_label": booking.seat_label or booking.seat_sk,
        "zone": booking.zone,
        "amount_npr": int(booking.amount_npr),
        "status": booking.status.value,
        "qr_signature": booking.qr_signature,
        "payment_provider": booking.payment_provider,
        "payment_reference": booking.payment_reference,
        "created_at": booking.created_at.isoformat() if booking.created_at else None,
    }


class BookingService:
    def __init__(
        self,
        db: AsyncSession,
        redis_client: aioredis.Redis | ArqRedis,
        dynamo_repo: DynamoSeatRepository,
        arq_pool: ArqRedis | None = None,
    ) -> None:
        self.db = db
        self.redis = redis_client
        self.dynamo = dynamo_repo
        self.arq_pool = arq_pool

    # ------------------------------------------------------------------ holds
    async def lock_seat(self, user_id: str, match_id: str, seat_sk: str) -> dict[str, Any]:
        """
        Hold a seat for the user. A fan holds at most one seat per match: taking a
        new seat releases the previous hold so abandoned seats return to the pool.
        """
        mutex_key = f"mutex:seat:{match_id}:{seat_sk}"
        acquired = await self.redis.set(mutex_key, user_id, nx=True, px=3000)
        if not acquired:
            raise SeatUnavailableError("Someone else is taking this seat right now.")
        try:
            seat = await asyncio.to_thread(self.dynamo.get_seat, match_id, seat_sk)
            if seat is None:
                raise SeatNotFoundError("This seat does not exist for the match.")

            expires_at = await asyncio.to_thread(
                self.dynamo.acquire_seat_hold,
                match_id,
                seat_sk,
                user_id,
                settings.seat_hold_seconds,
            )
            if expires_at is None:
                raise SeatUnavailableError("This seat is already held or sold.")

            previous = await self.redis.get(_hold_key(user_id, match_id))
            previous_sk = previous.decode() if isinstance(previous, bytes) else previous
            if previous_sk and previous_sk != seat_sk:
                await asyncio.to_thread(
                    self.dynamo.release_seat_hold, match_id, previous_sk, user_id
                )
            await self.redis.set(
                _hold_key(user_id, match_id), seat_sk, ex=settings.seat_hold_seconds
            )
            return {
                "status": "LOCKED",
                "seat_sk": seat_sk,
                "expires_in_seconds": settings.seat_hold_seconds,
                "expires_at": expires_at,
                "released_seat_sk": previous_sk if previous_sk != seat_sk else None,
            }
        finally:
            await self.redis.delete(mutex_key)

    async def release_seat(self, user_id: str, match_id: str, seat_sk: str) -> dict[str, Any]:
        released = await asyncio.to_thread(
            self.dynamo.release_seat_hold, match_id, seat_sk, user_id
        )
        current = await self.redis.get(_hold_key(user_id, match_id))
        current_sk = current.decode() if isinstance(current, bytes) else current
        if current_sk == seat_sk:
            await self.redis.delete(_hold_key(user_id, match_id))
        return {"seat_sk": seat_sk, "status": "RELEASED" if released else "NOT_HELD"}

    # --------------------------------------------------------------- bookings
    async def confirm_booking(
        self,
        user_id: str,
        match_id: str,
        seat_sk: str,
        amount_npr: Decimal,
        idempotency_key: str,
        payment_provider: str | None = None,
        payment_reference: str | None = None,
    ) -> dict[str, Any]:
        """
        Confirm a held seat. Idempotent per (user, idempotency key): a retry with the
        same key returns the original booking instead of charging twice.
        """
        idem_key = _idem_key(user_id, idempotency_key)

        replay = await self._replay_if_processed(idem_key)
        if replay is not None:
            return replay

        reserved = await self.redis.set(idem_key, _PENDING_MARKER, nx=True, ex=_PENDING_TTL_SECONDS)
        if not reserved:
            replay = await self._replay_if_processed(idem_key)
            if replay is not None:
                return replay
            raise BookingInProgressError("This payment is already being processed.")

        try:
            booking = await self._commit_booking(
                user_id=user_id,
                match_id=match_id,
                seat_sk=seat_sk,
                amount_npr=amount_npr,
                payment_provider=payment_provider,
                payment_reference=payment_reference,
            )
        except BaseException:
            await self.redis.delete(idem_key)
            raise

        await self.redis.set(idem_key, str(booking.id), ex=settings.idempotency_ttl_seconds)
        await self.redis.delete(_hold_key(user_id, match_id))

        if self.arq_pool is not None:
            try:
                await self.arq_pool.enqueue_job(
                    "dispatch_ticket_pass",
                    str(booking.id),
                    user_id,
                    _job_id=f"ticket-pass:{booking.id}",
                )
            except Exception:  # the outbox row guarantees eventual dispatch
                logger.exception("Failed to enqueue ticket pass for booking=%s", booking.id)

        return {**booking_to_dict(booking), "status": "CONFIRMED"}

    async def list_user_bookings(self, user_id: str) -> list[dict[str, Any]]:
        rows = await self.db.scalars(
            select(Booking)
            .where(Booking.user_id == uuid.UUID(user_id))
            .order_by(Booking.created_at.desc())
        )
        return [booking_to_dict(b) for b in rows]

    # ---------------------------------------------------------------- helpers
    async def _replay_if_processed(self, idem_key: str) -> dict[str, Any] | None:
        existing = await self.redis.get(idem_key)
        if not existing or existing == _PENDING_MARKER:
            return None
        booking_id = existing.decode() if isinstance(existing, bytes) else str(existing)
        booking = await self.db.get(Booking, uuid.UUID(booking_id))
        if booking is None:
            return {"booking_id": booking_id, "status": "ALREADY_PROCESSED"}
        return {**booking_to_dict(booking), "status": "ALREADY_PROCESSED"}

    async def _commit_booking(
        self,
        *,
        user_id: str,
        match_id: str,
        seat_sk: str,
        amount_npr: Decimal,
        payment_provider: str | None,
        payment_reference: str | None,
    ) -> Booking:
        seat = await asyncio.to_thread(self.dynamo.get_seat, match_id, seat_sk)
        if seat is None:
            raise SeatNotFoundError("This seat does not exist for the match.")

        # The server owns the price. Never trust the amount the client sends.
        server_price = Decimal(str(seat.get("price_npr", 0)))
        if amount_npr != server_price:
            raise PriceMismatchError(
                f"Seat price is NPR {int(server_price)}, not NPR {amount_npr}. "
                "Refresh and try again."
            )

        sold = await asyncio.to_thread(self.dynamo.mark_seat_sold, match_id, seat_sk, user_id)
        if not sold:
            raise InvalidSeatHoldError("Your hold on this seat expired. Pick the seat again.")

        booking_id = uuid.uuid4()
        qr_signature = sign_ticket_qr(str(booking_id), match_id, seat_sk)
        booking = Booking(
            id=booking_id,
            user_id=uuid.UUID(user_id),
            match_id=match_id,
            seat_sk=seat_sk,
            seat_label=str(seat.get("label") or seat_sk)[:64],
            zone=str(seat.get("zone") or "")[:64] or None,
            amount_npr=server_price,
            status=BookingStatus.CONFIRMED,
            qr_signature=qr_signature,
            payment_provider=payment_provider,
            payment_reference=payment_reference,
        )
        debit = LedgerEntry(booking_id=booking_id, account="PAYMENT_GATEWAY", debit=server_price)
        credit = LedgerEntry(
            booking_id=booking_id, account="NPL_TICKET_REVENUE", credit=server_price
        )
        outbox = OutboxEvent(
            aggregate_type="Booking",
            aggregate_id=str(booking_id),
            event_type="TicketConfirmed",
            payload={
                "booking_id": str(booking_id),
                "user_id": user_id,
                "match_id": match_id,
                "seat_sk": seat_sk,
                "qr_signature": qr_signature,
            },
        )
        try:
            self.db.add_all([booking, debit, credit, outbox])
            await self.db.commit()
        except BaseException:
            await self.db.rollback()
            # Compensate: the seat is SOLD in DynamoDB but no booking exists.
            await asyncio.to_thread(self.dynamo.revert_sale, match_id, seat_sk, user_id)
            logger.exception("Booking commit failed; seat %s/%s reverted", match_id, seat_sk)
            raise
        return booking
