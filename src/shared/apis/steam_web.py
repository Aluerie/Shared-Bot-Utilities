# Copyright (C) 2020-present, Irene Adler 💜 (@Aluerie).
# Licensed under MPL-2.0, see the LICENSE file for details.
"""Steam Web API Clients."""

from __future__ import annotations

import asyncio
import datetime as dt
import itertools
import operator
import time
from enum import IntEnum
from typing import TYPE_CHECKING, Any

import aiohttp
import orjson
from steam.ext.dota2 import GameMode, Hero, LobbyType

from shared import errors, globs

if TYPE_CHECKING:
    from shared.typings import steam_web as schemas


__all__ = (
    "GameState",
    "RealTimeStats",
    "RealTimeStatsPlayer",
    "SteamWebAPIClient",
)

REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=15)  # seconds, aiohttp's default is 5 minutes

REAL_TIME_STATS_TTL = 5.0
"""Seconds a `GetRealtimeStats` answer is reused for the same game server, e.g. when several chatters ask at once.
The data lags behind the game by the spectator delay anyway, and Dota2Bot polls a match every 10 seconds."""


class GameState(IntEnum):
    """Phase of a Dota 2 match, ``DOTA_GameState`` in Valve's protobufs (``match.game_state`` of ``GetRealtimeStats``).

    Players can still swap or repick heroes up to ``StrategyTime``, so the heroes are final from ``PreGame`` on.
    """

    Init = 0
    WaitForPlayersToLoad = 1
    HeroSelection = 2
    StrategyTime = 3
    PreGame = 4
    GameInProgress = 5
    PostGame = 6
    Disconnect = 7
    TeamShowcase = 8
    CustomGameSetup = 9
    WaitForMapToLoad = 10
    ScenarioSetup = 11
    PlayerDraft = 12
    Last = 13

    @property
    def heroes_are_final(self) -> bool:
        """Whether the players can't swap or repick heroes anymore."""
        return self in {GameState.PreGame, GameState.GameInProgress, GameState.PostGame}


class RealTimeStatsPlayer:
    """A player's live stats within an in-progress Dota 2 match.

    Attributes
    ----------
    id: int
        The player's Steam account ID.
    name: str
        The player's current display name.
    hero: Hero
        The hero the player is playing.
    level: int
        The hero's current level.
    kills: int
        Number of kills.
    assists: int
        Number of assists.
    deaths: int
        Number of deaths.
    creep_score: int
        Number of last hits.
    denies: int
        Number of denied creeps.
    networth: int
        The player's current net worth in gold.
    items: list[int]
        IDs of the items in the player's inventory. Empty if the API omits them.
    """

    def __init__(self, data: schemas.RealTimeStatsTeamPlayer) -> None:
        self.id: int = data["accountid"]
        self.name: str = data["name"]
        self.hero: Hero = Hero.try_value(data["heroid"])
        self.level: int = data["level"]
        self.kills: int = data["kill_count"]
        self.assists: int = data["assists_count"]
        self.deaths: int = data["death_count"]
        self.creep_score: int = data["lh_count"]
        self.denies: int = data["denies_count"]
        self.networth: int = data["net_worth"]
        self.items: list[int] = data.get("items", [])
        self.gold: int = data["gold"]


