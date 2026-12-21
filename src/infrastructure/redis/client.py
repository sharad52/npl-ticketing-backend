# src/infrastructure/redis/client.py
from typing import cast

import redis.asyncio as aioredis

from src.core.config import settings


def create_redis_client() -> aioredis.Redis:
    return cast(aioredis.Redis, aioredis.from_url(settings.redis_url, decode_responses=False))
