# Copyright (C) 2020-present, Irene Adler 💜 (@Aluerie).
# Licensed under MPL-2.0, see the LICENSE file for details.
"""Send the bot's warnings and logged errors to the errors channel."""

from __future__ import annotations

import asyncio
from collections import Counter
from typing import TYPE_CHECKING, Final

import discord
from loguru import logger

from shared import fmt

if TYPE_CHECKING:
    from loguru import Message, Record

    from .base_bot import BotBase

__all__ = ("LogNotifier",)

MAX_MESSAGE_LENGTH: Final = 2000
"""Discord's limit for a message's content."""

SKIPPED_MODULES: Final = ("shared.concepts.error_notifications", "error_notification_manager", __name__)
"""Loggers whose records aren't sent: the error manager already sends its errors with their tracebacks, and this
module's own failures to send would only fail again."""

SKIPPED_MESSAGES: Final = (
    # discord.py's `tasks.loop` wakes up a moment early now and then, many times a day; harmless
    "Clock drift detected for task",
    # TwitchIO reconnects a conduit websocket within seconds, ~30 times a week; the healthcheck covers real outages
    "needs to close unexpectedly. Bot will attempt to reassociate",
)
"""Parts of routine library warnings that aren't sent."""


class LogNotifier:
    """Send WARNING and higher log records to the errors channel, via the error manager's webhook, without a ping.

    Not to the notifications channel: that one is for news the developer needs right away, not for logs.

    Warnings are what nobody would notice otherwise: e.g. a streamer revoked the bot's access,
    or a token renewal failed. Errors only logged (caught by the code, not reported to the error manager) come along
    as one line with the exception; the traceback stays in the journal.

    Records are batched for ``delay``, so a burst of them makes one message, and repeats are counted, not repeated.
    A test bot sends nothing: its console is right in front of the developer.

    Call `start` once the event loop runs (e.g. in the bot's ``setup_hook``) and `stop` when the bot closes.
    """

    def __init__(self, bot_base: BotBase, *, delay: float = 10.0) -> None:
        self.bot_base = bot_base
        self.delay = delay
        self._lines: Counter[str] = Counter()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._sink_id: int | None = None
        self._flush_task: asyncio.Task[None] | None = None

    def start(self) -> None:
        """Start sending log records. Does nothing for a test bot."""
        if self.bot_base.test or self._sink_id is not None:
            return
        self._loop = asyncio.get_running_loop()
        self._sink_id = logger.add(self._sink, level="WARNING", filter=self._filter, format="{message}")

    async def stop(self) -> None:
        """Stop sending log records, and send the ones still waiting."""
        if self._sink_id is not None:
            logger.remove(self._sink_id)
            self._sink_id = None
        if self._flush_task is not None:
            self._flush_task.cancel()
            self._flush_task = None
        await asyncio.sleep(0)  # let lines handed over from other threads arrive
        await self.flush()

    @staticmethod
    def _filter(record: Record) -> bool:
        name = record["name"]
        if name is not None and name.startswith(SKIPPED_MODULES):
            return False
        return not any(skipped in record["message"] for skipped in SKIPPED_MESSAGES)

    @staticmethod
    def format_record(record: Record) -> str:
        """One line for the record: level icon, logger name, message, and the exception if there is one."""
        line = f"{record['level'].icon} `{record['name']}` {record['message']}"
        if (exception := record["exception"]) is not None and exception.type is not None:
            line += f"\n-# {exception.type.__name__}: {exception.value}"
        return line

    def _sink(self, message: Message) -> None:
        # Loguru calls sinks in the thread that logged, which may not be the event loop's
        if self._loop is None:
            return
        line = self.format_record(message.record)
        try:
            in_loop = asyncio.get_running_loop() is self._loop
        except RuntimeError:
            in_loop = False
        if in_loop:
            self._add(line)
        else:
            self._loop.call_soon_threadsafe(self._add, line)

    def _add(self, line: str) -> None:
        self._lines[line] += 1
        if self._flush_task is None:
            self._flush_task = asyncio.create_task(self._flush_later())

    async def _flush_later(self) -> None:
        await asyncio.sleep(self.delay)
        self._flush_task = None
        await self.flush()

    def messages(self) -> list[str]:
        """Take the waiting lines, as messages within Discord's length limit; repeats are counted (``x3``)."""
        lines = [line if count == 1 else f"{line} (x{count})" for line, count in self._lines.items()]
        self._lines.clear()
        messages: list[str] = []
        for line in (fmt.shorten(line, MAX_MESSAGE_LENGTH) for line in lines):
            if messages and len(messages[-1]) + 1 + len(line) <= MAX_MESSAGE_LENGTH:
                messages[-1] += f"\n{line}"
            else:
                messages.append(line)
        return messages

    async def flush(self) -> None:
        """Send the waiting lines now."""
        for content in self.messages():
            try:
                await self.bot_base.error_notification_manager.error_webhook.send(
                    content, allowed_mentions=discord.AllowedMentions.none()
                )
            except Exception:  # a failed send must not break the caller; it's in the journal
                logger.exception("Failed to send log records to the errors channel")
