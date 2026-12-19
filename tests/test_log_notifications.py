# Copyright (C) 2020-present, Irene Adler 💜 (@Aluerie).
# Licensed under MPL-2.0, see the LICENSE file for details.
"""Tests for ``LogNotifier``: which log records reach the errors channel, and how."""

from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, cast

import pytest
from loguru import logger

from shared.concepts import LogNotifier

if TYPE_CHECKING:
    from collections.abc import AsyncIterator


class FakeBot:
    """Records what the error manager's webhook would send."""

    def __init__(self, *, test: bool = False) -> None:
        self.test = test
        self.sent: list[str] = []
        self.error_notification_manager = SimpleNamespace(error_webhook=self)

    async def send(self, content: str = "", **_: Any) -> None:
        self.sent.append(content)


@pytest.fixture
async def notifier() -> AsyncIterator[tuple[LogNotifier, FakeBot]]:
    """A started notifier that never flushes by itself: tests call ``stop`` to send what's waiting."""
    bot = FakeBot()
    log_notifier = LogNotifier(cast("Any", bot), delay=3600)
    log_notifier.start()
    yield log_notifier, bot
    await log_notifier.stop()


async def test_warnings_and_errors_are_sent_in_one_message(notifier: tuple[LogNotifier, FakeBot]) -> None:
    """INFO is dropped; WARNING and logged errors come together, the error with its exception."""
    log_notifier, bot = notifier
    logger.info("just chatting")
    logger.warning("token renewal failed")
    try:
        int("seven")
    except ValueError:
        logger.exception("refresh failed")
    await log_notifier.stop()
    assert len(bot.sent) == 1
    assert "just chatting" not in bot.sent[0]
    assert "token renewal failed" in bot.sent[0]
    assert "refresh failed\n-# ValueError: invalid literal for int() with base 10: 'seven'" in bot.sent[0]


async def test_repeats_are_counted(notifier: tuple[LogNotifier, FakeBot]) -> None:
    """The same warning three times in a batch is one line with ``(x3)``."""
    log_notifier, bot = notifier
    for _ in range(3):
        logger.warning("database doesn't answer")
    await log_notifier.stop()
    assert bot.sent[0].endswith("database doesn't answer (x3)")


async def test_error_manager_records_are_skipped(notifier: tuple[LogNotifier, FakeBot]) -> None:
    """The error manager already sends its errors, with their tracebacks."""
    log_notifier, bot = notifier
    logger.patch(lambda record: record.update(name="shared.concepts.error_notifications")).error("⛔ Registering")
    await log_notifier.stop()
    assert bot.sent == []


async def test_routine_library_warnings_are_skipped(notifier: tuple[LogNotifier, FakeBot]) -> None:
    """discord.py's clock drift and TwitchIO's websocket reconnects happen all the time and fix themselves."""
    log_notifier, bot = notifier
    logger.warning("Clock drift detected for task Blacklist.expire_blacklisted_emotes. Woke up 0.5 seconds early.")
    logger.warning('Conduit Websocket "Agoq" needs to close unexpectedly. Bot will attempt to reassociate this shard.')
    await log_notifier.stop()
    assert bot.sent == []


async def test_long_batches_are_split_within_discords_limit(notifier: tuple[LogNotifier, FakeBot]) -> None:
    log_notifier, bot = notifier
    for i in range(50):
        logger.warning("{} {}", i, "x" * 100)
    await log_notifier.stop()
    assert len(bot.sent) > 1
    assert all(len(message) <= 2000 for message in bot.sent)
    assert sum(message.count("\n") + 1 for message in bot.sent) == 50


async def test_test_bot_sends_nothing() -> None:
    bot = FakeBot(test=True)
    log_notifier = LogNotifier(cast("Any", bot), delay=3600)
    log_notifier.start()
    logger.warning("token renewal failed")
    await log_notifier.stop()
    assert bot.sent == []
