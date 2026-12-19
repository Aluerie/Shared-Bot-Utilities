# Copyright (C) 2020-present, Irene Adler 💜 (@Aluerie).
# Licensed under MPL-2.0, see the LICENSE file for details.
"""Local API.

In the past, I was running Dota 2 Client from steamIO in the same process as my twitch/discord bots.
Back then steamIO couldn't reconnect to Steam, so every Steam outage (even Tuesday Maintenance) took
the twitch/discord bots down with it. My steam.py fork has reconnected on its own since December 2026,
but keeping the steam bot in a separate process still means that if it dies/struggles,
my twitch/discord bots are unaffected.

So currently, Dota2Bot hosts its API at localhost:8000.
It is the only way into Dota2Bot's data: the other bots don't read its database tables.

The Pydantic models below are the contract of the API. Dota2Bot builds its responses from them
(FastAPI validates and serializes them) and :class:`LocalAPI` parses the responses back into them.

JSON field names stay as they are on the wire (``hero_id``, ``start_time``) while the attributes are
nicer to use (``hero``, ``start_dt``): see ``validation_alias`` and ``serialization_alias`` of such fields.
"""

from __future__ import annotations

import datetime as dt
from enum import Enum, IntEnum
from http import HTTPStatus
from typing import Annotated, Any, Final, Literal
from urllib.parse import quote

import aiohttp
from pydantic import AliasChoices, BaseModel, Field, PlainSerializer, PlainValidator, TypeAdapter, ValidationError
from steam.ext.dota2 import GameMode, Hero, LobbyType

from shared import errors

__all__ = (
    "PLAYER_COLORS",
    "Category",
    "Friend",
    "FriendLiveMatch",
    "FriendLiveMatchPlayer",
    "LinkRequest",
    "LinkStatus",
    "LocalAPI",
    "MatchState",
    "MinimalMatch",
    "MinimalMatchPlayer",
    "PlayedWith",
    "PreviousMatch",
    "ProfileCard",
    "SessionMatch",
    "SteamUser",
    "StreamerAccount",
    "TagLiteral",
)

# Colors of the player slots in a Dota 2 match, in the order of the slots.
PLAYER_COLORS: Final = (
    "Blue",
    "Teal",
    "Purple",
    "Yellow",
    "Orange",
    "Pink",
    "Olive",
    "LightBlue",
    "DarkGreen",
    "Brown",
)


class MatchState(IntEnum):
    """Indicates current state for matches."""

    Starting = 1
    Live = 2
    Pending = 3
    Completed = 4
    GaveUp = 91


class Category(Enum):
    """Match categories for !score (!wl !winloss) command.

    The bot will group matches into !wl command by this parameter, i.e. !wl -> "Ranked 3 W - 1 L, Turbo 2 W - 0 L."
    """

    Ranked = 1
    Unranked = 2
    Turbo = 3
    Other = 4

    @classmethod
    def create(cls, lobby_type: int, game_mode: int) -> Category:
        """Create !wl command category from `lobby_type` and `game_mode`.

        Dota Matches naturally in API data are described by those attributes.
        This allows categorizing dota matches for !wl command.
        """
        match lobby_type:
            case LobbyType.Ranked:
                return Category.Ranked
            case LobbyType.Unranked:
                return Category.Turbo if game_mode == GameMode.Turbo else Category.Unranked
            case _:
                return Category.Other


# --- FIELD TYPES ------------------------------------------------------------------------------------------------------

type TagLiteral = Literal["playing", "spectating", "unsupported"]

# steam.py's enums are ints on the wire. `try_value` keeps values the library doesn't know yet (e.g. a brand-new hero)
# instead of failing the whole response.
type HeroField = Annotated[
    Hero, PlainValidator(Hero.try_value, json_schema_input_type=int), PlainSerializer(int, return_type=int)
]
type GameModeField = Annotated[
    GameMode, PlainValidator(GameMode.try_value, json_schema_input_type=int), PlainSerializer(int, return_type=int)
]
type LobbyTypeField = Annotated[
    LobbyType, PlainValidator(LobbyType.try_value, json_schema_input_type=int), PlainSerializer(int, return_type=int)
]
# Whole seconds on the wire, Pydantic would send ISO 8601 durations (`PT40M`) otherwise.
type SecondsField = Annotated[dt.timedelta, PlainSerializer(lambda d: int(d.total_seconds()), return_type=int)]


