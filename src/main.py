# src/main.py
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import redis.asyncio as aioredis
from arq import create_pool
from arq.connections import ArqRedis, RedisSettings
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from src.api.v1 import auth, bookings, matches
from src.core.config import settings
from src.core.observability import configure_logging

logger = logging.getLogger("npl.api")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    configure_logging(settings.log_level)
    redis_client = aioredis.from_url(settings.redis_url, decode_responses=False)
    arq_pool: ArqRedis | None
    try:
        arq_pool = await create_pool(RedisSettings.from_dsn(settings.redis_url))
    except Exception:
        logger.warning("ARQ pool unavailable; ticket-pass jobs will rely on the outbox sweep")
        arq_pool = None
    app.state.redis = redis_client
    app.state.arq_pool = arq_pool
    try:
        yield
    finally:
        if arq_pool is not None:
            await arq_pool.aclose()
        await redis_client.aclose()


app = FastAPI(title=settings.app_name, version="1.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=False,  # bearer tokens, no cookies
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Idempotency-Key"],
)
app.include_router(auth.router, prefix="/api/v1")
app.include_router(bookings.router, prefix="/api/v1")
app.include_router(matches.router, prefix="/api/v1")


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
