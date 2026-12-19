# Copyright (C) 2020-present, Irene Adler 💜 (@Aluerie).
# Licensed under MPL-2.0, see the LICENSE file for details.
"""Tests for ``shared.fuzzy``."""

from shared import fuzzy

HEROES = ["Anti-Mage", "Axe", "Bane", "Crystal Maiden", "Dark Willow", "Dawnbreaker"]


def test_finder() -> None:
    # case-insensitive, the shortest match comes first: "Daw" in Dawnbreaker beats "Dark W" in Dark Willow
    assert fuzzy.finder("dw", HEROES) == ["Dawnbreaker", "Dark Willow"]
    assert fuzzy.find_one("cm", HEROES) == "Crystal Maiden"
    assert fuzzy.find_one("zzz", HEROES) is None
