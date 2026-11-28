from collections.abc import AsyncGenerator
from typing import Any

from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings

#: ADR-122. A connection whose peer vanished (a container swap, a dropped NAT entry) is
#: only noticed when the kernel gives up retransmitting — about 16 minutes by default on
#: Linux. Twice (2026-11-25, 2026-11-28) the job worker's first claim after a deploy hung
#: that long and every new run sat in ``pending``. ``pool_pre_ping`` alone would hang too:
#: its ping goes down the same dead socket. These are libpq's own socket limits:
#:
#: * ``tcp_user_timeout`` (ms) — sent data nobody acknowledges fails the connection
#:   (Linux; ignored where the platform has no such option);
#: * keepalives — an idle or waiting connection whose peer is gone fails. A query that
#:   legitimately runs for minutes is unaffected: the server's kernel answers the probes;
#: * ``connect_timeout`` (s) — a new connection that cannot be made fails.
DB_SOCKET_LIMITS: dict[str, int] = {
    "connect_timeout": 10,
    "keepalives": 1,
    "keepalives_idle": 30,
    "keepalives_interval": 10,
    "keepalives_count": 3,
    "tcp_user_timeout": 30_000,
}


def connect_args_for(database_url: str) -> dict[str, Any]:
    """The socket limits for a psycopg URL ({} otherwise). A value in the URL wins."""
    url = make_url(database_url)
    if url.get_backend_name() != "postgresql" or url.get_driver_name() != "psycopg":
        return {}
    return {k: v for k, v in DB_SOCKET_LIMITS.items() if k not in url.query}


engine = create_async_engine(
    settings.database_url,
    echo=settings.debug,
    # A pooled connection that died while idle is replaced instead of failing the
    # request that picked it up; bounded by the socket limits above.
    pool_pre_ping=True,
    connect_args=connect_args_for(settings.database_url),
)
async_session_factory = async_sessionmaker(engine, expire_on_commit=False)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with async_session_factory() as session:
        yield session
