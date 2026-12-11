# Copyright (C) 2020-present, Irene Adler 💜 (@Aluerie).
# Licensed under MPL-2.0, see the LICENSE file for details.
"""Tests for the speedrun.com client, with answers trimmed from real ones (Super Mario 64)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

import pytest

from shared import errors
from shared.apis import speedrun
from shared.apis.speedrun import Category, Game, SpeedrunClient

if TYPE_CHECKING:
    from .conftest import FakeSession

SM64 = {"id": "o1y9wo6q", "names": {"international": "Super Mario 64"}, "abbreviation": "sm64"}
SAPPHIRE = {"id": "o1y994r6", "names": {"international": "SM64 Sapphire"}, "abbreviation": "sm64sapphire"}
PLATFORM = {
    "id": "e8m7em86",
    "is-subcategory": True,
    "scope": {"type": "global"},
    "values": {
        "default": "9qj7z0oq",
        "values": {"9qj7z0oq": {"label": "N64"}, "jq6540ol": {"label": "VC"}, "5lmoxk01": {"label": "EMU"}},
    },
}
VERIFIED = {  # not a subcategory: left out
    "id": "kn04ewol",
    "is-subcategory": False,
    "scope": {"type": "global"},
    "values": {"default": None, "values": {"5q8e86rq": {"label": "Yes"}}},
}
SIXTEEN_STAR = {
    "id": "n2y55mko",
    "name": "16 Star",
    "type": "per-game",
    "miscellaneous": False,
    "variables": {"data": [PLATFORM, VERIFIED]},
}
CATEGORIES = [
    {
        "id": "wkpoo02r",
        "name": "120 Star",
        "type": "per-game",
        "miscellaneous": False,
        "variables": {"data": [PLATFORM]},
    },
    SIXTEEN_STAR,
    {"id": "7dgrrxk4", "name": "1 Star", "type": "per-game", "miscellaneous": False, "variables": {"data": []}},
    {"id": "xd1rxxrk", "name": "Stage RTA", "type": "per-level", "miscellaneous": False, "variables": {"data": []}},
]
RUN = {
    "id": "y243465z",
    "weblink": "https://www.speedrun.com/sm64/runs/y243465z",
    "players": [{"rel": "user", "id": "jn32931x"}, {"rel": "guest", "name": "Friend"}],
    "date": "2026-07-02",
    "times": {"primary_t": 872.87},
    "system": {"platform": "w89rwelk"},
    "values": {"e8m7em86": "9qj7z0oq", "kn04ewol": "5q8e86rq"},
    "level": None,
    "category": "n2y55mko",
}
PLAYERS = {"data": [{"rel": "user", "id": "jn32931x", "names": {"international": "Suigi"}}]}


@pytest.fixture
def client(session: FakeSession) -> SpeedrunClient:
    return SpeedrunClient(session=cast("Any", session), user_agent="test")


@pytest.mark.parametrize(
    ("seconds", "text"),
    [(3723.45, "1:02:03.450"), (1484.083, "24:44.083"), (59.9, "59.900"), (60, "1:00"), (7, "7")],
)
def test_format_run_time(seconds: float, text: str) -> None:
    assert speedrun.format_run_time(seconds) == text


def test_pick_game_prefers_exact_name_or_abbreviation() -> None:
    games = [Game.from_data(SAPPHIRE), Game.from_data(SM64)]
    assert speedrun.pick_game(games, "sm64").id == SM64["id"]
    assert speedrun.pick_game(games, "Super Mario 64!").id == SM64["id"]
    assert speedrun.pick_game(games, "mario").id == SAPPHIRE["id"]  # nothing exact: the search's best


def test_category_keeps_only_subcategory_variables() -> None:
    category = Category.from_data(SIXTEEN_STAR)
    assert [subcategory.id for subcategory in category.subcategories] == ["e8m7em86"]
    assert category.default_values() == {"e8m7em86": "9qj7z0oq"}
    assert category.labels({"e8m7em86": "9qj7z0oq", "kn04ewol": "5q8e86rq"}) == ["N64"]


@pytest.mark.parametrize(
    ("text", "name", "values"),
    [
        ("", "120 Star", {}),  # the main category
        ("16 star", "16 Star", {}),
        ("16", "16 Star", {}),  # the start of a name
        ("1 star", "1 Star", {}),  # exact beats "16 Star" and "120 Star" starting with "1"
        ("120 star emu", "120 Star", {"e8m7em86": "5lmoxk01"}),
    ],
)
def test_match_category(text: str, name: str, values: dict[str, str]) -> None:
    found = speedrun.match_category([Category.from_data(category) for category in CATEGORIES], text)
    assert found is not None
    assert (found[0].name, found[1]) == (name, values)


def test_match_category_rejects_unknown_words_and_level_categories() -> None:
    categories = [Category.from_data(category) for category in CATEGORIES]
    assert speedrun.match_category(categories, "16 star switch") is None
    assert speedrun.match_category(categories, "stage rta") is None


async def test_world_records_resolve_names_and_pick_the_default_subcategory(
    client: SpeedrunClient, session: FakeSession
) -> None:
    session.add(
        json={
            "data": {
                "weblink": "https://www.speedrun.com/sm64#16_Star",
                "runs": [{"place": 1, "run": RUN}],
                "players": PLAYERS,
                "platforms": {"data": [{"id": "w89rwelk", "name": "Nintendo 64"}]},
            }
        }
    )
    runs, weblink = await client.world_records(Game.from_data(SM64), Category.from_data(SIXTEEN_STAR), {})
    assert session.calls[0][2]["params"]["var-e8m7em86"] == "9qj7z0oq"
    assert weblink == "https://www.speedrun.com/sm64#16_Star"
    [run] = runs
    assert (run.time, run.players, run.platform, str(run.date)) == (
        "14:32.870",
        ["Suigi", "Friend"],
        "Nintendo 64",
        "2026-07-02",
    )


async def test_answers_are_remembered(client: SpeedrunClient, session: FakeSession) -> None:
    session.add(json={"data": [SM64]})
    assert await client.find_game("sm64") == await client.find_game("sm64")
    assert len(session.calls) == 1


async def test_personal_bests_of_a_missing_runner(client: SpeedrunClient, session: FakeSession) -> None:
    session.add(status=404, json={"status": 404, "message": "User nobody could not be found."})
    with pytest.raises(errors.BadUserInputError, match='no runner "nobody"'):
        await client.personal_bests("nobody", Game.from_data(SM64))


async def test_personal_bests(client: SpeedrunClient, session: FakeSession) -> None:
    session.add(json={"data": [{"place": 92, "run": RUN, "players": PLAYERS}]})
    [best] = await client.personal_bests("Suigi", Game.from_data(SM64))
    assert (best.place, best.run.players[0], best.run.platform) == (92, "Suigi", "")


async def test_rate_limit_locks_the_client_out_without_asking_again(
    client: SpeedrunClient, session: FakeSession
) -> None:
    session.add(status=429, text="", headers={"Retry-After": "600"})
    for _ in range(2):
        with pytest.raises(errors.RespondWithError, match=r"slow down, try again in (10|9) minutes"):
            await client.find_game("sm64")
    assert len(session.calls) == 1
