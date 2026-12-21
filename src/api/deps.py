from functools import lru_cache
from typing import cast

import redis.asyncio as aioredis
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from src.application.booking_service import BookingService
from src.core.security import decode_token
from src.infrastructure.db.dynamodb import DynamoSeatRepository
from src.infrastructure.db.postgres import get_db_session

bearer_scheme = HTTPBearer(auto_error=False)


def get_current_user_id(
    creds: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> str:
    if creds is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing bearer token.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        return decode_token(creds.credentials, expected_type="access")
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


def get_redis_client(request: Request) -> aioredis.Redis:
    return cast(aioredis.Redis, request.app.state.redis)


@lru_cache(maxsize=1)
def get_dynamo_seat_repo() -> DynamoSeatRepository:
    """One boto3 resource per process: building it per request is slow."""
    return DynamoSeatRepository()


def get_booking_service(
    request: Request,
    db: AsyncSession = Depends(get_db_session),
    redis_client: aioredis.Redis = Depends(get_redis_client),
    dynamo_repo: DynamoSeatRepository = Depends(get_dynamo_seat_repo),
) -> BookingService:
    arq_pool = getattr(request.app.state, "arq_pool", None)
    return BookingService(
        db=db, redis_client=redis_client, dynamo_repo=dynamo_repo, arq_pool=arq_pool
    )
