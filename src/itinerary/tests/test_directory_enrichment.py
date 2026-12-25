"""Verify metadata-only directory composition using synthetic catalogue records."""

import sqlite3
from contextlib import closing
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from itinerary import Itinerary, ItineraryActivity, ItineraryDay, enrichFromDirectory
from itinerary.rendering import ItineraryHtmlRenderer


@pytest.fixture
def catalogue(tmp_path, monkeypatch):
    """Provide a minimal read-only-compatible catalogue without opening real media."""
    from video_metadata.models.video import Video
    from video_metadata.storage.sqlite_store import SQLiteStore

    monkeypatch.setattr("itinerary.enrichment.default_reverse_geocoder", lambda: None)
    root = tmp_path / "Trip_%"
    database = tmp_path / "videos.sqlite3"

    def populate(rows):
        with SQLiteStore(str(database)) as store:
            for index, values in enumerate(rows):
                video = Video(
                    path=str(root / "camera" / f"{index}.mp4"),
                    name=f"{index}.mp4",
                    content_hash=str(index),
                    **values,
                )
                store.save(video)
            store.save(
                Video(
                    path=str(tmp_path / "Trip_X" / "outside.mp4"),
                    name="outside.mp4",
                    content_hash="outside",
                    creation_time="2000-01-01T10:00:00Z",
                )
            )
        monkeypatch.setattr("video_metadata.catalogue.get_catalogue_path", lambda: str(database))
        return str(root), database

    return populate


def test_directory_uses_longest_contiguous_dates_and_groups_nearby_stops(catalogue):
    """Exclude prefix siblings and shorter runs; group GPS anchors rather than drifting points."""
    root, database = catalogue(
        [
            {"creation_time": "2016-01-13T08:00:00Z"},
            {"creation_time": "2026-09-03T08:00:00Z", "latitude": 0, "longitude": 0},
            {"creation_time": "2026-09-03T09:00:00Z", "latitude": 0.05, "longitude": 0},
            {"creation_time": "2026-09-03T10:00:00Z", "latitude": 0.10, "longitude": 0},
            {"creation_time": "2026-09-04T14:00:00Z", "description": "Valley"},
            {"creation_time": "2026-09-06T14:00:00Z", "description": "Excluded later run"},
            {"creation_time": "invalid"},
        ]
    )
    before = database.read_bytes()
    trip = enrichFromDirectory(root)
    assert str(trip.start_date) == "2026-09-03"
    assert str(trip.end_date) == "2026-09-04"
    assert [day.day_number for day in trip.days] == [1, 2]
    activity = trip.days[0].activities[0]
    assert activity.description == "[0.0, 0.0]\n[0.1, 0.0]"
    assert trip.days[1].activities == [ItineraryActivity("afternoon", "")]
    assert database.read_bytes() == before
    with closing(sqlite3.connect(database)) as connection:
        assert connection.execute("select count(*) from videos").fetchone()[0] == 8


@pytest.mark.parametrize(
    ("days", "expected"),
    [
        ([1, 3, 4, 5], [3, 4, 5]),
        ([1, 2, 4, 5, 7], [1, 2]),
        ([1], [1]),
    ],
)
def test_directory_compares_every_run_including_final_run(catalogue, days, expected):
    """Select the longest sequence, retaining the earliest when sequence lengths tie."""
    root, _ = catalogue(
        [{"creation_time": f"2026-09-{day:02d}T08:00:00Z"} for day in reversed(days)]
    )
    trip = enrichFromDirectory(root)
    assert [day.date.day for day in trip.days] == expected


def test_supplied_outer_dates_timezone_and_plans_are_preserved(catalogue):
    """Honor trip-level bounds across gaps and enrich untimed sections without mutation."""
    root, _ = catalogue(
        [
            {"creation_time": "2016-01-13T10:00:00Z", "description": "Wrong clock"},
            {"creation_time": "2026-09-02T23:30:00Z", "description": "MARKET"},
            {
                "creation_time": "2026-09-05T14:00:00Z",
                "description": "[Valley](https://example.org)",
            },
            {"creation_time": "2026-09-06T14:00:00Z", "description": "Outside bounds"},
        ]
    )
    original = Itinerary(
        start_date="2026-09-03",
        end_date="2026-09-05",
        timezone="Asia/Kolkata",
        days=[
            ItineraryDay(
                date="2026-09-03",
                accommodation_name="Existing hotel",
                activities=[ItineraryActivity(None, "Market")],
            )
        ],
    )
    trip = enrichFromDirectory(root, original)
    assert [str(day.date) for day in trip.days] == ["2026-09-03", "2026-09-05"]
    assert trip.days[0].activities == [ItineraryActivity(None, "Market")]
    assert trip.days[0].accommodation_name == "Existing hotel"
    assert trip.days[1].activities == [ItineraryActivity("evening", "")]
    assert len(original.days) == 1
    assert "https://" not in str(trip)


