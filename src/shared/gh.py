# Copyright (C) 2020-present, Irene Adler 💜 (@Aluerie).
# Licensed under MPL-2.0, see the LICENSE file for details.
"""Git, GitHub and some file/code counting Utilities."""

from __future__ import annotations

import datetime as dt
import itertools
import re
from dataclasses import dataclass
from pathlib import Path

import pygit2
from pygit2.enums import SortMode

__all__ = (
    "count_lines",
    "emojify",
    "get_last_commit",
    "get_latest_commits",
    "github_url",
)


GITMOJI_MAPPING = {
    # I freaking love https://gitmoji.dev/specification commit format
    # Even though, it's quite silly.
    # This mapping was made by doing `{g["code"]: g["emoji"] for g in GITMOJIS["gitmojis"]}` where
    # GITEMOJIS is from
    # https://github.com/carloscuesta/gitmoji/blob/master/packages/gitmojis/src/gitmojis.json
    # Last updated: 29/Sep/26
    ":art:": "🎨",
    ":zap:": "⚡️",
    ":fire:": "🔥",
    ":bug:": "🐛",
    ":ambulance:": "🚑️",
    ":sparkles:": "✨",
    ":memo:": "📝",
    ":rocket:": "🚀",
    ":lipstick:": "💄",
    ":tada:": "🎉",
    ":white_check_mark:": "✅",
    ":lock:": "🔒️",
    ":closed_lock_with_key:": "🔐",
    ":bookmark:": "🔖",
    ":rotating_light:": "🚨",
    ":construction:": "🚧",
    ":green_heart:": "💚",
    ":arrow_down:": "⬇️",
    ":arrow_up:": "⬆️",
    ":pushpin:": "📌",
    ":construction_worker:": "👷",
    ":chart_with_upwards_trend:": "📈",
    ":recycle:": "♻️",
    ":heavy_plus_sign:": "➕",
    ":heavy_minus_sign:": "➖",
    ":wrench:": "🔧",
    ":hammer:": "🔨",
    ":globe_with_meridians:": "🌐",
    ":pencil2:": "✏️",
    ":poop:": "💩",
    ":rewind:": "⏪️",
    ":twisted_rightwards_arrows:": "🔀",
    ":package:": "📦️",
    ":alien:": "👽️",
    ":truck:": "🚚",
    ":page_facing_up:": "📄",
    ":boom:": "💥",
    ":bento:": "🍱",
    ":wheelchair:": "♿️",
    ":bulb:": "💡",
    ":beers:": "🍻",
    ":speech_balloon:": "💬",
    ":card_file_box:": "🗃️",
    ":loud_sound:": "🔊",
    ":mute:": "🔇",
    ":busts_in_silhouette:": "👥",
    ":children_crossing:": "🚸",
    ":building_construction:": "🏗️",
    ":iphone:": "📱",
    ":clown_face:": "🤡",
    ":egg:": "🥚",
    ":see_no_evil:": "🙈",
    ":camera_flash:": "📸",
    ":alembic:": "⚗️",
    ":mag:": "🔍️",
    ":label:": "🏷️",
    ":seedling:": "🌱",
    ":triangular_flag_on_post:": "🚩",
    ":goal_net:": "🥅",
    ":dizzy:": "💫",
    ":wastebasket:": "🗑️",
    ":passport_control:": "🛂",
    ":adhesive_bandage:": "🩹",
    ":monocle_face:": "🧐",
    ":coffin:": "⚰️",
    ":test_tube:": "🧪",
    ":necktie:": "👔",
    ":stethoscope:": "🩺",
    ":bricks:": "🧱",
    ":technologist:": "🧑\u200d💻",
    ":money_with_wings:": "💸",
    ":thread:": "🧵",
    ":safety_vest:": "🦺",
    ":airplane:": "✈️",
    ":t-rex:": "🦖",
}


def emojify(title: str) -> str:
    """Replace a leading gitmoji code like ":tada:" in a commit title with its unicode emoji.

    Unknown codes, and codes anywhere but at the start, are left as they are.
    """
    return re.sub(
        pattern=r"^(?P<emoji_code>:[\w_-]+:)",
        repl=lambda mo: GITMOJI_MAPPING.get(mo.group("emoji_code"), mo.group("emoji_code")),
        string=title,
    )


COMMITS_FILE = Path("commits.txt")
"""The latest commits, written into the Docker image at build time (the image has no ``.git``).

Line 1 is the ``origin`` URL, then one line per commit, newest first: ``%H``, ``%cI`` and ``%s`` of ``git log``,
separated by ``\\x1f`` (the ASCII unit separator, which commit titles don't contain).
"""