class RealTimeStats:
    """A snapshot of an in-progress Dota 2 match, as returned by ``GetRealtimeStats``.

    Attributes
    ----------
    id: int
        The match ID.
    lobby_type: LobbyType
        The lobby type of the match.
    game_mode: GameMode
        The game mode of the match.
    started_at: datetime.datetime
        When the match started, as a timezone-aware UTC datetime.
    game_state: GameState | int
        Phase of the match, a plain ``int`` if Valve adds a new one.
    game_time: int
        Seconds on the in-game clock, negative before the horn.
    gold_graph: list[int]
        Radiant's net worth lead over time (negative when Dire leads). The points are spread evenly over the whole
        match so far, from the horn to now: Valve squeezes it into the same 128 points whatever the game time.
        See `gold_lead_at`.
    players: list[RealTimeStatsPlayer]
        All players in the match, Radiant first, then Dire.
    radiant_nw: int | None
        Radiant's total net worth in gold, ``None`` if the match has no Radiant team.
    radiant_score: int | None
        Radiant's kill score, ``None`` if the match has no Radiant team.
    dire_nw: int | None
        Dire's total net worth in gold, ``None`` if the match has no Dire team.
    dire_score: int | None
        Dire's kill score, ``None`` if the match has no Dire team.

    Notes
    -----
    Not every match has both teams: e.g. event games can have a single team of 4 players.
    """

    def __init__(self, data: schemas.RealTimeStats) -> None:
        self.id: int = int(data["match"]["match_id"])
        self.lobby_type: LobbyType = LobbyType.try_value(data["match"]["lobby_type"])
        self.game_mode: GameMode = GameMode.try_value(data["match"]["game_mode"])
        self.started_at: dt.datetime = dt.datetime.fromtimestamp(data["match"]["start_timestamp"], tz=dt.UTC)
        game_state = data["match"].get("game_state", GameState.Init)
        self.game_state: GameState | int = (
            GameState(game_state) if game_state in GameState._value2member_map_ else game_state
        )
        self.game_time: int = data["match"].get("game_time", 0)
        self.gold_graph: list[int] = data.get("graph_data", {}).get("graph_gold", [])
        # Radiant is team number 2, Dire is 3
        teams = sorted(data["teams"], key=operator.itemgetter("team_number"))
        self.players: list[RealTimeStatsPlayer] = [
            RealTimeStatsPlayer(p) for p in itertools.chain.from_iterable(team["players"] for team in teams)
        ]
        by_number = {team["team_number"]: team for team in teams}
        radiant, dire = by_number.get(2), by_number.get(3)
        self.radiant_nw: int | None = radiant["net_worth"] if radiant else None
        self.radiant_score: int | None = radiant["score"] if radiant else None
        self.dire_nw: int | None = dire["net_worth"] if dire else None
        self.dire_score: int | None = dire["score"] if dire else None

    def gold_lead_at(self, game_time: float) -> int | None:
        """Radiant's net worth lead (negative when Dire leads) at a moment of the match, read off `gold_graph`.

        Parameters
        ----------
        game_time
            The moment, in seconds on the in-game clock.

        Returns
        -------
        int | None
            The lead at the graph's point closest to that moment, ``None`` without a graph or outside of it,
            i.e. before the horn or after `game_time`.
        """
        if len(self.gold_graph) < 2 or self.game_time <= 0 or not 0 <= game_time <= self.game_time:
            return None
        return self.gold_graph[round(game_time / self.game_time * (len(self.gold_graph) - 1))]


