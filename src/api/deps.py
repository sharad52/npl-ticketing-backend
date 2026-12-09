from fastapi import Depends, HTTPException, status, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
import redis.asyncio as aioredis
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
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing bearer token."
        )
    try:
        return decode_token(creds.credentials, expected_type="access")
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc


def get_redis_client(request: Request) -> aioredis.Redis:
    return request.app.state.redis


def get_booking_service(
    request: Request,
    db: AsyncSession = Depends(get_db_session),
    redis_client: aioredis.Redis = Depends(get_redis_client),
) -> BookingService:
    arq_pool = getattr(request.app.state, "arq_pool", None)
    return BookingService(db=db, redis_client=redis_client, dynamo_repo=DynamoSeatRepository(), arq_pool=arq_pool)
