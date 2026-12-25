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
)
from itinerary.rendering import ItineraryHtmlReader, ItineraryHtmlRenderer
from video_metadata.models.video import Video
from video_metadata.storage.sqlite_store import SQLiteStore


def trip():
    """Provide one dated base-city plan with morning and night entries for matching cases."""
    return Itinerary(
        timezone="Asia/Kolkata",
        days=[
            ItineraryDay(
                date="2026-09-03",
                activities=[
                    ItineraryActivity("morning", "Local market walk"),
                    ItineraryActivity("night", "Observe stars"),
                ],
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


def test_custom_radius_and_activity_locations_use_city_only_as_last_resort():
    """Keep fallback city-scoped and preserve radius filtering and stop ambiguity."""
    capture = MediaCapture(datetime.fromisoformat("2026-09-03T08:00:00+05:30"), (34.23, 77.58))
    assert ItineraryMatcher(1).match(trip(), capture).status == "no_match"
    itinerary = trip()
    itinerary.days[0].activities = [ItineraryActivity(None, "Explore Leh; visit distant monastery")]
    fallback = ItineraryMatcher().match(itinerary, capture)
    assert fallback.status == "matched"
    assert fallback.candidates[0]["location_scope"] == "base"
    assert fallback.candidates[0]["location_name"] == "Leh"
    assert fallback.candidates[0]["description"] == "Explore Leh; visit distant monastery"
    itinerary.days[0].activities = [
        ItineraryActivity("morning", "Walk at Market [34.23, 77.58]"),
        ItineraryActivity("afternoon", "Visit Museum [34.23, 77.58]"),
    ]
    match = ItineraryMatcher().match(itinerary, capture)
    assert match.status == "ambiguous"
    assert match.caption_context() is None


@pytest.mark.parametrize("lookup", [False, True])
def test_city_fallback_is_disabled_when_any_day_stop_has_coordinates(lookup):
    """Never use nearby city coordinates when a resolved day stop lies outside the radius."""
    itinerary = trip()
    day = itinerary.days[0]
    day.activities = [ItineraryActivity(None, "Visit Monastery" + ("" if lookup else " [35, 78]"))]
    if lookup:
        itinerary = Itinerary.from_dict(
            itinerary.to_dict()
            | {
                "enrichment": [
                    {
                        "day_number": 1,
                        "description": "Place coordinates",
                        "kind": "place_lookup",
                        "location_name": "Monastery",
                        "coordinates": [35, 78],
                        "source_urls": ["https://example.test/monastery"],
                    }
                ]
            }
        )
        day = itinerary.days[0]
    capture = MediaCapture(datetime.fromisoformat("2026-09-03T14:00:00+05:30"), (34.15, 77.58))
    assert ItineraryMatcher().match(itinerary, capture).status == "no_match"
    day.activities[0].description = "Visit Monastery"
    assert ItineraryMatcher().match(itinerary, capture).candidates[0]["location_scope"] == "base"
    day.location_base_coordinates = None
    assert ItineraryMatcher().match(itinerary, capture).status == "no_match"


def test_day_description_fallback_preserves_period_priority_and_gps_gate():
    """Use all-day context for an unplanned period within the day's GPS radius."""
    itinerary = trip()
    day = itinerary.days[0]
    capture = MediaCapture(datetime.fromisoformat("2026-09-03T14:00:00+05:30"), (34.15, 77.58))
    matcher = ItineraryMatcher()
    match = matcher.match(itinerary, capture)
    assert match.status == "matched"
    assert match.candidates[0]["description"] == "Local market walk\nObserve stars"
    assert match.candidates[0]["time_of_day"] is None
    day.activities.append(ItineraryActivity("afternoon", "Visit museum"))
    match = matcher.match(itinerary, capture)
    assert match.candidates[0]["description"] == "Visit museum"
    assert match.candidates[0]["time_of_day"] == "afternoon"
    day.activities.pop()
    day.location_base_coordinates = (35.15, 77.58)
    assert matcher.match(itinerary, capture).status == "no_match"


def test_gps_selects_closest_place_across_periods_and_descriptions():
    itinerary = trip()
    day = itinerary.days[0]
    day.activities[0].description = (
        "Sightseeing around Leh: Visit Thiksey Monastery [34.15, 77.58] "
        "and Shey Palace [34.20, 77.58]"
    )
    day.location_base_coordinates = None
    restored = ItineraryHtmlReader.read(ItineraryHtmlRenderer().render(itinerary))
    match = ItineraryMatcher().match(
        restored,
        MediaCapture(datetime.fromisoformat("2026-09-03T14:00:00+05:30"), (34.15, 77.58)),
    )
    assert match.status == "matched"
    assert "Thiksey Monastery" in match.candidates[0]["description"]
    assert match.candidates[0]["time_of_day"] == "morning"
    assert match.candidates[0]["recorded_time_of_day"] == "afternoon"
    assert "Sightseeing around Leh" in match.caption_context()
    assert "Observe stars" in match.caption_context()


@pytest.fixture
def capture_record(tmp_path, monkeypatch):
    """Provide an isolated catalogue location and a video identity for capture tests."""
    db = tmp_path / "index.sqlite3"
    monkeypatch.setattr("video_metadata.catalogue.get_catalogue_path", lambda: str(db))
    video = Video(path=str(tmp_path / "source.mp4"), name="source.mp4", content_hash="indexed")
    return video, db


def test_capture_adapter_uses_only_indexed_fields(capture_record, monkeypatch):
    """Resolve indexed local time and coordinates without reading the media file."""
    video, db = capture_record
    probe = Mock(side_effect=AssertionError("Itinerary matching must not probe media."))
    monkeypatch.setattr("video_metadata.video_meta_strategy.run_ffprobe", probe)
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
    monkeypatch.setattr("video_metadata.video_meta_strategy.run_ffprobe", probe)
    with pytest.raises(LookupError, match="not indexed.*Run thea index"):
        MediaCapture.from_video(video.path)
    probe.assert_not_called()
    assert db.is_file() is existing_catalogue


@pytest.mark.parametrize("name", ["Thiksey Monastery", "THIKSEY monastery"])
def test_enrichment_updates_sections_and_checks_evidence_without_persisting_urls(name):
    """Merge coordinates and missing plans into the day while preserving the original trip."""
    itinerary = trip()
    itinerary.days[0].activities[0].description += "; visit Thiksey Monastery"
    original = itinerary.to_dict()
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
                "location_name": name,
                "coordinates": [34.055, 77.667],
                "description": "Place coordinates",
                "source_urls": ["https://example.test/leh"],
            },
        ]
    }
    enriched = ItineraryEnricher(search, backend).enrich(itinerary)
    assert itinerary.to_dict() == original
    morning = enriched.days[0].activities[0]
    assert morning.description.startswith("Local market walk; visit Thiksey Monastery")
    assert f"{name} [34.055, 77.667]" in morning.description
    assert enriched.days[0].activities[-1] == ItineraryActivity("evening", "Consider the market")
    assert "http" not in str(enriched)
    assert "enrichment" not in enriched.to_dict()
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


