# Copyright (C) 2020-present, Irene Adler 💜 (@Aluerie).
# Licensed under MPL-2.0, see the LICENSE file for details.
"""Tests for the small modules: ``ut``, ``gh``, ``globs`` and ``concepts.logs``."""

import datetime as dt
from typing import TYPE_CHECKING

from loguru import logger

from shared import gh, globs, ut
from shared.concepts import prefixed_logger

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


def test_ni() -> None:
    assert ut.ni([1, 2]) == 1
    assert ut.ni([]) is None
    assert ut.ni(x for x in "ab") == "a"


def test_missing_sentinel() -> None:
    assert not ut.MISSING
    assert ut.MISSING != ut.MISSING
    assert repr(ut.MISSING) == "..."


async def test_measure_time_logs(caplog: pytest.LogCaptureFixture) -> None:
    with ut.measure_time("sync block", logger=logger) as timer:
        pass
    async with ut.measure_time("async block", logger=logger):
        pass
    assert timer.end >= 0
    assert "sync block PT" in caplog.text
    assert "async block PT" in caplog.text


def commit_info(title: str) -> gh.CommitInfo:
    return gh.CommitInfo(
        repo_url="https://github.com/Aluerie/AluBot",
        id="abc1234" + "0" * 33,
        title=title,
        utc_dt=dt.datetime(2026, 12, 20, tzinfo=dt.UTC),
        tz=dt.UTC,
    )


def test_emojified_title() -> None:
    def title(text: str) -> str:
        return commit_info(text).emojified_title

    assert title(":bug: Fix it") == "🐛 Fix it"
    assert title(":not_a_gitmoji: Hm") == ":not_a_gitmoji: Hm"
    assert title("No emoji :bug:") == "No emoji :bug:"  # only at the start


def test_short_and_full_titles() -> None:
    long_title = ":recycle: " + "x" * 60
    info = commit_info(long_title)
    assert info.short_title == long_title[0:50] + "..."
    assert info.emojified_title == "♻️ " + "x" * 40 + "..."
    assert info.emojified_full_title == "♻️ " + "x" * 60
    assert commit_info("Short").short_title == "Short"


def test_commit_urls() -> None:
    info = commit_info("Hi")
    assert info.short_sha2 == "abc1234"
    assert info.repo_name == "AluBot"
    assert info.url == "https://github.com/Aluerie/AluBot/commit/" + info.id


def test_github_url() -> None:
    web = "https://github.com/Aluerie/AluBot"
    assert gh.github_url("https://github.com/Aluerie/AluBot") == web
    assert gh.github_url("https://github.com/Aluerie/AluBot.git\n") == web
    assert gh.github_url("git@github.com:Aluerie/AluBot.git") == web
    assert gh.github_url("git@gh-alias:Aluerie/AluBot") == web


def test_read_commits_file(tmp_path: Path) -> None:
    path = tmp_path / "commits.txt"
    lines = [
        "https://github.com/Aluerie/AluBot",
        "a" * 40 + "\x1f2026-12-20T09:30:00+03:00\x1f:bug: Fix it",
        "b" * 40 + "\x1f2026-12-19T10:00:00+00:00\x1fTitle with \x1f inside",
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    first, second = gh.read_commits_file(path, limit=5)
    assert first.repo_name == "AluBot"
    assert first.id == "a" * 40
    assert first.emojified_title == "🐛 Fix it"
    assert first.utc_dt == dt.datetime(2026, 12, 20, 6, 30, tzinfo=dt.UTC)
    assert first.dt_as_tz.hour == 9
    assert second.title == "Title with \x1f inside"
    assert len(gh.read_commits_file(path, limit=1)) == 1


def test_read_git_repository() -> None:
    commits = gh.read_git_repository("./.git", limit=2)
    assert len(commits) == 2
    assert len(commits[0].id) == 40
    assert commits[0].repo_url.startswith("https://github.com/")


def test_count_lines(tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text("1\n2\n3\n")
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "b.py").write_text("1\n")
    (tmp_path / "notes.txt").write_text("not python\n")
    (tmp_path / ".venv").mkdir()
    (tmp_path / ".venv" / "c.py").write_text("excluded\n")
    assert gh.count_lines(tmp_path) == 4


def test_globs_constants() -> None:
    assert len(globs.DIGITS) == 10
    assert globs.Color.BLACK == 0x000000
    assert globs.Color.WHITE == 0xFFFFFF
    assert all(0 <= color <= 0xFFFFFF for color in globs.Color)


def test_prefixed_logger(caplog: pytest.LogCaptureFixture) -> None:
    prefixed_logger("🍋").info("hello {}", "world")
    assert caplog.messages == ["🍋 hello world"]