def github_url(remote_url: str) -> str:
    """Turn a git remote URL into the repository's web URL.

    SSH remotes, also through a host alias from ``~/.ssh/config`` (``git@github.com:o/r``, ``git@gh-alias:o/r``),
    become ``https://github.com/o/r``; a trailing ``.git`` is dropped.
    """
    url = re.sub(r"^[\w.-]+@[\w.-]+:", "https://github.com/", remote_url.strip())
    return url.removesuffix("/").removesuffix(".git")


@dataclass
class CommitInfo:
    """Commit Information dataclass."""

    repo_url: str
    """The repository's web URL, like ``https://github.com/Aluerie/AluBot``."""
    id: str
    """The full commit hash."""
    title: str
    """The commit message's first line, in full."""
    utc_dt: dt.datetime
    tz: dt.tzinfo

    @property
    def short_sha2(self) -> str:
        """The first 7 characters of the commit hash."""
        return self.id[0:7]

    @property
    def repo_name(self) -> str:
        """The repository's name, like ``AluBot``."""
        return self.repo_url.rsplit("/", 1)[-1]

    @property
    def short_title(self) -> str:
        """The commit message's first line, cut to 50 characters plus "..." when it's longer."""
        return self.title[0:50] + "..." if len(self.title) > 50 else self.title

    @property
    def emojified_title(self) -> str:
        """Emojified commit's short title.

        If title contains ":some_emoji_name:" then this replaces it with a corresponding unicode character
        (from gitmojis).

        Examples
        --------
        Commit's title: ':tada: Testing' -> `.emojified_title`: '🎉 Testing'
        """
        return emojify(self.short_title)

    @property
    def emojified_full_title(self) -> str:
        """Emojified commit's full title: the first line of its message, never cut.

        A leading ":some_emoji_name:" is replaced with the corresponding unicode character (from gitmojis).
        """
        return emojify(self.title)

    @property
    def dt_as_tz(self) -> dt.datetime:
        """Datetime `self.utc_dt` (UTC commit time creation) as `.astimezone`."""
        return self.utc_dt.astimezone(self.tz)

    @property
    def url(self) -> str:
        """Commit's url."""
        return f"{self.repo_url}/commit/{self.id}"


def read_commits_file(path: Path, limit: int) -> list[CommitInfo]:
    """Read up to `limit` commits from a `COMMITS_FILE`."""
    remote, *lines = path.read_text(encoding="utf-8").splitlines()
    repo_url = github_url(remote)
    commits: list[CommitInfo] = []
    for line in lines[:limit]:
        sha, iso_time, title = line.split("\x1f", 2)
        committed_at = dt.datetime.fromisoformat(iso_time)
        commits.append(
            CommitInfo(
                repo_url=repo_url,
                id=sha,
                title=title,
                utc_dt=committed_at.astimezone(dt.UTC),
                tz=committed_at.tzinfo or dt.UTC,  # `%cI` always has an offset
            )
        )
    return commits


def read_git_repository(path: str, limit: int) -> list[CommitInfo]:
    """Read up to `limit` commits from a git checkout, starting at its HEAD."""
    repo = pygit2.repository.Repository(path)
    repo_url = github_url(repo.remotes["origin"].url or "")
    commits: list[CommitInfo] = []
    for commit in itertools.islice(repo.walk(repo.head.target, SortMode.TOPOLOGICAL), limit):
        title, _, _ = commit.message.partition("\n")
        commits.append(
            CommitInfo(
                repo_url=repo_url,
                id=str(commit.id),
                title=title,
                utc_dt=dt.datetime.fromtimestamp(commit.commit_time, dt.UTC),
                tz=dt.timezone(dt.timedelta(minutes=commit.commit_time_offset)),
            )
        )
    return commits


def get_latest_commits(limit: int = 5) -> list[CommitInfo]:
    """Get the latest commits of the code the bot runs, newest first.

    In Docker they come from the image's `COMMITS_FILE`, otherwise from the checkout in the current folder.
    """
    if COMMITS_FILE.exists():
        return read_commits_file(COMMITS_FILE, limit)
    return read_git_repository("./.git", limit)


def get_last_commit() -> CommitInfo:
    """Get the commit the bot runs."""
    return next(iter(get_latest_commits(1)))


EXCLUDED_DIRS = frozenset({".git", ".venv", "venv", "env", "__pycache__", ".pytest_cache", ".ruff_cache"})


def count_lines(root: str | Path = ".") -> int:
    """Count all lines in .py files under `root`."""
    total = 0
    for dirpath, dirnames, filenames in Path(root).walk():
        dirnames[:] = [d for d in dirnames if d not in EXCLUDED_DIRS]
        for name in filenames:
            if name.endswith(".py"):
                try:
                    with (dirpath / name).open("rb") as f:
                        total += sum(1 for _ in f)
                except OSError:
                    continue
    return total
