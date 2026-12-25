"""Search the video catalogue using only what preprocessing stored in it.

Place names in the query ("kayaking in Ninh Binh") become filters on indexed
country, state and folder names, matched by place key so "Viet Nam" equals
"Vietnam". The remaining words are ranked two ways over stored text
(descriptions, tags, places, file names): by keywords, and by meaning with a
local text-embedding model whose vectors live in a sqlite-vec index. The two
rankings are merged with reciprocal-rank fusion. Search never opens videos.
"""

from __future__ import annotations

import datetime
import logging
import sqlite3
from contextlib import closing
from pathlib import Path, PureWindowsPath

from video_metadata.catalogue import schema_is_current
from video_metadata.models.video import Video
from utils.settings import (
    get_catalogue_path,
    get_search_settings,
    get_vector_index_path,
)
from video_search.encoder import load_encoder
from video_search.keyword import FIELD_WEIGHTS, STOPWORDS, keyword_scores
from video_search.places import (
    country_keys,
    find_places,
    place_key,
    region_keys,
    text_keys,
    words,
)
from video_search.vectors import VectorIndex

logger = logging.getLogger("thea")

MAX_LIMIT = 100
RRF_K = 60


def search_videos(
    query: str,
    limit: int = 20,
    *,
    country: str | None = None,
    place: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
) -> dict:
    """Search indexed videos by meaning, keywords, places and recording dates.

    A query of only places or filters lists matching videos by recording time.
    When the semantic model is unavailable, results come from keywords alone and
    ``semantic.reason`` says why.
    """
    if not 1 <= limit <= MAX_LIMIT:
        raise ValueError(f"Search limit must be between 1 and {MAX_LIMIT}.")
    start, end = _parse_date(date_from, "date_from"), _parse_date(date_to, "date_to")
    if start and end and start > end:
        raise ValueError("date_from must not be after date_to.")
    filters = {"country": country, "place": place, "date_from": start, "date_to": end}
    db = Path(get_catalogue_path())
    response = {"db": str(db), "query": query, "filters": filters}
    records = _read_videos(db)
    if records is None:
        return {**response, "semantic": {"status": "no catalogue"}, "total": 0, "results": []}

    candidates = [video for video in records if _passes(video, country, place, start, end)]
    known = set().union(*(_query_place_keys(video) for video in candidates)) - STOPWORDS
    tokens = words(query)
    places, remaining = find_places(tokens, known)
    filters["places"] = places
    candidates = [video for video in candidates if set(places) <= _place_keys(video)]
    leftover = [tokens[index] for index in remaining]
    terms = list(dict.fromkeys(word for word in leftover if word not in STOPWORDS))
    if not terms and not places and not any((country, place, start, end)):
        raise ValueError("Search query must contain a descriptive or location term.")

    by_hash = {video.content_hash: video for video in candidates}
    keyword, semantic, status = {}, {}, {"status": "not requested"}
    if terms:
        keyword = keyword_scores(_documents(candidates), terms)
        if candidates:
            semantic, status = _semantic(records, list(by_hash), " ".join(terms))
        scores = _fuse([keyword, semantic])
        order = sorted(scores, key=lambda key: (-scores[key], by_hash[key].path))
    else:
        ordered = sorted(candidates, key=lambda video: (video.creation_time or "", video.path))
        order = [video.content_hash for video in ordered]
        scores = dict.fromkeys(order, 0.0)
    results = [
        {
            **by_hash[key].to_dict(),
            "score": round(scores[key], 6),
            "exists": Path(by_hash[key].path).is_file(),
            "matches": {
                "keyword": _rounded(keyword.get(key)),
                "semantic": _rounded(semantic.get(key)),
            },
        }
        for key in order[:limit]
    ]
    return {**response, "semantic": status, "total": len(order), "results": results}


