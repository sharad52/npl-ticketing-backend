# tests/conftest.py
import time
from collections.abc import AsyncGenerator
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.api.deps import get_dynamo_seat_repo
from src.infrastructure.db.models import Base
from src.infrastructure.db.postgres import get_db_session
from src.main import app

MATCH_ID = "NPL-TEST"
STRONG_PASSWORD = "StrongPass#2026"


class FakeRedis:
    """In-memory async Redis double for isolated unit tests."""

    def __init__(self) -> None:
        self.store: dict[str, bytes] = {}

    async def get(self, key: str) -> bytes | None:
        return self.store.get(key)

    async def set(
        self,
        key: str,
        value: str | bytes,
        nx: bool = False,
        px: int | None = None,
        ex: int | None = None,
    ) -> bool:
        if nx and key in self.store:
            return False
        self.store[key] = value.encode() if isinstance(value, str) else value
        return True

    async def delete(self, key: str) -> int:
        return 1 if self.store.pop(key, None) is not None else 0

    async def aclose(self) -> None:
        self.store.clear()


class FakeSeatRepo:
    """Mirrors DynamoSeatRepository's conditional-write semantics in memory."""

    def __init__(self) -> None:
        self.match = {"match_id": MATCH_ID, "title": "Test XI vs Demo XI", "venue": "Test Ground"}
        self.seats: dict[str, dict[str, Any]] = {}
        for sk, zone, label, price in [
            ("ZONE#VIP#ROW#A#SEAT#01", "VIP Pavilion", "VIP A-1", 3500),
            ("ZONE#VIP#ROW#A#SEAT#02", "VIP Pavilion", "VIP A-2", 3500),
            ("ZONE#EAST#ROW#A#SEAT#01", "General East", "EAST A-1", 800),
        ]:
            self.seats[sk] = {
                "seat_sk": sk,
                "zone": zone,
                "label": label,
                "price_npr": price,
                "status": "AVAILABLE",
            }

    def get_match(self, match_id: str) -> dict[str, Any] | None:
        return self.match if match_id == MATCH_ID else None

    def get_seat(self, match_id: str, seat_sk: str) -> dict[str, Any] | None:
        return self.seats.get(seat_sk) if match_id == MATCH_ID else None

    def list_seats_by_match(self, match_id: str) -> list[dict[str, Any]]:
        if match_id != MATCH_ID:
            return []
        now = int(time.time())
        out = []
        for s in self.seats.values():
            expired = s["status"] == "LOCKED" and s.get("hold_expires_at", 0) <= now
            status = "AVAILABLE" if expired else s["status"]
            out.append(
                {
                    **s,
                    "status": status,
                    "locked_by": s.get("locked_by") if status == "LOCKED" else None,
                    "hold_expires_at": s.get("hold_expires_at") if status == "LOCKED" else None,
                }
            )
        return out

    def acquire_seat_hold(
        self, match_id: str, seat_sk: str, user_id: str, ttl_seconds: int = 300
    ) -> int | None:
        seat = self.get_seat(match_id, seat_sk)
        now = int(time.time())
        if seat is None:
            return None
        ok = (
            seat["status"] == "AVAILABLE"
            or (seat["status"] == "LOCKED" and seat.get("hold_expires_at", 0) < now)
            or (seat["status"] == "LOCKED" and seat.get("locked_by") == user_id)
        )
        if not ok:
            return None
        seat.update(status="LOCKED", locked_by=user_id, hold_expires_at=now + ttl_seconds)
        return int(seat["hold_expires_at"])

    def release_seat_hold(self, match_id: str, seat_sk: str, user_id: str) -> bool:
        seat = self.get_seat(match_id, seat_sk)
        if seat is None or seat["status"] != "LOCKED" or seat.get("locked_by") != user_id:
            return False
        seat["status"] = "AVAILABLE"
        seat.pop("locked_by", None)
        seat.pop("hold_expires_at", None)
        return True

    def mark_seat_sold(self, match_id: str, seat_sk: str, user_id: str) -> bool:
        seat = self.get_seat(match_id, seat_sk)
        if (
            seat is None
            or seat["status"] != "LOCKED"
            or seat.get("locked_by") != user_id
            or seat.get("hold_expires_at", 0) < int(time.time())
        ):
            return False
        seat.update(status="SOLD", sold_to=user_id)
        seat.pop("hold_expires_at", None)
        return True

    def revert_sale(
        self, match_id: str, seat_sk: str, user_id: str, ttl_seconds: int = 120
    ) -> None:
        seat = self.get_seat(match_id, seat_sk)
        if seat and seat["status"] == "SOLD" and seat.get("sold_to") == user_id:
            seat.update(status="LOCKED", hold_expires_at=int(time.time()) + ttl_seconds)
            seat.pop("sold_to", None)


@pytest.fixture
async def db_session() -> AsyncGenerator[AsyncSession, None]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with session_factory() as session:
        yield session
    await engine.dispose()


@pytest.fixture
def fake_redis() -> FakeRedis:
    return FakeRedis()


@pytest.fixture
def seat_repo() -> FakeSeatRepo:
    return FakeSeatRepo()


@pytest.fixture
async def client(
    db_session: AsyncSession, fake_redis: FakeRedis, seat_repo: FakeSeatRepo
) -> AsyncGenerator[AsyncClient, None]:
    async def override_get_db() -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    app.state.redis = fake_redis
    app.state.arq_pool = None
    app.dependency_overrides[get_db_session] = override_get_db
    app.dependency_overrides[get_dynamo_seat_repo] = lambda: seat_repo

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac

    app.dependency_overrides.clear()


async def register_and_login(
    client: AsyncClient, email: str = "fan@example.com", name: str = "Test Fan"
) -> dict[str, str]:
    """Returns Authorization headers for a freshly registered user."""
    res = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "full_name": name, "password": STRONG_PASSWORD},
    )
    assert res.status_code == 201, res.text
    res = await client.post(
        "/api/v1/auth/login", json={"email": email, "password": STRONG_PASSWORD}
    )
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}