def _hero_field() -> Any:
    """Field for a hero: ``hero_id`` on the wire, ``hero`` in Python."""
    return Field(validation_alias=AliasChoices("hero_id", "hero"), serialization_alias="hero_id")


def _start_dt_field() -> Any:
    """Field for a match start: ``start_time`` on the wire, ``start_dt`` in Python."""
    return Field(validation_alias=AliasChoices("start_time", "start_dt"), serialization_alias="start_time")


# --- MODELS -----------------------------------------------------------------------------------------------------------


class SteamUser(BaseModel):
    """A Steam user."""

    id: int
    name: str


class LinkStatus(Enum):
    """How far linking a Steam account to a Twitch channel has got, right after the streamer asked for it."""

    Waiting = "waiting"
    """The bot waits for a friend request from the account."""
    Accepted = "accepted"
    """The account had already sent a friend request: the bot has accepted it, so they're linked."""
    MessageMe = "message_me"
    """The account is the bot's friend already: the bot waits for a Steam chat message from it instead."""
    Linked = "linked"
    """The account is the bot's friend and linked to this channel already: nothing to do."""


class LinkRequest(SteamUser):
    """The Steam account a streamer wants to link to their Twitch channel, and how far it has got."""

    # the default is for a Dota2Bot that doesn't send it yet
    status: LinkStatus = LinkStatus.Waiting


class ProfileCard(BaseModel):
    """Dota 2 profile card of an account."""

    rank_display_name: str


class FriendLiveMatchPlayer(BaseModel):
    """A player of a live match."""

    id: int
    player_slot: int
    lifetime_games: int
    rank_display_name: str
    hero: HeroField = _hero_field()

    @property
    def color(self) -> str:
        """Color of the player's slot."""
        return PLAYER_COLORS[self.player_slot] if 0 <= self.player_slot < len(PLAYER_COLORS) else "Colorless"

    @property
    def identifier(self) -> str:
        """How to call the player in chat: by their hero, or by their color if the hero is not picked yet."""
        return self.hero.name if self.hero else self.color


class FriendLiveMatch(BaseModel):
    """A match the streamer is currently playing or spectating.

    Most of the data is `None` or empty until the Dota2Bot manages to gather it.
    """

    id: int | None
    game_mode: GameModeField | None
    lobby_type: LobbyTypeField | None
    tag: TagLiteral
    message: str
    server_steam_id: int | None
    players: list[FriendLiveMatchPlayer]
    started_at: dt.datetime
    average_mmr: int | None
    state: MatchState


class Friend(BaseModel):
    """A streamer from the Dota2Bot's friend list and what they are doing at the moment."""

    id: int
    name: str
    is_playing_dota: bool
    status: str
    party: list[int]
    rich_presence: str
    raw_rich_presence: dict[str, str]
    live_match: FriendLiveMatch | None


class MatchBase(BaseModel):
    """Data common for all kinds of finished matches."""

    id: int
    game_mode: GameModeField
    lobby_type: LobbyTypeField
    start_dt: dt.datetime = _start_dt_field()
    duration: SecondsField

    @property
    def end_dt(self) -> dt.datetime:
        """When the match has ended."""
        return self.start_dt + self.duration

    @property
    def category(self) -> Category:
        """Category of the match for the !wl command."""
        return Category.create(self.lobby_type, self.game_mode)


class MinimalMatchPlayer(BaseModel):
    """A player of a minimal match."""

    id: int
    hero: HeroField = _hero_field()
    kills: int
    deaths: int
    assists: int


class MinimalMatch(MatchBase):
    """Minimal information about a match: scores and players' KDA."""

    outcome: int  # MatchOutcome
    radiant_score: int
    dire_score: int
    players: list[MinimalMatchPlayer]


