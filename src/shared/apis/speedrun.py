# Copyright (C) 2020-present, Irene Adler 💜 (@Aluerie).
# Licensed under MPL-2.0, see the LICENSE file for details.
"""speedrun.com API wrapper: games, their full-game categories, world records and personal bests.

speedrun.com locks a client out for about 10 minutes after a short burst of requests (HTTP 429), so the client
remembers answers for a while and, once locked out, doesn't ask again until the lockout ends.

References
----------
* https://github.com/speedruncomorg/api/tree/master/version1
"""

from __future__ import annotations

import datetime as dt
import urllib.parse
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final

import aiohttp

from shared import clock, errors

if TYPE_CHECKING:
    from collections.abc import Mapping

__all__ = (
    "Category",
    "Game",
    "PersonalBest",
    "Run",
    "SpeedrunClient",
    "Subcategory",
    "format_run_time",
    "match_category",
    "pick_game",
)

BASE_URL: Final = "https://www.speedrun.com/api/v1"
REQUEST_TIMEOUT: Final = aiohttp.ClientTimeout(total=15)  # seconds, aiohttp's default is 5 minutes
GAMES_TTL: Final = dt.timedelta(days=1)
"""How long to remember game searches and category lists."""
RUNS_TTL: Final = dt.timedelta(hours=1)
"""How long to remember leaderboards and personal bests."""
MAX_CACHE: Final = 1000
TOO_MANY_REQUESTS: Final = 429
SERVER_ERRORS: Final = 500
UNAVAILABLE: Final = "speedrun.com isn't answering right now, try again in a bit."


def slow_down(wait: dt.timedelta) -> errors.RespondWithError:
    """Get the error for chat while speedrun.com locks the client out for ``wait``."""
    msg = f"speedrun.com asked me to slow down, try again in {clock.human_timedelta(wait, max_units=1)}."
    return errors.RespondWithError(msg)


type Values = dict[str, str]
"""Subcategory choices: variable ID -> value ID, e.g. the platform variable -> "N64"."""


def squash(text: str) -> str:
    """Lowercase ``text`` and keep only letters and digits, so "Any%" and "any" compare equal."""
    return "".join(char for char in text.lower() if char.isalnum())


def format_run_time(seconds: float) -> str:
    """Format a run's time like speedrun.com does in short: "1:02:03.450", "24:44.083", "59.900"."""
    milliseconds = round(seconds * 1000)
    hours, milliseconds = divmod(milliseconds, 3_600_000)
    minutes, milliseconds = divmod(milliseconds, 60_000)
    secs, milliseconds = divmod(milliseconds, 1000)
    text = f"{hours}:{minutes:02}:{secs:02}" if hours else f"{minutes}:{secs:02}" if minutes else f"{secs}"
    return text + (f".{milliseconds:03}" if milliseconds else "")


# --- MODELS -----------------------------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Game:
    """A game on speedrun.com."""

    id: str
    name: str
    """The international name, e.g. "Super Mario 64"."""
    abbreviation: str
    """The short name in its URL, e.g. "sm64"."""

    @classmethod
    def from_data(cls, data: Mapping[str, Any]) -> Game:
        """Parse a game from the API."""
        return cls(id=data["id"], name=data["names"]["international"], abbreviation=data["abbreviation"])


@dataclass(frozen=True, slots=True)
class Subcategory:
    """A variable that splits a full-game category into separate leaderboards, e.g. the platform: N64, VC, EMU."""

    id: str
    values: dict[str, str]
    """Value ID -> label."""
    default: str
    """The value ID that speedrun.com shows first."""