def test_directory_rejects_missing_dates_and_unresolved_naive_timezone(catalogue):
    """Report absent usable timestamps and require timezone context for local conversion."""
    root, _ = catalogue([{"creation_time": None}])
    with pytest.raises(ValueError, match="No valid indexed recording dates"):
        enrichFromDirectory(root)
    root, _ = catalogue([{"creation_time": "2026-09-03T10:00:00"}])
    with pytest.raises(ValueError, match="capture_timezone"):
        enrichFromDirectory(root, Itinerary(timezone="Asia/Kolkata"))
    trip = enrichFromDirectory(
        root, Itinerary(timezone="Asia/Kolkata"), capture_timezone="Asia/Kolkata"
    )
    assert str(trip.start_date) == "2026-09-03"


@pytest.mark.parametrize(("radius", "longitude"), [(10.0, 0.5), (0.5, 0.0)])
def test_daily_base_picks_densest_observed_point_and_resolves_names(
    catalogue, monkeypatch, radius, longitude
):
    """Pool repeated visits spatially, honour configured radius and name original coordinates."""
    monkeypatch.setattr("utils.settings.get_itinerary_location_group_radius_km", lambda: radius)
    points = [
        (0, 0),
        (0, 0.5),
        (0, 0),
        (0, 0.52),
        (0, 0.54),
        (0, 0),
        (0, 0.52),
        (0, 0.5),
        (0, 0),
        (0, 0.54),
    ]
    root, _ = catalogue(
        [
            {
                "creation_time": f"2026-09-03T{hour:02d}:00:00Z",
                "latitude": point[0],
                "longitude": point[1],
            }
            for hour, point in enumerate(points, start=6)
        ]
    )
    geocoder = SimpleNamespace(
        lookup=Mock(side_effect=lambda points: dict.fromkeys(points, "Main town")),
        attribution="Powered by Geoapify; OpenStreetMap contributors",
    )
    trip = enrichFromDirectory(root, reverse_geocoder=geocoder)
    day = trip.days[0]
    assert day.location_base_coordinates == (0, longitude)
    assert day.location_base_coordinates in points
    assert day.location_base_name == "Main town"
    requested = geocoder.lookup.call_args.args[0]
    assert len(requested) == len(set(requested))
    assert day.location_base_coordinates in requested
    html = ItineraryHtmlRenderer().render(trip)
    assert f"Main town [0.000000, {longitude:.6f}]" in html
    assert '<a href="https://www.geoapify.com/">' in html
    assert "https://" not in str(trip)
    assert all(isinstance(activity.locations, dict) for activity in day.activities)


def test_daily_base_groups_across_dateline_and_preserves_explicit_base(catalogue):
    """Find neighbours across the dateline and retain the earliest densest observed point."""
    root, _ = catalogue(
        [
            {"creation_time": "2026-09-03T08:00:00Z", "latitude": 0, "longitude": 179.99},
            {"creation_time": "2026-09-03T09:00:00Z", "latitude": 0, "longitude": -179.99},
            {"creation_time": "2026-09-03T10:00:00Z", "latitude": 20, "longitude": 0},
        ]
    )
    trip = enrichFromDirectory(root)
    assert trip.days[0].location_base_coordinates == (0, 179.99)
    original = Itinerary(
        days=[
            ItineraryDay(
                date="2026-09-03",
                location_base_name="Supplied base",
                location_base_coordinates=(10, 10),
            )
        ]
    )
    enriched = enrichFromDirectory(root, original)
    assert enriched.days[0].location_base_coordinates == (10, 10)
    assert enriched.days[0].location_base_name == "Supplied base"


@pytest.mark.parametrize("recordings", [1, 3])
def test_directory_can_disable_reverse_geocoding(catalogue, monkeypatch, recordings):
    """Keep explicit metadata-only calls offline even when a default provider is available."""
    root, _ = catalogue(
        [
            {
                "creation_time": "2026-09-03T08:00:00Z",
                "latitude": 34.0896,
                "longitude": 74.846,
            }
        ]
        * recordings
    )
    factory = Mock(side_effect=AssertionError("Must remain offline"))
    monkeypatch.setattr("itinerary.enrichment.default_reverse_geocoder", factory)
    trip = enrichFromDirectory(root, reverse_geocoder=False)
    assert trip.days[0].location_base_coordinates == (34.0896, 74.846)
    assert trip.days[0].activities[0].description == "[34.0896, 74.846]"
    factory.assert_not_called()


def test_directory_survives_reverse_geocoding_connection_failure(catalogue, caplog):
    """Keep metadata and supplied names when the optional network lookup is unavailable."""
    root, _ = catalogue(
        [{"creation_time": "2026-09-03T08:00:00Z", "latitude": 34, "longitude": 77}]
    )
    geocoder = SimpleNamespace(lookup=Mock(side_effect=RuntimeError("private transport details")))
    trip = enrichFromDirectory(root, reverse_geocoder=geocoder)
    assert str(trip.start_date) == "2026-09-03"
    assert trip.days[0].location_base_coordinates == pytest.approx((34, 77))
    assert trip.days[0].location_base_name is None
    assert trip.days[0].activities[0].description == "[34.0, 77.0]"
    assert "Reverse geocoding unavailable (RuntimeError)" in caplog.text
    assert "private transport details" not in caplog.text
    assert "Map attribution" not in trip.extra_details
