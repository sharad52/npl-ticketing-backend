# src/api/v1/matches.py
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Path, status
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from src.api.deps import get_current_user_id, get_dynamo_seat_repo
from src.infrastructure.db.dynamodb import DynamoSeatRepository

router = APIRouter(prefix="/matches", tags=["matches"])


class MatchOut(BaseModel):
    match_id: str
    title: str
    venue: str
    starts_at: str | None = None


class SeatOut(BaseModel):
    seat_sk: str
    zone: str
    label: str
    price_npr: int
    status: Literal["AVAILABLE", "LOCKED", "SOLD"]
    held_by_me: bool = False
    hold_expires_at: int | None = None


@router.get("/{match_id}", response_model=MatchOut)
async def get_match(
    match_id: str = Path(min_length=1, max_length=64),
    repo: DynamoSeatRepository = Depends(get_dynamo_seat_repo),
) -> MatchOut:
    match = await run_in_threadpool(repo.get_match, match_id)
    if match is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=f"Match '{match_id}' not found."
        )
    return MatchOut(**match)


@router.get("/{match_id}/seats", response_model=list[SeatOut])
async def list_match_seats(
    match_id: str = Path(min_length=1, max_length=64),
    user_id: str = Depends(get_current_user_id),
    repo: DynamoSeatRepository = Depends(get_dynamo_seat_repo),
) -> list[SeatOut]:
    seats = await run_in_threadpool(repo.list_seats_by_match, match_id)
    if not seats:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No seat inventory found for match '{match_id}'.",
        )
    # Never leak other fans' user ids: expose only whether the hold is mine.
    return [
        SeatOut(
            seat_sk=s["seat_sk"],
            zone=s["zone"],
            label=s["label"],
            price_npr=s["price_npr"],
            status=s["status"],
            held_by_me=s["status"] == "LOCKED" and s.get("locked_by") == user_id,
            hold_expires_at=s.get("hold_expires_at") if s.get("locked_by") == user_id else None,
        )
        for s in seats
    ]
