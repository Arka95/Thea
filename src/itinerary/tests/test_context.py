"""Exercise itinerary enrichment and recording-context selection with controlled inputs.

Fake search responses and temporary catalogues make date conversion, geographic thresholds,
ambiguity and citation validation reproducible across test environments.
"""

from datetime import datetime
from pathlib import Path
from unittest.mock import Mock

import pytest

from itinerary.enrichment import ItineraryEnricher
from itinerary.matching import ItineraryMatcher, MediaCapture
from itinerary.models import (
    Itinerary,
    ItineraryActivity,
    ItineraryDay,
    ItineraryEnrichment,
)
from tools.models.video import Video
from tools.storage.sqlite_store import SQLiteStore


def trip():
    """Provide one dated base-city plan with morning and night entries for matching cases."""
    return Itinerary(
        timezone="Asia/Kolkata",
        days=[
            ItineraryDay(
                date="2026-09-03",
                morning="Local market walk",
                night="Observe stars",
                location_base_name="Leh",
                location_base_coordinates=(34.15, 77.58),
            )
        ],
    )


def test_match_uses_local_date_and_period_and_reports_only_candidate_context():
    """Assert local-date and period selection for a recording crossing midnight in UTC."""
    itinerary = trip()
    capture = MediaCapture(datetime.fromisoformat("2026-09-02T23:45:00+00:00"), (34.15, 77.58))
    match = ItineraryMatcher().match(itinerary, capture)
    assert match.status == "matched"
    assert match.candidates[0]["time_of_day"] == "morning"
    assert match.candidates[0]["date"] == "2026-09-03"
    assert "Local market walk" in match.caption_context()


@pytest.mark.parametrize(
    ("timestamp", "point", "expected"),
    [
        ("2026-09-03T08:00:00+05:30", (34.15, 77.58), "matched"),
        ("2026-09-03T08:00:00+05:30", (34.23, 77.58), "matched"),
        ("2026-09-03T08:00:00+05:30", (34.25, 77.58), "no_match"),
        ("2026-09-04T08:00:00+05:30", (34.15, 77.58), "no_match"),
        ("2026-09-03T14:00:00+05:30", (34.15, 77.58), "matched"),
        ("2026-09-03T23:00:00+05:30", (34.15, 77.58), "matched"),
        ("2026-09-03T08:00:00", (34.15, 77.58), "missing_metadata"),
        ("2026-09-03T08:00:00+05:30", None, "missing_metadata"),
    ],
)
def test_match_gates_date_period_distance_and_complete_metadata(timestamp, point, expected):
    """Assert selection status across date, period, distance and metadata-availability cases."""
    result = ItineraryMatcher().match(
        trip(), MediaCapture(datetime.fromisoformat(timestamp), point)
    )
    assert result.status == expected
    if expected != "matched":
        assert result.caption_context() is None


def test_custom_radius_and_activity_locations_avoid_base_location_substitution():
    """Assert radius filtering, activity-coordinate requirements and multi-candidate ambiguity."""
    capture = MediaCapture(datetime.fromisoformat("2026-09-03T08:00:00+05:30"), (34.23, 77.58))
    assert ItineraryMatcher(1).match(trip(), capture).status == "no_match"
    itinerary = trip()
    itinerary.days[0].summary = "Explore Leh"
    itinerary.days[0].activities = [
        ItineraryActivity("morning", "Visit distant monastery", "Monastery")
    ]
    assert ItineraryMatcher().match(itinerary, capture).status == "no_match"
    itinerary.days[0].activities = [
        ItineraryActivity("morning", "Walk", "Market", (34.23, 77.58)),
        ItineraryActivity("morning", "Visit", "Museum", (34.23, 77.58)),
    ]
    match = ItineraryMatcher().match(itinerary, capture)
    assert match.status == "ambiguous"
    assert match.caption_context() is None


def test_day_summary_fallback_preserves_period_priority_and_gps_gate():
    """Use untimed context only for an unplanned period within the day's GPS radius."""
    itinerary = trip()
    day = itinerary.days[0]
    day.summary = "Explore Leh"
    capture = MediaCapture(datetime.fromisoformat("2026-09-03T14:00:00+05:30"), (34.15, 77.58))
    matcher = ItineraryMatcher()
    match = matcher.match(itinerary, capture)
    assert match.status == "matched"
    assert match.candidates[0]["description"] == day.summary
    assert match.candidates[0]["time_of_day"] is None
    assert day.summary in match.caption_context()
    day.afternoon = "Visit museum"
    match = matcher.match(itinerary, capture)
    assert match.candidates[0]["description"] == "Visit museum"
    assert match.candidates[0]["time_of_day"] == "afternoon"
    day.afternoon = ""
    day.location_base_coordinates = (35.15, 77.58)
    assert matcher.match(itinerary, capture).status == "no_match"


