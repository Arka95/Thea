"""Search the itinerary-based mock catalogue (resources/mock_travel_videos.csv)."""

import os
import sqlite3
from contextlib import closing
from pathlib import PureWindowsPath

import pytest

from video_metadata.storage.sqlite_store import SQLiteStore
from video_search.search import search_videos
from video_search.vectors import document_text


def _names(result):
    return [item["name"] for item in result["results"]]


def _matching(library, word, folder=None):
    """Names of videos whose stored description or tags mention ``word``."""
    return {
        video.name
        for video in library
        if word in f"{video.description or ''} {' '.join(video.tags)}".lower()
        and (folder is None or PureWindowsPath(video.path).parent.name == folder)
    }


def test_query_places_use_aliases_accents_folders_and_country_spellings(library):
    result = search_videos("kayaking in ningbinh", limit=100)

    assert result["filters"]["places"] == ["ninhbinh"]
    assert set(_names(result)) == _matching(library, "kayak", "NinhBinh")
    vietnam = search_videos("Vietnam", limit=100)
    assert vietnam["total"] == sum(
        video.country == "Viet Nam" or "\\Vietnam_2025_03\\" in video.path for video in library
    )
    korea = search_videos("Korea", limit=100)
    assert korea["total"] == sum("\\Korea_2024_10\\" in video.path for video in library)
    hakone = search_videos("onsen in Hakone", limit=100)
    assert hakone["filters"]["places"] == ["hakone"]
    assert set(_names(hakone)) == _matching(library, "onsen", "Hakone")


def test_semantic_search_finds_related_words_that_keywords_miss(library):
    result = search_videos("paddling", limit=100)

    assert result["semantic"]["status"] == "ok"
    assert set(_names(result)) == _matching(library, "kayak")
    assert all(item["matches"]["keyword"] is None for item in result["results"])
    bali = search_videos("monkeys in Bali", limit=100)
    assert set(_names(bali)) == _matching(library, "macaque")


def test_keyword_matches_rank_above_meaning_only_matches(library):
    result = search_videos("street food", limit=100)

    keyword = [item["matches"]["keyword"] is not None for item in result["results"]]
    assert keyword[0] and not keyword[-1]
    assert keyword == sorted(keyword, reverse=True)


def test_filters_narrow_by_country_folder_place_and_recording_date(library):
    day = "2024-11-05"
    result = search_videos("temple", limit=100, country="TH", date_from=day, date_to=day)

    expected = {
        video.name
        for video in library
        if video.country == "Thailand"
        and video.creation_time.startswith(day)
        and "temple" in " ".join(video.tags).lower()
    }
    assert expected and set(_names(result)) == expected
    hakone = search_videos("", limit=100, place="Hakone")
    assert hakone["total"] == sum("\\Hakone\\" in video.path for video in library)
    with pytest.raises(ValueError, match="YYYY-MM-DD"):
        search_videos("temple", date_from="March 2025")
    with pytest.raises(ValueError, match="after"):
        search_videos("temple", date_from="2025-03-02", date_to="2025-03-01")


def test_missing_model_falls_back_to_stemmed_keywords(library, monkeypatch):
    def unavailable(name):
        raise ImportError("Semantic search needs the search extra")

    monkeypatch.setattr("video_search.search.load_encoder", unavailable)
    result = search_videos("kayaks", limit=100)

    assert result["semantic"]["status"] == "unavailable"
    assert set(_names(result)) == _matching(library, "kayak")
    assert search_videos("paddling")["total"] == 0


def test_vector_index_follows_catalogue_changes(library, catalogue_path, encoder):
    described = [video for video in library if document_text(video)]
    first = search_videos("paddling")
    assert first["semantic"]["newly_encoded"] == len(described) == encoder.encoded - 1
    assert search_videos("paddling")["semantic"]["newly_encoded"] == 0

    changed, removed = described[0], described[1]
    changed.description = "Paddling a canoe at dawn."
    with SQLiteStore(str(catalogue_path)) as store:
        store.save(changed)
    with closing(sqlite3.connect(catalogue_path)) as connection, connection:
        connection.execute("DELETE FROM videos WHERE content_hash=?", (removed.content_hash,))
    result = search_videos("paddling", limit=100)

    assert result["semantic"]["newly_encoded"] == 1
    assert changed.name in _names(result)
    vectors = catalogue_path.with_name("video-vectors.sqlite3")
    with closing(sqlite3.connect(vectors)) as connection:
        hashes = {row[0] for row in connection.execute("SELECT content_hash FROM documents")}
    assert removed.content_hash not in hashes and len(hashes) == len(described) - 1


def test_quotes_and_operators_are_plain_query_text(library):
    assert search_videos("Bali' OR '1'='1")["total"] == 0
    result = search_videos('kayak" OR "x', limit=100)
    assert set(_names(result)) <= _matching(library, "kayak")


def test_search_rejects_invalid_requests(library):
    with pytest.raises(ValueError, match="limit"):
        search_videos("kayak", limit=0)
    with pytest.raises(ValueError, match="descriptive or location term"):
        search_videos("find me the videos")


@pytest.mark.skipif(
    not os.environ.get("THEA_SEARCH_MODELS_DIR"),
    reason="Real model test; set THEA_SEARCH_MODELS_DIR to a folder for the downloaded model.",
)
@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("paddling", "kayak"),
        ("underwater sea life", "diving"),
        ("eating street food at night", "street food"),
        ("elephant bathing", "elephants"),
        ("monkeys in Bali", "macaques"),
        ("volcano sunrise hike", "batur"),
    ],
)
def test_real_model_ranks_by_meaning(library, monkeypatch, query, expected):
    from video_search import encoder

    monkeypatch.setattr(encoder, "get_models_dir", lambda: os.environ["THEA_SEARCH_MODELS_DIR"])
    monkeypatch.setattr("video_search.search.load_encoder", encoder.load_encoder)
    result = search_videos(query, limit=3)

    assert result["semantic"]["status"] == "ok"
    texts = [f"{item['description']} {item['tags']}".lower() for item in result["results"]]
    assert any(expected in text for text in texts)
