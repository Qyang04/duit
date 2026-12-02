"""Login limits: per client address and per email (duit.auth.throttle)."""

from datetime import UTC, datetime

import httpx2
import pytest
from pyotp.totp import TOTP
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession

from duit.auth.models import LoginAttempt
from duit.auth.throttle import MAX_PER_CLIENT, MAX_PER_EMAIL, WINDOW, client_key, purge_old
from duit.main_api import app

pytestmark = pytest.mark.anyio

EMAIL = "ana@example.com"
PASSWORD = "correct horse battery"
WRONG = "wrong horse battery"


async def attempt(
    client: httpx2.AsyncClient, password: str = WRONG, email: str = EMAIL, **extra: str
) -> int:
    body = {"email": email, "password": password, **extra}
    return (await client.post("/api/auth/login", json=body)).status_code


async def attempts_stored(conn: AsyncConnection) -> int | None:
    return await conn.scalar(select(func.count()).select_from(LoginAttempt))


def from_address(host: str) -> httpx2.AsyncClient:
    transport = httpx2.ASGITransport(app=app, client=(host, 1234))
    return httpx2.AsyncClient(transport=transport, base_url="https://testserver")


@pytest.fixture
async def account(client: httpx2.AsyncClient) -> httpx2.AsyncClient:
    creds = {"email": EMAIL, "password": PASSWORD}
    assert (await client.post("/api/auth/register", json=creds)).status_code == 201
    return client


async def test_a_client_is_refused_after_too_many_failures_even_with_the_right_password(
    account: httpx2.AsyncClient, conn: AsyncConnection
) -> None:
    for _ in range(MAX_PER_CLIENT):
        assert await attempt(account) == 401

    refused = await account.post("/api/auth/login", json={"email": EMAIL, "password": PASSWORD})

    assert refused.status_code == 429
    assert refused.headers["Retry-After"] == "3600"
    assert await attempts_stored(conn) == MAX_PER_CLIENT  # a refused attempt is not kept
    async with from_address("198.51.100.7") as elsewhere:
        assert await attempt(elsewhere, PASSWORD) == 200


async def test_changing_the_email_does_not_help_a_client(account: httpx2.AsyncClient) -> None:
    for n in range(MAX_PER_CLIENT):
        assert await attempt(account, email=f"nobody{n}@example.com") == 401

    assert await attempt(account, PASSWORD) == 429


@pytest.mark.parametrize("email", [EMAIL, "nobody@example.com"])
async def test_an_email_is_limited_over_all_addresses_whether_or_not_it_exists(
    account: httpx2.AsyncClient, email: str
) -> None:
    for n in range(MAX_PER_EMAIL):
        async with from_address(f"198.51.100.{n}") as bot:
            assert await attempt(bot, email=email.upper() if n % 2 else email) == 401

    assert await attempt(account, PASSWORD, email=email) == 429


async def test_a_success_clears_earlier_mistakes(
    account: httpx2.AsyncClient, conn: AsyncConnection
) -> None:
    for _ in range(MAX_PER_CLIENT - 1):
        await attempt(account)

    assert await attempt(account, PASSWORD) == 200
    assert await attempts_stored(conn) == 0


async def test_failures_stop_counting_after_the_window_and_are_purged(
    account: httpx2.AsyncClient, conn: AsyncConnection
) -> None:
    for _ in range(MAX_PER_CLIENT):
        await attempt(account)
    await conn.execute(update(LoginAttempt).values(created_at=datetime.now(UTC) - WINDOW))

    assert await attempt(account) == 401  # counted afresh
    async with AsyncSession(bind=conn, join_transaction_mode="create_savepoint") as db:
        assert await purge_old(db) == MAX_PER_CLIENT


async def test_wrong_codes_count_but_the_code_prompt_does_not(
    account: httpx2.AsyncClient, conn: AsyncConnection
) -> None:
    assert await attempt(account, PASSWORD) == 200
    secret = (await account.post("/api/auth/totp/setup")).json()["secret"]
    code = TOTP(secret).now()
    assert (await account.post("/api/auth/totp/confirm", json={"code": code})).status_code == 204

    for _ in range(MAX_PER_CLIENT + 1):  # right password, no code yet: not a failure
        assert await attempt(account, PASSWORD) == 401
    assert await attempts_stored(conn) == 0
    for _ in range(MAX_PER_CLIENT):  # the code used above is a replay, so it is wrong
        assert await attempt(account, PASSWORD, totp_code=code) == 401

    assert await attempt(account, PASSWORD, totp_code=code) == 429


@pytest.mark.parametrize(
    ("host", "key"),
    [
        ("198.51.100.7", "198.51.100.7"),
        ("::ffff:198.51.100.7", "198.51.100.7"),
        ("2001:db8:1:2:3:4:5:6", "2001:db8:1:2::/64"),
        ("testclient", "testclient"),
        (None, "unknown"),
    ],
)
def test_client_key(host: str | None, key: str) -> None:
    assert client_key(host) == key