def _semantic(records: list[Video], hashes: list[str], text: str) -> tuple[dict, dict]:
    """Return similarities at or above the configured minimum, plus a status report."""
    settings = get_search_settings()
    try:
        encoder = load_encoder(settings["model"])
        with VectorIndex(
            Path(get_vector_index_path()), encoder.model_id, encoder.dimensions
        ) as index:
            encoded = index.sync(records, encoder.encode)
            similarity = index.nearest(encoder.encode([text])[0], hashes)
    except (ImportError, OSError, LookupError, AttributeError, sqlite3.Error) as error:
        logger.info("Semantic search skipped: %s", error)
        return {}, {"status": "unavailable", "reason": str(error)}
    threshold = settings["min_similarity"]
    kept = {key: value for key, value in similarity.items() if value >= threshold}
    status = {
        "status": "ok",
        "model": encoder.model_id,
        "text": text,
        "min_similarity": threshold,
        "newly_encoded": encoded,
    }
    return kept, status


def _fuse(rankings: list[dict[str, float]]) -> dict[str, float]:
    """Combine rankings with reciprocal-rank fusion; each maps a key to its score."""
    fused: dict[str, float] = {}
    for ranking in rankings:
        for rank, key in enumerate(sorted(ranking, key=lambda item: -ranking[item]), 1):
            fused[key] = fused.get(key, 0.0) + 1.0 / (RRF_K + rank)
    return fused


def _rounded(value: float | None) -> float | None:
    return None if value is None else round(value, 4)


def _parse_date(value: str | None, name: str) -> str | None:
    if value is None:
        return None
    try:
        return datetime.date.fromisoformat(value).isoformat()
    except ValueError as error:
        raise ValueError(f"{name} must be a YYYY-MM-DD date.") from error


def _read_videos(db: Path) -> list[Video] | None:
    if not db.is_file():
        return None
    with closing(sqlite3.connect(f"{db.resolve().as_uri()}?mode=ro", uri=True)) as connection:
        connection.row_factory = sqlite3.Row
        columns = {row[1] for row in connection.execute("PRAGMA table_info(videos)")}
        if not columns:
            return None
        if not schema_is_current(columns):
            raise ValueError("Catalogue schema needs migration; run index or importindex first.")
        rows = connection.execute(
            f"SELECT {','.join(Video.__dataclass_fields__)} FROM videos"
        ).fetchall()
    return [Video.from_dict(dict(row)) for row in rows]


def _folder_keys(path: str) -> set[str]:
    """Return keys for each folder name and its leading words, so "Bali_2024_07" gives "bali"."""
    keys = set()
    for folder in PureWindowsPath(path).parent.parts[1:]:
        keys |= text_keys([folder])
        tokens = words(folder)
        leading = next((i for i, word in enumerate(tokens) if word.isdigit()), len(tokens))
        if 0 < leading < len(tokens):
            keys.add(place_key(" ".join(tokens[:leading])))
    return keys


def _place_keys(video: Video) -> set[str]:
    """Return every place key a record carries: country, state, tags and folder names."""
    return _query_place_keys(video) | text_keys(video.tags)


def _query_place_keys(video: Video) -> set[str]:
    """Return keys a query word may name as a place: country, state and folder names.

    Tags are excluded because they mostly name subjects ("temple", "beach").
    """
    return region_keys(video.country, video.state) | _folder_keys(video.path)


def _passes(
    video: Video, country: str | None, place: str | None, start: str | None, end: str | None
) -> bool:
    if country and not (video.country and country_keys(country) & country_keys(video.country)):
        return False
    if place and not ({place_key(place)} | country_keys(place)) & _place_keys(video):
        return False
    day = (video.creation_time or "")[:10]
    if (start or end) and not day:
        return False
    return not ((start and day < start) or (end and day > end))


def _documents(videos: list[Video]) -> dict[str, dict[str, str]]:
    documents = {}
    for video in videos:
        fields = {name: getattr(video, name, None) for name in FIELD_WEIGHTS if name != "places"}
        fields["tags"] = " ".join(video.tags)
        fields["places"] = " ".join(sorted(_place_keys(video)))
        documents[video.content_hash] = {key: str(value or "") for key, value in fields.items()}
    return documents