def test_enrichment_preserves_coordinates_and_matches_names_and_periods_case_insensitively():
    """Supplement a section in place while retaining its supplied GPS and original text."""
    itinerary = trip()
    day = itinerary.days[0]
    day.activities[0].description = "Visit THIKSEY [34.1, 77.6]"
    search, backend = Mock(), Mock()
    search.search.return_value = [{"url": "https://example.test/temple"}]
    backend.generate_object.return_value = {
        "suggestions": [
            {
                "kind": "PLACE_LOOKUP",
                "time_of_day": "MORNING",
                "location_name": "thiksey",
                "coordinates": [35, 78],
                "description": "Courtyard access",
                "source_urls": ["https://example.test/temple"],
            },
            {
                "kind": "activity_details",
                "time_of_day": "Morning",
                "location_name": None,
                "coordinates": None,
                "description": "COURTYARD ACCESS",
                "source_urls": ["https://example.test/temple"],
            },
        ]
    }
    enriched = ItineraryEnricher(search, backend).enrich(itinerary)
    description = enriched.days[0].activities[0].description
    assert description.startswith(day.activities[0].description)
    assert description.lower().count("courtyard access") == 1
    assert "[35" not in description
    assert len(enriched.days[0].activities) == 2
    assert "http" not in str(enriched)


def test_untimed_enrichment_stays_one_description_and_updates_base_coordinates():
    """Keep an untimed day as one section while filling day GPS and additional description."""
    itinerary = Itinerary(
        days=[
            ItineraryDay(
                location_base_name="Leh", activities=[ItineraryActivity(None, "Visit the market")]
            )
        ]
    )
    search, backend = Mock(), Mock()
    search.search.return_value = [{"url": "https://example.test/leh"}]
    backend.generate_object.return_value = {
        "suggestions": [
            {
                "kind": "place_lookup",
                "location_name": "LEH",
                "coordinates": [34.15, 77.58],
                "description": "Town-centre reference",
                "source_urls": ["https://example.test/leh"],
            },
            {
                "kind": "recommendation",
                "time_of_day": None,
                "description": "Consider the old town",
                "source_urls": ["https://example.test/leh"],
            },
        ]
    }
    enriched = ItineraryEnricher(search, backend).enrich(itinerary)
    assert enriched.days[0].location_base_coordinates == (34.15, 77.58)
    assert len(enriched.days[0].activities) == 1
    assert enriched.days[0].activities[0].description == (
        "Visit the market\nTown-centre reference\nConsider the old town"
    )
    assert itinerary.days[0].location_base_coordinates is None
