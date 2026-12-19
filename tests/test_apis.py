# Copyright (C) 2020-present, Irene Adler 💜 (@Aluerie).
# Licensed under MPL-2.0, see the LICENSE file for details.
"""General tests for the API clients in ``shared.apis``, with a fake HTTP session (no network)."""

from __future__ import annotations

import asyncio
import datetime as dt
from typing import TYPE_CHECKING, Any

import orjson
import pytest
from steam.ext.dota2 import GameMode, Hero, LobbyType

from shared import errors
from shared.apis import dota2bot, dota2com, steam_web, stv

if TYPE_CHECKING:
    from .conftest import FakeSession


@pytest.fixture(autouse=True)
def no_retry_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    """Don't wait between retry attempts."""
    monkeypatch.setattr(steam_web.SteamWebAPIClient, "SLEEP_BETWEEN_ATTEMPTS", 0)
    monkeypatch.setattr(dota2com.Dota2comClient, "SLEEP_BETWEEN_ATTEMPTS", 0)


# --- STEAM WEB API ----------------------------------------------------------------------------------------------------


async def test_steam_web_returns_json_and_sends_api_key(session: FakeSession) -> None:
    session.add(json={"result": 1})
    client = steam_web.SteamWebAPIClient(api_key="secret", session=session)  # ty: ignore[invalid-argument-type]
    assert await client._get_json("Some/Endpoint/v1", foo="bar") == {"result": 1}
    _, url, kwargs = session.calls[0]
    assert url == "https://api.steampowered.com/Some/Endpoint/v1"
    assert kwargs["params"] == {"key": "secret", "foo": "bar"}


async def test_steam_web_retries_then_gives_up(session: FakeSession) -> None:
    session.add(status=500, text="oops")
    client = steam_web.SteamWebAPIClient(api_key="secret", session=session)  # ty: ignore[invalid-argument-type]
    with pytest.raises(errors.TooManyFailsError) as exc_info:
        await client._get_json("Some/Endpoint/v1")
    assert len(session.calls) == client.MAX_RETRY_ATTEMPTS
    assert isinstance(exc_info.value.__cause__, errors.ResponseNotOkError)


async def test_steam_web_retries_empty_responses(session: FakeSession) -> None:
    session.add(json={}).add(json={"ok": True})
    client = steam_web.SteamWebAPIClient(api_key="k", session=session)  # ty: ignore[invalid-argument-type]
    assert await client._get_json("Some/Endpoint/v1") == {"ok": True}
    assert len(session.calls) == 2


async def test_steam_web_real_time_stats_needs_server_id(session: FakeSession) -> None:
    client = steam_web.SteamWebAPIClient(api_key="k", session=session)  # ty: ignore[invalid-argument-type]
    with pytest.raises(errors.UnsupportedError):
        await client.get_real_time_stats(None)


def real_time_stats_player(account_id: int, team: int) -> dict[str, Any]:
    return {
        "accountid": account_id,
        "name": "",
        "team": team,
        "heroid": 1,
        "level": 1,
        "kill_count": 0,
        "death_count": 0,
        "assists_count": 0,
        "denies_count": 0,
        "lh_count": 0,
        "gold": 0,
        "net_worth": 0,
    }


def real_time_stats(teams: list[dict[str, Any]]) -> Any:
    match = {"match_id": "7", "lobby_type": 7, "game_mode": 22, "start_timestamp": 0}
    return {"match": match, "teams": teams}


def real_time_stats_team(number: int, account_ids: list[int], net_worth: int, score: int) -> dict[str, Any]:
    players = [real_time_stats_player(account_id, number) for account_id in account_ids]
    return {"team_number": number, "net_worth": net_worth, "score": score, "players": players}


def test_real_time_stats_puts_radiant_first() -> None:
    dire = real_time_stats_team(3, [3, 4], net_worth=200, score=2)
    radiant = real_time_stats_team(2, [1, 2], net_worth=100, score=1)
    stats = steam_web.RealTimeStats(real_time_stats([dire, radiant]))
    assert [player.id for player in stats.players] == [1, 2, 3, 4]
    assert (stats.radiant_nw, stats.radiant_score, stats.dire_nw, stats.dire_score) == (100, 1, 200, 2)


