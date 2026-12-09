# Copyright (C) 2020-present, Irene Adler 💜 (@Aluerie).
# Licensed under MPL-2.0, see the LICENSE file for details.
"""Integration tests for ``concepts.db``'s pool against a real PostgreSQL.

They run only when the ``SHARED_TEST_POSTGRES`` environment variable holds a connection string.
Each test works in its own throwaway schema, which is dropped afterwards.
"""

import datetime as dt
import os
import secrets
import uuid
from typing import TYPE_CHECKING, Any

import asyncpg
import pydantic
import pytest

from shared.concepts.db import Connection, Pool, create_pool
from shared.models import db_row

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

DSN = os.environ.get("SHARED_TEST_POSTGRES")
pytestmark = pytest.mark.skipif(DSN is None, reason="SHARED_TEST_POSTGRES is not set")


@db_row
class ItemRow:
    item_id: uuid.UUID
    name: str
    note: str | None
    created_at: dt.datetime
    data: dict[str, Any]


@pytest.fixture
async def pool() -> AsyncIterator[Pool]:
    assert DSN is not None
    schema = f"db_test_{secrets.token_hex(4)}"
    admin = await asyncpg.connect(DSN)
    await admin.execute(f"CREATE SCHEMA {schema}")
    test_pool = await create_pool(DSN, schema, application_name="shared-tests")
    try:
        await test_pool.execute("""
            CREATE TABLE items (
                item_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                name TEXT NOT NULL,
                note TEXT,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                data JSONB NOT NULL DEFAULT '{}'
            );
            INSERT INTO items (name, note, data) VALUES ('a', NULL, '{"x": 1}'), ('b', 'hi', '{}');
        """)
        yield test_pool
    finally:
        await test_pool.close()
        await admin.execute(f"DROP SCHEMA {schema} CASCADE")
        await admin.close()


async def test_pool_class(pool: Pool) -> None:
    assert type(pool) is Pool
    async with pool.acquire() as connection:
        assert isinstance(connection, Connection)


async def test_fetch_as_real_records(pool: Pool) -> None:
    rows = await pool.fetch_as(ItemRow, "SELECT * FROM items ORDER BY name")
    assert [(row.name, row.note, row.data) for row in rows] == [("a", None, {"x": 1}), ("b", "hi", {})]
    assert isinstance(rows[0].item_id, uuid.UUID)
    assert rows[0].created_at.tzinfo is not None


async def test_other_methods(pool: Pool) -> None:
    row = await pool.fetchrow_as(ItemRow, "SELECT * FROM items WHERE name = $1", "b")
    assert row is not None
    assert row.note == "hi"
    assert await pool.fetchrow_as(ItemRow, "SELECT * FROM items WHERE name = $1", "zzz") is None
    assert await pool.fetchcol_as(str, "SELECT name FROM items ORDER BY name") == ["a", "b"]
    assert await pool.fetchval_as(int, "SELECT count(*) FROM items") == 2


async def test_rejects_drift(pool: Pool) -> None:
    with pytest.raises(pydantic.ValidationError):
        await pool.fetch_as(ItemRow, "SELECT *, 1 AS extra FROM items")
    with pytest.raises(pydantic.ValidationError):
        await pool.fetchcol_as(str, "SELECT note FROM items")  # a NULL


async def test_methods_on_acquired_connection(pool: Pool) -> None:
    async with pool.acquire() as connection, connection.transaction():
        await connection.execute("INSERT INTO items (name) VALUES ('c')")
        assert await connection.fetchcol_as(str, "SELECT name FROM items ORDER BY name") == ["a", "b", "c"]
