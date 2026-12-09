# Copyright (C) 2020-present, Irene Adler 💜 (@Aluerie).
# Licensed under MPL-2.0, see the LICENSE file for details.
"""Database."""

from __future__ import annotations

import functools
import sys
from typing import TYPE_CHECKING, Any, Protocol, cast, override

import asyncpg
import click
import orjson
from loguru import logger
from pydantic import ConfigDict, TypeAdapter

from . import migrations

if TYPE_CHECKING:
    from collections.abc import Callable, Generator
    from pathlib import Path

    from asyncpg.pool import PoolConnectionProxy

    type _Executor = asyncpg.Pool[Any] | asyncpg.Connection[Any] | PoolConnectionProxy[Any]

__all__ = ("Connection", "Pool", "TypedQueries", "create_pool", "try_create_pool")


@functools.cache
def _scalar_adapter(tp: type) -> TypeAdapter[Any]:
    return TypeAdapter(tp, config=ConfigDict(strict=True))


class TypedQueries:
    """Methods that read query results into validated types, for the pool and its connections.

    Rows go into `shared.models.db_row` classes, single values into plain types such as `int` or `str`.
    Validation is strict (see `shared.models`): data that doesn't match the type raises `pydantic.ValidationError`.
    """

    __slots__ = ()

    async def fetch_as[T](self, model: Callable[..., T], query: str, *args: object) -> list[T]:
        """Run a query and validate every row it returns into ``model``, a `db_row` class."""
        return [model(**row) for row in await cast("_Executor", self).fetch(query, *args)]

    async def fetchrow_as[T](self, model: Callable[..., T], query: str, *args: object) -> T | None:
        """Run a query and validate its first row into ``model``, a `db_row` class; `None` if it returned no rows."""
        row = await cast("_Executor", self).fetchrow(query, *args)
        return None if row is None else model(**row)

    async def fetchcol_as[T](self, tp: type[T], query: str, *args: object, column: int = 0) -> list[T]:
        """Run a query and validate one value of every row it returns as ``tp``, a plain type such as `int`.

        For queries that select a single column, where a `db_row` class would be overkill. NULL fails validation.
        """
        adapter = _scalar_adapter(tp)
        return [adapter.validate_python(row[column]) for row in await cast("_Executor", self).fetch(query, *args)]

    async def fetchval_as[T](self, tp: type[T], query: str, *args: object, column: int = 0) -> T | None:
        """Run a query and validate one value of its first row as ``tp``; `None` for no rows or NULL."""
        value = await cast("_Executor", self).fetchval(query, *args, column=column)
        return None if value is None else _scalar_adapter(tp).validate_python(value)


class Connection(TypedQueries, asyncpg.Connection):
    """A connection with the `TypedQueries` methods: `Pool.acquire` gives these."""

    __slots__ = ()


class _AcquireContext(Protocol):
    """What `Pool.acquire` returns, typed with our `Connection`.

    asyncpg wraps the connection in a proxy that forwards everything to it, so the `TypedQueries` methods work.
    """

    async def __aenter__(self) -> Connection: ...
    async def __aexit__(self, *exc: object) -> None: ...
    def __await__(self) -> Generator[Any, None, Connection]: ...


class Pool(TypedQueries, asyncpg.Pool):
    """The bots' connection pool: asyncpg's, with the `TypedQueries` methods.

    Its plain `fetch` and `fetchrow` return untyped `asyncpg.Record`s: prefer `fetch_as` and the others.
    Make it with `create_pool`.
    """

    __slots__ = ()

    if TYPE_CHECKING:

        @override
        def acquire(self, *, timeout: float | None = None) -> _AcquireContext: ...  # ty: ignore[invalid-method-override]


async def create_pool(
    postgres_url: str,
    search_path: str,
    *,
    application_name: str,
    migrations_dir: Path | None = None,
) -> Pool:
    """Create a database connection pool.

    Parameters
    ----------
    postgres_url: str
        Postgresql URL to use for connection.
    search_path: str
        Search path for `asyncpg.create_pool`'s server_settings.
    application_name: str
        Name the connections show in `pg_stat_activity`, so they can be told apart per bot.
    migrations_dir: Path | None
        The bot's folder of migration files. If given, the ones the database doesn't have yet are applied
        to the first schema of `search_path` before the pool is returned; if one fails, the pool is closed
        and the error raised.
    """

    async def init(con: asyncpg.Connection[asyncpg.Record]) -> None:
        def _encode_jsonb(value: Any) -> str:
            return orjson.dumps(value).decode("utf-8")

        def _decode_jsonb(value: str) -> Any:
            return orjson.loads(value)

        await con.set_type_codec(
            typename="jsonb",
            schema="pg_catalog",
            encoder=_encode_jsonb,
            decoder=_decode_jsonb,
            format="text",
        )

    # What `asyncpg.create_pool` does, but with our classes: it can't make a `Pool` subclass.
    # `Pool.__init__` has no defaults, so the values that aren't ours are `create_pool`'s defaults.
    pool = await Pool(
        postgres_url,
        connection_class=Connection,
        record_class=asyncpg.Record,
        init=init,
        # a bot runs a handful of queries at a time; 2 stay open, more are opened on demand
        min_size=2,
        max_size=10,
        max_queries=50_000,
        max_inactive_connection_lifetime=300.0,
        loop=None,
        # connection arguments
        command_timeout=300,
        server_settings={"search_path": search_path, "application_name": application_name},
    )
    if migrations_dir is not None:
        try:
            await migrations.apply(pool, migrations_dir, schema=search_path.split(",", maxsplit=1)[0].strip())
        except BaseException:
            await pool.close()
            raise
    return pool


async def try_create_pool(
    postgres_url: str,
    *,
    search_path: str,
    application_name: str,
    migrations_dir: Path | None = None,
) -> Pool:
    """Create a database connection pool (and apply the migrations), or log the error and exit with code 1.

    The non-zero exit code makes systemd count it as a failed start, which fails the deploy.
    """
    try:
        return await create_pool(
            postgres_url, search_path, application_name=application_name, migrations_dir=migrations_dir
        )
    except Exception:  # any failure here is fatal, we log it and exit
        msg = "Could not set up PostgreSQL or apply the migrations. Exiting."
        # error message to terminal
        click.echo(msg, file=sys.stderr)
        # error message to logs
        logger.exception(msg)
        sys.exit(1)