@dataclass(frozen=True, slots=True)
class Category:
    """A game's category, e.g. "16 Star", with its subcategories."""

    id: str
    name: str
    full_game: bool
    """Whether it's a full-game category; the others are for individual levels."""
    miscellaneous: bool
    """Whether speedrun.com shows it among the "misc" categories, not the main ones."""
    subcategories: list[Subcategory]

    @classmethod
    def from_data(cls, data: Mapping[str, Any]) -> Category:
        """Parse a category from the API, fetched with ``embed=variables``."""
        subcategories = [
            Subcategory(
                id=variable["id"],
                values={value_id: value["label"] for value_id, value in variable["values"]["values"].items()},
                default=variable["values"].get("default") or next(iter(variable["values"]["values"])),
            )
            for variable in data.get("variables", {}).get("data", [])
            if variable.get("is-subcategory")
            and variable.get("scope", {}).get("type") in {"global", "full-game"}
            and variable["values"]["values"]
        ]
        return cls(
            id=data["id"],
            name=data["name"],
            full_game=data.get("type") == "per-game",
            miscellaneous=bool(data.get("miscellaneous")),
            subcategories=subcategories,
        )

    def default_values(self) -> Values:
        """Get the subcategory that speedrun.com shows first for the category."""
        return {subcategory.id: subcategory.default for subcategory in self.subcategories}

    def labels(self, values: Mapping[str, str]) -> list[str]:
        """Get the names of the subcategory values in ``values``, e.g. ``["N64"]``; other variables are left out."""
        return [
            subcategory.values[values[subcategory.id]]
            for subcategory in self.subcategories
            if values.get(subcategory.id) in subcategory.values
        ]

    def match_values(self, words: list[str]) -> Values | None:
        """Find the subcategory values named by ``words``, e.g. ``["emu"]``; ``None`` if some words name none."""
        named: Values = {}
        start = 0
        while start < len(words):
            for end in range(len(words), start, -1):
                wanted = squash(" ".join(words[start:end]))
                found = next(
                    (
                        (subcategory.id, value_id)
                        for subcategory in self.subcategories
                        for value_id, label in subcategory.values.items()
                        if squash(label) == wanted
                    ),
                    None,
                )
                if found:
                    named[found[0]] = found[1]
                    start = end
                    break
            else:
                return None
        return named


@dataclass(frozen=True, slots=True)
class Run:
    """A run, with its runners' and platform's names."""

    id: str
    category_id: str
    full_game: bool
    """Whether it's a full-game run, not an individual level."""
    seconds: float
    """The time that ranks it, e.g. real time or in-game time, depending on the game."""
    date: dt.date | None
    players: list[str]
    """The runners' names: speedrun.com users, or guests by the name they were given."""
    platform: str
    """The platform's name, e.g. "Nintendo 64"; empty when the answer didn't embed platforms."""
    values: Values
    """The run's variables: its subcategory values and others."""
    weblink: str

    @classmethod
    def from_data(
        cls, data: Mapping[str, Any], *, users: Mapping[str, str], platforms: Mapping[str, str] | None = None
    ) -> Run:
        """Parse a run from the API; ``users`` and ``platforms`` map the embedded users' and platforms' IDs to names."""
        players = [
            users.get(player.get("id", ""), "?") if player.get("rel") == "user" else player.get("name", "?")
            for player in data.get("players", [])
        ]
        return cls(
            id=data["id"],
            category_id=data["category"],
            full_game=data.get("level") is None,
            seconds=data["times"]["primary_t"],
            date=dt.date.fromisoformat(data["date"]) if data.get("date") else None,
            players=players,
            platform=(platforms or {}).get(data.get("system", {}).get("platform") or "", ""),
            values=data.get("values", {}),
            weblink=data["weblink"],
        )

    @property
    def time(self) -> str:
        """The run's time, e.g. "14:32.870"."""
        return format_run_time(self.seconds)


@dataclass(frozen=True, slots=True)
class PersonalBest:
    """A runner's best run in a category (and subcategory), and its place on the leaderboard."""

    place: int
    run: Run


def embedded_users(data: Mapping[str, Any]) -> dict[str, str]:
    """Map the IDs of the users embedded with ``embed=players`` to their names."""
    return {
        player["id"]: player["names"]["international"]
        for player in data.get("players", {}).get("data", [])
        if player.get("rel") == "user"
    }


# --- MATCHING ---------------------------------------------------------------------------------------------------------


def pick_game(games: list[Game], name: str) -> Game:
    """Pick the game named exactly ``name`` or with that abbreviation from a search, else the first one."""
    wanted = squash(name)
    return next((game for game in games if wanted in {squash(game.name), game.abbreviation}), games[0])


def match_category(categories: list[Category], text: str) -> tuple[Category, Values] | None:
    """Find the full-game category that ``text`` starts with, and the subcategory values named by the rest of it.

    Empty ``text`` means the game's main category. Exact names win over names that only start with the words.
    """
    full_game = [category for category in categories if category.full_game]
    if not full_game:
        return None
    words = text.split()
    if not words:
        return next((category for category in full_game if not category.miscellaneous), full_game[0]), {}
    for exact in (True, False):
        for end in range(len(words), 0, -1):
            wanted = squash(" ".join(words[:end]))
            for category in full_game:
                name = squash(category.name)
                if (name == wanted if exact else name.startswith(wanted)) and (
                    named := category.match_values(words[end:])
                ) is not None:
                    return category, named
    return None


# --- CLIENT -----------------------------------------------------------------------------------------------------------


