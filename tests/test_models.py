# Copyright (C) 2020-present, Irene Adler 💜 (@Aluerie).
# Licensed under MPL-2.0, see the LICENSE file for details.
"""Tests for ``models``: validated database rows and API responses."""

import dataclasses
import datetime as dt
from collections.abc import Mapping
from typing import TYPE_CHECKING, Annotated, Any, override

import pydantic
import pytest
from pydantic import Field

from shared.concepts.db import TypedQueries
from shared.models import api_model, db_row, parse_json

if TYPE_CHECKING:
    from collections.abc import Iterator

NOW = dt.datetime(2026, 1, 1, tzinfo=dt.UTC)


@db_row
class Row:
    id: int
    name: str | None
    at: dt.datetime


@api_model
class Emote:
    emote_id: Annotated[str, Field(alias="id")]
    created_at: Annotated[dt.datetime, Field(alias="createdAt")]


@api_model
class EmoteSet:
    emotes: list[Emote]


class Record(Mapping[str, Any]):
    """Like `asyncpg.Record`, a mapping that can also be indexed by column position."""

    def __init__(self, data: dict[str, Any]) -> None:
        self.data = data

    @override
    def __getitem__(self, key: str | int) -> Any:
        return list(self.data.values())[key] if isinstance(key, int) else self.data[key]

    @override
    def __iter__(self) -> Iterator[str]:
        return iter(self.data)

    @override
    def __len__(self) -> int:
        return len(self.data)


class FakePool(TypedQueries):
    """Answers every query with the given rows, like asyncpg does (dicts stand in for records)."""

    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self.rows = rows

    async def fetch(self, query: str, *args: object) -> list[Record]:
        return [Record(row) for row in self.rows]

    async def fetchrow(self, query: str, *args: object) -> dict[str, Any] | None:
        return self.rows[0] if self.rows else None

    async def fetchval(self, query: str, *args: object, column: int = 0) -> Any:
        return list(self.rows[0].values())[column] if self.rows else None


def pool(*rows: dict[str, Any]) -> FakePool:
    return FakePool(list(rows))


def test_db_row_is_a_frozen_slotted_dataclass() -> None:
    row = Row(id=1, name=None, at=NOW)
    with pytest.raises(dataclasses.FrozenInstanceError):
        row.id = 2  # ty: ignore[invalid-assignment]
    assert not hasattr(row, "__dict__")
    assert dataclasses.is_dataclass(row)


async def test_fetch_as() -> None:
    rows = await pool({"id": 1, "name": "a", "at": NOW}, {"id": 2, "name": None, "at": NOW}).fetch_as(Row, "")
    assert rows == [Row(id=1, name="a", at=NOW), Row(id=2, name=None, at=NOW)]


@pytest.mark.parametrize(
    "row",
    [
        pytest.param({"id": "1", "name": "a", "at": NOW}, id="no conversions"),
        pytest.param({"id": 1, "at": NOW}, id="missing column"),
        pytest.param({"id": 1, "name": "a", "at": NOW, "extra": 2}, id="extra column"),
        pytest.param({"id": 1, "name": "a", "at": "2026-01-01T00:00:00Z"}, id="no str to datetime"),
    ],
)
async def test_fetch_as_rejects(row: dict[str, Any]) -> None:
    with pytest.raises(pydantic.ValidationError):
        await pool(row).fetch_as(Row, "")


async def test_fetchrow_as() -> None:
    assert await pool({"id": 1, "name": "a", "at": NOW}).fetchrow_as(Row, "") == Row(id=1, name="a", at=NOW)
    assert await pool().fetchrow_as(Row, "") is None


async def test_fetchval_as() -> None:
    assert await pool({"count": 3}).fetchval_as(int, "") == 3
    assert await pool({"name": None}).fetchval_as(str, "") is None
    assert await pool().fetchval_as(str, "") is None
    with pytest.raises(pydantic.ValidationError):
        await pool({"count": "3"}).fetchval_as(int, "")


async def test_fetchcol_as() -> None:
    assert await pool({"name": "a"}, {"name": "b"}).fetchcol_as(str, "") == ["a", "b"]
    assert await pool().fetchcol_as(str, "") == []
    with pytest.raises(pydantic.ValidationError):
        await pool({"name": "a"}, {"name": None}).fetchcol_as(str, "")


def test_parse_json() -> None:
    body = b'{"emotes": [{"id": "x", "createdAt": "2026-01-01T00:00:00Z", "unknown": 1}], "unknown": 2}'
    assert parse_json(EmoteSet, body) == EmoteSet(emotes=[Emote(emote_id="x", created_at=NOW)])
    assert parse_json(list[Emote], b"[]") == []
    with pytest.raises(pydantic.ValidationError):
        parse_json(EmoteSet, b'{"emotes": [{"id": 1, "createdAt": "2026-01-01T00:00:00Z"}]}')
