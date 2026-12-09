from decimal import Decimal
import uuid
from arq.connections import ArqRedis
import redis.asyncio as aioredis
from sqlalchemy.ext.asyncio import AsyncSession
from src.core.security import sign_ticket_qr
from src.infrastructure.db.dynamodb import DynamoSeatRepository
from src.infrastructure.db.models import Booking, BookingStatus, LedgerEntry, OutboxEvent


class BookingService:
    def __init__(
        self,
        db: AsyncSession,
        redis_client: aioredis.Redis | ArqRedis,
        dynamo_repo: DynamoSeatRepository,
        arq_pool: ArqRedis | None = None
    ) -> None:
        self.db = db
        self.redis = redis_client
        self.dynamo = dynamo_repo
        self.arq_pool = arq_pool

    async def lock_seat(self, user_id: str, match_id: str, seat_sk: str) -> dict:
        """
        Attempt to lock a seat for a specific match for a user.
        Returns a dictionary with the result of the operation.
        """
        mutex_key = f"mutex:seat:{match_id}:{seat_sk}"
        acquired = await self.redis.set(mutex_key, user_id, nx=True, px=3000)
        if not acquired:
            raise ValueError("Seat is currently being processed by another fan.")
        try:
            if not self.dynamo.acquire_seat_hold(match_id, seat_sk, user_id, ttl_seconds=300):
                raise ValueError("Seat is already locked or sold.")
            return {"status": "LOCKED", "expires_in_seconds": 300, "seat_sk": seat_sk}
        finally:
            await self.redis.delete(mutex_key)

    async def confirm_booking(
        self,
        user_id: str,
        match_id: str,
        seat_sk: str,
        amount_npr: Decimal,
        idempotency_key: str,
    ) -> dict:
        """
        Confirm a booking for a specific seat and match for a user.
        Returns a dictionary with the result of the operation.
        """
        idem_key = f"idem: booking:{user_id}:{idempotency_key}"
        existing_id = await self.redis.get(idem_key)
        if existing_id:
            return {"booking_id": existing_id.decode(), "status": "ALREADY_PROCESSED"}

        if not self.dynamo.mark_seat_sold(match_id, seat_sk, user_id):
            raise ValueError("Seat hold expired or belongs to another user.")

        booking_id = uuid.uuid4()
        qr_signature = sign_ticket_qr(str(booking_id), match_id, seat_sk)

        booking = Booking(
            id=booking_id,
            user_id = uuid.UUID(user_id),
            match_id=match_id,
            seat_sk=seat_sk,
            amount_npr=amount_npr,
            status=BookingStatus.CONFIRMED,
            qr_signature=qr_signature,
        )
        debit = LedgerEntry(booking_id=booking_id, account="PAYMENT_GATEWAY", debit=amount_npr)
        credit = LedgerEntry(booking_id=booking_id, account="NPL_TICKET_REVENUE", credit=amount_npr)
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
        self.db.add_all([booking, debit, credit, outbox])
        await self.db.commit()
        await self.redis.set(idem_key, str(booking_id), ex=86400)

        if self.arq_pool is not None:
            await self.arq_pool.enqueue_job(
                "dispatch_ticket_pass",
                str(booking_id),
                user_id,
                _job_id=f"ticket-pass:{booking_id}"
            )
        
        return {
            "booking_id": str(booking_id),
            "status": "CONFIRMED",
            "qr_signature": qr_signature,
        }