class SteamWebAPIClient:
    """A client for the Steam Web API.

    Parameters
    ----------
    api_key: str
        Steam Web API key. It is sent with every request.
    session: aiohttp.ClientSession
        The session used to make requests. The client does not own it, so the caller is responsible for closing it.
    """

    MAX_RETRY_ATTEMPTS = 10
    SLEEP_BETWEEN_ATTEMPTS = 0.5

    def __init__(self, *, api_key: str, session: aiohttp.ClientSession) -> None:
        self.session: aiohttp.ClientSession = session
        self.api_key: str = api_key
        # server steam id -> (when the answer came, `None` while waiting for it; the request)
        self._real_time_stats: dict[int, tuple[float | None, asyncio.Task[RealTimeStats]]] = {}

    async def _invoke(self, endpoint: str, **query_kwargs: Any) -> Any:
        """Make a single GET request to the Steam Web API.

        Parameters
        ----------
        endpoint: str
            Path relative to ``https://api.steampowered.com/``, e.g. ``"IDOTA2MatchStats_570/GetRealtimeStats/v1"``.
        **query_kwargs
            Query parameters for the request. The API key is added automatically.

        Returns
        -------
        Any
            The decoded JSON body.

        Raises
        ------
        errors.ResponseNotOkError
            If the response status is not 2xx.
        errors.EmptyResponseError
            If the response body is empty. Valve often returns ``{}`` on the first request for a match.

        Notes
        -----
        The API key is stripped from the URL in raised errors so it doesn't leak into logs.
        """
        async with self.session.get(
            url=f"https://api.steampowered.com/{endpoint}",
            params={"key": self.api_key, **query_kwargs},
            headers={"User-Agent": globs.BROWSER_USER_AGENT},
            timeout=REQUEST_TIMEOUT,
        ) as resp:
            if resp.ok:
                data = await resp.json(loads=orjson.loads)
                if not data:
                    raise errors.EmptyResponseError(str(resp.url.with_query(None)))
                return data
            raise errors.ResponseNotOkError(str(resp.url.with_query(None)))

    async def _get_json(self, endpoint: str, **query_kwargs: Any) -> Any:
        """Make a request to the Steam Web API, retrying on transient failures.

        Retries up to 10 times, waiting 0.5 seconds between attempts, on non-OK statuses, empty responses,
        malformed bodies, network errors and timeouts.

        Parameters
        ----------
        endpoint: str
            Path relative to ``https://api.steampowered.com/``.
        **query_kwargs
            Query parameters for the request.

        Returns
        -------
        Any
            The decoded JSON body of the first successful response.

        Raises
        ------
        errors.TooManyFailsError
            If every attempt failed. The last underlying exception is chained as the cause.
        """
        last_exc: Exception | None = None
        for attempt in range(self.MAX_RETRY_ATTEMPTS):
            try:
                return await self._invoke(endpoint, **query_kwargs)
            except (
                errors.ResponseNotOkError,
                errors.EmptyResponseError,
                aiohttp.ClientError,
                TimeoutError,
                ValueError,  # orjson.JSONDecodeError
            ) as exc:
                if attempt < self.MAX_RETRY_ATTEMPTS - 1:
                    await asyncio.sleep(self.SLEEP_BETWEEN_ATTEMPTS)
                last_exc = exc

        msg = f"Steam Web API kept failing for endpoint {endpoint!r} with {query_kwargs}."
        raise errors.TooManyFailsError(msg) from last_exc

    async def get_real_time_stats(self, server_steam_id: int | None) -> RealTimeStats:
        """Get live stats for an in-progress Dota 2 match.

        Calls for the same game server share one request while it's going, and its answer is reused for
        `REAL_TIME_STATS_TTL` seconds: five chatters typing ``!items`` at once make a single call to Steam.
        Failures aren't reused, the next call asks again.

        Parameters
        ----------
        server_steam_id: int
            Steam ID of the game server hosting the match.

        References
        ----------
        * https://steamapi.xpaw.me/#IDOTA2MatchStats_570/GetRealtimeStats.
        """
        if server_steam_id is None:
            msg = "This match does not support real time stats"
            raise errors.UnsupportedError(msg)

        now = time.monotonic()
        # forget the expired answers, so the games that ended don't pile up
        for key, (answered_at, _) in list(self._real_time_stats.items()):
            if answered_at is not None and now - answered_at > REAL_TIME_STATS_TTL:
                del self._real_time_stats[key]

        entry = self._real_time_stats.get(server_steam_id)
        if entry is None:
            task = asyncio.create_task(self._fetch_real_time_stats(server_steam_id))
            self._real_time_stats[server_steam_id] = (None, task)
            task.add_done_callback(lambda done: self._on_real_time_stats_done(server_steam_id, done))
        else:
            task = entry[1]
        # shielded: one caller giving up (e.g. a timeout) mustn't cancel the request for the others
        return await asyncio.shield(task)

    def _on_real_time_stats_done(self, server_steam_id: int, task: asyncio.Task[RealTimeStats]) -> None:
        """Start the answer's time to live, or drop the request if it failed."""
        entry = self._real_time_stats.get(server_steam_id)
        if entry is None or entry[1] is not task:
            return  # replaced meanwhile
        if task.cancelled() or task.exception() is not None:  # reading it also marks it as retrieved for asyncio
            del self._real_time_stats[server_steam_id]
        else:
            self._real_time_stats[server_steam_id] = (time.monotonic(), task)

    async def _fetch_real_time_stats(self, server_steam_id: int) -> RealTimeStats:
        data: schemas.RealTimeStats = await self._get_json(
            "IDOTA2MatchStats_570/GetRealtimeStats/v1", server_steam_id=server_steam_id
        )
        return RealTimeStats(data)
