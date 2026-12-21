# src/api/middleware/idempotency.py
from fastapi import Request, status
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

IDEMPOTENCY_METHODS = {"POST", "PUT", "PATCH"}


class IdempotencyHeaderMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if request.method in IDEMPOTENCY_METHODS and request.url.path.endswith("/confirm"):
            key = request.headers.get("X-Idempotency-Key", "").strip()
            if len(key) < 8:
                return JSONResponse(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    content={"detail": "X-Idempotency-Key header must be at least 8 characters."},
                )
        return await call_next(request)
