# src/workers/arq/tasks.py
from typing import Any


async def dispatch_ticket_pass(
    ctx: dict[str, Any], booking_id: str, user_id: str
) -> str:
    logger = ctx.get("logger")
    if logger:
        logger.info(
            "Sending NPL ticket pass for booking=%s user=%s", booking_id, user_id
        )
    return f"sent:{booking_id}"
