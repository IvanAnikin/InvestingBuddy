"""ADR-122: a database connection whose peer vanished must fail in seconds, not 16 minutes.

2026-11-25 and 2026-11-28: right after a deploy the job worker's claim query sat on a dead
socket for ~16 minutes ("could not receive data from server: Connection timed out"), and
every new discovery run stayed ``pending``.
"""

from __future__ import annotations

import os
import socket
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.db.session import DB_SOCKET_LIMITS, connect_args_for, engine

API = Path(__file__).resolve().parents[1]
PG_URL = os.environ.get("V3_TEST_POSTGRES_URL")


def test_a_psycopg_url_gets_every_limit() -> None:
    args = connect_args_for("postgresql+psycopg://u:p@h/db?sslmode=require")
    assert args == DB_SOCKET_LIMITS
    assert args["tcp_user_timeout"] == 30_000  # milliseconds


def test_a_value_in_the_url_wins() -> None:
    args = connect_args_for("postgresql+psycopg://u:p@h/db?connect_timeout=3")
    assert "connect_timeout" not in args and args["keepalives"] == 1


@pytest.mark.parametrize("url", ["sqlite+aiosqlite:///:memory:",
                                 "postgresql+asyncpg://u:p@h/db"])
def test_another_driver_gets_none(url: str) -> None:
    assert connect_args_for(url) == {}


def test_the_application_engine_checks_pooled_connections() -> None:
    assert engine.pool._pre_ping is True


def test_migrations_use_the_same_limits() -> None:
    assert "connect_args=connect_args_for(settings.database_url)" in (
        API / "alembic" / "env.py").read_text()


@pytest.mark.skipif(not PG_URL, reason="needs V3_TEST_POSTGRES_URL")
async def test_the_limits_are_on_the_real_socket() -> None:
    assert PG_URL
    db = create_async_engine(PG_URL, connect_args=connect_args_for(PG_URL))
    try:
        async with db.connect() as conn:
            assert (await conn.execute(text("select 1"))).scalar() == 1
            raw = (await conn.get_raw_connection()).driver_connection
            assert raw is not None
            sock = socket.socket(fileno=os.dup(raw.fileno()))
            with sock:
                assert sock.getsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE) != 0
                if hasattr(socket, "TCP_KEEPIDLE"):
                    assert sock.getsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPIDLE) == 30
                    assert sock.getsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPCNT) == 3
                if hasattr(socket, "TCP_USER_TIMEOUT"):
                    assert sock.getsockopt(
                        socket.IPPROTO_TCP, socket.TCP_USER_TIMEOUT) == 30_000
    finally:
        await db.dispose()