def test_gps_selects_closest_place_across_periods_and_descriptions():
    itinerary = trip()
    day = itinerary.days[0]
    day.morning = "Visit Thiksey Monastery and Shey Palace"
    day.summary = "Sightseeing around Leh"
    day.location_base_coordinates = None
    itinerary.enrichment = [
        ItineraryEnrichment(
            1,
            "Coordinates",
            ["https://example.test/places"],
            kind="place_lookup",
            location_name=name,
            coordinates=point,
        )
        for name, point in [
            ("Thiksey Monastery", (34.15, 77.58)),
            ("Shey Palace", (34.20, 77.58)),
        ]
    ]
    match = ItineraryMatcher().match(
        itinerary,
        MediaCapture(datetime.fromisoformat("2026-09-03T14:00:00+05:30"), (34.15, 77.58)),
    )
    assert match.status == "matched"
    assert match.candidates[0]["location_name"] == "Thiksey Monastery"
    assert match.candidates[0]["time_of_day"] == "morning"
    assert match.candidates[0]["recorded_time_of_day"] == "afternoon"
    assert day.summary in match.caption_context()
    assert "Observe stars" in match.caption_context()


@pytest.fixture
def capture_record(tmp_path, monkeypatch):
    """Provide an isolated catalogue location and a video identity for capture tests."""
    db = tmp_path / "index.sqlite3"
    monkeypatch.setattr("tools.catalogue.get_catalogue_path", lambda: str(db))
    video = Video(path=str(tmp_path / "source.mp4"), name="source.mp4", content_hash="indexed")
    return video, db


def test_capture_adapter_uses_only_indexed_fields(capture_record, monkeypatch):
    """Resolve indexed local time and coordinates without reading the media file."""
    video, db = capture_record
    probe = Mock(side_effect=AssertionError("Itinerary matching must not probe media."))
    monkeypatch.setattr("tools.video_meta_strategy.run_ffprobe", probe)
    with SQLiteStore(str(db)) as store:
        store.save(video)
    capture = MediaCapture.from_video(video.path)
    assert capture == MediaCapture(None, None)
    video.creation_time = "2026-09-03T08:00:00"
    video.latitude, video.longitude = 34.15, 77.58
    with SQLiteStore(str(db)) as store:
        store.save(video)
    naive = MediaCapture.from_video(video.path)
    assert ItineraryMatcher().match(trip(), naive).status == "missing_metadata"
    aware = MediaCapture.from_video(video.path, "Asia/Kolkata")
    assert ItineraryMatcher().match(trip(), aware).status == "matched"
    assert aware.coordinates == (34.15, 77.58)
    probe.assert_not_called()


def test_capture_adapter_rejects_ambiguous_daylight_saving_time(capture_record):
    """Keep an indexed DST-fold wall time unresolved until its offset is known."""
    video, db = capture_record
    video.creation_time = "2026-11-01T01:30:00"
    with SQLiteStore(str(db)) as store:
        store.save(video)
    assert MediaCapture.from_video(video.path, "America/New_York").captured_at is None


@pytest.mark.parametrize("existing_catalogue", [False, True])
def test_capture_adapter_requires_indexed_record(capture_record, monkeypatch, existing_catalogue):
    """Reject missing records even when the source video exists on disk."""
    video, db = capture_record
    Path(video.path).write_bytes(b"unindexed source")
    if existing_catalogue:
        other = Video(path=video.path + ".other.mp4", name="other.mp4", content_hash="other")
        with SQLiteStore(str(db)) as store:
            store.save(other)
    probe = Mock()
    monkeypatch.setattr("tools.video_meta_strategy.run_ffprobe", probe)
    with pytest.raises(LookupError, match="not indexed.*Run thea index"):
        MediaCapture.from_video(video.path)
    probe.assert_not_called()
    assert db.is_file() is existing_catalogue


def test_enrichment_preserves_facts_and_requires_evidence_urls():
    """Assert suggestion collection and citation checks against controlled search evidence."""
    itinerary = trip()
    itinerary.days[0].morning += "; visit Thiksey Monastery"
    search, backend = Mock(), Mock()
    search.search.return_value = [
        {
            "title": "Leh",
            "url": "https://example.test/leh",
            "snippet": "An evening market",
        }
    ]
    backend.generate_object.return_value = {
        "suggestions": [
            {
                "kind": "recommendation",
                "time_of_day": "evening",
                "description": "Consider the market",
                "source_urls": ["https://example.test/leh"],
            },
            {
                "kind": "place_lookup",
                "location_name": "Thiksey Monastery",
                "coordinates": [34.055, 77.667],
                "description": "Place coordinates",
                "source_urls": ["https://example.test/leh"],
            },
        ]
    }
    enriched = ItineraryEnricher(search, backend).enrich(itinerary)
    assert enriched.days == itinerary.days
    assert itinerary.enrichment == []
    assert enriched.enrichment[0].description == "Consider the market"
    assert enriched.enrichment[1].coordinates == (34.055, 77.667)
    backend.generate_object.return_value["suggestions"][0]["source_urls"] = [
        "https://invented.test"
    ]
    with pytest.raises(ValueError, match="absent from search evidence"):
        ItineraryEnricher(search, backend).enrich(itinerary)


def test_enrichment_does_not_replace_existing_activities():
    """Assert target-period validation when a recommendation overlaps an existing activity."""
    search, backend = Mock(), Mock()
    search.search.return_value = [{"url": "https://example.test"}]
    backend.generate_object.return_value = {
        "suggestions": [
            {
                "time_of_day": "morning",
                "description": "Replace the walk",
                "source_urls": ["https://example.test"],
            }
        ]
    }
    with pytest.raises(ValueError, match="missing periods"):
        ItineraryEnricher(search, backend).enrich(trip())