class SpeedrunClient:
    """A client for the speedrun.com API.

    Errors are meant for chat: ``RespondWithError`` when speedrun.com is down or locked the client out,
    ``BadUserInputError`` for a runner that doesn't exist.
    """

    def __init__(self, *, session: aiohttp.ClientSession, user_agent: str) -> None:
        self.session = session
        self.user_agent = user_agent
        self._cache: dict[str, tuple[dt.datetime, Any]] = {}
        self._blocked_until: dt.datetime = clock.utcnow()

    async def _get(
        self, path: str, params: Mapping[str, str] | None = None, *, ttl: dt.timedelta, not_found: str | None = None
    ) -> Any:
        """Get the ``data`` of an API answer, remembering it for ``ttl``."""
        key = f"{path}?{urllib.parse.urlencode(sorted((params or {}).items()))}"
        now = clock.utcnow()
        if (cached := self._cache.get(key)) and cached[0] > now:
            return cached[1]
        if now < self._blocked_until:
            raise slow_down(self._blocked_until - now)

        url = BASE_URL + path
        try:
            async with self.session.get(
                url, params=params, headers={"User-Agent": self.user_agent}, timeout=REQUEST_TIMEOUT
            ) as resp:
                if resp.status == TOO_MANY_REQUESTS:
                    retry_after = resp.headers.get("Retry-After", "")
                    wait = dt.timedelta(seconds=int(retry_after) if retry_after.isdigit() else 60)
                    self._blocked_until = now + wait
                    raise slow_down(wait)
                if resp.status == 404 and not_found is not None:
                    raise errors.BadUserInputError(not_found)
                if resp.status >= SERVER_ERRORS:
                    raise errors.RespondWithError(UNAVAILABLE)
                if not resp.ok:
                    msg = f"speedrun.com responded with HTTP Status Code {resp.status}"
                    raise errors.ResponseNotOkError(
                        msg, data={"url": url, "params": params, "response": await resp.text()}
                    )
                data = (await resp.json())["data"]
        except aiohttp.ClientConnectionError, TimeoutError:
            raise errors.RespondWithError(UNAVAILABLE) from None

        if len(self._cache) >= MAX_CACHE:
            self._cache = {key: value for key, value in self._cache.items() if value[0] > now}
            if len(self._cache) >= MAX_CACHE:
                self._cache.clear()
        self._cache[key] = (now + ttl, data)
        return data

    async def search_games(self, name: str, *, limit: int = 5) -> list[Game]:
        """Search games by name or abbreviation, best matches first."""
        data = await self._get("/games", {"name": name, "max": str(limit)}, ttl=GAMES_TTL)
        return [Game.from_data(game) for game in data]

    async def find_game(self, name: str) -> Game | None:
        """Find the game named ``name`` or with that abbreviation, else the best match; ``None`` if nothing matches."""
        games = await self.search_games(name)
        return pick_game(games, name) if games else None

    async def categories(self, game: Game) -> list[Category]:
        """Get the game's categories, full-game and individual-level ones."""
        data = await self._get(f"/games/{game.id}/categories", {"embed": "variables"}, ttl=GAMES_TTL)
        return [Category.from_data(category) for category in data]

    async def world_records(self, game: Game, category: Category, values: Mapping[str, str]) -> tuple[list[Run], str]:
        """Get the first-place runs (several when tied) in a category's subcategory, and the leaderboard's link.

        ``values`` picks the subcategory; the ones it leaves out are the category's defaults.
        """
        subcategory = {**category.default_values(), **values}
        params = {
            "top": "1",
            "embed": "players,platforms",
            **{f"var-{key}": value for key, value in subcategory.items()},
        }
        data = await self._get(f"/leaderboards/{game.id}/category/{category.id}", params, ttl=RUNS_TTL)
        users = embedded_users(data)
        platforms = {platform["id"]: platform["name"] for platform in data.get("platforms", {}).get("data", [])}
        runs = [
            Run.from_data(entry["run"], users=users, platforms=platforms)
            for entry in data.get("runs", [])
            if entry.get("place") == 1
        ]
        return runs, data["weblink"]

    async def personal_bests(self, runner: str, game: Game) -> list[PersonalBest]:
        """Get the runner's personal bests in the game, in every category and level.

        A runner speedrun.com doesn't know raises ``BadUserInputError``.
        """
        data = await self._get(
            f"/users/{urllib.parse.quote(runner, safe='')}/personal-bests",
            {"game": game.id, "embed": "players"},
            ttl=RUNS_TTL,
            not_found=f'speedrun.com has no runner "{runner}".',
        )
        return [
            PersonalBest(place=entry["place"], run=Run.from_data(entry["run"], users=embedded_users(entry)))
            for entry in data
        ]