def test_real_time_stats_with_a_single_team() -> None:
    # e.g. event games: one team of 4 players
    stats = steam_web.RealTimeStats(real_time_stats([real_time_stats_team(2, [1, 2, 3, 4], net_worth=100, score=1)]))
    assert [player.id for player in stats.players] == [1, 2, 3, 4]
    assert (stats.radiant_nw, stats.radiant_score, stats.dire_nw, stats.dire_score) == (100, 1, None, None)


def test_real_time_stats_game_state() -> None:
    data = real_time_stats([])
    data["match"]["game_state"] = 3
    assert steam_web.RealTimeStats(data).game_state is steam_web.GameState.StrategyTime
    data["match"]["game_state"] = 99  # a phase Valve adds later stays a plain int
    assert steam_web.RealTimeStats(data).game_state == 99
    del data["match"]["game_state"]
    assert steam_web.RealTimeStats(data).game_state is steam_web.GameState.Init


def test_real_time_stats_game_time_and_gold_graph() -> None:
    data = real_time_stats([])
    assert (steam_web.RealTimeStats(data).game_time, steam_web.RealTimeStats(data).gold_graph) == (0, [])
    data["match"]["game_time"] = 600
    data["graph_data"] = {"graph_gold": [0, 150, -300]}
    stats = steam_web.RealTimeStats(data)
    assert (stats.game_time, stats.gold_graph) == (600, [0, 150, -300])


def test_gold_lead_at_spreads_the_graph_over_the_whole_match() -> None:
    data = real_time_stats([])
    data["match"]["game_time"] = 1000
    data["graph_data"] = {"graph_gold": [0, 100, 200, 300, 400, 500, 600, 700, 800, 900, 1000]}
    stats = steam_web.RealTimeStats(data)
    assert stats.gold_lead_at(0) == 0
    assert stats.gold_lead_at(700) == 700
    assert stats.gold_lead_at(1000) == 1000
    assert stats.gold_lead_at(-10) is None  # before the horn
    assert stats.gold_lead_at(1001) is None  # the future

    data["graph_data"] = {"graph_gold": []}
    assert steam_web.RealTimeStats(data).gold_lead_at(500) is None
    data["graph_data"] = {"graph_gold": [5, 5]}
    data["match"]["game_time"] = -30
    assert steam_web.RealTimeStats(data).gold_lead_at(0) is None


