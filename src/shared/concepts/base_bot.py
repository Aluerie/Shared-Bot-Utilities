# Copyright (C) 2020-present, Irene Adler 💜 (@Aluerie).
# Licensed under MPL-2.0, see the LICENSE file for details.
"""Bot Base."""

from __future__ import annotations

from pathlib import Path
from pkgutil import iter_modules
from typing import TYPE_CHECKING, Any

import discord
from loguru import logger

from shared import errors

from .error_notifications import ErrorNotificationManager

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Mapping, Sequence
    from types import ModuleType

    import aiohttp

__all__ = ("BotBase",)


class BotBase:
    """Bot Base."""

    SOMETHING_WENT_WRONG_MESSAGE = "Something went wrong"

    def __init__(
        self,
        session: aiohttp.ClientSession,
        *,
        test: bool,
        dev_ping: str,
        error_webhook_url: str,
        spam_webhook_url: str,
        notification_webhook_url: str | None = None,
    ) -> None:
        self.test = test
        self.session: aiohttp.ClientSession = session
        self.dev_ping: str = dev_ping
        self._spam_webhook_url: str = spam_webhook_url
        self._notification_webhook_url: str = notification_webhook_url or spam_webhook_url

        self.error_notification_manager = ErrorNotificationManager(self, error_webhook_url)

    def webhook_from_url(self, url: str) -> discord.Webhook:
        """Shortcut to discord.Webhook.from_url with some filled args."""
        return discord.Webhook.from_url(url=url, session=self.session)

    @discord.utils.cached_property
    def spam_webhook(self) -> discord.Webhook:
        """Webhook to the bot's spam channel: low-value output, and everything a test bot sends to webhooks."""
        return self.webhook_from_url(self._spam_webhook_url)

    @discord.utils.cached_property
    def notification_webhook(self) -> discord.Webhook:
        """Webhook to the notifications channel, for `notify_developers`; the spam webhook for a test bot.

        Falls back to the spam webhook when the bot was given no notification webhook URL.
        """
        return self.webhook_from_url(self._spam_webhook_url if self.test else self._notification_webhook_url)

    def webhook_from_url_or_test(self, url: str) -> discord.Webhook:
        """Webhook from ``url``, or the spam webhook for a test bot, so it doesn't post to the real channels."""
        url = url if not self.test else self._spam_webhook_url
        return self.webhook_from_url(url)

    async def notify_developers(self, content: str = "", **send_kwargs: Any) -> None:
        """Send a message to the notifications channel.

        No developer ping: that channel notifies on every message anyway. Only errors ping.

        Parameters
        ----------
        content: str
            Content of the message; may be empty when ``send_kwargs`` has an embed.
        send_kwargs: Any
            Kwargs for `webhook.send` method. Look for supported argument in `discord.Webhook.send` method.
        """
        await self.notification_webhook.send(content or discord.utils.MISSING, **send_kwargs)

    def get_extensions(
        self,
        *,
        package: ModuleType,
        subset: Mapping[str, Sequence[str]] | None = None,
    ) -> tuple[str, ...]:
        """Get list of bot extensions to load.

        .. note::

            Discord.py uses term 'extensions' so I will use it too, however keep in mind that some libraries
            prefer other words, e.g. twitchIO calls it 'modules'.

        Parameters
        ----------
        package
            The package that holds the extensions, e.g. the imported `ext` module.
            Extensions live one folder deep in it, grouped by category: `ext/<category>/<extension>.py`.
        subset
            If given, return only these extensions (plus `<package>.beta`) instead of every extension found.
            Maps a category folder to the extension names in it, e.g. `{"dev": ["control"], "public": ["mmrbot"]}`.

        Returns
        -------
        tuple[str, ...]
            Extensions in full dotted form, e.g. `('ext.dev.control', 'ext.public.mmrbot')`.
        """
        if subset is not None:
            return (
                *(
                    f"{package.__name__}.{category}.{extension}"
                    for category, extensions in subset.items()
                    for extension in extensions
                ),
                f"{package.__name__}.beta",
            )

        categories = sorted(
            path
            for root in map(Path, package.__path__)
            for path in root.iterdir()
            if path.is_dir() and not path.name.startswith("_")
        )
        return tuple(
            f"{package.__name__}.{category.name}.{module_info.name}"
            for category in categories
            for module_info in iter_modules([str(category)])
            if not module_info.name.startswith("_")
        )

    async def respond_per_policy(
        self,
        error: Exception,
        respond: Callable[[str], Awaitable[object]],
    ) -> bool:
        """Respond to the user according to the error's policy.

        Returns
        -------
        bool
            Whether Irene should be notified.
        """
        if isinstance(error, errors.BotError):
            policy = error.policy
            response = self.SOMETHING_WENT_WRONG_MESSAGE if error.use_fallback_response else error.response
        else:
            policy = errors.RESPOND_NOTIFY
            response = self.SOMETHING_WENT_WRONG_MESSAGE

        if policy.respond:
            try:
                await respond(response)
            except Exception:  # ruff: ignore[blind-except] the traceback is logged via `opt(exception=True)`
                logger.opt(exception=True).warning("Failed to respond to the user")
        return policy.notify
