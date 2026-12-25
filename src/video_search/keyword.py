"""Ranked keyword matching over catalogue text using an in-memory SQLite FTS5 index.

The index is rebuilt for each search from the selected records, so it never goes
stale and the catalogue stays read-only. Porter stemming matches word forms
("kayaking" finds "kayak"); accent folding matches "Binh" with "Bình".
"""

from __future__ import annotations

import sqlite3
from contextlib import closing

# Column order defines the bm25 weights below.
FIELD_WEIGHTS = {
    "description": 5.0,
    "tags": 4.0,
    "state": 4.0,
    "places": 4.0,
    "country": 3.0,
    "name": 2.0,
    "path": 1.0,
    "device": 1.0,
}
REQUEST_WORDS = frozenset(
    {"find", "me", "show", "get", "footage", "video", "videos", "clip", "clips", "please"}
)
STOPWORDS = REQUEST_WORDS | frozenset(
    {"in", "at", "on", "for", "of", "the", "a", "an", "and", "from", "with"}
)
CONCEPTS = {
    "nature": ("nature", "natural", "landscape", "forest", "mountain", "river", "lake", "waterfall"),
    "drone": ("drone", "aerial", "bird's-eye", "overhead"),
}
MAX_TERMS = 8
_TOKENIZER = "porter unicode61 remove_diacritics 2"


def keyword_scores(documents: dict[str, dict[str, str]], terms: list[str]) -> dict[str, float]:
    """Score documents containing every term (or one of its concept words); higher is better.

    ``documents`` maps a content hash to its text fields named in ``FIELD_WEIGHTS``.
    """
    if not terms or not documents:
        return {}
    if len(terms) > MAX_TERMS:
        raise ValueError(f"Search query must contain at most {MAX_TERMS} meaningful terms.")
    groups = []
    for term in terms:
        alternatives = CONCEPTS.get(term, (term,))
        groups.append("(" + " OR ".join(f'"{word}"' for word in alternatives) + ")")
    columns = ",".join(FIELD_WEIGHTS)
    weights = ",".join(str(weight) for weight in FIELD_WEIGHTS.values())
    with closing(sqlite3.connect(":memory:")) as connection:
        connection.execute(
            f"CREATE VIRTUAL TABLE text USING fts5(key UNINDEXED,{columns},tokenize='{_TOKENIZER}')"
        )
        connection.executemany(
            f"INSERT INTO text VALUES (?{',?' * len(FIELD_WEIGHTS)})",
            [
                (key, *(fields.get(name) or "" for name in FIELD_WEIGHTS))
                for key, fields in documents.items()
            ],
        )
        rows = connection.execute(
            f"SELECT key, -bm25(text,{weights}) FROM text WHERE text MATCH ?",
            (" AND ".join(groups),),
        ).fetchall()
    return {key: float(score) for key, score in rows}
