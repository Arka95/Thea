"""Accent-, case- and spacing-insensitive place keys for query parsing and filters."""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Iterable
from functools import lru_cache

from utils.paths import CONFIG_DIR

PLACE_ALIASES_FILE = CONFIG_DIR / "search" / "place_aliases.json"
MAX_PLACE_WORDS = 4

# Letters that Unicode decomposition does not reduce to ASCII.
_FOLD = str.maketrans({"đ": "d", "Đ": "d", "ø": "o", "ß": "ss", "ł": "l"})
_WORD = re.compile(r"\w+")


def fold(text: str) -> str:
    """Lowercase ``text`` and strip accents, so "Ninh Bình" becomes "ninh binh"."""
    decomposed = unicodedata.normalize("NFKD", text.translate(_FOLD))
    return "".join(char for char in decomposed if not unicodedata.combining(char)).casefold()


def words(text: str) -> list[str]:
    """Return folded words; underscores and punctuation separate words."""
    return [word for word in _WORD.findall(fold(text).replace("_", " "))]


def place_key(text: str) -> str:
    """Return the canonical key for a place name: folded, without spaces, aliases applied."""
    key = "".join(words(text))
    return _aliases().get(key, key)


@lru_cache(maxsize=1)
def _aliases() -> dict[str, str]:
    if not PLACE_ALIASES_FILE.is_file():
        return {}
    data = json.loads(PLACE_ALIASES_FILE.read_text(encoding="utf-8"))
    aliases = data.get("aliases") if isinstance(data, dict) else None
    if not isinstance(aliases, dict) or not all(
        isinstance(name, str) and isinstance(target, str) for name, target in aliases.items()
    ):
        raise ValueError(f"Place aliases must map names to names: {PLACE_ALIASES_FILE}")
    return {"".join(words(name)): "".join(words(target)) for name, target in aliases.items()}


@lru_cache(maxsize=512)
def country_keys(country: str) -> frozenset[str]:
    """Return keys for a country's ISO names, so "Viet Nam" also matches "Vietnam"."""
    keys = {place_key(country)}
    try:
        import pycountry

        match = pycountry.countries.lookup(country)
    except (ImportError, LookupError):
        return frozenset(keys)
    for attribute in ("name", "common_name", "official_name", "alpha_2", "alpha_3"):
        value = getattr(match, attribute, None)
        if value:
            keys.add(place_key(value))
    return frozenset(keys)


def region_keys(country: str | None, state: str | None) -> set[str]:
    """Return keys for a record's indexed country and state."""
    keys = set(country_keys(country)) if country else set()
    if state:
        keys.add(place_key(state))
    return keys


def text_keys(values: Iterable[str]) -> set[str]:
    """Return keys for free-text place evidence such as tags and folder names."""
    return {place_key(value) for value in values if value and words(value)}


def find_places(tokens: list[str], known: set[str]) -> tuple[list[str], list[int]]:
    """Find known places in query words, longest phrase first.

    Returns the matched place keys and the indexes of words that remain.
    """
    matched, used = [], set()
    for size in range(min(MAX_PLACE_WORDS, len(tokens)), 0, -1):
        for start in range(len(tokens) - size + 1):
            span = range(start, start + size)
            if used.intersection(span):
                continue
            key = place_key(" ".join(tokens[start : start + size]))
            if key in known:
                matched.append(key)
                used.update(span)
    return matched, [index for index in range(len(tokens)) if index not in used]
