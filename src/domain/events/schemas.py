# src/domain/events/schemas.py
from pydantic import BaseModel


class TicketConfirmedEvent(BaseModel):
    booking_id: str
    user_id: str
    match_id: str
    seat_sk: str
    qr_signature: str