class PreviousMatch(MatchBase):
    """A match from the account's match history."""

    hero: HeroField = _hero_field()
    win: bool
    abandon: bool


class StreamerAccount(BaseModel):
    """The Steam account a Twitch streamer has been seen on last in Dota 2."""

    friend_id: int
    last_seen: dt.datetime | None


class SessionMatch(BaseModel):
    """A streamer's match of the current gaming session, for the !wl and !today commands."""

    friend_id: int
    start_dt: dt.datetime = _start_dt_field()
    lobby_type: LobbyTypeField
    game_mode: GameModeField
    outcome: int | None  # MatchOutcome, `None` while the outcome is not known yet
    player_slot: int
    abandon: bool | None
    hero: HeroField = _hero_field()

    @property
    def category(self) -> Category:
        """Category of the match for the !wl command."""
        return Category.create(self.lobby_type, self.game_mode)


class PlayedWith(BaseModel):
    """A player of a match whom the streamer has already played with during the gaming session."""

    friend_id: int
    hero: HeroField = _hero_field()
    """The hero the player had in that earlier match."""
    matches_ago: int
    """How many matches back that was: ``1`` is the previous match."""


# --- CLIENT -----------------------------------------------------------------------------------------------------------


class LocalAPI:
    """Client for the local API provided by my Dota2Bot."""

    BASE_URL: Final = "http://127.0.0.1:8000"

    def __init__(self, session: aiohttp.ClientSession, api_key: str) -> None:
        self.session: aiohttp.ClientSession = session
        self._api_key: str = api_key

    async def _invoke(self, endpoint: str, *, method: str = "GET", **params: str | int | None) -> Any:
        query = {key: value for key, value in params.items() if value is not None}
        try:
            async with self.session.request(
                method,
                f"{self.BASE_URL}{endpoint}",
                params=query or None,
                headers={"X-API-Key": self._api_key},
                timeout=aiohttp.ClientTimeout(total=15),
            ) as resp:
                ok = resp.ok
                status = resp.status
                try:
                    data = await resp.json()
                except aiohttp.ContentTypeError, ValueError:
                    if ok:
                        raise
                    # error responses don't have to be JSON (e.g. a plain text 500), the status is enough then
                    data = None
        except aiohttp.ClientError, TimeoutError, ValueError:
            msg = "It seems Dota2Bot is down, please ask Irene to fix it"
            raise errors.RespondWithError(msg) from None

        if ok:
            return data

        if status == HTTPStatus.UNAUTHORIZED:
            msg = "Dota2Bot didn't accept my API key, please ask Irene to fix it"
            raise errors.RespondWithError(msg)

        detail = data.get("detail") if isinstance(data, dict) else None
        if isinstance(detail, str):
            raise errors.RespondWithError(detail)
        if status >= HTTPStatus.INTERNAL_SERVER_ERROR:
            msg = "Dota2Bot ran into an internal error, please ask Irene to fix it"
            raise errors.RespondWithError(msg)
        # FastAPI sends a list as `detail` when it rejects the request itself (HTTP 422)
        msg = "Dota2Bot didn't understand the request, please ask Irene to fix it"
        raise errors.RespondWithError(msg)

    async def _get[T](
        self, adapter: TypeAdapter[T], endpoint: str, *, method: str = "GET", **params: str | int | None
    ) -> T:
        """Call an endpoint and parse its response with the adapter."""
        data = await self._invoke(endpoint, method=method, **params)
        try:
            return adapter.validate_python(data)
        except ValidationError:
            # e.g. one of the bots runs an older version of this contract, because it hasn't been redeployed yet
            msg = "Dota2Bot's answer doesn't match what I expect, please ask Irene to fix it"
            raise errors.RespondWithError(msg) from None

    # --- Steam & Dota 2 ---

    async def get_friend(self, friend_id: int) -> Friend:
        """Get a streamer from the Dota2Bot's friend list.

        Parameters
        ----------
        friend_id
            Steam friend id (account id) of the streamer.
        """
        return await self._get(_FRIEND, f"/friend/{friend_id}")

    async def get_minimal_match(self, match_id: int) -> MinimalMatch:
        """Get minimal information about a finished match."""
        return await self._get(_MINIMAL_MATCH, f"/minimal/{match_id}")

    async def get_profile_card(self, friend_id: int) -> ProfileCard:
        """Get Dota 2 profile card of an account."""
        return await self._get(_PROFILE_CARD, f"/profile_card/{friend_id}")

    async def get_previous_match(self, friend_id: int, index: int = 0) -> PreviousMatch:
        """Get a match from the account's match history.

        Parameters
        ----------
        friend_id
            Steam friend id (account id).
        index
            How far to look back: 0 is the latest match, 1 is the one before it, and so on.
        """
        return await self._get(_PREVIOUS_MATCH, f"/previous_match/{friend_id}", index=index)

    async def get_steam_user(self, friend_id: int) -> SteamUser:
        """Get a Steam user by their friend id (account id)."""
        return await self._get(_STEAM_USER, f"/steam_user/{friend_id}")

    async def get_steam_user_convert(self, argument: str) -> SteamUser:
        """Get a Steam user by any kind of Steam ID or by a profile url."""
        return await self._get(_STEAM_USER, f"/steam_user_convert/{quote(argument, safe='')}")

    # --- Streamers ---

    async def post_accept_invite(self, friend_id: int, twitch_id: str) -> LinkRequest:
        """Ask Dota2Bot to link the Steam account to the Twitch channel.

        The account owner proves it's theirs with a friend request to the bot, or with a Steam chat message if
        they're friends already, within the next hour. See :class:`LinkStatus`.
        """
        return await self._get(
            _LINK_REQUEST, "/accept_invite/", method="POST", friend_id=friend_id, twitch_id=twitch_id
        )

    async def get_streamer(self, twitch_id: str) -> StreamerAccount:
        """Get the Steam account the streamer has been seen on last: the one the bots' commands are about."""
        return await self._get(_STREAMER_ACCOUNT, f"/streamer/{quote(twitch_id, safe='')}")

    async def delete_streamer(self, twitch_id: str) -> list[int]:
        """Forget all Steam accounts of the streamer. Their match history goes with Dota2Bot's next clean up.

        Returns
        -------
        list[int]
            Friend ids of the forgotten accounts.
        """
        return await self._get(_FRIEND_IDS, f"/streamer/{quote(twitch_id, safe='')}", method="DELETE")

    async def get_session_matches(self, twitch_id: str, since: dt.datetime | None = None) -> list[SessionMatch]:
        """Get the streamer's finished and pending matches of the current gaming session, the newest first.

        Parameters
        ----------
        twitch_id
            Twitch id of the streamer.
        since
            Only the matches started after this, e.g. the start of the stream.
        """
        return await self._get(
            _SESSION_MATCHES,
            f"/streamer/{quote(twitch_id, safe='')}/session_matches",
            since=since.isoformat() if since else None,
        )

    async def get_played_with(self, twitch_id: str, match_id: int) -> list[PlayedWith]:
        """Get the players of the match whom the streamer has already played with during the gaming session."""
        return await self._get(_PLAYED_WITH, f"/streamer/{quote(twitch_id, safe='')}/played_with/{match_id}")


_FRIEND = TypeAdapter(Friend)
_LINK_REQUEST = TypeAdapter(LinkRequest)
_MINIMAL_MATCH = TypeAdapter(MinimalMatch)
_PROFILE_CARD = TypeAdapter(ProfileCard)
_PREVIOUS_MATCH = TypeAdapter(PreviousMatch)
_STEAM_USER = TypeAdapter(SteamUser)
_STREAMER_ACCOUNT = TypeAdapter(StreamerAccount)
_FRIEND_IDS = TypeAdapter(list[int])
_SESSION_MATCHES = TypeAdapter(list[SessionMatch])
_PLAYED_WITH = TypeAdapter(list[PlayedWith])
