"""Derived sqlite-vec index of catalogue text vectors, kept beside the catalogue.

``video-vectors.sqlite3`` holds one vector per video, made from the text that
preprocessing stored (description, tags and place). It is rebuildable at any
time: each search re-encodes only videos whose text changed and drops vectors
of videos no longer in the catalogue. The catalogue itself is never modified.
"""

from __future__ import annotations

import hashlib
import re
import sqlite3
from collections.abc import Callable, Iterable
from pathlib import Path, PureWindowsPath
from typing import Self

import numpy as np

from video_metadata.models.video import Video

# vec0 returns at most this many neighbours per query.
MAX_NEIGHBOURS = 4096
_CAMEL = re.compile(r"(?<=[a-z])(?=[A-Z])")


def document_text(video: Video) -> str:
    """Return the stored text that describes a video; empty when nothing is known."""
    folder = PureWindowsPath(video.path).parent.name
    place = _CAMEL.sub(" ", folder.replace("_", " ")).strip()
    parts = [
        video.description or "",
        ", ".join(video.tags),
        ", ".join(value for value in (place, video.state, video.country) if value),
    ]
    if not (video.description or video.tags):
        return ""
    return ". ".join(part.strip().rstrip(".") for part in parts if part.strip())


class VectorIndex:
    """Store and query normalized text vectors with sqlite-vec cosine KNN."""

    def __init__(self, path: Path, model_id: str, dimensions: int) -> None:
        import sqlite_vec

        path.parent.mkdir(parents=True, exist_ok=True)
        self._connection = sqlite3.connect(path, timeout=30)
        self._connection.enable_load_extension(True)
        try:
            sqlite_vec.load(self._connection)
        finally:
            self._connection.enable_load_extension(False)
        self._ensure_schema(model_id, dimensions)

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc) -> None:
        self._connection.close()

    def _ensure_schema(self, model_id: str, dimensions: int) -> None:
        connection = self._connection
        connection.execute(
            "CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL)"
        )
        row = connection.execute("SELECT value FROM meta WHERE key='model'").fetchone()
        with connection:
            if row is None or row[0] != model_id:
                connection.execute("DROP TABLE IF EXISTS vec_documents")
                connection.execute("DROP TABLE IF EXISTS documents")
                connection.execute(
                    "INSERT OR REPLACE INTO meta(key, value) VALUES ('model', ?)", (model_id,)
                )
            connection.execute(
                "CREATE TABLE IF NOT EXISTS documents("
                "id INTEGER PRIMARY KEY, content_hash TEXT NOT NULL UNIQUE, text_sha TEXT NOT NULL)"
            )
            connection.execute(
                "CREATE VIRTUAL TABLE IF NOT EXISTS vec_documents USING vec0("
                f"id integer primary key, embedding float[{int(dimensions)}] distance_metric=cosine)"
            )

    def sync(self, videos: Iterable[Video], encode: Callable[[list[str]], np.ndarray]) -> int:
        """Bring vectors in line with the catalogue; return how many were encoded."""
        wanted = {}
        for video in videos:
            text = document_text(video)
            if text:
                wanted[video.content_hash] = (hashlib.sha256(text.encode()).hexdigest(), text)
        connection = self._connection
        existing = {
            content_hash: (row_id, sha)
            for row_id, content_hash, sha in connection.execute(
                "SELECT id, content_hash, text_sha FROM documents"
            )
        }
        stale = [
            row_id
            for content_hash, (row_id, sha) in existing.items()
            if wanted.get(content_hash, (None,))[0] != sha
        ]
        missing = [
            content_hash
            for content_hash, (sha, _) in wanted.items()
            if existing.get(content_hash, (None, None))[1] != sha
        ]
        vectors = encode([wanted[key][1] for key in missing]) if missing else None
        with connection:
            connection.executemany("DELETE FROM vec_documents WHERE id=?", [(i,) for i in stale])
            connection.executemany("DELETE FROM documents WHERE id=?", [(i,) for i in stale])
            for content_hash, vector in zip(missing, vectors if vectors is not None else []):
                cursor = connection.execute(
                    "INSERT INTO documents(content_hash, text_sha) VALUES (?, ?)",
                    (content_hash, wanted[content_hash][0]),
                )
                connection.execute(
                    "INSERT INTO vec_documents(id, embedding) VALUES (?, ?)",
                    (cursor.lastrowid, np.asarray(vector, dtype=np.float32).tobytes()),
                )
        return len(missing)

    def nearest(self, query: np.ndarray, content_hashes: Iterable[str]) -> dict[str, float]:
        """Return cosine similarity for the closest of ``content_hashes`` to ``query``."""
        connection = self._connection
        connection.execute("CREATE TEMP TABLE IF NOT EXISTS wanted(content_hash TEXT PRIMARY KEY)")
        connection.execute("DELETE FROM wanted")
        connection.executemany(
            "INSERT OR IGNORE INTO wanted VALUES (?)", [(key,) for key in content_hashes]
        )
        count = connection.execute(
            "SELECT count(*) FROM documents JOIN wanted USING(content_hash)"
        ).fetchone()[0]
        if not count:
            return {}
        rows = connection.execute(
            "WITH knn AS (SELECT id, distance FROM vec_documents WHERE embedding MATCH ? AND k = ?"
            " AND id IN (SELECT id FROM documents JOIN wanted USING(content_hash)))"
            " SELECT documents.content_hash, knn.distance FROM knn JOIN documents USING(id)",
            (np.asarray(query, dtype=np.float32).tobytes(), min(count, MAX_NEIGHBOURS)),
        ).fetchall()
        return {content_hash: 1.0 - float(distance) for content_hash, distance in rows}