async def test_real_time_stats_shares_one_request_and_reuses_it_briefly(
    session: FakeSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    session.add(json=real_time_stats([]))
    client = steam_web.SteamWebAPIClient(api_key="k", session=session)  # ty: ignore[invalid-argument-type]
    first, second = await asyncio.gather(client.get_real_time_stats(1), client.get_real_time_stats(1))
    assert first is second
    assert await client.get_real_time_stats(1) is first  # within the time to live
    assert len(session.calls) == 1

    await client.get_real_time_stats(2)  # another game server
    assert len(session.calls) == 2

    monkeypatch.setattr(steam_web, "REAL_TIME_STATS_TTL", -1)  # every answer is expired now
    assert await client.get_real_time_stats(1) is not first
    assert len(session.calls) == 3


async def test_real_time_stats_failures_are_not_reused(session: FakeSession) -> None:
    session.add(status=500)
    client = steam_web.SteamWebAPIClient(api_key="k", session=session)  # ty: ignore[invalid-argument-type]
    with pytest.raises(errors.TooManyFailsError):
        await client.get_real_time_stats(1)
    session._responses = []
    session.add(json=real_time_stats([]))
    assert (await client.get_real_time_stats(1)).id == 7


async def test_real_time_stats_survives_a_cancelled_caller(session: FakeSession) -> None:
    session.add(json=real_time_stats([]))
    client = steam_web.SteamWebAPIClient(api_key="k", session=session)  # ty: ignore[invalid-argument-type]
    impatient = asyncio.create_task(client.get_real_time_stats(1))
    patient = asyncio.create_task(client.get_real_time_stats(1))
    await asyncio.sleep(0)
    impatient.cancel()
    assert (await patient).id == 7


def test_heroes_are_final_from_pre_game_on() -> None:
    assert not steam_web.GameState.HeroSelection.heroes_are_final
    assert not steam_web.GameState.StrategyTime.heroes_are_final
    assert steam_web.GameState.PreGame.heroes_are_final
    assert steam_web.GameState.GameInProgress.heroes_are_final


# --- DOTA2COM ---------------------------------------------------------------------------------------------------------


async def test_dota2com_hero_list(session: FakeSession) -> None:
    hero = {"id": 1, "name": "npc_dota_hero_antimage", "name_english_loc": "Anti-Mage"}
    session.add(json={"result": {"data": {"heroes": [hero]}}})
    client = dota2com.Dota2comClient(session=session)  # ty: ignore[invalid-argument-type]
    heroes = await client.hero_list()
    assert [(h.id, h.display_name, h.npc_name) for h in heroes] == [(1, "Anti-Mage", "npc_dota_hero_antimage")]


async def test_dota2com_retries_malformed_json(session: FakeSession) -> None:
    session.add(text="<html>not json</html>")
    client = dota2com.Dota2comClient(session=session)  # ty: ignore[invalid-argument-type]
    with pytest.raises(errors.TooManyFailsError):
        await client.item_list()
    assert len(session.calls) == client.MAX_RETRY_ATTEMPTS


async def test_dota2com_retries_until_success(session: FakeSession) -> None:
    session.add(status=500).add(json={"result": {}}).add(text="<html>not json</html>")
    session.add(json={"result": {"data": {"heroes": []}}})
    client = dota2com.Dota2comClient(session=session)  # ty: ignore[invalid-argument-type]
    assert await client.hero_list() == []
    assert len(session.calls) == 4


async def test_dota2com_gives_up_with_the_last_error_as_cause(session: FakeSession) -> None:
    session.add(status=500)
    client = dota2com.Dota2comClient(session=session)  # ty: ignore[invalid-argument-type]
    with pytest.raises(errors.TooManyFailsError) as exc_info:
        await client.hero_list()
    assert isinstance(exc_info.value.__cause__, errors.ResponseNotOkError)


async def test_dota2com_does_not_retry_bugs(session: FakeSession, monkeypatch: pytest.MonkeyPatch) -> None:
    client = dota2com.Dota2comClient(session=session)  # ty: ignore[invalid-argument-type]
    attempts = 0

    async def buggy_invoke(*_: object, **__: object) -> None:
        nonlocal attempts
        attempts += 1
        raise KeyError

    monkeypatch.setattr(client, "_invoke", buggy_invoke)
    with pytest.raises(KeyError):
        await client.hero_list()
    assert attempts == 1


@pytest.mark.parametrize(
    ("response", "error"),
    [
        ({"status": 500}, errors.ResponseNotOkError),
        ({"json": {"result": {}}}, errors.EmptyResponseError),
    ],
)
async def test_dota2com_invoke_errors(
    session: FakeSession,
    response: dict[str, Any],
    error: type[Exception],
) -> None:
    session.add(**response)
    client = dota2com.Dota2comClient(session=session)  # ty: ignore[invalid-argument-type]
    with pytest.raises(error):
        await client._invoke("datafeed/herolist")


# --- DOTA2BOT API -----------------------------------------------------------------------------------------------------


async def test_dota2bot_api_parses_response(session: FakeSession) -> None:
    session.add(json={"id": 7, "name": "Irene"})
    client = dota2bot.Dota2BotAPI(session, "api-key")  # ty: ignore[invalid-argument-type]
    user = await client.get_steam_user(7)
    assert (user.id, user.name) == (7, "Irene")
    _, url, kwargs = session.calls[0]
    assert url.endswith("/steam_user/7")
    assert kwargs["headers"] == {"X-API-Key": "api-key"}


@pytest.mark.parametrize(
    ("status", "response", "message_part"),
    [
        (401, {"detail": "Unauthorized"}, "API key"),
        (404, {"detail": "Friend not found"}, "Friend not found"),
        (422, {"detail": [{"msg": "bad"}]}, "didn't understand"),
        (500, None, "internal error"),
    ],
)
async def test_dota2bot_api_errors_respond_to_user(
    session: FakeSession,
    status: int,
    response: dict[str, object] | None,
    message_part: str,
) -> None:
    if response is None:
        session.add(status=status, text="Internal Server Error")
    else:
        session.add(status=status, json=response)
    client = dota2bot.Dota2BotAPI(session, "api-key")  # ty: ignore[invalid-argument-type]
    with pytest.raises(errors.RespondWithError, match=message_part):
        await client.get_friend(1)


async def test_dota2bot_api_accept_invite_is_a_post_with_the_query(session: FakeSession) -> None:
    session.add(json={"id": 1, "name": "Streamer", "status": "accepted"})
    client = dota2bot.Dota2BotAPI(session, "api-key")  # ty: ignore[invalid-argument-type]
    user = await client.post_accept_invite(friend_id=1, twitch_id="42")
    assert (user.id, user.name, user.status) == (1, "Streamer", dota2bot.LinkStatus.Accepted)
    method, url, kwargs = session.calls[0]
    assert method == "POST"
    assert url.endswith("/accept_invite/")
    assert kwargs["params"] == {"friend_id": 1, "twitch_id": "42"}
    assert kwargs["headers"] == {"X-API-Key": "api-key"}


async def test_dota2bot_api_accept_invite_without_a_status_is_waiting(session: FakeSession) -> None:
    session.add(json={"id": 1, "name": "Streamer"})
    client = dota2bot.Dota2BotAPI(session, "api-key")  # ty: ignore[invalid-argument-type]
    user = await client.post_accept_invite(friend_id=1, twitch_id="42")
    assert user.status == dota2bot.LinkStatus.Waiting


async def test_dota2bot_api_parses_wire_names_into_attributes(session: FakeSession) -> None:
    session.add(
        json={
            "id": 9,
            "game_mode": 23,
            "lobby_type": 0,
            "start_time": "2026-12-09T10:00:00Z",
            "duration": 1800,
            "outcome": 2,
            "radiant_score": 30,
            "dire_score": 10,
            "players": [{"id": 5, "hero_id": 1, "kills": 3, "deaths": 1, "assists": 7}],
        }
    )
    client = dota2bot.Dota2BotAPI(session, "api-key")  # ty: ignore[invalid-argument-type]
    match = await client.get_minimal_match(9)
    assert match.category == dota2bot.Category.Turbo
    assert match.end_dt == dt.datetime(2026, 12, 9, 10, 30, tzinfo=dt.UTC)
    assert match.players[0].hero.name == "AntiMage"
    _, url, _ = session.calls[0]
    assert url.endswith("/minimal/9")


def test_local_models_serialize_to_wire_names() -> None:
    match = dota2bot.PreviousMatch(
        id=1,
        game_mode=GameMode.AllPick,
        lobby_type=LobbyType.Ranked,
        start_dt=dt.datetime(2026, 12, 9, tzinfo=dt.UTC),
        duration=dt.timedelta(minutes=40),
        hero=Hero.try_value(1),
        win=True,
        abandon=False,
    )
    assert match.model_dump(mode="json", by_alias=True) == {
        "id": 1,
        "game_mode": int(GameMode.AllPick),
        "lobby_type": int(LobbyType.Ranked),
        "start_time": "2026-12-09T00:00:00Z",
        "duration": 2400,
        "hero_id": 1,
        "win": True,
        "abandon": False,
    }


async def test_dota2bot_api_session_matches_skips_missing_since(session: FakeSession) -> None:
    session.add(json=[])
    client = dota2bot.Dota2BotAPI(session, "api-key")  # ty: ignore[invalid-argument-type]
    assert await client.get_session_matches("42") == []
    _, _, kwargs = session.calls[0]
    assert kwargs["params"] is None


async def test_dota2bot_api_unexpected_shape_responds_to_user(session: FakeSession) -> None:
    session.add(json={"id": "not a number"})
    client = dota2bot.Dota2BotAPI(session, "api-key")  # ty: ignore[invalid-argument-type]
    with pytest.raises(errors.RespondWithError, match="doesn't match"):
        await client.get_steam_user(1)


# --- 7TV --------------------------------------------------------------------------------------------------------------


def make_stv_client(session: FakeSession) -> stv.StvClient:
    return stv.StvClient(bot_7tv_user_id="bot", bearer_token="token", session=session)  # ty: ignore[invalid-argument-type]


async def test_stv_invoke_returns_data(session: FakeSession) -> None:
    session.add(json={"data": {"emotes": {"emote": {"id": "e1"}}}})
    client = make_stv_client(session)
    assert await client.invoke("query Q { emotes }", {}) == {"emotes": {"emote": {"id": "e1"}}}
    _, _, kwargs = session.calls[0]
    assert kwargs["headers"] == {"Authorization": "Bearer token"}


GQL_ERRORS = [{"message": "BAD_REQUEST emote not found in set", "extensions": {"code": "BAD_REQUEST"}}]


@pytest.mark.parametrize(
    ("status", "payload", "error_cls"),
    [
        (200, {"data": None, "errors": GQL_ERRORS}, stv.InvokeQueryError),
        (200, {"data": {"partial": None}, "errors": GQL_ERRORS}, stv.InvokeQueryError),
        (200, {"status": "Unauthorized", "error_code": 1000}, stv.UnauthorizedError),
        (200, {"something": "else"}, errors.SomethingWentWrongError),
        (503, {"oops": True}, stv.ServiceError),
    ],
)
async def test_stv_invoke_errors(
    session: FakeSession,
    status: int,
    payload: dict[str, object],
    error_cls: type[Exception],
) -> None:
    session.add(status=status, json=payload)
    with pytest.raises(error_cls):
        await make_stv_client(session).invoke("query Q { a }", {})


async def test_stv_upload_emote_returns_the_new_emote(session: FakeSession) -> None:
    session.add(status=201, json={"emote_id": "new"})
    emote = await make_stv_client(session).upload_emote("BexBogg", b"png", tags=["dota"])
    assert emote.id == "new"
    method, url, kwargs = session.calls[0]
    assert (method, url) == ("POST", "https://api.7tv.app/v4/emotes")
    assert kwargs["headers"] == {"Authorization": "Bearer token"}
    fields = {options["name"]: value for options, _, value in kwargs["data"]._fields}
    assert fields["file"] == b"png"
    assert orjson.loads(fields["metadata"]) == {
        "name": "BexBogg",
        "tags": ["dota"],
        "default_zero_width": False,
        "private": False,
    }


@pytest.mark.parametrize(
    ("status", "payload", "error_cls"),
    [
        (400, {"error": "invalid emote name"}, stv.UnsatisfyingResultError),
        (401, {"error": "unauthorized"}, stv.UnauthorizedError),
        (403, {"error": "you do not have permission to upload emotes"}, stv.LackingPrivilegesError),
        (500, {"error": "transaction failed"}, stv.ServiceError),
    ],
)
async def test_stv_upload_emote_errors(
    session: FakeSession,
    status: int,
    payload: dict[str, object],
    error_cls: type[Exception],
) -> None:
    session.add(status=status, json=payload)
    with pytest.raises(error_cls):
        await make_stv_client(session).upload_emote("BexBogg", b"png")


def stv_editor(state: str, name: str, *connections: tuple[str, str]) -> dict[str, object]:
    """An entry of ``userByConnection.editors``, shaped like 7TV's: ``connections`` are (platform, ID) pairs."""
    return {
        "state": state,
        "editor": {
            "mainConnection": {"platformDisplayName": name},
            "connections": [{"platform": platform, "platformId": id_} for platform, id_ in connections],
        },
    }


async def test_stv_fetch_editors_keeps_accepted_ones_with_all_their_twitch_accounts(session: FakeSession) -> None:
    editors = [
        stv_editor("ACCEPTED", "PotatBotat", ("TWITCH", "1"), ("TWITCH", "2"), ("KICK", "3")),
        stv_editor("PENDING", "NotYet", ("TWITCH", "4")),
        {"state": "ACCEPTED", "editor": None},  # a deleted 7TV account
    ]
    session.add(json={"data": {"users": {"userByConnection": {"editors": editors}}}})
    result = await make_stv_client(session).create_partial_user("42").fetch_editors()
    assert result == [stv.Editor(name="PotatBotat", twitch_ids=["1", "2"])]


async def test_stv_fetch_editors_of_a_user_not_on_7tv(session: FakeSession) -> None:
    session.add(json={"data": {"users": {"userByConnection": None}}})
    with pytest.raises(stv.UnsatisfyingResultError, match="isn't linked to 7TV"):
        await make_stv_client(session).create_partial_user("42").fetch_editors()


async def test_stv_owned_session_is_created_lazily_and_closed() -> None:
    client = stv.StvClient(bot_7tv_user_id="bot")  # outside of any request, no session yet
    assert client._session is None
    session = client.session
    assert client.session is session
    await client.close()
    assert session.closed


async def test_stv_does_not_close_foreign_session(session: FakeSession) -> None:
    await make_stv_client(session).close()
    assert not session.closed


def test_stv_cdn_url() -> None:
    emote = stv.PartialEmote(None, "abc")  # ty: ignore[invalid-argument-type]
    assert emote.cdn_url() == "https://cdn.7tv.app/emote/abc/4x.webp"
    assert emote.cdn_url("avif") == "https://cdn.7tv.app/emote/abc/4x.avif"
    assert emote.url() == "7tv.app/emotes/abc"
