# src/workers/arq/cron.py
from typing import Any


async def sweep_pending_outbox(ctx: dict[str, Any]) -> int:
    logger = ctx.get("logger")
    if logger:
        logger.info("Running scheduled outbox reconciliation check")
    return 0
