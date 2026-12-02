"""Limits on password and code guessing at login.

Failures are counted per client address and per email, in Postgres: the counts survive a rollout
and hold across replicas. The email count also covers emails without an account, so a refusal
does not reveal whether one exists.

An attempt is recorded and committed before the password is checked, and deleted when it turns
out fine. Counting only finished failures would let a burst of parallel requests all pass first.
A refused attempt is not kept: hammering neither extends the wait nor fills the table.

Trade-off: someone who knows an email can use up its limit and keep its owner from logging in for
a while. Open sessions are not affected; to unlock at once, delete the email's login_attempts.
"""

import ipaddress
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from duit.auth.models import LoginAttempt

WINDOW = timedelta(hours=1)
MAX_PER_CLIENT = 10
MAX_PER_EMAIL = 20  # over all addresses: few guesses even for a botnet that knows the password


def client_key(host: str | None) -> str:
    """The address to count by. IPv6: the /64, because one customer owns all of it."""
    if host is None:
        return "unknown"
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return host
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped is not None:
            return str(address.ipv4_mapped)
        return str(ipaddress.ip_network((address, 64), strict=False))
    return str(address)


async def begin(db: AsyncSession, email: str, client: str) -> LoginAttempt | None:
    """Record an attempt, or None if this client or email has used up its limit."""
    attempt = LoginAttempt(email=email, client=client)
    db.add(attempt)
    await db.commit()  # visible to parallel attempts before any of them counts
    recent = LoginAttempt.created_at > datetime.now(UTC) - WINDOW
    for column, value, limit in (
        (LoginAttempt.client, client, MAX_PER_CLIENT),
        (LoginAttempt.email, email, MAX_PER_EMAIL),
    ):
        count = await db.scalar(
            select(func.count()).select_from(LoginAttempt).where(column == value, recent)
        )
        if (count or 0) > limit:
            await forget(db, attempt)
            return None
    return attempt


async def forget(db: AsyncSession, attempt: LoginAttempt) -> None:
    """The attempt was not a wrong guess: do not count it."""
    await db.delete(attempt)
    await db.commit()


async def clear(db: AsyncSession, attempt: LoginAttempt) -> None:
    """A successful login: forget this client's earlier mistakes with this email (no commit)."""
    await db.execute(
        delete(LoginAttempt).where(
            LoginAttempt.email == attempt.email, LoginAttempt.client == attempt.client
        )
    )


async def purge_old(db: AsyncSession, now: datetime | None = None) -> int:
    """Delete attempts that no longer count (the hourly job calls this)."""
    now = now or datetime.now(UTC)
    purged = await db.scalars(
        delete(LoginAttempt)
        .where(LoginAttempt.created_at <= now - WINDOW)
        .returning(LoginAttempt.id)
    )
    return len(purged.all())
