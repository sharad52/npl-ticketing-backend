from httpx import AsyncClient

from tests.conftest import STRONG_PASSWORD, register_and_login

REGISTER = "/api/v1/auth/register"
LOGIN = "/api/v1/auth/login"


async def test_register_returns_profile_without_password(client: AsyncClient) -> None:
    res = await client.post(
        REGISTER,
        json={"email": "Asha@Example.com", "full_name": "Asha Rai", "password": STRONG_PASSWORD},
    )
    assert res.status_code == 201
    body = res.json()
    assert body["email"] == "asha@example.com"
    assert body["full_name"] == "Asha Rai"
    assert "hashed_password" not in body


async def test_duplicate_email_is_conflict_case_insensitive(client: AsyncClient) -> None:
    payload = {"email": "dup@example.com", "full_name": "Dup", "password": STRONG_PASSWORD}
    assert (await client.post(REGISTER, json=payload)).status_code == 201
    res = await client.post(REGISTER, json={**payload, "email": "DUP@example.com"})
    assert res.status_code == 409


async def test_weak_password_is_rejected_with_reason(client: AsyncClient) -> None:
    res = await client.post(
        REGISTER, json={"email": "w@example.com", "full_name": "Weak", "password": "password1"}
    )
    assert res.status_code == 422
    assert "uppercase" in res.json()["detail"]


async def test_login_wrong_password_and_unknown_email_look_identical(
    client: AsyncClient,
) -> None:
    await register_and_login(client)
    wrong = await client.post(LOGIN, json={"email": "fan@example.com", "password": "Nope#1234"})
    unknown = await client.post(LOGIN, json={"email": "ghost@example.com", "password": "Nope#1234"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


async def test_me_and_refresh_flow(client: AsyncClient) -> None:
    headers = await register_and_login(client)
    me = await client.get("/api/v1/auth/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["email"] == "fan@example.com"

    login = await client.post(LOGIN, json={"email": "fan@example.com", "password": STRONG_PASSWORD})
    refresh_token = login.json()["refresh_token"]
    res = await client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_token})
    assert res.status_code == 200
    assert res.json()["access_token"]


async def test_access_token_cannot_be_used_as_refresh_token(client: AsyncClient) -> None:
    headers = await register_and_login(client)
    access = headers["Authorization"].removeprefix("Bearer ")
    res = await client.post("/api/v1/auth/refresh", json={"refresh_token": access})
    assert res.status_code == 401


async def test_protected_route_requires_token(client: AsyncClient) -> None:
    res = await client.get("/api/v1/auth/me")
    assert res.status_code == 401
    assert res.headers.get("www-authenticate") == "Bearer"
