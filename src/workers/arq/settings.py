# src/workers/arq/settings.py
import logging

from arq.connections import RedisSettings

from src.core.config import settings
from src.workers.arq.tasks import dispatch_ticket_pass

logger = logging.getLogger("npl.arq.worker")


async def startup(ctx: dict) -> None:
    ctx["logger"] = logger


class WorkerSettings:
    functions = [dispatch_ticket_pass]
    redis_settings = RedisSettings.from_dsn(settings.redis_url)
    max_jobs = 50
    job_timeout = 30
    max_tries = 3
    on_startup = startup
