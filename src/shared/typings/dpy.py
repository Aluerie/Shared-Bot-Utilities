# Copyright (C) 2020-present, Irene Adler 💜 (@Aluerie).
# Licensed under MPL-2.0, see the LICENSE file for details.
"""Discord.py."""

from typing import TYPE_CHECKING, NotRequired, TypedDict

if TYPE_CHECKING:
    import discord


class SendKwargs(TypedDict):
    """Keyword arguments for ``.send`` and ``send``-like methods.

    These should be applicable to all ways to send a message:

    * Context (ctx);
    * Channel (and any other Messageable);
    * Interaction;
    * Webhook;
    * Etc.

    Note that if a variable of this type is used then the it's advised for the ``.send`` method not to mix it with
    other arguments, e.g.

    .. code-block:: py

        await channel.send(**send_kwargs) # not `send("hi", reference=reference, **send_kwargs)

    Instead, extend this class if needed.
    """

    content: NotRequired[str]
    embed: NotRequired[discord.Embed]
    file: NotRequired[discord.File]
    allowed_mentions: NotRequired[discord.AllowedMentions]
    view: NotRequired[discord.ui.View]
    reference: NotRequired[discord.MessageReference | discord.PartialMessage]


class InteractionSendKwargs(SendKwargs):
    """Same as `SendKwargs`, but for interaction responses which also support ``ephemeral``."""

    ephemeral: NotRequired[bool]
