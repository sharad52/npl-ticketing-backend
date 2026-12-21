from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from src.application.booking_service import BookingService
from tests.conftest import MATCH_ID, FakeRedis, FakeSeatRepo, register_and_login

VIP_1 = "ZONE#VIP#ROW#A#SEAT#01"
VIP_2 = "ZONE#VIP#ROW#A#SEAT#02"


def confirm_body(seat_sk: str = VIP_1, amount: int = 3500) -> dict[str, Any]:
    return {
        "match_id": MATCH_ID,
        "seat_sk": seat_sk,
        "amount_npr": amount,
        "payment_provider": "ESEWA_MOCK",
        "payment_reference": "MOCK-ESEWA-123456",
    }


async def lock(client: AsyncClient, headers: dict[str, str], seat_sk: str = VIP_1) -> Any:
    return await client.post(
        "/api/v1/bookings/lock", json={"match_id": MATCH_ID, "seat_sk": seat_sk}, headers=headers
    )


async def test_match_metadata_is_public(client: AsyncClient) -> None:
    res = await client.get(f"/api/v1/matches/{MATCH_ID}")
    assert res.status_code == 200
    assert res.json()["title"] == "Test XI vs Demo XI"
    assert (await client.get("/api/v1/matches/UNKNOWN")).status_code == 404


async def test_seat_list_marks_my_hold_without_leaking_holder(client: AsyncClient) -> None:
    me = await register_and_login(client)
    other = await register_and_login(client, email="other@example.com")
    assert (await lock(client, me)).status_code == 200

    mine = (await client.get(f"/api/v1/matches/{MATCH_ID}/seats", headers=me)).json()
    theirs = (await client.get(f"/api/v1/matches/{MATCH_ID}/seats", headers=other)).json()

    seat_mine = next(s for s in mine if s["seat_sk"] == VIP_1)
    seat_theirs = next(s for s in theirs if s["seat_sk"] == VIP_1)
    assert seat_mine["held_by_me"] is True and seat_mine["hold_expires_at"]
    assert seat_theirs["held_by_me"] is False and seat_theirs["hold_expires_at"] is None
    assert seat_theirs["status"] == "LOCKED"
    assert "locked_by" not in seat_theirs


async def test_lock_conflicts_for_second_fan(client: AsyncClient) -> None:
    first = await register_and_login(client)
    second = await register_and_login(client, email="second@example.com")
    assert (await lock(client, first)).status_code == 200
    res = await lock(client, second)
    assert res.status_code == 409


async def test_relocking_own_seat_extends_hold(client: AsyncClient) -> None:
    headers = await register_and_login(client)
    assert (await lock(client, headers)).status_code == 200
    assert (await lock(client, headers)).status_code == 200


async def test_new_hold_releases_previous_one(client: AsyncClient, seat_repo: FakeSeatRepo) -> None:
    headers = await register_and_login(client)
    await lock(client, headers, VIP_1)
    res = await lock(client, headers, VIP_2)
    assert res.json()["released_seat_sk"] == VIP_1
    assert seat_repo.seats[VIP_1]["status"] == "AVAILABLE"
    assert seat_repo.seats[VIP_2]["status"] == "LOCKED"


async def test_unknown_seat_is_404(client: AsyncClient) -> None:
    headers = await register_and_login(client)
    res = await lock(client, headers, "ZONE#NOPE#ROW#Z#SEAT#99")
    assert res.status_code == 404


async def test_release_returns_seat_to_pool(client: AsyncClient, seat_repo: FakeSeatRepo) -> None:
    headers = await register_and_login(client)
    await lock(client, headers)
    res = await client.post(
        "/api/v1/bookings/release", json={"match_id": MATCH_ID, "seat_sk": VIP_1}, headers=headers
    )
    assert res.json()["status"] == "RELEASED"
    assert seat_repo.seats[VIP_1]["status"] == "AVAILABLE"


async def test_client_cannot_choose_the_price(client: AsyncClient, seat_repo: FakeSeatRepo) -> None:
    headers = await register_and_login(client)
    await lock(client, headers)
    res = await client.post(
        "/api/v1/bookings/confirm",
        json=confirm_body(amount=1),
        headers={**headers, "X-Idempotency-Key": "key-cheap-0001"},
    )
    assert res.status_code == 409
    assert seat_repo.seats[VIP_1]["status"] == "LOCKED"


async def test_confirm_is_idempotent_and_listed(
    client: AsyncClient, seat_repo: FakeSeatRepo
) -> None:
    headers = await register_and_login(client)
    await lock(client, headers)
    idem = {**headers, "X-Idempotency-Key": "key-first-0001"}

    first = await client.post("/api/v1/bookings/confirm", json=confirm_body(), headers=idem)
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["status"] == "CONFIRMED"
    assert len(body["qr_signature"]) == 64
    assert body["seat_label"] == "VIP A-1"
    assert seat_repo.seats[VIP_1]["status"] == "SOLD"

    replay = await client.post("/api/v1/bookings/confirm", json=confirm_body(), headers=idem)
    assert replay.status_code == 200
    assert replay.json()["status"] == "ALREADY_PROCESSED"
    assert replay.json()["booking_id"] == body["booking_id"]
    assert replay.json()["qr_signature"] == body["qr_signature"]

    mine = (await client.get("/api/v1/bookings/me", headers=headers)).json()
    assert [b["booking_id"] for b in mine] == [body["booking_id"]]
    assert mine[0]["payment_provider"] == "ESEWA_MOCK"


async def test_confirm_without_hold_is_conflict(client: AsyncClient) -> None:
    headers = await register_and_login(client)
    res = await client.post(
        "/api/v1/bookings/confirm",
        json=confirm_body(),
        headers={**headers, "X-Idempotency-Key": "key-nohold-01"},
    )
    assert res.status_code == 409


async def test_confirm_requires_idempotency_key(client: AsyncClient) -> None:
    headers = await register_and_login(client)
    res = await client.post("/api/v1/bookings/confirm", json=confirm_body(), headers=headers)
    assert res.status_code == 422


async def test_failed_commit_reverts_sale_and_frees_idempotency_key(
    db_session: AsyncSession, fake_redis: FakeRedis, seat_repo: FakeSeatRepo
) -> None:
    user_id = "6f1f7a52-6a2a-4b8a-9a55-0b8a1a1b2c3d"
    service = BookingService(db=db_session, redis_client=fake_redis, dynamo_repo=seat_repo)  # type: ignore[arg-type]
    await service.lock_seat(user_id, MATCH_ID, VIP_1)

    async def boom() -> None:
        raise RuntimeError("db down")

    db_session.commit = boom  # type: ignore[method-assign]
    with pytest.raises(RuntimeError):
        await service.confirm_booking(user_id, MATCH_ID, VIP_1, 3500, "key-boom-0001")  # type: ignore[arg-type]

    assert seat_repo.seats[VIP_1]["status"] == "LOCKED"
    assert seat_repo.seats[VIP_1]["locked_by"] == user_id
    assert not any(k.startswith("idem:") for k in fake_redis.store)
