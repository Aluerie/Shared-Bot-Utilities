# Copyright (C) 2020-present, Irene Adler 💜 (@Aluerie).
# Licensed under MPL-2.0, see the LICENSE file for details.
"""Typed and validated data where it enters a bot: database rows and HTTP API responses.

Declare the shape as a dataclass with `@db_row` or `@api_model`, then read the data through the helpers here
(or the same-named methods of `shared.concepts.db.Pool` and its connections):
the type checker infers the type from the call, and pydantic checks at runtime that the data really has that shape.

```py
@db_row
class TagRow:
    tag_name: str
    tag_content: str


rows = await bot.pool.fetch_as(TagRow, "SELECT tag_name, tag_content FROM tags")  # list[TagRow]
```

Both decorators make a frozen, slotted pydantic dataclass in strict mode: values are checked, never converted,
so `"1"` for an `int` field or `None` for a `str` field raises `pydantic.ValidationError` instead of slipping through.
They differ in how they treat keys that the class doesn't declare:

* `db_row` forbids them: a query returning other columns than the class declares fails loudly,
  so a migration that changes a table can't quietly break a query's row type.
* `api_model` ignores them: APIs add fields all the time, and that shouldn't break the bot.

Why pydantic's dataclass and not the standard one: in strict mode pydantic accepts only an instance of a standard
dataclass, never a dict, so a standard dataclass can't be validated from a database row in strict mode.
"""

from __future__ import annotations

import dataclasses
import functools
from typing import TYPE_CHECKING, Any, cast, dataclass_transform

import pydantic
from pydantic import ConfigDict, TypeAdapter

if TYPE_CHECKING:
    from collections.abc import Callable

    import asyncpg
    from asyncpg.pool import PoolConnectionProxy

    type Executor = asyncpg.Pool[Any] | asyncpg.Connection[Any] | PoolConnectionProxy[Any]
    """What queries run on: the pool, or a connection acquired from it (e.g. for a transaction)."""

__all__ = ("api_model", "db_row", "fetch_as", "fetchcol_as", "fetchrow_as", "fetchval_as", "parse_json")

DB_ROW_CONFIG = ConfigDict(strict=True, extra="forbid")
# `validate_by_name` too: an aliased field can also be passed by its own name, which is what type checkers expect
API_MODEL_CONFIG = ConfigDict(strict=True, extra="ignore", validate_by_name=True, validate_by_alias=True)
SCALAR_CONFIG = ConfigDict(strict=True)


@dataclass_transform(frozen_default=True, field_specifiers=(pydantic.Field, dataclasses.field))
def db_row[T: type](cls: T) -> T:
    """Make a class the validated shape of a database row: strict, and no columns that the class doesn't declare.

    Read rows into it with `fetch_as` and `fetchrow_as`.
    """
    return cast("T", pydantic.dataclasses.dataclass(cls, slots=True, frozen=True, config=DB_ROW_CONFIG))


@dataclass_transform(frozen_default=True, field_specifiers=(pydantic.Field, dataclasses.field))
def api_model[T: type](cls: T) -> T:
    """Make a class the validated shape of an API response: strict, and keys it doesn't declare are ignored.

    Parse responses into it with `parse_json`. For fields whose JSON key isn't a good Python name, use an alias:
    `emote_id: Annotated[str, Field(alias="id")]`.
    """
    return cast("T", pydantic.dataclasses.dataclass(cls, slots=True, frozen=True, config=API_MODEL_CONFIG))


async def fetch_as[T](executor: Executor, model: Callable[..., T], query: str, *args: object) -> list[T]:
    """Run a query and validate every row it returns into ``model``, a `db_row` class.

    A row that doesn't match the model (a missing, extra or differently typed column) raises
    `pydantic.ValidationError`.
    """
    return [model(**row) for row in await executor.fetch(query, *args)]


async def fetchrow_as[T](executor: Executor, model: Callable[..., T], query: str, *args: object) -> T | None:
    """Run a query and validate its first row into ``model``, a `db_row` class; `None` if it returned no rows.

    A row that doesn't match the model (a missing, extra or differently typed column) raises
    `pydantic.ValidationError`.
    """
    row = await executor.fetchrow(query, *args)
    return None if row is None else model(**row)


@functools.cache
def _scalar_adapter(tp: type) -> TypeAdapter[Any]:
    return TypeAdapter(tp, config=SCALAR_CONFIG)


async def fetchcol_as[T](executor: Executor, tp: type[T], query: str, *args: object, column: int = 0) -> list[T]:
    """Run a query and validate one value of every row it returns as ``tp``, a plain type such as `int` or `str`.

    For queries that select a single column, where a `db_row` class would be overkill.
    A value that isn't a ``tp``, NULL included, raises `pydantic.ValidationError`.
    """
    adapter = _scalar_adapter(tp)
    return [adapter.validate_python(row[column]) for row in await executor.fetch(query, *args)]


async def fetchval_as[T](executor: Executor, tp: type[T], query: str, *args: object, column: int = 0) -> T | None:
    """Run a query and validate one value of its first row as ``tp``, a plain type such as `int` or `str`.

    Returns `None` if the query returned no rows or the value is NULL.
    A value that isn't a ``tp`` raises `pydantic.ValidationError`.
    """
    value = await executor.fetchval(query, *args, column=column)
    return None if value is None else _scalar_adapter(tp).validate_python(value)


@functools.cache
def _json_adapter(tp: type) -> TypeAdapter[Any]:
    return TypeAdapter(tp)


def parse_json[T](tp: type[T], data: str | bytes) -> T:
    """Parse and validate JSON, e.g. an HTTP response's body, as ``tp``: an `api_model` class or a ``list`` of them.

    Pass the raw body (`await resp.read()`): validating straight from JSON is faster than `resp.json()` and then
    validating, and only JSON input gets strict mode's conversions, such as ISO 8601 strings into `datetime`.
    Data that isn't valid JSON or doesn't match ``tp`` raises `pydantic.ValidationError`.
    """
    return _json_adapter(tp).validate_json(data)
