# Copyright (C) 2020-present, Irene Adler 💜 (@Aluerie).
# Licensed under MPL-2.0, see the LICENSE file for details.
"""Fuzzy string matching utilities.

Only the regex "subsequence" search lives here: for similarity scores (``ratio``, ``extract_one``, etc.)
use `rapidfuzz <https://github.com/rapidfuzz/RapidFuzz>`_ directly.

References
----------
* ``fuzzy.py`` file from RoboDanny (MPL v2 license):
  https://github.com/Rapptz/RoboDanny/blob/rewrite/cogs/utils/fuzzy.py
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Literal, overload

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable


__all__ = (
    "find_one",  # regex, only one match
    "finder",  # regex
)


@overload
def finder[T](
    text: str, collection: Iterable[T], *, key: Callable[[T], str] | None = ..., raw: Literal[True]
) -> list[tuple[int, int, T]]: ...


@overload
def finder[T](
    text: str, collection: Iterable[T], *, key: Callable[[T], str] | None = ..., raw: Literal[False]
) -> list[T]: ...


@overload
def finder[T](
    text: str, collection: Iterable[T], *, key: Callable[[T], str] | None = ..., raw: bool = ...
) -> list[T]: ...


def finder[T](
    text: str, collection: Iterable[T], *, key: Callable[[T], str] | None = None, raw: bool = False
) -> list[tuple[int, int, T]] | list[T]:
    """Find best matches using regex."""
    suggestions: list[tuple[int, int, T]] = []
    text = str(text)
    pat = ".*?".join(map(re.escape, text))
    regex = re.compile(pat, flags=re.IGNORECASE)
    for item in collection:
        to_search = key(item) if key else str(item)
        r = regex.search(to_search)
        if r:
            suggestions.append((len(r.group()), r.start(), item))

    def sort_key(tup: tuple[int, int, T]) -> tuple[int, int, str | T]:
        if key:
            return tup[0], tup[1], key(tup[2])
        return tup

    if raw:
        return sorted(suggestions, key=sort_key)
    return [z for _, _, z in sorted(suggestions, key=sort_key)]


def find_one(text: str, collection: Iterable[str], *, key: Callable[[str], str] | None = None) -> str | None:
    """Find one single best match using regex."""
    try:
        return finder(text, collection, key=key)[0]
    except IndexError:
        return None
